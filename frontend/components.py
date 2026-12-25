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


def nav_menu(active: str, counts: dict[str, int]) -> str:
    """The console's single navigation menu — only real destinations."""
    items = (("Monitoring", "monitoring", None), ("Case Queue", "queue", counts.get("open")))
    rows = []
    for label, key, count in items:
        badge = f'<span class="nav-count">{count}</span>' if count else ""
        state = " active" if key == active else ""
        rows.append(f'<div class="nav-item{state}"><span>{_esc(label)}</span>{badge}</div>')
    return f'<div class="nav-group">Menu</div>{"".join(rows)}'


def nav_footer(health: dict[str, Any] | None) -> str:
    """Signed-in analyst plus the backend mode indicators."""
    if health is None:
        pills = '<span class="tag tag-critical">Backend offline</span>'
    else:
        ai_live = health["ai_mode"] == "live"
        ml_on = health.get("ml_enabled", True)
        pills = (
            f'<span class="tag tag-good">{_esc(health["storage_backend"]).upper()}</span>'
            f'<span class="tag {"tag-good" if ai_live else "tag-muted"}">'
            f'AI {"live" if ai_live else "simulated"}</span>'
            f'<span class="tag {"tag-good" if ml_on else "tag-muted"}">'
            f'ML {"on" if ml_on else "off"}</span>'
        )
    return (
        f'<div style="display:flex;flex-wrap:wrap;gap:0.3rem;margin-top:0.9rem">{pills}</div>'
        '<div class="nav-foot">'
        '  <div class="nav-avatar">AN</div>'
        "  <div>"
        '    <div class="nav-who">Analyst</div>'
        '    <div class="nav-mail">analyst@fraudguard.io</div>'
        "  </div>"
        "</div>"
    )


# --------------------------------------------------------------- page header
def page_head(title: str, subtitle: str, cta: str = "") -> str:
    """Page title with optional right-hand action."""
    action = f'<span class="cta">{_esc(cta)} ↗</span>' if cta else ""
    return (
        '<div class="page-head">'
        f'  <div><div class="page-title">{_esc(title)}</div>'
        f'  <div class="page-sub">{_esc(subtitle)}</div></div>'
        f'  <div class="head-tools"><span class="icon-btn">⌕</span>'
        f'  <span class="icon-btn">🔔</span>{action}</div>'
        "</div>"
    )


# ------------------------------------------------------------------ KPI card
def kpi(
    label: str,
    value: str,
    icon: str,
    delta: str = "",
    delta_dir: str = "flat",
    foot: str = "",
    primary: bool = False,
) -> str:
    """One KPI card. `primary` renders the filled accent variant."""
    delta_html = f'<span class="kpi-delta {delta_dir}">{_esc(delta)}</span>' if delta else ""
    return (
        f'<div class="kpi{" primary" if primary else ""}">'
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
