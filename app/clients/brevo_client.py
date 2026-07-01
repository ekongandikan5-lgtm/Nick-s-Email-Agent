import logging
import httpx
import re
from app.config import settings

logger = logging.getLogger(__name__)

BREVO_API_URL = "https://api.brevo.com/v3/smtp/email"

BREVO_CONTACTS_URL = "https://api.brevo.com/v3/contacts"
BREVO_LISTS_URL = "https://api.brevo.com/v3/contacts/lists"

async def get_or_create_list(campaign_name: str) -> int:
    """Find existing list by name or create a new one. Returns the list ID."""
    headers = {
        "api-key": settings.brevo_api_key,
        "Content-Type": "application/json",
    }
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.get(BREVO_LISTS_URL, headers=headers, params={"limit": 50})
        resp.raise_for_status()
        existing = resp.json().get("lists", [])
        for lst in existing:
            if lst["name"] == campaign_name:
                logger.info("Found existing Brevo list: %s (ID %s)", campaign_name, lst["id"])
                return lst["id"]
        resp2 = await client.post(
            BREVO_LISTS_URL,
            headers=headers,
            json={"name": campaign_name, "folderId": 1},
        )
        resp2.raise_for_status()
        list_id = resp2.json()["id"]
        logger.info("Created new Brevo list: %s (ID %s)", campaign_name, list_id)
        return list_id

async def add_contact_to_list(lead: dict, list_id: int) -> None:
    """Create or update a contact in Brevo and assign them to the list."""
    headers = {
        "api-key": settings.brevo_api_key,
        "Content-Type": "application/json",
    }
    payload = {
        "email": lead.get("email"),
        "attributes": {
            "FIRSTNAME": lead.get("full_name", "").split()[0] if lead.get("full_name") else "",
            "LASTNAME": " ".join(lead.get("full_name", "").split()[1:]) if lead.get("full_name") else "",
            "COMPANY": lead.get("business_name", ""),
            "SMS": lead.get("phone", ""),
        },
        "listIds": [list_id],
        "updateEnabled": True,
    }
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.post(BREVO_CONTACTS_URL, headers=headers, json=payload)
        if resp.status_code not in (200, 201, 204):
            logger.warning("Could not add contact %s to Brevo list: %s", lead.get("email"), resp.text)
async def send_campaign_emails(
    leads: list[dict],
    subject: str,
    html_body: str,
    slack_client=None,
    campaign_name: str = "Campaign Leads",
) -> dict:
    sent = 0
    failed = 0
    skipped = 0
    safe_name = re.sub(r"[^a-zA-Z0-9 ]", "", campaign_name) or "Campaign Leads"
    list_id = await get_or_create_list(safe_name)

    for lead in leads:
        email = lead.get("email", "")
        personalised_body = lead.get("personalised_email", "") or html_body

        if not email or email == "no_email":
            logger.info("Skipping lead %s — no email", lead.get("full_name"))
            skipped += 1
            continue

        payload = {
            "sender": {
                "name": settings.brevo_sender_name,
                "email": settings.brevo_sender_email,
            },
            "to": [{"email": email, "name": lead.get("full_name", "")}],
            "subject": subject,
            "htmlContent": f"<p>{personalised_body.replace(chr(10), '<br>')}</p>",
        }

        try:
            await add_contact_to_list(lead, list_id)
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(
                    BREVO_API_URL,
                    headers={
                        "api-key": settings.brevo_api_key,
                        "Content-Type": "application/json",
                    },
                    json=payload,
                )
                resp.raise_for_status()
                sent += 1
                logger.info("Sent email to %s (%s)", lead.get("full_name"), email)

                if slack_client:
                    await slack_client.post_alert(
                        channel=settings.slack_alerts_channel,
                        text=f":email: Sent to *{lead.get('full_name')}* ({email})",
                    )

        except Exception as e:
            failed += 1
            logger.warning("Failed to send to %s: %s", email, e)

    logger.info(
        "Brevo send complete — sent: %d, failed: %d, skipped: %d",
        sent, failed, skipped,
    )
    return {"sent": sent, "failed": failed, "skipped": skipped}