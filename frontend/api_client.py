"""Thin HTTP client the Streamlit dashboard uses to reach the FastAPI backend."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import requests

DEFAULT_TIMEOUT = 30


@dataclass(frozen=True, slots=True)
class ApiError(Exception):
    """Raised when the backend is unreachable or returns an error status."""

    message: str

    def __str__(self) -> str:
        return self.message


class MonitoringApiClient:
    """Wraps the three monitoring endpoints with consistent error handling."""

    def __init__(self, base_url: str, timeout: int = DEFAULT_TIMEOUT) -> None:
        self._base = base_url.rstrip("/")
        self._timeout = timeout

    def _url(self, path: str) -> str:
        return f"{self._base}/api/v1{path}"

    def _request(self, method: str, path: str, payload: dict[str, Any] | None = None) -> Any:
        try:
            response = requests.request(
                method, self._url(path), json=payload, timeout=self._timeout
            )
        except requests.exceptions.ConnectionError as error:
            raise ApiError(f"Cannot reach the API at {self._base}. Is it running?") from error
        except requests.exceptions.Timeout as error:
            raise ApiError(f"Request to {self._base} timed out.") from error

        if response.status_code >= 400:
            raise ApiError(f"API returned {response.status_code}: {response.text[:300]}")

        return response.json()

    def health(self) -> dict[str, Any]:
        """Backend health, storage backend and AI mode."""
        return self._request("GET", "/health")

    def score(self, transaction: dict[str, Any]) -> dict[str, Any]:
        """Submit one transaction for scoring."""
        return self._request("POST", "/transactions/score", transaction)

    def list_transactions(self, limit: int = 200) -> dict[str, Any]:
        """Fetch the transaction feed plus KPI roll-up."""
        return self._request("GET", f"/transactions?limit={limit}")

    def resolve(
        self, transaction_id: str, decision: str, resolved_by: str, note: str | None = None
    ) -> dict[str, Any]:
        """Apply an analyst override."""
        return self._request(
            "POST",
            f"/transactions/{transaction_id}/resolve",
            {"decision": decision, "resolved_by": resolved_by, "note": note},
        )
