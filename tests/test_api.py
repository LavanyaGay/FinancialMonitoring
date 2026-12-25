"""End-to-end API tests through the FastAPI test client."""

from __future__ import annotations

from datetime import UTC, datetime

from tests.conftest import auth

SCORE_URL = "/api/v1/transactions/score"
LIST_URL = "/api/v1/transactions"


def _payload(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "transaction_id": "api_txn_001",
        "user_id": "user_101",
        "amount": 2400.0,
        "currency": "INR",
        "merchant": "BigBazaar Mumbai",
        "category": "groceries",
        "location": "Mumbai",
        "device_id": "device_mum_01",
        "timestamp": datetime.now(UTC).isoformat(),
    }
    payload.update(overrides)
    return payload


def test_root_returns_service_metadata(client):
    response = client.get("/")
    assert response.status_code == 200
    assert response.json()["version"] == "1.0.0"


def test_health_reports_backend_and_ai_mode(client):
    body = client.get("/api/v1/health").json()
    assert body["status"] == "ok"
    assert body["storage_backend"] == "sql"
    assert body["ai_mode"] == "mock"


def test_score_endpoint_returns_full_assessment(client):
    response = client.post(SCORE_URL, json=_payload())
    assert response.status_code == 201

    body = response.json()
    for field in (
        "rule_score",
        "ml_anomaly_score",
        "final_risk_score",
        "decision",
        "status",
        "triggered_rules",
        "fraud_typology",
        "analyst_summary",
        "processing_time_ms",
    ):
        assert field in body
    assert body["decision"] in {"APPROVE", "REVIEW", "BLOCK"}


def test_score_rejects_negative_amount(client):
    response = client.post(SCORE_URL, json=_payload(amount=-10.0))
    assert response.status_code == 422


def test_score_rejects_missing_fields(client):
    response = client.post(SCORE_URL, json={"transaction_id": "x"})
    assert response.status_code == 422


def test_score_rejects_bad_currency(client):
    response = client.post(SCORE_URL, json=_payload(currency="RUPEES"))
    assert response.status_code == 422


def test_list_endpoint_returns_kpis_and_feed(client):
    client.post(SCORE_URL, json=_payload(transaction_id="feed_1"))
    client.post(SCORE_URL, json=_payload(transaction_id="feed_2", amount=3100.0))

    body = client.get(LIST_URL).json()
    assert body["kpis"]["total_transactions"] >= 2
    assert len(body["transactions"]) >= 2
    assert body["transactions"][0]["transaction_id"] in {"feed_1", "feed_2"}


def test_list_endpoint_validates_limit(client):
    assert client.get(f"{LIST_URL}?limit=0").status_code == 422
    assert client.get(f"{LIST_URL}?limit=5000").status_code == 422


def test_resolve_applies_an_analyst_override(client, tokens):
    client.post(SCORE_URL, json=_payload(transaction_id="resolve_me"))

    response = client.post(
        f"{LIST_URL}/resolve_me/resolve",
        json={"decision": "BLOCKED", "note": "confirmed fraud"},
        headers=auth(tokens["analyst"]),
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "BLOCKED"
    # The actor comes from the token, never the request body.
    assert body["resolved_by"] == "analyst"


def test_resolve_unknown_transaction_returns_404(client, tokens):
    response = client.post(
        f"{LIST_URL}/does_not_exist/resolve",
        json={"decision": "APPROVED"},
        headers=auth(tokens["analyst"]),
    )
    assert response.status_code == 404


def test_resolve_rejects_non_manual_status(client, tokens):
    client.post(SCORE_URL, json=_payload(transaction_id="bad_status"))
    response = client.post(
        f"{LIST_URL}/bad_status/resolve",
        json={"decision": "AUTO_APPROVED"},
        headers=auth(tokens["analyst"]),
    )
    assert response.status_code == 422


def test_account_takeover_scenario_escalates(client):
    """New device + foreign city + high value should leave the approve path."""
    # Build a baseline so the rules have something to compare against.
    for index in range(4):
        client.post(
            SCORE_URL,
            json=_payload(transaction_id=f"baseline_{index}", amount=2500.0),
        )

    response = client.post(
        SCORE_URL,
        json=_payload(
            transaction_id="ato_txn",
            amount=185_000.0,
            location="Kyiv",
            device_id="device_unknown_99",
            merchant="QuickWire Transfer",
            category="p2p_transfer",
        ),
    )

    body = response.json()
    assert body["rule_score"] >= 40
    assert body["ai_invoked"] is True
    assert body["decision"] in {"REVIEW", "BLOCK"}


# ------------------------------------------------------------------ customers
# The suite starts with an empty store (SEED_ON_STARTUP=false), so these seed
# the baseline explicitly rather than depending on startup side effects.
def test_customers_endpoint_carries_names_not_just_ids(client):
    from app.repositories.sql_repository import SqlTransactionRepository
    from app.seed import seed_baseline

    seed_baseline(SqlTransactionRepository())

    response = client.get("/api/v1/customers")
    assert response.status_code == 200

    by_id = {c["user_id"]: c for c in response.json()["customers"]}
    assert by_id["user_101"]["full_name"] == "Rohan Sharma"
    assert by_id["user_101"]["home_location"] == "Mumbai"


def test_customers_are_returned_in_name_order(client):
    from app.repositories.sql_repository import SqlTransactionRepository
    from app.seed import seed_baseline

    seed_baseline(SqlTransactionRepository())
    names = [c["full_name"] for c in client.get("/api/v1/customers").json()["customers"]]
    assert names == sorted(names)


def test_customers_endpoint_is_empty_rather_than_erroring_on_a_fresh_store(client):
    assert client.get("/api/v1/customers").json()["customers"] == []
