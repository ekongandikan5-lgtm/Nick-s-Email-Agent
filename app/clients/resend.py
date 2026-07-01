"""Resend client for transactional email (magic links, alerts).

Docs: https://resend.com/docs/api-reference/emails/send-email
Dry-run mode logs to stdout when RESEND_API_KEY is missing.
"""

import logging

import httpx

from app.config import settings

logger = logging.getLogger(__name__)


async def send(to: str, subject: str, body_text: str, body_html: str | None = None) -> dict:
    if not settings.email_enabled:
        logger.info("[DRY-RUN resend.send] to=%s subject=%s", to, subject)
        for line in body_text.splitlines():
            logger.info("  %s", line)
        return {"dry_run": True}

    payload = {
        "from": settings.resend_from,
        "to": [to],
        "subject": subject,
        "text": body_text,
    }
    if body_html:
        payload["html"] = body_html

    async with httpx.AsyncClient(timeout=15) as c:
        r = await c.post(
            "https://api.resend.com/emails",
            headers={
                "Authorization": f"Bearer {settings.resend_api_key}",
                "Content-Type": "application/json",
            },
            json=payload,
        )
        r.raise_for_status()
        return r.json()
