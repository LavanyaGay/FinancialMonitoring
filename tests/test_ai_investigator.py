"""Tests for the AI investigator: mock mode, live mode and failure fallbacks."""

from __future__ import annotations

import anthropic
import httpx
import pytest

from app.config import Settings
from app.domain.enums import FraudTypology, RuleCode
from app.schemas.transaction import AiVerdict, TriggeredRule
from app.services.ai_investigator import AiInvestigator, _build_prompt, _format_history
from app.services.rules_engine import RuleEvaluation
from tests.conftest import make_history, make_request


def _evaluation(code: RuleCode, points: int = 40) -> RuleEvaluation:
    return RuleEvaluation(
        score=points,
        triggered=[code],
        details=[TriggeredRule(code=str(code), description="test rule", points=points)],
    )


def _settings(**overrides: object) -> Settings:
    base: dict[str, object] = {"anthropic_api_key": "", "storage_backend": "sql"}
    base.update(overrides)
    return Settings(**base)


def test_mock_mode_when_no_api_key(now):
    investigator = AiInvestigator(settings=_settings())
    assert investigator.mode == "mock"

    result = investigator.investigate(
        make_request(now), _evaluation(RuleCode.VELOCITY_ATTACK), make_history(now), 55
    )
    assert result.mode == "mock"
    assert result.verdict.adjusted_risk_score == 55
    assert result.verdict.fraud_typology == str(FraudTypology.CARD_TESTING)
    assert result.verdict.analyst_summary


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        (RuleCode.VELOCITY_ATTACK, FraudTypology.CARD_TESTING),
        (RuleCode.NEW_DEVICE, FraudTypology.ACCOUNT_TAKEOVER),
        (RuleCode.IMPOSSIBLE_TRAVEL, FraudTypology.ACCOUNT_TAKEOVER),
        (RuleCode.HIGH_AMOUNT_ANOMALY, FraudTypology.MULE_TRANSFER),
    ],
)
def test_mock_typology_mapping(now, code, expected):
    investigator = AiInvestigator(settings=_settings())
    result = investigator.investigate(make_request(now), _evaluation(code), make_history(now), 50)
    assert result.verdict.fraud_typology == str(expected)


def test_live_mode_returns_parsed_verdict(now, monkeypatch):
    investigator = AiInvestigator(settings=_settings(anthropic_api_key="sk-test"))
    assert investigator.mode == "live"

    expected = AiVerdict(
        adjusted_risk_score=88,
        fraud_typology=str(FraudTypology.ACCOUNT_TAKEOVER),
        analyst_summary="Device and geography both changed. Block and contact the customer.",
    )

    class _Response:
        parsed_output = expected

    monkeypatch.setattr(
        investigator._client.messages, "parse", lambda **_kwargs: _Response()
    )

    result = investigator.investigate(
        make_request(now), _evaluation(RuleCode.NEW_DEVICE), make_history(now), 60
    )
    assert result.mode == "claude"
    assert result.verdict.adjusted_risk_score == 88


def test_unparsable_output_falls_back(now, monkeypatch):
    investigator = AiInvestigator(settings=_settings(anthropic_api_key="sk-test"))

    class _Response:
        parsed_output = None

    monkeypatch.setattr(
        investigator._client.messages, "parse", lambda **_kwargs: _Response()
    )

    result = investigator.investigate(
        make_request(now), _evaluation(RuleCode.NEW_DEVICE), make_history(now), 61
    )
    assert result.mode == "fallback"
    assert result.verdict.adjusted_risk_score == 61


def _api_error(kind: str) -> Exception:
    """Build a realistic SDK exception; these require a live request/response."""
    request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    if kind == "connection":
        return anthropic.APIConnectionError(request=request)
    status = 429 if kind == "rate_limit" else 500
    response = httpx.Response(status_code=status, request=request)
    error_class = (
        anthropic.RateLimitError if kind == "rate_limit" else anthropic.InternalServerError
    )
    return error_class(message=kind, response=response, body=None)


@pytest.mark.parametrize("kind", ["connection", "rate_limit", "server_error"])
def test_api_errors_fall_back_without_raising(now, monkeypatch, kind):
    investigator = AiInvestigator(settings=_settings(anthropic_api_key="sk-test"))
    error = _api_error(kind)

    def _raise(**_kwargs):
        raise error

    monkeypatch.setattr(investigator._client.messages, "parse", _raise)

    result = investigator.investigate(
        make_request(now), _evaluation(RuleCode.VELOCITY_ATTACK), make_history(now), 70
    )
    assert result.mode == "fallback"
    assert result.verdict.adjusted_risk_score == 70


def test_prompt_includes_transaction_and_rule_context(now):
    txn = make_request(now, amount=99_000.0)
    prompt = _build_prompt(txn, _evaluation(RuleCode.NEW_DEVICE), make_history(now))
    assert txn.transaction_id in prompt
    assert "99000.00" in prompt
    assert str(RuleCode.NEW_DEVICE) in prompt
    assert "Account Takeover" in prompt


def test_history_formatting_handles_new_user():
    from app.repositories.base import UserHistory

    assert "new user" in _format_history(UserHistory(user_id="user_999"))
