---
name: tradebot-execution-review
description: Review or test Tradebot execution intents, paper fills, risk gates and broker reconciliation without activating trading or placing real orders.
---

# Tradebot execution review workflow

Read `AGENTS.md`, `wiki/execution.md`, `wiki/database.md` and `wiki/verification.md`. Inspect `backend/python/tradebot/execution.py`, `risk.py`, `ledger.py`, execution schemas/routes and `backend/tests/test_execution.py` plus `test_ledger_risk.py`.

The backend is Python-only after Java/Maven cleanup. PostgreSQL is still the runtime database; SQLite tests are not authorization for SQLite execution deployment. Current placement claims do not repeat submission risk/enabled checks and use current account mode. Make that limitation explicit; never infer that a halt cancels queued work or that a database change fixes it.

1. Map configuration, explicit activation, intent submission, worker claim, provider acknowledgement, fill ingestion and reconciliation separately. Do not infer worker-time checks from submission-time checks or a function docstring.
2. Reproduce issues using isolated test settings/database and mocked transport. Include disabled trading, missing budgets, duplicate logical keys, stale reconciliation/quotes, missing funds, pending exposure and loss limits as relevant.
3. Preserve inert defaults. Configuration is not activation. PAPER requires capital and fills at limit price with synthetic IDs and zero charges. LIVE activation requires the exact confirmation phrase and broker authentication; submission checks recent clean reconciliation.
4. Preserve dedupe, Decimal calculations, UTC instants, account-scoped broker fill identity and Unassigned attribution for unknown trades. Never invent fills from an order status alone.
5. Review timeout ambiguity and interrupted PLACING states explicitly. Never retry an uncertain real placement automatically. Halt is not broker cancellation and must not be described as cancelling queued/working orders.
6. From `backend`, run `.venv/Scripts/python.exe -m pytest -o addopts= -q tests/test_execution.py tests/test_ledger_risk.py tests/test_workers.py`, then full suite and Ruff for shared changes.
7. Report submission-versus-placement gate gaps, concurrency/locking assumptions and mocked-versus-real evidence. PostgreSQL and real-provider validation remain separate gates.

This skill does not authorize account activation, real orders, broker changes or notifications. Obtain specific operator approval for any real-world action. Do not present weekday calendars, fetch-time quote timestamps, approximate exposure/P&L or absent stop management as production-grade safeguards.
