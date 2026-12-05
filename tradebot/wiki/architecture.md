# Architecture and application inventory

[Wiki home](README.md) | [Visual HTML architecture](../architecture-diagram/index.html)

Open the HTML architecture page directly in a browser for a responsive system map, workflows and interactive architecture/sequence/decision diagrams. The HTML/CSS overview works offline; interactive Mermaid diagrams require CDN access. This page remains the source-linked companion.

## Components

| Component | Entry/source | Responsibility |
| --- | --- | --- |
| Angular dashboard | [main.ts](../frontend/src/main.ts), [AppComponent](../frontend/src/app/app.component.ts) | Owner UI, research forms, account positions and alerts |
| FastAPI API | [app.py](../backend/python/tradebot/app.py), [routes.py](../backend/python/tradebot/routes.py) | Session/security boundary and thin transport handlers; port 8080 |
| Research worker | [worker.py](../backend/python/tradebot/worker.py), [research.py](../backend/python/tradebot/research.py) | Claim persisted jobs and run CPU-bound simulation |
| Monitor worker | [portfolio.py](../backend/python/tradebot/portfolio.py) | Opt-in REST polling, stale-aware position snapshots |
| Alerts worker | [alerts.py](../backend/python/tradebot/alerts.py) | Persistent outbox delivery to explicitly configured providers |
| Execution worker | [execution.py](../backend/python/tradebot/execution.py) | Claim pending orders, place/simulate, poll and reconcile |
| PostgreSQL | [database.py](../backend/python/tradebot/database.py), [migrations](../backend/migrations) | Durable application state; SQLite is test-only |
| Optional database container | [compose.yaml](../deploy/compose.yaml) | PostgreSQL 16.15 template; selected local setup uses native PostgreSQL |

Python supports 3.12–3.14. The frontend uses Angular 20 standalone components and signals. Dependency versions are defined in [pyproject.toml](../backend/pyproject.toml), backend lockfiles and [package.json](../frontend/package.json).

## Process and data flow

```text
Owner browser -> Angular same-origin /api client -> FastAPI
                                                -> sessions/accounts/datasets/jobs in PostgreSQL
Browser <- SSE revision notifications <- API dashboard queries
Research worker -> queued manifest + candles -> simulation -> saved report + alert
Monitor worker -> broker REST positions -> snapshot + alert
Alerts worker -> outbox -> Telegram / STARTTLS SMTP (disabled by default)
Execution worker -> pending intent/order -> paper fill OR broker LIMIT order
                 -> order/trade polling -> persisted fills/reconciliation
```

[services.py](../backend/python/tradebot/services.py) explicitly assembles the shared engine, gateway and services. Construction does not start workers or migrate the schema. Each worker is a separate process with its own configured environment and resources. Research has no live order adapter.

## Database choice after Java cleanup

Removing Java/Maven did not remove the PostgreSQL dependency. Normal API/worker startup and online migrations still enforce PostgreSQL. SQLite exists only in explicit test settings/connections; it is not an implemented local demo or replacement database. See [database support](database.md) for local PostgreSQL hosting choices, precision/timezone concerns and the additional design a SQLite port would require.

## Persistence map

The SQLAlchemy Core metadata includes:

- Accounts/data: `broker_account`, `historical_dataset`, `strategy_definition`.
- Research: `research_job` with request manifest, status, cancellation and result.
- Monitoring/notifications: `portfolio_snapshot`, `monitor_lease`, `alert_event`, `alert_delivery`.
- Execution: `execution_intent`, `execution_order`, `execution_fill`, `execution_config`, `execution_recon`.
- Security: `web_session`, `login_guard`.

Broker secrets/tokens are encrypted before persistence. Financial amounts use Decimal/Numeric; JSON serialization avoids converting report Decimals through floats. Normalize aware timestamps to UTC and test non-UTC instants because SQLite drops offsets.

## Boundaries

SSE is revision invalidation, not exchange tick streaming. Position P&L is not cumulative strategy P&L. Research does not deploy strategies to execution. LIVE adapters exist, but actual broker placement and PostgreSQL concurrency are unverified integration gates. The unused Java sources and Maven artifacts were removed with approval; legacy data compatibility remains. Never run an older externally retained service against the active Python database.
