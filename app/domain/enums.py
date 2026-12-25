"""Domain enumerations shared across the scoring pipeline, API and storage layers."""

from __future__ import annotations

from enum import StrEnum


class Decision(StrEnum):
    """Automated decision emitted by the scoring pipeline."""

    APPROVE = "APPROVE"
    REVIEW = "REVIEW"
    BLOCK = "BLOCK"


class CaseStatus(StrEnum):
    """Lifecycle state of a transaction in the analyst case queue."""

    AUTO_APPROVED = "AUTO_APPROVED"
    PENDING_REVIEW = "PENDING_REVIEW"
    AUTO_BLOCKED = "AUTO_BLOCKED"
    APPROVED = "APPROVED"      # analyst override
    BLOCKED = "BLOCKED"        # analyst override


class RuleCode(StrEnum):
    """Stable identifiers for the deterministic rules engine."""

    HIGH_AMOUNT_ANOMALY = "HIGH_AMOUNT_ANOMALY"
    VELOCITY_ATTACK = "VELOCITY_ATTACK"
    NEW_DEVICE = "NEW_DEVICE"
    IMPOSSIBLE_TRAVEL = "IMPOSSIBLE_TRAVEL"
    CATEGORY_AMOUNT_ANOMALY = "CATEGORY_AMOUNT_ANOMALY"
    ML_ANOMALY = "ML_ANOMALY"


class FraudTypology(StrEnum):
    """Canonical fraud typologies the AI investigator may assign."""

    ACCOUNT_TAKEOVER = "Account Takeover"
    CARD_TESTING = "Card Testing / Velocity"
    MULE_TRANSFER = "Mule Account Transfer"
    LEGITIMATE_OUTLIER = "Legitimate Outlier"
    NOT_ASSESSED = "Not Assessed"
