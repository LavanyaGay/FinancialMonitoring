"""Shared pytest fixtures.

The suite runs against in-memory SQLite so it needs neither Docker nor AWS
credentials. Environment variables are set before any application module is
imported, then every settings/engine cache is cleared.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest

os.environ.update(
    {
        "STORAGE_BACKEND": "sql",
        "DB_URL": "sqlite+pysqlite:///:memory:",
        "ANTHROPIC_API_KEY": "",
        "SEED_ON_STARTUP": "false",
        "LOG_LEVEL": "WARNING",
    }
)

from fastapi.testclient import TestClient

from app.config import get_settings
from app.db.base import Base
from app.db.session import get_engine, reset_engine_cache
from app.notifications.notifier import reset_notifier_cache
from app.repositories.base import HistoryPoint, UserHistory, UserProfile
from app.repositories.factory import reset_repository_cache
from app.repositories.sql_repository import SqlTransactionRepository
from app.schemas.transaction import TransactionRecord, TransactionRequest
from app.services.ai_investigator import reset_investigator_cache


@pytest.fixture(autouse=True)
def _clean_database() -> Iterator[None]:
    """Give every test a fresh schema."""
    get_settings.cache_clear()
    reset_engine_cache()
    reset_repository_cache()
    reset_investigator_cache()
    reset_notifier_cache()

    engine = get_engine()
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield
    Base.metadata.drop_all(engine)


@pytest.fixture
def repository() -> SqlTransactionRepository:
    """A SQL repository bound to the in-memory test database."""
    return SqlTransactionRepository()


@pytest.fixture
def client() -> Iterator[TestClient]:
    """FastAPI test client with the app lifespan executed."""
    from app.main import create_app

    with TestClient(create_app()) as test_client:
        yield test_client


@pytest.fixture
def now() -> datetime:
    """A fixed timezone-aware reference time."""
    return datetime(2026, 12, 25, 12, 0, 0, tzinfo=UTC)


def make_request(now_: datetime, **overrides: object) -> TransactionRequest:
    """Build a TransactionRequest with sensible defaults."""
    payload: dict[str, object] = {
        "transaction_id": "txn_test_001",
        "user_id": "user_101",
        "amount": 2500.0,
        "currency": "INR",
        "merchant": "BigBazaar Mumbai",
        "category": "groceries",
        "location": "Mumbai",
        "device_id": "device_mum_01",
        "timestamp": now_,
    }
    payload.update(overrides)
    return TransactionRequest(**payload)


def make_history(
    now_: datetime,
    *,
    count: int = 5,
    average: float = 2500.0,
    location: str = "Mumbai",
    device_id: str = "device_mum_01",
    spacing_seconds: int = 86_400,
) -> UserHistory:
    """Build a UserHistory with `count` evenly spaced prior transactions."""
    points = [
        HistoryPoint(
            transaction_id=f"hist_{index}",
            amount=average,
            location=location,
            device_id=device_id,
            timestamp=now_ - timedelta(seconds=spacing_seconds * (index + 1)),
            merchant="BigBazaar Mumbai",
            category="groceries",
        )
        for index in range(count)
    ]
    return UserHistory(
        user_id="user_101",
        profile=UserProfile(
            user_id="user_101", full_name="Customer user_101", home_location=location
        ),
        recent=points,
        known_devices={device_id} if count else set(),
        average_amount=average if count else 0.0,
        transaction_count=count,
    )


def make_record(now_: datetime, **overrides: object) -> TransactionRecord:
    """Build a persisted TransactionRecord with sensible defaults."""
    payload: dict[str, object] = {
        "transaction_id": "txn_record_001",
        "user_id": "user_101",
        "amount": 2500.0,
        "currency": "INR",
        "merchant": "BigBazaar Mumbai",
        "category": "groceries",
        "location": "Mumbai",
        "device_id": "device_mum_01",
        "timestamp": now_,
        "rule_score": 0,
        "ml_anomaly_score": 0,
        "final_risk_score": 0,
        "decision": "APPROVE",
        "status": "AUTO_APPROVED",
        "triggered_rules": [],
        "rule_details": [],
        "fraud_typology": "Not Assessed",
        "analyst_summary": "baseline",
        "ai_invoked": False,
        "processing_time_ms": 1.0,
    }
    payload.update(overrides)
    return TransactionRecord(**payload)


@pytest.fixture
def analysts() -> dict[str, str]:
    """Seed the three baseline console accounts. Returns username -> role."""
    from app.seed import BASELINE_ANALYSTS, seed_analysts

    seed_analysts(password="test-password")
    return {username: str(role) for username, _, _, role in BASELINE_ANALYSTS}


@pytest.fixture
def tokens(client, analysts) -> dict[str, str]:
    """Signed-in bearer tokens for every baseline role."""
    issued = {}
    for username in analysts:
        response = client.post(
            "/api/v1/auth/login", json={"username": username, "password": "test-password"}
        )
        assert response.status_code == 200, response.text
        issued[username] = response.json()["access_token"]
    return issued


def auth(token: str) -> dict[str, str]:
    """Authorization header for a bearer token."""
    return {"Authorization": f"Bearer {token}"}
