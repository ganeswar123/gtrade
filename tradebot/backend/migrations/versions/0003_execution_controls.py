"""Add per-account execution controls, broker order tracking and reconciliation results."""

from alembic import op
from alembic.util import CommandError
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Numeric,
    String,
    Text,
)

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Add frozen execution tables without importing evolving application metadata."""
    op.create_table(
        "execution_config",
        Column("account_id", String(36), ForeignKey("broker_account.id"), primary_key=True),
        Column("mode", String(10), CheckConstraint("mode in ('PAPER','LIVE')"), nullable=False,
               server_default="PAPER"),
        Column("trading_enabled", Boolean, nullable=False, server_default="false"),
        Column("limits_json", Text, nullable=False),
        Column("paper_capital", Numeric(24, 8), CheckConstraint("paper_capital > 0")),
        Column("updated_at", DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "execution_order",
        Column("id", String(36), primary_key=True),
        Column("intent_id", String(36), ForeignKey("execution_intent.id"), unique=True,
               nullable=False),
        Column("account_id", String(36), ForeignKey("broker_account.id"), nullable=False),
        Column("broker_order_id", String(100)),
        Column("correlation_id", String(100), unique=True, nullable=False),
        Column("status", String(30), nullable=False),
        Column("detail_json", Text, nullable=False, server_default="{}"),
        Column("created_at", DateTime(timezone=True), nullable=False),
        Column("updated_at", DateTime(timezone=True), nullable=False),
    )
    op.create_index("execution_order_status_idx", "execution_order",
                    ["status", "updated_at"])
    op.create_table(
        "execution_recon",
        Column("id", String(36), primary_key=True),
        Column("account_id", String(36), ForeignKey("broker_account.id"), nullable=False),
        Column("ok", Boolean, nullable=False),
        Column("detail", String(500), nullable=False),
        Column("checked_at", DateTime(timezone=True), nullable=False),
    )
    op.create_index("execution_recon_account_idx", "execution_recon",
                    ["account_id", "checked_at"])


def downgrade() -> None:
    """Require explicit approval before deleting execution or financial state."""
    raise CommandError("Destructive downgrade disabled; an explicitly approved restore is required")
