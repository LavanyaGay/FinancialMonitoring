"""Tests for the scoring pipeline orchestration."""

from __future__ import annotations

from datetime import timedelta

from app.config import Settings
from app.domain.enums import CaseStatus, Decision, FraudTypology
from app.schemas.transaction import AiVerdict
from app.seed import seed_baseline
from app.services.ai_investigator import AiInvestigator, InvestigationResult
from app.services.scoring_service import ScoringService
from tests.conftest import make_record, make_request


class _StubInvestigator(AiInvestigator):
    """Returns a fixed verdict and records whether it was called."""

    def __init__(self, score: int = 90) -> None:
        self.calls = 0
        self._score = score

    @property
    def mode(self) -> str:
        return "stub"

    def investigate(self, _txn, _evaluation, _history, _baseline):
        self.calls += 1
        return InvestigationResult(
            verdict=AiVerdict(
                adjusted_risk_score=self._score,
                fraud_typology=str(FraudTypology.ACCOUNT_TAKEOVER),
                analyst_summary="Stubbed verdict for testing. Recommend manual review.",
            ),
            mode="stub",
        )


def _service(repository, investigator=None, **setting_overrides) -> ScoringService:
    settings = Settings(storage_backend="sql", anthropic_api_key="", **setting_overrides)
    return ScoringService(
        repository=repository,
        investigator=investigator or _StubInvestigator(),
        settings=settings,
    )


def test_low_risk_transaction_approves_without_ai(repository, now):
    seed_baseline(repository, force=True)
    investigator = _StubInvestigator()
    service = _service(repository, investigator)

    record = service.score_transaction(make_request(now, amount=2400.0))

    assert record.decision == Decision.APPROVE
    assert record.status == CaseStatus.AUTO_APPROVED
    assert record.ai_invoked is False
    assert investigator.calls == 0
    assert record.fraud_typology == str(FraudTypology.NOT_ASSESSED)


def test_high_risk_transaction_invokes_ai_and_blocks(repository, now):
    seed_baseline(repository, force=True)
    investigator = _StubInvestigator(score=92)
    service = _service(repository, investigator)

    record = service.score_transaction(
        make_request(
            now,
            transaction_id="txn_ato",
            amount=250_000.0,
            device_id="device_unknown",
            location="Kyiv",
        )
    )

    assert investigator.calls == 1
    assert record.ai_invoked is True
    assert record.final_risk_score == 92
    assert record.decision == Decision.BLOCK
    assert record.status == CaseStatus.AUTO_BLOCKED


def test_mid_range_ai_score_routes_to_review(repository, now):
    seed_baseline(repository, force=True)
    service = _service(repository, _StubInvestigator(score=55))

    record = service.score_transaction(
        make_request(now, transaction_id="txn_rev", amount=200_000.0, device_id="device_new")
    )

    assert record.decision == Decision.REVIEW
    assert record.status == CaseStatus.PENDING_REVIEW


def test_ai_can_downgrade_a_flagged_transaction(repository, now):
    """A legitimate outlier: the rules fire but the AI lowers the final score."""
    seed_baseline(repository, force=True)
    service = _service(repository, _StubInvestigator(score=12))

    record = service.score_transaction(
        make_request(now, transaction_id="txn_ok", amount=200_000.0, device_id="device_new")
    )

    assert record.rule_score >= 40  # rules did fire
    assert record.final_risk_score == 12
    assert record.decision == Decision.APPROVE


def test_velocity_burst_escalates(repository, now):
    seed_baseline(repository, force=True)
    service = _service(repository, _StubInvestigator(score=80))

    last = None
    for index in range(4):
        last = service.score_transaction(
            make_request(
                now + timedelta(seconds=index * 5),
                transaction_id=f"txn_vel_{index}",
                user_id="user_102",
                amount=50.0,
                merchant="TestMerchant",
                category="digital_goods",
                location="Bengaluru",
                device_id="device_blr_07",
            )
        )

    assert last is not None
    assert "VELOCITY_ATTACK" in last.triggered_rules
    assert last.ai_invoked is True


def test_scores_stay_within_bounds(repository, now):
    seed_baseline(repository, force=True)
    service = _service(repository, _StubInvestigator(score=100))
    record = service.score_transaction(
        make_request(now, transaction_id="txn_max", amount=999_999.0, device_id="device_new")
    )
    for value in (record.rule_score, record.ml_anomaly_score, record.final_risk_score):
        assert 0 <= value <= 100


def test_kpis_are_empty_for_no_records(repository):
    kpis = _service(repository).build_kpis([])
    assert kpis.total_transactions == 0
    assert kpis.avg_latency_ms == 0.0


def test_kpis_aggregate_correctly(repository, now):
    service = _service(repository)
    records = [
        make_record(now, transaction_id="a", amount=100.0, decision="APPROVE"),
        make_record(now, transaction_id="b", amount=200.0, decision="REVIEW", ai_invoked=True),
        make_record(now, transaction_id="c", amount=300.0, decision="BLOCK", ai_invoked=True),
    ]

    kpis = service.build_kpis(records)

    assert kpis.total_transactions == 3
    assert kpis.total_volume == 600.0
    assert kpis.approved_count == 1
    assert kpis.flagged_count == 1
    assert kpis.blocked_count == 1
    assert kpis.blocked_volume == 300.0
    assert kpis.ai_invocations == 2


def test_resolve_returns_none_for_unknown_transaction(repository):
    service = _service(repository)
    assert service.resolve("nope", CaseStatus.APPROVED, "analyst", None) is None
