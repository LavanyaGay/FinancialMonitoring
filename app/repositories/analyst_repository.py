"""Storage for console operators.

SQL-only by design. The DynamoDB backend exists to serve the stateless scoring
path on Lambda; the case-management plane (analysts, alerts, audit trail) is
relational and runs alongside PostgreSQL. See docs/ARCHITECTURE.md.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select

from app.db.models import Analyst
from app.db.session import session_scope
from app.domain.enums import AnalystRole


@dataclass(frozen=True, slots=True)
class AnalystAccount:
    """A console operator, detached from the ORM session."""

    username: str
    full_name: str
    email: str
    role: AnalystRole
    is_active: bool
    password_hash: str
    last_login_at: datetime | None = None


def _to_account(row: Analyst) -> AnalystAccount:
    return AnalystAccount(
        username=row.username,
        full_name=row.full_name,
        email=row.email,
        role=AnalystRole(row.role),
        is_active=row.is_active,
        password_hash=row.password_hash,
        last_login_at=row.last_login_at,
    )


class AnalystRepository:
    """Reads and writes analyst accounts."""

    def get(self, username: str) -> AnalystAccount | None:
        """Look up an analyst by username (case-insensitive)."""
        with session_scope() as session:
            row = session.scalar(
                select(Analyst).where(Analyst.username == username.strip().lower())
            )
            return _to_account(row) if row else None

    def list_all(self) -> list[AnalystAccount]:
        """Every analyst, ordered by username."""
        with session_scope() as session:
            rows = session.scalars(select(Analyst).order_by(Analyst.username)).all()
            return [_to_account(row) for row in rows]

    def create(
        self,
        username: str,
        full_name: str,
        email: str,
        password_hash: str,
        role: AnalystRole,
    ) -> AnalystAccount:
        """Create an analyst. Usernames are normalised to lower case."""
        with session_scope() as session:
            row = Analyst(
                username=username.strip().lower(),
                full_name=full_name,
                email=email,
                password_hash=password_hash,
                role=str(role),
                is_active=True,
            )
            session.add(row)
            session.flush()
            return _to_account(row)

    def record_login(self, username: str) -> None:
        """Stamp a successful sign-in."""
        with session_scope() as session:
            row = session.scalar(
                select(Analyst).where(Analyst.username == username.strip().lower())
            )
            if row is not None:
                row.last_login_at = datetime.now(UTC)

    def count(self) -> int:
        """Total analyst accounts."""
        with session_scope() as session:
            return len(session.scalars(select(Analyst.id)).all())
