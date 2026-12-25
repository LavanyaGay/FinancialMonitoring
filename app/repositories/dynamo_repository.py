"""DynamoDB-backed implementation of :class:`TransactionRepository`.

Table layout (single table, created by DEPLOY_AWS.md):
    Partition key : user_id  (S)
    Sort key      : timestamp (S, ISO-8601)
    GSI           : transaction_id-index on transaction_id (S)

DynamoDB stores numbers as ``Decimal``; all reads convert back to float/int so
the rest of the application never sees a ``Decimal``.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import boto3
from boto3.dynamodb.conditions import Attr, Key

from app.config import get_settings
from app.repositories.base import (
    HistoryPoint,
    TransactionRepository,
    UserHistory,
    UserProfile,
)
from app.schemas.transaction import TransactionRecord, TriggeredRule

logger = logging.getLogger(__name__)

_USER_PROFILE_SORT_KEY = "PROFILE"
_TRANSACTION_INDEX = "transaction_id-index"


def _to_dynamo(value: Any) -> Any:
    """Recursively convert floats to Decimal, which is DynamoDB's number type."""
    if isinstance(value, float):
        return Decimal(str(value))
    if isinstance(value, dict):
        return {key: _to_dynamo(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_to_dynamo(item) for item in value]
    return value


def _number(value: Any, default: float = 0.0) -> float:
    """Coerce a DynamoDB number back to a plain float."""
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, int | float):
        return float(value)
    return default


def _sort_key(value: datetime) -> str:
    """Canonical sort-key representation for a transaction timestamp.

    Both the write path and the update path must produce byte-identical keys:
    DynamoDB's update_item silently *inserts* when the key does not match, which
    would create orphan rows instead of updating the original transaction.
    """
    moment = value if value.tzinfo else value.replace(tzinfo=UTC)
    return moment.astimezone(UTC).isoformat()


def _parse_ts(value: Any) -> datetime:
    """Parse an ISO-8601 sort key back into timezone-aware UTC."""
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    try:
        parsed = datetime.fromisoformat(str(value))
    except ValueError:
        return datetime.now(UTC)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _item_to_record(item: dict[str, Any]) -> TransactionRecord:
    """Map a DynamoDB item onto the API response model."""
    return TransactionRecord(
        transaction_id=item["transaction_id"],
        user_id=item["user_id"],
        amount=_number(item.get("amount")),
        currency=item.get("currency", "INR"),
        merchant=item.get("merchant", ""),
        category=item.get("category", ""),
        location=item.get("location", ""),
        device_id=item.get("device_id", ""),
        timestamp=_parse_ts(item.get("timestamp")),
        rule_score=int(_number(item.get("rule_score"))),
        ml_anomaly_score=int(_number(item.get("ml_anomaly_score"))),
        final_risk_score=int(_number(item.get("final_risk_score"))),
        decision=item.get("decision", "APPROVE"),
        status=item.get("status", "AUTO_APPROVED"),
        triggered_rules=list(item.get("triggered_rules", [])),
        rule_details=[
            TriggeredRule(
                code=detail.get("code", ""),
                description=detail.get("description", ""),
                points=int(_number(detail.get("points"))),
            )
            for detail in item.get("rule_details", [])
        ],
        fraud_typology=item.get("fraud_typology", "Not Assessed"),
        analyst_summary=item.get("analyst_summary", ""),
        ai_invoked=bool(item.get("ai_invoked", False)),
        processing_time_ms=_number(item.get("processing_time_ms")),
        resolved_by=item.get("resolved_by"),
        resolution_note=item.get("resolution_note"),
    )


class DynamoTransactionRepository(TransactionRepository):
    """Serverless storage backend used when ``STORAGE_BACKEND=dynamodb``."""

    def __init__(self, table_name: str | None = None, region_name: str | None = None) -> None:
        settings = get_settings()
        options: dict[str, Any] = {"region_name": region_name or settings.aws_region}
        if settings.dynamodb_endpoint_url:
            # DynamoDB Local needs an explicit endpoint, and boto3 still requires
            # credentials to sign requests even though the emulator ignores them.
            options["endpoint_url"] = settings.dynamodb_endpoint_url
            options.setdefault("aws_access_key_id", "local")
            options.setdefault("aws_secret_access_key", "local")

        resource = boto3.resource("dynamodb", **options)
        self._table = resource.Table(table_name or settings.dynamodb_table)

    # ------------------------------------------------------------------ users
    def ensure_user(self, user_id: str, home_location: str, full_name: str = "") -> None:
        self._table.put_item(
            Item={
                "user_id": user_id,
                "timestamp": _USER_PROFILE_SORT_KEY,
                "record_type": "profile",
                "full_name": full_name or f"Customer {user_id}",
                "home_location": home_location,
            }
        )

    def list_customers(self) -> list[UserProfile]:
        # Customers are the PROFILE rows. This scan paginates: the customer
        # list is small, but a truncated one would silently drop names from
        # the console's picker rather than fail.
        profiles: list[UserProfile] = []
        kwargs: dict[str, object] = {
            "FilterExpression": Attr("timestamp").eq(_USER_PROFILE_SORT_KEY)
        }
        while True:
            response = self._table.scan(**kwargs)
            profiles.extend(
                UserProfile(
                    user_id=item["user_id"],
                    full_name=item.get("full_name") or f"Customer {item['user_id']}",
                    home_location=item.get("home_location", ""),
                )
                for item in response.get("Items", [])
            )
            cursor = response.get("LastEvaluatedKey")
            if not cursor:
                break
            kwargs["ExclusiveStartKey"] = cursor
        profiles.sort(key=lambda profile: profile.full_name)
        return profiles

    def get_user_history(self, user_id: str, limit: int) -> UserHistory:
        response = self._table.query(
            KeyConditionExpression=Key("user_id").eq(user_id),
            ScanIndexForward=False,
            Limit=limit + 1,  # +1 so the PROFILE row never displaces a transaction
        )
        items = response.get("Items", [])

        profile: UserProfile | None = None
        points: list[HistoryPoint] = []
        devices: set[str] = set()
        total = 0.0

        for item in items:
            if item.get("timestamp") == _USER_PROFILE_SORT_KEY:
                profile = UserProfile(
                    user_id=user_id,
                    full_name=item.get("full_name", f"Customer {user_id}"),
                    home_location=item.get("home_location", ""),
                )
                continue

            amount = _number(item.get("amount"))
            total += amount
            devices.add(item.get("device_id", ""))
            points.append(
                HistoryPoint(
                    transaction_id=item.get("transaction_id", ""),
                    amount=amount,
                    location=item.get("location", ""),
                    device_id=item.get("device_id", ""),
                    timestamp=_parse_ts(item.get("timestamp")),
                    merchant=item.get("merchant", ""),
                    category=item.get("category", ""),
                )
            )

        count = len(points)
        return UserHistory(
            user_id=user_id,
            profile=profile,
            recent=points[:limit],
            known_devices=devices,
            transaction_count=count,
            average_amount=(total / count) if count else 0.0,
        )

    # ----------------------------------------------------------- transactions
    def save_transaction(self, record: TransactionRecord) -> None:
        item = _to_dynamo(record.model_dump(mode="json"))
        item["record_type"] = "transaction"
        # Overwrite Pydantic's JSON form ("...Z") with the canonical sort key so
        # it matches the key resolve_transaction builds.
        item["timestamp"] = _sort_key(record.timestamp)
        self._table.put_item(Item=item)

    def list_transactions(self, limit: int = 200) -> list[TransactionRecord]:
        # A scan is acceptable for a prototype-scale table; a production system
        # would add a GSI keyed on record_type + timestamp and query it instead.
        response = self._table.scan(Limit=limit * 2)
        records = [
            _item_to_record(item)
            for item in response.get("Items", [])
            if item.get("timestamp") != _USER_PROFILE_SORT_KEY
        ]
        records.sort(key=lambda record: record.timestamp, reverse=True)
        return records[:limit]

    def get_transaction(self, transaction_id: str) -> TransactionRecord | None:
        response = self._table.query(
            IndexName=_TRANSACTION_INDEX,
            KeyConditionExpression=Key("transaction_id").eq(transaction_id),
            Limit=1,
        )
        items = response.get("Items", [])
        return _item_to_record(items[0]) if items else None

    def resolve_transaction(
        self, transaction_id: str, new_status: str, resolved_by: str, note: str | None
    ) -> TransactionRecord | None:
        record = self.get_transaction(transaction_id)
        if record is None:
            return None

        self._table.update_item(
            Key={
                "user_id": record.user_id,
                "timestamp": _sort_key(record.timestamp),
            },
            # Refuse to create a new row if the key somehow does not exist.
            ConditionExpression=Attr("user_id").exists(),
            UpdateExpression=(
                "SET #status = :status, resolved_by = :actor, "
                "resolution_note = :note, resolved_at = :at"
            ),
            ExpressionAttributeNames={"#status": "status"},
            ExpressionAttributeValues={
                ":status": new_status,
                ":actor": resolved_by,
                ":note": note,
                ":at": datetime.now(UTC).isoformat(),
            },
        )

        record.status = new_status
        record.resolved_by = resolved_by
        record.resolution_note = note
        return record

    def count(self) -> int:
        # Exclude the per-user PROFILE rows: they share the table but are not
        # transactions, and counting them made this disagree with the SQL backend.
        response = self._table.scan(
            Select="COUNT",
            FilterExpression=Attr("timestamp").ne(_USER_PROFILE_SORT_KEY),
        )
        return int(response.get("Count", 0))
