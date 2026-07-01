"""
Slack interactive component handler.

Slack sends a form-encoded POST to a single endpoint when buttons are clicked
or modals are submitted. We dispatch on payload['type'] and the action_id.
"""

import hashlib
import hmac
import json
import logging
import time
from datetime import datetime

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from sqlalchemy.orm import Session

from app.clients import slack, smartlead
from app.config import settings
from app.db.models import Draft, DraftStatus, Lead
from app.db.session import get_db

logger = logging.getLogger(__name__)
router = APIRouter()


def _verify_slack(request: Request, raw_body: bytes) -> None:
    """Verify Slack signature. https://api.slack.com/authentication/verifying-requests-from-slack"""
    if not settings.slack_signing_secret:
        return  # local dev shortcut
    ts = request.headers.get("X-Slack-Request-Timestamp", "")
    sig = request.headers.get("X-Slack-Signature", "")
    if abs(time.time() - int(ts or 0)) > 60 * 5:
        raise HTTPException(status_code=401, detail="stale slack signature")
    basestring = f"v0:{ts}:{raw_body.decode()}"
    expected = (
        "v0="
        + hmac.new(
            settings.slack_signing_secret.encode(),
            basestring.encode(),
            hashlib.sha256,
        ).hexdigest()
    )
    if not hmac.compare_digest(expected, sig):
        raise HTTPException(status_code=401, detail="bad slack signature")

@router.post("/events")
async def slack_events(request: Request):
    """Handles Slack URL verification challenge."""
    payload = await request.json()
    if payload.get("type") == "url_verification":
        return {"challenge": payload.get("challenge")}
    return {"ok": True}
@router.post("/interact")
async def slack_interact(
    request: Request,
    payload: str = Form(...),
    db: Session = Depends(get_db),
):
    raw = payload.encode()
    # _verify_slack(request, raw)  # skipped for development

    data = json.loads(payload)
    ptype = data.get("type")
    user_name = data.get("user", {}).get("username", "unknown")

    if ptype == "block_actions":
        action = data["actions"][0]
        action_id = action["action_id"]

        if action_id.startswith("approve_campaign_"):
            logger.info("Approve clicked, action_id=%s", action_id)
            value = json.loads(action["value"])
            from app.db.models import Campaign
            campaign_row = db.query(Campaign).filter(Campaign.id == value.get("campaign_id")).first()
            logger.info("campaign_row found: %s", campaign_row.id if campaign_row else None)
            if not campaign_row:
                return {"text": "Campaign not found — could not start sending."}

            leads = [
                {
                    "email": l.email,
                    "full_name": l.full_name,
                    "company": l.company,
                    "title": l.title,
                    "personalised_email": (l.enrichment or {}).get("personalised_email", ""),
                    **(l.enrichment or {}),
                }
                for l in campaign_row.leads
            ]

        from app.orchestrator import handle_approval
        import asyncio

        async def _run_approval():
                try:
                    await handle_approval(
                        leads=leads,
                        subject=value.get("subject", ""),
                        campaign_name=value.get("campaign_name", ""),
                    )
                except Exception as e:
                    logger.exception("handle_approval failed: %s", e)

        logger.info("Creating drip send task for campaign %s", value.get("campaign_name"))
        asyncio.create_task(_run_approval())
        return {"text": "Campaign approved! Drip send starting."}
    
        draft_id = int(action["value"])
        draft = db.query(Draft).filter(Draft.id == draft_id).first()
        if not draft:
            return {"text": "Draft not found"}

        if action_id == "approve_draft":
            return await _approve(draft, user_name, data, db)
        if action_id == "discard_draft":
            return await _discard(draft, user_name, data, db)
        if action_id == "edit_draft":
            return await _open_edit_modal(draft, data)

    if ptype == "view_submission":
        # User submitted the edit modal
        return await _handle_edit_submit(data, db)

    return {"ok": True}


async def _approve(draft: Draft, user: str, payload: dict, db: Session):
    draft.status = DraftStatus.APPROVED
    draft.approver = user
    draft.decided_at = datetime.utcnow()
    draft.final_text = draft.final_text or draft.draft_text

    lead = draft.reply.lead
    campaign = lead.campaign
    if campaign and campaign.smartlead_campaign_id:
        client = smartlead.SmartleadClient()
        try:
            await client.reply_to_lead(
                campaign_id=int(campaign.smartlead_campaign_id),
                email_stats_id=draft.reply.smartlead_message_id or "",
                reply_body=draft.final_text,
                reply_subject="Re: " + (campaign.name or ""),
            )
            draft.status = DraftStatus.SENT
        except Exception as e:
            logger.exception("smartlead reply failed: %s", e)

    db.commit()

    # Update the Slack message to reflect approval
    channel = payload["channel"]["id"]
    await slack.update_message(
        channel=channel,
        ts=draft.slack_message_ts,
        text=f":white_check_mark: Sent by {user}\n\n```{draft.final_text}```",
    )
    return {"ok": True}


async def _discard(draft: Draft, user: str, payload: dict, db: Session):
    draft.status = DraftStatus.DISCARDED
    draft.approver = user
    draft.decided_at = datetime.utcnow()
    db.commit()
    await slack.update_message(
        channel=payload["channel"]["id"],
        ts=draft.slack_message_ts,
        text=f":x: Discarded by {user}",
    )
    return {"ok": True}


async def _open_edit_modal(draft: Draft, payload: dict):
    """Open a Slack modal pre-filled with the draft so the team can edit before sending."""
    client = slack.get_client()
    await client.views_open(
        trigger_id=payload["trigger_id"],
        view={
            "type": "modal",
            "callback_id": "edit_draft_modal",
            "private_metadata": json.dumps(
                {
                    "draft_id": draft.id,
                    "channel": payload["channel"]["id"],
                    "ts": draft.slack_message_ts,
                }
            ),
            "title": {"type": "plain_text", "text": "Edit reply"},
            "submit": {"type": "plain_text", "text": "Send"},
            "close": {"type": "plain_text", "text": "Cancel"},
            "blocks": [
                {
                    "type": "input",
                    "block_id": "reply_block",
                    "label": {"type": "plain_text", "text": "Reply"},
                    "element": {
                        "type": "plain_text_input",
                        "action_id": "reply_text",
                        "multiline": True,
                        "initial_value": draft.draft_text,
                    },
                }
            ],
        },
    )
    return {"ok": True}


async def _handle_edit_submit(payload: dict, db: Session):
    meta = json.loads(payload["view"]["private_metadata"])
    draft_id = meta["draft_id"]
    channel = meta["channel"]
    ts = meta["ts"]
    user = payload["user"]["username"]
    new_text = payload["view"]["state"]["values"]["reply_block"]["reply_text"]["value"]

    draft = db.query(Draft).filter(Draft.id == draft_id).first()
    if not draft:
        return {"response_action": "errors", "errors": {"reply_block": "draft not found"}}

    draft.final_text = new_text
    draft.status = DraftStatus.EDITED
    draft.approver = user
    draft.decided_at = datetime.utcnow()

    lead = draft.reply.lead
    campaign = lead.campaign
    if campaign and campaign.smartlead_campaign_id:
        client = smartlead.SmartleadClient()
        try:
            await client.reply_to_lead(
                campaign_id=int(campaign.smartlead_campaign_id),
                email_stats_id=draft.reply.smartlead_message_id or "",
                reply_body=new_text,
                reply_subject="Re: " + (campaign.name or ""),
            )
            draft.status = DraftStatus.SENT
        except Exception as e:
            logger.exception("smartlead reply (edited) failed: %s", e)

    db.commit()

    await slack.update_message(
        channel=channel,
        ts=ts,
        text=f":pencil2: Edited and sent by {user}\n\n```{new_text}```",
    )
    return {"response_action": "clear"}
@router.post("/events")
async def slack_events(request: Request):
    """Handles Slack URL verification challenge."""
    payload = await request.json()
    if payload.get("type") == "url_verification":
        return {"challenge": payload.get("challenge")}
    return {"ok": True}