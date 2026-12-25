"""Tests for console navigation and the alert-tab filter.

`frontend/app.py` guards its `main()` call behind `if __name__ == "__main__"`,
so importing it here renders nothing.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from frontend.app import ALERT_TABS, ALL_VIEWS, _matches_tab

SOURCE = Path("frontend/app.py").read_text(encoding="utf-8")


def alert(**overrides):
    base = {
        "status": "OPEN",
        "severity": "HIGH",
        "is_overdue": False,
    }
    base.update(overrides)
    return base


# ------------------------------------------------------- the bell regression
def test_view_is_never_bound_to_a_widget_key():
    """Regression: clicking the bell raised StreamlitWidgetAlreadyInstantiatedError.

    `view` was the key of the navigation radio, so any later write to
    st.session_state["view"] was rejected. Navigation state must stay ours.
    """
    tree = ast.parse(SOURCE)
    bound = {
        keyword.value.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        for keyword in node.keywords
        if keyword.arg == "key" and isinstance(keyword.value, ast.Constant)
    }
    assert "view" not in bound
    assert "alert_tab" not in bound


def test_navigation_happens_through_on_click_callbacks():
    """Callbacks run before widgets are instantiated; inline writes do not."""
    assert "on_click=go_to" in SOURCE
    assert "on_click=_select_tab" in SOURCE


def test_go_to_sets_the_view():
    """go_to is the single place navigation state is written."""
    tree = ast.parse(SOURCE)
    functions = {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
    assert {"go_to", "current_view", "_select_tab", "_alert_tab"} <= functions


def test_every_view_is_reachable_from_the_menu():
    assert ALL_VIEWS == ("Monitoring", "Case Queue", "Alert Center")


# ------------------------------------------------------------- alert filters
def test_the_four_cards_are_the_filters():
    """The KPI cards were replaced by a segmented control, then restored."""
    assert [tab for tab, *_ in ALERT_TABS] == ["Open", "Critical", "Past SLA", "Closed"]


@pytest.mark.parametrize(
    ("tab", "sample", "expected"),
    [
        ("Open", alert(status="OPEN"), True),
        ("Open", alert(status="ACKNOWLEDGED"), False),
        ("Open", alert(status="CLOSED"), False),
        ("Critical", alert(severity="CRITICAL", status="OPEN"), True),
        ("Critical", alert(severity="CRITICAL", status="ACKNOWLEDGED"), True),
        ("Critical", alert(severity="CRITICAL", status="CLOSED"), False),
        ("Critical", alert(severity="HIGH", status="OPEN"), False),
        ("Past SLA", alert(is_overdue=True), True),
        ("Past SLA", alert(is_overdue=False), False),
        ("Closed", alert(status="CLOSED"), True),
        ("Closed", alert(status="OPEN"), False),
        ("All", alert(status="CLOSED"), True),
    ],
)
def test_tab_membership(tab, sample, expected):
    assert _matches_tab(sample, tab) is expected


def test_a_closed_critical_alert_is_not_outstanding_work():
    """Critical counts the backlog, not everything ever blocked."""
    assert _matches_tab(alert(severity="CRITICAL", status="CLOSED"), "Critical") is False


def test_tabs_partition_open_and_closed_without_overlap():
    samples = [alert(status="OPEN"), alert(status="ACKNOWLEDGED"), alert(status="CLOSED")]
    for sample in samples:
        assert not (_matches_tab(sample, "Open") and _matches_tab(sample, "Closed"))


# --- Header chrome --------------------------------------------------------
# The page header is three separate things that must read as one line: the
# sidebar toggle Streamlit owns, our page title, and the alert bell. Both
# bugs guarded here shipped silently, because broken CSS fails quietly.
def _console_css() -> str:
    from pathlib import Path

    return (Path(__file__).resolve().parents[1] / "frontend/static/console.css").read_text()


def test_sidebar_toggle_is_styled_by_its_current_testid():
    """Streamlit renamed this control; the old name left us with dead CSS.

    `stSidebarCollapsedControl` no longer exists, so every rule written
    against it silently stopped applying and the expand button rendered
    unstyled at y=-14 - half of it above the top of the viewport.
    """
    css = _console_css()
    assert '[data-testid="stExpandSidebarButton"]' in css
    assert "stSidebarCollapsedControl" not in css


def test_the_bell_is_not_wrapped_in_a_markdown_div():
    """st.markdown and st.button never share a DOM parent.

    An opening <div> written before st.button is not a wrapper - it is an
    empty sibling. One did exist, and its height inflated the header row,
    which `vertical_alignment="center"` then resolved by pushing the page
    title 28px below the bell.
    """
    from pathlib import Path

    source = (Path(__file__).resolve().parents[1] / "frontend/app.py").read_text()
    assert 'ui.write(\'<div class="bell-wrap">\')' not in source
    assert "bell-wrap" not in source


# --- Alert queue order ----------------------------------------------------
def test_newest_alert_comes_first_within_a_severity_band():
    """An analyst raising an alert expects to see it, not hunt for it."""
    from frontend.app import order_alerts

    rows = [
        alert(id=1, severity="HIGH", created_at="2026-12-25T10:00:00+00:00"),
        alert(id=2, severity="HIGH", created_at="2026-12-25T12:00:00+00:00"),
        alert(id=3, severity="HIGH", created_at="2026-12-25T11:00:00+00:00"),
    ]
    assert [a["id"] for a in order_alerts(rows)] == [2, 3, 1]


def test_urgency_still_outranks_recency():
    """Recency orders within a band - it never promotes a lesser alert."""
    from frontend.app import order_alerts

    rows = [
        alert(id=1, severity="MEDIUM", created_at="2026-12-25T12:00:00+00:00"),
        alert(id=2, severity="CRITICAL", created_at="2026-12-25T09:00:00+00:00"),
        alert(id=3, severity="HIGH", created_at="2026-12-25T11:00:00+00:00"),
    ]
    assert [a["id"] for a in order_alerts(rows)] == [2, 3, 1]


def test_a_breached_sla_outranks_everything():
    from frontend.app import order_alerts

    rows = [
        alert(id=1, severity="CRITICAL", created_at="2026-12-25T12:00:00+00:00"),
        alert(id=2, severity="MEDIUM", created_at="2026-12-25T08:00:00+00:00", is_overdue=True),
    ]
    assert order_alerts(rows)[0]["id"] == 2
