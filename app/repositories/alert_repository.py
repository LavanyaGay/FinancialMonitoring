"""Storage for investigation alerts. SQL-only, like the analyst store."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import desc, select

from app.db.models import Alert, Analyst, User
from app.db.session import session_scope
from app.domain.enums import AlertStatus
from app.schemas.alert import AlertRecord, AlertSummary

_OPEN_STATES = (AlertStatus.OPEN, AlertStatus.ACKNOWLEDGED)


def _as_utc(value: datetime | None) -> datetime | None:
    """Normalise a possibly-naive DB timestamp to timezone-aware UTC."""
    if value is None:
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value


def _to_record(
    row: Alert,
    *,
    now: datetime,
    customer_name: str = "",
    assignee: tuple[str, str] | None = None,
) -> AlertRecord:
    due = _as_utc(row.sla_due_at)
    unresolved = row.status in _OPEN_STATES
    return AlertRecord(
        id=row.id,
        transaction_id=row.transaction_id,
        user_id=row.user_id,
        severity=row.severity,
        status=row.status,
        title=row.title,
        detail=row.detail,
        risk_score=row.risk_score,
        amount=row.amount,
        customer_name=customer_name or row.user_id,
        assigned_to=row.assigned_to,
        assigned_to_name=assignee[0] if assignee else None,
        assigned_to_role=assignee[1] if assignee else None,
        sla_due_at=due,
        acknowledged_at=_as_utc(row.acknowledged_at),
        closed_at=_as_utc(row.closed_at),
        dispatched=row.dispatched,
        created_at=_as_utc(row.created_at) or now,
        is_overdue=bool(unresolved and due and due < now),
    )


def _name_maps(session, rows: list[Alert]) -> tuple[dict[str, str], dict[str, tuple[str, str]]]:
    """Resolve customer and analyst display names for a page of alerts.

    Two batched queries rather than one per row: the alert feed is the most
    frequently polled endpoint in the console.
    """
    user_ids = {row.user_id for row in rows}
    assignees = {row.assigned_to for row in rows if row.assigned_to}

    customers = (
        dict(session.execute(select(User.user_id, User.full_name).where(
            User.user_id.in_(user_ids))).all())
        if user_ids
        else {}
    )
    analysts = (
        {
            username: (full_name, role)
            for username, full_name, role in session.execute(
                select(Analyst.username, Analyst.full_name, Analyst.role).where(
                    Analyst.username.in_(assignees)
                )
            ).all()
        }
        if assignees
        else {}
    )
    return customers, analysts


class AlertRepository:
    """Creates alerts and drives their lifecycle."""

    def create(
        self,
        *,
        transaction_id: str,
        user_id: str,
        severity: str,
        title: str,
        detail: str,
        risk_score: int,
        amount: float,
        sla_due_at: datetime,
        dispatched: bool,
    ) -> AlertRecord:
        """Raise a new alert."""
        with session_scope() as session:
            row = Alert(
                transaction_id=transaction_id,
                user_id=user_id,
                severity=severity,
                status=str(AlertStatus.OPEN),
                title=title,
                detail=detail,
                risk_score=risk_score,
                amount=amount,
                sla_due_at=sla_due_at,
                dispatched=dispatched,
            )
            session.add(row)
            session.flush()
            return _to_record(row, now=datetime.now(UTC))

    def list_alerts(
        self, status: AlertStatus | None = None, limit: int = 200
    ) -> list[AlertRecord]:
        """Alerts newest-first, optionally filtered by status."""
        now = datetime.now(UTC)
        with session_scope() as session:
            query = select(Alert).order_by(desc(Alert.created_at)).limit(limit)
            if status is not None:
                query = query.where(Alert.status == str(status))
            rows = list(session.scalars(query).all())
            customers, analysts = _name_maps(session, rows)
            return [
                _to_record(
                    row,
                    now=now,
                    customer_name=customers.get(row.user_id, ""),
                    assignee=analysts.get(row.assigned_to or ""),
                )
                for row in rows
            ]

    def summarise(self) -> AlertSummary:
        """Counts for the alert-centre header."""
        now = datetime.now(UTC)
        with session_scope() as session:
            rows = session.scalars(select(Alert)).all()
            records = [_to_record(row, now=now) for row in rows]

        return AlertSummary(
            open_count=sum(1 for r in records if r.status == AlertStatus.OPEN),
            acknowledged_count=sum(1 for r in records if r.status == AlertStatus.ACKNOWLEDGED),
            closed_count=sum(1 for r in records if r.status == AlertStatus.CLOSED),
            overdue_count=sum(1 for r in records if r.is_overdue),
            critical_open=sum(
                1 for r in records if r.severity == "CRITICAL" and r.status in _OPEN_STATES
            ),
        )

    def transition(
        self, alert_id: int, new_status: AlertStatus, actor: str
    ) -> AlertRecord | None:
        """Acknowledge or close an alert. Returns None when it does not exist."""
        now = datetime.now(UTC)
        with session_scope() as session:
            row = session.get(Alert, alert_id)
            if row is None:
                return None

            row.status = str(new_status)
            row.assigned_to = actor
            if new_status is AlertStatus.ACKNOWLEDGED:
                row.acknowledged_at = now
            elif new_status is AlertStatus.CLOSED:
                row.closed_at = now
                row.acknowledged_at = row.acknowledged_at or now
            session.flush()
            customers, analysts = _name_maps(session, [row])
            return _to_record(
                row,
                now=now,
                customer_name=customers.get(row.user_id, ""),
                assignee=analysts.get(row.assigned_to or ""),
            )

    def close_for_transaction(self, transaction_id: str, actor: str) -> int:
        """Close every open alert for a transaction. Returns how many changed.

        Called when an analyst resolves the underlying case, so the alert centre
        does not keep showing work that is already done.
        """
        now = datetime.now(UTC)
        with session_scope() as session:
            rows = session.scalars(
                select(Alert).where(
                    Alert.transaction_id == transaction_id,
                    Alert.status.in_([str(s) for s in _OPEN_STATES]),
                )
            ).all()
            for row in rows:
                row.status = str(AlertStatus.CLOSED)
                row.closed_at = now
                row.acknowledged_at = row.acknowledged_at or now
                row.assigned_to = actor
            return len(rows)

    def count(self) -> int:
        """Total alerts raised."""
        with session_scope() as session:
            return len(session.scalars(select(Alert.id)).all())
