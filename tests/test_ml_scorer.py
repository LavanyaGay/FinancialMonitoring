"""Tests for the Isolation Forest anomaly scorer."""

from __future__ import annotations

import math

from app.services import ml_scorer
from app.services.ml_scorer import FEATURE_NAMES, extract_features, score_transaction
from tests.conftest import make_history, make_request


def test_feature_vector_length_matches_declared_names(now):
    features = extract_features(make_request(now), make_history(now))
    assert len(features) == len(FEATURE_NAMES)


def test_new_user_features_are_finite(now):
    from app.repositories.base import UserHistory

    features = extract_features(make_request(now), UserHistory(user_id="user_999"))
    assert all(isinstance(value, float) for value in features)
    assert not any(math.isnan(value) or math.isinf(value) for value in features)


def test_amount_ratio_is_capped(now):
    txn = make_request(now, amount=10_000_000.0)
    features = extract_features(txn, make_history(now, average=100.0))
    assert features[1] <= 50.0


def test_score_is_within_bounds(now):
    score = score_transaction(make_request(now), make_history(now))
    assert 0 <= score <= 100


def test_outlier_scores_higher_than_baseline(now):
    baseline = score_transaction(make_request(now), make_history(now))
    outlier = score_transaction(
        make_request(now, amount=950_000.0, device_id="device_new", location="Kyiv"),
        make_history(now, average=2500.0),
    )
    assert outlier > baseline


def test_scoring_is_deterministic(now):
    """The same input must always produce the same score.

    Two separate calls are the point of this test: the model is seeded with a
    fixed random_state so a risk decision can be reproduced during an audit.
    """
    txn, history = make_request(now), make_history(now)
    first_pass = score_transaction(txn, history)
    second_pass = score_transaction(txn, history)
    assert first_pass == second_pass


def test_score_degrades_to_zero_when_model_raises(now, monkeypatch):
    class _Broken:
        def score(self, *_args, **_kwargs):
            raise RuntimeError("model unavailable")

    monkeypatch.setattr(ml_scorer, "get_scorer", lambda: _Broken())
    assert score_transaction(make_request(now), make_history(now)) == 0


# --- Optional-dependency degradation --------------------------------------
def test_ml_is_reported_as_available_in_the_full_install():
    from app.services.ml_scorer import ML_AVAILABLE

    assert ML_AVAILABLE is True


def test_scoring_returns_zero_when_scikit_learn_is_absent(now, monkeypatch):
    """The slim Lambda package ships without scikit-learn.

    Importing ml_scorer must still succeed and scoring must return 0, so the
    rules engine and AI investigator carry the full load.
    """
    monkeypatch.setattr(ml_scorer, "ML_AVAILABLE", False)
    ml_scorer.get_scorer.cache_clear()
    try:
        assert ml_scorer.get_scorer() is None
        assert ml_scorer.score_transaction(make_request(now), make_history(now)) == 0
    finally:
        ml_scorer.get_scorer.cache_clear()


def test_feature_extraction_does_not_require_numpy(now):
    """extract_features uses math.log1p so it works in a slim install."""
    import inspect

    source = inspect.getsource(ml_scorer.extract_features)
    assert "np." not in source
