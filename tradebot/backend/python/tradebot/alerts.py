"""Transactional notification outbox; providers remain disabled unless configured."""

import logging
import smtplib
import ssl
from datetime import timedelta
from email.message import EmailMessage
from uuid import uuid4

from sqlalchemy import and_, insert, or_, select, update
from sqlalchemy.engine import Connection, Engine

from tradebot.brokers import BrokerGateway
from tradebot.config import Settings
from tradebot.database import alert, delivery
from tradebot.errors import DomainError
from tradebot.serialization import utc_now


def publish(connection: Connection, settings: Settings, severity: str,
            title: str, detail: str) -> str:
    """Create an in-app event and enabled provider deliveries in the caller's transaction."""
    if (severity not in {"INFO", "WARN", "ERROR"} or not title or len(title) > 200
            or len(detail) > 1000):
        raise DomainError("Invalid alert event")
    identifier = str(uuid4())
    connection.execute(insert(alert).values(id=identifier, severity=severity, title=title,
                                           detail=detail, created_at=utc_now()))
    channels = (("TELEGRAM", settings.telegram_enabled), ("EMAIL", settings.email_enabled))
    for channel, enabled in channels:
        if enabled:
            connection.execute(insert(delivery).values(
                id=str(uuid4()), alert_id=identifier, channel=channel, status="PENDING",
                attempts=0, next_attempt_at=utc_now(),
            ))
    return identifier


class AlertDispatcher:
    """Claim durable deliveries without holding a transaction across network calls."""

    def __init__(self, engine: Engine, settings: Settings, gateway: BrokerGateway) -> None:
        self.engine, self.settings, self.gateway = engine, settings, gateway

    def run_once(self) -> bool:
        """Attempt one enabled delivery; uncertain timeouts may result in duplicate alerts."""
        enabled = []
        if self.settings.telegram_enabled:
            enabled.append("TELEGRAM")
        if self.settings.email_enabled:
            enabled.append("EMAIL")
        if not enabled:
            return False
        with self.engine.begin() as connection:
            expired = and_(delivery.c.status == "SENDING",
                           delivery.c.next_attempt_at < utc_now() - timedelta(minutes=5))
            connection.execute(update(delivery).where(
                delivery.c.attempts >= 5, or_(expired, delivery.c.status == "PENDING"),
            ).values(status="FAILED", last_error="Retry budget exhausted; prior delivery outcome "
                                                "may be unknown after a worker interruption"))
            connection.execute(update(delivery).where(
                expired, delivery.c.attempts < 5,
            ).values(status="PENDING"))
            row = connection.execute(select(delivery, alert.c.title, alert.c.detail).join(
                alert, alert.c.id == delivery.c.alert_id,
            ).where(delivery.c.status == "PENDING", delivery.c.channel.in_(enabled),
                    delivery.c.next_attempt_at <= utc_now()).order_by(
                delivery.c.next_attempt_at,
            ).limit(1).with_for_update(skip_locked=True)).mappings().first()
            if row is None:
                return False
            values = dict(row)
            connection.execute(update(delivery).where(delivery.c.id == row["id"]).values(
                status="SENDING", attempts=row["attempts"] + 1, next_attempt_at=utc_now(),
            ))
        try:
            self._send(values)
            changes = {"status": "SENT", "last_error": None}
        except Exception as error:
            logging.getLogger(__name__).warning(
                "Alert delivery %s failed (%s)", values["id"], type(error).__name__,
            )
            attempts = values["attempts"] + 1
            changes = {
                "status": "FAILED" if attempts >= 5 else "PENDING",
                "last_error": "Provider delivery failed; check configuration/network. "
                              "Delivery may have occurred before a timeout.",
                "next_attempt_at": utc_now() + timedelta(seconds=min(600, 10 << attempts)),
            }
        with self.engine.begin() as connection:
            connection.execute(
                update(delivery).where(delivery.c.id == values["id"]).values(**changes),
            )
        return True

    def _send(self, item: dict) -> None:
        if item["channel"] == "TELEGRAM":
            response = self.gateway.request("POST", "https://api.telegram.org/bot"
                                            + self.settings.telegram_token + "/sendMessage", json={
                "chat_id": self.settings.telegram_chat_id,
                "text": item["title"] + "\n" + item["detail"],
            })
            if not isinstance(response, dict) or response.get("ok") is not True:
                raise DomainError("Telegram did not acknowledge delivery", 409)
            return
        message = EmailMessage()
        message["From"] = self.settings.email_from
        message["To"] = self.settings.email_to
        message["Subject"] = "Tradebot | " + item["title"]
        message.set_content(item["detail"])
        with smtplib.SMTP(self.settings.smtp_host, self.settings.smtp_port, timeout=10) as smtp:
            smtp.starttls(context=ssl.create_default_context())
            smtp.login(self.settings.smtp_username, self.settings.smtp_password)
            smtp.send_message(message)
