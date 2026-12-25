"""Orchestrates the full scoring pipeline for one transaction.

Pipeline order:
    1. Load the user's recent history from the configured storage backend.
    2. Run the deterministic rules engine  -> rule_score (0-100).
    3. Run the Isolation Forest            -> ml_anomaly_score (0-100).
    4. Blend ML as a bounded uplift        -> baseline_score.
    5. If rule_score >= AI_TRIGGER_SCORE, ask Claude for a Tier-2 verdict.
    6. Map the final score onto a decision and persist the record.
"""

from __future__ import annotations

import logging
from time import perf_counter

from app.config import Settings, get_settings
from app.domain.constants import (
    MAX_SCORE,
    ML_ANOMALY_THRESHOLD,
    ML_MAX_UPLIFT,
    ML_UPLIFT_WEIGHT,
    RECENT_HISTORY_LIMIT,
    RULE_DESCRIPTIONS,
)
from app.domain.enums import CaseStatus, Decision, FraudTypology, RuleCode
from app.repositories.base import TransactionRepository
from app.schemas.transaction import (
    CustomerProfile,
    KpiSummary,
    TransactionRecord,
    TransactionRequest,
    TriggeredRule,
)
from app.services import ml_scorer, rules_engine
from app.services.ai_investigator import AiInvestigator, get_investigator
from app.services.alert_service import AlertService

logger = logging.getLogger(__name__)

_NO_AI_SUMMARY = (
    "Risk score below the review threshold; all behavioural checks consistent "
    "with this user's baseline. No analyst action required."
)

_DECISION_TO_STATUS: dict[Decision, CaseStatus] = {
    Decision.APPROVE: CaseStatus.AUTO_APPROVED,
    Decision.REVIEW: CaseStatus.PENDING_REVIEW,
    Decision.BLOCK: CaseStatus.AUTO_BLOCKED,
}


def _ml_uplift(ml_score: int) -> int:
    """Convert an ML anomaly score into a bounded additive uplift."""
    return min(round(ml_score * ML_UPLIFT_WEIGHT), ML_MAX_UPLIFT)


def _clamp(score: int) -> int:
    """Constrain a score to the 0-100 range."""
    return max(0, min(score, MAX_SCORE))


class ScoringService:
    """Stateless coordinator over the repository, rules, ML and AI layers."""

    def __init__(
        self,
        repository: TransactionRepository,
        investigator: AiInvestigator | None = None,
        settings: Settings | None = None,
        alerts: AlertService | None = None,
    ) -> None:
        self._repository = repository
        self._investigator = investigator or get_investigator()
        self._settings = settings or get_settings()
        self._alerts = alerts

    # ------------------------------------------------------------- decisions
    def _decide(self, score: int) -> Decision:
        """Map a final risk score onto an automated decision."""
        if score >= self._settings.block_score:
            return Decision.BLOCK
        if score >= self._settings.review_score:
            return Decision.REVIEW
        return Decision.APPROVE

    # --------------------------------------------------------------- scoring
    def score_transaction(self, txn: TransactionRequest) -> TransactionRecord:
        """Score, decide on, and persist a single transaction."""
        started = perf_counter()

        history = self._repository.get_user_history(txn.user_id, RECENT_HISTORY_LIMIT)
        evaluation = rules_engine.evaluate(txn, history)
        ml_score = ml_scorer.score_transaction(txn, history)

        triggered_codes = evaluation.codes
        rule_details = list(evaluation.details)

        if ml_score >= ML_ANOMALY_THRESHOLD:
            triggered_codes.append(str(RuleCode.ML_ANOMALY))
            rule_details.append(
                TriggeredRule(
                    code=str(RuleCode.ML_ANOMALY),
                    description=RULE_DESCRIPTIONS[RuleCode.ML_ANOMALY],
                    points=_ml_uplift(ml_score),
                )
            )

        baseline_score = _clamp(evaluation.score + _ml_uplift(ml_score))

        if evaluation.score >= self._settings.ai_trigger_score:
            result = self._investigator.investigate(txn, evaluation, history, baseline_score)
            final_score = _clamp(result.verdict.adjusted_risk_score)
            typology = result.verdict.fraud_typology
            summary = result.verdict.analyst_summary
            ai_invoked = True
        else:
            final_score = baseline_score
            typology = str(FraudTypology.NOT_ASSESSED)
            summary = _NO_AI_SUMMARY
            ai_invoked = False

        decision = self._decide(final_score)
        record = TransactionRecord(
            transaction_id=txn.transaction_id,
            user_id=txn.user_id,
            amount=txn.amount,
            currency=txn.currency,
            merchant=txn.merchant,
            category=txn.category,
            location=txn.location,
            device_id=txn.device_id,
            timestamp=txn.timestamp,
            rule_score=evaluation.score,
            ml_anomaly_score=ml_score,
            final_risk_score=final_score,
            decision=decision,
            status=_DECISION_TO_STATUS[decision],
            triggered_rules=triggered_codes,
            rule_details=rule_details,
            fraud_typology=typology,
            analyst_summary=summary,
            ai_invoked=ai_invoked,
            processing_time_ms=round((perf_counter() - started) * 1000, 3),
        )

        self._repository.save_transaction(record)
        self._raise_alert(record)
        logger.info(
            "Scored %s user=%s rule=%d ml=%d final=%d decision=%s ai=%s",
            record.transaction_id,
            record.user_id,
            record.rule_score,
            record.ml_anomaly_score,
            record.final_risk_score,
            record.decision,
            record.ai_invoked,
        )
        return record

    def _raise_alert(self, record: TransactionRecord) -> None:
        """Generate an investigation alert, if one is warranted.

        Alerting must never break scoring: a monitoring platform that drops a
        payment because a notification failed has failed worse than one that
        misses a notification.
        """
        if self._alerts is None:
            return
        try:
            self._alerts.raise_for(record)
        except Exception:
            logger.exception("Alert generation failed for %s", record.transaction_id)

    # ------------------------------------------------------------- read side
    def list_transactions(self, limit: int = 200) -> list[TransactionRecord]:
        """Return processed transactions, newest first."""
        return self._repository.list_transactions(limit=limit)

    def list_customers(self) -> list[CustomerProfile]:
        """Monitored customers, for the console's customer picker."""
        return [
            CustomerProfile(
                user_id=profile.user_id,
                full_name=profile.full_name,
                home_location=profile.home_location,
            )
            for profile in self._repository.list_customers()
        ]

    def build_kpis(self, records: list[TransactionRecord]) -> KpiSummary:
        """Aggregate dashboard KPIs over the supplied records."""
        if not records:
            return KpiSummary(
                total_transactions=0,
                total_volume=0.0,
                flagged_count=0,
                blocked_count=0,
                blocked_volume=0.0,
                approved_count=0,
                avg_latency_ms=0.0,
                ai_invocations=0,
            )

        blocked = [r for r in records if r.decision == Decision.BLOCK]
        flagged = [r for r in records if r.decision == Decision.REVIEW]
        approved = [r for r in records if r.decision == Decision.APPROVE]

        return KpiSummary(
            total_transactions=len(records),
            total_volume=round(sum(r.amount for r in records), 2),
            flagged_count=len(flagged),
            blocked_count=len(blocked),
            blocked_volume=round(sum(r.amount for r in blocked), 2),
            approved_count=len(approved),
            avg_latency_ms=round(
                sum(r.processing_time_ms for r in records) / len(records), 3
            ),
            ai_invocations=sum(1 for r in records if r.ai_invoked),
        )

    def resolve(
        self, transaction_id: str, new_status: CaseStatus, resolved_by: str, note: str | None
    ) -> TransactionRecord | None:
        """Apply an analyst override, closing any alerts it answers."""
        record = self._repository.resolve_transaction(
            transaction_id=transaction_id,
            new_status=str(new_status),
            resolved_by=resolved_by,
            note=note,
        )
        if record is not None and self._alerts is not None:
            try:
                self._alerts.close_for_transaction(transaction_id, resolved_by)
            except Exception:
                logger.exception("Failed to close alerts for %s", transaction_id)
        return record
