# Backend, API and security

[Wiki home](README.md) | [Architecture](architecture.md)

## Runtime baseline

The backend is Python-only; no Java or Maven runtime/build is required after approved cleanup. [PostgreSQL is still required](database.md) by environment configuration. SQLite is only available through explicitly constructed test settings/connections, not a supported local application toggle. Preserve legacy ciphertext/report compatibility and frozen migration/adoption checks even though Java sources are gone.

## Source map

- [app.py](../backend/python/tradebot/app.py): factory, lifespan cleanup, security middleware, sanitized exception boundaries and protected Swagger UI.
- [routes.py](../backend/python/tradebot/routes.py): HTTP adapters and SSE stream.
- [services.py](../backend/python/tradebot/services.py): injectable dependency assembly.
- [schemas.py](../backend/python/tradebot/schemas.py): validated input models and established wire aliases.
- [security.py](../backend/python/tradebot/security.py): encrypted credentials, database-backed sessions, login protections and CSRF.
- [accounts.py](../backend/python/tradebot/accounts.py), [brokers.py](../backend/python/tradebot/brokers.py): safe account views, broker authentication and HTTP gateway.
- [serialization.py](../backend/python/tradebot/serialization.py): Decimal JSON and UTC helpers.

## Route groups

All paths below are relative application paths. Consult the protected OpenAPI schema for current field-level requirements; do not copy credentials into examples.

| Group | Routes / purpose |
| --- | --- |
| Health | `GET /actuator/health`: database connectivity; 503 when unavailable |
| Session | `GET /api/session`, `POST /api/login`, `POST /api/logout` |
| Accounts | `GET/POST /api/accounts`; account-specific POST `keys`, `dhan-token`, `zerodha-login`; GET `/api/accounts/zerodha-callback` |
| History | `GET /api/datasets`, `POST /api/datasets/download` |
| Research | `GET /api/research`, GET detail, POST `backtests`, `optimizations`, `walkforwards`, or `{identifier}/cancel` |
| Monitoring | `GET /api/portfolio`; account-specific POST `monitoring` and `refresh` |
| Alerts | GET `/api/alerts`, `/api/alerts/channels`, `/api/alerts/deliveries` |
| Execution | GET readiness/config/intents/fills; POST config/activate/halt/orders under `/api/execution` |
| Dashboard | `GET /api/dashboard/events`: event-stream revision invalidation |
| API docs | `/swagger-ui.html`, `/v3/api-docs`: owner-protected |

## Authentication lifecycle

1. Fetch `/api/session` to establish a session and obtain its CSRF token.
2. Send form-encoded username/password to `/api/login` with `X-XSRF-TOKEN` and same-origin cookies.
3. Fetch the session again after login. Writes require CSRF; all routes except health/session/login require owner authentication, including broker callback and docs.
4. The current web session lifetime is fixed at thirty minutes. The SSE handler reloads authentication while streaming; it emits revisions every three seconds for up to sixty seconds per connection, relying on EventSource reconnect.

Session cookies default to Secure. Use `COOKIE_SECURE=false` only for explicitly trusted local HTTP. Broker OAuth state is session-bound, short-lived and single-use; SameSite=Lax supports top-level callback navigation. Zerodha credentials conservatively expire at the next 06:00 Asia/Kolkata reset.

## Error and logging contract

DomainError maps to its declared status and a detail message. Request validation returns a sanitized 400 with field locations, not rejected values. Unexpected exceptions return sanitized 500 responses and log exception types. Middleware enforces request limits and no-store/security headers. The supplied API entry point disables access logs so callback tokens do not enter logs; preserve this at proxies and when invoking uvicorn directly.

Swagger's optional UI uses pinned CDN assets; core dashboard assets do not rely on that CDN. No API startup side effect runs migrations or workers.

See [verification](verification.md) for security/HTTP tests and [execution](execution.md) before interpreting execution endpoints as production-ready.
