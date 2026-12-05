"""FastAPI application factory; broker execution remains deliberately unavailable."""

import asyncio
import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.docs import get_swagger_ui_html
from sqlalchemy.engine import Engine

from tradebot.brokers import BrokerGateway
from tradebot.config import Settings
from tradebot.errors import DomainError
from tradebot.request_limits import MAX_REQUEST_BODY_BYTES
from tradebot.routes import JsonResponse, register_routes
from tradebot.services import build_services


def create_app(settings: Settings | None = None, engine: Engine | None = None,
               gateway: BrokerGateway | None = None) -> FastAPI:
    """Build a private API without running migrations, workers or provider calls implicitly."""
    services = build_services(settings or Settings.from_env(), engine, gateway)

    @asynccontextmanager
    async def lifespan(app):
        try:
            yield
        finally:
            services.close()

    app = FastAPI(title="Private Tradebot API", version="0.2.0", lifespan=lifespan,
                  docs_url=None, redoc_url=None, openapi_url="/v3/api-docs",
                  max_body_size=MAX_REQUEST_BODY_BYTES)
    app.state.services = services

    @app.get("/swagger-ui.html", include_in_schema=False)
    def api_docs():
        assets = "https://cdn.jsdelivr.net/npm/swagger-ui-dist@5.35.1/"
        return get_swagger_ui_html(
            openapi_url="/v3/api-docs", title="Private Tradebot API",
            swagger_js_url=assets + "swagger-ui-bundle.js",
            swagger_css_url=assets + "swagger-ui.css",
        )

    @app.exception_handler(DomainError)
    async def domain_error(request, exception):
        return JsonResponse({"detail": str(exception)}, status_code=exception.status)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request, exception):
        return JsonResponse({"detail": "Invalid request fields; check the API schema",
                             "fields": [list(error["loc"]) for error in exception.errors()]},
                            status_code=400)

    @app.exception_handler(Exception)
    async def unexpected_error(request, exception):
        logging.getLogger(__name__).error("Request failed (%s)", type(exception).__name__)
        return JsonResponse({"detail": "Unexpected server failure; no credentials were returned"},
                            status_code=500)

    @app.middleware("http")
    async def security_boundary(request: Request, call_next):
        try:
            try:
                length = int(request.headers.get("content-length", "0"))
            except ValueError:
                raise DomainError("Invalid content length") from None
            if not 0 <= length <= MAX_REQUEST_BODY_BYTES:
                raise DomainError("Request body too large or invalid", 413)
            request.state.session = await asyncio.to_thread(services.sessions.load, request)
            if request.url.path not in {"/actuator/health", "/api/session", "/api/login"}:
                services.sessions.require_owner(request.state.session)
            if request.method not in {"GET", "HEAD", "OPTIONS"}:
                services.sessions.require_csrf(request, request.state.session)
            response = await call_next(request)
        except DomainError as error:
            response = JsonResponse({"detail": str(error)}, status_code=error.status)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    register_routes(app, services)
    return app


def main() -> None:
    """Serve one loopback API process; research and monitoring run as separate workers."""
    import uvicorn

    uvicorn.run("tradebot.app:create_app", factory=True,
                host=os.environ.get("SERVER_ADDRESS", "127.0.0.1"), port=8080,
                proxy_headers=True, forwarded_allow_ips="127.0.0.1", access_log=False)


if __name__ == "__main__":
    main()
