"""Tests for schema validation rules and the baseline seeder."""

from __future__ import annotations

from datetime import datetime

import pytest
from pydantic import ValidationError

from app.domain.enums import CaseStatus
from app.schemas.transaction import AiVerdict, ResolveRequest, TransactionRequest
from app.seed import BASELINE_USERS, seed_baseline


def _base_payload(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "transaction_id": "t1",
        "user_id": "u1",
        "amount": 100.0,
        "merchant": "m",
        "category": "c",
        "location": "Mumbai",
        "device_id": "d1",
    }
    payload.update(overrides)
    return payload


def test_currency_defaults_to_inr_and_uppercases():
    assert TransactionRequest(**_base_payload()).currency == "INR"
    assert TransactionRequest(**_base_payload(currency="usd")).currency == "USD"


def test_naive_timestamp_is_treated_as_utc():
    txn = TransactionRequest(**_base_payload(timestamp=datetime(2026, 1, 1, 10, 0, 0)))
    assert txn.timestamp.tzinfo is not None


def test_whitespace_is_stripped():
    assert TransactionRequest(**_base_payload(merchant="  Amazon  ")).merchant == "Amazon"


@pytest.mark.parametrize("amount", [0.0, -1.0])
def test_non_positive_amount_is_rejected(amount):
    with pytest.raises(ValidationError):
        TransactionRequest(**_base_payload(amount=amount))


def test_blank_identifier_is_rejected():
    with pytest.raises(ValidationError):
        TransactionRequest(**_base_payload(user_id=""))


@pytest.mark.parametrize("score", [-1, 101])
def test_ai_verdict_score_is_bounded(score):
    with pytest.raises(ValidationError):
        AiVerdict(adjusted_risk_score=score, fraud_typology="x", analyst_summary="y")


@pytest.mark.parametrize(
    "status", [CaseStatus.AUTO_APPROVED, CaseStatus.PENDING_REVIEW, CaseStatus.AUTO_BLOCKED]
)
def test_resolve_rejects_automated_statuses(status):
    with pytest.raises(ValidationError):
        ResolveRequest(decision=status)


@pytest.mark.parametrize("status", [CaseStatus.APPROVED, CaseStatus.BLOCKED])
def test_resolve_accepts_manual_statuses(status):
    assert ResolveRequest(decision=status).decision == status


def test_seed_populates_all_baseline_users(repository):
    written = seed_baseline(repository, force=True)
    assert written > 0
    assert repository.count() == written

    for user_id, *_ in BASELINE_USERS:
        history = repository.get_user_history(user_id, limit=20)
        assert history.transaction_count > 0
        assert history.average_amount > 0


def test_seed_is_skipped_when_data_exists(repository):
    seed_baseline(repository, force=True)
    assert seed_baseline(repository) == 0


def test_seed_force_overwrites_without_duplicating(repository):
    first = seed_baseline(repository, force=True)
    seed_baseline(repository, force=True)
    assert repository.count() == first


# --- Settings: credentials must never be hardcoded ------------------------
def test_db_url_is_assembled_from_parts_when_not_supplied():
    """No credential literal lives in source; the URL is built at runtime."""
    from app.config import Settings

    settings = Settings(db_url="", db_user="appuser", db_password="s3cret", db_name="testdb")
    assert settings.db_url == "postgresql+psycopg://appuser:s3cret@localhost:5432/testdb"


def test_db_url_omits_the_colon_when_no_password_is_set():
    from app.config import Settings

    settings = Settings(db_url="", db_user="appuser", db_password="")
    assert "://appuser@" in settings.db_url


def test_db_password_special_characters_are_url_encoded():
    """An unencoded '@' or '/' in a password would corrupt the DSN."""
    from app.config import Settings

    settings = Settings(db_url="", db_user="appuser", db_password="p@ss/w0rd")
    assert "p%40ss%2Fw0rd" in settings.db_url


def test_explicit_db_url_is_left_untouched():
    from app.config import Settings

    explicit = "sqlite+pysqlite:///:memory:"
    assert Settings(db_url=explicit).db_url == explicit


def test_no_password_literal_in_the_config_module():
    """Guards against a credential creeping back into source (Sonar S6698)."""
    from pathlib import Path

    source = Path("app/config.py").read_text(encoding="utf-8")
    assert "financial:financial" not in source
    assert ":financial@" not in source
