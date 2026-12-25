"""Outbound alert delivery.

Always logs. Additionally POSTs to a webhook when `ALERT_WEBHOOK_URL` is set,
so the system works with zero configuration locally and genuinely notifies once
an endpoint is supplied.

Delivery never raises into the scoring path: a monitoring platform that drops a
payment because a webhook was slow has failed worse than one that misses a
notification.
"""

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any

from app.config import Settings, get_settings

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class DispatchResult:
    """Outcome of a delivery attempt."""

    delivered: bool
    channel: str
    detail: str = ""


class AlertNotifier:
    """Logs every alert and forwards it to a webhook when one is configured."""

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()

    @property
    def webhook_enabled(self) -> bool:
        """True when an outbound webhook URL is configured."""
        return self._settings.alerts_dispatch_enabled

    def dispatch(self, payload: dict[str, Any]) -> DispatchResult:
        """Deliver one alert. Returns the outcome; never raises."""
        logger.warning(
            "ALERT [%s] %s | txn=%s user=%s risk=%s amount=%.2f",
            payload.get("severity"),
            payload.get("title"),
            payload.get("transaction_id"),
            payload.get("user_id"),
            payload.get("risk_score"),
            float(payload.get("amount", 0.0)),
        )

        if not self.webhook_enabled:
            return DispatchResult(delivered=False, channel="log", detail="no webhook configured")

        return self._post(payload)

    def _post(self, payload: dict[str, Any]) -> DispatchResult:
        """POST the alert to the configured webhook."""
        url = self._settings.alert_webhook_url.strip()
        request = urllib.request.Request(
            url,
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json", "User-Agent": "FraudGuard/1.0"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(
                request, timeout=self._settings.alert_webhook_timeout
            ) as response:
                status = response.status
        except urllib.error.HTTPError as error:
            logger.warning("Alert webhook rejected the delivery: HTTP %s", error.code)
            return DispatchResult(False, "webhook", f"HTTP {error.code}")
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            logger.warning("Alert webhook unreachable: %s", error)
            return DispatchResult(False, "webhook", str(error))

        logger.info("Alert delivered to webhook (HTTP %s)", status)
        return DispatchResult(True, "webhook", f"HTTP {status}")


_notifier: AlertNotifier | None = None


def get_notifier() -> AlertNotifier:
    """Return the process-wide notifier."""
    global _notifier
    if _notifier is None:
        _notifier = AlertNotifier()
    return _notifier


def reset_notifier_cache() -> None:
    """Clear the cached notifier. Used by tests that change configuration."""
    global _notifier
    _notifier = None
