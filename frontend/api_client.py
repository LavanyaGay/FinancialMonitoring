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


@dataclass(frozen=True, slots=True)
class AuthError(ApiError):
    """Raised on 401/403 so the console can prompt a sign-in or explain a role."""


def _detail(response: requests.Response) -> str:
    """Pull FastAPI's `detail` out of an error body, falling back to raw text."""
    try:
        body = response.json()
    except ValueError:
        return response.text[:300]
    detail = body.get("detail") if isinstance(body, dict) else None
    return str(detail) if detail else response.text[:300]


class MonitoringApiClient:
    """Wraps the three monitoring endpoints with consistent error handling."""

    def __init__(
        self, base_url: str, timeout: int = DEFAULT_TIMEOUT, token: str | None = None
    ) -> None:
        self._base = base_url.rstrip("/")
        self._timeout = timeout
        self._token = token

    def _url(self, path: str) -> str:
        return f"{self._base}/api/v1{path}"

    def _headers(self) -> dict[str, str]:
        """Bearer header when a session token is held."""
        return {"Authorization": f"Bearer {self._token}"} if self._token else {}

    def _request(self, method: str, path: str, payload: dict[str, Any] | None = None) -> Any:
        try:
            response = requests.request(
                method,
                self._url(path),
                json=payload,
                timeout=self._timeout,
                headers=self._headers(),
            )
        except requests.exceptions.ConnectionError as error:
            raise ApiError(f"Cannot reach the API at {self._base}. Is it running?") from error
        except requests.exceptions.Timeout as error:
            raise ApiError(f"Request to {self._base} timed out.") from error

        if response.status_code in (401, 403):
            # Surface the server's own explanation: it distinguishes an expired
            # session from a role that is simply not permitted to act.
            raise AuthError(_detail(response) or "Not authorised.")
        if response.status_code >= 400:
            raise ApiError(f"API returned {response.status_code}: {_detail(response)}")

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

    def customers(self) -> dict[str, Any]:
        """Monitored customers, for the customer picker."""
        return self._request("GET", "/customers")

    def resolve(
        self, transaction_id: str, decision: str, note: str | None = None
    ) -> dict[str, Any]:
        """Apply an analyst override. The actor comes from the bearer token."""
        return self._request(
            "POST",
            f"/transactions/{transaction_id}/resolve",
            {"decision": decision, "note": note},
        )

    # ------------------------------------------------------------------ auth
    def login(self, username: str, password: str) -> dict[str, Any]:
        """Exchange credentials for a bearer token."""
        return self._request("POST", "/auth/login", {"username": username, "password": password})

    def me(self) -> dict[str, Any]:
        """Profile of the signed-in analyst."""
        return self._request("GET", "/auth/me")

    # ---------------------------------------------------------------- alerts
    def alerts(self, status: str | None = None, limit: int = 200) -> dict[str, Any]:
        """Alert feed plus summary counts."""
        query = f"?limit={limit}" + (f"&status={status}" if status else "")
        return self._request("GET", f"/alerts{query}")

    def acknowledge_alert(self, alert_id: int) -> dict[str, Any]:
        """Take ownership of an alert."""
        return self._request("POST", f"/alerts/{alert_id}/acknowledge", {})

    def close_alert(self, alert_id: int) -> dict[str, Any]:
        """Close an alert."""
        return self._request("POST", f"/alerts/{alert_id}/close", {})
