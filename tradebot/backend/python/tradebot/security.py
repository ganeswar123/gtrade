"""Opaque database sessions, synchronizer-token CSRF and Java-compatible AES-GCM."""

import base64
import hashlib
import hmac
import re
import secrets
from datetime import timedelta

import bcrypt
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import Request, Response
from sqlalchemy import delete, insert, select, update
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError

from tradebot.config import Settings
from tradebot.database import login_guard, web_session
from tradebot.errors import DomainError
from tradebot.serialization import as_utc, dumps, loads, utc_now

COOKIE = "TBSESSION"
SESSION_SECONDS = 1800


class CredentialCipher:
    """Preserve Java's base64(nonce).base64(ciphertext+tag) credential format."""

    def __init__(self, settings: Settings) -> None:
        self._cipher = AESGCM(base64.b64decode(settings.encryption_key, validate=True))

    def encrypt(self, value: str) -> str:
        """Encrypt nonempty credentials using a fresh 96-bit nonce for every call."""
        if not value or not value.strip():
            raise DomainError("Credential cannot be empty")
        nonce = secrets.token_bytes(12)
        encrypted = self._cipher.encrypt(nonce, value.encode("utf-8"), None)
        return base64.b64encode(nonce).decode() + "." + base64.b64encode(encrypted).decode()

    def decrypt(self, value: str) -> str:
        """Authenticate stored ciphertext before returning any credential plaintext."""
        try:
            iv, ciphertext = value.split(".", 1)
            nonce = base64.b64decode(iv, validate=True)
            if len(nonce) != 12:
                raise ValueError()
            return self._cipher.decrypt(
                nonce, base64.b64decode(ciphertext, validate=True), None,
            ).decode("utf-8")
        except (ValueError, AttributeError, InvalidTag, UnicodeError):
            raise DomainError("Broker credential cannot be decrypted", 409) from None


class SessionService:
    """Keep login state server-side, with session rotation and bounded failed logins."""

    def __init__(self, engine: Engine, settings: Settings) -> None:
        self.engine = engine
        self.settings = settings

    def load(self, request: Request) -> dict | None:
        """Read only valid, unexpired opaque cookies; no credentials enter cookies."""
        token = request.cookies.get(COOKIE, "")
        if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
            return None
        digest = hashlib.sha256(token.encode()).hexdigest()
        with self.engine.begin() as connection:
            row = connection.execute(select(web_session).where(
                web_session.c.digest == digest,
            )).mappings().first()
            if row is None:
                return None
            if as_utc(row["expires_at"]) <= utc_now():
                connection.execute(delete(web_session).where(web_session.c.digest == digest))
                return None
            return dict(row)

    def ensure(self, request: Request, response: Response) -> dict:
        """Create anonymous CSRF state only when the session endpoint is requested."""
        current = request.state.session
        if current is None:
            current = self._create(response, None)
            request.state.session = current
        return current

    def require_owner(self, current: dict | None) -> None:
        """Fail closed for every private API and documentation route."""
        if current is None or current["username"] != self.settings.username:
            raise DomainError("Authentication required", 401)

    def require_csrf(self, request: Request, current: dict | None) -> None:
        """Validate the server-side synchronizer token for every application write."""
        supplied = request.headers.get("X-XSRF-TOKEN", "")
        if current is None or not hmac.compare_digest(
            supplied.encode(), current["csrf"].encode(),
        ):
            raise DomainError("CSRF token missing or invalid", 403)
        origin = request.headers.get("origin")
        if origin and origin != str(request.base_url).rstrip("/"):
            raise DomainError("Cross-origin write rejected", 403)

    def login(self, request: Request, response: Response, username: str, password: str) -> None:
        """Check BCrypt without retaining plaintext and rotate identifiers after success."""
        address = request.client.host if request.client else "unknown"
        guard = hashlib.sha256(address.encode()).hexdigest()
        self._reserve_login_attempt(guard)
        encoded = password.encode("utf-8")
        valid = False
        if len(encoded) <= 72:
            try:
                valid = bcrypt.checkpw(encoded, self.settings.password_hash[8:].encode())
            except ValueError:
                valid = False
        if not (valid and hmac.compare_digest(username.encode(), self.settings.username.encode())):
            raise DomainError("Sign-in failed. Check your credentials.", 401)
        with self.engine.begin() as connection:
            connection.execute(delete(login_guard).where(login_guard.c.digest == guard))
            connection.execute(delete(web_session).where(
                web_session.c.digest == request.state.session["digest"],
            ))
        self._create(response, self.settings.username)

    def logout(self, request: Request, response: Response) -> None:
        """Invalidate the stored session rather than merely deleting a browser cookie."""
        with self.engine.begin() as connection:
            connection.execute(delete(web_session).where(
                web_session.c.digest == request.state.session["digest"],
            ))
        response.delete_cookie(COOKIE, secure=self.settings.cookie_secure, httponly=True,
                               samesite="lax")
        response.delete_cookie("XSRF-TOKEN", secure=self.settings.cookie_secure, samesite="lax")

    def set_payload(self, current: dict, payload: dict) -> None:
        """Store short-lived broker OAuth state, never broker credentials."""
        with self.engine.begin() as connection:
            connection.execute(update(web_session).where(
                web_session.c.digest == current["digest"],
            ).values(payload=dumps(payload)))

    def consume_oauth(self, current: dict, supplied: str) -> dict:
        """Atomically consume matching, session-bound, one-use broker OAuth state."""
        with self.engine.begin() as connection:
            row = connection.execute(select(web_session).where(
                web_session.c.digest == current["digest"],
            ).with_for_update()).mappings().first()
            payload = loads(row["payload"]) if row else {}
            expected = payload.get("brokerState", "")
            if not expected or not hmac.compare_digest(expected.encode(), supplied.encode()):
                raise DomainError("Broker login expired or state mismatch")
            connection.execute(update(web_session).where(
                web_session.c.digest == current["digest"],
            ).values(payload="{}"))
            return payload

    def cleanup(self) -> None:
        """Remove expired anonymous/authenticated sessions and old throttle buckets."""
        with self.engine.begin() as connection:
            connection.execute(delete(web_session).where(web_session.c.expires_at < utc_now()))
            connection.execute(delete(login_guard).where(
                login_guard.c.window_start < utc_now() - timedelta(minutes=10),
            ))

    def _create(self, response: Response, username: str | None) -> dict:
        token = secrets.token_urlsafe(32)
        values = {"digest": hashlib.sha256(token.encode()).hexdigest(),
                  "csrf": secrets.token_urlsafe(32), "username": username,
                  "expires_at": utc_now() + timedelta(seconds=SESSION_SECONDS), "payload": "{}"}
        with self.engine.begin() as connection:
            connection.execute(insert(web_session).values(**values))
        response.set_cookie(
            COOKIE, token, max_age=SESSION_SECONDS, secure=self.settings.cookie_secure,
            httponly=True, samesite="lax",
        )
        response.set_cookie("XSRF-TOKEN", values["csrf"], max_age=SESSION_SECONDS,
                            secure=self.settings.cookie_secure, httponly=False, samesite="lax")
        return values

    def _reserve_login_attempt(self, digest: str) -> None:
        try:
            with self.engine.begin() as connection:
                row = connection.execute(select(login_guard).where(
                    login_guard.c.digest == digest,
                ).with_for_update()).mappings().first()
                if row is None:
                    connection.execute(insert(login_guard).values(
                        digest=digest, failures=1, window_start=utc_now(),
                    ))
                    return
                expired = as_utc(row["window_start"]) <= utc_now() - timedelta(minutes=5)
                if not expired and row["failures"] >= 10:
                    raise DomainError("Too many sign-in attempts; retry after five minutes", 429)
                connection.execute(update(login_guard).where(
                    login_guard.c.digest == digest,
                ).values(failures=1 if expired else row["failures"] + 1,
                         window_start=utc_now() if expired else row["window_start"]))
        except IntegrityError:
            self._reserve_login_attempt(digest)
