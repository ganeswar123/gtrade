"""Fresh and explicit legacy-adoption migrations preserve financial records."""

from argparse import Namespace
from io import StringIO
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from alembic.util import CommandError
from sqlalchemy import MetaData, create_engine, insert, inspect, select

from tradebot.database import account, metadata
from tradebot.serialization import utc_now


def migration_config(connection, adopt=False):
    root = Path(__file__).resolve().parents[1]
    config = Config(str(root / "alembic.ini"))
    config.attributes["connection"] = connection
    config.cmd_opts = Namespace(x=["adopt_legacy=true"] if adopt else [])
    return config


def test_fresh_migrations_are_repeatable_and_downgrades_are_blocked(tmp_path):
    engine = create_engine("sqlite+pysqlite:///" + (tmp_path / "fresh.db").as_posix())
    with engine.connect() as connection:
        config = migration_config(connection)
        command.upgrade(config, "head")
        command.upgrade(config, "head")
        assert set(metadata.tables).issubset(inspect(connection).get_table_names())
        with pytest.raises(CommandError, match="Destructive"):
            command.downgrade(config, "-1")
        assert "execution_fill" in inspect(connection).get_table_names()
    engine.dispose()


def test_legacy_adoption_requires_explicit_flag_and_preserves_account_rows(tmp_path):
    engine = create_engine("sqlite+pysqlite:///" + (tmp_path / "legacy.db").as_posix())
    tables = [table for table in metadata.sorted_tables
              if table.name not in {"web_session", "login_guard", "monitor_lease",
                                    "execution_config", "execution_order",
                                    "execution_recon"}]
    metadata.create_all(engine, tables=tables)
    with engine.begin() as connection:
        connection.execute(insert(account).values(
            id="legacy", name="Existing account", broker="DHAN",
            client_id="existing", created_at=utc_now(), monitoring_enabled=False,
            access_token="preserved-ciphertext"))
    with engine.connect() as connection:
        with pytest.raises(CommandError, match="Legacy tables"):
            command.upgrade(migration_config(connection), "head")
        command.upgrade(migration_config(connection, adopt=True), "head")
        row = connection.execute(select(account)).mappings().one()
        assert row["access_token"] == "preserved-ciphertext"
        assert row["name"] == "Existing account"
        assert "web_session" in inspect(connection).get_table_names()
    engine.dispose()


def test_frozen_revisions_do_not_import_future_application_metadata(tmp_path, monkeypatch):
    import tradebot.database as database

    expected = set(database.metadata.tables)
    monkeypatch.setattr(database, "metadata", MetaData())
    engine = create_engine("sqlite+pysqlite:///" + (tmp_path / "frozen.db").as_posix())
    with engine.connect() as connection:
        command.upgrade(migration_config(connection), "head")
        assert expected.issubset(inspect(connection).get_table_names())
    engine.dispose()


def test_postgres_offline_ddl_compiles_without_database_credentials():
    root = Path(__file__).resolve().parents[1]
    output = StringIO()
    config = Config(str(root / "alembic.ini"), output_buffer=output)
    command.upgrade(config, "head", sql=True)
    statements = output.getvalue()
    assert "TIMESTAMP WITH TIME ZONE" in statements
    for name in metadata.tables:
        assert "CREATE TABLE " + name + " (" in statements
