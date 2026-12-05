---
name: tradebot-operations
description: Diagnose Tradebot local setup, worker roles, migration readiness and verification while preserving secrets and financial data.
---

# Tradebot operations workflow

Read `AGENTS.md`, `wiki/operations.md`, `wiki/database.md` and `wiki/verification.md`. Inspect current `backend/pyproject.toml`, migration revisions, `worker.py`, `config.py` and `frontend/package.json` rather than assuming old README statements are current.

Latest recorded Java-cleanup checks passed 74 Python tests, seven frontend tests, Ruff and pip check. The frontend build was blocked by missing dependencies, and the user declined installation. Treat these as historical results, not checks performed by invoking this skill; keep the build and PostgreSQL/provider gates visible.

1. Establish the requested environment and whether commands are read-only, isolated tests or real runtime operations. Do not dump environment values, credentials, database URLs with passwords or callback query strings.
2. Local PostgreSQL remains the selected runtime path; Java removal did not change database requirements. Verify availability without installing system software or changing services unasked. SQLite fixtures and offline PostgreSQL DDL do not validate PostgreSQL locking or runtime migrations. Never suggest changing only DB_URL, setting testing=True or removing configuration guards as a supported SQLite runtime. A demo mode needs separately approved concurrency, monetary precision, UTC and LIVE-disable design.
3. Use the existing `backend/.venv`; commands in the wiki use Windows PowerShell. The app does not load dotenv automatically. Each API/worker process needs privately exported configuration. Keep encryption keys stable and secure cookies enabled except explicitly trusted local HTTP.
4. Before any real migration, obtain operator review of the target and backup. Stop all affected old/new services and workers before adoption, including older deployments outside this Python-only checkout. Never alter frozen revisions, bypass legacy-adoption checks, perform destructive downgrades or delete the Compose volume.
5. API startup is `python -m tradebot.app`; workers are separate `python -m tradebot.worker research|monitor|alerts|execution` invocations using the virtualenv interpreter, one role per process. Do not start execution or alerts casually: they can cause external effects with configured accounts/providers. `--once` is not a dry run.
6. Choose verification from `wiki/verification.md`; run only network-free tests unless separately authorized. Dependency audits may contact advisory services. Do not install/update dependencies or change security configuration to make checks pass without approval.
7. Report exact commands/results, blockers and unperformed integration gates. The backend is Python-only; Java sources and Maven artifacts were removed with approval. Preserve legacy data compatibility and never run an older externally retained service against the active Python database.

For wiki maintenance, verify facts against current source, use relative links and separate observed behavior from assumptions and historical verification. Do not record secret values or turn previous test counts into current claims.
