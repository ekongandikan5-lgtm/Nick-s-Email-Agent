import logging

from slack_sdk.web.async_client import AsyncWebClient

from app.config import settings

logger = logging.getLogger(__name__)
_client: AsyncWebClient | None = None


def get_client() -> AsyncWebClient:
    global _client
    if _client is None:
        _client = AsyncWebClient(token=settings.slack_bot_token)
    return _client


def build_approval_blocks(
    lead_name: str,
    lead_company: str,
    lead_email: str,
    campaign_name: str,
    intent: str,
    intent_emoji: str,
    incoming_message: str,
    draft_text: str,
    draft_id: int,
) -> list[dict]:
    """Slack Block Kit message with Approve / Edit / Discard buttons."""
    return [
        {
            "type": "header",
            "text": {
                "type": "plain_text",
                "text": f"{intent_emoji} Reply from {lead_name} @ {lead_company}",
            },
        },
        {
            "type": "section",
            "fields": [
                {"type": "mrkdwn", "text": f"*Email:*\n{lead_email}"},
                {"type": "mrkdwn", "text": f"*Campaign:*\n{campaign_name}"},
                {"type": "mrkdwn", "text": f"*Intent:*\n{intent}"},
            ],
        },
        {"type": "divider"},
        {
            "type": "section",
            "text": {"type": "mrkdwn", "text": f"*Their message:*\n>{incoming_message}"},
        },
        {"type": "divider"},
        {
            "type": "section",
            "text": {"type": "mrkdwn", "text": f"*Draft reply:*\n```{draft_text}```"},
        },
        {
            "type": "actions",
            "block_id": f"draft_{draft_id}",
            "elements": [
                {
                    "type": "button",
                    "style": "primary",
                    "text": {"type": "plain_text", "text": "Send"},
                    "action_id": "approve_draft",
                    "value": str(draft_id),
                },
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "Edit"},
                    "action_id": "edit_draft",
                    "value": str(draft_id),
                },
                {
                    "type": "button",
                    "style": "danger",
                    "text": {"type": "plain_text", "text": "Discard"},
                    "action_id": "discard_draft",
                    "value": str(draft_id),
                },
            ],
        },
    ]


async def post_approval(
    channel: str,
    blocks: list[dict],
    fallback_text: str = "New reply needs review",
) -> str:
    """Post and return the message ts so we can update it later."""
    if not settings.slack_enabled:
        logger.info("[DRY-RUN slack.post_approval] channel=%s text=%s", channel, fallback_text)
        for b in blocks:
            if b.get("type") == "section" and "text" in b:
                logger.info("  %s", b["text"].get("text", "")[:200])
        return "dry-run-ts"
    client = get_client()
    resp = await client.chat_postMessage(channel=channel, text=fallback_text, blocks=blocks)
    return resp["ts"]


async def update_message(channel: str, ts: str, text: str, blocks: list[dict] | None = None):
    if not settings.slack_enabled:
        logger.info("[DRY-RUN slack.update_message] channel=%s ts=%s text=%s", channel, ts, text)
        return
    client = get_client()
    await client.chat_update(channel=channel, ts=ts, text=text, blocks=blocks or [])


async def post_alert(channel: str, text: str):
    if not settings.slack_enabled:
        logger.info("[DRY-RUN slack.post_alert] channel=%s text=%s", channel, text)
        return
    client = get_client()
    await client.chat_postMessage(channel=channel, text=text)
async def upload_file_for_approval(
    channel: str,
    filename: str,
    file_bytes: bytes,
    title: str,
    message: str,
    approve_action_id: str,
    metadata: dict,
):
    if not settings.slack_enabled:
        logger.info("[DRY-RUN slack.upload_file_for_approval] channel=%s title=%s", channel, title)
        return
    client = get_client()
    import json

    await client.files_upload_v2(
        channel=channel,
        filename=filename,
        content=file_bytes,
        title=title,
        initial_comment=message,
    )

    await client.chat_postMessage(
        channel=channel,
        text="Approve this campaign to start sending.",
        blocks=[
            {
                "type": "actions",
                "block_id": "campaign_approval",
                "elements": [
                    {
                        "type": "button",
                        "style": "primary",
                        "text": {"type": "plain_text", "text": "Approve"},
                        "action_id": approve_action_id,
                        "value": json.dumps({
                            "campaign_id": metadata.get("campaign_id"),
                            "subject": metadata.get("subject", ""),
                            "campaign_name": metadata.get("campaign_name", ""),
                        }),
                    }
                ],
            },
        ],
    )