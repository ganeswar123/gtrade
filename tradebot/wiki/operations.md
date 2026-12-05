# Local operations and troubleshooting

[Wiki home](README.md) | [Verification](verification.md) | [Readable HTML startup guide](startup.html)

For a step-by-step Windows PowerShell walkthrough, open [startup.html](startup.html) directly in a browser. It works offline, includes local setup, environment requirements, API/frontend commands and optional workers, and does not execute commands or load external assets.

Commands below use Windows PowerShell and assume existing dependencies. See [root setup instructions](../README.md) for installation, but consult [known stale statements](verification.md) before relying on execution descriptions. No commands on this page were run against a real database during wiki creation.

## Current runtime and verification status

The backend is Python-only after approved Java/Maven cleanup. PostgreSQL remains required; see [database support and local options](database.md). No SQLite application/demo mode or database replacement has been approved or implemented.

Latest recorded cleanup verification passed 74 Python tests, seven frontend tests, Ruff and pip check. The frontend production build was blocked by absent dependencies/`ng`; the user declined installation. Do not silently run `npm ci` to resolve that blocker. The commands below are operator guidance, not evidence that PostgreSQL or providers were exercised during this refresh.

## Prerequisites and secrets

Use supported Python 3.12–3.14, Node 22 and local PostgreSQL (selected by the user). The [Compose file](../deploy/compose.yaml) is an optional database-only template, not an application deployment. PostgreSQL was unavailable at the last recorded environment check; verify the current machine before assuming that remains true.

[.env.example](../.env.example) is a variable-name reference, not an automatically loaded dotenv file. Configure each process privately with `DB_PASSWORD`, `{bcrypt}`-prefixed `APP_PASSWORD_HASH`, and `BROKER_ENCRYPTION_KEY` (base64 of exactly 32 random bytes), plus database location/user as needed. Never print environment values or reuse test secrets. Back up the stable encryption key separately from the database. Secure cookies default to true; trusted local HTTP requires explicit `COOKIE_SECURE=false`.

## Initial database setup

Use the [HTML PostgreSQL setup walkthrough](startup.html#database-install) or the [database setup checklist](database.md#initial-postgresql-setup-on-windows) to install the Windows server/tools, check its service and port, create an isolated non-superuser role/database using a private password prompt, and verify the application connection. The example role/database is `tradebot_test`; inspect existing names rather than dropping or overwriting them. SQL Shell/psql commands and PowerShell commands are labelled separately.

After setup, configure each backend process privately and review the migration target below. These instructions do not authorize an actual installation, credential change or database migration as part of editing documentation.

## Migration boundary

API startup does not apply migrations. From `backend`, the fresh-database command is:

```powershell
.\.venv\Scripts\python.exe -m alembic upgrade head
```

Before executing it, confirm the isolated target database and operator approval. Existing Java tables are refused by default; adoption requires a reviewed backup/schema and explicit operator decision before using `-x adopt_legacy=true`. Stop every old/new service and worker first, including any older Java deployment retained outside this checkout. Java source/Maven artifacts were removed from this checkout; that does not replace database adoption review. Do not edit frozen revisions or bypass destructive downgrade refusal.

Revisions: [preserved baseline](../backend/migrations/versions/0001_preserved_baseline.py), [Python sessions](../backend/migrations/versions/0002_python_sessions.py), [execution controls](../backend/migrations/versions/0003_execution_controls.py). Add new revisions for future schema changes.

## Processes

Run from `backend`, one command per terminal, with the same privately configured environment:

```powershell
.\.venv\Scripts\python.exe -m tradebot.app
.\.venv\Scripts\python.exe -m tradebot.worker research
.\.venv\Scripts\python.exe -m tradebot.worker monitor
.\.venv\Scripts\python.exe -m tradebot.worker alerts
.\.venv\Scripts\python.exe -m tradebot.worker execution
```

These are operational commands, not a recommendation to start all roles automatically. Alerts can send externally when enabled; execution can place orders for LIVE-configured accounts. `--once` performs a real cycle, not a dry run, and exits unsuccessfully on a worker error. API defaults to loopback port 8080. Research CPU work must stay separate from other roles.

From `frontend`, `npm start` serves the dashboard through the existing proxy. API documentation is owner-protected at `/swagger-ui.html` and `/v3/api-docs`. The optional Swagger UI requires its pinned CDN assets.

## Deployment boundaries

Use a same-origin HTTPS proxy with secure cookies; trust forwarded headers only from the intended proxy. Disable callback access logging and omit sensitive query strings in proxy logs. Register the deployed `/api/accounts/zerodha-callback` path with Kite Connect. Broker authentication, entitlements, callback reachability and static IP setup need operator/provider checks.

Telegram and email default disabled. External delivery requires explicit private configuration plus the alerts worker. SMTP requires certificate-verified STARTTLS. Delivery attempts are bounded to five and ambiguous timeouts can duplicate sends. Never promise exactly-once delivery or trigger a real notification as a unit-test check.

## Troubleshooting

| Symptom | Safe investigation |
| --- | --- |
| API fails at startup | Check required configuration names and dependency installation without exposing values; verify database availability |
| Health returns 503 | Inspect PostgreSQL service/listener and migration state; never drop/recreate data to repair startup |
| Login/session fails locally | Check browser cookie policy, explicit local HTTP setting, session refresh/CSRF and owner hash format |
| Research stays QUEUED | Confirm research worker and matching engine manifest; do not replay interrupted financial work blindly |
| Positions stale | Check opt-in monitoring, monitor worker, broker expiry and sanitized provider failures |
| Alerts remain pending | Inspect channels/delivery status and worker; do not enable providers just to clear the queue |
| Order rejected | Inspect explicit configuration/activation, risk violations and recent reconciliation; do not weaken limits |
| Placement uncertain | Inspect broker state and persisted intent/order/fill identity; no automatic resubmission |

Never delete the persistent Compose volume, adopt legacy data or perform destructive database operations without specific approval.
