"""Authentication request/response contracts."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.domain.enums import AnalystRole


class LoginRequest(BaseModel):
    """Credentials submitted at sign-in."""

    model_config = ConfigDict(str_strip_whitespace=True)

    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class AnalystProfile(BaseModel):
    """The signed-in operator, as the console needs to render them."""

    username: str
    full_name: str
    email: str
    role: AnalystRole
    can_resolve_cases: bool
    last_login_at: datetime | None = None


class TokenResponse(BaseModel):
    """A successful sign-in."""

    access_token: str
    token_type: str = "bearer"
    expires_in_minutes: int
    analyst: AnalystProfile
