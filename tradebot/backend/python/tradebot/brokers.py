"""Bounded, TLS-verified HTTP transport with public-safe broker failures."""

import logging
from dataclasses import dataclass, field
from urllib.parse import urlsplit

import httpx

from tradebot.errors import DomainError
from tradebot.serialization import loads


@dataclass(frozen=True)
class Credentials:
    """Decrypted credentials scoped to one operation and excluded from repr."""

    account: dict
    api_key: str | None = field(repr=False)
    api_secret: str | None = field(repr=False)
    token: str | None = field(repr=False)

    def headers(self) -> dict[str, str]:
        """Construct authentication headers only for this configured broker."""
        if self.account["broker"] == "ZERODHA":
            if not self.api_key or not self.token:
                raise DomainError("Zerodha credentials are incomplete", 409)
            return {"X-Kite-Version": "3", "Authorization": f"token {self.api_key}:{self.token}"}
        if not self.token:
            raise DomainError("Dhan session is missing", 409)
        return {"access-token": self.token, "client-id": self.account["clientId"]}


class BrokerGateway:
    """Never follow redirects carrying broker credentials or return provider bodies as errors."""

    def __init__(self, client: httpx.Client | None = None) -> None:
        logging.getLogger("httpx").setLevel(logging.WARNING)
        logging.getLogger("httpcore").setLevel(logging.WARNING)
        self.client = client or httpx.Client(
            timeout=httpx.Timeout(30, connect=10), follow_redirects=False, trust_env=False,
            limits=httpx.Limits(max_connections=8, max_keepalive_connections=4),
        )

    def request(self, method: str, url: str, **kwargs) -> dict | list:
        """Call only documented fixed provider hosts, with no unsafe automatic retries."""
        parsed = urlsplit(url)
        if parsed.scheme != "https" or parsed.username or parsed.hostname not in {
            "api.kite.trade", "api.dhan.co", "api.telegram.org",
        }:
            raise DomainError("Unexpected provider destination")
        try:
            response = self.client.request(method, url, **kwargs)
            if not 200 <= response.status_code < 300:
                raise DomainError(
                    "Broker/provider request failed; check session and permissions", 409,
                )
            result = loads(response.content)
            if not isinstance(result, (dict, list)):
                raise ValueError()
            if isinstance(result, dict) and (
                result.get("status") in {"error", "failure"} or result.get("errorType")
            ):
                raise DomainError("Broker reported an error; check session and permissions", 409)
            return result
        except (httpx.HTTPError, ValueError):
            raise DomainError(
                "Broker/provider request unavailable; check connectivity", 409,
            ) from None

    def close(self) -> None:
        """Release sockets on process shutdown."""
        self.client.close()
