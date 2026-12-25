"""Seeds baseline user profiles and historical transactions.

Without a baseline the rules engine has nothing to compare against, so the
first few transactions of a demo would never trigger. This module creates two
realistic Indian retail users with a fortnight of normal spend.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from app.domain.enums import CaseStatus, Decision, FraudTypology
from app.repositories.base import TransactionRepository
from app.schemas.transaction import TransactionRecord

logger = logging.getLogger(__name__)

SEED_SUMMARY = "Seeded baseline transaction representing normal user behaviour."

# (user_id, home_location, device_id, average amount, merchant, category)
BASELINE_USERS: tuple[tuple[str, str, str, float, str, str], ...] = (
    ("user_101", "Mumbai", "device_mum_01", 2400.0, "BigBazaar Mumbai", "groceries"),
    ("user_102", "Bengaluru", "device_blr_07", 1650.0, "Swiggy Bengaluru", "food_delivery"),
    ("user_103", "Chennai", "device_chn_03", 3100.0, "Croma Chennai", "electronics"),
)

_HISTORY_DAYS = 10
_AMOUNT_WOBBLE = (0.82, 1.0, 1.14, 0.93, 1.07)


def _baseline_records(
    user_id: str,
    location: str,
    device_id: str,
    average: float,
    merchant: str,
    category: str,
    now: datetime,
) -> list[TransactionRecord]:
    """Build a fortnight of low-risk transactions for one user."""
    records: list[TransactionRecord] = []
    for index in range(_HISTORY_DAYS):
        amount = round(average * _AMOUNT_WOBBLE[index % len(_AMOUNT_WOBBLE)], 2)
        records.append(
            TransactionRecord(
                transaction_id=f"seed_{user_id}_{index:02d}",
                user_id=user_id,
                amount=amount,
                currency="INR",
                merchant=merchant,
                category=category,
                location=location,
                device_id=device_id,
                # Spread across days at a plausible shopping hour.
                timestamp=now - timedelta(days=_HISTORY_DAYS - index, hours=index % 6),
                rule_score=0,
                ml_anomaly_score=0,
                final_risk_score=0,
                decision=Decision.APPROVE,
                status=CaseStatus.AUTO_APPROVED,
                triggered_rules=[],
                rule_details=[],
                fraud_typology=str(FraudTypology.NOT_ASSESSED),
                analyst_summary=SEED_SUMMARY,
                ai_invoked=False,
                processing_time_ms=0.0,
            )
        )
    return records


def seed_baseline(repository: TransactionRepository, *, force: bool = False) -> int:
    """Insert baseline users and history. Returns the number of rows written.

    Idempotent: does nothing when the store already holds data, unless ``force``.
    """
    if not force and repository.count() > 0:
        logger.info("Seed skipped - storage already contains transactions")
        return 0

    now = datetime.now(UTC)
    written = 0

    for user_id, location, device_id, average, merchant, category in BASELINE_USERS:
        repository.ensure_user(user_id, location)
        for record in _baseline_records(
            user_id, location, device_id, average, merchant, category, now
        ):
            repository.save_transaction(record)
            written += 1

    logger.info("Seeded %d baseline transactions across %d users", written, len(BASELINE_USERS))
    return written
