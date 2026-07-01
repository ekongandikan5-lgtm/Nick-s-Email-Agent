"""
Magic link auth + signed session cookies.

Flow:
  1. POST /auth/request {email}        -> creates MagicLinkToken, emails link
  2. GET  /auth/verify?token=...       -> validates, creates User if new,
                                          sets signed session cookie, redirects
  3. Every protected route uses `current_user` dependency
  4. POST /auth/logout                 -> clears cookie

Session token format (HMAC-signed, no JWT lib needed):
   base64(payload).base64(sig)
   payload = {"uid": <user_id>, "exp": <unix_ts>}
"""

import base64
import hashlib
import hmac
import json
import secrets
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from app.clients import resend
from app.config import settings
from app.db.models import MagicLinkToken, User


# -------- token generation & signing --------

def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _b64d(s: str) -> bytes:
    pad = "=" * (-len(s) % 4)
    return base64.urlsafe_b64decode(s + pad)


def _sign(payload: dict) -> str:
    body = _b64(json.dumps(payload, separators=(",", ":")).encode())
    sig = hmac.new(
        settings.session_secret.encode(),
        body.encode(),
        hashlib.sha256,
    ).digest()
    return f"{body}.{_b64(sig)}"


def _verify_session(token: str) -> dict | None:
    try:
        body_b64, sig_b64 = token.split(".", 1)
    except ValueError:
        return None
    expected = hmac.new(
        settings.session_secret.encode(), body_b64.encode(), hashlib.sha256
    ).digest()
    if not hmac.compare_digest(_b64(expected), sig_b64):
        return None
    try:
        payload = json.loads(_b64d(body_b64))
    except (json.JSONDecodeError, ValueError):
        return None
    if payload.get("exp", 0) < int(datetime.utcnow().timestamp()):
        return None
    return payload


def make_session_token(user_id: int) -> str:
    exp = int((datetime.utcnow() + timedelta(seconds=settings.session_max_age_seconds)).timestamp())
    return _sign({"uid": user_id, "exp": exp})


def user_id_from_session(token: str) -> int | None:
    p = _verify_session(token)
    return p["uid"] if p else None


# -------- magic link --------

async def request_magic_link(db: Session, email: str) -> dict:
    """Create a one-time token + email it. Returns the link in dev for inspection."""
    token = secrets.token_urlsafe(32)
    expires_at = datetime.utcnow() + timedelta(seconds=settings.magic_link_ttl_seconds)
    row = MagicLinkToken(token=token, email=email.lower(), expires_at=expires_at)
    db.add(row)
    db.commit()

    link = f"{settings.app_base_url}/auth/verify?token={token}"
    body = (
        f"hey,\n\n"
        f"click this link to sign in to email agent:\n\n"
        f"{link}\n\n"
        f"the link expires in {settings.magic_link_ttl_seconds // 60} minutes. "
        f"if you didn't request this, you can ignore it.\n"
    )
    await resend.send(
        to=email,
        subject="your email agent sign-in link",
        body_text=body,
    )

    # In dev / dry-run, return the link so the user can copy-paste it.
    return {"sent": True, "dev_link": link if not settings.email_enabled else None}


def consume_magic_link(db: Session, token: str) -> User | None:
    """Validate token + create-or-fetch user. Returns User or None if invalid."""
    row = db.query(MagicLinkToken).filter(MagicLinkToken.token == token).first()
    if not row:
        return None
    if row.used_at is not None:
        return None
    if row.expires_at < datetime.utcnow():
        return None

    row.used_at = datetime.utcnow()

    user = db.query(User).filter(User.email == row.email).first()
    if not user:
        user = User(email=row.email)
        db.add(user)
        db.flush()
    user.last_login_at = datetime.utcnow()
    db.commit()
    db.refresh(user)
    return user
