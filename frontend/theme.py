"""Design tokens and stylesheet loading for the compliance console.

The console uses a light SaaS surface: white cards on a cool-grey plane, a
single blue accent, and tinted status pills. Token values and the rationale
live in docs/UI_DESIGN.md; the stylesheet itself is static/console.css.
"""

from __future__ import annotations

from pathlib import Path

import streamlit as st

# --- Status palette -------------------------------------------------------
# Every status renders as icon + label + tint, so colour never carries meaning
# alone. `tag` maps onto the CSS pill classes in console.css.
STATUS = {
    "APPROVE": {"color": "#0ca30c", "icon": "●", "label": "Cleared", "tag": "tag-good"},
    "REVIEW": {"color": "#b45309", "icon": "▲", "label": "In review", "tag": "tag-warning"},
    "BLOCK": {"color": "#d03b3b", "icon": "■", "label": "Blocked", "tag": "tag-critical"},
}

CASE_STATUS = {
    "AUTO_APPROVED": {"label": "Auto-cleared", "tag": "tag-good"},
    "PENDING_REVIEW": {"label": "Open", "tag": "tag-warning"},
    "AUTO_BLOCKED": {"label": "Escalated", "tag": "tag-critical"},
    "APPROVED": {"label": "Released", "tag": "tag-good"},
    "BLOCKED": {"label": "Confirmed fraud", "tag": "tag-critical"},
}

# Risk bands mirror the backend decision thresholds exactly, so the console can
# never imply a verdict the engine did not reach.
BANDS = ((75, "#d03b3b", "High"), (40, "#b45309", "Medium"), (0, "#0ca30c", "Low"))

BRAND = "#2563eb"
INK_MUTED = "#94a3b8"

# Deterministic avatar colours, keyed by customer id.
AVATAR_COLOURS = ("#2563eb", "#7c3aed", "#0891b2", "#c2410c", "#0ca30c", "#be123c")

_CSS_PATH = Path(__file__).parent / "static" / "console.css"


def inject() -> None:
    """Install the console stylesheet. Safe to call once per rerun."""
    st.markdown(
        f"<style>{_CSS_PATH.read_text(encoding='utf-8')}</style>",
        unsafe_allow_html=True,
    )
