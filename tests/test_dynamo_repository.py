"""Tests for the DynamoDB backend.

An in-memory fake stands in for ``boto3`` Table so the suite needs no AWS
credentials and no network access. The fake mirrors only the operations the
repository actually uses.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest

from app.repositories import dynamo_repository
from app.repositories.dynamo_repository import (
    DynamoTransactionRepository,
    _number,
    _parse_ts,
    _to_dynamo,
)
from tests.conftest import make_record


# --------------------------------------------------------------- pure helpers
def test_to_dynamo_converts_floats_recursively():
    converted = _to_dynamo({"a": 1.5, "b": [2.5, {"c": 3.5}], "d": "text", "e": 7})
    assert converted["a"] == Decimal("1.5")
    assert converted["b"][0] == Decimal("2.5")
    assert converted["b"][1]["c"] == Decimal("3.5")
    assert converted["d"] == "text"
    assert converted["e"] == 7


@pytest.mark.parametrize(
    ("value", "expected"),
    [(Decimal("4.25"), 4.25), (3, 3.0), (2.5, 2.5), ("not-a-number", 0.0), (None, 0.0)],
)
def test_number_coercion(value, expected):
    assert _number(value) == expected


def test_parse_ts_handles_iso_strings_and_garbage():
    parsed = _parse_ts("2026-12-25T12:00:00+00:00")
    assert parsed.year == 2026
    assert parsed.tzinfo is not None
    assert _parse_ts("not-a-timestamp").tzinfo is not None


def test_parse_ts_adds_utc_to_naive_values():
    assert _parse_ts(datetime(2026, 1, 1, 10, 0, 0)).tzinfo is UTC


# ------------------------------------------------------------------ fake table
class _FakeTable:
    """Minimal in-memory stand-in for a boto3 DynamoDB Table resource."""

    def __init__(self) -> None:
        self.items: dict[tuple[str, str], dict[str, Any]] = {}

    @staticmethod
    def _condition(expression: Any) -> tuple[str, Any]:
        """Extract (attribute_name, value) from a boto3 Key(...).eq(...) condition."""
        parts = expression.get_expression()
        return parts["values"][0].name, parts["values"][1]

    def put_item(self, Item: dict[str, Any]) -> None:  # noqa: N803 - boto3 signature
        self.items[(Item["user_id"], Item["timestamp"])] = dict(Item)

    def query(self, **kwargs: Any) -> dict[str, Any]:
        attribute, value = self._condition(kwargs["KeyConditionExpression"])
        matched = [item for item in self.items.values() if item.get(attribute) == value]
        matched.sort(
            key=lambda item: str(item.get("timestamp")),
            reverse=not kwargs.get("ScanIndexForward", True),
        )
        limit = kwargs.get("Limit")
        return {"Items": matched[:limit] if limit else matched}

    def scan(self, **kwargs: Any) -> dict[str, Any]:
        values = list(self.items.values())
        if "FilterExpression" in kwargs:
            # Honour the operator. Hardcoding "!=" here silently inverted an
            # eq() filter, so a scan that should have matched PROFILE rows
            # returned every row except them - and the test still passed.
            parts = kwargs["FilterExpression"].get_expression()
            attribute, wanted = parts["values"][0].name, parts["values"][1]
            matches = (
                (lambda item: item.get(attribute) == wanted)
                if parts["operator"] == "="
                else (lambda item: item.get(attribute) != wanted)
            )
            values = [item for item in values if matches(item)]
        if kwargs.get("Select") == "COUNT":
            return {"Count": len(values)}
        limit = kwargs.get("Limit")
        return {"Items": values[:limit] if limit else values}

    def update_item(self, **kwargs: Any) -> None:
        key = (kwargs["Key"]["user_id"], kwargs["Key"]["timestamp"])
        item = self.items.get(key)
        if item is None:
            return
        # Map each ":placeholder" onto the attribute the UpdateExpression assigns.
        attribute_for = {
            ":status": "status",
            ":actor": "resolved_by",
            ":note": "resolution_note",
            ":at": "resolved_at",
        }
        for placeholder, value in kwargs["ExpressionAttributeValues"].items():
            item[attribute_for.get(placeholder, placeholder.lstrip(":"))] = value


@pytest.fixture
def dynamo(monkeypatch) -> DynamoTransactionRepository:
    """A DynamoDB repository backed by the in-memory fake table."""
    table = _FakeTable()

    class _FakeResource:
        @staticmethod
        def Table(_name: str) -> _FakeTable:  # noqa: N802 - boto3 signature
            return table

    monkeypatch.setattr(
        dynamo_repository.boto3, "resource", lambda *_args, **_kwargs: _FakeResource()
    )
    return DynamoTransactionRepository(table_name="TestTable", region_name="ap-south-1")


# ------------------------------------------------------------------- behaviour
def test_ensure_user_writes_a_profile_row(dynamo):
    dynamo.ensure_user("user_101", "Mumbai")
    history = dynamo.get_user_history("user_101", limit=10)
    assert history.profile is not None
    assert history.profile.home_location == "Mumbai"
    assert history.transaction_count == 0


def test_save_and_fetch_round_trip(dynamo, now):
    record = make_record(now, triggered_rules=["NEW_DEVICE"])
    dynamo.save_transaction(record)

    fetched = dynamo.get_transaction(record.transaction_id)
    assert fetched is not None
    assert fetched.amount == record.amount
    assert fetched.triggered_rules == ["NEW_DEVICE"]
    assert fetched.timestamp.tzinfo is not None


def test_get_transaction_returns_none_when_absent(dynamo):
    assert dynamo.get_transaction("missing") is None


def test_profile_row_is_excluded_from_history_and_feed(dynamo, now):
    dynamo.ensure_user("user_101", "Mumbai")
    dynamo.save_transaction(make_record(now, transaction_id="t1"))

    history = dynamo.get_user_history("user_101", limit=10)
    assert history.transaction_count == 1
    assert [item.transaction_id for item in dynamo.list_transactions()] == ["t1"]


def test_history_aggregates_average_and_devices(dynamo, now):
    for index, amount in enumerate((1000.0, 2000.0, 3000.0)):
        dynamo.save_transaction(
            make_record(
                now - timedelta(days=index),
                transaction_id=f"agg_{index}",
                amount=amount,
                device_id=f"device_{index}",
            )
        )

    history = dynamo.get_user_history("user_101", limit=10)
    assert history.transaction_count == 3
    assert history.average_amount == 2000.0
    assert len(history.known_devices) == 3


def test_list_transactions_is_newest_first(dynamo, now):
    dynamo.save_transaction(make_record(now - timedelta(hours=2), transaction_id="old"))
    dynamo.save_transaction(make_record(now, transaction_id="new"))
    assert [item.transaction_id for item in dynamo.list_transactions()] == ["new", "old"]


def test_count_ignores_nothing_and_reflects_writes(dynamo, now):
    assert dynamo.count() == 0
    dynamo.save_transaction(make_record(now, transaction_id="c1"))
    assert dynamo.count() == 1


def test_resolve_updates_status(dynamo, now):
    dynamo.save_transaction(make_record(now, transaction_id="case_1"))

    resolved = dynamo.resolve_transaction("case_1", "BLOCKED", "alice", "confirmed fraud")

    assert resolved is not None
    assert resolved.status == "BLOCKED"
    assert resolved.resolved_by == "alice"
    assert dynamo.get_transaction("case_1").status == "BLOCKED"


def test_resolve_unknown_transaction_returns_none(dynamo):
    assert dynamo.resolve_transaction("missing", "APPROVED", "alice", None) is None


def test_resolve_does_not_create_a_duplicate_row(dynamo, now):
    """Regression: the write and update paths must build identical sort keys.

    Pydantic serialises UTC as "...Z" while datetime.isoformat() emits "+00:00".
    When those disagreed, update_item inserted an orphan row instead of updating.
    """
    dynamo.save_transaction(make_record(now, transaction_id="case_dup"))
    assert dynamo.count() == 1

    dynamo.resolve_transaction("case_dup", "APPROVED", "alice", None)

    assert dynamo.count() == 1
    assert dynamo.get_transaction("case_dup").status == "APPROVED"


def test_sort_key_is_stable_across_equivalent_timestamps():
    from app.repositories.dynamo_repository import _sort_key

    aware = datetime(2026, 12, 25, 12, 0, 0, tzinfo=UTC)
    naive = datetime(2026, 12, 25, 12, 0, 0)
    assert _sort_key(aware) == _sort_key(naive)
    assert _sort_key(aware).endswith("+00:00")


def test_count_excludes_user_profile_rows(dynamo, now):
    """The PROFILE row shares the table but is not a transaction.

    Counting it made the DynamoDB backend report a different total than the
    SQL backend for identical data.
    """
    dynamo.ensure_user("user_101", "Mumbai")
    dynamo.ensure_user("user_102", "Bengaluru")
    assert dynamo.count() == 0

    dynamo.save_transaction(make_record(now, transaction_id="c1"))
    assert dynamo.count() == 1


def test_factory_does_not_import_sqlalchemy_eagerly():
    """Regression: the Lambda package ships boto3 but not SQLAlchemy.

    An eager `from app.repositories.sql_repository import ...` in factory.py
    crashed the DynamoDB Lambda on cold start with ModuleNotFoundError.
    """
    import ast
    from pathlib import Path

    tree = ast.parse(Path("app/repositories/factory.py").read_text(encoding="utf-8"))
    module_level = {
        node.module
        for node in tree.body            # body only — nested imports are lazy
        if isinstance(node, ast.ImportFrom) and node.module
    }
    assert not any("sql_repository" in name for name in module_level)
    assert not any("dynamo_repository" in name for name in module_level)


# --------------------------------------------------------------- customers
def test_list_customers_returns_only_profile_rows(dynamo, now):
    dynamo.ensure_user("user_102", "Bengaluru", full_name="Divya Nair")
    dynamo.ensure_user("user_101", "Mumbai", full_name="Rohan Sharma")
    dynamo.save_transaction(make_record(now, transaction_id="t1"))

    customers = dynamo.list_customers()
    assert [c.user_id for c in customers] == ["user_102", "user_101"]  # by name
    assert [c.full_name for c in customers] == ["Divya Nair", "Rohan Sharma"]


def test_list_customers_falls_back_to_the_id_when_unnamed(dynamo):
    dynamo.ensure_user("user_900", "Pune")
    assert dynamo.list_customers()[0].full_name == "Customer user_900"


def test_list_customers_is_empty_when_nothing_is_seeded(dynamo):
    assert dynamo.list_customers() == []
