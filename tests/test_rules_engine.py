"""Unit tests for the deterministic rules engine."""

from __future__ import annotations

from datetime import timedelta

import pytest

from app.domain.constants import MIN_HISTORY_FOR_AVERAGE, RULE_POINTS
from app.domain.enums import RuleCode
from app.repositories.base import UserHistory
from app.services import rules_engine
from tests.conftest import make_history, make_request


def test_no_rules_fire_for_baseline_behaviour(now):
    evaluation = rules_engine.evaluate(make_request(now), make_history(now))
    assert evaluation.score == 0
    assert evaluation.triggered == []


def test_high_amount_anomaly_fires_above_three_times_average(now):
    # "travel" has a high category ceiling, so only the amount rule can fire
    # and the score isolates its contribution.
    txn = make_request(now, amount=10_000.0, category="travel")  # average 2500 -> 4x
    evaluation = rules_engine.evaluate(txn, make_history(now, average=2500.0))
    assert evaluation.triggered == [RuleCode.HIGH_AMOUNT_ANOMALY]
    assert evaluation.score == RULE_POINTS[RuleCode.HIGH_AMOUNT_ANOMALY]


def test_high_amount_anomaly_does_not_fire_at_exactly_three_times(now):
    # exactly 3x; the rule is strictly greater
    txn = make_request(now, amount=7500.0, category="travel")
    evaluation = rules_engine.evaluate(txn, make_history(now, average=2500.0))
    assert RuleCode.HIGH_AMOUNT_ANOMALY not in evaluation.triggered


def test_high_amount_anomaly_skipped_for_new_user(now):
    txn = make_request(now, amount=500_000.0, category="travel")
    evaluation = rules_engine.evaluate(txn, UserHistory(user_id="user_999"))
    assert RuleCode.HIGH_AMOUNT_ANOMALY not in evaluation.triggered


def test_velocity_attack_fires_on_three_transactions_in_window(now):
    history = make_history(now, count=3, spacing_seconds=10)
    evaluation = rules_engine.evaluate(make_request(now), history)
    assert RuleCode.VELOCITY_ATTACK in evaluation.triggered


def test_velocity_attack_ignores_transactions_outside_window(now):
    history = make_history(now, count=5, spacing_seconds=120)
    evaluation = rules_engine.evaluate(make_request(now), history)
    assert RuleCode.VELOCITY_ATTACK not in evaluation.triggered


def test_new_device_fires_for_unseen_device(now):
    txn = make_request(now, device_id="device_unknown_42")
    evaluation = rules_engine.evaluate(txn, make_history(now))
    assert RuleCode.NEW_DEVICE in evaluation.triggered


def test_new_device_skipped_for_new_user(now):
    txn = make_request(now, device_id="device_unknown_42")
    evaluation = rules_engine.evaluate(txn, UserHistory(user_id="user_999"))
    assert RuleCode.NEW_DEVICE not in evaluation.triggered


def test_impossible_travel_fires_on_location_change_within_window(now):
    history = make_history(now, count=1, spacing_seconds=120, location="Mumbai")
    txn = make_request(now, location="Dubai")
    evaluation = rules_engine.evaluate(txn, history)
    assert RuleCode.IMPOSSIBLE_TRAVEL in evaluation.triggered


def test_impossible_travel_ignores_case_differences(now):
    history = make_history(now, count=1, spacing_seconds=120, location="Mumbai")
    txn = make_request(now, location="mumbai")
    evaluation = rules_engine.evaluate(txn, history)
    assert RuleCode.IMPOSSIBLE_TRAVEL not in evaluation.triggered


def test_impossible_travel_ignores_old_transactions(now):
    history = make_history(now, count=1, spacing_seconds=3600, location="Mumbai")
    txn = make_request(now, location="Dubai")
    evaluation = rules_engine.evaluate(txn, history)
    assert RuleCode.IMPOSSIBLE_TRAVEL not in evaluation.triggered


def test_score_is_capped_at_one_hundred(now):
    """Every rule fires at once: 35 + 40 + 25 + 30 + 30 = 160, capped to 100."""
    history = make_history(now, count=5, spacing_seconds=5, average=1000.0, location="Mumbai")
    txn = make_request(
        now + timedelta(seconds=1),
        amount=90_000.0,
        device_id="device_new",
        location="Dubai",
        category="groceries",
    )
    evaluation = rules_engine.evaluate(txn, history)
    assert len(evaluation.triggered) == 5
    assert evaluation.score == 100


def test_details_carry_descriptions_and_points(now):
    txn = make_request(now, device_id="device_new")
    evaluation = rules_engine.evaluate(txn, make_history(now))
    assert len(evaluation.details) == 1
    detail = evaluation.details[0]
    assert detail.code == str(RuleCode.NEW_DEVICE)
    assert detail.points == RULE_POINTS[RuleCode.NEW_DEVICE]
    assert detail.description


# --- Category expectation rule -------------------------------------------
def test_category_rule_fires_on_an_absurd_grocery_amount(now):
    """The case that exposed the gap: 20,000 rupees of fruit on a thin account.

    Previously scored 0 by every rule, because it sat inside 3x the customer's
    own (self-created) average.
    """
    txn = make_request(now, amount=20_000.0, category="Fruits")
    history = make_history(now, count=4, average=10_500.0)
    evaluation = rules_engine.evaluate(txn, history)

    assert RuleCode.CATEGORY_AMOUNT_ANOMALY in evaluation.triggered
    assert evaluation.score >= RULE_POINTS[RuleCode.CATEGORY_AMOUNT_ANOMALY]


def test_category_rule_needs_no_history_at_all(now):
    """It judges the purchase, not the customer, so a first-ever transaction works."""
    txn = make_request(now, amount=20_000.0, category="Vegetable")
    evaluation = rules_engine.evaluate(txn, UserHistory(user_id="brand_new"))
    assert RuleCode.CATEGORY_AMOUNT_ANOMALY in evaluation.triggered


@pytest.mark.parametrize(
    ("category", "amount"),
    [("groceries", 2_400.0), ("food_delivery", 1_650.0), ("electronics", 3_100.0),
     ("digital_goods", 50.0), ("p2p_transfer", 185_000.0), ("retail", 54_000.0)],
)
def test_category_rule_stays_quiet_on_normal_spend(now, category, amount):
    """Seeded baselines and demo scenarios must not start flagging."""
    txn = make_request(now, amount=amount, category=category)
    evaluation = rules_engine.evaluate(txn, make_history(now, average=amount))
    assert RuleCode.CATEGORY_AMOUNT_ANOMALY not in evaluation.triggered


def test_category_rule_gives_no_opinion_on_an_unknown_category(now):
    """An unrecognised category must produce no signal rather than a guess."""
    txn = make_request(now, amount=5_000_000.0, category="Blockchain mining rig")
    evaluation = rules_engine.evaluate(txn, UserHistory(user_id="brand_new"))
    assert RuleCode.CATEGORY_AMOUNT_ANOMALY not in evaluation.triggered


def test_category_rule_explains_itself_with_the_band_and_ceiling(now):
    txn = make_request(now, amount=20_000.0, category="Fruits")
    evaluation = rules_engine.evaluate(txn, UserHistory(user_id="brand_new"))
    detail = next(d for d in evaluation.details if d.code == str(RuleCode.CATEGORY_AMOUNT_ANOMALY))
    assert "20,000" in detail.description
    assert "5,000" in detail.description
    assert "produce" in detail.description


# --- Thin-history guard (baseline poisoning) ------------------------------
def test_user_average_is_ignored_until_the_baseline_is_established(now):
    """A new account can walk its own average upward; four transactions is not
    a baseline, so the amount rule must stay silent."""
    txn = make_request(now, amount=100_000.0, category="travel")
    thin = make_history(now, count=4, average=10_000.0)
    evaluation = rules_engine.evaluate(txn, thin)
    assert RuleCode.HIGH_AMOUNT_ANOMALY not in evaluation.triggered


def test_user_average_is_trusted_once_the_baseline_is_established(now):
    txn = make_request(now, amount=100_000.0, category="travel")
    established = make_history(now, count=MIN_HISTORY_FOR_AVERAGE, average=10_000.0)
    evaluation = rules_engine.evaluate(txn, established)
    assert RuleCode.HIGH_AMOUNT_ANOMALY in evaluation.triggered


def test_thin_history_is_still_covered_by_the_category_rule(now):
    """The guard must not create a blind spot: category picks up the slack."""
    txn = make_request(now, amount=60_000.0, category="groceries")
    thin = make_history(now, count=2, average=20_000.0)
    evaluation = rules_engine.evaluate(txn, thin)
    assert RuleCode.HIGH_AMOUNT_ANOMALY not in evaluation.triggered
    assert RuleCode.CATEGORY_AMOUNT_ANOMALY in evaluation.triggered


def test_both_amount_rules_can_fire_together(now):
    """They measure different things and are independent signals."""
    txn = make_request(now, amount=90_000.0, category="groceries")
    evaluation = rules_engine.evaluate(txn, make_history(now, count=10, average=2_000.0))
    assert RuleCode.HIGH_AMOUNT_ANOMALY in evaluation.triggered
    assert RuleCode.CATEGORY_AMOUNT_ANOMALY in evaluation.triggered


# --- Graduated category scoring ------------------------------------------
@pytest.mark.parametrize(
    ("amount", "expected_points", "why"),
    [
        (6_000.0, 25, "1.2x the 5,000 grocery ceiling - a hint"),
        (10_000.0, 35, "exactly 2x - as strong as the historical-average rule"),
        (20_000.0, 35, "4x - still the middle tier"),
        (25_000.0, 45, "5x - escalates on its own"),
        (200_000.0, 45, "40x - capped at the top tier"),
    ],
)
def test_category_points_scale_with_the_overage(now, amount, expected_points, why):
    """A slightly large grocery bill and a tenfold one are not the same signal."""
    txn = make_request(now, amount=amount, category="groceries")
    evaluation = rules_engine.evaluate(txn, UserHistory(user_id="brand_new"))
    detail = next(d for d in evaluation.details if d.code == str(RuleCode.CATEGORY_AMOUNT_ANOMALY))
    assert detail.points == expected_points, why


def test_a_large_overage_reaches_review_on_its_own(now):
    """45 points clears the 40 review threshold without any other signal."""
    txn = make_request(now, amount=60_000.0, category="groceries")
    evaluation = rules_engine.evaluate(txn, UserHistory(user_id="brand_new"))
    assert evaluation.score >= 40


def test_a_marginal_overage_does_not_escalate_alone(now):
    """A big-but-plausible monthly shop should be visible, not escalated."""
    txn = make_request(now, amount=5_500.0, category="groceries")
    evaluation = rules_engine.evaluate(txn, UserHistory(user_id="brand_new"))
    assert RuleCode.CATEGORY_AMOUNT_ANOMALY in evaluation.triggered
    assert evaluation.score < 40


def test_detail_reports_the_multiple(now):
    txn = make_request(now, amount=20_000.0, category="Fruits")
    evaluation = rules_engine.evaluate(txn, UserHistory(user_id="brand_new"))
    detail = next(d for d in evaluation.details if d.code == str(RuleCode.CATEGORY_AMOUNT_ANOMALY))
    assert "4.0x" in detail.description
