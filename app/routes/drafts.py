"""Production drafts API. Auth-required, brand-scoped."""

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.clients import slack, smartlead
from app.config import settings
from app.db.models import BrandUser, Draft, DraftStatus, User
from app.db.session import get_db
from app.routes.auth import current_user

router = APIRouter()


def _user_brand_ids(db: Session, user: User) -> list[int]:
    return [m.brand_id for m in db.query(BrandUser).filter(BrandUser.user_id == user.id).all()]


def _draft_payload(d: Draft) -> dict:
    lead = d.reply.lead
    brand = lead.campaign.brand if lead.campaign else None
    return {
        "id": d.id,
        "status": d.status.value,
        "intent": d.reply.intent.value if d.reply.intent else None,
        "draft_text": d.draft_text,
        "final_text": d.final_text,
        "approver": d.approver,
        "created_at": d.created_at.isoformat(),
        "decided_at": d.decided_at.isoformat() if d.decided_at else None,
        "lead": {
            "email": lead.email,
            "name": lead.full_name,
            "company": lead.company,
            "title": lead.title,
        },
        "reply_body": d.reply.body,
        "brand": {"id": brand.id, "name": brand.name, "slug": brand.slug} if brand else None,
        "campaign": {"name": lead.campaign.name} if lead.campaign else None,
    }


def _load_draft_for_user(db: Session, user: User, draft_id: int) -> Draft:
    draft = db.query(Draft).filter(Draft.id == draft_id).first()
    if not draft:
        raise HTTPException(404, "draft not found")
    brand_id = draft.reply.lead.campaign.brand_id if draft.reply.lead.campaign else None
    if brand_id not in _user_brand_ids(db, user):
        raise HTTPException(403, "you do not have access to this brand")
    return draft


@router.get("")
def list_drafts(
    status: str = "pending",
    brand_id: int | None = None,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """List drafts for the user's brands. Default: pending."""
    from app.db.models import Campaign, Lead, Reply

    brand_ids = _user_brand_ids(db, user)
    if not brand_ids:
        return []
    if brand_id is not None and brand_id not in brand_ids:
        raise HTTPException(403, "no access to that brand")

    q = (
        db.query(Draft)
        .join(Reply, Draft.reply_id == Reply.id)
        .join(Lead, Reply.lead_id == Lead.id)
        .join(Campaign, Lead.campaign_id == Campaign.id)
        .filter(Campaign.brand_id.in_([brand_id] if brand_id else brand_ids))
        .filter(Draft.status == DraftStatus(status))
        .order_by(Draft.created_at.desc())
        .limit(100)
    )
    return [_draft_payload(d) for d in q.all()]


class EditPayload(BaseModel):
    final_text: str


async def _send_via_smartlead(draft: Draft, text: str) -> dict:
    campaign = draft.reply.lead.campaign
    client = smartlead.SmartleadClient()
    try:
        sl_cid = int(campaign.smartlead_campaign_id or 0) if campaign else 0
    except ValueError:
        sl_cid = 0
    return await client.reply_to_lead(
        campaign_id=sl_cid,
        email_stats_id=draft.reply.smartlead_message_id or "",
        reply_body=text,
        reply_subject=f"Re: {campaign.name if campaign else ''}",
    )


@router.post("/{draft_id}/approve")
async def approve(
    draft_id: int,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    draft = _load_draft_for_user(db, user, draft_id)
    if draft.status != DraftStatus.PENDING:
        raise HTTPException(400, f"draft is {draft.status.value}, not pending")
    text = draft.final_text or draft.draft_text
    result = await _send_via_smartlead(draft, text)
    draft.status = DraftStatus.SENT
    draft.final_text = text
    draft.approver = user.email
    draft.decided_at = datetime.utcnow()
    db.commit()

    # Mirror to Slack so the team sees it was sent via dashboard
    if draft.slack_message_ts:
        brand = draft.reply.lead.campaign.brand
        channel = brand.slack_channel or settings.slack_approval_channel
        await slack.update_message(
            channel=channel,
            ts=draft.slack_message_ts,
            text=f":white_check_mark: Sent by {user.email} (from dashboard)\n\n```{text}```",
        )

    return {"ok": True, "smartlead": result, "final_text": text}


@router.post("/{draft_id}/edit")
async def edit(
    draft_id: int,
    payload: EditPayload,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    draft = _load_draft_for_user(db, user, draft_id)
    if draft.status != DraftStatus.PENDING:
        raise HTTPException(400, f"draft is {draft.status.value}, not pending")
    result = await _send_via_smartlead(draft, payload.final_text)
    draft.status = DraftStatus.SENT
    draft.final_text = payload.final_text
    draft.approver = user.email
    draft.decided_at = datetime.utcnow()
    db.commit()

    if draft.slack_message_ts:
        brand = draft.reply.lead.campaign.brand
        channel = brand.slack_channel or settings.slack_approval_channel
        await slack.update_message(
            channel=channel,
            ts=draft.slack_message_ts,
            text=f":pencil2: Edited and sent by {user.email} (from dashboard)\n\n```{payload.final_text}```",
        )

    return {"ok": True, "smartlead": result, "final_text": payload.final_text}


@router.post("/{draft_id}/discard")
def discard(
    draft_id: int,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    draft = _load_draft_for_user(db, user, draft_id)
    if draft.status != DraftStatus.PENDING:
        raise HTTPException(400, f"draft is {draft.status.value}, not pending")
    draft.status = DraftStatus.DISCARDED
    draft.approver = user.email
    draft.decided_at = datetime.utcnow()
    db.commit()
    return {"ok": True}
