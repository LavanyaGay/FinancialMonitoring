"""Tunable constants for the deterministic rules engine and ML blending.

Kept in one place so risk policy can be reviewed without reading engine code.
"""

from __future__ import annotations

from typing import Final

from app.domain.enums import RuleCode

# --- Rule weights (points added to rule_score) -----------------------------
RULE_POINTS: Final[dict[RuleCode, int]] = {
    RuleCode.HIGH_AMOUNT_ANOMALY: 35,
    RuleCode.VELOCITY_ATTACK: 40,
    RuleCode.NEW_DEVICE: 25,
    RuleCode.IMPOSSIBLE_TRAVEL: 30,
    # Floor for the category rule; it scales up via CATEGORY_OVERAGE_TIERS.
    RuleCode.CATEGORY_AMOUNT_ANOMALY: 25,
}

# --- Human-readable explanations, surfaced in the API and dashboard --------
RULE_DESCRIPTIONS: Final[dict[RuleCode, str]] = {
    RuleCode.HIGH_AMOUNT_ANOMALY: "Amount exceeds 3x the user's historical average",
    RuleCode.VELOCITY_ATTACK: "3 or more transactions within the last 60 seconds",
    RuleCode.NEW_DEVICE: "Device has never been seen for this user",
    RuleCode.IMPOSSIBLE_TRAVEL: "Location changed within the last 10 minutes",
    RuleCode.CATEGORY_AMOUNT_ANOMALY: (
        "Amount is far above the typical spend for this merchant category"
    ),
    RuleCode.ML_ANOMALY: "Isolation Forest flagged the transaction as an outlier",
}

# --- Rule thresholds -------------------------------------------------------
HIGH_AMOUNT_MULTIPLIER: Final[float] = 3.0
# A customer's own average is only meaningful once there is enough history
# behind it. Below this, the average is trivially poisoned: a new account can
# seed its own baseline upward with a few plausible transactions and make the
# real one look ordinary. Thin-history accounts are judged on category instead.
MIN_HISTORY_FOR_AVERAGE: Final[int] = 5

# An amount overage is continuous, not binary: a slightly large grocery bill
# is a hint, a tenfold one is an alarm. The category rule therefore scales
# with the multiple of the band ceiling. Checked highest-first.
CATEGORY_OVERAGE_TIERS: Final[tuple[tuple[float, int], ...]] = (
    (5.0, 45),   # >= 5x the ceiling - escalates to REVIEW on its own
    (2.0, 35),   # >= 2x - as strong as the historical-average rule
    (1.0, 25),   # over the ceiling at all - a hint needing corroboration
)
VELOCITY_WINDOW_SECONDS: Final[int] = 60
VELOCITY_MIN_COUNT: Final[int] = 3
IMPOSSIBLE_TRAVEL_WINDOW_SECONDS: Final[int] = 600

# --- Score bounds ----------------------------------------------------------
MIN_SCORE: Final[int] = 0
MAX_SCORE: Final[int] = 100

# --- ML blending -----------------------------------------------------------
# The ML model never decides on its own: it contributes a bounded uplift on top
# of the deterministic rule score so every decision stays explainable.
ML_ANOMALY_THRESHOLD: Final[int] = 70   # score at/above which ML_ANOMALY is reported
ML_UPLIFT_WEIGHT: Final[float] = 0.25   # fraction of the ML score used as uplift
ML_MAX_UPLIFT: Final[int] = 15          # hard cap on the ML contribution

# --- History windows -------------------------------------------------------
RECENT_HISTORY_LIMIT: Final[int] = 10   # rows fetched per user for rule evaluation
AI_CONTEXT_HISTORY_LIMIT: Final[int] = 5  # rows sent to the AI investigator



# Rules whose plain-English name is not just a capitalised code.
_RULE_LABELS: Final[dict[str, str]] = {
    "HIGH_AMOUNT_ANOMALY": "Unusually large for this customer",
    "VELOCITY_ATTACK": "Rapid burst of transactions",
    "NEW_DEVICE": "Unrecognised device",
    "IMPOSSIBLE_TRAVEL": "Impossible travel between locations",
    "CATEGORY_AMOUNT_ANOMALY": "Far above typical spend for this category",
    "ML_ANOMALY": "Flagged as an outlier by the ML model",
}


def humanise_rule(code: str) -> str:
    """Turn a rule code into something an analyst reads, not a log line.

    Falls back to a capitalised form so a rule added later still renders
    sensibly before anyone writes it a label.
    """
    return _RULE_LABELS.get(code, code.replace("_", " ").strip().capitalize())
