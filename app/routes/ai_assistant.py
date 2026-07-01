import json
import logging

from fastapi import APIRouter, Depends, File, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.agents.campaign_launcher import launch_campaign
from app.clients import groq_client
from app.db.session import get_db

logger = logging.getLogger(__name__)
router = APIRouter()

REQUIRED_FIELDS = ["campaign_name", "offer_text", "subject_line", "max_leads"]


# ============================================================
# Schemas
# ============================================================

class CollectedFields(BaseModel):
    campaign_name: str | None = None
    offer_text: str | None = None
    subject_line: str | None = None
    max_leads: int | None = None


class ChatMessage(BaseModel):
    role: str  # "user" or "assistant"
    content: str


class ChatRequest(BaseModel):
    message: str
    history: list[ChatMessage] = Field(default_factory=list)
    collected: CollectedFields = Field(default_factory=CollectedFields)
    awaiting_confirmation: bool = False


class ChatResponse(BaseModel):
    reply: str
    collected: CollectedFields
    missing_fields: list[str]
    awaiting_confirmation: bool
    launched: bool = False
    campaign_id: int | None = None


# ============================================================
# Tool definition given to Groq
# ============================================================

COLLECT_TOOL = {
    "type": "function",
    "function": {
        "name": "collect_campaign_info",
        "description": (
            "Record any campaign details Helen has provided in her latest "
            "message, even if only some fields are mentioned. Call this "
            "whenever she gives new or updated information."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "campaign_name": {
                    "type": "string",
                    "description": "The name Helen wants to give this campaign.",
                },
                "offer_text": {
                    "type": "string",
                    "description": (
                        "The offer description. Must specifically name who "
                        "it's for (a niche/type of customer) and what help "
                        "or outcome they get."
                    ),
                },
                "subject_line": {
                    "type": "string",
                    "description": "The email subject line to use for the outreach emails.",
                },
                "max_leads": {
                    "type": "integer",
                    "description": "Number of leads to scrape, between 1 and 300.",
                },
            },
        },
    },
}


# ============================================================
# Helpers
# ============================================================

def get_missing_fields(collected: CollectedFields) -> list[str]:
    missing = []
    if not collected.campaign_name or not collected.campaign_name.strip():
        missing.append("campaign_name")
    if not collected.offer_text or not collected.offer_text.strip():
        missing.append("offer_text")
    if not collected.subject_line or not collected.subject_line.strip():
        missing.append("subject_line")
    if collected.max_leads is None or not (1 <= collected.max_leads <= 300):
        missing.append("max_leads")
    return missing


async def validate_offer_text(offer_text: str) -> bool:
    """
    Hard requirement check: the offer text must name a specific niche AND
    a specific outcome/help provided. Uses the existing, untouched
    groq_client.complete() — not a new client function.
    """
    system = (
        "You are validating offer descriptions for a sales outreach tool. "
        "A valid offer description must clearly state BOTH: "
        "(1) who it's for - a specific niche or type of business/customer, and "
        "(2) what specific help, service, or outcome is provided to them. "
        "Respond with exactly one word: VALID or INVALID. Nothing else."
    )
    result = await groq_client.complete(
        system=system,
        user=offer_text,
        max_tokens=10,
        temperature=0.0,
    )
    return result.strip().upper().startswith("VALID")


def build_system_prompt(collected: CollectedFields, offer_text_rejected: bool) -> str:
    state_lines = []
    for field in REQUIRED_FIELDS:
        value = getattr(collected, field)
        state_lines.append(f"- {field}: {value if value is not None else 'NOT YET PROVIDED'}")

    notes = ""
    if offer_text_rejected:
        notes = (
            "\nIMPORTANT: Helen's most recent offer description did NOT clearly state "
            "both a specific niche/customer type AND a specific outcome/help provided. "
            "Ask her a clear follow-up question to get both pieces before accepting it."
        )

    return (
        "You are a friendly assistant helping Helen launch an email outreach campaign. "
        "You need exactly these 4 pieces of information:\n"
        "1. campaign_name - a name for the campaign\n"
        "2. offer_text - must state who it's for (a specific niche) AND what help/outcome is provided\n"
        "3. subject_line - the email subject line for the outreach emails\n"
        "4. max_leads - an integer from 1 to 300, how many leads to scrape\n\n"
        "Current status:\n" + "\n".join(state_lines) + notes + "\n\n"
        "Rules:\n"
        "- Ask about one or two missing fields at a time, conversationally.\n"
        "- Whenever Helen gives you new info, call the collect_campaign_info tool with it.\n"
        "- Do not ask about fields already marked as provided above.\n"
        "- Keep your responses short and friendly.\n"
    )


# ============================================================
# Routes
# ============================================================

@router.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest, db: Session = Depends(get_db)):
    collected = req.collected

    # --- Branch 1: we already asked "ready to launch?" last turn ---
    if req.awaiting_confirmation:
        missing = get_missing_fields(collected)
        if missing:
            return ChatResponse(
                reply="Looks like something's missing before I can launch this — let's sort that out first.",
                collected=collected,
                missing_fields=missing,
                awaiting_confirmation=False,
            )

        decision = await groq_client.classify(text=req.message, labels=["yes", "no"])

        if decision == "yes":
            campaign = await launch_campaign(
                db=db,
                name=collected.campaign_name,
                offer_url=None,
                offer_text=collected.offer_text,
                apify_filters={},
                variants=[{"subject": collected.subject_line, "email_body": ""}],
                max_leads=collected.max_leads,
            )
            return ChatResponse(
                reply=(
                    f'🚀 "{collected.campaign_name}" is launching now! '
                    f"You'll see it posted in Slack for approval shortly."
                ),
                collected=collected,
                missing_fields=[],
                awaiting_confirmation=False,
                launched=True,
                campaign_id=campaign.id,
            )
        else:
            return ChatResponse(
                reply="No problem — what would you like to change?",
                collected=collected,
                missing_fields=[],
                awaiting_confirmation=False,
            )

    # --- Branch 2: normal field-collection turn ---
    system_prompt = build_system_prompt(collected, offer_text_rejected=False)

    messages = [{"role": "system", "content": system_prompt}]
    for m in req.history:
        messages.append({"role": m.role, "content": m.content})
    messages.append({"role": "user", "content": req.message})

    assistant_message = await groq_client.complete_with_tools(
        messages=messages,
        tools=[COLLECT_TOOL],
    )

    offer_text_rejected = False
    tool_calls = assistant_message.get("tool_calls")

    if tool_calls:
        messages.append(assistant_message)

        for call in tool_calls:
            try:
                args = json.loads(call["function"]["arguments"])
            except (KeyError, json.JSONDecodeError):
                args = {}

            val = args.get("campaign_name")
            if isinstance(val, str) and val.strip():
                collected.campaign_name = val.strip()

            val = args.get("subject_line")
            if isinstance(val, str) and val.strip():
                collected.subject_line = val.strip()

            val = args.get("max_leads")
            if val is not None:
                try:
                    n = int(val)
                    if 1 <= n <= 300:
                        collected.max_leads = n
                except (TypeError, ValueError):
                    pass

            val = args.get("offer_text")
            if isinstance(val, str) and val.strip():
                candidate = val.strip()
                if await validate_offer_text(candidate):
                    collected.offer_text = candidate
                else:
                    offer_text_rejected = True

            tool_result = {
                "campaign_name": collected.campaign_name,
                "offer_text": collected.offer_text,
                "subject_line": collected.subject_line,
                "max_leads": collected.max_leads,
                "offer_text_rejected": offer_text_rejected,
            }

            messages.append({
                "role": "tool",
                "tool_call_id": call["id"],
                "name": "collect_campaign_info",
                "content": json.dumps(tool_result),
            })

        messages[0] = {
            "role": "system",
            "content": build_system_prompt(collected, offer_text_rejected),
        }

        followup = await groq_client.complete_with_tools(
            messages=messages,
            tools=[],
        )
        reply_text = followup.get("content") or "Could you tell me more about that?"
    else:
        reply_text = assistant_message.get("content") or "Could you tell me more?"

    missing = get_missing_fields(collected)
    awaiting_confirmation = False

    if not missing:
        reply_text = (
            "Great, I've got everything:\n"
            f"- Campaign name: {collected.campaign_name}\n"
            f"- Offer: {collected.offer_text}\n"
            f"- Subject line: {collected.subject_line}\n"
            f"- Leads to scrape: {collected.max_leads}\n\n"
            "Ready to launch this campaign?"
        )
        awaiting_confirmation = True

    return ChatResponse(
        reply=reply_text,
        collected=collected,
        missing_fields=missing,
        awaiting_confirmation=awaiting_confirmation,
    )


@router.post("/transcribe")
async def transcribe(file: UploadFile = File(...)):
    audio_bytes = await file.read()
    text = await groq_client.transcribe_audio(
        audio_bytes,
        filename=file.filename or "audio.webm",
    )
    return {"text": text}