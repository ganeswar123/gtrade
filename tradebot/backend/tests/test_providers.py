"""Provider contract fixtures; no real account or external notification is contacted."""

from dataclasses import replace
from datetime import timedelta
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select, update

from conftest import create_owner_account, sign_in
from tradebot.alerts import AlertDispatcher, publish
from tradebot.brokers import BrokerGateway
from tradebot.database import account, delivery, monitor_lease
from tradebot.errors import DomainError
from tradebot.history import parse_dhan, parse_kite
from tradebot.portfolio import parse_positions
from tradebot.schemas import DhanToken
from tradebot.serialization import utc_now


def test_history_parsers_validate_parallel_arrays_and_numeric_volumes():
    kite = parse_kite({"data": {"candles": [
        ["2025-01-06T09:15:00+0530", 10, 12, 9, 11, 100],
    ]}})
    dhan = parse_dhan({"timestamp": [1736135100], "open": [10], "high": [12], "low": [9],
                       "close": [11], "volume": [Decimal("100.0")]})
    assert kite[0].open == dhan[0].open
    assert dhan[0].volume == 100
    with pytest.raises(DomainError, match="Mismatched"):
        parse_dhan({"timestamp": [1], "open": [], "high": [], "low": [], "close": [], "volume": []})
    with pytest.raises(DomainError, match="nonintegral"):
        parse_dhan({"timestamp": [1736135100], "open": [10], "high": [12], "low": [9],
                    "close": [11], "volume": [Decimal("1.5")]})


def test_position_parsers_preserve_unassigned_and_never_invent_pnl():
    kite = parse_positions("ZERODHA", {"data": {"net": [{
        "instrument_token": 123, "tradingsymbol": "ABC", "exchange": "NSE", "product": "CNC",
        "quantity": 2, "realised": 10, "unrealised": 20, "pnl": 30,
    }]}})
    dhan = parse_positions("DHAN", [{"securityId": "123", "tradingSymbol": "ABC",
        "exchangeSegment": "NSE_EQ", "productType": "CNC", "netQty": 2,
        "realizedProfit": 10, "unrealizedProfit": 20}])
    assert kite[0]["brokerPnl"] == dhan[0]["brokerPnl"] == 30
    assert kite[0]["strategy"] == dhan[0]["strategy"] == "UNASSIGNED"
    assert parse_positions("DHAN", []) == []
    with pytest.raises(DomainError, match="Missing"):
        parse_positions("DHAN", [{"securityId": "123", "netQty": 1}])


def test_gateway_rejects_redirects_and_does_not_echo_credentials():
    def redirect(request):
        return httpx.Response(302, headers={"Location": "https://evil.invalid"})
    gateway = BrokerGateway(httpx.Client(transport=httpx.MockTransport(redirect)))
    with pytest.raises(DomainError) as failure:
        gateway.request("GET", "https://api.dhan.co/v2/profile", headers={
            "access-token": "test-only-provider-secret",
        })
    assert "test-only-provider-secret" not in str(failure.value)
    with pytest.raises(DomainError, match="destination"):
        gateway.request("GET", "http://api.dhan.co/v2/profile")
    gateway.close()


def test_dhan_token_must_belong_to_configured_client(client):
    http, services = client
    headers = sign_in(http)
    owner = create_owner_account(http, headers, "DHAN", "owner-test")
    services.gateway.client = httpx.Client(transport=httpx.MockTransport(
        lambda request: httpx.Response(200, json={"dhanClientId": "somebody-else"}),
    ))
    request = DhanToken(access_token="test-only-token", expires_at=utc_now() + timedelta(hours=1))
    with pytest.raises(DomainError, match="does not belong"):
        services.accounts.connect_dhan(owner["id"], request)
    assert not services.accounts.find(owner["id"])["authenticated"]


def test_monitor_keeps_cached_values_stale_after_failure_and_coalesces_refreshes(client, engine):
    http, services = client
    headers = sign_in(http)
    owner = create_owner_account(http, headers, "DHAN")
    services.accounts.save_token(owner["id"], "test-only-token", utc_now() + timedelta(hours=1))
    requests = []
    def provider(request):
        requests.append(request)
        return httpx.Response(200, json=[])
    services.gateway.client = httpx.Client(transport=httpx.MockTransport(provider))
    services.portfolio.set_monitoring(owner["id"], True)
    assert services.portfolio.refresh(owner["id"])
    assert not services.portfolio.refresh(owner["id"])
    assert len(requests) == 1
    recent = services.portfolio.list()[0]
    assert recent["positionPnl"] == 0 and not recent["stale"]
    with engine.begin() as connection:
        connection.execute(update(monitor_lease).values(
            next_allowed_at=utc_now() - timedelta(seconds=1)))
        connection.execute(update(account).values(
            token_expires_at=utc_now() - timedelta(seconds=1),
        ))
    assert services.portfolio.refresh(owner["id"])
    stale = services.portfolio.list()[0]
    assert stale["stale"] and stale["positionPnl"] == 0
    assert stale["fetchedAt"] == recent["fetchedAt"]
    assert "expired" in stale["error"]
    assert len(requests) == 1


def test_notifications_are_transactional_disabled_by_default_and_retry_visible(settings, engine):
    with engine.begin() as connection:
        publish(connection, settings, "INFO", "Research completed", "Results ready")
    with engine.connect() as connection:
        assert connection.execute(select(delivery)).all() == []
    enabled = replace(settings, telegram_enabled=True, telegram_token="123:test_token",
                      telegram_chat_id="123")
    with engine.begin() as connection:
        publish(connection, enabled, "INFO", "Research completed", "Results ready")
    gateway = BrokerGateway(httpx.Client(transport=httpx.MockTransport(
        lambda request: httpx.Response(503),
    )))
    dispatcher = AlertDispatcher(engine, enabled, gateway)
    for index in range(5):
        assert dispatcher.run_once()
        with engine.begin() as connection:
            row = connection.execute(select(delivery)).mappings().one()
            assert row["attempts"] == index + 1
            assert row["status"] == ("FAILED" if index == 4 else "PENDING")
            assert "test_token" not in row["last_error"]
            connection.execute(update(delivery).values(
                next_attempt_at=utc_now() - timedelta(seconds=1)))
    assert not dispatcher.run_once()
    gateway.close()


def test_mocked_telegram_acknowledgement_marks_sent(settings, engine):
    enabled = replace(settings, telegram_enabled=True, telegram_token="123:test_token",
                      telegram_chat_id="123")
    with engine.begin() as connection:
        publish(connection, enabled, "INFO", "Test fixture", "No real message is sent")
    gateway = BrokerGateway(httpx.Client(transport=httpx.MockTransport(
        lambda request: httpx.Response(200, json={"ok": True}),
    )))
    assert AlertDispatcher(engine, enabled, gateway).run_once()
    with engine.connect() as connection:
        assert connection.execute(select(delivery.c.status)).scalar_one() == "SENT"
    gateway.close()


def test_alert_crash_recovery_does_not_exceed_five_attempts(settings, engine, gateway):
    enabled = replace(settings, telegram_enabled=True, telegram_token="123:test_token",
                      telegram_chat_id="123")
    with engine.begin() as connection:
        publish(connection, enabled, "INFO", "Test crash recovery", "Fixture only")
        connection.execute(update(delivery).values(
            status="SENDING", attempts=5, next_attempt_at=utc_now() - timedelta(minutes=6),
        ))
    assert not AlertDispatcher(engine, enabled, gateway).run_once()
    with engine.connect() as connection:
        row = connection.execute(select(delivery)).mappings().one()
    assert row["status"] == "FAILED" and row["attempts"] == 5


def test_unexpected_provider_errors_do_not_leave_a_stuck_delivery(
    settings, engine, gateway, monkeypatch, caplog,
):
    enabled = replace(settings, telegram_enabled=True, telegram_token="123:test_token",
                      telegram_chat_id="123")
    with engine.begin() as connection:
        publish(connection, enabled, "INFO", "Test error handling", "Fixture only")
    dispatcher = AlertDispatcher(engine, enabled, gateway)

    def malformed_response(item):
        raise ValueError("test-only-sensitive-provider-data")

    monkeypatch.setattr(dispatcher, "_send", malformed_response)
    assert dispatcher.run_once()
    with engine.connect() as connection:
        row = connection.execute(select(delivery)).mappings().one()
    assert row["status"] == "PENDING" and row["attempts"] == 1
    assert "test-only-sensitive" not in row["last_error"] + caplog.text


def test_email_requires_verified_starttls_before_authentication(
    settings, engine, gateway, monkeypatch,
):
    import ssl
    from unittest.mock import MagicMock

    enabled = replace(settings, email_enabled=True, smtp_host="smtp.test.invalid",
                      smtp_username="test-user", smtp_password="test-only-password",
                      email_from="sender@test.invalid", email_to="owner@test.invalid")
    with engine.begin() as connection:
        publish(connection, enabled, "INFO", "Test email fixture", "No real message is sent")
    smtp = MagicMock()
    smtp.__enter__.return_value = smtp
    monkeypatch.setattr("tradebot.alerts.smtplib.SMTP", lambda *args, **kwargs: smtp)
    assert AlertDispatcher(engine, enabled, gateway).run_once()
    context = smtp.starttls.call_args.kwargs["context"]
    assert context.check_hostname and context.verify_mode == ssl.CERT_REQUIRED
    assert [call[0] for call in smtp.method_calls] == ["starttls", "login", "send_message"]
    with engine.connect() as connection:
        assert connection.execute(select(delivery.c.status)).scalar_one() == "SENT"
