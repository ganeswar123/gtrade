# Angular dashboard

[Wiki home](README.md) | [Backend contract](backend.md)

## Layout and state

[main.ts](../frontend/src/main.ts) bootstraps the application. [AppComponent](../frontend/src/app/app.component.ts) is a standalone component using CommonModule, FormsModule, signals and computed state; [its template](../frontend/src/app/app.component.html) supplies the dashboard. Styling is [plain CSS](../frontend/src/styles.css). There is no separate routed application per tab.

Tabs: Overview, Accounts, Positions, Backtesting, Optimization and Alerts. The current UI covers account connection, broker historical downloads, research submissions/reports/comparisons, polling preferences and notification status. It does not provide a complete execution configuration/order-management interface.

## Client layers

| Source | Responsibility |
| --- | --- |
| [api.service.ts](../frontend/src/app/api.service.ts) | Injectable wrapper exposing a session signal |
| [session-client.ts](../frontend/src/app/session-client.ts) | Same-origin fetch, GET/POST choice, CSRF headers, login/logout and 401 clearing |
| [models.ts](../frontend/src/app/models.ts) | Compile-time wire interfaces, not runtime response validation |
| [research-utils.ts](../frontend/src/app/research-utils.ts) | Period parsing and equity chart helpers |
| [frontend tests](../frontend/tests) | Node-run utility and session transport tests |

The session client prefixes `/api`. Passing no body means GET; passing a body means POST. Login is form-encoded rather than JSON. Empty/204 responses are handled without attempting JSON parsing. Secret input fields are cleared around submission and on sign-out; do not add browser-storage credential persistence.

## Refresh lifecycle

After session verification/login the component loads accounts, datasets, jobs, alerts, readiness, portfolios, channels and deliveries concurrently. It then opens EventSource on `/api/dashboard/events`. Changed revisions trigger a coalesced refresh after 250 ms. Errors display Reconnecting; EventSource handles reconnect. Logout and destruction close the stream and clear scheduled refreshes.

Reports are loaded explicitly by job ID; list responses omit full result histories. Position totals remain unknown when snapshots are stale or P&L is missing. Browser notifications require permission and an open dashboard; existing alerts are not all replayed on initialization.

## Known contract drift

`models.ts` declares `Readiness` as a single `{enabled, mode, reason}` object, and AppComponent requests that type. Current `ExecutionService.readiness()` returns an array of per-account readiness records instead. TypeScript does not validate JSON at runtime. This documentation change records the mismatch; it does not fix the model/template or claim browser verification.

## Latest recorded verification and database boundary

The cleanup run passed seven Node utility/session tests. Its production build failed because `frontend/node_modules` was absent and `ng` was unavailable; the user declined dependency installation. This documentation refresh does not claim a new build or browser end-to-end verification. Check availability and obtain approval before installing dependencies to unblock it.

The UI talks only to the Python API; it has no direct database connection. Java removal did not change the UI contract or enable SQLite. See [database support](database.md) for the runtime requirement and [verification](verification.md) for remaining contract gaps.

## Development

From `frontend`, run `npm start` for the existing loopback development server and proxy. Proxy configuration is [proxy.json](../frontend/proxy.json). Run `npm run test:ci` and `npm run build` to verify changes. Existing tests are not a DOM or browser end-to-end suite; separately verify callback navigation, secure cookies, SSE reconnect, expired sessions and stale snapshot presentation in a real browser.
