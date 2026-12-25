"""The monitored customers the console can score transactions against."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.dependencies import get_scoring_service
from app.schemas.transaction import CustomerListResponse
from app.services.scoring_service import ScoringService

router = APIRouter(prefix="/customers", tags=["customers"])


@router.get("", response_model=CustomerListResponse, summary="List monitored customers")
def list_customers(
    service: ScoringService = Depends(get_scoring_service),
) -> CustomerListResponse:
    """Customers, name first - an analyst picks a person, not an id."""
    return CustomerListResponse(customers=service.list_customers())
