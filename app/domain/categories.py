"""Expected spend bands per merchant category.

The rules engine judges a transaction against the customer's own history, which
says nothing about what the purchase *is*: a 20,000 rupee fruit order and a
20,000 rupee electronics order look identical to it. This module supplies the
missing axis - roughly what a retail consumer transaction in a given category
costs - so an amount can be judged on its own merits, with no history at all.

Bands are deliberately generous. They mark "unusual enough to look at", not
"typical". An unrecognised category yields no opinion rather than a guess.
"""

from __future__ import annotations

import re
from typing import Final, NamedTuple


class CategoryBand(NamedTuple):
    """A named spend band and the category keywords that map onto it."""

    name: str
    ceiling: float
    keywords: tuple[str, ...]


# Ordered: the first band whose keywords match wins, so specific bands come
# before general ones ("food delivery" before "retail").
CATEGORY_BANDS: Final[tuple[CategoryBand, ...]] = (
    CategoryBand(
        "produce and groceries",
        5_000,
        (
            "fruit", "fruits", "vegetable", "vegetables", "produce", "grocery",
            "groceries", "supermarket", "kirana", "provisions", "dmart",
            "bigbazaar", "big bazaar", "dairy", "bakery",
        ),
    ),
    CategoryBand(
        "food delivery and dining",
        5_000,
        ("food", "food delivery", "restaurant", "dining", "cafe", "swiggy", "zomato"),
    ),
    CategoryBand(
        "digital goods",
        5_000,
        ("digital goods", "digital_goods", "subscription", "streaming", "gaming", "app store"),
    ),
    CategoryBand(
        "fuel",
        10_000,
        ("fuel", "petrol", "diesel", "gas", "cng", "petrol pump"),
    ),
    CategoryBand(
        "transport",
        10_000,
        ("cab", "taxi", "auto", "ride", "metro", "bus", "uber", "ola"),
    ),
    CategoryBand(
        "bills and recharges",
        25_000,
        ("bill", "bills", "utility", "utilities", "recharge", "electricity", "broadband", "dth"),
    ),
    CategoryBand(
        "apparel",
        50_000,
        ("apparel", "clothing", "fashion", "footwear", "garments"),
    ),
    CategoryBand(
        "healthcare",
        100_000,
        ("pharmacy", "medical", "medicine", "health", "hospital", "clinic", "diagnostic"),
    ),
    CategoryBand(
        "general retail",
        100_000,
        ("retail", "shopping", "ecommerce", "e commerce", "online purchase", "purchase", "general"),
    ),
    CategoryBand(
        "electronics and appliances",
        200_000,
        ("electronics", "appliance", "appliances", "laptop", "mobile phone", "gadget"),
    ),
    CategoryBand(
        "travel",
        300_000,
        ("travel", "flight", "airline", "hotel", "booking", "holiday", "tourism", "visa"),
    ),
    CategoryBand(
        "jewellery",
        500_000,
        ("jewel", "jewellery", "jewelry", "gold", "bullion"),
    ),
    CategoryBand(
        "transfers",
        500_000,
        ("transfer", "p2p transfer", "p2p_transfer", "remittance", "upi", "neft", "imps", "wire"),
    ),
    CategoryBand(
        "education",
        500_000,
        ("education", "tuition", "school", "college", "university", "course"),
    ),
    CategoryBand(
        "rent and property",
        1_000_000,
        ("rent", "property", "mortgage", "lease", "maintenance"),
    ),
)

_TOKEN_SPLIT = re.compile(r"[^a-z0-9]+")


def normalise(category: str) -> str:
    """Lower-case a free-text category and collapse separators to spaces."""
    return " ".join(token for token in _TOKEN_SPLIT.split(category.lower()) if token)


def band_for(category: str) -> CategoryBand | None:
    """Return the band a category maps onto, or None when unrecognised.

    Returning None is deliberate: an unknown category should produce no signal
    rather than a fabricated one.
    """
    text = normalise(category)
    if not text:
        return None

    tokens = set(text.split())
    for band in CATEGORY_BANDS:
        for keyword in band.keywords:
            # Multi-word keywords match as a phrase; single words match whole
            # tokens so "gas" never matches inside "gaslight".
            if " " in keyword:
                if keyword in text:
                    return band
            elif keyword in tokens:
                return band
    return None


def expected_ceiling(category: str) -> float | None:
    """Expected upper bound for a single transaction in this category."""
    band = band_for(category)
    return band.ceiling if band else None
