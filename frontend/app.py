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
from dotenv import load_dotenv

# Allow `streamlit run frontend/app.py` from the repository root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from frontend import components as ui
from frontend import theme
from frontend.api_client import ApiError, AuthError, MonitoringApiClient
from frontend.formatting import exact_time, inr, inr_compact, latency, relative_time
from frontend.scenarios import SCENARIOS

load_dotenv()  # so the console sees the same .env the backend reads

DEFAULT_API = os.getenv("API_BASE_URL", "http://localhost:8000")
OPEN_STATUSES = ("PENDING_REVIEW", "AUTO_BLOCKED")
RESOLVED_STATUSES = ("APPROVED", "BLOCKED")
FEED_LIMIT = 500
# Seeded customer with a full behavioural baseline - the useful default.
DEFAULT_CUSTOMER = "user_101"

# (username, full name, what the role may do)
SEEDED_ACCOUNTS = (
    ("admin", "Priya Raman", "ADMIN — full access"),
    ("analyst", "Arjun Mehta", "ANALYST — can approve and block"),
    ("viewer", "Neha Shah", "VIEWER — read-only"),
)
# Read from the environment rather than hardcoded: the password is whatever
# SEED_ANALYST_PASSWORD was set to when the accounts were created.
SEEDED_PASSWORD = os.getenv("SEED_ANALYST_PASSWORD", "")

st.set_page_config(
    page_title="FraudGuard · Compliance",
    page_icon="🛡️",
    layout="wide",
    initial_sidebar_state="expanded",
)
theme.inject()


# ----------------------------------------------------------------- data access
def client() -> MonitoringApiClient:
    """API client bound to the configured backend and current session token."""
    return MonitoringApiClient(
        st.session_state.get("api_base_url", DEFAULT_API),
        token=st.session_state.get("token"),
    )


ALL_VIEWS = ("Monitoring", "Case Queue", "Alert Center")
ALERTS_VIEW = "Alert Center"


def can_see_alerts() -> bool:
    """Whether this role gets the Alert Center and the notification bell.

    A VIEWER reviews cases but is not part of the alert-handling rota, so the
    alert surface is hidden from them entirely rather than shown read-only.
    """
    return bool(analyst().get("can_resolve_cases"))


def allowed_views() -> tuple[str, ...]:
    """Views the signed-in role may open."""
    if can_see_alerts():
        return ALL_VIEWS
    return tuple(view for view in ALL_VIEWS if view != ALERTS_VIEW)


def current_view() -> str:
    """The page being shown.

    Plain session state, never a widget key. Binding it to `st.radio(key="view")`
    meant any later write raised StreamlitWidgetAlreadyInstantiatedError - which
    is exactly what the bell did.
    """
    permitted = allowed_views()
    view = st.session_state.get("view", permitted[0])
    # A session can carry a view the new role may not open - for example after
    # signing out of an analyst account and back in as a viewer.
    return view if view in permitted else permitted[0]


def go_to(view: str) -> None:
    """Navigate. Safe from an on_click callback, which runs before widgets."""
    st.session_state["view"] = view


def analyst() -> dict[str, Any]:
    """The signed-in analyst's profile."""
    return st.session_state.get("analyst", {})


def can_act() -> bool:
    """Whether the signed-in role may approve, block, or action an alert."""
    return bool(analyst().get("can_resolve_cases"))


def sign_out() -> None:
    """Drop the session and return to the login screen."""
    for key in ("token", "analyst", "results", "results_label", "view", "open_alerts"):
        st.session_state.pop(key, None)
    refresh()
    st.rerun()


@st.cache_data(ttl=3, show_spinner=False)
def load_feed(base_url: str) -> dict[str, Any]:
    """Transaction feed, cached briefly so reruns stay responsive."""
    return MonitoringApiClient(base_url).list_transactions(limit=FEED_LIMIT)


@st.cache_data(ttl=3, show_spinner=False)
def load_alerts(base_url: str, token: str) -> dict[str, Any]:
    """Alert feed. Keyed on the token so a role change never serves stale data."""
    return MonitoringApiClient(base_url, token=token).alerts(limit=FEED_LIMIT)


@st.cache_data(ttl=60, show_spinner=False)
def load_customers(base_url: str) -> list[dict[str, Any]]:
    """Monitored customers. Cached longer than the feed - the roster is stable."""
    return MonitoringApiClient(base_url).customers()["customers"]


def refresh() -> None:
    """Drop cached reads so the next render reflects new writes."""
    load_feed.clear()
    load_alerts.clear()
    load_customers.clear()


def page_header(title: str, subtitle: str, open_alerts: int) -> None:
    """Page title and the notification bell, on one line.

    `vertical_alignment="center"` keeps the bell level with the title, and the
    bell uses an on_click callback so navigation happens before any widget on
    the next run is instantiated.
    """
    if not can_see_alerts():
        # No bell for roles without the alert surface - a button that navigates
        # somewhere they cannot go is worse than no button.
        ui.write(f'<div class="page-title-row">{ui.page_head(title, subtitle)}</div>')
    else:
        left, right = st.columns([5, 1], vertical_alignment="center")
        with left:
            ui.write(f'<div class="page-title-row">{ui.page_head(title, subtitle)}</div>')
        with right:
            # No wrapper div around the button: st.markdown and st.button land
            # in separate element containers, so a "wrapper" is really an empty
            # sibling that inflates this column and shoves the title off-line.
            # The button is styled through the column instead - see console.css.
            st.button(
                f"🔔 {open_alerts}" if open_alerts else "🔔",
                key=f"bell_{title}",
                on_click=go_to,
                args=(ALERTS_VIEW,),
                help=(
                    f"{open_alerts} open alert{'s' if open_alerts != 1 else ''} — "
                    "open the Alert Center"
                    if open_alerts
                    else "No open alerts"
                ),
            )

    # Toasts render *after* the header: emitted before it, they pushed the page
    # title down and out of line with the sidebar toggle.
    drain_flash()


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


def resolve(transaction_id: str, decision: str, note: str) -> None:
    """Apply an analyst override. The actor is taken from the bearer token."""
    try:
        client().resolve(transaction_id, decision, note or None)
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
def login_screen() -> None:
    """Credential form, centred on a painted background."""
    # A zero-height marker: it only exists so the stylesheet can paint the
    # login background. The 68vh spacer that used to be here pushed the form
    # off the bottom of the viewport.
    ui.write('<div class="login-stage"></div>')
    _, middle, _ = st.columns([1, 1.15, 1])
    with middle:
        with st.container(border=True):
            ui.write(ui.login_header())
            with st.form("sign_in", border=False):
                username = st.text_input("Username", placeholder="analyst")
                password = st.text_input("Password", type="password", placeholder="••••••••")
                if st.form_submit_button("Sign in", type="primary", width="stretch"):
                    _attempt_login(username, password)
        # Never print a password unless this is plainly a local demo: the same
        # panel on a deployed console would be a credential leak.
        is_local = any(
            host in st.session_state.get("api_base_url", DEFAULT_API)
            for host in ("localhost", "127.0.0.1")
        )
        ui.write(ui.login_hint(SEEDED_ACCOUNTS, SEEDED_PASSWORD if is_local else ""))
        ui.write(
            '<div class="login-foot">FraudGuard · AI-powered transaction monitoring</div>'
        )


def _attempt_login(username: str, password: str) -> None:
    """Exchange credentials for a token and start the session."""
    if not username or not password:
        st.warning("Enter both a username and a password.")
        return
    try:
        session = client().login(username.strip(), password)
    except ApiError as error:
        st.error(str(error))
        return
    st.session_state["token"] = session["access_token"]
    st.session_state["analyst"] = session["analyst"]
    refresh()
    st.rerun()


def sidebar(health: dict[str, Any] | None, counts: dict[str, int]) -> str:
    """Navigation, system status, then the signed-in analyst.

    Navigation is a column of buttons rather than a radio: the radio rendered
    visible selection circles and, as a widget, locked `view` against writes.
    """
    active = current_view()
    with st.sidebar:
        ui.write(ui.sidebar_brand())
        ui.write('<div class="nav-list">')
        badges = {"Case Queue": counts.get("open"), ALERTS_VIEW: counts.get("alerts")}
        for view in allowed_views():
            count = badges.get(view)
            st.button(
                f"{view}  ·  {count}" if count else view,
                key=f"nav_{view}",
                on_click=go_to,
                args=(view,),
                width="stretch",
                type="primary" if view == active else "secondary",
            )
        ui.write("</div>")

        with st.expander("System status"):
            ui.write(ui.system_status(health))
            st.text_input(
                "API base URL",
                value=st.session_state.get("api_base_url", DEFAULT_API),
                key="api_base_url",
                help="Local backend, or an AWS Lambda Function URL.",
            )
            if st.button("Reconnect", width="stretch"):
                refresh()
                st.rerun()

        ui.write(ui.nav_footer(analyst()))
        if st.button("Sign out", width="stretch"):
            sign_out()

    return active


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
def customer_roster() -> list[dict[str, Any]]:
    """The customer list, or an empty one when the API cannot be reached.

    A filter that cannot load its labels should degrade to ids, not take the
    whole page down with it.
    """
    try:
        return load_customers(st.session_state.get("api_base_url", DEFAULT_API))
    except ApiError:
        return []


def customer_label(customer: dict[str, Any]) -> str:
    """Name first, id second - the analyst recognises the name."""
    return f"{customer['full_name']} ({customer['user_id']})"


def customer_labels(roster: list[dict[str, Any]]) -> dict[str, str]:
    """user_id -> display label, for controls whose values must stay ids."""
    return {customer["user_id"]: customer_label(customer) for customer in roster}


def default_customer_index(customers: list[dict[str, Any]]) -> int:
    """Preselect a seeded customer with a real baseline.

    Customers sort by name, and ad-hoc ids typed before this was a picker get
    a "Customer <id>" placeholder name that sorts to the front - so position 0
    is the least useful account to score against, not the most.
    """
    for index, customer in enumerate(customers):
        if customer["user_id"] == DEFAULT_CUSTOMER:
            return index
    return 0


def _custom_form() -> None:
    """Free-form transaction entry for ad-hoc testing."""
    customers = customer_roster()

    with st.form("custom_transaction", border=False):
        row1 = st.columns(3)
        # A picker, not free text: a typed id creates a customer with no
        # history, and the engine cannot flag a baseline it has never seen.
        if customers:
            picked = row1[0].selectbox(
                "Customer",
                options=customers,
                index=default_customer_index(customers),
                format_func=customer_label,
                help="Scored against this customer's own baseline",
            )
            user_id = picked["user_id"]
        else:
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
    page_header(
        "Compliance Overview",
        "Real-time transaction monitoring",
        st.session_state.get("open_alerts", 0),
    )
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
                    # Name the transaction count: Velocity posts four and
                    # Travel two, so one click can raise more than one alert.
                    st.caption(
                        f"{scenario.expected} · {scenario.posts} txns"
                        if scenario.posts > 1
                        else scenario.expected
                    )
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

            if not can_act():
                st.info(
                    "Read-only: your role cannot approve or block. "
                    "Sign in as an ANALYST or ADMIN to action this case."
                )
                return

            st.divider()
            action = st.columns([4, 1.2, 1.3])
            note = action[0].text_input(
                "Note", key=f"note_{record['transaction_id']}",
                label_visibility="collapsed", placeholder="Resolution note (optional)",
            )
            if action[1].button("Release", key=f"ok_{record['transaction_id']}", width="stretch"):
                resolve(record["transaction_id"], "APPROVED", note)
            if action[2].button(
                "Confirm fraud", key=f"no_{record['transaction_id']}",
                type="primary", width="stretch",
            ):
                resolve(record["transaction_id"], "BLOCKED", note)


# The KPI cards are the filter. Each one is a card with a transparent button
# laid over it, so the whole card is the click target.
ALERT_TABS: tuple[tuple[str, str, str, str], ...] = (
    ("Open", "🔔", "awaiting an analyst", ""),
    ("Critical", "■", "blocked transactions", "is-critical"),
    ("Past SLA", "⏱", "response target elapsed", "is-warning"),
    ("Closed", "✓", "investigations finished", "is-good"),
)


SEVERITY_ORDER = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2}


def order_alerts(alerts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Queue order: breached SLA first, then severity, then newest.

    Python's sort is stable, so ordering by recency and re-sorting by urgency
    keeps recency inside each band. An alert you just raised lands at the top
    of its group instead of behind every older alert of the same severity.
    """
    newest_first = sorted(alerts, key=lambda a: a["created_at"], reverse=True)
    return sorted(
        newest_first,
        key=lambda a: (not a["is_overdue"], SEVERITY_ORDER.get(a["severity"], 9)),
    )


def _matches_tab(alert: dict[str, Any], tab: str) -> bool:
    """Whether an alert belongs under the selected tab."""
    if tab == "All":
        return True
    if tab == "Open":
        return alert["status"] == "OPEN"
    if tab == "Critical":
        return alert["severity"] == "CRITICAL" and alert["status"] != "CLOSED"
    if tab == "Past SLA":
        return alert["is_overdue"]
    return alert["status"] == "CLOSED"


def _alert_tab() -> str:
    """The currently selected alert filter."""
    return st.session_state.get("alert_tab", "Open")


def _select_tab(tab: str) -> None:
    """Change the alert filter. Callback-safe."""
    st.session_state["alert_tab"] = tab


def render_alert_tabs(alerts: list[dict[str, Any]]) -> str:
    """Four KPI cards acting as filters. Returns the selected tab."""
    active = _alert_tab()
    columns = st.columns(len(ALERT_TABS))

    for (tab, icon, foot, tone), column in zip(ALERT_TABS, columns, strict=True):
        count = sum(1 for a in alerts if _matches_tab(a, tab))
        with column:
            ui.write(
                '<div class="kpi-slot">'
                + ui.kpi(
                    tab,
                    str(count),
                    icon,
                    foot=foot,
                    primary=(tab == active),
                    tone="" if tab == active else (tone if count else ""),
                )
                + "</div>"
            )
            st.button(
                f"Show {tab}",
                key=f"tab_{tab}",
                on_click=_select_tab,
                args=(tab,),
                width="stretch",
                help=f"Show {tab.lower()} alerts",
            )
    return active


def render_alerts() -> None:
    """Alert Center: every REVIEW and BLOCK raised, with SLA state."""
    try:
        feed = load_alerts(
            st.session_state.get("api_base_url", DEFAULT_API), st.session_state["token"]
        )
    except AuthError as error:
        st.error(f"{error} Sign in again.")
        return
    except ApiError as error:
        st.error(str(error))
        return

    summary = feed["summary"]
    alerts = feed["alerts"]
    page_header(
        "Alert Center",
        f"{summary['open_count']} open · {summary['overdue_count']} past SLA",
        summary["open_count"],
    )

    if not can_act():
        ui.write(ui.readonly_banner(analyst().get("role", "VIEWER")))

    chosen = render_alert_tabs(alerts)
    st.caption(
        "**Past SLA** — the response-time target for the alert's severity has "
        "elapsed and it is still unresolved "
        "(Critical 60 min · High 4 h · Medium 24 h)."
    )

    visible = [a for a in alerts if _matches_tab(a, chosen)]
    if not visible:
        ui.write(
            ui.empty_state(
                "✓" if chosen != "Closed" else "🔍",
                "Nothing to action" if chosen != "Closed" else "Nothing closed yet",
                f"No alerts are currently under “{chosen}”.",
            )
        )
        return

    for alert in order_alerts(visible):
        with st.container(border=True):
            ui.write(ui.alert_headline(alert))
            with st.expander("Detail"):
                st.markdown(alert["detail"])
                st.caption(
                    f"Transaction `{alert['transaction_id']}` · raised "
                    f"{exact_time(alert['created_at'])} · response target "
                    f"{exact_time(alert['sla_due_at'])} · "
                    f"{'sent to webhook' if alert['dispatched'] else 'recorded, not dispatched'}"
                )
                if not can_act() or alert["status"] == "CLOSED":
                    continue
                buttons = st.columns([1.2, 1.2, 4])
                if alert["status"] == "OPEN" and buttons[0].button(
                    "Acknowledge", key=f"ack_{alert['id']}", width="stretch"
                ):
                    _alert_action(alert["id"], "acknowledge")
                if buttons[1].button(
                    "Close", key=f"cls_{alert['id']}", type="primary", width="stretch"
                ):
                    _alert_action(alert["id"], "close")


def _alert_action(alert_id: int, action: str) -> None:
    """Acknowledge or close an alert, then refresh."""
    api = client()
    try:
        if action == "acknowledge":
            api.acknowledge_alert(alert_id)
        else:
            api.close_alert(alert_id)
    except ApiError as error:
        st.session_state["flash"] = ("error", str(error))
        return
    st.session_state["flash"] = ("success", f"Alert {alert_id} {action}d.")
    refresh()
    st.rerun()


def render_queue(feed: dict[str, Any], groups: dict[str, list]) -> None:
    """Case queue page."""
    records = feed["transactions"]
    page_header(
        "Case Queue",
        f"{len(groups['open'])} open · {len(records)} scored in the current window",
        st.session_state.get("open_alerts", 0),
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
    # Options stay user_ids - the filter below matches on them - while the
    # label shown is the customer's name, as in the simulator's picker.
    labels = customer_labels(customer_roster())
    customers = controls[2].multiselect(
        "Customer",
        sorted({r["user_id"] for r in records}, key=lambda uid: labels.get(uid, uid)),
        default=[],
        format_func=lambda uid: labels.get(uid, uid),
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
    if not st.session_state.get("token"):
        login_screen()
        return

    try:
        health: dict[str, Any] | None = client().health()
        feed = load_feed(st.session_state.get("api_base_url", DEFAULT_API))
        open_alerts = 0
        if can_see_alerts():
            summary = load_alerts(
                st.session_state.get("api_base_url", DEFAULT_API), st.session_state["token"]
            )["summary"]
            open_alerts = summary["open_count"]
    except AuthError:
        # The token expired or the account was disabled: drop straight back to
        # the sign-in form rather than leaving a half-rendered console.
        for key in ("token", "analyst"):
            st.session_state.pop(key, None)
        refresh()
        st.warning("Your session has ended. Please sign in again.")
        login_screen()
        return
    except ApiError as error:
        sidebar(None, {})
        ui.write(ui.page_head("Compliance Overview", "Backend unreachable"))
        st.error(
            f"{error}\n\nStart the backend with `make api`, "
            "or update the sidebar URL."
        )
        return

    groups = partition(feed["transactions"])
    counts = {"open": len(groups["open"]), "alerts": open_alerts}
    st.session_state["open_alerts"] = open_alerts
    view = sidebar(health, counts)

    if view == ALERTS_VIEW:
        render_alerts()
    elif view == "Case Queue":
        render_queue(feed, groups)
    else:
        render_monitoring(feed, groups)


# Streamlit executes this file as "__main__", so the guard does not change how
# the console runs - it only makes the module importable by the test suite.
if __name__ == "__main__":
    main()
