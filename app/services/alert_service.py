"""Raises, dispatches and resolves investigation alerts.

An alert is generated for every REVIEW and BLOCK decision. Severity and the SLA
clock come from the decision and the final risk score, so a blocked high-value
transfer surfaces ahead of a borderline review.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from app.config import Settings, get_settings
from app.domain.constants import humanise_rule
from app.domain.enums import AlertSeverity, AlertStatus, Decision
from app.formatting import inr
from app.notifications.notifier import AlertNotifier, get_notifier
from app.repositories.alert_repository import AlertRepository
from app.repositories.base import TransactionRepository
from app.schemas.alert import AlertListResponse, AlertRecord
from app.schemas.transaction import TransactionRecord

logger = logging.getLogger(__name__)

ALERTABLE_DECISIONS = (Decision.REVIEW, Decision.BLOCK)


def severity_for(record: TransactionRecord) -> AlertSeverity:
    """Map a scored transaction onto an alert severity."""
    if record.decision == Decision.BLOCK:
        return AlertSeverity.CRITICAL
    return AlertSeverity.HIGH if record.final_risk_score >= 60 else AlertSeverity.MEDIUM


class AlertService:
    """Coordinates the alert repository and the outbound notifier."""

    def __init__(
        self,
        repository: AlertRepository | None = None,
        notifier: AlertNotifier | None = None,
        settings: Settings | None = None,
        customers: TransactionRepository | None = None,
    ) -> None:
        self._repository = repository or AlertRepository()
        self._notifier = notifier or get_notifier()
        self._settings = settings or get_settings()
        # Used only to resolve a customer's display name for the alert text.
        self._customers = customers

    def _customer_name(self, user_id: str) -> str:
        """Display name for a customer, falling back to their id."""
        try:
            history = self._customers.get_user_history(user_id, 1) if self._customers else None
        except Exception:
            logger.debug("Customer name lookup failed for %s", user_id)
            return user_id
        profile = history.profile if history else None
        return profile.full_name if profile and profile.full_name else user_id

    def _sla_due(self, severity: AlertSeverity, raised_at: datetime) -> datetime:
        """When this alert must be actioned by."""
        minutes = {
            AlertSeverity.CRITICAL: self._settings.alert_sla_minutes_critical,
            AlertSeverity.HIGH: self._settings.alert_sla_minutes_high,
            AlertSeverity.MEDIUM: self._settings.alert_sla_minutes_medium,
        }[severity]
        return raised_at + timedelta(minutes=minutes)

    def raise_for(self, record: TransactionRecord) -> AlertRecord | None:
        """Generate and dispatch an alert, if this decision warrants one."""
        if record.decision not in ALERTABLE_DECISIONS:
            return None

        severity = severity_for(record)
        raised_at = datetime.now(UTC)
        customer = self._customer_name(record.user_id)

        # Written to be read by a person: who, what, where, why, what next.
        verb = "Blocked" if record.decision == Decision.BLOCK else "Held for review"
        title = f"{verb}: {inr(record.amount)} to {record.merchant}"

        reasons = [humanise_rule(code) for code in record.triggered_rules]
        why = (
            "Why: " + "; ".join(reasons) + "."
            if reasons
            else "Why: no deterministic rule fired - the model scored this as unusual."
        )
        detail = (
            f"{customer} ({record.user_id}) attempted {inr(record.amount)} "
            f"at {record.merchant} in {record.location}.\n\n"
            f"{why}\n\n"
            f"Risk {record.final_risk_score}/100 "
            f"(rules {record.rule_score}, model {record.ml_anomaly_score}).\n\n"
            f"Assessment: {record.analyst_summary}"
        )

        result = self._notifier.dispatch(
            {
                "alert_type": "transaction_risk",
                "severity": str(severity),
                "title": title,
                "transaction_id": record.transaction_id,
                "user_id": record.user_id,
                "customer_name": customer,
                "amount": record.amount,
                "currency": record.currency,
                "merchant": record.merchant,
                "location": record.location,
                "decision": str(record.decision),
                "risk_score": record.final_risk_score,
                "reasons": reasons,
                "triggered_rules": record.triggered_rules,
                "fraud_typology": record.fraud_typology,
                "analyst_summary": record.analyst_summary,
                "raised_at": raised_at.isoformat(),
            }
        )

        alert = self._repository.create(
            transaction_id=record.transaction_id,
            user_id=record.user_id,
            severity=str(severity),
            title=title,
            detail=detail,
            risk_score=record.final_risk_score,
            amount=record.amount,
            sla_due_at=self._sla_due(severity, raised_at),
            dispatched=result.delivered,
        )
        logger.info(
            "Alert %s raised for %s (severity=%s, delivered=%s via %s)",
            alert.id,
            record.transaction_id,
            severity,
            result.delivered,
            result.channel,
        )
        return alert

    def feed(self, status: AlertStatus | None = None, limit: int = 200) -> AlertListResponse:
        """Alerts plus the summary the alert centre header needs."""
        return AlertListResponse(
            summary=self._repository.summarise(),
            alerts=self._repository.list_alerts(status=status, limit=limit),
        )

    def acknowledge(self, alert_id: int, actor: str) -> AlertRecord | None:
        """Mark an alert as being worked by `actor`."""
        return self._repository.transition(alert_id, AlertStatus.ACKNOWLEDGED, actor)

    def close(self, alert_id: int, actor: str) -> AlertRecord | None:
        """Close an alert."""
        return self._repository.transition(alert_id, AlertStatus.CLOSED, actor)

    def close_for_transaction(self, transaction_id: str, actor: str) -> int:
        """Close alerts whose underlying case has just been resolved."""
        return self._repository.close_for_transaction(transaction_id, actor)
