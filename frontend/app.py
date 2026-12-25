"""FraudGuard — compliance monitoring console.

    streamlit run frontend/app.py

Two surfaces, reached from the single sidebar menu:
  · Monitoring — KPIs, cases table, AI risk overview, scenario simulator
  · Case Queue — the alert list an analyst works, with approve/block actions

Layout only. Markup lives in components.py, tokens in theme.py, formatting in
formatting.py, and all I/O in api_client.py.
"""

from __future__ import annotations

import os
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import streamlit as st

# Allow `streamlit run frontend/app.py` from the repository root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from frontend import components as ui
from frontend import theme
from frontend.api_client import ApiError, MonitoringApiClient
from frontend.formatting import exact_time, inr, inr_compact, latency, relative_time
from frontend.scenarios import SCENARIOS

DEFAULT_API = os.getenv("API_BASE_URL", "http://localhost:8000")
OPEN_STATUSES = ("PENDING_REVIEW", "AUTO_BLOCKED")
RESOLVED_STATUSES = ("APPROVED", "BLOCKED")
FEED_LIMIT = 500

st.set_page_config(
    page_title="FraudGuard · Compliance",
    page_icon="🛡️",
    layout="wide",
    initial_sidebar_state="expanded",
)
theme.inject()


# ----------------------------------------------------------------- data access
def client() -> MonitoringApiClient:
    """API client bound to the configured backend."""
    return MonitoringApiClient(st.session_state.get("api_base_url", DEFAULT_API))


@st.cache_data(ttl=3, show_spinner=False)
def load_feed(base_url: str) -> dict[str, Any]:
    """Transaction feed, cached briefly so reruns stay responsive."""
    return MonitoringApiClient(base_url).list_transactions(limit=FEED_LIMIT)


def refresh() -> None:
    """Drop cached reads so the next render reflects new writes."""
    load_feed.clear()


def partition(records: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Split the feed into the groups the console reports on."""
    return {
        "open": [r for r in records if r["status"] in OPEN_STATUSES],
        "resolved": [r for r in records if r["status"] in RESOLVED_STATUSES],
        "blocked": [r for r in records if r["decision"] == "BLOCK"],
        "flagged": [r for r in records if r["decision"] == "REVIEW"],
        "cleared": [r for r in records if r["decision"] == "APPROVE"],
    }


# --------------------------------------------------------------------- actions
def submit(transactions: list[dict[str, Any]], label: str) -> None:
    """Score transactions and stash the results for rendering."""
    api = client()
    results: list[dict[str, Any]] = []
    try:
        for transaction in transactions:
            results.append(api.score(transaction))
    except ApiError as error:
        st.session_state["flash"] = ("error", str(error))
        return
    st.session_state["results"] = results
    st.session_state["results_label"] = label
    refresh()


def resolve(transaction_id: str, decision: str, analyst: str, note: str) -> None:
    """Apply an analyst override and refresh the queue."""
    try:
        client().resolve(transaction_id, decision, analyst, note or None)
    except ApiError as error:
        st.session_state["flash"] = ("error", str(error))
        return
    verb = "released" if decision == "APPROVED" else "confirmed as fraud"
    st.session_state["flash"] = ("success", f"Case {verb}.")
    refresh()
    st.rerun()


def drain_flash() -> None:
    """Show and clear any queued toast."""
    flash = st.session_state.pop("flash", None)
    if flash:
        kind, message = flash
        (st.error if kind == "error" else st.success)(message)


# -------------------------------------------------------------------- sidebar
def sidebar(health: dict[str, Any] | None, counts: dict[str, int]) -> str:
    """Single navigation menu plus connection settings. Returns the active view."""
    with st.sidebar:
        ui.write(ui.sidebar_brand())
        view = st.radio(
            "Menu",
            ["Monitoring", "Case Queue"],
            label_visibility="collapsed",
            key="view",
        )
        ui.write(ui.nav_menu("queue" if view == "Case Queue" else "monitoring", counts))

        with st.expander("Connection"):
            st.text_input(
                "API base URL",
                value=st.session_state.get("api_base_url", DEFAULT_API),
                key="api_base_url",
                help="Local backend, or an AWS Lambda Function URL.",
            )
            if st.button("Reconnect", width="stretch"):
                refresh()
                st.rerun()

        ui.write(ui.nav_footer(health))
    return view


# ------------------------------------------------------------------- KPI row
def render_kpis(feed: dict[str, Any], groups: dict[str, list]) -> None:
    """Four KPI cards; the leading one carries the accent fill."""
    kpis = feed["kpis"]
    exposure = sum(r["amount"] for r in groups["open"])
    ai_share = (
        f"{kpis['ai_invocations'] / kpis['total_transactions']:.0%} sent to AI"
        if kpis["total_transactions"]
        else "no traffic yet"
    )

    ui.write(
        ui.kpi_row(
            [
                ui.kpi(
                    "Transactions scored",
                    f"{kpis['total_transactions']:,}",
                    "↙",
                    foot=f"{inr_compact(kpis['total_volume'])} processed",
                    primary=True,
                ),
                ui.kpi(
                    "High risk alerts",
                    str(len(groups["blocked"])),
                    "↗",
                    delta=f"{inr_compact(kpis['blocked_volume'])}",
                    delta_dir="down" if groups["blocked"] else "flat",
                    foot="stopped before settlement",
                ),
                ui.kpi(
                    "Open cases",
                    str(len(groups["open"])),
                    "🗓",
                    delta=inr_compact(exposure) if exposure else "",
                    delta_dir="down" if groups["open"] else "flat",
                    foot="awaiting analyst decision" if groups["open"] else "queue clear",
                ),
                ui.kpi(
                    "Avg decision time",
                    latency(kpis["avg_latency_ms"]),
                    "⏱",
                    foot=ai_share,
                ),
            ]
        )
    )


# ------------------------------------------------------------- right-hand rail
def render_rail(feed: dict[str, Any], groups: dict[str, list]) -> None:
    """AI risk overview donut plus the recent-detections feed."""
    records = feed["transactions"]
    ui.write(
        ui.card(
            "AI Risk Overview",
            ui.risk_donut(
                [
                    ("High", len(groups["blocked"]), "#d03b3b"),
                    ("Medium", len(groups["flagged"]), "#b45309"),
                    ("Low", len(groups["cleared"]), "#0ca30c"),
                ],
                total=len(records),
                caption="Transactions",
            ),
            icon="◔",
            note="Current window",
        )
    )

    st.write("")
    detections = sorted(
        (r for r in records if r["final_risk_score"] >= 40),
        key=lambda r: r["timestamp"],
        reverse=True,
    )[:4]

    if detections:
        rows = []
        for record in detections:
            colour, _ = ui.band_of(record["final_risk_score"])
            typology = record["fraud_typology"] if record["ai_invoked"] else "Rule match"
            rows.append(
                ui.feed_item(
                    colour,
                    typology,
                    f"{record['user_id']} · {inr_compact(record['amount'])} · "
                    f"{relative_time(record['timestamp'])}",
                )
            )
    else:
        rows = [ui.feed_item("#0ca30c", "No detections", "All traffic matched baselines", True)]

    rows.append(
        ui.feed_item(
            "#94a3b8", f"{len(groups['cleared'])} auto-cleared", "below the review threshold", True
        )
    )
    ui.write(ui.card("Recent detections", "".join(rows), icon="◫"))


# ---------------------------------------------------------------- simulator
def _custom_form() -> None:
    """Free-form transaction entry for ad-hoc testing."""
    with st.form("custom_transaction", border=False):
        row1 = st.columns(3)
        user_id = row1[0].text_input("Customer", value="user_101")
        amount = row1[1].number_input("Amount (INR)", min_value=1.0, value=5000.0, step=500.0)
        location = row1[2].text_input("Location", value="Mumbai")

        row2 = st.columns(3)
        merchant = row2[0].text_input("Merchant", value="Amazon India")
        category = row2[1].text_input("Category", value="retail")
        device_id = row2[2].text_input("Device", value="device_mum_01")

        if st.form_submit_button("Score transaction", type="primary"):
            submit(
                [
                    {
                        "transaction_id": f"manual_{uuid.uuid4().hex[:10]}",
                        "user_id": user_id,
                        "amount": float(amount),
                        "currency": "INR",
                        "merchant": merchant,
                        "category": category,
                        "location": location,
                        "device_id": device_id,
                        "timestamp": datetime.now(UTC).isoformat(),
                    }
                ],
                "Custom transaction",
            )


def render_result(record: dict[str, Any]) -> None:
    """Decision card for a freshly scored transaction."""
    with st.container(border=True):
        ui.write(ui.verdict_banner(record))
        ui.write(ui.risk_meter(record["final_risk_score"]))
        left, right = st.columns([3, 2])
        with left:
            ui.write(ui.rule_chips(record))
        with right:
            cols = st.columns(3)
            cols[0].metric("Rules", record["rule_score"])
            cols[1].metric("ML", record["ml_anomaly_score"])
            cols[2].metric("Decided in", latency(record["processing_time_ms"]))
        ui.write(ui.ai_panel(record))


# --------------------------------------------------------------- monitoring
def render_monitoring(feed: dict[str, Any], groups: dict[str, list]) -> None:
    """Overview page: KPIs, cases table, right rail, simulator."""
    ui.write(ui.page_head("Compliance Overview", "Real-time transaction monitoring", "New case"))
    render_kpis(feed, groups)

    main, rail = st.columns([2.05, 1], gap="medium")

    with main:
        pool = groups["open"] or sorted(
            feed["transactions"], key=lambda r: r["final_risk_score"], reverse=True
        )
        body = (
            ui.case_table(pool[:8])
            if pool
            else ui.empty_state("✓", "No cases", "Run a scenario to generate traffic.")
        )
        ui.write(ui.card("Cases", body, icon="▤", note=f"{min(len(pool), 8)} shown"))

        st.write("")
        with st.container(border=True):
            ui.write(ui.card_head("Simulate traffic", "⚡", "Fires against seeded baselines"))
            for scenario, column in zip(SCENARIOS, st.columns(len(SCENARIOS)), strict=True):
                with column:
                    st.markdown(f"**{scenario.icon} {scenario.label}**")
                    st.caption(scenario.expected)
                    if st.button("Run", key=f"run_{scenario.key}", width="stretch"):
                        submit(scenario.build(), scenario.label)
            with st.expander("Custom transaction"):
                _custom_form()

    with rail:
        render_rail(feed, groups)

    results = st.session_state.get("results")
    if results:
        st.write("")
        with st.container(border=True):
            ui.write(
                ui.card_head(
                    st.session_state.get("results_label", "Result"),
                    "◈",
                    f"{len(results)} scored",
                )
            )
            for record in results:
                render_result(record)


# --------------------------------------------------------------- case queue
def render_case(record: dict[str, Any]) -> None:
    """Expandable case row with the analyst's actions."""
    with st.container(border=True):
        ui.write(ui.case_headline(record))
        with st.expander("Investigate"):
            left, right = st.columns([3, 2])
            with left:
                ui.write(ui.risk_meter(record["final_risk_score"]))
                ui.write(ui.rule_chips(record))
                ui.write(ui.ai_panel(record))
            with right:
                st.markdown("**Transaction**")
                st.markdown(
                    f"- Amount **{inr(record['amount'])}**\n"
                    f"- Customer `{record['user_id']}`\n"
                    f"- Merchant {record['merchant']} ({record['category']})\n"
                    f"- Location {record['location']}\n"
                    f"- Device `{record['device_id']}`\n"
                    f"- Reference `{record['transaction_id']}`\n"
                    f"- Seen {exact_time(record['timestamp'])}"
                )

            if record["status"] in RESOLVED_STATUSES:
                st.success(
                    f"Resolved as **{record['status'].title()}** by "
                    f"`{record.get('resolved_by') or 'unknown'}`"
                    + (f" — {record['resolution_note']}" if record.get("resolution_note") else "")
                )
                return

            st.divider()
            action = st.columns([2, 3, 1.2, 1.3])
            analyst = action[0].text_input(
                "Analyst", value="analyst", key=f"who_{record['transaction_id']}",
                label_visibility="collapsed", placeholder="Analyst",
            )
            note = action[1].text_input(
                "Note", key=f"note_{record['transaction_id']}",
                label_visibility="collapsed", placeholder="Resolution note (optional)",
            )
            if action[2].button("Release", key=f"ok_{record['transaction_id']}", width="stretch"):
                resolve(record["transaction_id"], "APPROVED", analyst, note)
            if action[3].button(
                "Confirm fraud", key=f"no_{record['transaction_id']}",
                type="primary", width="stretch",
            ):
                resolve(record["transaction_id"], "BLOCKED", analyst, note)


def render_queue(feed: dict[str, Any], groups: dict[str, list]) -> None:
    """Case queue page."""
    records = feed["transactions"]
    ui.write(
        ui.page_head(
            "Case Queue",
            f"{len(groups['open'])} open · {len(records)} scored in the current window",
        )
    )

    if not records:
        ui.write(ui.empty_state("🛰", "No transactions yet", "Run a scenario from Monitoring."))
        return

    controls = st.columns([1.4, 1.5, 1.6, 1.1])
    scope = controls[0].selectbox("Show", ["Open cases", "All", "Resolved"], index=0)
    decisions = controls[1].multiselect(
        "Decision", list(theme.STATUS), default=list(theme.STATUS),
        format_func=lambda key: theme.STATUS[key]["label"],
    )
    customers = controls[2].multiselect(
        "Customer", sorted({r["user_id"] for r in records}), default=[]
    )
    min_risk = controls[3].number_input("Min risk", 0, 100, 0, step=10)

    pool = {"Open cases": groups["open"], "Resolved": groups["resolved"]}.get(scope, records)
    filtered = [
        r
        for r in pool
        if r["decision"] in decisions
        and (not customers or r["user_id"] in customers)
        and r["final_risk_score"] >= min_risk
    ]

    if not filtered:
        ui.write(
            ui.empty_state(
                "✓" if scope == "Open cases" else "🔍",
                "Nothing to review" if scope == "Open cases" else "No matches",
                "Every flagged case has been resolved."
                if scope == "Open cases"
                else "Widen the filters to see more.",
            )
        )
        return

    for record in sorted(filtered, key=lambda r: r["final_risk_score"], reverse=True):
        render_case(record)

    with st.expander(f"Table view ({len(filtered)} rows)"):
        ui.write(ui.case_table(filtered))


# ------------------------------------------------------------------------ main
def main() -> None:
    """Render the console."""
    try:
        health: dict[str, Any] | None = client().health()
        feed = load_feed(st.session_state.get("api_base_url", DEFAULT_API))
    except ApiError as error:
        sidebar(None, {})
        ui.write(ui.page_head("Compliance Overview", "Backend unreachable"))
        st.error(f"{error}\n\nStart the backend with `make api`, or update the sidebar URL.")
        return

    groups = partition(feed["transactions"])
    view = sidebar(health, {"open": len(groups["open"])})
    drain_flash()

    if view == "Case Queue":
        render_queue(feed, groups)
    else:
        render_monitoring(feed, groups)


main()
