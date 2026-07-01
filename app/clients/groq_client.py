import logging
import httpx
from app.config import settings

logger = logging.getLogger(__name__)

GROQ_API_URL = "https://api.groq.com/openai/v1/chat/completions"
GROQ_TRANSCRIPTION_URL = "https://api.groq.com/openai/v1/audio/transcriptions"


async def complete(
    system: str,
    user: str,
    max_tokens: int = 1000,
    temperature: float = 0.7,
    model: str = "llama-3.3-70b-versatile",
) -> str:
    headers = {
        "Authorization": f"Bearer {settings.groq_api_key}",
        "Content-Type": "application/json",
    }

    payload = {
        "model": model,
        "max_tokens": max_tokens,
        "temperature": temperature,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
    }

    try:
        async with httpx.AsyncClient(timeout=60.0) as client:
            resp = await client.post(GROQ_API_URL, headers=headers, json=payload)
            resp.raise_for_status()
            data = resp.json()
            result = data["choices"][0]["message"]["content"]
            logger.info("Groq response received (%d chars)", len(result))
            return result
    except Exception as e:
        logger.error("Groq API error: %s", e)
        raise


async def classify(
    text: str,
    labels: list[str],
    model: str = "llama-3.1-8b-instant",
) -> str:
    system = (
        f"You are a classifier. Classify the input into exactly one of these labels: "
        f"{', '.join(labels)}. Respond with only the label, nothing else."
    )
    result = await complete(
        system=system,
        user=text,
        max_tokens=20,
        temperature=0.1,
        model=model,
    )
    result = result.strip().lower()
    if result not in labels:
        logger.warning("Groq classifier returned unexpected label: %s", result)
        return labels[-1]
    return result
async def complete_with_tools(
    messages: list[dict],
    tools: list[dict],
    max_tokens: int = 1000,
    temperature: float = 0.3,
    model: str = "llama-3.3-70b-versatile",
) -> dict:
    """
    Like complete(), but supports Groq's tool-calling. Takes a full
    `messages` list and returns the raw assistant `message` dict from
    Groq's response, since the caller needs to check for
    message["tool_calls"] as well as message["content"].
    """
    headers = {
        "Authorization": f"Bearer {settings.groq_api_key}",
        "Content-Type": "application/json",
    }

    payload = {
        "model": model,
        "max_tokens": max_tokens,
        "temperature": temperature,
        "messages": messages,
        "tools": tools,
        "tool_choice": "auto",
    }

    try:
        async with httpx.AsyncClient(timeout=60.0) as client:
            resp = await client.post(GROQ_API_URL, headers=headers, json=payload)
            resp.raise_for_status()
            data = resp.json()
            message = data["choices"][0]["message"]
            logger.info("Groq tool-call response received")
            return message
    except Exception as e:
        logger.error("Groq tool-calling API error: %s", e)
        raise


async def transcribe_audio(
    audio_bytes: bytes,
    filename: str = "audio.webm",
    model: str = "whisper-large-v3",
) -> str:
    """
    Transcribes a recorded audio clip using Groq's Whisper endpoint.
    """
    headers = {
        "Authorization": f"Bearer {settings.groq_api_key}",
    }

    files = {
        "file": (filename, audio_bytes),
    }
    data = {
        "model": model,
    }

    try:
        async with httpx.AsyncClient(timeout=60.0) as client:
            resp = await client.post(
                GROQ_TRANSCRIPTION_URL,
                headers=headers,
                files=files,
                data=data,
            )
            resp.raise_for_status()
            result = resp.json()
            text = result.get("text", "")
            logger.info("Groq transcription received (%d chars)", len(text))
            return text
    except Exception as e:
        logger.error("Groq transcription API error: %s", e)
        raise