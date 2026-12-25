"""Display formatters for the operations console.

Keeps presentation concerns out of the layout code: currency in Indian
notation, relative timestamps, compact figures and truncated identifiers.
"""

from __future__ import annotations

from datetime import UTC, datetime

_LAKH = 100_000
_CRORE = 10_000_000


def parse_timestamp(value: str | datetime) -> datetime:
    """Parse an API timestamp into timezone-aware UTC."""
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return datetime.now(UTC)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def inr(value: float) -> str:
    """Full rupee amount with Indian digit grouping (12,34,567.00)."""
    whole, _, fraction = f"{value:.2f}".partition(".")
    if len(whole) <= 3:
        grouped = whole
    else:
        head, tail = whole[:-3], whole[-3:]
        pairs = []
        while len(head) > 2:
            pairs.insert(0, head[-2:])
            head = head[:-2]
        if head:
            pairs.insert(0, head)
        grouped = ",".join([*pairs, tail])
    return f"₹{grouped}.{fraction}"


def inr_compact(value: float) -> str:
    """Compact rupee figure for stat tiles: ₹2,450 · ₹1.9L · ₹3.2Cr."""
    if value >= _CRORE:
        return f"₹{value / _CRORE:.2f}Cr"
    if value >= _LAKH:
        return f"₹{value / _LAKH:.2f}L"
    return inr(value).rsplit(".", 1)[0]


def compact_count(value: int) -> str:
    """Compact integer for stat tiles: 942 · 12.9K · 1.4M."""
    if value >= 1_000_000:
        return f"{value / 1_000_000:.1f}M"
    if value >= 10_000:
        return f"{value / 1_000:.1f}K"
    return f"{value:,}"


def relative_time(value: str | datetime, *, now: datetime | None = None) -> str:
    """Human-scale age: just now · 4m ago · 3h ago · 19 Dec."""
    moment = parse_timestamp(value)
    reference = now or datetime.now(UTC)
    seconds = (reference - moment).total_seconds()

    if seconds < 0:
        return "scheduled"
    if seconds < 45:
        return "just now"
    if seconds < 3600:
        return f"{int(seconds // 60)}m ago"
    if seconds < 86_400:
        return f"{int(seconds // 3600)}h ago"
    if seconds < 7 * 86_400:
        return f"{int(seconds // 86_400)}d ago"
    return moment.strftime("%d %b")


def exact_time(value: str | datetime) -> str:
    """Precise timestamp for case detail panels."""
    return parse_timestamp(value).strftime("%d %b %Y, %H:%M:%S UTC")


def short_id(value: str, width: int = 18) -> str:
    """Truncate a long identifier without losing its distinguishing tail."""
    if len(value) <= width:
        return value
    return f"{value[: width - 7]}…{value[-6:]}"


def latency(ms: float) -> str:
    """Scoring latency with sensible precision."""
    return f"{ms:.0f} ms" if ms >= 10 else f"{ms:.1f} ms"


def time_until(value: str | datetime, *, now: datetime | None = None) -> str:
    """How long until a deadline: in 42m · in 3h · overdue by 2h.

    `relative_time` answers "how long ago"; a future timestamp there returned
    the unhelpful word "scheduled", which rendered as "due scheduled" on the
    SLA badge.
    """
    moment = parse_timestamp(value)
    reference = now or datetime.now(UTC)
    seconds = (moment - reference).total_seconds()

    if seconds < 0:
        return f"overdue by {_span(-seconds)}"
    if seconds < 60:
        return "due now"
    return f"in {_span(seconds)}"


def _span(seconds: float) -> str:
    """Compact duration: 45m, 3h, 2d."""
    if seconds < 3600:
        return f"{int(seconds // 60)}m"
    if seconds < 86_400:
        return f"{int(seconds // 3600)}h"
    return f"{int(seconds // 86_400)}d"
