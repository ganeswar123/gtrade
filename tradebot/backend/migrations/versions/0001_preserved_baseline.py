"""Preserve the Java V1/V2 schema; legacy adoption requires an explicit operator flag."""

from alembic import context, op
from alembic.util import CommandError
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    Numeric,
    String,
    Table,
    Text,
    UniqueConstraint,
    false,
    inspect,
)

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

metadata = MetaData()
account = Table(
    "broker_account", metadata,
    Column("id", String(36), primary_key=True),
    Column("name", String(100), nullable=False),
    Column("broker", String(20), CheckConstraint("broker in ('ZERODHA','DHAN')"), nullable=False),
    Column("client_id", String(100), nullable=False),
    Column("api_key", String(200)), Column("api_secret", Text), Column("access_token", Text),
    Column("token_expires_at", DateTime(timezone=True)),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("monitoring_enabled", Boolean, nullable=False, server_default=false()),
    UniqueConstraint("broker", "client_id"),
)
dataset = Table(
    "historical_dataset", metadata,
    Column("id", String(36), primary_key=True),
    Column("account_id", ForeignKey("broker_account.id"), nullable=False),
    Column("label", String(200), nullable=False),
    Column("instrument_id", String(100), nullable=False),
    Column("segment", String(30), nullable=False),
    Column("interval_minutes", Integer, nullable=False),
    Column("start_at", DateTime(timezone=True), nullable=False),
    Column("end_at", DateTime(timezone=True), nullable=False),
    Column("checksum", String(64), nullable=False), Column("bar_count", Integer, nullable=False),
    Column("metadata", Text, nullable=False), Column("candles", Text, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
)
job = Table(
    "research_job", metadata,
    Column("id", String(36), primary_key=True), Column("kind", String(30), nullable=False),
    Column("status", String(30), nullable=False),
    Column("dataset_id", ForeignKey("historical_dataset.id"), nullable=False),
    Column("request_json", Text, nullable=False), Column("result_json", Text),
    Column("error_message", String(500)),
    Column("cancel_requested", Boolean, nullable=False, server_default=false()),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
)
Index("research_job_status_idx", job.c.status, job.c.created_at)
alert = Table(
    "alert_event", metadata,
    Column("id", String(36), primary_key=True), Column("severity", String(20), nullable=False),
    Column("title", String(200), nullable=False), Column("detail", String(1000), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
)
delivery = Table(
    "alert_delivery", metadata,
    Column("id", String(36), primary_key=True),
    Column("alert_id", ForeignKey("alert_event.id"), nullable=False),
    Column("channel", String(20), nullable=False), Column("status", String(20), nullable=False),
    Column("attempts", Integer, nullable=False, server_default="0"),
    Column("next_attempt_at", DateTime(timezone=True), nullable=False),
    Column("last_error", String(300)), UniqueConstraint("alert_id", "channel"),
)
Index("alert_delivery_due_idx", delivery.c.status, delivery.c.next_attempt_at)
snapshot = Table(
    "portfolio_snapshot", metadata,
    Column("account_id", ForeignKey("broker_account.id"), primary_key=True),
    Column("snapshot_json", Text, nullable=False),
    Column("fetched_at", DateTime(timezone=True), nullable=False),
)
strategy = Table(
    "strategy_definition", metadata,
    Column("id", String(36), primary_key=True), Column("name", String(100), nullable=False),
    Column("version", Integer, nullable=False), Column("specification", Text, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
)
intent = Table(
    "execution_intent", metadata,
    Column("id", String(36), primary_key=True),
    Column("logical_key", String(200), unique=True, nullable=False),
    Column("account_id", ForeignKey("broker_account.id"), nullable=False),
    Column("strategy_id", ForeignKey("strategy_definition.id")),
    Column("instrument_id", String(100), nullable=False),
    Column("side", String(4), CheckConstraint("side in ('BUY','SELL')"), nullable=False),
    Column("quantity", Integer, CheckConstraint("quantity > 0"), nullable=False),
    Column("limit_price", Numeric(24, 8), CheckConstraint("limit_price > 0"), nullable=False),
    Column("status", String(30), nullable=False), Column("broker_order_id", String(100)),
    Column("created_at", DateTime(timezone=True), nullable=False),
)
fill = Table(
    "execution_fill", metadata,
    Column("id", String(36), primary_key=True),
    Column("account_id", ForeignKey("broker_account.id"), nullable=False),
    Column("intent_id", ForeignKey("execution_intent.id")),
    Column("broker_fill_id", String(100), nullable=False),
    Column("strategy_id", ForeignKey("strategy_definition.id")),
    Column("instrument_id", String(100), nullable=False),
    Column("product", String(30), nullable=False),
    Column("side", String(4), CheckConstraint("side in ('BUY','SELL')"), nullable=False),
    Column("quantity", Integer, CheckConstraint("quantity > 0"), nullable=False),
    Column("price", Numeric(24, 8), CheckConstraint("price > 0"), nullable=False),
    Column("charges", Numeric(24, 8), nullable=False),
    Column("traded_at", DateTime(timezone=True), nullable=False),
    UniqueConstraint("account_id", "broker_fill_id"),
)


def upgrade() -> None:
    """Use this frozen schema even after application metadata gains future migrations."""
    tables = list(metadata.sorted_tables)
    if not context.is_offline_mode():
        inspector = inspect(op.get_bind())
        existing = set(inspector.get_table_names())
        overlap = existing.intersection(table.name for table in tables)
        if overlap:
            approved = context.get_x_argument(as_dictionary=True).get("adopt_legacy") == "true"
            if not approved:
                raise CommandError("Legacy tables detected. Back up and inspect the database, then "
                                   "explicitly use -x adopt_legacy=true; no data was recreated.")
            for table in tables:
                if table.name not in existing:
                    raise CommandError("Legacy schema is incomplete; adoption refused")
                actual = {column["name"]: column for column in inspector.get_columns(table.name)}
                if set(actual) != set(table.c.keys()):
                    raise CommandError("Legacy columns do not match the preserved schema")
                for column in table.c:
                    source = actual[column.name]
                    if (source["type"].python_type != column.type.python_type
                            or source["nullable"] != column.nullable):
                        raise CommandError("Legacy column types/nullability do not match")
                    for attribute in ("length", "precision", "scale"):
                        if (getattr(source["type"], attribute, None)
                                != getattr(column.type, attribute, None)):
                            raise CommandError("Legacy column size/precision does not match")
            return
    metadata.create_all(op.get_bind(), tables=tables, checkfirst=not context.is_offline_mode())


def downgrade() -> None:
    """Refuse destructive automatic downgrades of financial records."""
    raise CommandError("Destructive downgrade disabled; an explicitly approved restore is required")
