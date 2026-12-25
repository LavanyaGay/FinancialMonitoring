"""Unsupervised anomaly detection using an Isolation Forest.

The model is trained once at startup on a synthetic baseline of normal
behaviour, then scores each live transaction on a 0-100 anomaly scale. It never
decides on its own: ``scoring_service`` applies its output as a bounded uplift
on top of the deterministic rule score, so every decision stays explainable.
"""

from __future__ import annotations

import logging
import math
from functools import lru_cache

from app.domain.constants import MAX_SCORE, MIN_SCORE
from app.repositories.base import UserHistory
from app.schemas.transaction import TransactionRequest

logger = logging.getLogger(__name__)

# numpy/scikit-learn are ~200MB and do not fit alongside everything else in a
# 250MB Lambda zip. They are therefore an optional dependency: when absent the
# rules engine and the AI investigator carry the full scoring load and this
# module reports 0, which contributes no uplift.
try:
    import numpy as np
    from sklearn.ensemble import IsolationForest

    ML_AVAILABLE = True
except ImportError:  # pragma: no cover - exercised only in slim deployments
    np = None
    IsolationForest = None
    ML_AVAILABLE = False

_RANDOM_STATE = 42
_TRAINING_ROWS = 600
_NIGHT_START_HOUR = 1
_NIGHT_END_HOUR = 5

FEATURE_NAMES: tuple[str, ...] = (
    "log_amount",
    "amount_ratio_to_average",
    "hour_of_day",
    "is_new_device",
    "is_location_change",
    "seconds_since_previous",
)


def extract_features(txn: TransactionRequest, history: UserHistory) -> list[float]:
    """Build the feature vector for one transaction.

    Features are deliberately simple and bounded so the model behaves
    predictably on a cold-start user with no history.
    """
    average = history.average_amount if history.average_amount > 0 else txn.amount
    ratio = min(txn.amount / average, 50.0)

    if history.recent:
        last = history.recent[0]
        seconds_since_previous = max(
            0.0, min((txn.timestamp - last.timestamp).total_seconds(), 86_400.0)
        )
        is_location_change = float(txn.location.casefold() != last.location.casefold())
    else:
        seconds_since_previous = 86_400.0
        is_location_change = 0.0

    is_new_device = float(
        not history.is_new_user and txn.device_id not in history.known_devices
    )

    return [
        float(math.log1p(txn.amount)),
        float(ratio),
        float(txn.timestamp.hour),
        is_new_device,
        is_location_change,
        seconds_since_previous,
    ]


def _synthetic_baseline() -> np.ndarray:
    """Generate a baseline of normal retail-spend behaviour.

    Used because a 1-day prototype has no labelled production history. Replace
    with a query over the `transactions` table once real volume exists.
    """
    rng = np.random.default_rng(_RANDOM_STATE)
    amounts = rng.lognormal(mean=7.2, sigma=0.6, size=_TRAINING_ROWS)  # ~INR 500-6000
    return np.column_stack(
        [
            np.log1p(amounts),
            rng.normal(loc=1.0, scale=0.35, size=_TRAINING_ROWS).clip(0.1, 3.0),
            rng.integers(low=7, high=23, size=_TRAINING_ROWS).astype(float),
            np.zeros(_TRAINING_ROWS),                                   # known device
            rng.binomial(n=1, p=0.05, size=_TRAINING_ROWS).astype(float),  # rare travel
            rng.exponential(scale=7200.0, size=_TRAINING_ROWS).clip(60.0, 86_400.0),
        ]
    )


class AnomalyScorer:
    """Thin wrapper that turns Isolation Forest output into a 0-100 score."""

    def __init__(self) -> None:
        self._model = IsolationForest(
            n_estimators=120,
            contamination=0.05,
            random_state=_RANDOM_STATE,
            n_jobs=1,
        )
        self._model.fit(_synthetic_baseline())
        logger.info("Isolation Forest trained on %d synthetic baseline rows", _TRAINING_ROWS)

    def score(self, txn: TransactionRequest, history: UserHistory) -> int:
        """Return an anomaly score where 0 is typical and 100 is highly unusual."""
        features = np.asarray([extract_features(txn, history)], dtype=float)

        # decision_function: positive = inlier, negative = outlier. Typical range
        # is roughly [-0.3, +0.3]; map that onto 0-100 and clamp.
        raw = float(self._model.decision_function(features)[0])
        normalised = (0.15 - raw) / 0.45
        return round(min(max(normalised, 0.0), 1.0) * MAX_SCORE)


@lru_cache(maxsize=1)
def get_scorer() -> AnomalyScorer | None:
    """Return the process-wide trained scorer, or None when ML is unavailable."""
    if not ML_AVAILABLE:
        logger.warning("scikit-learn not installed - running rules-only scoring")
        return None
    return AnomalyScorer()


def score_transaction(txn: TransactionRequest, history: UserHistory) -> int:
    """Score a transaction, degrading to 0 if the model is unavailable."""
    scorer = get_scorer()
    if scorer is None:
        return MIN_SCORE
    try:
        return scorer.score(txn, history)
    except (ValueError, RuntimeError):
        logger.exception("ML scoring failed; falling back to rules-only scoring")
        return MIN_SCORE
