"""Server-side display formatting.

Alert text is composed on the server (it is also what goes out over the
webhook), so currency must be readable there and not only in the console.
"""

from __future__ import annotations


def inr(value: float) -> str:
    """Rupee amount with Indian digit grouping: 12,34,567.00."""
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
