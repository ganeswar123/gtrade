# Historical data and research

[Wiki home](README.md) | [Verification](verification.md)

## Data path

[history.py](../backend/python/tradebot/history.py) normalizes broker responses, validates bars and persists datasets with metadata/checksum. Historical data comes from configured Zerodha/Dhan accounts, not an invented or substitute market feed. Missing/irregular intraday bars fail validation. Subscription entitlements, calendar completeness and corporate-action adjustments require independent verification.

[schemas.py](../backend/python/tradebot/schemas.py) defines history requests, strategy specifications and bounded study configuration. A submitted run must match dataset lot size; opening-range duration must align to the dataset interval. Exact-contract options spreads remain rejected without synchronized leg history.

## Simulation and studies

- [strategies.py](../backend/python/tradebot/strategies.py): EMA crossover and opening-range breakout templates for long-only cash equity.
- [backtest.py](../backend/python/tradebot/backtest.py): bar simulation, financial arithmetic, trades, equity and summary statistics.
- [optimization.py](../backend/python/tradebot/optimization.py): bounded EMA grid/random selection and rolling walk-forward evaluation.
- [research.py](../backend/python/tradebot/research.py): immutable request manifests, queue lifecycle, cancellation and report persistence.

Current manifest identifiers are `bar-engine-py-1` and `templates-py-1`. Existing completed Java reports remain readable, but unavailable queued engine versions fail explicitly. Python seeded random search does not promise Java sequence identity.

Study evaluation preserves chronological training, validation and untouched holdout, plus embargo and independent rolling windows. Never rank candidates using holdout performance or automatically deploy a winning study. Slippage/charges are simulation assumptions, not finalized broker account results.

## Durable queue

Submission persists a manifest containing dataset metadata, configuration, engine/strategy version and calendar caveat. The queue rejects submissions once nine jobs are QUEUED/RUNNING; PostgreSQL uses an advisory transaction lock for that check. Lists return at most 100 summaries without full result histories; detail retrieval loads the report.

A separate research worker claims the oldest queued job with row locking/skip-locked, marks it RUNNING and executes outside the claim transaction. Worker cancellation polls persisted state and enforces a five-minute outer budget. Outcomes include COMPLETED, CANCELLED and FAILED. RUNNING jobs with timestamps older than ten minutes become INTERRUPTED rather than silently replaying.

These are source-level mechanics, not evidence of tested PostgreSQL multi-worker concurrency. SQLite tests skip PostgreSQL advisory locking and do not establish atomic multi-worker claims; they are not a supported worker deployment. See [database support](database.md) before proposing a local demo/port. Java/Maven removal did not change those requirements or remove Python regression fixtures.

Do not run CPU simulation in the API, monitoring loop or execution worker, and do not introduce live-order adapters into the research path.

## Required regressions

Use [test_research_engine.py](../backend/tests/test_research_engine.py), [test_research_jobs.py](../backend/tests/test_research_jobs.py) and [test_providers.py](../backend/tests/test_providers.py). Preserve no-lookahead/holdout independence, deterministic fixtures, malformed-bar rejection, cancellation, engine compatibility and UTC instant handling. Never contact real brokers in unit tests or use rolling ATM prices to represent fixed option contracts held through time.
