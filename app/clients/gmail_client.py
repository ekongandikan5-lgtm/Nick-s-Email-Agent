import logging
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from app.config import settings

logger = logging.getLogger(__name__)

GMAIL_SMTP_HOST = "smtp.gmail.com"
GMAIL_SMTP_PORT = 587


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

    try:
        server = smtplib.SMTP(GMAIL_SMTP_HOST, GMAIL_SMTP_PORT, timeout=15)
        server.starttls()
        server.login(settings.gmail_address, settings.gmail_app_password)
    except Exception as e:
        logger.error("Gmail SMTP login failed: %s", e)
        return {"sent": 0, "failed": len(leads), "skipped": 0}

    for lead in leads:
        email = lead.get("email", "")
        personalised_body = lead.get("personalised_email", "") or html_body

        if not email or email == "no_email":
            logger.info("Skipping lead %s — no email", lead.get("full_name"))
            skipped += 1
            continue

        msg = MIMEMultipart("alternative")
        msg["Subject"] = subject
        msg["From"] = f"{settings.gmail_sender_name} <{settings.gmail_address}>"
        msg["To"] = email

        html_content = f"<p>{personalised_body.replace(chr(10), '<br>')}</p>"
        msg.attach(MIMEText(html_content, "html"))

        try:
            server.sendmail(settings.gmail_address, [email], msg.as_string())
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

    try:
        server.quit()
    except Exception:
        pass

    logger.info(
        "Gmail send complete — sent: %d, failed: %d, skipped: %d",
        sent, failed, skipped,
    )
    return {"sent": sent, "failed": failed, "skipped": skipped}