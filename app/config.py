"""Central application configuration, loaded from the environment / .env file."""

from __future__ import annotations

import secrets
from functools import lru_cache
from typing import ClassVar, Literal
from urllib.parse import quote_plus

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

StorageBackend = Literal["sql", "dynamodb"]


class Settings(BaseSettings):
    """Runtime settings.

    Every value has a safe local default so the API boots with no .env present.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # --- Storage -----------------------------------------------------------
    storage_backend: StorageBackend = "sql"
    # Credentials are assembled from discrete settings rather than embedded in a
    # URL literal, so no password string ever lives in source control.
    # Override DB_URL directly to point at a managed instance.
    db_url: str = ""
    db_driver: str = "postgresql+psycopg"
    db_host: str = "localhost"
    db_port: int = 5432
    db_name: str = "financialsystem"
    db_user: str = "financial"
    db_password: str = ""
    db_echo: bool = False
    dynamodb_table: str = "FraudTransactions"
    aws_region: str = "ap-south-1"
    # Point at DynamoDB Local (http://localhost:8002) to exercise the real
    # boto3 client without an AWS account. Empty means the AWS endpoint.
    dynamodb_endpoint_url: str = ""

    # --- Authentication ----------------------------------------------------
    # Left empty by default so no signing secret is ever committed. When unset,
    # a random per-process key is generated: tokens then stop working across a
    # restart, which is fine locally and loudly wrong for a deployment.
    jwt_secret: str = ""
    jwt_secret_is_ephemeral: bool = False
    jwt_algorithm: str = "HS256"
    jwt_expiry_minutes: int = Field(default=480, ge=5, le=10_080)
    seed_analyst_password: str = "changeme"

    # --- Alerting ----------------------------------------------------------
    alert_webhook_url: str = ""
    alert_webhook_timeout: float = Field(default=5.0, gt=0, le=60)
    alert_sla_minutes_critical: int = Field(default=60, ge=1)
    alert_sla_minutes_high: int = Field(default=240, ge=1)
    alert_sla_minutes_medium: int = Field(default=1440, ge=1)

    # --- AI layer ----------------------------------------------------------
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-haiku-4-5"
    ai_max_tokens: int = Field(default=1024, ge=256, le=8192)
    ai_timeout_seconds: float = Field(default=12.0, gt=0)

    # --- Scoring thresholds ------------------------------------------------
    ai_trigger_score: int = Field(default=40, ge=0, le=100)
    review_score: int = Field(default=40, ge=0, le=100)
    block_score: int = Field(default=75, ge=0, le=100)

    # --- Operational -------------------------------------------------------
    log_level: str = "INFO"
    seed_on_startup: bool = True
    api_base_url: str = "http://localhost:8000"

    @field_validator("log_level")
    @classmethod
    def _normalise_log_level(cls, value: str) -> str:
        allowed = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
        upper = value.upper()
        if upper not in allowed:
            raise ValueError(f"log_level must be one of {sorted(allowed)}")
        return upper

    @model_validator(mode="after")
    def _assemble_db_url(self) -> Settings:
        """Build db_url from its parts when it was not supplied directly."""
        if not self.db_url:
            auth = self.db_user
            if self.db_password:
                auth = f"{self.db_user}:{quote_plus(self.db_password)}"
            object.__setattr__(
                self,
                "db_url",
                f"{self.db_driver}://{auth}@{self.db_host}:{self.db_port}/{self.db_name}",
            )
        return self

    # HMAC-SHA256 keys shorter than the 32-byte digest add no strength
    # (RFC 7518 section 3.2), so a configured-but-weak key is rejected rather
    # than silently accepted.
    MIN_JWT_SECRET_LENGTH: ClassVar[int] = 32

    @model_validator(mode="after")
    def _ensure_signing_key(self) -> Settings:
        """Generate an ephemeral signing key when none is configured."""
        if not self.jwt_secret:
            object.__setattr__(self, "jwt_secret", secrets.token_urlsafe(48))
            object.__setattr__(self, "jwt_secret_is_ephemeral", True)
        elif len(self.jwt_secret) < self.MIN_JWT_SECRET_LENGTH:
            raise ValueError(
                f"jwt_secret must be at least {self.MIN_JWT_SECRET_LENGTH} characters; "
                "generate one with: python -c \"import secrets;print(secrets.token_urlsafe(48))\""
            )
        return self

    @property
    def alerts_dispatch_enabled(self) -> bool:
        """True when an outbound webhook is configured."""
        return bool(self.alert_webhook_url.strip())

    @property
    def ai_enabled(self) -> bool:
        """True when a real Anthropic key is present; otherwise mock mode is used."""
        return bool(self.anthropic_api_key.strip())


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the process-wide settings singleton."""
    return Settings()
