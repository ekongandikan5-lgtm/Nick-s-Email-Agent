"""Smartlead webhook receiver. Brand-aware reply pipeline."""

import logging

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.agents import engagement_scorer, intent_classifier, reply_drafter
from app.clients import slack
from app.config import settings
from app.db.models import Brand, Draft, DraftStatus, Lead, Reply, ReplyIntent
from app.db.session import get_db

logger = logging.getLogger(__name__)
router = APIRouter()


@router.post("/clay")
async def clay_webhook(request: Request, db: Session = Depends(get_db)):
    """
    Clay POSTs enriched lead data here after running its waterfall.
    Expected payload shape (configurable in Clay's webhook UI):
      {"email": "...", "linkedin_url": "...", "company_size": "...", ...}
    We match by email and merge into Lead.enrichment.
    """
    payload = await request.json()
    email = (payload.get("email") or "").lower()
    if not email:
        return {"ok": False, "error": "missing email"}

    lead = db.query(Lead).filter(Lead.email == email).first()
    if not lead:
        logger.info("clay enrichment for unknown lead: %s", email)
        return {"ok": True, "unknown_lead": True}

    # Merge new fields on top of existing enrichment (Clay can re-run multiple times)
    existing = dict(lead.enrichment or {})
    for k, v in payload.items():
        if k in ("email",):  # don't overwrite the key field
            continue
        if v is not None and v != "":
            existing[k] = v
    lead.enrichment = existing
    db.commit()
    logger.info("merged %d clay fields into lead %s", len(payload) - 1, lead.id)
    return {"ok": True, "lead_id": lead.id, "fields_merged": len(payload) - 1}


@router.post("/smartlead")
async def smartlead_webhook(request: Request, db: Session = Depends(get_db)):
    payload = await request.json()
    event = payload.get("event_type") or payload.get("event")
    logger.info("smartlead event: %s", event)

    if event in ("EMAIL_OPEN", "open"):
        return await _handle_open(payload, db)
    if event in ("EMAIL_LINK_CLICK", "click"):
        return await _handle_click(payload, db)
    if event in ("EMAIL_REPLY", "reply"):
        return await _handle_reply(payload, db)
    if event in ("LEAD_UNSUBSCRIBED", "unsubscribe"):
        return await _handle_unsubscribe(payload, db)

    return {"ok": True, "ignored": event}


def _find_lead(db: Session, email: str) -> Lead | None:
    return db.query(Lead).filter(Lead.email == email).first()


def _brand_for(lead: Lead) -> Brand | None:
    return lead.campaign.brand if lead.campaign else None


def _approvals_channel(brand: Brand | None) -> str:
    if brand and brand.slack_channel:
        return brand.slack_channel
    return settings.slack_approval_channel


async def _handle_open(payload: dict, db: Session):
    lead = _find_lead(db, payload.get("to_email", ""))
    if not lead:
        return {"ok": True, "unknown_lead": True}
    engagement_scorer.apply_event(lead, "open")
    db.commit()
    return {"ok": True, "score": lead.engagement_score}


async def _handle_click(payload: dict, db: Session):
    lead = _find_lead(db, payload.get("to_email", ""))
    if not lead:
        return {"ok": True, "unknown_lead": True}
    engagement_scorer.apply_event(lead, "click")
    db.commit()
    return {"ok": True, "score": lead.engagement_score}


async def _handle_unsubscribe(payload: dict, db: Session):
    lead = _find_lead(db, payload.get("to_email", ""))
    if not lead:
        return {"ok": True, "unknown_lead": True}
    engagement_scorer.apply_event(lead, "reply", ReplyIntent.UNSUBSCRIBE)
    db.commit()
    return {"ok": True, "unsubscribed": True}


async def _handle_reply(payload: dict, db: Session):
    """Lead replied -> classify -> draft (brand-aware) -> post to brand's Slack channel."""
    lead_email = payload.get("from_email") or payload.get("lead_email", "")
    reply_body = payload.get("reply_message", "") or payload.get("body", "")
    smartlead_msg_id = payload.get("email_stats_id") or payload.get("message_id")
    original_outreach = payload.get("original_message", "")

    lead = _find_lead(db, lead_email)
    if not lead:
        logger.warning("reply from unknown lead: %s", lead_email)
        return {"ok": True, "unknown_lead": True}

    brand = _brand_for(lead)
    if not brand:
        logger.warning("lead %s has no brand attached", lead_email)
        return {"ok": False, "error": "lead missing brand"}

    # 1. Classify intent
    classification = await intent_classifier.classify(reply_body)
    intent_str = classification.get("intent", "other")
    try:
        intent = ReplyIntent(intent_str)
    except ValueError:
        intent = ReplyIntent.OTHER

    # 2. Persist reply
    reply = Reply(
        lead_id=lead.id,
        smartlead_message_id=smartlead_msg_id,
        body=reply_body,
        intent=intent,
        thread=[{"from": lead_email, "body": reply_body}],
    )
    db.add(reply)
    db.flush()

    # 3. Score engagement
    engagement_scorer.apply_event(lead, "reply", intent)

    # 4. Edge cases
    if intent == ReplyIntent.OUT_OF_OFFICE:
        db.commit()
        return {"ok": True, "skipped": "out_of_office"}
    if intent == ReplyIntent.UNSUBSCRIBE:
        db.commit()
        await slack.post_alert(
            settings.slack_alerts_channel,
            f":no_entry: [{brand.name}] {lead.full_name or lead_email} unsubscribed.",
        )
        return {"ok": True, "unsubscribed": True}

    # 5. Draft (brand-aware)
    campaign_context = (
        lead.campaign.variants[0].get("email_body", "") if lead.campaign and lead.campaign.variants else ""
    )
    draft_text = await reply_drafter.draft(
        brand=brand,
        lead_name=(lead.full_name or "there").split(" ")[0],
        lead_company=lead.company or "their company",
        lead_title=lead.title,
        enrichment=lead.enrichment or {},
        campaign_context=campaign_context,
        original_outreach=original_outreach,
        incoming_reply=reply_body,
        intent=intent.value,
    )

    if draft_text.strip() == "SKIP":
        db.commit()
        return {"ok": True, "skipped_by_drafter": True}

    # 6. Persist draft
    draft_row = Draft(reply_id=reply.id, draft_text=draft_text, status=DraftStatus.PENDING)
    db.add(draft_row)
    db.flush()

    # 7. Post to the brand's Slack channel
    blocks = slack.build_approval_blocks(
        lead_name=lead.full_name or lead_email,
        lead_company=lead.company or "",
        lead_email=lead_email,
        campaign_name=f"[{brand.name}] {lead.campaign.name}",
        intent=intent.value,
        intent_emoji=intent_classifier.INTENT_EMOJI.get(intent, ":speech_balloon:"),
        incoming_message=reply_body[:500],
        draft_text=draft_text,
        draft_id=draft_row.id,
    )
    ts = await slack.post_approval(_approvals_channel(brand), blocks)
    draft_row.slack_message_ts = ts

    db.commit()
    return {
        "ok": True,
        "brand": brand.slug,
        "draft_id": draft_row.id,
        "intent": intent.value,
    }
