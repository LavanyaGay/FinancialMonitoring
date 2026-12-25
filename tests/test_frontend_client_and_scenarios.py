"""Tests for the console's API client and demo scenario builders."""

from __future__ import annotations

import pytest
import requests

from frontend import api_client as module
from frontend.api_client import ApiError, MonitoringApiClient
from frontend.scenarios import SCENARIOS

REQUIRED_FIELDS = (
    "transaction_id",
    "user_id",
    "amount",
    "merchant",
    "category",
    "location",
    "device_id",
    "timestamp",
)


class _Response:
    def __init__(self, status: int = 200, payload=None, text: str = "") -> None:
        self.status_code = status
        self._payload = payload if payload is not None else {}
        self.text = text

    def json(self):
        return self._payload


@pytest.fixture
def capture(monkeypatch):
    """Record outgoing requests and return a canned response."""
    calls: list[dict] = []

    def fake_request(method, url, json=None, timeout=None):
        calls.append({"method": method, "url": url, "json": json, "timeout": timeout})
        return _Response(200, {"ok": True})

    monkeypatch.setattr(module.requests, "request", fake_request)
    return calls


# ----------------------------------------------------------------- URL shaping
def test_trailing_slash_in_base_url_is_normalised(capture):
    MonitoringApiClient("http://localhost:8000/").health()
    assert capture[0]["url"] == "http://localhost:8000/api/v1/health"


def test_each_endpoint_targets_the_documented_path(capture):
    client = MonitoringApiClient("http://localhost:8000")
    client.health()
    client.score({"transaction_id": "t"})
    client.list_transactions(limit=50)
    client.resolve("t1", "APPROVED", "alice", "note")

    paths = [call["url"].removeprefix("http://localhost:8000/api/v1") for call in capture]
    assert paths == [
        "/health",
        "/transactions/score",
        "/transactions?limit=50",
        "/transactions/t1/resolve",
    ]
    assert [call["method"] for call in capture] == ["GET", "POST", "GET", "POST"]


def test_resolve_sends_the_expected_body(capture):
    MonitoringApiClient("http://localhost:8000").resolve("t1", "BLOCKED", "alice", None)
    assert capture[-1]["json"] == {
        "decision": "BLOCKED",
        "resolved_by": "alice",
        "note": None,
    }


# ------------------------------------------------------------ error translation
def test_connection_error_becomes_a_readable_api_error(monkeypatch):
    def boom(*_args, **_kwargs):
        raise requests.exceptions.ConnectionError

    monkeypatch.setattr(module.requests, "request", boom)
    with pytest.raises(ApiError, match="Cannot reach the API"):
        MonitoringApiClient("http://localhost:9999").health()


def test_timeout_becomes_a_readable_api_error(monkeypatch):
    def boom(*_args, **_kwargs):
        raise requests.exceptions.Timeout

    monkeypatch.setattr(module.requests, "request", boom)
    with pytest.raises(ApiError, match="timed out"):
        MonitoringApiClient("http://localhost:8000").health()


@pytest.mark.parametrize("status", [400, 404, 422, 500])
def test_error_statuses_raise_with_the_status_code(monkeypatch, status):
    monkeypatch.setattr(
        module.requests,
        "request",
        lambda *a, **k: _Response(status, text="backend said no"),
    )
    with pytest.raises(ApiError, match=str(status)):
        MonitoringApiClient("http://localhost:8000").health()


def test_long_error_bodies_are_truncated(monkeypatch):
    monkeypatch.setattr(
        module.requests, "request", lambda *a, **k: _Response(500, text="x" * 5000)
    )
    with pytest.raises(ApiError) as caught:
        MonitoringApiClient("http://localhost:8000").health()
    assert len(str(caught.value)) < 400


# ------------------------------------------------------------------- scenarios
def test_every_scenario_has_display_metadata():
    for scenario in SCENARIOS:
        assert scenario.key and scenario.label and scenario.icon
        assert scenario.description and scenario.expected


def test_scenario_keys_are_unique():
    keys = [scenario.key for scenario in SCENARIOS]
    assert len(keys) == len(set(keys))


@pytest.mark.parametrize("scenario", SCENARIOS, ids=lambda s: s.key)
def test_scenario_payloads_are_complete_and_valid(scenario):
    from app.schemas.transaction import TransactionRequest

    payloads = scenario.build()
    assert payloads, "scenario produced no transactions"
    for payload in payloads:
        assert set(REQUIRED_FIELDS) <= set(payload)
        # The backend contract must accept every generated payload.
        TransactionRequest(**payload)


def test_scenario_ids_are_unique_across_repeated_runs():
    """Re-running a scenario must not collide with its previous transaction ids."""
    first = {p["transaction_id"] for s in SCENARIOS for p in s.build()}
    second = {p["transaction_id"] for s in SCENARIOS for p in s.build()}
    assert not (first & second)


def test_velocity_scenario_fits_inside_the_sixty_second_window():
    from frontend.formatting import parse_timestamp

    velocity = next(s for s in SCENARIOS if s.key == "velocity")
    stamps = sorted(parse_timestamp(p["timestamp"]) for p in velocity.build())
    assert len(stamps) >= 4
    assert (stamps[-1] - stamps[0]).total_seconds() <= 60


def test_travel_scenario_changes_city_within_the_ten_minute_window():
    from frontend.formatting import parse_timestamp

    travel = next(s for s in SCENARIOS if s.key == "travel")
    legs = travel.build()
    assert len({leg["location"] for leg in legs}) == 2
    gap = parse_timestamp(legs[1]["timestamp"]) - parse_timestamp(legs[0]["timestamp"])
    assert 0 < gap.total_seconds() <= 600
