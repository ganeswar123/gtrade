"""Thin transport adapters preserving the Angular application's existing API paths."""

import asyncio
import time
from urllib.parse import parse_qs

from fastapi import BackgroundTasks, FastAPI, Request, Response
from fastapi.responses import StreamingResponse
from sqlalchemy import text

from tradebot.dashboard import DashboardQueries
from tradebot.errors import DomainError
from tradebot.request_limits import MAX_LOGIN_BODY_BYTES
from tradebot.schemas import (
    AccountReference,
    ActivationRequest,
    ApiModel,
    BacktestConfig,
    BrokerKeys,
    CreateAccount,
    DhanToken,
    ExecutionConfigRequest,
    HistoryRequest,
    OptimizationRequest,
    OrderRequest,
    WalkForwardRequest,
)
from tradebot.serialization import dumps
from tradebot.services import Services


class JsonResponse(Response):
    """Write numeric Decimal JSON directly rather than coercing reports through floats."""

    media_type = "application/json"

    def render(self, content: object) -> bytes:
        """Serialize exact numeric values with the established wire field names."""
        return dumps(content).encode("utf-8")


class BacktestSubmission(ApiModel):
    """An immutable dataset and one simulation configuration."""

    dataset_id: str
    config: BacktestConfig


class OptimizationSubmission(ApiModel):
    """An immutable dataset and one bounded search."""

    dataset_id: str
    study: OptimizationRequest


class WalkForwardSubmission(ApiModel):
    """An immutable dataset and rolling research windows."""

    dataset_id: str
    study: WalkForwardRequest


class MonitoringRequest(ApiModel):
    """An explicit read-only monitoring preference."""

    enabled: bool


def register_routes(app: FastAPI, services: Services) -> None:
    """Register the private application API without changing the Angular client."""
    queries = DashboardQueries(services.engine)

    @app.get("/actuator/health", include_in_schema=False)
    def health():
        try:
            with services.engine.connect() as connection:
                connection.execute(text("select 1"))
            return JsonResponse({"status": "UP"})
        except Exception:
            return JsonResponse({"status": "DOWN"}, status_code=503)

    @app.get("/api/session")
    def session(request: Request):
        response = JsonResponse({})
        current = services.sessions.ensure(request, response)
        response.body = dumps({
            "authenticated": current["username"] == services.settings.username,
            "username": current["username"] or "", "csrfToken": current["csrf"],
        }).encode()
        response.headers["content-length"] = str(len(response.body))
        return response

    @app.post("/api/login", status_code=204, response_class=Response,
              max_body_size=MAX_LOGIN_BODY_BYTES)
    async def login(request: Request):
        body = await request.body()
        try:
            fields = parse_qs(body.decode(), keep_blank_values=True, max_num_fields=4)
        except (UnicodeError, ValueError):
            raise DomainError("Invalid login form") from None
        if (set(fields) != {"username", "password"}
                or any(len(values) != 1 for values in fields.values())):
            raise DomainError("Username and password are required")
        response = Response(status_code=204)
        await asyncio.to_thread(services.sessions.login, request, response,
                                fields["username"][0], fields["password"][0])
        return response

    @app.post("/api/logout", status_code=204, response_class=Response)
    def logout(request: Request):
        response = Response(status_code=204)
        services.sessions.logout(request, response)
        return response

    @app.get("/api/accounts")
    def accounts():
        return JsonResponse(services.accounts.list())

    @app.post("/api/accounts")
    def create_account(body: CreateAccount):
        return JsonResponse(services.accounts.create(body))

    @app.post("/api/accounts/{identifier}/keys", status_code=204, response_class=Response)
    def keys(identifier: str, body: BrokerKeys):
        services.accounts.save_keys(identifier, body)
        return Response(status_code=204)

    @app.post("/api/accounts/{identifier}/dhan-token", status_code=204, response_class=Response)
    def dhan_token(identifier: str, body: DhanToken):
        services.accounts.connect_dhan(identifier, body)
        return Response(status_code=204)

    @app.post("/api/accounts/{identifier}/zerodha-login")
    def zerodha_login(identifier: str, request: Request):
        url, payload = services.accounts.zerodha_login(identifier)
        services.sessions.set_payload(request.state.session, payload)
        return JsonResponse({"url": url})

    @app.get("/api/accounts/zerodha-callback")
    def zerodha_callback(request: Request, state: str, request_token: str):
        payload = services.sessions.consume_oauth(request.state.session, state)
        services.accounts.zerodha_callback(payload, request_token)
        return JsonResponse({
            "status": "Connected. Return to the dashboard; live trading is disabled.",
        })

    @app.get("/api/datasets")
    def datasets():
        return JsonResponse(services.datasets.list())

    @app.post("/api/datasets/download")
    def download(body: HistoryRequest):
        return JsonResponse(services.datasets.save(body, services.history.download(body)))

    @app.get("/api/research")
    def research_jobs():
        return JsonResponse(services.research.list())

    @app.get("/api/research/{identifier}")
    def research_job(identifier: str):
        return JsonResponse(services.research.find(identifier))

    @app.post("/api/research/backtests")
    def backtest(body: BacktestSubmission):
        return JsonResponse(services.research.submit("BACKTEST", body.dataset_id, body.config))

    @app.post("/api/research/optimizations")
    def optimization(body: OptimizationSubmission):
        return JsonResponse(services.research.submit("OPTIMIZATION", body.dataset_id, body.study))

    @app.post("/api/research/walkforwards")
    def walkforward(body: WalkForwardSubmission):
        return JsonResponse(services.research.submit("WALK_FORWARD", body.dataset_id, body.study))

    @app.post("/api/research/{identifier}/cancel", status_code=204, response_class=Response)
    def cancel(identifier: str):
        services.research.cancel(identifier)
        return Response(status_code=204)

    @app.get("/api/portfolio")
    def portfolio():
        return JsonResponse(services.portfolio.list())

    @app.post("/api/portfolio/{identifier}/monitoring", status_code=204, response_class=Response)
    def monitoring(identifier: str, body: MonitoringRequest, background: BackgroundTasks):
        services.portfolio.set_monitoring(identifier, body.enabled)
        if body.enabled:
            background.add_task(services.portfolio.refresh, identifier)
        return Response(status_code=204)

    @app.post("/api/portfolio/{identifier}/refresh")
    def refresh_portfolio(identifier: str, background: BackgroundTasks):
        services.accounts.find(identifier)
        background.add_task(services.portfolio.refresh, identifier)
        return JsonResponse({"status": "Refresh requested; concurrent/cooldown requests coalesce"})

    @app.get("/api/alerts")
    def alerts():
        return JsonResponse(queries.alerts())

    @app.get("/api/alerts/channels")
    def channels():
        return JsonResponse({"dashboard": True, "telegram": services.settings.telegram_enabled,
            "email": services.settings.email_enabled,
            "semantics": "Provider alerts retry up to five times and can duplicate after timeouts. "
                         "Browser notifications require an open dashboard."})

    @app.get("/api/alerts/deliveries")
    def deliveries():
        return JsonResponse(queries.deliveries())

    @app.get("/api/execution/readiness")
    def readiness():
        return JsonResponse(services.execution.readiness())

    @app.get("/api/execution/config")
    def execution_config():
        return JsonResponse(services.execution.config_view())

    @app.post("/api/execution/config")
    def configure_execution(body: ExecutionConfigRequest):
        return JsonResponse(services.execution.configure(body))

    @app.post("/api/execution/activate")
    def activate_execution(body: ActivationRequest):
        return JsonResponse(services.execution.activate(body))

    @app.post("/api/execution/halt", status_code=204, response_class=Response)
    def halt_execution(body: AccountReference):
        services.execution.halt(body.account_id)
        return Response(status_code=204)

    @app.get("/api/execution/intents")
    def intents():
        return JsonResponse(services.execution.list_intents())

    @app.get("/api/execution/fills")
    def fills():
        return JsonResponse(services.execution.list_fills())

    @app.post("/api/execution/orders")
    def place_order(body: OrderRequest):
        return JsonResponse(services.execution.submit(body))

    @app.get("/api/dashboard/events")
    async def events(request: Request):
        async def revisions():
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline and not await request.is_disconnected():
                current = await asyncio.to_thread(services.sessions.load, request)
                if current is None or current["username"] != services.settings.username:
                    return
                revision = await asyncio.to_thread(queries.revision)
                yield "event: revision\ndata: " + revision + "\n\n"
                await asyncio.sleep(3)
        return StreamingResponse(revisions(), media_type="text/event-stream", headers={
            "Cache-Control": "no-cache", "X-Accel-Buffering": "no",
        })
