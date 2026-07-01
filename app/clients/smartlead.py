import logging

import httpx

from app.config import settings

logger = logging.getLogger(__name__)


class SmartleadClient:
    """Smartlead client. Docs: https://api.smartlead.ai/reference"""

    def __init__(self) -> None:
        self.base_url = settings.smartlead_base_url
        self.api_key = settings.smartlead_api_key

    def _params(self, extra: dict | None = None) -> dict:
        p = {"api_key": self.api_key}
        if extra:
            p.update(extra)
        return p

    async def create_campaign(self, name: str, client_id: int | None = None) -> dict:
        payload = {"name": name}
        if client_id:
            payload["client_id"] = client_id
        async with httpx.AsyncClient(timeout=30) as c:
            r = await c.post(
                f"{self.base_url}/campaigns/create",
                params=self._params(),
                json=payload,
            )
            r.raise_for_status()
            return r.json()

    async def add_leads(self, campaign_id: int, leads: list[dict]) -> dict:
        """leads: list of {email, first_name, last_name, company_name, custom_fields:{...}}"""
        async with httpx.AsyncClient(timeout=60) as c:
            r = await c.post(
                f"{self.base_url}/campaigns/{campaign_id}/leads",
                params=self._params(),
                json={"lead_list": leads},
            )
            r.raise_for_status()
            return r.json()

    async def save_sequence(self, campaign_id: int, sequences: list[dict]) -> dict:
        """sequences: list of {seq_number, seq_delay_details, variants:[{subject, email_body}]}"""
        async with httpx.AsyncClient(timeout=30) as c:
            r = await c.post(
                f"{self.base_url}/campaigns/{campaign_id}/sequences",
                params=self._params(),
                json={"sequences": sequences},
            )
            r.raise_for_status()
            return r.json()

    async def start_campaign(self, campaign_id: int) -> dict:
        async with httpx.AsyncClient(timeout=30) as c:
            r = await c.post(
                f"{self.base_url}/campaigns/{campaign_id}/status",
                params=self._params(),
                json={"status": "START"},
            )
            r.raise_for_status()
            return r.json()

    async def reply_to_lead(
        self, campaign_id: int, email_stats_id: str, reply_body: str, reply_subject: str
    ) -> dict:
        """Send a reply in an existing thread."""
        if not settings.smartlead_enabled:
            logger.info(
                "[DRY-RUN smartlead.reply_to_lead] campaign=%s subject=%s body=%s",
                campaign_id,
                reply_subject,
                reply_body[:200],
            )
            return {"dry_run": True}
        payload = {
            "email_stats_id": email_stats_id,
            "email_body": reply_body,
            "reply_message_id": email_stats_id,
            "reply_email_body": reply_body,
            "reply_email_subject": reply_subject,
        }
        async with httpx.AsyncClient(timeout=30) as c:
            r = await c.post(
                f"{self.base_url}/campaigns/{campaign_id}/reply-email-thread",
                params=self._params(),
                json=payload,
            )
            r.raise_for_status()
            return r.json()

    async def move_lead_to_campaign(self, lead_email: str, target_campaign_id: int) -> dict:
        """Add lead to awareness campaign."""
        return await self.add_leads(target_campaign_id, [{"email": lead_email}])
