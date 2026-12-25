"""PostgreSQL-backed implementation of :class:`TransactionRepository`."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from app.db.models import AuditLog, Transaction, User
from app.db.session import session_scope
from app.domain.enums import CaseStatus
from app.repositories.base import (
    HistoryPoint,
    TransactionRepository,
    UserHistory,
    UserProfile,
)
from app.schemas.transaction import TransactionRecord, TriggeredRule

_DEFAULT_NAME_PREFIX = "Customer"


def _as_utc(value: datetime | None) -> datetime:
    """Normalise a possibly-naive DB timestamp to timezone-aware UTC."""
    if value is None:
        return datetime.now(UTC)
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value


def _to_record(row: Transaction) -> TransactionRecord:
    """Map an ORM row onto the API response model."""
    return TransactionRecord(
        transaction_id=row.transaction_id,
        user_id=row.user_id,
        amount=row.amount,
        currency=row.currency,
        merchant=row.merchant,
        category=row.category,
        location=row.location,
        device_id=row.device_id,
        timestamp=_as_utc(row.timestamp),
        rule_score=row.rule_score,
        ml_anomaly_score=row.ml_anomaly_score,
        final_risk_score=row.final_risk_score,
        decision=row.decision,
        status=row.status,
        triggered_rules=list(row.triggered_rules or []),
        rule_details=[TriggeredRule(**item) for item in (row.rule_details or [])],
        fraud_typology=row.fraud_typology,
        analyst_summary=row.analyst_summary,
        ai_invoked=row.ai_invoked,
        processing_time_ms=row.processing_time_ms,
        resolved_by=row.resolved_by,
        resolution_note=row.resolution_note,
    )


class SqlTransactionRepository(TransactionRepository):
    """Stores users, transactions and the analyst audit trail in PostgreSQL."""

    def ensure_user(self, user_id: str, home_location: str, full_name: str = "") -> None:
        with session_scope() as session:
            self._ensure_user_in_session(session, user_id, home_location, full_name)

    @staticmethod
    def _ensure_user_in_session(
        session: Session, user_id: str, home_location: str, full_name: str = ""
    ) -> None:
        if session.get(User, user_id) is not None:
            return
        session.add(
            User(
                user_id=user_id,
                full_name=full_name or f"{_DEFAULT_NAME_PREFIX} {user_id}",
                home_location=home_location,
            )
        )
        session.flush()

    def list_customers(self) -> list[UserProfile]:
        with session_scope() as session:
            rows = session.scalars(select(User).order_by(User.full_name)).all()
            return [
                UserProfile(
                    user_id=row.user_id,
                    full_name=row.full_name,
                    home_location=row.home_location,
                )
                for row in rows
            ]

    def get_user_history(self, user_id: str, limit: int) -> UserHistory:
        with session_scope() as session:
            user = session.get(User, user_id)
            profile = (
                UserProfile(
                    user_id=user.user_id,
                    full_name=user.full_name,
                    home_location=user.home_location,
                )
                if user
                else None
            )

            rows = session.scalars(
                select(Transaction)
                .where(Transaction.user_id == user_id)
                .order_by(desc(Transaction.timestamp))
                .limit(limit)
            ).all()

            aggregate = session.execute(
                select(
                    func.count(Transaction.transaction_id),
                    func.coalesce(func.avg(Transaction.amount), 0.0),
                ).where(Transaction.user_id == user_id)
            ).one()

            devices = set(
                session.scalars(
                    select(Transaction.device_id).where(Transaction.user_id == user_id).distinct()
                ).all()
            )

            return UserHistory(
                user_id=user_id,
                profile=profile,
                recent=[
                    HistoryPoint(
                        transaction_id=row.transaction_id,
                        amount=row.amount,
                        location=row.location,
                        device_id=row.device_id,
                        timestamp=_as_utc(row.timestamp),
                        merchant=row.merchant,
                        category=row.category,
                    )
                    for row in rows
                ],
                known_devices=devices,
                transaction_count=int(aggregate[0]),
                average_amount=float(aggregate[1]),
            )

    def save_transaction(self, record: TransactionRecord) -> None:
        with session_scope() as session:
            self._ensure_user_in_session(session, record.user_id, record.location)
            session.merge(
                Transaction(
                    transaction_id=record.transaction_id,
                    user_id=record.user_id,
                    amount=record.amount,
                    currency=record.currency,
                    merchant=record.merchant,
                    category=record.category,
                    location=record.location,
                    device_id=record.device_id,
                    timestamp=record.timestamp,
                    rule_score=record.rule_score,
                    ml_anomaly_score=record.ml_anomaly_score,
                    final_risk_score=record.final_risk_score,
                    decision=str(record.decision),
                    status=str(record.status),
                    triggered_rules=record.triggered_rules,
                    rule_details=[item.model_dump() for item in record.rule_details],
                    fraud_typology=record.fraud_typology,
                    analyst_summary=record.analyst_summary,
                    ai_invoked=record.ai_invoked,
                    processing_time_ms=record.processing_time_ms,
                )
            )

    def list_transactions(self, limit: int = 200) -> list[TransactionRecord]:
        with session_scope() as session:
            rows = session.scalars(
                select(Transaction).order_by(desc(Transaction.timestamp)).limit(limit)
            ).all()
            return [_to_record(row) for row in rows]

    def get_transaction(self, transaction_id: str) -> TransactionRecord | None:
        with session_scope() as session:
            row = session.get(Transaction, transaction_id)
            return _to_record(row) if row else None

    def resolve_transaction(
        self, transaction_id: str, new_status: str, resolved_by: str, note: str | None
    ) -> TransactionRecord | None:
        with session_scope() as session:
            row = session.get(Transaction, transaction_id)
            if row is None:
                return None

            previous_status = row.status
            row.status = new_status
            row.resolved_by = resolved_by
            row.resolution_note = note
            row.resolved_at = datetime.now(UTC)

            session.add(
                AuditLog(
                    transaction_id=transaction_id,
                    action="MANUAL_OVERRIDE",
                    actor=resolved_by,
                    previous_status=previous_status,
                    new_status=new_status,
                    note=note,
                )
            )
            session.flush()
            return _to_record(row)

    def count(self) -> int:
        with session_scope() as session:
            return int(session.scalar(select(func.count(Transaction.transaction_id))) or 0)

    def pending_review_ids(self) -> list[str]:
        """Transaction ids still awaiting an analyst decision."""
        with session_scope() as session:
            return list(
                session.scalars(
                    select(Transaction.transaction_id).where(
                        Transaction.status == CaseStatus.PENDING_REVIEW
                    )
                ).all()
            )
