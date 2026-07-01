"""
End-to-end campaign launcher.

Flow:
  1. Pull leads from Apollo using filters
  2. Push to Clay for waterfall enrichment
  3. Persist leads locally
  4. Create Smartlead campaign + sequence with A/B variants
  5. Upload leads to Smartlead
  6. Start campaign

Designed for batches of 100-1000 leads. Larger lists should be split.
"""

import logging

from sqlalchemy.orm import Session

from app.config import settings
from app.clients.apify_client import scrape_leads
from app.agents.offer_analyst import analyse_offer
from app.agents.email_personaliser import personalise_email
from app.db.models import Campaign, Lead, LeadStatus

logger = logging.getLogger(__name__)


async def launch_campaign(
    db: Session,
    name: str,
    offer_url: str | None = None,
    offer_text: str | None = None,
    apify_filters: dict = {},
    variants: list[dict] = [],
    max_leads: int = 300,
) -> Campaign:
    """
    variants: list of {subject, email_body} — Smartlead rotates these for A/B testing.
    apollo_filters: {titles, industries, company_size, locations}
    """
   # 1. Analyse offer to get ICP and platform
    analysis = await analyse_offer(
        offer_text=offer_text,
        offer_url=offer_url,
    )
    icp = analysis.get("icp_summary", "business owner")
    platform = analysis.get("platform", "google_maps")
    locations = analysis.get("locations", ["United States"])

     # 2. Scrape leads via Apify
    leads = await scrape_leads(
        platform=platform,
        icp=icp,
        locations=locations,
        max_leads=max_leads,
    )

    # 2b. Personalise each lead's email with Groq
    campaign_context = offer_text or f"Offer from {offer_url}"
    for lead in leads:
        try:
            lead["personalised_email"] = await personalise_email(lead, campaign_context)
        except Exception as e:
            logger.warning("Failed to personalise email for %s: %s", lead.get("company"), e)
            lead["personalised_email"] = ""

    # 3. Create campaign locally
    from app.db.models import Brand
    brand = db.query(Brand).first()
    if not brand:
        brand = Brand(
        name="Default",
        slug="default",
       sender_name=settings.gmail_sender_name,
        sender_email=settings.gmail_address,
        sender_signature=None,
        calendar_link=None,
        product_name="Default Product",
        product_description="Default product description",
        value_props={},
        voice_settings={},
        slack_channel=None,
        smartlead_account_id=None,
    )
        db.add(brand)
        db.flush()

    campaign = Campaign(
        name=name,
        brand_id=brand.id,
        apollo_search_params=apify_filters,
        variants=variants,
       
    )
    db.add(campaign)
    db.flush()

    # 4. Persist leads locally
# 4. Persist leads locally
    for p in leads:
        lead = Lead(
            email=p.get("email", "no_email"),
            full_name=p.get("full_name", ""),
            company=p.get("company", ""),
            title=p.get("title", ""),
            enrichment={
                "website": p.get("website", ""),
                "phone": p.get("phone", ""),
                "location": p.get("location", ""),
                "platform": p.get("platform", ""),
                "personalised_email": p.get("personalised_email", ""),
            },
            campaign_id=campaign.id,
        )
        db.add(lead)

    db.commit()
    try:
        db.refresh(campaign)
    except Exception:
        pass
    logger.info("campaign launched: %s with %d leads", name, len(leads))
    from app.clients import slack as slack_client
    from app.config import settings
    import io, csv

    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=["full_name","company","email","phone","website","location","platform","personalised_email"])
    writer.writeheader()
    for lead in leads:
        writer.writerow({
            "full_name": lead.get("full_name",""),
            "company": lead.get("company",""),
            "email": lead.get("email",""),
            "phone": lead.get("phone",""),
            "website": lead.get("website",""),
            "location": lead.get("location",""),
            "platform": lead.get("platform",""),
            "personalised_email": lead.get("personalised_email",""),
        })
    csv_bytes = output.getvalue().encode("utf-8")

    await slack_client.upload_file_for_approval(
        channel=settings.slack_approval_channel,
        filename=f"{name}_leads.csv",
        file_bytes=csv_bytes,
        title=f"Campaign: {name}",
        message=(
            f":rocket: *New campaign ready for approval*\n"
            f"*Campaign:* {name}\n"
            f"*Leads found:* {len(leads)}\n"
            f"Review the CSV then click *Approve* to start sending."
        ),
        approve_action_id=f"approve_campaign_{name}",
        metadata={"campaign_id": campaign.id, "subject": variants[0].get('subject','') if variants else '', "campaign_name": name},
    )
    return campaign