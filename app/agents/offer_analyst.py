import logging
from app.clients import groq_client

logger = logging.getLogger(__name__)

OFFER_ANALYST_SYSTEM = """
You are an expert marketing analyst.
Given an offer description or URL, identify:
1. The ideal customer profile (ICP) — who is this offer for?
2. The best platform to find them — always use google_maps
3. The best locations to target (US cities or states)

Respond only in JSON with this exact structure:
{
    "icp_summary": "short description of ideal customer",
    "platform": "google_maps",
    "locations": ["New York", "Los Angeles", "Chicago"],
    "actor_id": null
}
"""


async def analyse_offer(
    offer_text: str = None,
    offer_url: str = None,
) -> dict:
    if not offer_text and not offer_url:
        logger.warning("No offer text or URL provided — using defaults")
        return {
            "icp_summary": "small business owner",
            "platform": "google_maps",
            "locations": ["United States"],
            "actor_id": None,
        }

    user_message = f"""
Analyse this offer and return the ICP, best platform, and target locations.

Offer URL: {offer_url or 'Not provided'}
Offer description: {offer_text or 'Not provided'}
"""

    import json
    raw = await groq_client.complete(
        system=OFFER_ANALYST_SYSTEM,
        user=user_message,
        max_tokens=300,
        temperature=0.2,
    )

    try:
        clean = raw.strip().replace("```json", "").replace("```", "")
        result = json.loads(clean)
        logger.info("Offer analysis: %s", result)
        return result
    except Exception as e:
        logger.warning("Failed to parse offer analysis: %s — using defaults", e)
        return {
            "icp_summary": "small business owner",
            "platform": "google_maps",
            "locations": ["United States"],
            "actor_id": None,
        }