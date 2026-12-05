"""Bounded dashboard reads and server-sent revision notifications."""

import hashlib

from pydantic.alias_generators import to_camel
from sqlalchemy import func, select
from sqlalchemy.engine import Engine

from tradebot.database import account, alert, delivery, job, snapshot
from tradebot.serialization import dumps, utc_now


class DashboardQueries:
    """Select only public dashboard data, never raw broker credentials."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    def alerts(self) -> list[dict]:
        """Return the latest bounded in-app event list."""
        return self._rows(select(alert).order_by(alert.c.created_at.desc()).limit(100))

    def deliveries(self) -> list[dict]:
        """Expose delivery status and sanitized errors without provider secrets."""
        return self._rows(select(delivery).order_by(delivery.c.next_attempt_at.desc()).limit(100))

    def revision(self) -> str:
        """Hash only change metadata; the fifteen-second bucket updates freshness indicators."""
        values = []
        with self.engine.connect() as connection:
            for table in (account, alert):
                values.append(connection.execute(select(func.count()).select_from(table)).scalar_one())
            values.extend(tuple(row) for row in connection.execute(
                select(job.c.id, job.c.status, job.c.cancel_requested, job.c.updated_at)
                .order_by(job.c.created_at.desc()).limit(100),
            ))
            values.extend(tuple(row) for row in connection.execute(
                select(snapshot.c.account_id, snapshot.c.fetched_at),
            ))
            values.extend(tuple(row) for row in connection.execute(
                select(delivery.c.id, delivery.c.status, delivery.c.attempts)
                .order_by(delivery.c.next_attempt_at.desc()).limit(100),
            ))
        values.append(int(utc_now().timestamp()) // 15)
        return hashlib.sha256(dumps(values).encode()).hexdigest()

    def _rows(self, statement) -> list[dict]:
        with self.engine.connect() as connection:
            return [{to_camel(key): value for key, value in row.items()}
                    for row in connection.execute(statement).mappings()]
