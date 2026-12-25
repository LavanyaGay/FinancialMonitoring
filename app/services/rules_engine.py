"""Deterministic real-time rules engine.

Four independent rules are evaluated against the user's recent history. Each
rule is a pure function of (transaction, history), which keeps the engine fully
unit-testable and every decision explainable to a compliance analyst.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from app.domain.categories import band_for
from app.domain.constants import (
    CATEGORY_OVERAGE_TIERS,
    HIGH_AMOUNT_MULTIPLIER,
    IMPOSSIBLE_TRAVEL_WINDOW_SECONDS,
    MAX_SCORE,
    MIN_HISTORY_FOR_AVERAGE,
    RULE_DESCRIPTIONS,
    RULE_POINTS,
    VELOCITY_MIN_COUNT,
    VELOCITY_WINDOW_SECONDS,
)
from app.domain.enums import RuleCode
from app.repositories.base import UserHistory
from app.schemas.transaction import TransactionRequest, TriggeredRule


@dataclass(slots=True)
class RuleEvaluation:
    """Outcome of a full rules-engine pass."""

    score: int = 0
    triggered: list[RuleCode] = field(default_factory=list)
    details: list[TriggeredRule] = field(default_factory=list)

    @property
    def codes(self) -> list[str]:
        """Triggered rule codes as plain strings, for the API response."""
        return [str(code) for code in self.triggered]


def _high_amount_anomaly(txn: TransactionRequest, history: UserHistory) -> bool:
    """Amount is more than 3x the user's *established* historical average.

    Requires MIN_HISTORY_FOR_AVERAGE prior transactions. With fewer, the average
    is an artefact of the account's own first few transactions and can be walked
    upward deliberately; _category_amount_anomaly covers those accounts instead.
    """
    if not history.has_established_baseline(MIN_HISTORY_FOR_AVERAGE):
        return False
    return txn.amount > HIGH_AMOUNT_MULTIPLIER * history.average_amount


def _velocity_attack(txn: TransactionRequest, history: UserHistory) -> bool:
    """3 or more prior transactions inside the 60-second window."""
    recent = [
        point
        for point in history.recent
        if 0 <= (txn.timestamp - point.timestamp).total_seconds() <= VELOCITY_WINDOW_SECONDS
    ]
    return len(recent) >= VELOCITY_MIN_COUNT


def _new_device(txn: TransactionRequest, history: UserHistory) -> bool:
    """Device id has never been seen for this user."""
    if history.is_new_user:
        return False
    return txn.device_id not in history.known_devices


def _impossible_travel(txn: TransactionRequest, history: UserHistory) -> bool:
    """Location differs from the last transaction within the 10-minute window."""
    if not history.recent:
        return False
    last = history.recent[0]
    elapsed = (txn.timestamp - last.timestamp).total_seconds()
    if not 0 <= elapsed <= IMPOSSIBLE_TRAVEL_WINDOW_SECONDS:
        return False
    return txn.location.casefold() != last.location.casefold()


def _category_amount_anomaly(txn: TransactionRequest, history: UserHistory) -> bool:
    """Amount exceeds what this kind of purchase normally costs.

    Judges the transaction on its own merits, so it works on a brand-new account
    with no history at all. Unrecognised categories yield no signal rather than
    a guess.
    """
    del history  # intentionally history-free; that is the point of this rule
    band = band_for(txn.category)
    return band is not None and txn.amount > band.ceiling


def _category_overage(txn: TransactionRequest) -> float:
    """How many times the category ceiling this amount is. 0.0 when unknown."""
    band = band_for(txn.category)
    return txn.amount / band.ceiling if band else 0.0


def _category_points(txn: TransactionRequest) -> int:
    """Scale the contribution with the size of the overage."""
    overage = _category_overage(txn)
    for threshold, points in CATEGORY_OVERAGE_TIERS:
        if overage >= threshold:
            return points
    return RULE_POINTS[RuleCode.CATEGORY_AMOUNT_ANOMALY]


def _category_detail(txn: TransactionRequest) -> str:
    """Analyst-facing explanation naming the band, its ceiling and the multiple."""
    band = band_for(txn.category)
    if band is None:  # pragma: no cover - only reached if the rule did not fire
        return RULE_DESCRIPTIONS[RuleCode.CATEGORY_AMOUNT_ANOMALY]
    return (
        f"{txn.amount:,.0f} is {_category_overage(txn):.1f}x the {band.ceiling:,.0f} "
        f"ceiling for {band.name}"
    )


# Optional per-rule builders. A rule without an entry uses its flat weight from
# RULE_POINTS and its static description from RULE_DESCRIPTIONS.
_DETAILS: dict[RuleCode, Callable[[TransactionRequest], str]] = {
    RuleCode.CATEGORY_AMOUNT_ANOMALY: _category_detail,
}
_SCALED_POINTS: dict[RuleCode, Callable[[TransactionRequest], int]] = {
    RuleCode.CATEGORY_AMOUNT_ANOMALY: _category_points,
}

# Declarative rule table: adding a rule means adding one row here.
_RULES: tuple[tuple[RuleCode, Callable[[TransactionRequest, UserHistory], bool]], ...] = (
    (RuleCode.HIGH_AMOUNT_ANOMALY, _high_amount_anomaly),
    (RuleCode.VELOCITY_ATTACK, _velocity_attack),
    (RuleCode.NEW_DEVICE, _new_device),
    (RuleCode.IMPOSSIBLE_TRAVEL, _impossible_travel),
    (RuleCode.CATEGORY_AMOUNT_ANOMALY, _category_amount_anomaly),
)


def evaluate(txn: TransactionRequest, history: UserHistory) -> RuleEvaluation:
    """Run every rule and return the capped score with per-rule attribution."""
    evaluation = RuleEvaluation()

    for code, predicate in _RULES:
        if not predicate(txn, history):
            continue
        scale = _SCALED_POINTS.get(code)
        points = scale(txn) if scale else RULE_POINTS[code]
        evaluation.score += points
        evaluation.triggered.append(code)
        describe = _DETAILS.get(code)
        evaluation.details.append(
            TriggeredRule(
                code=str(code),
                description=describe(txn) if describe else RULE_DESCRIPTIONS[code],
                points=points,
            )
        )

    evaluation.score = min(evaluation.score, MAX_SCORE)
    return evaluation
