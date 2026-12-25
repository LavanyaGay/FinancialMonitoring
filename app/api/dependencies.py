"""FastAPI dependency providers."""

from __future__ import annotations

from app.repositories.base import TransactionRepository
from app.repositories.factory import get_repository
from app.services.scoring_service import ScoringService


def get_transaction_repository() -> TransactionRepository:
    """Provide the configured storage backend."""
    return get_repository()


def get_scoring_service() -> ScoringService:
    """Provide a scoring service bound to the configured backend."""
    return ScoringService(repository=get_repository())
