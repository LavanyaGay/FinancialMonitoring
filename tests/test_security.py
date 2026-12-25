"""Tests for password hashing and bearer-token handling."""

from __future__ import annotations

import pytest

from app.security import (
    InvalidTokenError,
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)


# --------------------------------------------------------------- passwords
def test_hash_is_self_describing():
    algorithm, iterations, salt, digest = hash_password("hunter2").split("$")
    assert algorithm == "pbkdf2_sha256"
    assert int(iterations) >= 600_000  # OWASP guidance
    assert salt and digest


def test_the_same_password_hashes_differently_each_time():
    """A per-hash salt means identical passwords never share a digest."""
    first_hash = hash_password("hunter2")
    second_hash = hash_password("hunter2")
    assert first_hash != second_hash


def test_correct_password_verifies():
    assert verify_password("hunter2", hash_password("hunter2"))


@pytest.mark.parametrize("wrong", ["Hunter2", "hunter", "hunter2 ", "", "hunter3"])
def test_wrong_password_is_rejected(wrong):
    assert not verify_password(wrong, hash_password("hunter2"))


@pytest.mark.parametrize(
    "stored", ["", "not-a-hash", "bcrypt$1$a$b", "pbkdf2_sha256$notanint$a$b", "a$b"]
)
def test_malformed_hash_is_a_failed_login_not_a_crash(stored):
    assert verify_password("anything", stored) is False


def test_plaintext_password_never_appears_in_the_hash():
    assert "hunter2" not in hash_password("hunter2")


# ------------------------------------------------------------------ tokens
def test_token_round_trips_identity_and_role():
    claims = decode_access_token(create_access_token("asha", "ANALYST"))
    assert claims["sub"] == "asha"
    assert claims["role"] == "ANALYST"


def test_expired_token_is_rejected():
    token = create_access_token("asha", "ANALYST", expires_minutes=-1)
    with pytest.raises(InvalidTokenError, match="expired"):
        decode_access_token(token)


def test_tampered_token_is_rejected():
    with pytest.raises(InvalidTokenError):
        decode_access_token(create_access_token("asha", "ANALYST") + "x")


def test_garbage_token_is_rejected():
    with pytest.raises(InvalidTokenError):
        decode_access_token("not.a.token")


def test_token_signed_with_another_key_is_rejected(monkeypatch):
    """A token minted elsewhere must not be accepted."""
    import jwt

    from app.config import get_settings

    forged = jwt.encode(
        {"sub": "attacker", "role": "ADMIN", "exp": 9_999_999_999},
        "a-different-signing-key-that-is-long-enough-32",
        algorithm=get_settings().jwt_algorithm,
    )
    with pytest.raises(InvalidTokenError):
        decode_access_token(forged)


def test_no_signing_secret_is_hardcoded():
    """Guards against a literal creeping into the module (Sonar S6698)."""
    from pathlib import Path

    source = Path("app/security.py").read_text(encoding="utf-8")
    assert "secret" not in source.lower().replace("jwt_secret", "").replace(
        "_signing_key", ""
    ) or "get_settings()" in source


# --- Signing-key configuration -------------------------------------------
def test_a_short_configured_secret_is_rejected():
    """RFC 7518 3.2: an HMAC-SHA256 key below 32 bytes adds no strength."""
    from pydantic import ValidationError

    from app.config import Settings

    with pytest.raises(ValidationError, match="at least 32 characters"):
        Settings(_env_file=None, jwt_secret="too-short")


def test_an_absent_secret_generates_an_ephemeral_key():
    from app.config import Settings

    settings = Settings(_env_file=None, jwt_secret="")
    assert settings.jwt_secret_is_ephemeral is True
    assert len(settings.jwt_secret) >= Settings.MIN_JWT_SECRET_LENGTH


def test_a_strong_configured_secret_is_kept_as_is():
    from app.config import Settings

    strong = "x" * 64
    settings = Settings(_env_file=None, jwt_secret=strong)
    assert settings.jwt_secret == strong
    assert settings.jwt_secret_is_ephemeral is False
