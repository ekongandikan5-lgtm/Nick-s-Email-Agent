"""End-to-end: signed-in user can see drafts for their brand and approve them."""

from app.db.models import MagicLinkToken


def _sign_in(client, db, email="reviewer@example.com"):
    client.post("/auth/request", json={"email": email})
    token = db.query(MagicLinkToken).filter_by(email=email).one().token
    r = client.get(f"/auth/verify?token={token}", follow_redirects=False)
    assert r.status_code == 303


def test_drafts_isolated_to_users_brands(client, db):
    """A user only sees drafts for brands they belong to."""
    # User A signs in and creates a brand
    _sign_in(client, db, "alice@example.com")
    r = client.post(
        "/brands",
        json={
            "name": "Alice Inc",
            "sender_name": "Alice",
            "sender_email": "alice@x.com",
            "product_name": "AliceTool",
            "product_description": "thing",
        },
    )
    assert r.status_code == 200
    alice_brand_id = r.json()["id"]

    # Seed a draft under Alice's brand by running the test harness setup
    r = client.post("/test/setup-demo")
    assert r.status_code == 200
    # setup-demo creates its own ForecastIQ brand AND attaches the current user.
    # Alice now has 2 brands. The seeded draft is on the forecastiq brand.

    drafts = client.get("/drafts").json()
    assert len(drafts) >= 1, "alice should see the seeded draft"

    # User B signs in (different session) → sees nothing
    from fastapi.testclient import TestClient
    from app.main import app
    bob = TestClient(app)
    _sign_in(bob, db, "bob@example.com")
    drafts_bob = bob.get("/drafts").json()
    assert drafts_bob == [], "bob has no brands, should see no drafts"


def test_approve_draft_flips_status(client, db):
    _sign_in(client, db)
    r = client.post("/test/setup-demo")
    assert r.status_code == 200

    drafts = client.get("/drafts").json()
    assert len(drafts) >= 1
    draft_id = drafts[0]["id"]

    r = client.post(f"/drafts/{draft_id}/approve")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is True
    assert body["final_text"]  # something was "sent"

    # Now it should be out of the pending queue
    pending_after = client.get("/drafts").json()
    assert all(d["id"] != draft_id for d in pending_after)
