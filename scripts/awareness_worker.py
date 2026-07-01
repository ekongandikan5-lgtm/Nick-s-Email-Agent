"""
Background worker: promotes engaged leads into the brand's awareness sequence.

How it works
------------
- Polls the DB every WORKER_INTERVAL seconds
- Finds leads with status=ENGAGED (set by the engagement scorer when score >= threshold)
- For each: builds render_vars from brand.value_props + lead.enrichment,
  calls awareness.enroll_lead which pushes them into Smartlead's awareness campaign,
  flips lead.status to AWARENESS

Run locally:
    python -m scripts.awareness_worker

Run on Railway: defined in Procfile as the `worker:` process.

NOTE: each Brand needs an `awareness_campaign_id` for this to do real work.
Until you add that column, the worker just logs candidates and skips enrollment.
"""

import asyncio
import logging
import os

from app.agents import awareness
from app.db.models import Brand, Lead, LeadStatus
from app.db.session import SessionLocal

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
log = logging.getLogger("awareness_worker")

INTERVAL = int(os.getenv("WORKER_INTERVAL", "300"))  # 5 min


def render_vars_for(brand: Brand, lead: Lead) -> dict:
    """Build the Jinja vars an awareness email template expects."""
    vp = brand.value_props or {}
    first = (lead.full_name or "there").split(" ")[0]
    competitors = vp.get("competitors") or []
    return {
        "first_name": first,
        "company": lead.company or "your company",
        "title_role_group": (lead.title or "ops").lower().split(" ")[0],
        "pain_point_one_sentence": vp.get("pain", ""),
        "pain_point_short": (vp.get("pain", "") or "").split(".")[0][:80],
        "product_name": brand.product_name,
        "loom_link": (brand.value_props or {}).get("loom_link", "https://loom.com/your-link"),
        "social_proof_one_line": vp.get("proof", ""),
        "similar_company": vp.get("similar_company", "a similar company"),
        "similar_company_descriptor": vp.get("similar_company_descriptor", "a peer in your space"),
        "metric_one": vp.get("metric_one", ""),
        "metric_two": vp.get("metric_two", ""),
        "metric_three": vp.get("metric_three", ""),
        "case_study_link": vp.get("case_study_link", "#"),
        "calendar_link": brand.calendar_link or "#",
        "competitor": competitors[0] if competitors else "the alternative",
        "competitor_differentiator_one_line": vp.get("differentiator", ""),
        "pricing_or_pilot_offer": vp.get("pricing_or_pilot_offer", "30-day paid pilot, refund if it doesn't move the metric"),
        "cost_of_inaction_one_line": vp.get("cost_of_inaction_one_line", ""),
        "single_best_resource": vp.get("single_best_resource", "our playbook"),
        "resource_link": vp.get("resource_link", "#"),
        "sender_first_name": (brand.sender_name or "").split(" ")[0],
    }


async def tick() -> int:
    """One pass. Returns count of leads enrolled."""
    db = SessionLocal()
    try:
        engaged = db.query(Lead).filter(Lead.status == LeadStatus.ENGAGED).all()
        if not engaged:
            return 0
        log.info("found %d engaged leads", len(engaged))
        enrolled = 0
        for lead in engaged:
            if not lead.campaign or not lead.campaign.brand:
                log.warning("lead %s has no brand, skipping", lead.id)
                continue
            brand = lead.campaign.brand

            # Each Brand should eventually have its own awareness_campaign_id column.
            # For now we pull it from voice_settings.awareness_campaign_id as a stopgap.
            awareness_campaign_id = (brand.voice_settings or {}).get("awareness_campaign_id")
            if not awareness_campaign_id:
                log.warning(
                    "brand %s has no awareness_campaign_id in voice_settings, skipping lead %s",
                    brand.slug, lead.id,
                )
                continue

            try:
                await awareness.enroll_lead(
                    lead=lead,
                    awareness_campaign_id=int(awareness_campaign_id),
                    render_vars=render_vars_for(brand, lead),
                )
                db.commit()
                enrolled += 1
                log.info("enrolled lead %s in awareness for brand %s", lead.id, brand.slug)
            except Exception as e:
                log.exception("failed to enroll lead %s: %s", lead.id, e)
                db.rollback()
        return enrolled
    finally:
        db.close()


async def main() -> None:
    log.info("awareness worker started, interval=%ds", INTERVAL)
    while True:
        try:
            n = await tick()
            if n:
                log.info("tick complete: enrolled %d leads", n)
        except Exception as e:
            log.exception("tick failed: %s", e)
        await asyncio.sleep(INTERVAL)


if __name__ == "__main__":
    asyncio.run(main())
