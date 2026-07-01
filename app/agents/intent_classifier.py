import json

from app.clients import claude
from app.config import settings
from app.db.models import ReplyIntent

INTENT_EMOJI = {
    ReplyIntent.INTERESTED: ":fire:",
    ReplyIntent.QUESTION: ":question:",
    ReplyIntent.OBJECTION: ":warning:",
    ReplyIntent.REFERRAL: ":busts_in_silhouette:",
    ReplyIntent.NOT_NOW: ":hourglass:",
    ReplyIntent.UNSUBSCRIBE: ":no_entry:",
    ReplyIntent.OUT_OF_OFFICE: ":palm_tree:",
    ReplyIntent.OTHER: ":speech_balloon:",
}

SYSTEM = """You classify cold-email replies into one of these intents:

- interested: positive signal, wants to learn more, asks for pricing/demo/meeting
- question: asks a clarifying question but hasn't committed
- objection: raises concern (cost, timing, fit, already using competitor)
- referral: forwards to a colleague or names someone else to contact
- not_now: polite "circle back later" or "not a priority right now"
- unsubscribe: asks to stop, remove, opt-out, or expresses irritation
- out_of_office: auto-reply OOO/vacation
- other: doesn't fit above

Return STRICT JSON: {"intent": "<one_of_above>", "confidence": 0.0-1.0, "rationale": "one sentence"}
No prose outside the JSON object."""


async def classify(reply_body: str) -> dict:
    raw = await claude.complete(
        system=SYSTEM,
        user=f"Reply:\n\n{reply_body}",
        model=settings.model_classifier,
        max_tokens=200,
        temperature=0.0,
    )
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return {"intent": "other", "confidence": 0.0, "rationale": "failed to parse model output"}
