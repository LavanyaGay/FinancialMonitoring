"""Transaction scoring, feed and analyst-resolution endpoints."""

from __future__ import annotations

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.dependencies import get_scoring_service, require_role
from app.domain.enums import AnalystRole
from app.schemas.auth import AnalystProfile
from app.schemas.transaction import (
    ResolveRequest,
    RiskAssessmentResponse,
    TransactionListResponse,
    TransactionRecord,
    TransactionRequest,
)
from app.services.scoring_service import ScoringService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/transactions", tags=["transactions"])

_NOT_FOUND = "Transaction not found"


@router.post(
    "/score",
    response_model=RiskAssessmentResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Score and store a transaction",
)
def score_transaction(
    payload: TransactionRequest,
    service: ScoringService = Depends(get_scoring_service),
) -> RiskAssessmentResponse:
    """Run the rules engine, ML scorer and (when triggered) the AI investigator."""
    record = service.score_transaction(payload)
    return RiskAssessmentResponse(**record.model_dump())


@router.get(
    "",
    response_model=TransactionListResponse,
    summary="List processed transactions with KPIs",
)
def list_transactions(
    limit: int = Query(default=200, ge=1, le=1000),
    service: ScoringService = Depends(get_scoring_service),
) -> TransactionListResponse:
    """Return processed transactions newest-first plus aggregate KPIs."""
    records = service.list_transactions(limit=limit)
    return TransactionListResponse(kpis=service.build_kpis(records), transactions=records)


@router.post(
    "/{transaction_id}/resolve",
    response_model=TransactionRecord,
    summary="Analyst override of an automated decision",
)
def resolve_transaction(
    transaction_id: str,
    payload: ResolveRequest,
    analyst: Annotated[AnalystProfile, Depends(require_role(AnalystRole.ANALYST))],
    service: ScoringService = Depends(get_scoring_service),
) -> TransactionRecord:
    """Manually approve or block a flagged transaction and write an audit entry.

    Requires the ANALYST role or higher: a VIEWER can read every case but change
    none. The actor written to `audit_logs` is the authenticated username, not a
    value supplied by the caller, so the trail cannot be forged.
    """
    record = service.resolve(
        transaction_id=transaction_id,
        new_status=payload.decision,
        resolved_by=analyst.username,
        note=payload.note,
    )
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=_NOT_FOUND)

    logger.info(
        "Transaction %s manually set to %s by %s (%s)",
        transaction_id,
        payload.decision,
        analyst.username,
        analyst.role,
    )
    return record
