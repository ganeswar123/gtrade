---
name: tradebot-frontend
description: Change or debug the Tradebot Angular dashboard, session client, research forms and SSE refresh lifecycle.
---

# Tradebot frontend workflow

Read `AGENTS.md`, `wiki/frontend.md`, `wiki/verification.md` and the relevant backend route before editing. The backend is Python/FastAPI; Java/Maven have been removed. The frontend never connects directly to PostgreSQL or SQLite.

Latest recorded cleanup checks passed seven frontend tests, but the production build was blocked by missing `frontend/node_modules`/`ng`. The user declined installation then; do not install dependencies or present an old build result as current verification without renewed approval. Recheck availability rather than assuming the environment is unchanged.

1. Trace `frontend/src/main.ts`, `src/app/app.component.ts`, its HTML template, `models.ts`, `api.service.ts` and `session-client.ts`. The current dashboard uses standalone Angular 20, zoneless signals, FormsModule and plain CSS, not a router-based feature tree.
2. Check actual response shapes in `backend/python/tradebot/routes.py` and the owning service. TypeScript interfaces alone do not validate runtime JSON. In particular, inspect the documented readiness mismatch before using that model.
3. Reproduce changes with deterministic tests in `frontend/tests`, following the existing Node test runner and injected fetch pattern. Do not introduce a test framework or claim these tests exercise a browser DOM.
4. Preserve same-origin credentials, server-issued CSRF, form-encoded login and 401 session clearing. Never store broker secrets in browser storage or render raw provider errors. Keep credential fields cleared after submission.
5. Preserve EventSource shutdown on logout/destruction and revision-driven refresh coalescing. SSE is dashboard invalidation, not tick streaming. Keep stale/unknown P&L distinguishable from zero and imported positions Unassigned.
6. From `frontend`, run `npm run test:ci` and `npm run build`. If dependency scope changes, run `npm audit --omit=dev`; never force upgrades or weaken audit controls.
7. Report browser scenarios still requiring manual verification, especially cookies, callback navigation, SSE reconnect and expired sessions. Do not expose live execution controls merely because backend endpoints exist.
