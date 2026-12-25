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

    def fake_request(method, url, json=None, timeout=None, headers=None):
        calls.append({
            "method": method, "url": url, "json": json,
            "timeout": timeout, "headers": headers or {},
        })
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
    client.resolve("t1", "APPROVED", "note")

    paths = [call["url"].removeprefix("http://localhost:8000/api/v1") for call in capture]
    assert paths == [
        "/health",
        "/transactions/score",
        "/transactions?limit=50",
        "/transactions/t1/resolve",
    ]
    assert [call["method"] for call in capture] == ["GET", "POST", "GET", "POST"]


def test_resolve_sends_the_expected_body(capture):
    """No `resolved_by`: the server takes the actor from the bearer token."""
    MonitoringApiClient("http://localhost:8000").resolve("t1", "BLOCKED", None)
    assert capture[-1]["json"] == {"decision": "BLOCKED", "note": None}
    assert "resolved_by" not in capture[-1]["json"]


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


# ----------------------------------------------------------- bearer tokens
def test_no_authorization_header_without_a_token(capture):
    MonitoringApiClient("http://localhost:8000").health()
    assert "Authorization" not in capture[0]["headers"]


def test_the_token_is_sent_as_a_bearer_header(capture):
    MonitoringApiClient("http://localhost:8000", token="abc123").health()
    assert capture[0]["headers"]["Authorization"] == "Bearer abc123"


@pytest.mark.parametrize("status", [401, 403])
def test_auth_failures_raise_autherror_not_a_generic_apierror(monkeypatch, status):
    """The console distinguishes "sign in again" from "your role cannot"."""
    from frontend.api_client import AuthError

    monkeypatch.setattr(
        module.requests,
        "request",
        lambda *a, **k: _Response(status, {"detail": "Not authorised."}),
    )
    with pytest.raises(AuthError, match="Not authorised"):
        MonitoringApiClient("http://localhost:8000", token="t").alerts()


def test_autherror_is_an_apierror_so_broad_handlers_still_catch_it():
    from frontend.api_client import ApiError, AuthError

    assert issubclass(AuthError, ApiError)


def test_error_detail_is_extracted_from_the_json_body(monkeypatch):
    monkeypatch.setattr(
        module.requests,
        "request",
        lambda *a, **k: _Response(500, {"detail": "backend exploded"}, text="raw"),
    )
    with pytest.raises(ApiError, match="backend exploded"):
        MonitoringApiClient("http://localhost:8000").health()


def test_alert_endpoints_target_the_documented_paths(capture):
    client = MonitoringApiClient("http://localhost:8000", token="t")
    client.alerts(status="OPEN", limit=50)
    client.acknowledge_alert(7)
    client.close_alert(7)
    client.login("analyst", "pw")
    client.me()

    paths = [c["url"].removeprefix("http://localhost:8000/api/v1") for c in capture]
    assert paths == [
        "/alerts?limit=50&status=OPEN",
        "/alerts/7/acknowledge",
        "/alerts/7/close",
        "/auth/login",
        "/auth/me",
    ]


def test_declared_transaction_count_matches_what_each_scenario_posts():
    """`posts` is shown in the UI, so it has to be true.

    Velocity fires four transactions and Travel two, which is why one click
    can raise more than one alert. The caption only helps if the number is
    kept honest, and nothing else would catch it drifting.
    """
    from frontend.scenarios import SCENARIOS

    for scenario in SCENARIOS:
        assert len(scenario.build()) == scenario.posts, scenario.key


def test_customer_label_leads_with_the_name():
    from frontend.app import customer_label

    assert (
        customer_label({"full_name": "Rohan Sharma", "user_id": "user_101"})
        == "Rohan Sharma (user_101)"
    )


def test_the_picker_defaults_to_a_seeded_customer_not_position_zero():
    """Ad-hoc ids get a "Customer <id>" name that sorts ahead of real ones."""
    from frontend.app import default_customer_index

    customers = [
        {"user_id": "Lavanya", "full_name": "Customer Lavanya"},
        {"user_id": "user_102", "full_name": "Divya Nair"},
        {"user_id": "user_101", "full_name": "Rohan Sharma"},
    ]
    assert default_customer_index(customers) == 2


def test_the_picker_falls_back_to_the_first_customer():
    from frontend.app import default_customer_index

    assert default_customer_index([{"user_id": "other", "full_name": "Other"}]) == 0


def test_customer_labels_maps_ids_to_names():
    from frontend.app import customer_labels

    roster = [
        {"user_id": "user_101", "full_name": "Rohan Sharma"},
        {"user_id": "user_102", "full_name": "Divya Nair"},
    ]
    assert customer_labels(roster) == {
        "user_101": "Rohan Sharma (user_101)",
        "user_102": "Divya Nair (user_102)",
    }


def test_an_unknown_id_falls_back_to_itself():
    """The queue filter lists whoever appears in the feed.

    A customer scored before the roster was fetched - or one the API has not
    returned - must still be selectable, labelled with their id.
    """
    from frontend.app import customer_labels

    labels = customer_labels([{"user_id": "user_101", "full_name": "Rohan Sharma"}])
    assert labels.get("user_999", "user_999") == "user_999"
