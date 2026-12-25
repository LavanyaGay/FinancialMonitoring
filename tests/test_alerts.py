"""Tests for alert generation, delivery and lifecycle."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.config import Settings
from app.domain.enums import AlertSeverity, AlertStatus, Decision
from app.notifications.notifier import AlertNotifier, DispatchResult
from app.repositories.alert_repository import AlertRepository
from app.services.alert_service import AlertService, severity_for
from tests.conftest import auth, make_record

SCORE = "/api/v1/transactions/score"
ALERTS = "/api/v1/alerts"


class _RecordingNotifier(AlertNotifier):
    """Captures dispatches instead of sending them."""

    def __init__(self, delivered: bool = True) -> None:
        self.sent: list[dict] = []
        self._delivered = delivered

    @property
    def webhook_enabled(self) -> bool:
        return self._delivered

    def dispatch(self, payload):
        self.sent.append(payload)
        return DispatchResult(self._delivered, "webhook" if self._delivered else "log")


# ------------------------------------------------------------- severity map
@pytest.mark.parametrize(
    ("decision", "score", "expected"),
    [
        (Decision.BLOCK, 100, AlertSeverity.CRITICAL),
        (Decision.BLOCK, 80, AlertSeverity.CRITICAL),
        (Decision.REVIEW, 70, AlertSeverity.HIGH),
        (Decision.REVIEW, 60, AlertSeverity.HIGH),
        (Decision.REVIEW, 45, AlertSeverity.MEDIUM),
    ],
)
def test_severity_follows_the_decision_and_score(now, decision, score, expected):
    record = make_record(now, decision=decision, final_risk_score=score)
    assert severity_for(record) is expected


# ------------------------------------------------------------- generation
def test_an_approved_transaction_raises_no_alert(repository, now):
    notifier = _RecordingNotifier()
    service = AlertService(AlertRepository(), notifier)
    repository.save_transaction(make_record(now, decision=Decision.APPROVE))

    assert service.raise_for(make_record(now, decision=Decision.APPROVE)) is None
    assert notifier.sent == []


@pytest.mark.parametrize("decision", [Decision.REVIEW, Decision.BLOCK])
def test_review_and_block_raise_an_alert(repository, now, decision):
    notifier = _RecordingNotifier()
    service = AlertService(AlertRepository(), notifier)
    record = make_record(now, transaction_id="t1", decision=decision, final_risk_score=80)
    repository.save_transaction(record)

    alert = service.raise_for(record)
    assert alert is not None
    assert alert.status is AlertStatus.OPEN
    assert alert.transaction_id == "t1"
    assert len(notifier.sent) == 1


def test_the_dispatched_payload_carries_what_an_investigator_needs(repository, now):
    notifier = _RecordingNotifier()
    service = AlertService(AlertRepository(), notifier)
    record = make_record(
        now, transaction_id="t2", decision=Decision.BLOCK, final_risk_score=95,
        triggered_rules=["NEW_DEVICE"], fraud_typology="Account Takeover",
    )
    repository.save_transaction(record)
    service.raise_for(record)

    payload = notifier.sent[0]
    for field in ("severity", "transaction_id", "user_id", "amount", "risk_score",
                  "triggered_rules", "fraud_typology", "analyst_summary", "raised_at"):
        assert field in payload
    assert payload["severity"] == "CRITICAL"
    assert payload["triggered_rules"] == ["NEW_DEVICE"]


def test_sla_is_tighter_for_higher_severity(repository, now):
    settings = Settings(_env_file=None, storage_backend="sql")
    service = AlertService(AlertRepository(), _RecordingNotifier(), settings)

    critical = make_record(now, transaction_id="c", decision=Decision.BLOCK, final_risk_score=100)
    medium = make_record(now, transaction_id="m", decision=Decision.REVIEW, final_risk_score=45)
    repository.save_transaction(critical)
    repository.save_transaction(medium)

    assert service.raise_for(critical).sla_due_at < service.raise_for(medium).sla_due_at


def test_an_alert_is_recorded_even_when_delivery_fails(repository, now):
    """A webhook outage must not lose the alert."""
    notifier = _RecordingNotifier(delivered=False)
    service = AlertService(AlertRepository(), notifier)
    record = make_record(now, transaction_id="t3", decision=Decision.BLOCK)
    repository.save_transaction(record)

    alert = service.raise_for(record)
    assert alert is not None
    assert alert.dispatched is False


def test_alerting_failure_never_breaks_scoring(repository, now, monkeypatch):
    """Scoring must survive a broken alert pipeline."""
    from app.services.scoring_service import ScoringService

    class _Broken(AlertService):
        def __init__(self) -> None:
            pass

        def raise_for(self, record):
            raise RuntimeError("alerting is down")

    service = ScoringService(repository=repository, alerts=_Broken())
    from tests.conftest import make_request

    result = service.score_transaction(make_request(now))
    assert result.transaction_id  # scoring completed regardless


# -------------------------------------------------------------- lifecycle
def test_overdue_is_derived_from_the_sla_clock(repository, now):
    repository.save_transaction(make_record(now, transaction_id="t4"))
    alerts = AlertRepository()
    alerts.create(
        transaction_id="t4", user_id="user_101", severity="HIGH", title="t",
        detail="d", risk_score=70, amount=1.0,
        sla_due_at=datetime.now(UTC) - timedelta(minutes=5), dispatched=True,
    )
    assert alerts.list_alerts()[0].is_overdue is True


def test_a_closed_alert_is_never_overdue(repository, now):
    repository.save_transaction(make_record(now, transaction_id="t5"))
    alerts = AlertRepository()
    created = alerts.create(
        transaction_id="t5", user_id="user_101", severity="HIGH", title="t",
        detail="d", risk_score=70, amount=1.0,
        sla_due_at=datetime.now(UTC) - timedelta(hours=1), dispatched=True,
    )
    alerts.transition(created.id, AlertStatus.CLOSED, "analyst")
    assert alerts.list_alerts()[0].is_overdue is False


def test_transition_records_the_actor(repository, now):
    repository.save_transaction(make_record(now, transaction_id="t6"))
    alerts = AlertRepository()
    created = alerts.create(
        transaction_id="t6", user_id="user_101", severity="HIGH", title="t",
        detail="d", risk_score=70, amount=1.0,
        sla_due_at=datetime.now(UTC) + timedelta(hours=1), dispatched=True,
    )
    updated = alerts.transition(created.id, AlertStatus.ACKNOWLEDGED, "asha")
    assert updated.assigned_to == "asha"
    assert updated.acknowledged_at is not None


def test_transition_on_a_missing_alert_returns_none():
    assert AlertRepository().transition(999_999, AlertStatus.CLOSED, "asha") is None


def test_resolving_a_case_closes_its_open_alerts(repository, now):
    repository.save_transaction(make_record(now, transaction_id="t7"))
    alerts = AlertRepository()
    alerts.create(
        transaction_id="t7", user_id="user_101", severity="HIGH", title="t",
        detail="d", risk_score=70, amount=1.0,
        sla_due_at=datetime.now(UTC) + timedelta(hours=1), dispatched=True,
    )
    assert alerts.close_for_transaction("t7", "asha") == 1
    assert alerts.list_alerts()[0].status is AlertStatus.CLOSED


# -------------------------------------------------------------- endpoints
def _risky(client):
    """Score a transaction that is certain to alert."""
    for index in range(5):
        client.post(SCORE, json={
            "transaction_id": f"hist_{index}", "user_id": "alertee", "amount": 2000.0,
            "merchant": "BigBazaar", "category": "groceries", "location": "Mumbai",
            "device_id": "dev_a", "timestamp": datetime.now(UTC).isoformat(),
        })
    client.post(SCORE, json={
        "transaction_id": "risky_1", "user_id": "alertee", "amount": 900_000.0,
        "merchant": "QuickWire", "category": "p2p_transfer", "location": "Kyiv",
        "device_id": "dev_b", "timestamp": datetime.now(UTC).isoformat(),
    })


def test_listing_alerts_requires_authentication(client, analysts):
    assert client.get(ALERTS).status_code == 401


def test_any_signed_in_role_can_read_alerts(client, tokens):
    for username in tokens:
        assert client.get(ALERTS, headers=auth(tokens[username])).status_code == 200


def test_alerts_appear_for_escalated_transactions(client, tokens):
    _risky(client)
    body = client.get(ALERTS, headers=auth(tokens["viewer"])).json()
    assert body["summary"]["open_count"] >= 1
    assert any(a["transaction_id"] == "risky_1" for a in body["alerts"])


def test_viewer_cannot_acknowledge_or_close(client, tokens):
    _risky(client)
    alert_id = client.get(ALERTS, headers=auth(tokens["viewer"])).json()["alerts"][0]["id"]
    for action in ("acknowledge", "close"):
        response = client.post(
            f"{ALERTS}/{alert_id}/{action}", json={}, headers=auth(tokens["viewer"])
        )
        assert response.status_code == 403


def test_analyst_can_acknowledge_then_close(client, tokens):
    _risky(client)
    alert_id = client.get(ALERTS, headers=auth(tokens["analyst"])).json()["alerts"][0]["id"]

    acknowledged = client.post(
        f"{ALERTS}/{alert_id}/acknowledge", json={}, headers=auth(tokens["analyst"])
    ).json()
    assert acknowledged["status"] == "ACKNOWLEDGED"
    assert acknowledged["assigned_to"] == "analyst"

    closed = client.post(
        f"{ALERTS}/{alert_id}/close", json={}, headers=auth(tokens["admin"])
    ).json()
    assert closed["status"] == "CLOSED"


def test_acting_on_a_missing_alert_is_404(client, tokens):
    response = client.post(
        f"{ALERTS}/999999/close", json={}, headers=auth(tokens["analyst"])
    )
    assert response.status_code == 404


def test_status_filter_narrows_the_feed(client, tokens):
    _risky(client)
    body = client.get(f"{ALERTS}?status=CLOSED", headers=auth(tokens["admin"])).json()
    assert all(a["status"] == "CLOSED" for a in body["alerts"])
