import httpx

from app.config import settings


class ClayClient:
    """
    Clay is webhook-driven for most automations: you push rows to a Clay
    table via its inbound webhook, Clay enriches them with its waterfall,
    and then Clay can push results back to your endpoint.

    Docs: https://www.clay.com/learning-hub/docs/webhooks
    """

    def __init__(self) -> None:
        self.webhook_url = settings.clay_webhook_url
        self.api_key = settings.clay_api_key

    async def push_lead(self, lead: dict) -> dict:
        """Send a lead into Clay for enrichment. Clay processes async and posts back."""
        if not self.webhook_url:
            return {"skipped": True, "reason": "CLAY_WEBHOOK_URL not configured"}
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        async with httpx.AsyncClient(timeout=30) as c:
            r = await c.post(self.webhook_url, headers=headers, json=lead)
            r.raise_for_status()
            return {"ok": True, "status": r.status_code}

    async def push_batch(self, leads: list[dict]) -> list[dict]:
        results = []
        for lead in leads:
            try:
                results.append(await self.push_lead(lead))
            except httpx.HTTPError as e:
                results.append({"ok": False, "error": str(e), "lead": lead.get("email")})
        return results
