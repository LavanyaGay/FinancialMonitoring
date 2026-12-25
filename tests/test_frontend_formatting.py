"""Tests for the console's display formatters."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from frontend.formatting import (
    compact_count,
    exact_time,
    inr,
    inr_compact,
    latency,
    parse_timestamp,
    relative_time,
    short_id,
)

NOW = datetime(2026, 12, 25, 12, 0, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (999, "₹999.00"),
        (2450.5, "₹2,450.50"),
        (185000, "₹1,85,000.00"),
        (12345678.9, "₹1,23,45,678.90"),
    ],
)
def test_inr_uses_indian_digit_grouping(value, expected):
    assert inr(value) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [(2450, "₹2,450"), (185000, "₹1.85L"), (32500000, "₹3.25Cr")],
)
def test_inr_compact_switches_unit_at_lakh_and_crore(value, expected):
    assert inr_compact(value) == expected


@pytest.mark.parametrize(
    ("value", "expected"), [(942, "942"), (12900, "12.9K"), (1400000, "1.4M")]
)
def test_compact_count(value, expected):
    assert compact_count(value) == expected


@pytest.mark.parametrize(
    ("delta", "expected"),
    [
        (timedelta(seconds=10), "just now"),
        (timedelta(minutes=4), "4m ago"),
        (timedelta(hours=3), "3h ago"),
        (timedelta(days=2), "2d ago"),
    ],
)
def test_relative_time_scales(delta, expected):
    assert relative_time(NOW - delta, now=NOW) == expected


def test_relative_time_falls_back_to_a_date_beyond_a_week():
    assert relative_time(NOW - timedelta(days=9), now=NOW) == "16 Dec"


def test_relative_time_handles_future_timestamps():
    assert relative_time(NOW + timedelta(minutes=5), now=NOW) == "scheduled"


def test_parse_timestamp_accepts_z_suffix_and_offsets():
    assert parse_timestamp("2026-12-25T12:00:00Z") == NOW
    assert parse_timestamp("2026-12-25T12:00:00+00:00") == NOW


def test_parse_timestamp_adds_utc_to_naive_input():
    assert parse_timestamp("2026-12-25T12:00:00").tzinfo is UTC


def test_parse_timestamp_degrades_on_garbage():
    assert parse_timestamp("not-a-date").tzinfo is not None


def test_short_id_keeps_the_distinguishing_tail():
    assert short_id("seed_user_103_07") == "seed_user_103_07"
    long_id = "v_f91f69_ato_cc8893f048abc"
    shortened = short_id(long_id)
    assert len(shortened) <= 18
    assert shortened.endswith(long_id[-6:])


def test_exact_time_is_explicit_about_the_zone():
    assert exact_time(NOW).endswith("UTC")


@pytest.mark.parametrize(("ms", "expected"), [(6.46, "6.5 ms"), (31.9, "32 ms")])
def test_latency_precision(ms, expected):
    assert latency(ms) == expected
