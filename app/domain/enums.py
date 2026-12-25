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


class AnalystRole(StrEnum):
    """Authorisation level of a console operator.

    Ordered least to most privileged. The load-bearing distinction is VIEWER
    (can see everything, can change nothing) versus ANALYST and above, who can
    act on a case. `outranks` encodes the hierarchy so endpoints declare a
    minimum role rather than enumerating every acceptable one.
    """

    VIEWER = "VIEWER"
    ANALYST = "ANALYST"
    ADMIN = "ADMIN"

    @property
    def rank(self) -> int:
        """Numeric precedence, used for minimum-role checks."""
        return _ROLE_RANK[self]

    def outranks(self, required: AnalystRole) -> bool:
        """True when this role meets or exceeds `required`."""
        return self.rank >= required.rank

    @property
    def can_resolve_cases(self) -> bool:
        """Whether this role may approve or block a flagged transaction."""
        return self.outranks(AnalystRole.ANALYST)


_ROLE_RANK: dict[AnalystRole, int] = {
    AnalystRole.VIEWER: 1,
    AnalystRole.ANALYST: 2,
    AnalystRole.ADMIN: 3,
}


class AlertSeverity(StrEnum):
    """How urgently an alert needs an analyst."""

    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class AlertStatus(StrEnum):
    """Lifecycle of an alert, independent of the transaction's own status."""

    OPEN = "OPEN"
    ACKNOWLEDGED = "ACKNOWLEDGED"
    CLOSED = "CLOSED"
