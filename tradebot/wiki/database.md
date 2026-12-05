# Database support and local options

[Wiki home](README.md) | [Operations](operations.md) | [Verification](verification.md)

Source-reviewed 2026-12-05. **PostgreSQL is still required for normal application startup. SQLite is supported only in explicitly constructed test fixtures.** Java removal did not change this requirement, and the database discussion did not approve or implement a SQLite runtime mode.

## Current support

| Choice | Status in this repository | Local use |
| --- | --- | --- |
| Native Windows PostgreSQL | Intended runtime; real PostgreSQL integration verification remains outstanding | Previously selected local setup; no server installation is performed by the application |
| PostgreSQL in Docker | Existing optional [database-only Compose template](../deploy/compose.yaml); not exercised here | Same database engine, different hosting; requires Docker and private configuration |
| PostgreSQL in WSL2 | Same engine in principle; no repository-specific WSL setup has been verified | Requires operator installation, connectivity and lifecycle checks |
| SQLite | Isolated unit/integration fixtures and migration tests only | No supported application/demo startup command or environment toggle |
| MySQL/MariaDB/SQL Server | Not supported by current runtime configuration | Not a drop-in connection-string replacement |

## Initial PostgreSQL setup on Windows

For the formatted walkthrough, open the [HTML database setup section](startup.html#database-install). These are operator instructions, not commands executed or integration-verified during this documentation update.

1. Use the [official PostgreSQL Windows installer](https://www.postgresql.org/download/windows/). Install Server and Command Line Tools; pgAdmin is optional. Use a maintained PostgreSQL 16 patch to match the repository template's major version. Keep the administrator password private; do not use the administrator as the app account.
2. Confirm the intended Windows service is running using Services or `Get-Service -Name '*postgres*' | Select-Object Name, Status`. Check the selected local port with `Test-NetConnection -ComputerName 127.0.0.1 -Port 5432`. Do not stop an unrelated listener, expose PostgreSQL publicly or weaken authentication rules.
3. Open SQL Shell (psql) from the Start menu, or, if it is on PATH, connect with `psql -X -h 127.0.0.1 -p 5432 -U postgres -d postgres -W`. Use your actual administrator and selected port; enter its password at the private prompt. A missing `psql` command does not necessarily mean the server is missing.
4. At the **psql prompt, not PowerShell**, inspect the example names before creating anything:

```text
\du tradebot_test
\l tradebot_test
```

Only if both names are unused and the target is confirmed, explicitly create an isolated local role/database:

```text
CREATE ROLE tradebot_test LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE;
\password tradebot_test
CREATE DATABASE tradebot_test OWNER tradebot_test;
\q
```

`\password` privately prompts twice for the application database password. Do not embed a password in SQL/URLs, reset existing users, drop existing objects or substitute production data. If either name exists, inspect it or choose new names consistently instead of rerunning creation blindly.

5. Connect from PowerShell as the app user: `psql -X -h 127.0.0.1 -p 5432 -U tradebot_test -d tradebot_test -W`. Alternatively, use SQL Shell with the same connection fields. At the psql prompt, run `SELECT current_database(), current_user;` and `\conninfo`; both names should be `tradebot_test`. Exit with `\q`.
6. Configure each backend process privately: `DB_URL=postgresql://127.0.0.1:5432/tradebot_test`, `DB_USER=tradebot_test`, and `DB_PASSWORD` set to the new role's password. These are environment values, not a dotenv file the app will auto-load. Dashboard username/password-hash and encryption-key settings are separate requirements; see the [HTML settings checklist](startup.html#environment).
7. After installing backend dependencies and reviewing the fresh isolated target, follow the [schema preparation step](startup.html#migrations). From `backend`, use `.venv/Scripts/python.exe -m alembic upgrade head`, then `-m alembic current` and `-m alembic heads` with that interpreter to compare the applied revision against the available head. Startup does not migrate automatically. Existing databases require backup/adoption review, not a blind upgrade or recreated schema.

Adjust every host/port/name consistently if your installation differs. Connection checks prove connectivity only; they do not certify PostgreSQL locking, provider behavior or complete application readiness.

## Why changing DB_URL is insufficient

- [config.py](../backend/python/tradebot/config.py): `database_url_from_env()` rejects non-PostgreSQL URLs and selects the psycopg driver. `Settings.__post_init__()` also rejects non-PostgreSQL engines unless explicitly constructed with `testing=True`. `Settings.from_env()` does not expose that test flag as a runtime bypass.
- [database.py](../backend/python/tradebot/database.py): normal engine setup uses a bounded connection pool. Test SQLite setup uses StaticPool, disables same-thread checks and enables foreign keys; this is a test arrangement, not an approved multi-process runtime configuration.
- [research.py](../backend/python/tradebot/research.py): PostgreSQL advisory transaction locking guards queue-capacity checks; worker claims use `FOR UPDATE SKIP LOCKED`. SQLite test execution does not establish equivalent concurrent claims.
- [execution.py](../backend/python/tradebot/execution.py): pending orders also rely on row-claim behavior. [alerts.py](../backend/python/tradebot/alerts.py) and [portfolio.py](../backend/python/tradebot/portfolio.py) coordinate persisted delivery/polling work. Replacing the backend requires reviewing all worker coordination, not only research.
- [database.py](../backend/python/tradebot/database.py) declares monetary `Numeric` columns and timezone-aware timestamps. Decimal arithmetic in Python does not by itself guarantee exact SQLite storage; SQLite also drops timezone offsets. A runtime port needs a deliberate precision/round-trip strategy and UTC instant regressions.
- [Alembic env.py](../backend/migrations/env.py) uses validated PostgreSQL environment configuration for normal online migrations. Tests can supply their own SQLite connection; offline DDL checks compile for PostgreSQL. Neither path is evidence of a supported SQLite application deployment.

SQLite permits only one writer at a time. WAL/busy-timeout settings alone would not replace advisory locks, atomic claims or exact financial-value handling. A passing test suite is not permission to bypass the runtime guard or turn on LIVE execution with SQLite.

## If a SQLite demo is requested later

This is future scope, not an installation recipe or an approved implementation:

1. Agree whether the goal is offline research/demo only or a maintained second backend. Keep PostgreSQL as the full-runtime option unless a separate replacement is explicitly approved.
2. Design an explicit non-production mode; do not reuse `testing=True` as a user-facing runtime switch. Block LIVE execution in that mode and define allowed external provider behavior.
3. Define worker/process limits and atomic queue/outbox/lease behavior under SQLite's write locking. Review interrupted-work recovery and dedupe, not just successful sequential runs.
4. Specify exact monetary persistence and UTC timestamp handling, plus migration/backup behavior. Preserve existing PostgreSQL data and frozen revisions; never silently convert or overwrite a database.
5. Add deterministic tests for those invariants and real file-backed SQLite contention/restart scenarios. Retain PostgreSQL-specific integration checks for the full runtime.

No database engine, configuration, dependencies, schemas or records were changed during this documentation refresh.

## Evidence and next action

[test_config.py](../backend/tests/test_config.py) includes `test_sqlite_is_test_only`, which checks that environment startup rejects SQLite. [conftest.py](../backend/tests/conftest.py) explicitly constructs SQLite test settings; [test_migrations.py](../backend/tests/test_migrations.py) covers supplied SQLite connections and PostgreSQL offline DDL.

For the current application, prepare an isolated PostgreSQL instance and follow [operations](operations.md) only after operator review. Do not install software, migrate a database or contact brokers simply to refresh documentation. The latest recorded cleanup verification is in [verification](verification.md); it does not certify PostgreSQL concurrency or real providers.
