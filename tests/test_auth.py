"""Magic-link auth round trip."""

from app.db.models import MagicLinkToken, User


def test_magic_link_creates_user_and_sets_session(client, db):
    # 1. Request a magic link
    r = client.post("/auth/request", json={"email": "test@example.com"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["sent"] is True
    assert body["dev_link"], "should return dev link in dry-run mode"

    # Token was persisted
    token_row = db.query(MagicLinkToken).filter_by(email="test@example.com").one()
    assert token_row.used_at is None

    # 2. Follow the link (FastAPI sets the session cookie + redirects)
    r = client.get(
        f"/auth/verify?token={token_row.token}",
        follow_redirects=False,
    )
    assert r.status_code == 303
    assert "ea_session" in r.cookies

    # User was created
    user = db.query(User).filter_by(email="test@example.com").one()
    assert user.last_login_at is not None

    # 3. /auth/me works with the session
    r = client.get("/auth/me")
    assert r.status_code == 200
    me = r.json()
    assert me["email"] == "test@example.com"
    assert me["brands"] == []


def test_expired_or_used_token_fails(client, db):
    client.post("/auth/request", json={"email": "expired@example.com"})
    token_row = db.query(MagicLinkToken).filter_by(email="expired@example.com").one()

    # First use: ok
    r1 = client.get(f"/auth/verify?token={token_row.token}", follow_redirects=False)
    assert r1.status_code == 303

    # New TestClient drops the cookie set by r1 so the second attempt is clean
    from fastapi.testclient import TestClient
    from app.main import app
    fresh = TestClient(app)
    r2 = fresh.get(f"/auth/verify?token={token_row.token}", follow_redirects=False)
    assert r2.status_code == 400, "reused token must fail"


def test_me_without_session_is_401(client):
    r = client.get("/auth/me")
    assert r.status_code == 401
