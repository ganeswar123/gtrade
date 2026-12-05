"""Validated process configuration; secret values are never represented in logs."""

import base64
import os
import re
from dataclasses import dataclass, field

from sqlalchemy.engine import URL, make_url


def database_url_from_env() -> URL:
    """Read the existing PostgreSQL environment contract without logging its values."""
    raw = os.environ.get("DB_URL", "postgresql://localhost:5432/tradebot")
    raw = raw.removeprefix("jdbc:")
    url = make_url(raw)
    if url.get_backend_name() != "postgresql":
        raise ValueError("Production requires PostgreSQL")
    password = url.password or os.environ.get("DB_PASSWORD")
    if not password:
        raise ValueError("DB_PASSWORD is required")
    return url.set(
        drivername="postgresql+psycopg",
        username=url.username or os.environ.get("DB_USER", "tradebot"),
        password=password,
    )


def enabled(name: str, default: bool = False) -> bool:
    """Reject misspelled boolean settings rather than enabling features implicitly."""
    value = os.environ.get(name, str(default)).lower()
    if value not in {"true", "false"}:
        raise ValueError(f"{name} must be true or false")
    return value == "true"


@dataclass(frozen=True)
class Settings:
    """Immutable application settings with explicit test-only SQLite support."""

    database_url: URL | str = field(repr=False)
    password_hash: str = field(repr=False)
    encryption_key: str = field(repr=False)
    username: str = "owner"
    cookie_secure: bool = True
    testing: bool = False
    telegram_enabled: bool = False
    telegram_token: str = field(default="", repr=False)
    telegram_chat_id: str = field(default="", repr=False)
    email_enabled: bool = False
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = field(default="", repr=False)
    smtp_password: str = field(default="", repr=False)
    email_from: str = field(default="", repr=False)
    email_to: str = field(default="", repr=False)

    def __post_init__(self) -> None:
        if not self.username or len(self.username) > 100:
            raise ValueError("APP_USER must contain 1 to 100 characters")
        if not re.fullmatch(r"\{bcrypt\}\$2[aby]\$\d{2}\$[./A-Za-z0-9]{53}", self.password_hash):
            raise ValueError("APP_PASSWORD_HASH must be a {bcrypt}-prefixed BCrypt hash")
        try:
            key = base64.b64decode(self.encryption_key, validate=True)
        except (ValueError, TypeError):
            raise ValueError("BROKER_ENCRYPTION_KEY must be base64 encoded") from None
        if len(key) != 32:
            raise ValueError("BROKER_ENCRYPTION_KEY must encode exactly 32 bytes")
        if not self.testing and make_url(self.database_url).get_backend_name() != "postgresql":
            raise ValueError("Production requires PostgreSQL")
        if self.telegram_enabled and (
            not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", self.telegram_token)
            or not re.fullmatch(r"-?[0-9]+", self.telegram_chat_id)
        ):
            raise ValueError("Enabled Telegram delivery requires a bot token and numeric chat ID")
        if self.email_enabled and (
            not self.smtp_host
            or not 1 <= self.smtp_port <= 65535
            or not self.smtp_username
            or not self.smtp_password
            or not all(re.fullmatch(r"[^\s@<>]+@[^\s@<>]+\.[A-Za-z]{2,}", x)
                       for x in (self.email_from, self.email_to))
        ):
            raise ValueError("Enabled email delivery requires complete SMTP and recipient settings")

    @classmethod
    def from_env(cls) -> "Settings":
        """Load only explicitly configured credentials; never load dotenv automatically."""
        return cls(
            database_url=database_url_from_env(),
            username=os.environ.get("APP_USER", "owner"),
            password_hash=os.environ.get("APP_PASSWORD_HASH", ""),
            encryption_key=os.environ.get("BROKER_ENCRYPTION_KEY", ""),
            cookie_secure=enabled("COOKIE_SECURE", default=True),
            telegram_enabled=enabled("TELEGRAM_ENABLED"),
            telegram_token=os.environ.get("TELEGRAM_TOKEN", ""),
            telegram_chat_id=os.environ.get("TELEGRAM_CHAT_ID", ""),
            email_enabled=enabled("EMAIL_ENABLED"),
            smtp_host=os.environ.get("SMTP_HOST", ""),
            smtp_port=int(os.environ.get("SMTP_PORT", "587")),
            smtp_username=os.environ.get("SMTP_USERNAME", ""),
            smtp_password=os.environ.get("SMTP_PASSWORD", ""),
            email_from=os.environ.get("EMAIL_FROM", ""),
            email_to=os.environ.get("EMAIL_TO", ""),
        )
