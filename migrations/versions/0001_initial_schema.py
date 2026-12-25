"""Initial schema: users, transactions and audit_logs.

Revision ID: 0001
Revises:
Create Date: 2026-12-25
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "0001"
down_revision: str | None = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create the core monitoring tables."""
    op.create_table(
        "users",
        sa.Column("user_id", sa.String(length=64), primary_key=True),
        sa.Column("full_name", sa.String(length=128), nullable=False),
        sa.Column("home_location", sa.String(length=128), nullable=False),
        sa.Column("account_opened_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )

    op.create_table(
        "transactions",
        sa.Column("transaction_id", sa.String(length=64), primary_key=True),
        sa.Column("user_id", sa.String(length=64), nullable=False),
        sa.Column("amount", sa.Float(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False, server_default="INR"),
        sa.Column("merchant", sa.String(length=128), nullable=False),
        sa.Column("category", sa.String(length=64), nullable=False),
        sa.Column("location", sa.String(length=128), nullable=False),
        sa.Column("device_id", sa.String(length=128), nullable=False),
        sa.Column("timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("rule_score", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("ml_anomaly_score", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("final_risk_score", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("decision", sa.String(length=16), nullable=False, server_default="APPROVE"),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="AUTO_APPROVED"),
        sa.Column("triggered_rules", sa.JSON(), nullable=False),
        sa.Column("rule_details", sa.JSON(), nullable=False),
        sa.Column(
            "fraud_typology",
            sa.String(length=120),
            nullable=False,
            server_default="Not Assessed",
        ),
        sa.Column("analyst_summary", sa.Text(), nullable=False, server_default=""),
        sa.Column("ai_invoked", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("processing_time_ms", sa.Float(), nullable=False, server_default="0"),
        sa.Column("resolved_by", sa.String(length=64), nullable=True),
        sa.Column("resolution_note", sa.Text(), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.user_id"], ondelete="CASCADE"),
    )
    op.create_index("ix_transactions_user_timestamp", "transactions", ["user_id", "timestamp"])
    op.create_index("ix_transactions_decision", "transactions", ["decision"])

    op.create_table(
        "audit_logs",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("transaction_id", sa.String(length=64), nullable=False),
        sa.Column("action", sa.String(length=32), nullable=False),
        sa.Column("actor", sa.String(length=64), nullable=False),
        sa.Column("previous_status", sa.String(length=24), nullable=False),
        sa.Column("new_status", sa.String(length=24), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index("ix_audit_logs_transaction_id", "audit_logs", ["transaction_id"])


def downgrade() -> None:
    """Drop the core monitoring tables."""
    op.drop_index("ix_audit_logs_transaction_id", table_name="audit_logs")
    op.drop_table("audit_logs")
    op.drop_index("ix_transactions_decision", table_name="transactions")
    op.drop_index("ix_transactions_user_timestamp", table_name="transactions")
    op.drop_table("transactions")
    op.drop_table("users")
