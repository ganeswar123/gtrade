"""HTTP contracts and credential protections exercised without bypassing authentication."""

import base64
import hashlib
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from sqlalchemy import select, update

from conftest import configuration, create_owner_account, seed_dataset, sign_in
from tradebot.database import account, web_session
from tradebot.errors import DomainError
from tradebot.schemas import EXCHANGE_ZONE, HistoryRequest
from tradebot.security import COOKIE, CredentialCipher
from tradebot.serialization import dumps, loads, utc_now


def test_private_endpoints_and_swagger_require_authentication(client):
    http, _ = client
    for path in ("/api/accounts", "/api/portfolio", "/api/research", "/v3/api-docs",
                 "/swagger-ui.html", "/api/alerts", "/api/datasets"):
        assert http.get(path).status_code == 401
    assert http.get("/actuator/health").json() == {"status": "UP"}
    headers = sign_in(http)
    assert headers["X-XSRF-TOKEN"]
    assert http.get("/v3/api-docs").status_code == 200
    docs = http.get("/swagger-ui.html")
    assert docs.status_code == 200 and "swagger-ui-dist@5.35.1/" in docs.text


def test_sessions_rotate_and_store_only_cookie_digests(client, engine):
    http, _ = client
    before = http.get("/api/session").json()
    old_cookie = http.cookies.get(COOKIE)
    headers = sign_in(http)
    assert http.cookies.get(COOKIE) != old_cookie
    assert headers["X-XSRF-TOKEN"] != before["csrfToken"]
    with engine.connect() as connection:
        digests = connection.execute(select(web_session.c.digest)).scalars().all()
    assert http.cookies.get(COOKIE) not in digests
    assert hashlib.sha256(http.cookies.get(COOKIE).encode()).hexdigest() in digests
    assert http.post("/api/accounts", json={}).status_code == 403
    assert http.post("/api/accounts", headers={**headers, "Origin": "https://evil.invalid"},
                     json={}).status_code == 403
    assert http.post("/api/logout", headers=headers).status_code == 204
    assert http.get("/api/accounts").status_code == 401


def test_secure_cookie_defaults_and_settings_hide_credentials(settings):
    secure = replace(settings, cookie_secure=True)
    assert settings.password_hash not in repr(secure)
    assert settings.encryption_key not in repr(secure)


def test_expired_session_does_not_retain_owner_access(client, engine):
    http, _ = client
    sign_in(http)
    with engine.begin() as connection:
        connection.execute(update(web_session).values(expires_at=utc_now() - timedelta(seconds=1)))
    assert http.get("/api/accounts").status_code == 401


def test_signin_throttle_and_csrf_remain_active(client):
    http, _ = client
    token = http.get("/api/session").json()["csrfToken"]
    no_csrf = http.post("/api/login", data={"username": "owner", "password": "wrong"})
    assert no_csrf.status_code == 403
    for _ in range(10):
        assert http.post("/api/login", headers={"X-XSRF-TOKEN": token}, data={
            "username": "owner", "password": "wrong-test-password",
        }).status_code == 401
    assert http.post("/api/login", headers={"X-XSRF-TOKEN": token}, data={
        "username": "owner", "password": "wrong-test-password",
    }).status_code == 429


def test_credential_cipher_is_authenticated_and_java_format_compatible(settings):
    cipher = CredentialCipher(settings)
    encrypted = cipher.encrypt("test-only-credential")
    assert encrypted != cipher.encrypt("test-only-credential")
    assert len(base64.b64decode(encrypted.split(".")[0])) == 12
    assert cipher.decrypt(encrypted) == "test-only-credential"
    iv, ciphertext = encrypted.split(".")
    tampered = bytearray(base64.b64decode(ciphertext))
    tampered[0] ^= 1
    with pytest.raises(DomainError, match="cannot be decrypted"):
        cipher.decrypt(iv + "." + base64.b64encode(tampered).decode())
    zero = CredentialCipher(replace(settings, encryption_key=base64.b64encode(bytes(32)).decode()))
    nist_tag = bytes.fromhex("530f8afbc74536b9a963b4f1c4cb738b")
    vector = base64.b64encode(bytes(12)).decode() + "." + base64.b64encode(nist_tag).decode()
    assert zero.decrypt(vector) == ""


def test_account_keys_are_encrypted_and_never_returned(client, engine):
    http, services = client
    headers = sign_in(http)
    owner = create_owner_account(http, headers)
    assert owner["tradingMode"] == "DISABLED"
    assert not owner["authenticated"]
    body = {"apiKey": "test_key", "apiSecret": "test-only-secret"}
    saved = http.post(f"/api/accounts/{owner['id']}/keys", headers=headers, json=body)
    assert saved.status_code == 204
    with engine.connect() as connection:
        stored = connection.execute(select(account.c.api_secret)).scalar_one()
    assert stored != body["apiSecret"]
    assert services.accounts.cipher.decrypt(stored) == body["apiSecret"]
    assert body["apiSecret"] not in http.get("/api/accounts").text
    body["apiSecret"] = "sensitive-test-input-" * 100
    invalid = http.post(f"/api/accounts/{owner['id']}/keys", headers=headers, json=body)
    assert invalid.status_code == 400
    assert "sensitive-test-input" not in invalid.text
    duplicate = http.post("/api/accounts", headers=headers, json={
        "name": "Duplicate", "broker": "ZERODHA", "clientId": "owner-test",
    })
    assert duplicate.status_code == 400


def test_saved_dataset_and_research_api_preserve_angular_contract(client):
    http, services = client
    headers = sign_in(http)
    owner = create_owner_account(http, headers)
    source = seed_dataset(services, owner["id"])
    datasets = http.get("/api/datasets").json()
    assert datasets[0]["checksum"] == source["checksum"]
    assert "candles" not in datasets[0]
    response = http.post("/api/research/backtests", headers={
        **headers, "Content-Type": "application/json",
    }, content=dumps({"datasetId": source["id"], "config": configuration()}))
    assert response.status_code == 200, response.text
    identifier = response.json()["id"]
    assert response.json()["status"] == "QUEUED"
    assert services.research.run_once()
    report = http.get("/api/research/" + identifier).json()
    assert report["status"] == "COMPLETED", report
    assert loads(report["resultJson"])["engineVersion"] == "bar-engine-py-1"
    assert http.get("/api/research").json()[0]["resultJson"] is None
    assert http.get("/api/alerts").json()[0]["title"] == "Research completed"
    assert not services.research.run_once()


def test_cancelled_research_never_reports_success(client):
    http, services = client
    headers = sign_in(http)
    owner = create_owner_account(http, headers)
    source = seed_dataset(services, owner["id"])
    response = http.post("/api/research/backtests", headers={
        **headers, "Content-Type": "application/json",
    }, content=dumps({"datasetId": source["id"], "config": configuration()}))
    identifier = response.json()["id"]
    assert http.post(f"/api/research/{identifier}/cancel", headers=headers).status_code == 204
    assert services.research.run_once()
    assert services.research.find(identifier)["status"] == "CANCELLED"


def test_orders_remain_blocked_until_explicit_activation(client):
    http, _ = client
    headers = sign_in(http)
    owner = create_owner_account(http, headers)
    assert http.get("/api/execution/readiness").json() == [{
        "accountId": owner["id"], "broker": "ZERODHA", "mode": "PAPER",
        "tradingEnabled": False, "limitsConfigured": False,
        "authenticated": False, "lastReconciledAt": None, "reconciled": False,
    }]
    order = {"accountId": owner["id"], "symbol": "TCS", "exchange": "NSE",
             "side": "BUY", "quantity": 1, "limitPrice": 100, "product": "CNC"}
    response = http.post("/api/execution/orders", headers=headers, json=order)
    assert response.status_code == 409
    assert "not enabled" in response.json()["detail"]


def test_zerodha_state_is_bound_to_owner_session_and_one_use(client):
    http, services = client
    headers = sign_in(http)
    owner = create_owner_account(http, headers)
    http.post(f"/api/accounts/{owner['id']}/keys", headers=headers,
              json={"apiKey": "test_key", "apiSecret": "test-only-secret"})
    response = http.post(f"/api/accounts/{owner['id']}/zerodha-login", headers=headers)
    assert response.status_code == 200 and response.json()["url"].startswith("https://kite.zerodha.com/")
    assert http.get("/api/accounts/zerodha-callback", params={
        "state": "wrong-state", "request_token": "test-only-request-token",
    }).status_code == 400
    assert services.accounts.find(owner["id"])["authenticated"] is False


def test_input_errors_never_echo_credential_values(client):
    http, _ = client
    headers = sign_in(http)
    owner = create_owner_account(http, headers, "DHAN")
    response = http.post(f"/api/accounts/{owner['id']}/dhan-token", headers=headers,
                         json={"accessToken": "secret-input", "expiresAt": "bad-secret-date"})
    assert response.status_code == 400
    assert "secret-input" not in response.text and "bad-secret-date" not in response.text


def test_production_cookie_attributes(settings, engine, gateway):
    from fastapi.testclient import TestClient

    from tradebot.app import create_app
    with TestClient(create_app(replace(settings, cookie_secure=True), engine, gateway),
                    base_url="https://testserver") as http:
        response = http.get("/api/session")
        cookies = response.headers.get_list("set-cookie")
        cookie = next(x for x in cookies if x.startswith(COOKIE + "="))
        assert "Secure" in cookie and "HttpOnly" in cookie and "SameSite=lax" in cookie
        sign_in(http)


def test_zerodha_callback_is_one_use_and_expires_at_the_next_daily_reset(client, monkeypatch):
    http, services = client
    headers = sign_in(http)
    owner = create_owner_account(http, headers)
    fixed_now = datetime(2025, 1, 6, 19, 30, tzinfo=UTC)
    monkeypatch.setattr("tradebot.accounts.utc_now", lambda: fixed_now)
    http.post(f"/api/accounts/{owner['id']}/keys", headers=headers,
              json={"apiKey": "test_key", "apiSecret": "test-only-secret"})
    requests = []

    def provider(request):
        requests.append((request.method, request.url.path))
        return httpx.Response(200, json={"data": {
            "user_id": "owner-test", "access_token": "test-only-broker-token",
        }})

    services.gateway.client = httpx.Client(transport=httpx.MockTransport(provider))
    url = http.post(f"/api/accounts/{owner['id']}/zerodha-login", headers=headers).json()["url"]
    redirected = parse_qs(urlsplit(url).query)["redirect_params"][0]
    state = parse_qs(redirected)["state"][0]
    params = {"state": state, "request_token": "test-only-request-token"}
    response = http.get("/api/accounts/zerodha-callback", params=params)
    assert response.status_code == 200, response.text
    assert services.accounts.find(owner["id"])["tokenExpiresAt"] == datetime(
        2025, 1, 7, 0, 30, tzinfo=UTC,
    )
    assert http.get("/api/accounts/zerodha-callback", params=params).status_code == 400
    assert requests == [("POST", "/session/token")]


def test_non_utc_broker_dates_are_stored_as_the_correct_instants(client):
    http, services = client
    owner = create_owner_account(http, sign_in(http))
    source = seed_dataset(services, owner["id"])
    request = HistoryRequest.model_validate(loads(source["metadata"]))
    bars = [value.model_copy(update={"time": value.time.astimezone(EXCHANGE_ZONE)})
            for value in services.datasets.bars(source["id"])]
    saved = services.datasets.save(request, bars)
    reply = next(value for value in http.get("/api/datasets").json() if value["id"] == saved["id"])
    assert datetime.fromisoformat(reply["startAt"]) == bars[0].time
    assert datetime.fromisoformat(reply["endAt"]) == bars[-1].time
