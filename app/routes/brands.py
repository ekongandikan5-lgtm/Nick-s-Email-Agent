"""Brand CRUD. All routes require authentication."""

import re

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db.models import Brand, BrandRole, BrandUser, User
from app.db.session import get_db
from app.routes.auth import current_user

router = APIRouter()


def _slugify(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return s[:60] or "brand"


class ValueProps(BaseModel):
    pain: str | None = None
    solution: str | None = None
    proof: str | None = None
    competitors: list[str] = []
    differentiator: str | None = None


class VoiceSettings(BaseModel):
    formality: str = "casual"
    extra_rules: list[str] = []


class BrandIn(BaseModel):
    name: str
    sender_name: str
    sender_email: str
    sender_signature: str | None = None
    calendar_link: str | None = None
    product_name: str
    product_description: str
    value_props: ValueProps = ValueProps()
    voice_settings: VoiceSettings = VoiceSettings()
    slack_channel: str | None = None
    smartlead_account_id: str | None = None


def _brand_dict(b: Brand) -> dict:
    return {
        "id": b.id,
        "name": b.name,
        "slug": b.slug,
        "sender_name": b.sender_name,
        "sender_email": b.sender_email,
        "product_name": b.product_name,
        "product_description": b.product_description,
        "value_props": b.value_props,
        "voice_settings": b.voice_settings,
        "slack_channel": b.slack_channel,
        "calendar_link": b.calendar_link,
        "created_at": b.created_at.isoformat(),
    }


@router.post("")
def create_brand(
    payload: BrandIn,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    slug = _slugify(payload.name)
    if db.query(Brand).filter(Brand.slug == slug).first():
        raise HTTPException(status_code=400, detail=f"brand slug '{slug}' already exists")

    brand = Brand(
        name=payload.name,
        slug=slug,
        sender_name=payload.sender_name,
        sender_email=payload.sender_email,
        sender_signature=payload.sender_signature,
        calendar_link=payload.calendar_link,
        product_name=payload.product_name,
        product_description=payload.product_description,
        value_props=payload.value_props.model_dump(),
        voice_settings=payload.voice_settings.model_dump(),
        slack_channel=payload.slack_channel,
        smartlead_account_id=payload.smartlead_account_id,
    )
    db.add(brand)
    db.flush()

    # Creator becomes owner
    db.add(BrandUser(user_id=user.id, brand_id=brand.id, role=BrandRole.OWNER))
    db.commit()
    db.refresh(brand)
    return _brand_dict(brand)


@router.get("")
def list_brands(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = (
        db.query(Brand, BrandUser.role)
        .join(BrandUser, BrandUser.brand_id == Brand.id)
        .filter(BrandUser.user_id == user.id)
        .all()
    )
    return [
        {**_brand_dict(b), "your_role": role.value}
        for b, role in rows
    ]


@router.get("/{brand_id}")
def get_brand(
    brand_id: int,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    membership = (
        db.query(BrandUser)
        .filter(BrandUser.brand_id == brand_id, BrandUser.user_id == user.id)
        .first()
    )
    if not membership:
        raise HTTPException(status_code=404, detail="brand not found or no access")
    return {**_brand_dict(membership.brand), "your_role": membership.role.value}
