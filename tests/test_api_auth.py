"""Authorisation tests: who may read, and who may act."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from tests.conftest import auth

LOGIN = "/api/v1/auth/login"
SCORE = "/api/v1/transactions/score"


def _payload(**overrides):
    base = {
        "transaction_id": "auth_txn_001",
        "user_id": "user_101",
        "amount": 2400.0,
        "merchant": "BigBazaar Mumbai",
        "category": "groceries",
        "location": "Mumbai",
        "device_id": "device_mum_01",
        "timestamp": datetime.now(UTC).isoformat(),
    }
    base.update(overrides)
    return base


# ------------------------------------------------------------------- login
def test_each_seeded_role_can_sign_in(client, analysts):
    for username, role in analysts.items():
        response = client.post(LOGIN, json={"username": username, "password": "test-password"})
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["analyst"]["role"] == role
        assert body["token_type"] == "bearer"
        assert body["access_token"]


def test_only_analyst_and_admin_may_resolve_cases(client, analysts):
    expected = {"VIEWER": False, "ANALYST": True, "ADMIN": True}
    for username, role in analysts.items():
        body = client.post(
            LOGIN, json={"username": username, "password": "test-password"}
        ).json()
        assert body["analyst"]["can_resolve_cases"] is expected[role]


def test_wrong_password_is_rejected(client, analysts):
    response = client.post(LOGIN, json={"username": "analyst", "password": "nope"})
    assert response.status_code == 401


def test_unknown_user_gets_the_same_message_as_a_wrong_password(client, analysts):
    unknown = client.post(LOGIN, json={"username": "ghost", "password": "nope"})
    wrong = client.post(LOGIN, json={"username": "analyst", "password": "nope"})
    assert unknown.status_code == wrong.status_code == 401
    assert unknown.json()["detail"] == wrong.json()["detail"]


def test_login_never_returns_the_password_hash(client, analysts):
    body = client.post(LOGIN, json={"username": "admin", "password": "test-password"}).text
    assert "pbkdf2" not in body
    assert "password_hash" not in body


def test_me_returns_the_signed_in_analyst(client, tokens):
    response = client.get("/api/v1/auth/me", headers=auth(tokens["analyst"]))
    assert response.status_code == 200
    assert response.json()["username"] == "analyst"


def test_me_requires_a_token(client, analysts):
    assert client.get("/api/v1/auth/me").status_code == 401


# --------------------------------------------------------- resolve gating
@pytest.fixture
def open_case(client, analysts) -> str:
    """Score a transaction that lands in the review queue."""
    client.post(SCORE, json=_payload(transaction_id="gate_base", amount=2400.0))
    response = client.post(
        SCORE,
        json=_payload(
            transaction_id="gate_case",
            amount=900_000.0,
            category="p2p_transfer",
            location="Kyiv",
            device_id="device_unknown",
        ),
    )
    assert response.status_code == 201
    return "gate_case"


def test_resolving_without_a_token_is_401(client, open_case):
    response = client.post(
        f"/api/v1/transactions/{open_case}/resolve", json={"decision": "APPROVED"}
    )
    assert response.status_code == 401
    assert "WWW-Authenticate" in response.headers


@pytest.mark.parametrize("token", ["garbage", "a.b.c", ""])
def test_resolving_with_a_bad_token_is_401(client, open_case, token):
    response = client.post(
        f"/api/v1/transactions/{open_case}/resolve",
        json={"decision": "APPROVED"},
        headers=auth(token),
    )
    assert response.status_code == 401


def test_viewer_cannot_resolve_a_case(client, tokens, open_case):
    response = client.post(
        f"/api/v1/transactions/{open_case}/resolve",
        json={"decision": "APPROVED"},
        headers=auth(tokens["viewer"]),
    )
    assert response.status_code == 403
    assert "VIEWER" in response.json()["detail"]


def test_viewer_can_still_read_everything(client, tokens):
    assert client.get("/api/v1/transactions").status_code == 200
    assert client.get("/api/v1/alerts", headers=auth(tokens["viewer"])).status_code == 200


@pytest.mark.parametrize("username", ["analyst", "admin"])
def test_analyst_and_admin_can_resolve(client, tokens, open_case, username):
    response = client.post(
        f"/api/v1/transactions/{open_case}/resolve",
        json={"decision": "APPROVED", "note": "verified by phone"},
        headers=auth(tokens[username]),
    )
    assert response.status_code == 200
    assert response.json()["resolved_by"] == username


def test_the_audit_actor_is_the_authenticated_user_not_the_request_body(
    client, tokens, open_case
):
    """The whole point of the change: the trail cannot be forged."""
    response = client.post(
        f"/api/v1/transactions/{open_case}/resolve",
        json={"decision": "BLOCKED", "resolved_by": "ceo@bank.com", "note": "x"},
        headers=auth(tokens["analyst"]),
    )
    assert response.status_code == 200
    assert response.json()["resolved_by"] == "analyst"

    from sqlalchemy import select

    from app.db.models import AuditLog
    from app.db.session import session_scope

    with session_scope() as session:
        actors = set(session.scalars(select(AuditLog.actor)).all())
    assert actors == {"analyst"}
    assert "ceo@bank.com" not in actors
