import logging

from anthropic import AsyncAnthropic

from app.config import settings

logger = logging.getLogger(__name__)
_client: AsyncAnthropic | None = None


def get_client() -> AsyncAnthropic:
    global _client
    if _client is None:
        _client = AsyncAnthropic(api_key=settings.anthropic_api_key)
    return _client


def _stub_response(system: str, user: str) -> str:
    """Predictable stub when no ANTHROPIC_API_KEY is set, so the loop is testable."""
    if "classify" in system.lower():
        # Crude keyword match for intent
        text = user.lower()
        if any(w in text for w in ("unsubscribe", "remove me", "stop emailing", "opt out")):
            intent = "unsubscribe"
        elif any(w in text for w in ("interested", "tell me more", "pricing", "demo", "call")):
            intent = "interested"
        elif any(w in text for w in ("out of office", "vacation", "ooo")):
            intent = "out_of_office"
        elif "?" in text:
            intent = "question"
        elif any(w in text for w in ("not now", "later", "next quarter")):
            intent = "not_now"
        else:
            intent = "other"
        return f'{{"intent": "{intent}", "confidence": 0.7, "rationale": "stub keyword match"}}'
    # Draft fallback (stub when no Anthropic key set)
    return (
        "hey, thanks for getting back. happy to share more on this. "
        "got 15 min this week for a quick call? otherwise i can send over a short loom.\n\n[stub draft]"
    )


async def complete(
    system: str,
    user: str,
    model: str | None = None,
    max_tokens: int = 1024,
    temperature: float = 0.4,
) -> str:
    if not settings.claude_enabled:
        logger.info("[DRY-RUN claude.complete] returning stub")
        return _stub_response(system, user)
    client = get_client()
    resp = await client.messages.create(
        model=model or settings.model_drafter,
        max_tokens=max_tokens,
        temperature=temperature,
        system=system,
        messages=[{"role": "user", "content": user}],
    )
    parts = [b.text for b in resp.content if getattr(b, "type", None) == "text"]
    return "".join(parts).strip()
