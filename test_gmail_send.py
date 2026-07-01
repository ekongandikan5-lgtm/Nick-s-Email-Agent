import asyncio
from app.clients.gmail_client import send_campaign_emails


async def main():
    fake_leads = [
        {
            "full_name": "Test Lead",
            "email": "davidandikan7@gmail.com",
            "personalised_email": "This is a test email from the Gmail client swap.",
        }
    ]

    result = await send_campaign_emails(
        leads=fake_leads,
        subject="Gmail SMTP Test",
        html_body="Fallback body if personalised_email is empty.",
        slack_client=None,
        campaign_name="Test Campaign",
    )

    print("Result:", result)


if __name__ == "__main__":
    asyncio.run(main())