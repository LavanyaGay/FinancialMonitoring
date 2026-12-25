"""Health and readiness endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.dependencies import get_transaction_repository
from app.config import get_settings
from app.repositories.base import TransactionRepository
from app.schemas.transaction import HealthResponse
from app.services.ai_investigator import get_investigator
from app.services.ml_scorer import ML_AVAILABLE

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse, summary="Service health")
def health(
    repository: TransactionRepository = Depends(get_transaction_repository),
) -> HealthResponse:
    """Report storage backend, AI mode and stored transaction count."""
    settings = get_settings()
    return HealthResponse(
        status="ok",
        storage_backend=settings.storage_backend,
        ai_mode=get_investigator().mode,
        model=settings.anthropic_model,
        ml_enabled=ML_AVAILABLE,
        alerts_dispatch="webhook" if settings.alerts_dispatch_enabled else "log-only",
        transactions_stored=repository.count(),
    )
