"""Real loopback HTTP verification in addition to in-process ASGI contract tests."""

import socket
import threading
import time

import httpx
import uvicorn

from conftest import sign_in
from tradebot.app import create_app


def test_real_http_session_csrf_logout_and_sse(settings, engine, gateway):
    app = create_app(settings, engine, gateway)
    server = uvicorn.Server(uvicorn.Config(app, log_level="warning", access_log=False))
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 10
            while not server.started and time.monotonic() < deadline and thread.is_alive():
                time.sleep(0.01)
            assert server.started
            with httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=5,
                              trust_env=False) as client:
                assert client.get("/api/accounts").status_code == 401
                headers = sign_in(client)
                assert client.get("/api/accounts").json() == []
                assert client.post("/api/accounts", json={}).status_code == 403
                with client.stream("GET", "/api/dashboard/events") as stream:
                    assert stream.status_code == 200
                    lines = stream.iter_lines()
                    assert next(lines) == "event: revision"
                    assert next(lines).startswith("data: ")
                assert client.post("/api/logout", headers=headers).status_code == 204
                assert client.get("/api/accounts").status_code == 401
        finally:
            server.should_exit = True
            thread.join(timeout=10)
        assert not thread.is_alive()


def test_chunked_login_body_is_bounded_without_content_length(client):
    http, _ = client
    csrf = http.get("/api/session").json()["csrfToken"]
    response = http.post("/api/login", headers={"X-XSRF-TOKEN": csrf},
                         content=(b"x" * 600000 for _ in range(4)))
    assert response.status_code == 413
