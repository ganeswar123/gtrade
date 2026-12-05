"""Execution intents, risk gates, paper fills and broker reconciliation with mocked providers."""

from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import select

from conftest import create_owner_account, sign_in
from tradebot.database import alert, execution_recon, fill
from tradebot.serialization import utc_now

MARKET_OPEN = datetime(2025, 1, 6, 4, 30, tzinfo=UTC)  # 10:00 Asia/Kolkata, a trading weekday
LIMITS = {"maxQuantity": 100, "maxOrderValue": 1000000, "maxExposure": 1000000,
          "maxDailyLoss": 10000, "maxQuoteAgeSeconds": 60, "paperCapital": 1000000}
ORDER = {"symbol": "1234", "exchange": "NSE_EQ", "side": "BUY", "quantity": 5,
         "limitPrice": 100, "product": "CNC"}


@pytest.fixture
def market_time(monkeypatch):
    """Run inside the configured cash-equity entry window on a fixed weekday."""
    monkeypatch.setattr("tradebot.execution.utc_now", lambda: MARKET_OPEN)


@pytest.fixture
def account(client):
    http, _ = client
    return create_owner_account(http, sign_in(http), broker="DHAN", client_id="dhan-test")


def enable_paper(services, owner, **overrides):
    services.execution.configure(
        _config_request({"accountId": owner["id"], **LIMITS, **overrides}))
    services.execution.activate(_activation(owner["id"], "PAPER"))


def _config_request(values):
    from tradebot.schemas import ExecutionConfigRequest
    return ExecutionConfigRequest.model_validate(values)


def _activation(account_id, mode, confirmation=""):
    from tradebot.schemas import ActivationRequest
    return ActivationRequest(account_id=account_id, mode=mode, confirmation=confirmation)


def _order_request(**overrides):
    from tradebot.schemas import OrderRequest
    return OrderRequest.model_validate({"accountId": "", **ORDER, **overrides})


def test_config_activation_and_paper_fill(client, market_time, account):
    http, services = client
    owner = account
    enable_paper(services, owner)
    submitted = services.execution.submit(_order_request(accountId=owner["id"]))
    assert submitted["status"] == "PENDING"
    assert services.execution.run_once()
    finished = services.execution.find_intent(submitted["id"])
    assert finished["status"] == "FILLED" and finished["orderStatus"] == "SIMULATED"
    fills = services.execution.list_fills()
    assert len(fills) == 1 and fills[0]["brokerFillId"].startswith("sim-")
    ready = services.execution.readiness()[0]
    assert ready["tradingEnabled"] and ready["mode"] == "PAPER"


def test_submit_requires_activation_and_deduplicates(client, market_time, account):
    _, services = client
    owner = account
    with pytest.raises(Exception, match="not enabled"):
        services.execution.submit(_order_request(accountId=owner["id"]))
    enable_paper(services, owner)
    request = _order_request(accountId=owner["id"], logicalKey="intent-1")
    assert services.execution.submit(request)["logicalKey"] == "intent-1"
    with pytest.raises(Exception, match="already submitted"):
        services.execution.submit(request)


def test_risk_limits_reject_oversized_orders(client, market_time, account):
    _, services = client
    enable_paper(services, account, maxOrderValue=400)
    with pytest.raises(Exception, match="Order value limit exceeded"):
        services.execution.submit(_order_request(accountId=account["id"]))


def test_live_activation_requires_phrase_and_session(client, account):
    http, services = client
    headers = sign_in(http)
    owner = account
    http.post("/api/execution/config", headers=headers,
              json={"accountId": owner["id"], **LIMITS})
    refused = http.post("/api/execution/activate", headers=headers,
                        json={"accountId": owner["id"], "mode": "LIVE"})
    assert refused.status_code == 400
    unauthenticated = http.post("/api/execution/activate", headers=headers, json={
        "accountId": owner["id"], "mode": "LIVE", "confirmation": "ENABLE LIVE TRADING",
    })
    assert unauthenticated.status_code == 409


def test_live_order_cycle_with_mocked_dhan(client, market_time, account, gateway):
    _, services = client
    owner = account
    services.accounts.save_token(owner["id"], "dhan-daily-token", utc_now() + timedelta(hours=1))
    state = {"trades": [], "orderStatus": "OPEN"}

    def dhan(request):
        path, method = request.url.path, request.method
        if path == "/v2/orders" and method == "POST":
            return httpx.Response(200, json={"orderId": "O123"})
        if path == "/v2/orders":
            return httpx.Response(200, json=[{
                "orderId": "O123", "orderStatus": state["orderStatus"]}])
        if path == "/v2/trades":
            return httpx.Response(200, json=list(state["trades"]))
        if path == "/v2/fundlimit":
            return httpx.Response(200, json={"availabelBalance": 1000000})
        if path == "/v2/marketfeed/ltp":
            return httpx.Response(200, json={
                "data": {"NSE_EQ": {"1234": {"last_price": 100.0}}}})
        raise AssertionError("Unexpected provider call: " + path)

    services.gateway.client = httpx.Client(transport=httpx.MockTransport(dhan))
    services.execution.configure(_config_request({"accountId": owner["id"], **LIMITS}))
    services.execution.activate(
        _activation(owner["id"], "LIVE", "ENABLE LIVE TRADING"))
    assert services.execution.reconcile(owner["id"])["ok"]
    submitted = services.execution.submit(_order_request(accountId=owner["id"]))
    assert services.execution.run_once()
    assert services.execution.find_intent(submitted["id"])["status"] == "WORKING"
    state["orderStatus"] = "TRADED"
    state["trades"] = [{"exchangeTradeId": "T1", "orderId": "O123", "securityId": "1234",
                        "transactionType": "BUY", "tradedQuantity": 5,
                        "tradedPrice": "101.5", "productType": "CNC"}]
    services.execution.run_once()
    finished = services.execution.find_intent(submitted["id"])
    assert finished["status"] == "FILLED" and finished["brokerOrderId"] == "O123"
    recorded = services.execution.list_fills()[0]
    assert recorded["brokerFillId"] == "T1" and recorded["intentId"] == submitted["id"]


def test_unknown_broker_trades_become_unassigned_and_flagged(
    client, market_time, account, engine,
):
    _, services = client
    owner = account
    services.accounts.save_token(owner["id"], "dhan-daily-token", utc_now() + timedelta(hours=1))

    def dhan(request):
        if request.url.path == "/v2/trades":
            return httpx.Response(200, json=[{
                "exchangeTradeId": "EXT-1", "orderId": "OTHER", "securityId": "999",
                "transactionType": "SELL", "tradedQuantity": 3, "tradedPrice": "50",
                "productType": "CNC"}])
        raise AssertionError("Unexpected provider call: " + request.url.path)

    services.gateway.client = httpx.Client(transport=httpx.MockTransport(dhan))
    first = services.execution.reconcile(owner["id"])
    assert not first["ok"] and "Unassigned" in first["detail"]
    with engine.connect() as connection:
        external = connection.execute(select(fill)).mappings().one()
        assert external["intent_id"] is None and external["strategy_id"] is None
        assert connection.execute(select(alert.c.title)).scalar_one() == \
            "Unassigned broker fill"
    assert services.execution.reconcile(owner["id"])["ok"]
    with engine.connect() as connection:
        assert connection.execute(select(execution_recon)).mappings().all()[-1]["ok"]


def test_halt_blocks_new_orders(client, market_time, account):
    _, services = client
    enable_paper(services, account)
    services.execution.halt(account["id"])
    with pytest.raises(Exception, match="not enabled"):
        services.execution.submit(_order_request(accountId=account["id"]))
