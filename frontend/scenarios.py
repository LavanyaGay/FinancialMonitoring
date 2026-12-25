"""Pre-built demo scenarios for the one-click simulator buttons."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any


def _txn_id(prefix: str) -> str:
    """Generate a collision-free transaction id for a demo run."""
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


def _now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True, slots=True)
class Scenario:
    """A named demo scenario that expands into one or more transactions."""

    key: str
    label: str
    icon: str
    description: str
    expected: str
    # How many transactions one click posts. Declared rather than derived:
    # builders mint fresh ids and timestamps, so calling one just to count
    # would burn a transaction id per render.
    posts: int = 1
    builder: Any = field(repr=False, default=None)

    def build(self) -> list[dict[str, Any]]:
        """Return the transaction payload(s) for this scenario."""
        return self.builder()


def _normal_purchase() -> list[dict[str, Any]]:
    """Known device, home city, typical amount - should auto-approve."""
    return [
        {
            "transaction_id": _txn_id("normal"),
            "user_id": "user_101",
            "amount": 2250.0,
            "currency": "INR",
            "merchant": "BigBazaar Mumbai",
            "category": "groceries",
            "location": "Mumbai",
            "device_id": "device_mum_01",
            "timestamp": _now().isoformat(),
        }
    ]


def _account_takeover() -> list[dict[str, Any]]:
    """New device + new city + high value transfer - should block."""
    return [
        {
            "transaction_id": _txn_id("ato"),
            "user_id": "user_101",
            "amount": 185000.0,
            "currency": "INR",
            "merchant": "QuickWire Transfer",
            "category": "p2p_transfer",
            "location": "Kyiv",
            "device_id": _txn_id("device_unknown"),
            "timestamp": _now().isoformat(),
        }
    ]


def _velocity_attack() -> list[dict[str, Any]]:
    """Four rapid small transactions - classic card testing pattern."""
    base = _now()
    return [
        {
            "transaction_id": _txn_id(f"velocity_{index}"),
            "user_id": "user_102",
            "amount": 49.0 + index,
            "currency": "INR",
            "merchant": f"TestMerchant{index}",
            "category": "digital_goods",
            "location": "Bengaluru",
            "device_id": "device_blr_07",
            # Spaced a few seconds apart so all four land in the 60s window.
            "timestamp": (base + timedelta(seconds=index * 5)).isoformat(),
        }
        for index in range(4)
    ]


def _impossible_travel() -> list[dict[str, Any]]:
    """Two cities minutes apart on the same account."""
    base = _now()
    return [
        {
            "transaction_id": _txn_id("travel_a"),
            "user_id": "user_103",
            "amount": 2800.0,
            "currency": "INR",
            "merchant": "Croma Chennai",
            "category": "electronics",
            "location": "Chennai",
            "device_id": "device_chn_03",
            "timestamp": base.isoformat(),
        },
        {
            "transaction_id": _txn_id("travel_b"),
            "user_id": "user_103",
            "amount": 54000.0,
            "currency": "INR",
            "merchant": "Duty Free Dubai",
            "category": "retail",
            "location": "Dubai",
            "device_id": "device_chn_03",
            "timestamp": (base + timedelta(minutes=3)).isoformat(),
        },
    ]


SCENARIOS: tuple[Scenario, ...] = (
    Scenario(
        key="normal",
        label="Normal Purchase",
        icon="✅",
        description="Known device, home city, typical basket size.",
        expected="APPROVE",
        builder=_normal_purchase,
    ),
    Scenario(
        key="takeover",
        label="Account Takeover",
        icon="🚨",
        description="Unrecognised device, foreign city, high-value transfer.",
        expected="BLOCK",
        builder=_account_takeover,
    ),
    Scenario(
        key="velocity",
        label="Velocity Attack",
        icon="⚡",
        description="Four low-value transactions in under a minute.",
        expected="REVIEW / BLOCK",
        posts=4,
        builder=_velocity_attack,
    ),
    Scenario(
        key="travel",
        label="Impossible Travel",
        icon="✈️",
        description="Chennai then Dubai, three minutes apart.",
        expected="REVIEW / BLOCK",
        posts=2,
        builder=_impossible_travel,
    ),
)
