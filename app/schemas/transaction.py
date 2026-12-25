"""Pydantic v2 request/response models for the transaction monitoring API."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.domain.enums import CaseStatus, Decision

Score = Annotated[int, Field(ge=0, le=100)]

_NON_EMPTY = Field(min_length=1, max_length=128)


def _utc_now() -> datetime:
    """Timezone-aware current time (SonarQube flags naive utcnow())."""
    return datetime.now(UTC)


class TransactionRequest(BaseModel):
    """Inbound transaction submitted for real-time scoring."""

    model_config = ConfigDict(str_strip_whitespace=True)

    transaction_id: str = _NON_EMPTY
    user_id: str = _NON_EMPTY
    amount: float = Field(gt=0, le=1_000_000_000)
    currency: str = Field(default="INR", min_length=3, max_length=3)
    merchant: str = _NON_EMPTY
    category: str = _NON_EMPTY
    location: str = _NON_EMPTY
    device_id: str = _NON_EMPTY
    timestamp: datetime = Field(default_factory=_utc_now)

    @field_validator("currency")
    @classmethod
    def _upper_currency(cls, value: str) -> str:
        return value.upper()

    @field_validator("timestamp")
    @classmethod
    def _ensure_tz(cls, value: datetime) -> datetime:
        """Treat naive timestamps as UTC so comparisons never raise."""
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value


class TriggeredRule(BaseModel):
    """A single rule that fired, with its contribution to the score."""

    code: str
    description: str
    points: int = Field(ge=0, le=100)


class RiskAssessmentResponse(BaseModel):
    """Full risk assessment returned by the scoring endpoint."""

    transaction_id: str
    user_id: str
    rule_score: Score
    ml_anomaly_score: Score
    final_risk_score: Score
    decision: Decision
    status: CaseStatus
    triggered_rules: list[str]
    rule_details: list[TriggeredRule] = Field(default_factory=list)
    fraud_typology: str
    analyst_summary: str
    ai_invoked: bool
    processing_time_ms: float = Field(ge=0)


class TransactionRecord(RiskAssessmentResponse):
    """A scored transaction as persisted and replayed to the dashboard."""

    amount: float
    currency: str
    merchant: str
    category: str
    location: str
    device_id: str
    timestamp: datetime
    resolved_by: str | None = None
    resolution_note: str | None = None


class KpiSummary(BaseModel):
    """Aggregate KPIs for the operations dashboard."""

    total_transactions: int = Field(ge=0)
    total_volume: float = Field(ge=0)
    flagged_count: int = Field(ge=0)
    blocked_count: int = Field(ge=0)
    blocked_volume: float = Field(ge=0)
    approved_count: int = Field(ge=0)
    avg_latency_ms: float = Field(ge=0)
    ai_invocations: int = Field(ge=0)


class TransactionListResponse(BaseModel):
    """Paged transaction feed plus KPI roll-up."""

    kpis: KpiSummary
    transactions: list[TransactionRecord]


class CustomerProfile(BaseModel):
    """A monitored customer, as the console's picker needs them."""

    user_id: str
    full_name: str
    home_location: str

    @property
    def label(self) -> str:
        """Name first, id second - the analyst recognises the name."""
        return f"{self.full_name} ({self.user_id})"


class CustomerListResponse(BaseModel):
    """Every monitored customer."""

    customers: list[CustomerProfile]


class ResolveRequest(BaseModel):
    """Analyst override of an automated decision.

    There is deliberately no `resolved_by` field. The actor is taken from the
    verified bearer token, so the audit trail records who the server
    authenticated rather than whatever name the caller typed.
    """

    model_config = ConfigDict(str_strip_whitespace=True)

    decision: CaseStatus
    note: str | None = Field(default=None, max_length=1000)

    @field_validator("decision")
    @classmethod
    def _only_manual_outcomes(cls, value: CaseStatus) -> CaseStatus:
        allowed = {CaseStatus.APPROVED, CaseStatus.BLOCKED}
        if value not in allowed:
            raise ValueError("decision must be APPROVED or BLOCKED")
        return value


class AiVerdict(BaseModel):
    """Structured output contract for the Claude investigation agent."""

    adjusted_risk_score: Score
    fraud_typology: str = Field(min_length=1, max_length=120)
    analyst_summary: str = Field(min_length=1, max_length=1000)


class HealthResponse(BaseModel):
    """Service health payload."""

    status: str
    storage_backend: str
    ai_mode: str
    model: str
    ml_enabled: bool
    alerts_dispatch: str
    transactions_stored: int
