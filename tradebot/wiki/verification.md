# Verification, evidence and known gaps

[Wiki home](README.md)

## Refresh baseline (2026-12-05)

Skills and wiki now describe the Python-only backend and unchanged [PostgreSQL runtime requirement](database.md). SQLite remains test-only; a possible local demo was discussed, not approved or implemented. Source review rechecked configuration guards, engine setup, migration entry points and queue/placement behavior.

The 74 backend / seven frontend passing counts below belong to the earlier cleanup verification, not a fresh full-suite run for every documentation edit. Keep the missing-dependency frontend build blocker and real PostgreSQL/provider/browser gates visible. Claude entry points continue to load canonical `.devin/skills/` workflows; no duplicated procedures or new tool permissions are introduced.

Refresh validation: `pytest -o addopts= -q tests/test_config.py tests/test_migrations.py` passed all nine tests, including the SQLite environment rejection and isolated migration cases; the existing non-failing Starlette warning remains. Static checks validated nine wiki pages, 133 relative links and five canonical/Claude skill metadata pairs. Devin discovery found all five workflows. `git diff --check` passed; application source, tests, migrations, deployment configuration and dependency manifests were not changed. No full suite, frontend build, real PostgreSQL migration or provider action was run for this refresh.

## Automated checks

From `backend` (Windows PowerShell):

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

Audits may contact external advisory services. These are documented commands, not claims that audits/builds ran during wiki creation. Existing recorded results in [AGENTS.md](../AGENTS.md) are historical; rerun checks for current counts. Do not suppress the documented Starlette/HTTPX warning, reduce coverage or weaken dependency policies.

## Test map

| Tests | Scope |
| --- | --- |
| [test_api_security.py](../backend/tests/test_api_security.py), [test_http_server.py](../backend/tests/test_http_server.py) | Authentication, CSRF, credential protection and loopback HTTP/session/SSE behavior |
| [test_config.py](../backend/tests/test_config.py) | Configuration validation |
| [test_research_engine.py](../backend/tests/test_research_engine.py), [test_research_jobs.py](../backend/tests/test_research_jobs.py) | Simulation/study independence and durable job lifecycle |
| [test_providers.py](../backend/tests/test_providers.py) | Broker/provider fixture behavior and notification handling |
| [test_ledger_risk.py](../backend/tests/test_ledger_risk.py), [test_execution.py](../backend/tests/test_execution.py) | FIFO/risk components, execution intents and mocked broker behavior |
| [test_migrations.py](../backend/tests/test_migrations.py) | Isolated SQLite migrations and PostgreSQL offline DDL compilation |
| [test_workers.py](../backend/tests/test_workers.py) | Separate role dispatch and worker failures |
| [frontend/tests](../frontend/tests) | Node utility/session-client tests, not browser DOM/end-to-end tests |

Unit tests must never place orders, authenticate against real brokers or send external notifications. Use existing fixtures and injected transports; no external network dependencies in deterministic tests.

## Source-review findings to resolve separately

1. **README execution contradictions:** its opening warning says placement is unimplemented; process instructions omit execution and state no live-order worker; later limitations acknowledge execution intents while still listing persisted fills/risk/reconciliation as wholly pending. Current routes, execution service, schema revision 0003 and worker choices show these features exist, with substantial limitations. Some Python module docstrings are stale too.
2. **Frontend readiness mismatch:** [models.ts](../frontend/src/app/models.ts) expects one `{enabled, mode, reason}` object; [ExecutionService.readiness](../backend/python/tradebot/execution.py) returns per-account records in an array. Existing utility tests do not establish that dashboard rendering handles this.
3. **Placement-time gates:** current pending-order placement does not repeat submission risk/activation checks. Halting new submissions does not guarantee pending orders will not place. Current mode is read at placement rather than an immutable per-order mode. See [execution details](execution.md).
4. **Limited reconciliation:** `reconcile()` imports trades/counts local working orders and reports unknown trades; it does not itself fetch/compare broker orders despite its docstring. Clean status is narrower than comprehensive account reconciliation.
5. **Risk approximations:** live risk valuation uses fetched LTP, fetch time stands in for quote time, lot size is 1, weekdays stand in for an exchange calendar, and exposure/daily P&L are estimates from recorded fills. These must not be advertised as complete production controls.

These findings are recorded from source review, not newly reproduced runtime bugs. Application behavior was intentionally not changed as part of creating skills/wiki.

## Remaining integration gates

- Real PostgreSQL migration execution, transaction isolation, row/advisory locking and concurrent worker behavior.
- Real broker authentication, entitlements, callbacks, static IP configuration, acknowledgements, fills and reconciliation.
- Browser sessions/cookies, callback navigation, SSE reconnect, stale UI and readiness rendering.
- Actual Telegram/email delivery with explicitly approved provider configuration.
- Instrument/holiday/corporate-action metadata, strategy deployment, order cancellation, stop/target management and cumulative account/strategy P&L.

## Approved Java cleanup verification (2026-12-05)

The unused Java sources/tests/resources, Maven project and generated Maven output were removed with explicit user approval. The Python package, startup scripts, tests and Alembic revisions have no dependency on those files. Existing Python regression tests and legacy schema/ciphertext/report compatibility remain intact.

- Before and after cleanup: 74 Python tests passed; seven frontend tests passed; Ruff and pip check passed. The non-failing Starlette/HTTPX deprecation warning remains visible.
- After cleanup: the three approved legacy paths are absent, all wiki/Claude-wrapper/HTML local links resolve, and `git diff --check` passes.
- Frontend production build was attempted but failed because `frontend/node_modules` is absent and `ng` is unavailable. The user declined dependency installation, so this gate remains unverified rather than silently waived.
- PostgreSQL runtime, real providers and application browser end-to-end gates remain outstanding. No real migrations, orders or notifications were run.
- Java/Maven are no longer needed to develop or start the backend. Do not run an older externally retained service concurrently against the Python database.
