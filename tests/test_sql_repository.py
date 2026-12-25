"""Tests for the PostgreSQL/SQLAlchemy repository."""

from __future__ import annotations

from datetime import timedelta

from app.domain.enums import CaseStatus
from app.schemas.transaction import TriggeredRule
from tests.conftest import make_record


def test_ensure_user_is_idempotent(repository):
    repository.ensure_user("user_500", "Pune")
    repository.ensure_user("user_500", "Pune")
    history = repository.get_user_history("user_500", limit=10)
    assert history.profile is not None
    assert history.profile.home_location == "Pune"


def test_history_is_empty_for_unknown_user(repository):
    history = repository.get_user_history("ghost", limit=10)
    assert history.is_new_user
    assert history.transaction_count == 0
    assert history.profile is None


def test_save_and_fetch_round_trip(repository, now):
    record = make_record(
        now,
        triggered_rules=["NEW_DEVICE"],
        rule_details=[TriggeredRule(code="NEW_DEVICE", description="unseen", points=25)],
    )
    repository.save_transaction(record)

    fetched = repository.get_transaction(record.transaction_id)
    assert fetched is not None
    assert fetched.amount == record.amount
    assert fetched.triggered_rules == ["NEW_DEVICE"]
    assert fetched.rule_details[0].points == 25
    assert fetched.timestamp.tzinfo is not None


def test_save_autocreates_the_user(repository, now):
    repository.save_transaction(make_record(now, user_id="user_new", transaction_id="t1"))
    history = repository.get_user_history("user_new", limit=10)
    assert history.transaction_count == 1


def test_history_aggregates_average_and_devices(repository, now):
    for index, amount in enumerate((1000.0, 2000.0, 3000.0)):
        repository.save_transaction(
            make_record(
                now - timedelta(days=index),
                transaction_id=f"agg_{index}",
                amount=amount,
                device_id=f"device_{index}",
            )
        )

    history = repository.get_user_history("user_101", limit=10)
    assert history.transaction_count == 3
    assert history.average_amount == 2000.0
    assert len(history.known_devices) == 3


def test_history_is_newest_first_and_respects_limit(repository, now):
    for index in range(5):
        repository.save_transaction(
            make_record(
                now - timedelta(hours=index),
                transaction_id=f"ord_{index}",
            )
        )

    history = repository.get_user_history("user_101", limit=3)
    assert len(history.recent) == 3
    assert history.recent[0].transaction_id == "ord_0"


def test_list_transactions_is_newest_first(repository, now):
    repository.save_transaction(make_record(now - timedelta(hours=2), transaction_id="old"))
    repository.save_transaction(make_record(now, transaction_id="new"))

    listed = repository.list_transactions()
    assert [item.transaction_id for item in listed] == ["new", "old"]


def test_count_reflects_saved_rows(repository, now):
    assert repository.count() == 0
    repository.save_transaction(make_record(now, transaction_id="c1"))
    assert repository.count() == 1


def test_save_is_an_upsert(repository, now):
    repository.save_transaction(make_record(now, transaction_id="dup", amount=100.0))
    repository.save_transaction(make_record(now, transaction_id="dup", amount=999.0))

    assert repository.count() == 1
    fetched = repository.get_transaction("dup")
    assert fetched is not None
    assert fetched.amount == 999.0


def test_resolve_updates_status_and_writes_audit_log(repository, now):
    repository.save_transaction(
        make_record(now, transaction_id="case_1", status=CaseStatus.PENDING_REVIEW)
    )

    resolved = repository.resolve_transaction(
        "case_1", str(CaseStatus.APPROVED), "alice", "verified by phone"
    )

    assert resolved is not None
    assert resolved.status == CaseStatus.APPROVED
    assert resolved.resolved_by == "alice"
    assert resolved.resolution_note == "verified by phone"

    from sqlalchemy import select

    from app.db.models import AuditLog
    from app.db.session import session_scope

    with session_scope() as session:
        logs = session.scalars(select(AuditLog)).all()
        assert len(logs) == 1
        assert logs[0].previous_status == CaseStatus.PENDING_REVIEW
        assert logs[0].new_status == CaseStatus.APPROVED
        assert logs[0].actor == "alice"


def test_resolve_unknown_transaction_returns_none(repository):
    assert repository.resolve_transaction("missing", "APPROVED", "alice", None) is None


def test_pending_review_ids(repository, now):
    repository.save_transaction(
        make_record(now, transaction_id="p1", status=CaseStatus.PENDING_REVIEW)
    )
    repository.save_transaction(
        make_record(now, transaction_id="p2", status=CaseStatus.AUTO_APPROVED)
    )
    assert repository.pending_review_ids() == ["p1"]


def test_list_customers_is_ordered_by_name(repository):
    repository.ensure_user("user_zz", "Pune", full_name="Zara Khan")
    repository.ensure_user("user_aa", "Mumbai", full_name="Aarav Shah")
    names = [customer.full_name for customer in repository.list_customers()]
    assert names.index("Aarav Shah") < names.index("Zara Khan")


def test_list_customers_carries_the_home_location(repository):
    repository.ensure_user("user_bb", "Kochi", full_name="Meera Pillai")
    found = next(c for c in repository.list_customers() if c.user_id == "user_bb")
    assert found.home_location == "Kochi"
