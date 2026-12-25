"""Alert request/response contracts."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.domain.enums import AlertSeverity, AlertStatus


class AlertRecord(BaseModel):
    """An investigation alert as exposed by the API."""

    id: int
    transaction_id: str
    user_id: str
    severity: AlertSeverity
    status: AlertStatus
    title: str
    detail: str
    risk_score: int = Field(ge=0, le=100)
    amount: float
    customer_name: str = ""
    assigned_to: str | None = None
    assigned_to_name: str | None = None
    assigned_to_role: str | None = None
    sla_due_at: datetime
    acknowledged_at: datetime | None = None
    closed_at: datetime | None = None
    dispatched: bool
    created_at: datetime
    is_overdue: bool


class AlertSummary(BaseModel):
    """Counts for the alert centre header."""

    open_count: int = Field(ge=0)
    acknowledged_count: int = Field(ge=0)
    closed_count: int = Field(ge=0)
    overdue_count: int = Field(ge=0)
    critical_open: int = Field(ge=0)


class AlertListResponse(BaseModel):
    """Alert feed plus its summary."""

    summary: AlertSummary
    alerts: list[AlertRecord]


class AlertActionRequest(BaseModel):
    """Acknowledge or close an alert."""

    model_config = ConfigDict(str_strip_whitespace=True)

    note: str | None = Field(default=None, max_length=1000)
