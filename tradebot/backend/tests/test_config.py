"""Fail-closed configuration parsing using isolated credentials and no database connections."""

from dataclasses import replace

import pytest

from tradebot.config import Settings


@pytest.fixture
def configured_environment(settings, monkeypatch):
    values = {
        "DB_URL": "jdbc:postgresql://localhost:5432/test",
        "DB_PASSWORD": "test-only-db-password:@#",
        "DB_USER": "test-user", "APP_USER": "owner",
        "APP_PASSWORD_HASH": settings.password_hash,
        "BROKER_ENCRYPTION_KEY": settings.encryption_key,
        "COOKIE_SECURE": "true", "TELEGRAM_ENABLED": "false", "EMAIL_ENABLED": "false",
        "TELEGRAM_TOKEN": "", "TELEGRAM_CHAT_ID": "", "SMTP_HOST": "", "SMTP_PORT": "587",
        "SMTP_USERNAME": "", "SMTP_PASSWORD": "", "EMAIL_FROM": "", "EMAIL_TO": "",
    }
    for name, value in values.items():
        monkeypatch.setenv(name, value)
    return values


def test_legacy_jdbc_database_url_preserves_special_characters(configured_environment):
    config = Settings.from_env()
    assert config.database_url.drivername == "postgresql+psycopg"
    assert config.database_url.password == configured_environment["DB_PASSWORD"]
    assert config.cookie_secure
    assert configured_environment["DB_PASSWORD"] not in repr(config)


def test_misspelled_cookie_setting_cannot_disable_secure_cookies(
    configured_environment, monkeypatch,
):
    monkeypatch.setenv("COOKIE_SECURE", "fales")
    with pytest.raises(ValueError, match="COOKIE_SECURE must be true or false"):
        Settings.from_env()


def test_missing_database_password_fails_closed(configured_environment, monkeypatch):
    monkeypatch.delenv("DB_PASSWORD")
    with pytest.raises(ValueError, match="DB_PASSWORD is required"):
        Settings.from_env()


def test_weak_encryption_keys_and_non_bcrypt_passwords_are_rejected(settings):
    with pytest.raises(ValueError, match="exactly 32 bytes"):
        replace(settings, encryption_key="eA==")
    with pytest.raises(ValueError, match="BCrypt"):
        replace(settings, password_hash="test-only-not-a-password-hash")


def test_sqlite_is_test_only(configured_environment, monkeypatch):
    monkeypatch.setenv("DB_URL", "sqlite+pysqlite://")
    with pytest.raises(ValueError, match="Production requires PostgreSQL"):
        Settings.from_env()
