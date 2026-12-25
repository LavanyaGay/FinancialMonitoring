"""Password hashing and bearer-token handling.

Passwords use PBKDF2-HMAC-SHA256 from the standard library at the OWASP-
recommended iteration count, so there is no native build dependency. The stored
format is self-describing, which lets the cost factor be raised later without
invalidating existing hashes.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt

from app.config import get_settings

logger = logging.getLogger(__name__)

_ALGORITHM = "pbkdf2_sha256"
_ITERATIONS = 600_000  # OWASP guidance for PBKDF2-HMAC-SHA256
_SALT_BYTES = 16


class InvalidTokenError(Exception):
    """Raised when a bearer token is missing, malformed, or expired."""


# ------------------------------------------------------------------ passwords
def hash_password(password: str, *, iterations: int = _ITERATIONS) -> str:
    """Return a self-describing PBKDF2 hash: algorithm$iterations$salt$digest."""
    salt = secrets.token_bytes(_SALT_BYTES)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iterations)
    return "$".join(
        (
            _ALGORITHM,
            str(iterations),
            base64.b64encode(salt).decode(),
            base64.b64encode(digest).decode(),
        )
    )


def verify_password(password: str, stored: str) -> bool:
    """Constant-time check of a password against a stored hash."""
    try:
        algorithm, raw_iterations, raw_salt, raw_digest = stored.split("$")
        if algorithm != _ALGORITHM:
            return False
        expected = base64.b64decode(raw_digest)
        salt = base64.b64decode(raw_salt)
        iterations = int(raw_iterations)
    except (ValueError, TypeError):
        # A malformed hash is a failed login, never a crash.
        return False

    candidate = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iterations)
    return hmac.compare_digest(candidate, expected)


# --------------------------------------------------------------------- tokens
def _signing_key() -> str:
    """The JWT signing key, from settings.

    `Settings` generates a random key when none is configured, so no secret is
    ever hardcoded. See `Settings.jwt_secret`.
    """
    return get_settings().jwt_secret


def create_access_token(username: str, role: str, *, expires_minutes: int | None = None) -> str:
    """Mint a signed bearer token carrying the analyst's identity and role."""
    settings = get_settings()
    minutes = expires_minutes if expires_minutes is not None else settings.jwt_expiry_minutes
    issued = datetime.now(UTC)
    payload: dict[str, Any] = {
        "sub": username,
        "role": role,
        "iat": issued,
        "exp": issued + timedelta(minutes=minutes),
    }
    return jwt.encode(payload, _signing_key(), algorithm=get_settings().jwt_algorithm)


def decode_access_token(token: str) -> dict[str, Any]:
    """Verify a bearer token and return its claims.

    Raises InvalidTokenError for anything that is not a currently-valid token, so
    callers never have to distinguish between expired, tampered and malformed.
    """
    try:
        return jwt.decode(
            token,
            _signing_key(),
            algorithms=[get_settings().jwt_algorithm],
            options={"require": ["exp", "sub"]},
        )
    except jwt.ExpiredSignatureError as error:
        raise InvalidTokenError("Session expired - sign in again.") from error
    except jwt.InvalidTokenError as error:
        raise InvalidTokenError("Invalid authentication token.") from error
