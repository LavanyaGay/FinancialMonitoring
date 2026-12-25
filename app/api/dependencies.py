"""FastAPI dependency providers, including authentication and role gating."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.domain.enums import AnalystRole
from app.repositories.alert_repository import AlertRepository
from app.repositories.analyst_repository import AnalystRepository
from app.repositories.base import TransactionRepository
from app.repositories.factory import get_repository
from app.schemas.auth import AnalystProfile
from app.security import InvalidTokenError, decode_access_token
from app.services.alert_service import AlertService
from app.services.auth_service import AuthService
from app.services.scoring_service import ScoringService

# auto_error=False so a missing header produces our 401 with a useful message
# rather than FastAPI's bare 403.
_bearer = HTTPBearer(auto_error=False, description="Analyst bearer token")

_UNAUTHENTICATED = "Not authenticated. Sign in to obtain a token."


def get_transaction_repository() -> TransactionRepository:
    """Provide the configured transaction storage backend."""
    return get_repository()


def get_scoring_service() -> ScoringService:
    """Provide a scoring service bound to the configured backend."""
    repository = get_repository()
    return ScoringService(
        repository=repository, alerts=AlertService(customers=repository)
    )


def get_auth_service() -> AuthService:
    """Provide the authentication service."""
    return AuthService(repository=AnalystRepository())


def get_alert_service() -> AlertService:
    """Provide the alert service."""
    return AlertService(repository=AlertRepository())


def get_current_analyst(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    auth: Annotated[AuthService, Depends(get_auth_service)],
) -> AnalystProfile:
    """Resolve the signed-in analyst from the bearer token.

    The profile is re-read from storage on every request rather than trusted
    from the token, so a disabled account or a role change takes effect without
    waiting for the token to expire.
    """
    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=_UNAUTHENTICATED,
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        claims = decode_access_token(credentials.credentials)
    except InvalidTokenError as error:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(error),
            headers={"WWW-Authenticate": "Bearer"},
        ) from error

    profile = auth.profile(str(claims.get("sub", "")))
    if profile is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="This account is no longer active.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return profile


def require_role(minimum: AnalystRole):
    """Build a dependency that enforces a minimum role.

    Endpoints declare the least privilege they need; the hierarchy lives in
    AnalystRole.outranks rather than in a list at each call site.
    """

    def _guard(
        analyst: Annotated[AnalystProfile, Depends(get_current_analyst)],
    ) -> AnalystProfile:
        if not analyst.role.outranks(minimum):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    f"Your role ({analyst.role}) cannot perform this action. "
                    f"{minimum} or higher is required."
                ),
            )
        return analyst

    return _guard
