"""SQLAlchemy ORM models for the `financialsystem` database.

Generic column types are used throughout (no JSONB / native UUID) so the same
models run on PostgreSQL in production and SQLite in the test suite.
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.domain.enums import CaseStatus, Decision


def _utc_now() -> datetime:
    return datetime.now(UTC)


class User(Base):
    """A monitored account holder and their behavioural baseline."""

    __tablename__ = "users"

    user_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    full_name: Mapped[str] = mapped_column(String(128), nullable=False)
    home_location: Mapped[str] = mapped_column(String(128), nullable=False)
    account_opened_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    transactions: Mapped[list[Transaction]] = relationship(
        back_populates="user", cascade="all, delete-orphan", lazy="selectin"
    )


class Transaction(Base):
    """A scored transaction plus the full audit trail of how it was scored."""

    __tablename__ = "transactions"
    __table_args__ = (
        Index("ix_transactions_user_timestamp", "user_id", "timestamp"),
        Index("ix_transactions_decision", "decision"),
    )

    transaction_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False
    )

    # --- Transaction facts ---
    amount: Mapped[float] = mapped_column(Float, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR")
    merchant: Mapped[str] = mapped_column(String(128), nullable=False)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    location: Mapped[str] = mapped_column(String(128), nullable=False)
    device_id: Mapped[str] = mapped_column(String(128), nullable=False)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    # --- Risk assessment ---
    rule_score: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    ml_anomaly_score: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    final_risk_score: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    decision: Mapped[str] = mapped_column(String(16), nullable=False, default=Decision.APPROVE)
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default=CaseStatus.AUTO_APPROVED
    )
    triggered_rules: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    rule_details: Mapped[list] = mapped_column(JSON, nullable=False, default=list)

    # --- AI investigation ---
    fraud_typology: Mapped[str] = mapped_column(String(120), nullable=False, default="Not Assessed")
    analyst_summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    ai_invoked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    processing_time_ms: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)

    # --- Analyst resolution ---
    resolved_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    resolution_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    user: Mapped[User] = relationship(back_populates="transactions")


class AuditLog(Base):
    """Append-only trail of analyst actions, for compliance review."""

    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    transaction_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    action: Mapped[str] = mapped_column(String(32), nullable=False)
    actor: Mapped[str] = mapped_column(String(64), nullable=False)
    previous_status: Mapped[str] = mapped_column(String(24), nullable=False)
    new_status: Mapped[str] = mapped_column(String(24), nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
