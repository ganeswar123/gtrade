"""Alembic entry point using environment credentials without persisting or logging them."""

from alembic import context
from sqlalchemy import create_engine

from tradebot.config import database_url_from_env
from tradebot.database import metadata


def run_migrations() -> None:
    """Support offline DDL checks and caller-owned test connections without schema side effects."""
    if context.is_offline_mode():
        context.configure(url="postgresql+psycopg://", target_metadata=metadata, literal_binds=True)
        with context.begin_transaction():
            context.run_migrations()
        return
    supplied = context.config.attributes.get("connection")
    if supplied is not None:
        context.configure(connection=supplied, target_metadata=metadata)
        with context.begin_transaction():
            context.run_migrations()
        return
    engine = create_engine(database_url_from_env(), pool_pre_ping=True)
    try:
        with engine.connect() as connection:
            context.configure(connection=connection, target_metadata=metadata)
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


run_migrations()
