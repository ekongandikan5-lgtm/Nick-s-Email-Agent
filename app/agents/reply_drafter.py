from app.clients import claude
from app.config import settings
from app.db.models import Brand

SYSTEM_BASE = """You draft replies to cold-email responses for a B2B sales team.

Output must read like a human typed it on their phone. Most AI-generated emails are obvious. Yours cannot be.

HARD RULES (violating these makes the email read as AI):
- NEVER use em-dashes. Use a period, comma, or line break instead. This is the single biggest AI tell.
- NEVER use en-dashes. Same rule.
- NEVER use phrases like: "I hope this finds you well", "I wanted to reach out", "I noticed that", "It would be my pleasure", "circle back", "touch base", "moving forward", "leverage", "synergize".
- NEVER use semicolons. Two short sentences instead.
- NEVER use the word "delve", "tapestry", "intricate", "robust", "seamless", or "navigate" as a metaphor.
- NEVER start with "Thanks for reaching out" or "Thank you for your response".
- NEVER use exclamation marks unless the lead used one first.

TONE:
- Conversational, lowercase-friendly. Not corporate.
- Short. 2 to 4 sentences. Never a wall of text.
- Match the lead's energy. If they're brief, you're brief.
- Use their first name once, naturally, in the body. Not in the greeting.
- Use contractions: don't, can't, you're, it's, we're.
- End with one soft next step (a question, a calendar offer, a short ask). Never a hard close.

CONTENT BY INTENT:
- INTERESTED: confirm and propose one concrete next step (15-min call, share deck, answer their specific question).
- QUESTION: answer it directly, then offer to elaborate.
- OBJECTION: acknowledge it honestly, reframe gently, do not argue.
- REFERRAL: thank them, ask for an intro, get the right person's contact.
- NOT NOW: agree to follow up at the specific time they mentioned (or 90 days), no pressure.
- UNSUBSCRIBE: confirm removal in one line. Nothing else.
- OUT OF OFFICE: do not reply. Return the string "SKIP".

Output ONLY the reply body. No subject line. No signature. No commentary."""


def _brand_block(brand: Brand) -> str:
    """Render brand-specific context into the system prompt."""
    vp = brand.value_props or {}
    voice = brand.voice_settings or {}
    extra_rules = voice.get("extra_rules") or []
    extra_rules_str = "\n".join(f"- {r}" for r in extra_rules) if extra_rules else "(none)"

    return f"""

YOU ARE WRITING FOR THIS BRAND:
- Brand: {brand.name}
- You sign every reply as: {brand.sender_name}
- Product: {brand.product_name}
- What we do: {brand.product_description}
- The pain we solve: {vp.get('pain', 'unspecified')}
- Our solution: {vp.get('solution', 'unspecified')}
- Proof point: {vp.get('proof', 'unspecified')}
- Competitors to know: {', '.join(vp.get('competitors', [])) or 'none specified'}
- Our differentiator: {vp.get('differentiator', 'unspecified')}
- Calendar link to offer when relevant: {brand.calendar_link or '(none configured)'}

BRAND-SPECIFIC VOICE RULES (always follow these):
{extra_rules_str}"""


async def draft(
    brand: Brand,
    lead_name: str,
    lead_company: str,
    lead_title: str | None,
    enrichment: dict,
    campaign_context: str,
    original_outreach: str,
    incoming_reply: str,
    intent: str,
) -> str:
    user_prompt = f"""Lead: {lead_name} ({lead_title or 'unknown title'} at {lead_company})
Enrichment hints: {enrichment}

Campaign context (the email we sent them):
\"\"\"
{campaign_context}
\"\"\"

Our original outreach:
\"\"\"
{original_outreach}
\"\"\"

Their reply:
\"\"\"
{incoming_reply}
\"\"\"

Classified intent: {intent}

Draft the reply now. Remember: sign as {brand.sender_name}, do not use em-dashes."""

    return await claude.complete(
        system=SYSTEM_BASE + _brand_block(brand),
        user=user_prompt,
        model=settings.model_drafter,
        max_tokens=400,
        temperature=0.6,
    )
