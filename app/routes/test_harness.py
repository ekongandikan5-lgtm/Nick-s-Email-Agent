"""
Mock end-to-end test harness.

POST /test/seed       -> creates a fake Brand + Campaign + Lead (idempotent)
POST /test/reply      -> simulates a Smartlead reply webhook on the fake lead
GET  /test/drafts     -> lists all drafts (so you can see what Claude produced)
POST /test/approve    -> simulates clicking "Send" in Slack on a draft
GET  /test/scenarios  -> canned scenarios you can POST to /test/reply
"""

from datetime import datetime

from fastapi import APIRouter, Body, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db.models import Brand, BrandRole, BrandUser, Campaign, Draft, DraftStatus, Lead, LeadStatus, User
from app.db.session import get_db
from app.routes.auth import current_user
from app.routes.webhooks import _handle_reply

router = APIRouter()

FAKE_LEAD_EMAIL = "jane.doe@acmecorp-test.com"
FAKE_CAMPAIGN_NAME = "TEST: Q3 RevOps outbound"
FAKE_BRAND_SLUG = "forecastiq-test"


@router.post("/seed")
def seed(db: Session = Depends(get_db)):
    """Create a fake Brand + Campaign + Lead. Safe to call multiple times."""
    brand = db.query(Brand).filter(Brand.slug == FAKE_BRAND_SLUG).first()
    if not brand:
        brand = Brand(
            name="ForecastIQ (test)",
            slug=FAKE_BRAND_SLUG,
            sender_name="Nick",
            sender_email="nick@forecastiq-test.com",
            calendar_link="cal.com/nick/15",
            product_name="ForecastIQ",
            product_description=(
                "real-time revops forecasting tool. integrates with Salesforce, "
                "HubSpot, and Snowflake. lives in slack."
            ),
            value_props={
                "pain": "forecast variance is silently 35 to 45% off because pipeline data is updated weekly, not real time",
                "solution": "live pipeline signals plus a deal-scoring model trained on your historicals",
                "proof": "Snowflake's revops team cut variance from 38% to 9% in 6 weeks",
                "competitors": ["Clari", "Gong", "Aviso"],
                "differentiator": "we sit underneath the call layer. clari is your top of stack, we are your bottom of stack. most teams run both.",
            },
            voice_settings={
                "formality": "casual",
                "extra_rules": [
                    "never use the phrase 'enterprise-grade'",
                    "when offering a call, always link cal.com/nick/15",
                ],
            },
            slack_channel="#forecastiq-approvals",
        )
        db.add(brand)
        db.flush()

    campaign = (
        db.query(Campaign).filter(Campaign.name == FAKE_CAMPAIGN_NAME).first()
    )
    if not campaign:
        campaign = Campaign(
            brand_id=brand.id,
            name=FAKE_CAMPAIGN_NAME,
            smartlead_campaign_id="fake-sl-123",
            apollo_search_params={"titles": ["RevOps"]},
            variants=[
                {
                    "subject": "{{first_name}}, quick {{company}} question",
                    "email_body": (
                        "hey {{first_name}},\n\n"
                        "noticed {{company}} is scaling sales ops. most teams "
                        "your size hit the same forecasting wall around now.\n\n"
                        "worth a 15-min chat?\n\nNick"
                    ),
                }
            ],
        )
        db.add(campaign)
        db.flush()

    lead = db.query(Lead).filter(Lead.email == FAKE_LEAD_EMAIL).first()
    if not lead:
        lead = Lead(
            email=FAKE_LEAD_EMAIL,
            full_name="Jane Doe",
            company="Acme Corp",
            title="VP of RevOps",
            apollo_id="fake-apollo-123",
            enrichment={"linkedin_url": "https://linkedin.com/in/janedoe"},
            status=LeadStatus.CONTACTED,
            campaign_id=campaign.id,
        )
        db.add(lead)

    db.commit()
    return {
        "brand_id": brand.id,
        "brand_slug": brand.slug,
        "campaign_id": campaign.id,
        "lead_id": lead.id,
        "lead_email": lead.email,
    }


class MockReply(BaseModel):
    reply_body: str
    from_email: str = FAKE_LEAD_EMAIL
    original_message: str = (
        "hey Jane,\n\nnoticed Acme Corp is scaling sales ops. most teams "
        "your size hit the same forecasting wall around now.\n\n"
        "worth a 15-min chat?\n\nNick"
    )


@router.post("/reply")
async def simulate_reply(payload: MockReply, db: Session = Depends(get_db)):
    """Run the full pipeline: classify -> draft -> post to Slack."""
    fake_smartlead_payload = {
        "event_type": "EMAIL_REPLY",
        "from_email": payload.from_email,
        "lead_email": payload.from_email,
        "reply_message": payload.reply_body,
        "body": payload.reply_body,
        "email_stats_id": f"fake-msg-{datetime.utcnow().isoformat()}",
        "original_message": payload.original_message,
    }
    return await _handle_reply(fake_smartlead_payload, db)


@router.get("/drafts")
def list_drafts(db: Session = Depends(get_db)):
    drafts = db.query(Draft).order_by(Draft.id.desc()).limit(20).all()
    return [
        {
            "id": d.id,
            "status": d.status.value,
            "intent": d.reply.intent.value if d.reply.intent else None,
            "lead": d.reply.lead.email,
            "brand": d.reply.lead.campaign.brand.name if d.reply.lead.campaign else None,
            "draft_text": d.draft_text,
            "final_text": d.final_text,
            "approver": d.approver,
            "created_at": d.created_at.isoformat(),
        }
        for d in drafts
    ]


@router.post("/approve")
async def simulate_approve(draft_id: int = Body(..., embed=True), db: Session = Depends(get_db)):
    from app.clients import smartlead

    draft = db.query(Draft).filter(Draft.id == draft_id).first()
    if not draft:
        return {"error": "draft not found"}
    draft.status = DraftStatus.APPROVED
    draft.approver = "test-runner"
    draft.decided_at = datetime.utcnow()
    draft.final_text = draft.final_text or draft.draft_text

    campaign = draft.reply.lead.campaign
    client = smartlead.SmartleadClient()
    try:
        sl_cid = int(campaign.smartlead_campaign_id or 0)
    except ValueError:
        sl_cid = 0
    result = await client.reply_to_lead(
        campaign_id=sl_cid,
        email_stats_id=draft.reply.smartlead_message_id or "",
        reply_body=draft.final_text,
        reply_subject="Re: " + (campaign.name or ""),
    )
    draft.status = DraftStatus.SENT
    db.commit()
    return {"sent": True, "smartlead_response": result, "final_text": draft.final_text}


@router.post("/setup-demo")
async def setup_demo(
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Seed brand + campaign + lead, attach current user as owner, fire one reply.
    Lets a fresh login see the full dashboard experience in one click.
    """
    seed_result = seed(db)
    brand_id = seed_result["brand_id"]

    # Attach current user as owner of this brand
    existing = (
        db.query(BrandUser)
        .filter(BrandUser.user_id == user.id, BrandUser.brand_id == brand_id)
        .first()
    )
    if not existing:
        db.add(BrandUser(user_id=user.id, brand_id=brand_id, role=BrandRole.OWNER))
        db.commit()

    # Fire a sample reply so there's an actual draft to review
    sample = MockReply(reply_body="Hey, this is interesting. Can you send pricing and a quick comparison vs Gong?")
    await simulate_reply(sample, db)

    return {"ok": True, "brand_id": brand_id, "view_drafts": "/drafts?status=pending"}


@router.get("/scenarios")
def scenarios():
    return {
        "interested": "Hey Nick, yeah this is timely. Can you send over pricing? Also curious how you compare to Gong.",
        "question": "How does this work with Salesforce? We are on Enterprise edition.",
        "objection": "Honestly we already use HubSpot forecasting and it has been fine. Not sure we need another tool.",
        "referral": "Im not the right person for this. Try our Head of Sales, Marcus (marcus@acmecorp-test.com).",
        "not_now": "Appreciate the note but this isnt a priority for us until Q1. Circle back then?",
        "unsubscribe": "Please remove me from your list and dont email me again.",
        "out_of_office": "I am out of office until June 20 with limited email access.",
    }
