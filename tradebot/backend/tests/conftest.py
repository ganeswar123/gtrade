"""Isolated test configuration; all provider requests are forbidden by default."""

import base64
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import bcrypt
import httpx
import pytest
from fastapi.testclient import TestClient

from tradebot.app import create_app
from tradebot.brokers import BrokerGateway
from tradebot.config import Settings
from tradebot.database import metadata, open_engine
from tradebot.schemas import BacktestConfig, Candle, HistoryRequest, StrategySpec

START = datetime(2025, 1, 6, 3, 45, tzinfo=UTC)


def configuration(**overrides) -> BacktestConfig:
    """Construct the same zero-cost EMA fixture used by the preserved Java tests."""
    values = dict(
        strategy=StrategySpec(kind="EMA_CROSSOVER", fast_period=1, slow_period=2,
                              opening_range_minutes=15),
        initial_capital="1000", quantity=1, lot_size=1, stop_fraction=0,
        target_fraction=0, slippage_bps=0, charge_bps=0, fixed_charge_per_order=0,
    )
    values.update(overrides)
    return BacktestConfig.model_validate(values)


def bar(index: int, opening: int, close: int | None = None, volume: int = 100) -> Candle:
    """Create a known broker-like bar without any external data."""
    close = opening if close is None else close
    return Candle(time=START + timedelta(minutes=index), open=Decimal(opening),
                  high=Decimal(max(opening, close)), low=Decimal(min(opening, close)),
                  close=Decimal(close), volume=volume)


def wave(count: int = 125) -> list[Candle]:
    """Repeat a fixed price wave with enough reversals for chronological selection."""
    return [bar(i, 10 + (i % 4 if i % 8 < 4 else 4 - i % 4)) for i in range(count)]


def create_owner_account(client, headers, broker="ZERODHA", client_id="owner-test"):
    """Create disabled accounts through the authenticated HTTP API."""
    response = client.post("/api/accounts", headers=headers, json={
        "name": "Private test account", "broker": broker, "clientId": client_id,
    })
    assert response.status_code == 200, response.text
    return response.json()


def seed_dataset(services, identifier):
    """Persist a validated source fixture without contacting a broker."""
    request = HistoryRequest(account_id=identifier, label="broker fixture", instrument_id="123",
        segment="NSE", instrument_type="EQUITY", interval_minutes=1,
        from_date="2025-01-06", to_date="2025-01-06", lot_size=1,
        metadata_verified=True, accept_unadjusted_prices=True)
    bars = [bar(i, 10 + i % 5) for i in range(30)]
    return services.datasets.save(request, bars)


@pytest.fixture
def settings():
    return Settings(database_url="sqlite+pysqlite://", testing=True, cookie_secure=False,
                    username="owner", password_hash="{bcrypt}" + bcrypt.hashpw(
                        b"test-only-password", bcrypt.gensalt(rounds=4),
                    ).decode(), encryption_key=base64.b64encode(b"x" * 32).decode())


@pytest.fixture
def engine(settings):
    database = open_engine(settings)
    metadata.create_all(database)
    yield database
    database.dispose()


@pytest.fixture
def gateway():
    def forbidden(request):
        raise AssertionError("External provider calls are forbidden in this test")
    return BrokerGateway(httpx.Client(transport=httpx.MockTransport(forbidden)))


@pytest.fixture
def client(settings, engine, gateway):
    app = create_app(settings, engine, gateway)
    with TestClient(app) as connection:
        yield connection, app.state.services


def sign_in(client) -> dict[str, str]:
    """Exercise real application CSRF and authentication instead of bypassing middleware."""
    before = client.get("/api/session").json()
    response = client.post("/api/login", data={
        "username": "owner", "password": "test-only-password",
    }, headers={"X-XSRF-TOKEN": before["csrfToken"]})
    assert response.status_code == 204, response.text
    after = client.get("/api/session").json()
    assert after["authenticated"]
    return {"X-XSRF-TOKEN": after["csrfToken"]}
