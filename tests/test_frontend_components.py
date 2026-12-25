"""Tests for the console's presentational components."""

from __future__ import annotations

import re

import pytest

from frontend.components import (
    _esc,
    ai_panel,
    avatar,
    band_of,
    case_headline,
    case_status_of,
    case_table,
    humanise,
    kpi,
    kpi_row,
    nav_footer,
    nav_menu,
    page_head,
    risk_donut,
    risk_meter,
    rule_chips,
    sidebar_brand,
    status_of,
    verdict_banner,
)

HEALTH = {
    "status": "ok",
    "storage_backend": "sql",
    "ai_mode": "mock",
    "model": "claude-haiku-4-5",
    "ml_enabled": True,
    "transactions_stored": 39,
}


def record(**overrides):
    base = {
        "transaction_id": "txn_demo_0001",
        "user_id": "user_101",
        "amount": 185000.0,
        "merchant": "QuickWire Transfer",
        "category": "p2p_transfer",
        "location": "Kyiv",
        "device_id": "device_unknown",
        "timestamp": "2026-12-25T12:00:00Z",
        "decision": "BLOCK",
        "status": "AUTO_BLOCKED",
        "final_risk_score": 100,
        "rule_score": 90,
        "ml_anomaly_score": 63,
        "rule_details": [{"code": "NEW_DEVICE", "description": "unseen", "points": 25}],
        "fraud_typology": "Account Takeover",
        "analyst_summary": "Two sentences.",
        "ai_invoked": True,
    }
    base.update(overrides)
    return base


# ------------------------------------------------------------- risk banding
@pytest.mark.parametrize(
    ("score", "label"), [(0, "Low"), (39, "Low"), (40, "Medium"), (74, "Medium"), (75, "High")]
)
def test_band_boundaries_match_the_decision_thresholds(score, label):
    """The console must never imply a verdict the engine did not reach."""
    assert band_of(score)[1] == label


@pytest.mark.parametrize("decision", ["APPROVE", "REVIEW", "BLOCK"])
def test_every_decision_has_icon_label_and_pill_class(decision):
    state = status_of(decision)
    assert state["icon"] and state["label"] and state["color"] and state["tag"]


def test_unknown_decision_degrades_gracefully():
    assert status_of("WHATEVER")["label"] == "Unknown"


@pytest.mark.parametrize(
    "status", ["AUTO_APPROVED", "PENDING_REVIEW", "AUTO_BLOCKED", "APPROVED", "BLOCKED"]
)
def test_every_case_status_maps_to_a_label_and_pill(status):
    mapped = case_status_of(status)
    assert mapped["label"] and mapped["tag"].startswith("tag-")


def test_unknown_case_status_falls_back_to_its_raw_value():
    assert case_status_of("SOMETHING_NEW")["label"] == "SOMETHING_NEW"


# ---------------------------------------------------------------- escaping
def test_escaping_neutralises_injected_markup():
    assert "<script>" not in _esc("<script>alert(1)</script>")


@pytest.mark.parametrize("field", ["merchant", "location", "user_id"])
def test_untrusted_fields_are_escaped_in_the_cases_table(field):
    """Merchant, location and customer all arrive from request payloads."""
    markup = case_table([record(**{field: "<img src=x onerror=alert(1)>"})])
    assert "<img" not in markup
    assert "&lt;img" in markup


def test_case_headline_escapes_untrusted_text():
    markup = case_headline(record(merchant="<b>bold</b>"))
    assert "<b>bold</b>" not in markup


# ------------------------------------------------------------------ avatars
def test_avatar_is_deterministic_for_a_customer():
    """The same customer must always get the same colour across renders."""
    first_render = avatar("user_101")
    second_render = avatar("user_101")
    assert first_render == second_render


def test_avatar_colours_differ_across_customers():
    colours = {re.search(r"background:(#[0-9a-f]{6})", avatar(f"user_{i}")).group(1)
               for i in range(20)}
    assert len(colours) > 1


def test_avatar_uses_initials_from_a_segmented_id():
    assert ">U1<" in avatar("user_101")


def test_avatar_handles_an_unsegmented_id():
    assert 'class="avatar"' in avatar("abcdef")


# ------------------------------------------------------------------ KPI row
def test_kpi_renders_label_value_and_footer():
    markup = kpi("Open cases", "3", "🗓", foot="awaiting analyst")
    assert "Open cases" in markup
    assert "awaiting analyst" in markup
    assert "kpi primary" not in markup


def test_primary_kpi_uses_the_accent_variant():
    assert "kpi primary" in kpi("Scored", "53", "↙", primary=True)


def test_kpi_delta_direction_drives_the_pill_class():
    assert "kpi-delta down" in kpi("Blocked", "6", "↗", delta="-3%", delta_dir="down")


def test_kpi_row_wraps_cards_in_the_grid():
    assert kpi_row([kpi("a", "1", "x")]).startswith('<div class="kpis">')


# -------------------------------------------------------------- risk donut
def test_donut_renders_one_arc_per_non_empty_bucket():
    markup = risk_donut([("High", 6, "#d03b3b"), ("Medium", 6, "#b45309"),
                         ("Low", 41, "#0ca30c")], total=53, caption="Transactions")
    assert markup.count("<circle") == 4          # 3 arcs + the track
    assert markup.count("legend-cell") == 3


def test_donut_skips_empty_buckets_but_keeps_their_legend():
    markup = risk_donut([("High", 0, "#d03b3b"), ("Low", 10, "#0ca30c")], 10, "Transactions")
    assert markup.count("<circle") == 2          # 1 arc + the track
    assert markup.count("legend-cell") == 2


def test_donut_survives_an_entirely_empty_window():
    """A fresh install has no transactions; this must not divide by zero."""
    markup = risk_donut([("High", 0, "#d03b3b"), ("Low", 0, "#0ca30c")], 0, "Transactions")
    assert "gauge-wrap" in markup


# ------------------------------------------------------------- cases table
def test_case_table_has_the_expected_columns():
    assert re.findall(r"<th>([^<]+)</th>", case_table([record()])) == [
        "Case", "Customer", "Amount", "Risk", "Status",
    ]


def test_case_table_renders_one_row_per_record():
    markup = case_table([record(transaction_id="a"), record(transaction_id="b")])
    assert markup.count('class="avatar"') == 2


def test_case_table_formats_amounts_with_indian_grouping():
    assert "₹1,85,000.00" in case_table([record()])


# ----------------------------------------------------------------- sidebar
def test_sidebar_brand_shows_the_product_name():
    assert "FraudGuard" in sidebar_brand()


def test_nav_menu_marks_the_active_destination():
    markup = nav_menu("queue", {"open": 3})
    assert markup.count("nav-item active") == 1
    assert "Case Queue" in markup


def test_nav_menu_badges_the_open_case_count():
    assert '<span class="nav-count">3</span>' in nav_menu("queue", {"open": 3})


def test_nav_menu_hides_a_zero_badge():
    assert "nav-count" not in nav_menu("monitoring", {"open": 0})


def test_nav_footer_surfaces_backend_ai_and_ml_modes():
    markup = nav_footer(HEALTH)
    assert "SQL" in markup
    assert "AI simulated" in markup      # mock mode is surfaced, not hidden
    assert "ML on" in markup


def test_nav_footer_reports_an_offline_backend():
    assert "Backend offline" in nav_footer(None)


# ------------------------------------------------------------------ detail
def test_page_head_renders_title_and_subtitle():
    markup = page_head("Compliance Overview", "Real-time monitoring", "New case")
    assert "Compliance Overview" in markup
    assert "New case" in markup


def test_verdict_banner_carries_score_and_decision():
    markup = verdict_banner(record())
    assert "Blocked" in markup
    assert "100" in markup


def test_risk_meter_fill_never_collapses_to_invisible():
    assert "width:2%" in risk_meter(0)


def test_rule_chips_show_an_all_clear_when_nothing_fired():
    markup = rule_chips(record(rule_details=[]))
    assert "No rules triggered" in markup
    assert "chip-clean" in markup


def test_rule_chips_list_points_per_rule():
    markup = rule_chips(record())
    assert "New device" in markup
    assert "+25" in markup


def test_humanise_turns_rule_codes_into_prose():
    assert humanise("HIGH_AMOUNT_ANOMALY") == "High amount anomaly"


def test_ai_panel_explains_why_it_was_skipped():
    assert "Not required" in ai_panel(record(ai_invoked=False))


def test_ai_panel_shows_typology_and_summary_when_invoked():
    markup = ai_panel(record())
    assert "Account Takeover" in markup
    assert "Two sentences." in markup


# --- Card markup must be self-contained ----------------------------------
def test_card_emits_balanced_markup_in_a_single_block():
    """Regression: a card split across two st.markdown calls never wraps its body.

    Streamlit wraps each markdown call in its own element, so an opening <div>
    from one call is never closed by a later one. The card rendered as an empty
    shell with the table sitting outside it.
    """
    from frontend.components import card

    markup = card("Cases", "<p>body</p>", icon="▤", note="8 shown")
    assert markup.count("<div") == markup.count("</div>")
    assert "<p>body</p>" in markup
    assert markup.startswith('<div class="card">')
    assert markup.endswith("</div>")


def test_card_body_is_nested_inside_the_card_wrapper():
    from frontend.components import card, case_table

    markup = card("Cases", case_table([record()]))
    body_start = markup.index('class="card-body"')
    assert markup.index("ctable") > body_start
    assert markup.index("</div></div>", body_start) > markup.index("ctable")


def test_card_head_is_standalone_for_widget_containers():
    """A card whose body holds Streamlit widgets draws only its title row."""
    from frontend.components import card_head

    markup = card_head("Simulate traffic", "⚡", "note")
    assert markup.count("<div") == markup.count("</div>")
    assert "card-inline-head" in markup
    assert "card-body" not in markup
