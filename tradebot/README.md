# Tradebot

A trading research and account-monitoring application for Zerodha and Dhan, with a Python/FastAPI backend, Angular dashboard and PostgreSQL database.

> **Current milestone: research and read-only monitoring. This is not a completed live-trading system. Live order placement is unimplemented and locked.**

## Application wiki and skills

See the [application wiki](wiki/README.md) for architecture, backend/API, frontend, research, execution, operations and verification guides. It also indexes five shared skills with canonical workflows under `.devin/skills/` and Claude Code entry points under `.claude/skills/`. Claude Code loads shared project guidance through [CLAUDE.md](CLAUDE.md); see the [Claude Code setup guide](wiki/README.md#claude-code-setup).

The [source-review findings](wiki/verification.md) identify stale execution descriptions in this README and known contract/operational gaps. Consult those findings before relying on the execution statements below.

## Current capabilities

- Owner login, database-backed sessions, CSRF protection and encrypted broker secrets/access tokens.
- Zerodha and Dhan authentication adapters and broker-only historical equity datasets.
- Long-only, cash-funded equity backtests for EMA crossover and opening-range breakout.
- Bounded EMA parameter optimization, chronological holdout testing and rolling walk-forward evaluation.
- Saved research jobs, trade reports, equity curves, drawdown and run comparisons.
- Opt-in account position monitoring through REST polling, targeting five seconds, with stale-data indicators.
- Dashboard updates through server-sent events (SSE).
- In-app alerts and an optional persistent Telegram/email delivery queue.
- Tested FIFO ledger and risk-policy components; these are not yet a complete live execution pipeline.

Real broker authentication, external notification delivery and PostgreSQL runtime behavior still require integration verification. Broker position P&L is not the same as cumulative strategy P&L, and polling is not tick streaming. Imported positions remain **Unassigned** until verified order/fill attribution exists.

## Technology and layout

| Component | Technology |
| --- | --- |
| API and research | Python 3.12–3.14, FastAPI, SQLAlchemy, Pydantic |
| Dashboard | Angular 20, TypeScript, standalone components and signals |
| Database | PostgreSQL; Alembic migrations |
| Background processes | Separate Python research, monitoring, alert and execution workers |

```text
backend/
  python/tradebot/        Python application and worker modules
  tests/                 Python unit and integration fixtures
  migrations/            Frozen Alembic revisions
  pyproject.toml         Package configuration and CLI entry points
  requirements.lock      Pinned runtime dependencies
  requirements-dev.lock  Pinned test and audit dependencies
frontend/
  src/                   Angular dashboard
  tests/                 Frontend utility and session-client tests
deploy/
  compose.yaml           Optional PostgreSQL container template
.env.example             Environment variable reference; no actual secrets
AGENTS.md                Detailed project conventions and verification notes
```

## Prerequisites

- Python in the supported range; local verification used Python 3.13.7.
- Node.js 22 and npm; local verification used Node 22.23.5 and npm 11.3.0.
- A local PostgreSQL server. PostgreSQL 16 matches the existing database container configuration.
- Broker API access and appropriate historical-data subscriptions for real provider checks.

Use current security maintenance patches within supported versions. The backend is Python-only; unused Java/Spring Boot sources, tests, Maven build and generated artifacts were removed with explicit approval. Java and Maven are not required. Python legacy data-format compatibility and Alembic adoption safeguards remain.

The commands below use **Windows PowerShell**. Start in the repository root. On Linux, replace `.venv/Scripts/python.exe` with `.venv/bin/python` and use the corresponding shell commands for changing directories and setting environment variables.

## 1. Install and prepare local PostgreSQL

The selected development setup is local PostgreSQL, not Docker. No PostgreSQL service, command-line tools on PATH or listener on port 5432 was found during the last local check.

1. Use the [official PostgreSQL Windows installer](https://www.postgresql.org/download/windows/).
2. Install PostgreSQL Server and Command Line Tools. pgAdmin is optional; Stack Builder is not required for this application.
3. Keep the default port, `5432`, unless you also adjust the application configuration.
4. Set the administrator password privately and start the PostgreSQL service.
5. Create a separate test database rather than using production data.

For a **fresh local server**, open SQL Shell (psql), connect as the administrator, and create an isolated application role and database:

```text
CREATE ROLE tradebot_test LOGIN;
\password tradebot_test
CREATE DATABASE tradebot_test OWNER tradebot_test;
\q
```

The `\password` command prompts privately; do not put passwords in SQL examples, shell history or chat. If these names already exist, inspect the existing objects or choose different test names. Do not drop existing databases or roles to make these commands succeed.

PostgreSQL execution has not yet been verified in this development environment. The setup below must first be exercised against an isolated database.

## 2. Install the Python backend

From the repository root:

```powershell
Set-Location backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install pip==26.3
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.lock -e ".[test,audit]"
```

For runtime-only dependencies, use `requirements.lock` and `-e .` without the test/audit extras. This setup assumes a source checkout containing the Alembic configuration and revisions.

## 3. Configure the environment

Use [`.env.example`](.env.example) as a reference. **The application does not automatically load `.env` files.** Configure environment variables privately in the shell or IDE for the API, migration command and each worker process.

| Variable | Local setup or requirement |
| --- | --- |
| `DB_URL` | `postgresql://localhost:5432/tradebot_test` for the isolated database above; the existing `jdbc:postgresql://...` format is also accepted |
| `DB_USER` | `tradebot_test` for the role above |
| `DB_PASSWORD` | The application role's password, configured locally |
| `APP_USER` | Owner login name; defaults to `owner` |
| `APP_PASSWORD_HASH` | A `{bcrypt}`-prefixed BCrypt hash of your chosen owner password |
| `BROKER_ENCRYPTION_KEY` | Base64 encoding of exactly 32 cryptographically random bytes |
| `SERVER_ADDRESS` | Defaults to `127.0.0.1` |
| `COOKIE_SECURE` | Defaults to `true`; explicitly use `false` only for trusted local HTTP development |
| `TELEGRAM_ENABLED` | Defaults to `false` |
| `EMAIL_ENABLED` | Defaults to `false` |

Create the owner hash and encryption key using an approved local credential tool. Use a strong BCrypt work factor, never reuse unit-test keys, and keep the encryption key stable: replacing it prevents decryption of existing broker credentials. Back up the key separately from the database.

Never commit passwords, broker tokens, API secrets or encryption keys. Use HTTPS and secure cookies for deployment. SQLite is reserved for explicitly constructed test fixtures and is not a production fallback.

## 4. Apply database migrations

From `backend`, with the environment configured, apply migrations to the **fresh test database**:

```powershell
.\.venv\Scripts\python.exe -m alembic upgrade head
```

The API does not migrate the database automatically.

### Existing Java databases

Before adopting an existing database, stop the Java service and all workers, take a backup, and review the schema. Legacy tables are refused by default. Only after explicit operator review, use:

```powershell
.\.venv\Scripts\python.exe -m alembic -x adopt_legacy=true upgrade head
```

The migration validates the preserved schema instead of recreating financial records. Automatic downgrades deliberately refuse destructive changes. Do not bypass these safeguards or run Java and Python workers against the same database concurrently.

## 5. Start the API and workers

From `backend`, start the API:

```powershell
.\.venv\Scripts\python.exe -m tradebot.app
```

The API listens on `127.0.0.1:8080` by default. It does not automatically start any workers.

Run the required workers in **separate terminals**, each in `backend` with the same configured environment:

| Role | Command | Purpose |
| --- | --- | --- |
| Research | `.\.venv\Scripts\python.exe -m tradebot.worker research` | Execute queued backtests and optimization jobs |
| Monitor | `.\.venv\Scripts\python.exe -m tradebot.worker monitor` | Poll accounts explicitly enabled for monitoring |
| Alerts | `.\.venv\Scripts\python.exe -m tradebot.worker alerts` | Deliver notifications through explicitly enabled providers |

Workers accept `--once` for a controlled cycle. There is no live-order worker. Keep research CPU work separate from API and monitoring processes.

## 6. Start the dashboard

In another terminal, from the repository root:

```powershell
Set-Location frontend
npm ci
npm start
```

Open the local address printed by the Angular development server. The existing development proxy forwards API and Swagger requests to `127.0.0.1:8080`.

Sign in with `APP_USER` and the original password corresponding to `APP_PASSWORD_HASH`, not the hash itself. Web sessions currently expire after thirty minutes.

Owner-protected API documentation is available at `/swagger-ui.html`; the OpenAPI document is at `/v3/api-docs`. The Swagger UI loads pinned CDN assets, so that optional documentation UI needs network access to the CDN.

## Broker connections and notifications

- Configure broker accounts through the authenticated dashboard. Do not place broker credentials in research manifests or source files.
- Register your externally reachable `/api/accounts/zerodha-callback` URL with Kite Connect. A loopback address is not an externally reachable deployment callback.
- Zerodha callback state is session-bound, short-lived and single-use. The application conservatively expires Zerodha sessions at the next 06:00 Asia/Kolkata reset.
- The provided API entry point disables access logging to avoid logging callback request tokens. If invoking uvicorn directly, use `--no-access-log`; configure reverse-proxy logs to omit sensitive query strings too.
- Telegram delivery requires `TELEGRAM_ENABLED=true`, `TELEGRAM_TOKEN` and `TELEGRAM_CHAT_ID` configured privately.
- Email delivery requires `EMAIL_ENABLED=true` and the `SMTP_*`, `EMAIL_FROM` and `EMAIL_TO` settings listed in `.env.example`. SMTP uses certificate-verified STARTTLS before authentication.
- Notification delivery also requires the alerts worker. Retries are bounded to five attempts; timeouts can cause duplicate notifications, so external delivery is not exactly-once.

No real broker authentication, external notification delivery or order placement has been verified locally.

## Verification commands

From `backend`:

```powershell
.\.venv\Scripts\python.exe -m pytest -o addopts= -q
.\.venv\Scripts\ruff.exe check python migrations tests
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m pip_audit
```

From `frontend`:

```powershell
npm run test:ci
npm run build
npm audit --omit=dev
```

### Last recorded verification

- Java cleanup verification: 74 Python tests passed, including loopback HTTP/session/CSRF/SSE checks; Ruff and dependency consistency checks passed.
- Database tests exercised isolated SQLite migrations and PostgreSQL offline DDL compilation, **not** PostgreSQL transaction or locking behavior.
- Seven frontend tests passed. The current production build was attempted but blocked because frontend dependencies are not installed (`ng` unavailable); the user declined installation. A previous build passed, but that does not verify the current checkout. These tests are not a browser end-to-end suite.
- Python dependency auditing and Angular production auditing reported no known vulnerabilities. The private editable Python project itself cannot be audited through PyPI. The last full frontend audit reported 16 moderate development-tool findings; do not force major upgrades or weaken security controls to hide them.
- The Python suite emits a non-failing Starlette/HTTPX test-client deprecation warning.
- Unused Java sources/tests/resources, `backend/pom.xml` and generated Maven output were removed with explicit user approval. Python compatibility tests and Alembic migrations were preserved; there is no Maven build in this checkout.

These results describe the last local checks, not a production-readiness certification.

## Important limitations and pending work

- Order intents now exist with durable dedupe and risk gates, but trading is inert by default: submissions return HTTP 409 until an account is configured with numerical limits and explicitly activated. PAPER mode simulates fills at limit price. LIVE mode requires the exact confirmation phrase, a valid broker session and clean recent reconciliation — and has only been exercised against mocked provider responses, never a real broker.
- Exact-contract F&O history, options spreads and multi-leg backtesting remain unavailable. Rolling ATM option prices must not substitute for fixed contracts held over time.
- Instrument metadata automation, streaming feeds and resumable historical downloads remain pending. Historical-data completeness and corporate-action adjustments are not automatically guaranteed.
- Durable order management, strategy deployment, persisted fills, risk integration and reconciliation remain pending.
- Tick-level strategy/account cumulative P&L and configurable risk/P&L-threshold alert rules remain pending.
- Backtests use estimated charges/slippage and must not be presented as live account results or automatically promoted to live trading.
- Broker position values exclude separate holdings and finalized fees. Snapshot fetch time is not exchange quote time.
- Python research uses `bar-engine-py-1`; completed Java reports remain readable, but unavailable engine versions are not silently replayed. Python random-search seeds do not claim Java sequence parity.
- PostgreSQL runtime, broker entitlements/authentication, static IP setup, provider delivery and browser end-to-end verification are still required before production cutover.

See [AGENTS.md](AGENTS.md) for detailed development conventions, migration boundaries and operational notes. The backend is Python-only after approved legacy-source cleanup; production verification gates remain outstanding. Historical database adoption still requires backup and explicit operator review.
