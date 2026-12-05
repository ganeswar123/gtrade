---
name: tradebot-backend
description: Implement or debug Tradebot Python API, sessions, broker accounts and service contracts with deterministic tests.
---

# Tradebot backend workflow

Use for Python API, authentication, account or service changes. Read `AGENTS.md`, `wiki/backend.md`, `wiki/database.md` and `wiki/verification.md` first. Paths below are relative to the repository root.

The backend is Python-only after approved Java/Maven removal. PostgreSQL remains required for runtime; SQLite is test-only. A database-options discussion or documentation refresh does not authorize a runtime port, removal of guards or changes to frozen migrations.

1. Trace the route in `backend/python/tradebot/routes.py`, validation in `schemas.py`, assembly in `services.py`, and owning service. Inspect callers in `frontend/src/app/app.component.ts`, `models.ts` and `session-client.ts` before changing a wire contract.
2. Read neighboring tests in `backend/tests`. Reproduce bugs with a failing deterministic test; inject settings, an isolated test engine and mocked `BrokerGateway` rather than contacting providers.
3. Keep routes thin and business logic in services. Follow SQLAlchemy Core conventions, Decimal serialization in `serialization.py`, UTC normalization and existing DomainError boundaries. Do not return credentials or raw validation inputs.
4. Preserve owner authentication, CSRF on writes including login, body limits, session expiry and redacted logging. Never enable access logs containing broker callback query tokens.
5. Run from `backend`: `.venv/Scripts/python.exe -m pytest -o addopts= -q` and `.venv/Scripts/ruff.exe check python migrations tests`. For dependency changes also run pip check and pip-audit using that interpreter; do not weaken security controls.
6. Report changed contracts, tests actually run and unverified PostgreSQL/provider behavior. Consult `tradebot-research`, `tradebot-execution-review` or `tradebot-operations` for those domains.

Never use SQLite as a production fallback, migrate a database without operator review, alter frozen migration revisions, run real orders/notifications, or start legacy and Python workers against the same database. Do not change configuration or dependencies unless the request requires it.
