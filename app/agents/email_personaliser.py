"""
Shared email personalisation logic.
Used by both campaign_launcher.py (initial launch) and orchestrator.py
(if/when it builds its own personalisation flow), so personalisation
logic lives in exactly one place.
"""

from app.clients import groq_client

PERSONALISATION_SYSTEM = """
You are an expert cold email copywriter.
Write a short, natural, personalised cold email for a single lead.
The email should feel like it was written specifically for them — not a template.
Use their business name, industry, and location naturally in the opening line.
Keep it under 120 words. No subject line. No sign-off. Just the email body.
Do not use placeholders like [NAME] or [COMPANY].
"""


async def personalise_email(
    lead: dict,
    campaign_context: str,
) -> str:
    user_message = f"""
Lead details:
- Business name: {lead.get('company', 'their business')}
- Contact name: {lead.get('full_name', '')}
- Industry/Category: {lead.get('title', '')}
- Location: {lead.get('location', '')}
- Website: {lead.get('website', '')}
- Platform found on: {lead.get('platform', '')}

Campaign offer:
{campaign_context}

Write a personalised cold email body for this lead.
Open with something specific to their business or industry,
like "I was looking for people in [industry] in [location] and came across [business name]."
"""
    return await groq_client.complete(
        system=PERSONALISATION_SYSTEM,
        user=user_message,
        max_tokens=300,
        temperature=0.7,
    )