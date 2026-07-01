"""Smartlead reply webhook fires the full pipeline."""


def test_reply_webhook_produces_draft(client, db):
    # Seed brand + campaign + lead
    seed = client.post("/test/seed").json()
    assert seed["lead_email"]

    # Simulate the Smartlead reply
    r = client.post(
        "/test/reply",
        json={"reply_body": "Hey, this is interesting. Send pricing please."},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is True
    assert body["intent"] in ("interested", "question", "other")
    assert body.get("brand") == "forecastiq-test"
    assert body.get("draft_id"), "should have produced a draft"

    # Draft is queryable from the test endpoint (auth-free for harness)
    drafts = client.get("/test/drafts").json()
    assert any(d["id"] == body["draft_id"] for d in drafts)


def test_unsubscribe_intent_routes_to_alert(client, db):
    client.post("/test/seed")
    r = client.post(
        "/test/reply",
        json={"reply_body": "Please remove me from your list."},
    )
    assert r.status_code == 200
    assert r.json().get("unsubscribed") is True


def test_out_of_office_is_skipped(client, db):
    client.post("/test/seed")
    r = client.post(
        "/test/reply",
        json={"reply_body": "I am out of office until next week."},
    )
    assert r.status_code == 200
    assert r.json().get("skipped") == "out_of_office"


def test_clay_webhook_merges_enrichment(client, db):
    seed = client.post("/test/seed").json()
    email = seed["lead_email"]

    r = client.post(
        "/webhooks/clay",
        json={
            "email": email,
            "company_size": "201-500",
            "tech_stack": ["Salesforce", "Snowflake"],
        },
    )
    assert r.status_code == 200, r.text
    assert r.json()["fields_merged"] == 2

    # And the data is on the lead
    from app.db.models import Lead
    lead = db.query(Lead).filter(Lead.email == email).one()
    assert lead.enrichment.get("company_size") == "201-500"
    assert "Salesforce" in lead.enrichment["tech_stack"]
