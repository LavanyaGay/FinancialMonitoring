"""Authenticates console operators and issues bearer tokens."""

from __future__ import annotations

import logging

from app.config import Settings, get_settings
from app.repositories.analyst_repository import AnalystAccount, AnalystRepository
from app.schemas.auth import AnalystProfile, TokenResponse
from app.security import create_access_token, verify_password

logger = logging.getLogger(__name__)


class AuthenticationError(Exception):
    """Raised when credentials are rejected."""


# One message for every failure mode, so the response never reveals whether a
# username exists.
_REJECTED = "Incorrect username or password."


def to_profile(account: AnalystAccount) -> AnalystProfile:
    """Project an account onto the public profile shape."""
    return AnalystProfile(
        username=account.username,
        full_name=account.full_name,
        email=account.email,
        role=account.role,
        can_resolve_cases=account.role.can_resolve_cases,
        last_login_at=account.last_login_at,
    )


class AuthService:
    """Verifies credentials and mints tokens."""

    def __init__(
        self,
        repository: AnalystRepository | None = None,
        settings: Settings | None = None,
    ) -> None:
        self._repository = repository or AnalystRepository()
        self._settings = settings or get_settings()

    def authenticate(self, username: str, password: str) -> TokenResponse:
        """Verify credentials and return a signed token.

        Raises AuthenticationError on any failure. A missing account still runs
        a password verification so the response time does not disclose whether
        the username exists.
        """
        account = self._repository.get(username)

        if account is None:
            verify_password(password, "pbkdf2_sha256$1$AA==$AA==")  # equalise timing
            logger.info("Sign-in rejected for unknown username %r", username)
            raise AuthenticationError(_REJECTED)

        if not verify_password(password, account.password_hash):
            logger.info("Sign-in rejected for %s: bad password", account.username)
            raise AuthenticationError(_REJECTED)

        if not account.is_active:
            logger.info("Sign-in rejected for %s: account disabled", account.username)
            raise AuthenticationError("This account has been disabled.")

        self._repository.record_login(account.username)
        token = create_access_token(account.username, str(account.role))
        logger.info("Analyst %s signed in as %s", account.username, account.role)

        return TokenResponse(
            access_token=token,
            expires_in_minutes=self._settings.jwt_expiry_minutes,
            analyst=to_profile(account),
        )

    def profile(self, username: str) -> AnalystProfile | None:
        """Current profile for a signed-in analyst, or None if they vanished."""
        account = self._repository.get(username)
        return to_profile(account) if account and account.is_active else None
