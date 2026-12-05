---
name: tradebot-research
description: Extend or debug historical datasets, bar backtests, EMA optimization and walk-forward research without leakage or live execution.
---

# Tradebot research workflow

Read `AGENTS.md`, `wiki/research.md`, `wiki/database.md` and `wiki/verification.md`. Start with `backend/python/tradebot/history.py`, `research.py`, `backtest.py`, `strategies.py`, `optimization.py` and their request models in `schemas.py`.

This is the Python-only backend; keep Python regression fixtures and legacy report compatibility even though Java/Maven sources were removed. PostgreSQL advisory locks and row claims underpin the runtime queue. SQLite fixtures do not prove multi-worker safety and are not a supported research-worker deployment.

1. Identify whether the issue concerns broker normalization, immutable dataset metadata, queue lifecycle, simulation arithmetic or study selection. Inspect `backend/tests/test_research_engine.py`, `test_research_jobs.py` and `test_providers.py` for established fixtures.
2. Add a deterministic failing regression before a non-trivial fix. Test chronology, cancellations, time budgets, non-UTC timestamps and invalid/missing bars as appropriate. Mock all provider transport.
3. Preserve Decimal financial arithmetic, checksummed datasets, lot-size alignment and manifest versions (`bar-engine-py-1`, `templates-py-1`). Unavailable saved engine versions must fail rather than silently replay. Never claim Python random seeds reproduce Java sequences.
4. Keep chronological train/validation/untouched holdout and embargo independence. Rank on the intended selection data, never holdout; preserve rolling walk-forward isolation. Add leakage regressions when changing selection.
5. Do not synthesize tradable missing bars, silently substitute data providers, use rolling ATM series for fixed option contracts or unlock exact-leg F&O without required history. Strategies currently cover long-only cash equity EMA crossover and opening-range breakout.
6. Keep CPU work in the research worker, not the API or monitoring loop. Do not import a live-order adapter into research or automatically promote a study to trading.
7. From `backend`, run `.venv/Scripts/python.exe -m pytest -o addopts= -q tests/test_research_engine.py tests/test_research_jobs.py tests/test_providers.py`, followed by the full Python suite and Ruff for shared changes.

Summarize assumptions, versions, tested invariants and remaining data/calendar/corporate-action limitations. Simulated performance is never live account P&L.
