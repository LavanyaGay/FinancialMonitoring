"""Storage abstraction shared by the SQL and DynamoDB backends."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime

from app.schemas.transaction import TransactionRecord


@dataclass(frozen=True, slots=True)
class UserProfile:
    """Behavioural baseline used by the rules engine."""

    user_id: str
    full_name: str
    home_location: str


@dataclass(slots=True)
class HistoryPoint:
    """A minimal projection of a past transaction, used for rule evaluation."""

    transaction_id: str
    amount: float
    location: str
    device_id: str
    timestamp: datetime
    merchant: str = ""
    category: str = ""


@dataclass(slots=True)
class UserHistory:
    """Everything the rules engine needs about one user, fetched in a single call."""

    user_id: str
    profile: UserProfile | None = None
    recent: list[HistoryPoint] = field(default_factory=list)
    known_devices: set[str] = field(default_factory=set)
    average_amount: float = 0.0
    transaction_count: int = 0

    @property
    def is_new_user(self) -> bool:
        """True when no prior transactions exist, so averages are not meaningful."""
        return self.transaction_count == 0

    def has_established_baseline(self, minimum: int) -> bool:
        """True when enough history exists to trust this user's average spend."""
        return self.transaction_count >= minimum and self.average_amount > 0


class TransactionRepository(ABC):
    """Interface every storage backend must satisfy."""

    @abstractmethod
    def ensure_user(self, user_id: str, home_location: str, full_name: str = "") -> None:
        """Create the customer row if it does not already exist.

        `full_name` lets a seeded customer carry a real name so alerts can say
        who was involved rather than echoing an opaque id.
        """

    @abstractmethod
    def list_customers(self) -> list[UserProfile]:
        """Every monitored customer, ordered by name.

        The console needs names, not ids: an analyst picks "Rohan Sharma",
        not "user_101".
        """

    @abstractmethod
    def get_user_history(self, user_id: str, limit: int) -> UserHistory:
        """Return the aggregated history used for rule evaluation."""

    @abstractmethod
    def save_transaction(self, record: TransactionRecord) -> None:
        """Persist a fully scored transaction."""

    @abstractmethod
    def list_transactions(self, limit: int = 200) -> list[TransactionRecord]:
        """Return processed transactions, newest first."""

    @abstractmethod
    def get_transaction(self, transaction_id: str) -> TransactionRecord | None:
        """Return a single transaction, or None when it does not exist."""

    @abstractmethod
    def resolve_transaction(
        self, transaction_id: str, new_status: str, resolved_by: str, note: str | None
    ) -> TransactionRecord | None:
        """Apply an analyst override; returns the updated record or None."""

    @abstractmethod
    def count(self) -> int:
        """Total number of stored transactions."""
