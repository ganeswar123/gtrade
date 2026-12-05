"""Add server-side sessions, sign-in throttles and read-only monitor leases."""

from alembic import op
from alembic.util import CommandError
from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, Text

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Add frozen Python-specific tables without importing evolving application metadata."""
    op.create_table(
        "web_session",
        Column("digest", String(64), primary_key=True),
        Column("csrf", String(64), nullable=False),
        Column("username", String(100)), Column("payload", Text, nullable=False),
        Column("expires_at", DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_web_session_expires_at", "web_session", ["expires_at"])
    op.create_table(
        "login_guard",
        Column("digest", String(64), primary_key=True),
        Column("window_start", DateTime(timezone=True), nullable=False),
        Column("failures", Integer, nullable=False),
    )
    op.create_table(
        "monitor_lease",
        Column("account_id", String(36), ForeignKey("broker_account.id"), primary_key=True),
        Column("next_allowed_at", DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    """Require explicit approval before deleting authentication or financial state."""
    raise CommandError("Destructive downgrade disabled; an explicitly approved restore is required")
