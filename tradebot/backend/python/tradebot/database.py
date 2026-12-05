"""SQLAlchemy Core schema matching the preserved Java data model."""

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
    create_engine,
    event,
    false,
)
from sqlalchemy.engine import Engine
from sqlalchemy.pool import StaticPool

from tradebot.config import Settings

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
execution_config = Table(
    "execution_config", metadata,
    Column("account_id", ForeignKey("broker_account.id"), primary_key=True),
    Column("mode", String(10), CheckConstraint("mode in ('PAPER','LIVE')"), nullable=False,
           server_default="PAPER"),
    Column("trading_enabled", Boolean, nullable=False, server_default=false()),
    Column("limits_json", Text, nullable=False),
    Column("paper_capital", Numeric(24, 8), CheckConstraint("paper_capital > 0")),
    Column("updated_at", DateTime(timezone=True), nullable=False),
)
execution_order = Table(
    "execution_order", metadata,
    Column("id", String(36), primary_key=True),
    Column("intent_id", ForeignKey("execution_intent.id"), unique=True, nullable=False),
    Column("account_id", ForeignKey("broker_account.id"), nullable=False),
    Column("broker_order_id", String(100)),
    Column("correlation_id", String(100), unique=True, nullable=False),
    Column("status", String(30), nullable=False),
    Column("detail_json", Text, nullable=False, server_default="{}"),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
)
Index("execution_order_status_idx", execution_order.c.status, execution_order.c.updated_at)
execution_recon = Table(
    "execution_recon", metadata,
    Column("id", String(36), primary_key=True),
    Column("account_id", ForeignKey("broker_account.id"), nullable=False),
    Column("ok", Boolean, nullable=False),
    Column("detail", String(500), nullable=False),
    Column("checked_at", DateTime(timezone=True), nullable=False),
)
Index("execution_recon_account_idx", execution_recon.c.account_id, execution_recon.c.checked_at)
web_session = Table(
    "web_session", metadata,
    Column("digest", String(64), primary_key=True), Column("csrf", String(64), nullable=False),
    Column("username", String(100)), Column("payload", Text, nullable=False),
    Column("expires_at", DateTime(timezone=True), nullable=False, index=True),
)
login_guard = Table(
    "login_guard", metadata,
    Column("digest", String(64), primary_key=True),
    Column("window_start", DateTime(timezone=True), nullable=False),
    Column("failures", Integer, nullable=False),
)

monitor_lease = Table(
    "monitor_lease", metadata,
    Column("account_id", ForeignKey("broker_account.id"), primary_key=True),
    Column("next_allowed_at", DateTime(timezone=True), nullable=False),
)


def open_engine(settings: Settings) -> Engine:
    """Create a bounded production pool or one isolated SQLite test connection."""
    options = {"pool_pre_ping": True}
    if settings.testing and str(settings.database_url).startswith("sqlite"):
        options.update(poolclass=StaticPool, connect_args={"check_same_thread": False})
    else:
        options.update(pool_size=5, max_overflow=3)
    engine = create_engine(settings.database_url, **options)
    if engine.dialect.name == "sqlite":
        @event.listens_for(engine, "connect")
        def enable_foreign_keys(connection, record):
            connection.execute("PRAGMA foreign_keys=ON")
    return engine
