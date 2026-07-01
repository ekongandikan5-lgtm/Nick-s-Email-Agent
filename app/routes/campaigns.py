from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.agents.campaign_launcher import launch_campaign
from app.db.models import Campaign
from app.db.session import get_db

router = APIRouter()


class Variant(BaseModel):
    subject: str
    email_body: str


class ApifyFilters(BaseModel):
    titles: list[str] | None = None
    industries: list[str] | None = None
    company_size: list[str] | None = None
    locations: list[str] | None = None
    platform: str | None = "google_maps"


class LaunchRequest(BaseModel):
    name: str
    offer_url: str | None = None
    offer_text: str | None = None
    apify_filters: ApifyFilters
    variants: list[Variant]
    max_leads: int = 300


@router.post("/launch")
async def launch(req: LaunchRequest, db: Session = Depends(get_db)):
   campaign = await launch_campaign(
        db=db,
        name=req.name,
        offer_url=req.offer_url,
        offer_text=req.offer_text,
        apify_filters=req.apify_filters.model_dump(),
        variants=[v.model_dump() for v in req.variants],
        max_leads=req.max_leads,
    )
   return {
        "id": campaign.id,
        "name": campaign.name,
        "brevo_campaign_id": campaign.brevo_campaign_id
        if hasattr(campaign, "brevo_campaign_id")
        else None,
        "lead_count": len(campaign.leads),
    }


@router.get("")
def list_campaigns(db: Session = Depends(get_db)):
    items = db.query(Campaign).all()
    return [
        {
            "id": c.id,
            "name": c.name,
            "leads": len(c.leads),
            "created_at": c.created_at.isoformat(),
        }
        for c in items
    ]