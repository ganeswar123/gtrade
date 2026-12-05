"""Account storage and official broker authentication; no order-placement capabilities."""

import hashlib
import re
import secrets
from datetime import datetime, time, timedelta
from urllib.parse import urlencode
from uuid import uuid4

from sqlalchemy import insert, select, update
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError

from tradebot.brokers import BrokerGateway, Credentials
from tradebot.database import account
from tradebot.errors import DomainError
from tradebot.schemas import EXCHANGE_ZONE, BrokerKeys, CreateAccount, DhanToken
from tradebot.security import CredentialCipher
from tradebot.serialization import as_utc, utc_now


def public_account(row) -> dict:
    """Return only safe account metadata, never stored ciphertext or keys."""
    expiry = as_utc(row["token_expires_at"]) if row["token_expires_at"] else None
    return {"id": row["id"], "name": row["name"], "broker": row["broker"],
            "clientId": row["client_id"], "tokenExpiresAt": expiry,
            "authenticated": bool(expiry and expiry > utc_now()), "tradingMode": "DISABLED"}


class AccountService:
    """Repository-backed accounts with verified token ownership and encrypted secrets."""

    def __init__(self, engine: Engine, cipher: CredentialCipher, gateway: BrokerGateway) -> None:
        self.engine, self.cipher, self.gateway = engine, cipher, gateway

    def list(self) -> list[dict]:
        """List public account details without selecting encrypted credential columns."""
        columns = [account.c[x] for x in (
            "id", "name", "broker", "client_id", "token_expires_at",
        )]
        with self.engine.connect() as connection:
            return [public_account(row) for row in connection.execute(
                select(*columns).order_by(account.c.created_at),
            ).mappings()]

    def find(self, identifier: str) -> dict:
        """Find one account or return an actionable owner-facing error."""
        found = next((x for x in self.list() if x["id"] == identifier), None)
        if found is None:
            raise DomainError("Unknown account")
        return found

    def create(self, request: CreateAccount) -> dict:
        """Create an account identity with trading and monitoring disabled."""
        identifier = str(uuid4())
        try:
            with self.engine.begin() as connection:
                connection.execute(insert(account).values(
                    id=identifier, name=request.name, broker=request.broker,
                    client_id=request.client_id, created_at=utc_now(), monitoring_enabled=False,
                ))
        except IntegrityError:
            raise DomainError("This broker account already exists") from None
        return self.find(identifier)

    def save_keys(self, identifier: str, request: BrokerKeys) -> None:
        """Retain Java's encrypted-secret format for nondestructive data migration."""
        self.find(identifier)
        encrypted = self.cipher.encrypt(request.api_secret.get_secret_value())
        with self.engine.begin() as connection:
            connection.execute(update(account).where(account.c.id == identifier).values(
                api_key=request.api_key, api_secret=encrypted,
            ))

    def save_token(self, identifier: str, token: str, expiry: datetime) -> None:
        """Persist only bounded future sessions after provider identity validation."""
        self.find(identifier)
        now = utc_now()
        if expiry.tzinfo is None or not now < expiry <= now + timedelta(hours=25):
            raise DomainError("Token expiry must be within the next 25 hours")
        encrypted = self.cipher.encrypt(token)
        with self.engine.begin() as connection:
            connection.execute(update(account).where(account.c.id == identifier).values(
                access_token=encrypted, token_expires_at=as_utc(expiry),
            ))

    def credentials(self, identifier: str, require_session: bool = True) -> Credentials:
        """Decrypt credentials only at the boundary of an authenticated provider operation."""
        public = self.find(identifier)
        if require_session and not public["authenticated"]:
            raise DomainError("Broker session is missing or expired; reconnect the account", 409)
        with self.engine.connect() as connection:
            row = connection.execute(
                select(account).where(account.c.id == identifier),
            ).mappings().one()
        return Credentials(
            public, row["api_key"],
            self.cipher.decrypt(row["api_secret"]) if row["api_secret"] else None,
            self.cipher.decrypt(row["access_token"]) if row["access_token"] else None,
        )

    def connect_dhan(self, identifier: str, request: DhanToken) -> None:
        """Validate Dhan client ownership before accepting a manually supplied daily token."""
        owner = self.find(identifier)
        if owner["broker"] != "DHAN":
            raise DomainError("Use Zerodha's official login flow")
        token = request.access_token.get_secret_value()
        if not re.fullmatch(r"[A-Za-z0-9._-]{10,8000}", token):
            raise DomainError("Invalid token format")
        if not utc_now() < request.expires_at <= utc_now() + timedelta(hours=25):
            raise DomainError("Token expiry must be within the next 25 hours")
        profile = self.gateway.request("GET", "https://api.dhan.co/v2/profile",
                                       headers={"access-token": token})
        belongs_to_owner = (isinstance(profile, dict)
                            and str(profile.get("dhanClientId", "")) == owner["clientId"])
        if not belongs_to_owner:
            raise DomainError("Token does not belong to the configured Dhan account")
        self.save_token(identifier, token, request.expires_at)

    def zerodha_login(self, identifier: str) -> tuple[str, dict]:
        """Build the official login URL and session-bound anti-forgery state."""
        credentials = self.credentials(identifier, require_session=False)
        if (credentials.account["broker"] != "ZERODHA" or not credentials.api_key
                or not credentials.api_secret):
            raise DomainError("Configure Zerodha API keys before login")
        state = secrets.token_urlsafe(32)
        url = "https://kite.zerodha.com/connect/login?" + urlencode({
            "v": "3", "api_key": credentials.api_key,
            "redirect_params": urlencode({"state": state}),
        })
        return url, {"brokerState": state, "brokerAccount": identifier,
                     "brokerLoginAt": utc_now().isoformat()}

    def zerodha_callback(self, payload: dict, request_token: str) -> None:
        """Exchange a one-use request token without logging its secret-bearing payload."""
        started = datetime.fromisoformat(payload["brokerLoginAt"])
        if started + timedelta(minutes=5) < utc_now():
            raise DomainError("Broker login expired")
        credentials = self.credentials(payload["brokerAccount"], require_session=False)
        checksum = hashlib.sha256(
            (credentials.api_key + request_token + credentials.api_secret).encode(),
        ).hexdigest()
        response = self.gateway.request("POST", "https://api.kite.trade/session/token",
                                        headers={"X-Kite-Version": "3"}, data={
                                            "api_key": credentials.api_key,
                                            "request_token": request_token, "checksum": checksum,
                                        })
        data = response.get("data", {}) if isinstance(response, dict) else {}
        if data.get("user_id") != credentials.account["clientId"]:
            raise DomainError("Logged-in Zerodha user differs from configured account")
        token = data.get("access_token")
        if not isinstance(token, str) or not token:
            raise DomainError("Broker did not provide an access token", 409)
        local_now = utc_now().astimezone(EXCHANGE_ZONE)
        expiry = datetime.combine(local_now.date(), time(6), EXCHANGE_ZONE)
        if expiry <= local_now:
            expiry += timedelta(days=1)
        self.save_token(credentials.account["id"], token, expiry)
