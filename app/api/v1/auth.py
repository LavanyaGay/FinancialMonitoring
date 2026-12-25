"""Sign-in and current-session endpoints."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status

from app.api.dependencies import get_auth_service, get_current_analyst
from app.schemas.auth import AnalystProfile, LoginRequest, TokenResponse
from app.services.auth_service import AuthenticationError, AuthService

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login", response_model=TokenResponse, summary="Sign in")
def login(
    payload: LoginRequest,
    auth: Annotated[AuthService, Depends(get_auth_service)],
) -> TokenResponse:
    """Exchange credentials for a bearer token."""
    try:
        return auth.authenticate(payload.username, payload.password)
    except AuthenticationError as error:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(error),
            headers={"WWW-Authenticate": "Bearer"},
        ) from error


@router.get("/me", response_model=AnalystProfile, summary="Current analyst")
def me(
    analyst: Annotated[AnalystProfile, Depends(get_current_analyst)],
) -> AnalystProfile:
    """Return the signed-in analyst and what they are allowed to do."""
    return analyst
