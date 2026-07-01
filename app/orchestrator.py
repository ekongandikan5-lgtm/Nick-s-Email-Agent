"""
Orchestrator — the central coordinator of the entire system.
Sequences: offer analysis → lead scraping → email personalisation
→ Slack approval → drip sending → reply handling.
"""

import asyncio
import csv
import io
import logging
import pytz
from datetime import datetime
from typing import Optional

from sqlalchemy.orm import Session

from app.agents import reply_drafter, engagement_scorer, intent_classifier
from app.agents.offer_analyst import analyse_offer
from app.clients import groq_client, slack as slack_client
from app.agents.email_personaliser import personalise_email
from app.clients.apify_client import scrape_leads
from app.clients.gmail_client import send_campaign_emails
from app.config import settings
from app.db.models import Campaign, Draft, DraftStatus, Lead, Reply, ReplyIntent
from app.db.session import get_db

logger = logging.getLogger(__name__)

EST = pytz.timezone("America/New_York")
SEND_HOUR_START = 9   # 9am EST
SEND_HOUR_END = 17    # 5pm EST
MAX_PER_HOUR = 40     # Hard rule — never exceed this


# ---------------------------------------------------------------------------
# EMAIL PERSONALISATION
# ---------------------------------------------------------------------------



# ---------------------------------------------------------------------------
# CSV BUILDER
# ---------------------------------------------------------------------------

def _build_csv(leads: list[dict]) -> bytes:
    output = io.StringIO()
    fieldnames = [
        "full_name",
        "company",
        "title",
        "email",
        "phone",
        "website",
        "location",
        "platform",
        "personalised_email",
    ]
    writer = csv.DictWriter(output, fieldnames=fieldnames, extrasaction="ignore")
    writer.writeheader()
    for lead in leads:
        writer.writerow(lead)
    return output.getvalue().encode("utf-8")


# ---------------------------------------------------------------------------
# DRIP SENDING
# ---------------------------------------------------------------------------

def _is_within_sending_window() -> bool:
    now_est = datetime.now(EST)
    return SEND_HOUR_START <= now_est.hour < SEND_HOUR_END


async def _drip_send(
    leads: list[dict],
    subject: str,
    campaign_name: str,
) -> None:
    pending = [l for l in leads if l.get("email") and l.get("email") != "no_email"]
    total = len(pending)
    sent_count = 0

    logger.info("Drip send starting — %d leads to send", total)

    while pending:
        if not _is_within_sending_window():
            now_est = datetime.now(EST)
            logger.info(
                "Outside sending window (%s EST) — waiting 15 minutes before checking again",
                now_est.strftime("%H:%M"),
            )
            await asyncio.sleep(900)
            continue

        batch = pending[:MAX_PER_HOUR]
        pending = pending[MAX_PER_HOUR:]

        logger.info(
            "Sending batch of %d emails (%d remaining after this batch)",
            len(batch),
            len(pending),
        )

        await send_campaign_emails(
            leads=batch,
            subject=subject,
            html_body="",
            slack_client=slack_client,
             campaign_name=campaign_name,
        )

        sent_count += len(batch)

        if pending:
            logger.info("Batch sent. Waiting 1 hour before next batch.")
            await asyncio.sleep(3600)

    logger.info("Drip send complete — %d/%d emails sent", sent_count, total)


# ---------------------------------------------------------------------------
# MAIN CAMPAIGN LAUNCH
# ---------------------------------------------------------------------------

async def launch(
    db: Session,
    name: str,
    offer_url: Optional[str],
    offer_text: Optional[str],
    subject: str,
    max_leads: int = 300,
) -> dict:
    logger.info("=== CAMPAIGN LAUNCH: %s ===", name)

    # --- Step 1: Analyse offer ---
    logger.info("Step 1: Analysing offer...")
    analysis = await analyse_offer(
        offer_text=offer_text,
        offer_url=offer_url,
    )
    icp = analysis.get("icp_summary", "business owner")
    platform = analysis.get("platform", "google_maps")
    locations = analysis.get("locations", ["United States"])
    actor_id = analysis.get("actor_id")

    logger.info("ICP: %s | Platform: %s | Locations: %s", icp, platform, locations)

    # --- Step 2: Scrape leads ---
    logger.info("Step 2: Scraping leads from %s...", platform)
    leads = await scrape_leads(
        platform=platform,
        icp=icp,
        locations=locations,
        max_leads=max_leads,
    )

    if not leads:
        logger.warning("No leads found — aborting campaign")
        return {"ok": False, "error": "No leads found for this ICP and platform"}

    logger.info("Found %d leads", len(leads))

    # --- Step 3: Personalise emails ---
    logger.info("Step 3: Personalising emails for %d leads...", len(leads))
    campaign_context = offer_text or f"Offer from {offer_url}"

    for lead in leads:
        try:
            personalised = await personalise_email(lead, campaign_context)
            lead["personalised_email"] = personalised
        except Exception as e:
            logger.warning("Failed to personalise email for %s: %s", lead.get("company"), e)
            lead["personalised_email"] = ""

    # --- Step 4: Build CSV ---
    logger.info("Step 4: Building CSV...")
    csv_bytes = _build_csv(leads)

    # --- Step 5: Send to Slack for approval ---
    logger.info("Step 5: Sending to Slack for approval...")
    await slack_client.upload_file_for_approval(
        channel=settings.slack_approval_channel,
        filename=f"{name}_leads.csv",
        file_bytes=csv_bytes,
        title=f"Campaign: {name}",
        message=(
            f":rocket: *New campaign ready for approval*\n"
            f"*Campaign:* {name}\n"
            f"*ICP:* {icp}\n"
            f"*Platform:* {platform}\n"
            f"*Leads found:* {len(leads)}\n"
            f"*Sending window:* 9am-5pm EST at max 40/hour\n\n"
            f"Review the CSV above then click *Approve* to start sending."
        ),
        approve_action_id=f"approve_campaign_{name}",
        metadata={
            "leads": leads,
            "subject": subject,
            "campaign_name": name,
        },
    )

    logger.info("Campaign sent to Slack — waiting for approval")

    return {
        "ok": True,
        "campaign": name,
        "icp": icp,
        "platform": platform,
        "lead_count": len(leads),
        "status": "pending_approval",
    }


# ---------------------------------------------------------------------------
# APPROVAL HANDLER
# ---------------------------------------------------------------------------

async def handle_approval(
    leads: list[dict],
    subject: str,
    campaign_name: str,
) -> None:
    logger.info("Campaign '%s' approved — starting drip send", campaign_name)

    await slack_client.post_alert(
        channel=settings.slack_alerts_channel,
        text=(
            f":white_check_mark: *{campaign_name}* approved.\n"
            f"Drip send starting — 40 emails/hour between 9am-5pm EST."
        ),
    )

    asyncio.create_task(
 _drip_send(leads=leads, subject=subject, campaign_name=campaign_name)
    )


# ---------------------------------------------------------------------------
# CLAY ENRICHMENT HANDLER
# ---------------------------------------------------------------------------

async def handle_clay_enrichment(payload: dict, db: Session) -> dict:
    email = (payload.get("email") or "").lower()
    if not email:
        return {"ok": False, "error": "missing email"}

    lead = db.query(Lead).filter(Lead.email == email).first()
    if not lead:
        logger.warning("Clay enrichment for unknown lead: %s", email)
        return {"ok": True, "unknown_lead": True}

    existing = dict(lead.enrichment or {})
    for k, v in payload.items():
        if k in ("email",):
            continue
        if v is not None and v != "":
            existing[k] = v

    lead.enrichment = existing
    db.commit()
    logger.info("Merged %d clay fields into lead %s", len(payload) - 1, lead.id)
    return {"ok": True, "lead_id": lead.id, "fields_merged": len(payload) - 1}


# ---------------------------------------------------------------------------
# EMAIL EVENT HANDLER
# ---------------------------------------------------------------------------

async def handle_email_event(
    event: str,
    payload: dict,
    db: Session,
) -> dict:
    if event in ("EMAIL_OPEN", "open"):
        return await _handle_open(payload, db)
    if event in ("EMAIL_LINK_CLICK", "click"):
        return await _handle_click(payload, db)
    if event in ("EMAIL_REPLY", "reply"):
        return await _handle_reply(payload, db)
    if event in ("LEAD_UNSUBSCRIBED", "unsubscribe"):
        return await _handle_unsubscribe(payload, db)

    return {"ok": True, "ignored": event}


def _find_lead(db: Session, email: str):
    return db.query(Lead).filter(Lead.email == email).first()


def _brand_for(lead):
    return lead.campaign.brand if lead.campaign else None


def _approvals_channel(brand) -> str:
    if brand and brand.slack_channel:
        return brand.slack_channel
    return settings.slack_approval_channel


async def _handle_open(payload: dict, db: Session) -> dict:
    lead = _find_lead(db, payload.get("to_email", ""))
    if not lead:
        return {"ok": True, "unknown_lead": True}
    engagement_scorer.apply_event(lead, "open")
    db.commit()
    return {"ok": True, "score": lead.engagement_score}


async def _handle_click(payload: dict, db: Session) -> dict:
    lead = _find_lead(db, payload.get("to_email", ""))
    if not lead:
        return {"ok": True, "unknown_lead": True}
    engagement_scorer.apply_event(lead, "click")
    db.commit()
    return {"ok": True, "score": lead.engagement_score}


async def _handle_unsubscribe(payload: dict, db: Session) -> dict:
    lead = _find_lead(db, payload.get("to_email", ""))
    if not lead:
        return {"ok": True, "unknown_lead": True}
    engagement_scorer.apply_event(lead, "reply", ReplyIntent.UNSUBSCRIBE)
    db.commit()
    await slack_client.post_alert(
        channel=settings.slack_alerts_channel,
        text=(
            f":no_entry: [{lead.campaign.brand.name if lead.campaign and lead.campaign.brand else 'Campaign'}] "
            f"{lead.full_name or lead.email} unsubscribed."
        ),
    )
    return {"ok": True, "unsubscribed": True}


async def _handle_reply(payload: dict, db: Session) -> dict:
    import json

    lead_email = payload.get("from_email") or payload.get("lead_email", "")
    reply_body = payload.get("reply_message", "") or payload.get("body", "")
    original_outreach = payload.get("original_message", "")

    lead = _find_lead(db, lead_email)
    if not lead:
        logger.warning("Reply from unknown lead: %s", lead_email)
        return {"ok": True, "unknown_lead": True}

    brand = _brand_for(lead)
    if not brand:
        return {"ok": False, "error": "lead missing brand"}

    verification_prompt = f"""
The lead on our list is: {lead.full_name} ({lead_email})
The reply came from email: {lead_email}
Reply content: {reply_body[:500]}

Confirm in one sentence whether this reply appears to be from {lead.full_name}.
Then classify the intent as one of: interested, not_now, question,
out_of_office, unsubscribe, other.
Respond in JSON: {{"name_match": true/false, "intent": "..."}}
"""
    verification_raw = await groq_client.complete(
        system="You are a lead verification assistant. Respond only in JSON.",
        user=verification_prompt,
        max_tokens=100,
        temperature=0.1,
    )

    try:
        verification = json.loads(verification_raw.strip())
    except Exception:
        verification = {"name_match": True, "intent": "other"}

    intent_str = verification.get("intent", "other")
    name_match = verification.get("name_match", True)

    try:
        intent = ReplyIntent(intent_str)
    except ValueError:
        intent = ReplyIntent.OTHER

    reply = Reply(
        lead_id=lead.id,
        body=reply_body,
        intent=intent,
        thread=[{"from": lead_email, "body": reply_body}],
    )
    db.add(reply)
    db.flush()

    engagement_scorer.apply_event(lead, "reply", intent)

    if intent == ReplyIntent.OUT_OF_OFFICE:
        db.commit()
        return {"ok": True, "skipped": "out_of_office"}

    if intent == ReplyIntent.UNSUBSCRIBE:
        db.commit()
        await slack_client.post_alert(
            channel=settings.slack_alerts_channel,
            text=(
                f":no_entry: [{brand.name}] "
                f"{lead.full_name or lead_email} unsubscribed."
            ),
        )
        return {"ok": True, "unsubscribed": True}

    campaign_context = (
        lead.campaign.variants[0].get("email_body", "")
        if lead.campaign else ""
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

    draft_row = Draft(
        reply_id=reply.id,
        draft_text=draft_text,
        status=DraftStatus.PENDING,
    )
    db.add(draft_row)
    db.flush()

    blocks = slack_client.build_approval_blocks(
        lead_name=lead.full_name or lead_email,
        lead_company=lead.company or "",
        lead_email=lead_email,
        campaign_name=f"[{brand.name}] {lead.campaign.name}" if lead.campaign else brand.name,
        intent=intent.value,
        intent_emoji=intent_classifier.INTENT_EMOJI.get(intent, ":speech_balloon:"),
        incoming_message=reply_body[:500],
        draft_text=draft_text,
        draft_id=draft_row.id,
        name_match_warning="" if name_match else ":warning: Name mismatch — verify this is actually from the lead on your list.",
    )

    ts = await slack_client.post_approval(
        _approvals_channel(brand), blocks
    )
    draft_row.slack_message_ts = ts
    db.commit()

    return {
        "ok": True,
        "brand": brand.slug,
        "draft_id": draft_row.id,
        "intent": intent.value,
        "name_match": name_match,
    }


# ---------------------------------------------------------------------------
# Singleton instance
# ---------------------------------------------------------------------------
orchestrator = type("Orchestrator", (), {
    "launch": staticmethod(launch),
    "handle_approval": staticmethod(handle_approval),
    "handle_clay_enrichment": staticmethod(handle_clay_enrichment),
    "handle_email_event": staticmethod(handle_email_event),
})()