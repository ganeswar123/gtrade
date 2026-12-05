# Execution, ledger and risk

[Wiki home](README.md) | [Verification and gaps](verification.md)

**Execution code exists but is inert by default and has only mocked-provider verification. It is not a production-readiness certification. This page does not authorize activation or real orders.**

Sources: [execution.py](../backend/python/tradebot/execution.py), [risk.py](../backend/python/tradebot/risk.py), [ledger.py](../backend/python/tradebot/ledger.py), [request models](../backend/python/tradebot/schemas.py), [execution tests](../backend/tests/test_execution.py).

## Configuration and submission

1. Numerical limits must be configured per account: quantity, order value, exposure, daily loss and quote age. Configuration alone does not activate trading; new configurations default to disabled PAPER.
2. PAPER activation requires paper capital. LIVE activation requires an authenticated account and exact operator confirmation phrase `ENABLE LIVE TRADING`.
3. Submission rejects disabled accounts with HTTP 409. LIVE submission also checks clean reconciliation newer than 24 hours; this check is in submission risk evaluation, not activation itself.
4. Risk evaluation checks authentication, reconciliation, quantity/lot, quote availability/freshness, funds, pending exposure, exposure, daily loss and the cash-equity entry window. Intent and order records are then persisted with logical-key dedupe.

Current quote age uses LTP fetch time, not exchange timestamp. Lot size is fixed to 1; trading-day verification is weekday-only. Exposure and daily P&L are estimates from recorded fills, not a fully reconciled mark-to-market account valuation. Risk value currently uses fetched LTP in LIVE and request limit price in PAPER; inspect this distinction when reviewing price/value limits.

## Database and verification boundary

The execution worker belongs to the Python backend, not the removed Java implementation. Its runtime still requires PostgreSQL; SQLite fixtures exercise service logic and migrations but do not validate concurrent order claims or production financial persistence. [Database support](database.md) documents why a connection-string change is insufficient. No SQLite runtime or LIVE activation is authorized by this wiki refresh.

## Worker lifecycle

The `execution` role calls placement/polling followed by due reconciliation. Pending execution orders are claimed with row locking and marked PLACING. PAPER records a `sim-*` fill at request limit price with zero charges, marks order SIMULATED and intent FILLED. LIVE submits a broker DAY/LIMIT order and records WORKING after acknowledgement. Broker polling maps final statuses and ingests trades; broker fill identity deduplicates persisted fills per account. Unknown trades are stored without strategy attribution and reported as Unassigned.

A handled placement DomainError marks the order/intent FAILED and does not automatically retry. Timeout ambiguity still means a broker might have received the order; reconcile before assuming non-execution. A process interruption can leave PLACING records requiring operator investigation; do not replay them blindly.

Reconciliation currently imports broker trades, counts locally WORKING orders and records whether unknown trades were found. Despite its docstring, it does not itself compare a fetched broker order list. Treat it as limited evidence, not exhaustive broker/account reconciliation.

## Important placement-time boundary

Risk evaluation occurs at submission. `_place_pending` does not re-run `_risk_check` or verify `trading_enabled` after claiming an already queued order; it uses current account mode to choose placement behavior. Accordingly, `halt` disables new submissions but must not be treated as cancelling queued placements or working broker orders. Do not assume activation/halt or mode changes retroactively protect queued work. This is a source-review gap, not a fix included in documentation.

## Not yet complete

No strategy-to-live deployment, broker cancellation API, stop/target order management, full instrument/calendar metadata, tick streaming or complete cumulative account/strategy P&L is provided. Research never places orders. Broker position monitoring and the pure FIFO ledger must not be represented as a complete reconciled live trading system. PostgreSQL locking, real acknowledgements, partial fills, failure recovery and provider semantics require integration validation before production use.
