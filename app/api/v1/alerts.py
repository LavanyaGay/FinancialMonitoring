"""Alert centre endpoints."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.dependencies import get_alert_service, get_current_analyst, require_role
from app.domain.enums import AlertStatus, AnalystRole
from app.schemas.alert import AlertActionRequest, AlertListResponse, AlertRecord
from app.schemas.auth import AnalystProfile
from app.services.alert_service import AlertService

router = APIRouter(prefix="/alerts", tags=["alerts"])

_NOT_FOUND = "Alert not found"


@router.get("", response_model=AlertListResponse, summary="List alerts")
def list_alerts(
    _analyst: Annotated[AnalystProfile, Depends(get_current_analyst)],
    service: Annotated[AlertService, Depends(get_alert_service)],
    status_filter: AlertStatus | None = Query(default=None, alias="status"),
    limit: int = Query(default=200, ge=1, le=1000),
) -> AlertListResponse:
    """Alerts newest-first with summary counts. Any signed-in role may read."""
    return service.feed(status=status_filter, limit=limit)


@router.post(
    "/{alert_id}/acknowledge",
    response_model=AlertRecord,
    summary="Take ownership of an alert",
)
def acknowledge(
    alert_id: int,
    payload: AlertActionRequest,
    analyst: Annotated[AnalystProfile, Depends(require_role(AnalystRole.ANALYST))],
    service: Annotated[AlertService, Depends(get_alert_service)],
) -> AlertRecord:
    """Assign the alert to the signed-in analyst."""
    del payload  # the note is accepted for symmetry; the assignee is the record
    alert = service.acknowledge(alert_id, analyst.username)
    if alert is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=_NOT_FOUND)
    return alert


@router.post("/{alert_id}/close", response_model=AlertRecord, summary="Close an alert")
def close(
    alert_id: int,
    payload: AlertActionRequest,
    analyst: Annotated[AnalystProfile, Depends(require_role(AnalystRole.ANALYST))],
    service: Annotated[AlertService, Depends(get_alert_service)],
) -> AlertRecord:
    """Close the alert once the investigation is finished."""
    del payload
    alert = service.close(alert_id, analyst.username)
    if alert is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=_NOT_FOUND)
    return alert
