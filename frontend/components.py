"""Markup builders for the compliance console.

Each helper returns an HTML string; the caller renders it with `write()`.
Interactive controls stay in app.py so Streamlit widget state is never buried
inside markup.
"""

from __future__ import annotations

import html
from typing import Any

import streamlit as st

from frontend.formatting import compact_count, inr, relative_time, short_id
from frontend.theme import AVATAR_COLOURS, BANDS, CASE_STATUS, STATUS

_UNKNOWN = {"color": "#94a3b8", "icon": "○", "label": "Unknown", "tag": "tag-muted"}


def _esc(value: Any) -> str:
    """Escape untrusted text before it reaches the DOM.

    Merchant, location and device come from request payloads, so they are
    treated as hostile input even though the console is internal.
    """
    return html.escape(str(value), quote=True)


def status_of(decision: str) -> dict[str, str]:
    """Icon / colour / label / pill-class for a decision."""
    return STATUS.get(decision, _UNKNOWN)


def case_status_of(status: str) -> dict[str, str]:
    """Label and pill-class for a case lifecycle state."""
    return CASE_STATUS.get(status, {"label": status, "tag": "tag-muted"})


def band_of(score: int) -> tuple[str, str]:
    """Return (colour, label) for a risk score."""
    for floor, colour, label in BANDS:
        if score >= floor:
            return colour, label
    return BANDS[-1][1], BANDS[-1][2]


def avatar(identifier: str) -> str:
    """Deterministic initials avatar for a customer id."""
    colour = AVATAR_COLOURS[sum(map(ord, identifier)) % len(AVATAR_COLOURS)]
    parts = [p for p in identifier.replace("-", "_").split("_") if p]
    initials = (parts[0][0] + parts[-1][0]).upper() if len(parts) > 1 else identifier[:2].upper()
    return f'<span class="avatar" style="background:{colour}">{_esc(initials)}</span>'


def write(markup: str) -> None:
    """Render component markup."""
    st.markdown(markup, unsafe_allow_html=True)


# ------------------------------------------------------------------- sidebar
def sidebar_brand() -> str:
    """Product mark at the top of the single sidebar menu."""
    return (
        '<div class="nav-brand">'
        '  <div class="nav-logo">FG</div>'
        "  <div>"
        '    <div class="nav-word">FraudGuard</div>'
        '    <div class="nav-sub">Compliance</div>'
        "  </div>"
        "</div>"
    )


def nav_footer(profile: dict[str, Any] | None = None) -> str:
    """The signed-in analyst. System diagnostics live behind an expander."""
    profile = profile or {}
    name = profile.get("full_name") or "Not signed in"
    role = profile.get("role", "")
    initials = "".join(part[0] for part in name.split()[:2]).upper() or "?"

    return (
        '<div class="nav-foot">'
        f'  <div class="nav-avatar">{_esc(initials)}</div>'
        "  <div>"
        f'    <div class="nav-who">{_esc(name)}</div>'
        f'    <div class="nav-mail">{role_badge(role) if role else ""}</div>'
        "  </div>"
        "</div>"
    )


def system_status(health: dict[str, Any] | None) -> str:
    """Backend diagnostics. Shown inside an expander, not in the analyst's face."""
    if health is None:
        return '<span class="tag tag-critical">Backend offline</span>'
    ai_live = health["ai_mode"] == "live"
    ml_on = health.get("ml_enabled", True)
    dispatch = health.get("alerts_dispatch", "log-only")
    rows = (
        ("Database", health["storage_backend"].upper(), True),
        ("AI investigator", "Claude (live)" if ai_live else "Simulated", ai_live),
        ("ML model", "Active" if ml_on else "Disabled", ml_on),
        ("Alert delivery", "Webhook" if dispatch == "webhook" else "Log only",
         dispatch == "webhook"),
        ("Transactions scored", f"{health['transactions_stored']:,}", True),
    )
    return "".join(
        f'<div class="status-row"><span>{_esc(label)}</span>'
        f'<span class="tag {"tag-good" if good else "tag-muted"}">{_esc(value)}</span></div>'
        for label, value, good in rows
    )


# --------------------------------------------------------------- page header
def page_head(title: str, subtitle: str = "") -> str:
    """Page title block. Actions are real Streamlit widgets, rendered beside it."""
    sub = f'<div class="page-sub">{_esc(subtitle)}</div>' if subtitle else ""
    return f'<div class="page-title">{_esc(title)}</div>{sub}'


# ------------------------------------------------------------------ KPI card
def kpi(
    label: str,
    value: str,
    icon: str,
    delta: str = "",
    delta_dir: str = "flat",
    foot: str = "",
    primary: bool = False,
    tone: str = "",
) -> str:
    """One KPI card.

    `primary` renders the filled accent variant; `tone` ("is-good",
    "is-warning", "is-critical") colours the left edge bar.
    """
    delta_html = f'<span class="kpi-delta {delta_dir}">{_esc(delta)}</span>' if delta else ""
    classes = " ".join(filter(None, ("kpi", "primary" if primary else "", tone)))
    return (
        f'<div class="{classes}">'
        f'  <div class="kpi-icon">{icon}</div>'
        f'  <div class="kpi-label">{_esc(label)}</div>'
        f'  <div class="kpi-row"><span class="kpi-value">{_esc(value)}</span>{delta_html}</div>'
        f'  <div class="kpi-foot">{_esc(foot)}</div>'
        "</div>"
    )


def kpi_row(cards: list[str]) -> str:
    """Wrap KPI cards in the responsive grid."""
    return f'<div class="kpis">{"".join(cards)}</div>'


# ------------------------------------------------------------------ gauge
def risk_donut(buckets: list[tuple[str, int, str]], total: int, caption: str) -> str:
    """Semicircular donut showing the risk mix, with a legend beneath.

    `buckets` is an ordered list of (label, count, colour).
    """
    radius, stroke = 86.0, 20.0
    circumference = 3.14159 * radius  # half circle
    counted = sum(count for _, count, _ in buckets) or 1

    segments, offset = [], 0.0
    for _, count, colour in buckets:
        length = circumference * (count / counted)
        if length <= 0:
            continue
        segments.append(
            f'<circle cx="100" cy="100" r="{radius}" fill="none" stroke="{colour}" '
            f'stroke-width="{stroke}" stroke-linecap="butt" '
            f'stroke-dasharray="{length:.2f} {circumference * 2:.2f}" '
            f'stroke-dashoffset="{-offset:.2f}" transform="rotate(180 100 100)"/>'
        )
        offset += length

    legend = "".join(
        f'<div class="legend-cell"><span class="legend-dot" style="background:{colour}"></span>'
        f'<div class="legend-name">{_esc(label)}</div>'
        f'<div class="legend-num">{compact_count(count)}</div></div>'
        for label, count, colour in buckets
    )

    return (
        '<div class="gauge-wrap">'
        '  <svg viewBox="0 0 200 110" style="width:100%;max-width:260px">'
        f'    <circle cx="100" cy="100" r="{radius}" fill="none" stroke="#eef0f3" '
        f'stroke-width="{stroke}" stroke-dasharray="{circumference:.2f} {circumference * 2:.2f}" '
        '      transform="rotate(180 100 100)"/>'
        f"    {''.join(segments)}"
        "  </svg>"
        f'  <div class="gauge-center"><div class="gauge-cap">{_esc(caption)}</div>'
        f'  <div class="gauge-num">{compact_count(total)}</div></div>'
        f'  <div class="legend">{legend}</div>'
        "</div>"
    )


# ------------------------------------------------------------------- tables
def case_table(records: list[dict[str, Any]]) -> str:
    """The cases table: reference, customer, amount, risk, priority, state."""
    rows = []
    for record in records:
        state = status_of(record["decision"])
        case = case_status_of(record["status"])
        _, band = band_of(record["final_risk_score"])
        rows.append(
            "<tr>"
            f'<td><div class="c-ref">{_esc(short_id(record["transaction_id"], 20))}</div>'
            f'<div class="c-kind">{_esc(record["category"].replace("_", " ").title())}</div></td>'
            f'<td><div class="c-who">{avatar(record["user_id"])}<div>'
            f'<div class="c-name">{_esc(record["user_id"])}</div>'
            f'<div class="c-meta">{_esc(record["merchant"])} · {_esc(record["location"])}</div>'
            "</div></div></td>"
            f'<td><div class="c-amt">{_esc(inr(record["amount"]))}</div>'
            f'<div class="c-meta">{_esc(relative_time(record["timestamp"]))}</div></td>'
            f'<td><span class="tag {state["tag"]}">{_esc(band.upper())} · '
            f'{record["final_risk_score"]}</span></td>'
            f'<td><span class="tag {case["tag"]}">{_esc(case["label"].upper())}</span></td>'
            "</tr>"
        )
    return (
        '<table class="ctable"><thead><tr>'
        "<th>Case</th><th>Customer</th><th>Amount</th><th>Risk</th><th>Status</th>"
        f'</tr></thead><tbody>{"".join(rows)}</tbody></table>'
    )


# ------------------------------------------------------------------ feeds
def feed_item(colour: str, title: str, meta: str, plain: bool = False) -> str:
    """One row in the detections / activity feed."""
    return (
        f'<div class="feed-item{" plain" if plain else ""}">'
        f'  <span class="feed-dot" style="background:{colour}"></span>'
        f'  <div><div class="feed-title">{_esc(title)}</div>'
        f'  <div class="feed-meta">{_esc(meta)}</div></div>'
        "</div>"
    )


def card(title: str, body: str, icon: str = "", note: str = "") -> str:
    """A complete titled card.

    Returned as ONE string on purpose. Streamlit wraps every st.markdown call in
    its own element, so an opening <div> emitted by one call is never closed by
    a later one -- splitting a card across calls produced an empty shell with
    the content rendered outside it.
    """
    return (
        '<div class="card"><div class="card-head">'
        f'<div class="card-title">{icon} {_esc(title)}</div>'
        f'<span class="card-note">{_esc(note)}</span>'
        f'</div><div class="card-body">{body}</div></div>'
    )


def card_head(title: str, icon: str = "", note: str = "") -> str:
    """Title row for a card whose body is a Streamlit container.

    Use inside `with st.container(border=True):` -- the container draws the
    frame, this draws the heading.
    """
    return (
        '<div class="card-inline-head">'
        f'<div class="card-title">{icon} {_esc(title)}</div>'
        f'<span class="card-note">{_esc(note)}</span>'
        "</div>"
    )


# ----------------------------------------------------------------- verdicts
def verdict_banner(record: dict[str, Any]) -> str:
    """Headline decision banner for a scored transaction."""
    state = status_of(record["decision"])
    score = record["final_risk_score"]
    colour, _ = band_of(score)
    return (
        f'<div class="verdict" style="border-left-color:{colour}">'
        "  <div>"
        f'    <div class="verdict-word" style="color:{state["color"]}">'
        f'{state["icon"]} {_esc(state["label"])}</div>'
        f'    <div class="verdict-id">{_esc(short_id(record["transaction_id"], 32))}</div>'
        "  </div>"
        '  <div style="text-align:right">'
        f'    <div class="verdict-score" style="color:{colour}">{score}</div>'
        '    <div class="verdict-scale">RISK / 100</div>'
        "  </div>"
        "</div>"
    )


def risk_meter(score: int, show_scale: bool = True) -> str:
    """Severity meter: the fill carries the band, the track stays recessive."""
    colour, label = band_of(score)
    scale = (
        f'<div class="meter-scale"><span>{_esc(label)} risk</span>'
        f"<span>{score} / 100</span></div>"
        if show_scale
        else ""
    )
    return (
        '<div class="meter">'
        f'  <div class="meter-track"><div class="meter-fill" '
        f'style="width:{max(score, 2)}%;background:{colour}"></div></div>'
        f"  {scale}"
        "</div>"
    )


def rule_chips(record: dict[str, Any]) -> str:
    """Triggered-rule chips, or an explicit all-clear chip."""
    details = record.get("rule_details") or []
    if not details:
        return (
            '<div class="chips"><span class="chip chip-clean">'
            "✓ No rules triggered — matches this customer's baseline</span></div>"
        )
    chips = "".join(
        f'<span class="chip">{_esc(humanise(item["code"]))}'
        f'<span class="chip-pts">+{item["points"]}</span></span>'
        for item in details
    )
    return f'<div class="chips">{chips}</div>'


def humanise(code: str) -> str:
    """HIGH_AMOUNT_ANOMALY -> High amount anomaly."""
    return code.replace("_", " ").capitalize()


def ai_panel(record: dict[str, Any]) -> str:
    """Claude's verdict, or a note explaining why it was not consulted."""
    if not record.get("ai_invoked"):
        return (
            '<div class="ai" style="border-left-color:#94a3b8;background:#f3f4f6">'
            '  <div class="ai-head" style="color:#64748b">AI investigation</div>'
            '  <div class="ai-body">Not required — the rule score stayed below the '
            "review threshold, so this cleared on the fast path.</div>"
            "</div>"
        )
    return (
        '<div class="ai">'
        '  <div class="ai-head">AI investigation</div>'
        f'  <div class="ai-typ">{_esc(record["fraud_typology"])}</div>'
        f'  <div class="ai-body">{_esc(record["analyst_summary"])}</div>'
        "</div>"
    )


def case_headline(record: dict[str, Any]) -> str:
    """One-line summary used as an expandable case-row header."""
    state = status_of(record["decision"])
    case = case_status_of(record["status"])
    _, band = band_of(record["final_risk_score"])
    return (
        '<div style="display:flex;align-items:center;gap:0.6rem;flex-wrap:wrap">'
        f'  {avatar(record["user_id"])}'
        f'  <span class="c-amt">{_esc(inr(record["amount"]))}</span>'
        f'  <span class="tag {state["tag"]}">{_esc(band.upper())} · '
        f'{record["final_risk_score"]}</span>'
        f'  <span class="tag {case["tag"]}">{_esc(case["label"].upper())}</span>'
        f'  <span class="c-meta"><b>{_esc(record["user_id"])}</b> · '
        f'{_esc(record["merchant"])} · {_esc(record["location"])} · '
        f'{_esc(relative_time(record["timestamp"]))}</span>'
        "</div>"
    )


def empty_state(icon: str, title: str, note: str) -> str:
    """Placeholder for an empty queue or an over-filtered list."""
    return (
        f'<div class="empty"><div class="empty-icon">{icon}</div>'
        f'<div class="empty-title">{_esc(title)}</div>'
        f'<div class="empty-note">{_esc(note)}</div></div>'
    )


# ------------------------------------------------------------------- sign-in
def login_header() -> str:
    """Branding above the sign-in form."""
    return (
        '<div class="login-brand">'
        '  <div class="nav-logo">FG</div>'
        "  <div>"
        '    <div class="login-title">Sign in to FraudGuard</div>'
        '    <div class="login-note">Compliance monitoring console</div>'
        "  </div>"
        "</div>"
    )


def login_hint(accounts: tuple[tuple[str, str, str], ...], password: str) -> str:
    """Demo credentials panel, shown only on the local seeded build."""
    rows = "".join(
        f'<div class="login-acct"><code>{_esc(username)}</code>'
        f"<span>{_esc(name)} · {_esc(role)}</span></div>"
        for username, name, role in accounts
    )
    footer = (
        f'All use the password <code>{_esc(password)}</code>'
        if password
        else "Use the password set in <code>SEED_ANALYST_PASSWORD</code>."
    )
    return (
        '<div class="login-hint"><b>Demo accounts</b>'
        f"{rows}"
        f'<div class="login-pw">{footer}</div>'
        "</div>"
    )


def role_badge(role: str) -> str:
    """Coloured badge naming the signed-in role."""
    return f'<span class="role-badge role-{_esc(role)}">{_esc(role)}</span>'


def readonly_banner(role: str) -> str:
    """Explains, once, why the action buttons are absent."""
    return (
        '<div class="readonly-banner">👁 '
        f"Signed in as <b>&nbsp;{_esc(role)}&nbsp;</b> &mdash; read-only. "
        "You can review every case and alert, but only an ANALYST or ADMIN "
        "may approve, block, or action an alert.</div>"
    )


# -------------------------------------------------------------------- alerts
_SEVERITY_TAG = {"CRITICAL": "tag-critical", "HIGH": "tag-warning", "MEDIUM": "tag-info"}
_ALERT_STATUS_TAG = {"OPEN": "tag-critical", "ACKNOWLEDGED": "tag-warning", "CLOSED": "tag-good"}


def alert_headline(alert: dict[str, Any]) -> str:
    """One-line summary used as an alert row header.

    Names the customer and, when assigned, the analyst who owns it - the raw
    ids and bare usernames that preceded this told an analyst nothing.
    """
    from frontend.formatting import relative_time, time_until

    severity = _SEVERITY_TAG.get(alert["severity"], "tag-muted")
    state = _ALERT_STATUS_TAG.get(alert["status"], "tag-muted")

    if alert["status"] == "CLOSED":
        sla = '<span class="sla-done">resolved</span>'
    elif alert["is_overdue"]:
        sla = f'<span class="sla-breach">{_esc(time_until(alert["sla_due_at"]))}</span>'
    else:
        sla = f'<span class="sla-ok">due {_esc(time_until(alert["sla_due_at"]))}</span>'

    owner = ""
    if alert.get("assigned_to"):
        who = alert.get("assigned_to_name") or alert["assigned_to"]
        role = alert.get("assigned_to_role")
        owner = (
            f'<span class="alert-meta">with <b>{_esc(who)}</b>'
            f'{f" ({_esc(role)})" if role else ""}</span>'
        )

    customer = alert.get("customer_name") or alert["user_id"]
    return (
        '<div class="alert-row">'
        f'  <span class="tag {severity}">{_esc(alert["severity"])}</span>'
        f'  <span class="tag {state}">{_esc(alert["status"])}</span>'
        f'  <span class="alert-title">{_esc(alert["title"])}</span>'
        f'  <span class="alert-meta"><b>{_esc(customer)}</b> &middot; '
        f'risk {alert["risk_score"]} &middot; '
        f'{_esc(relative_time(alert["created_at"]))}</span>'
        f"  {owner}{sla}"
        "</div>"
    )
