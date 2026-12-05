"""Read-only position snapshots with distributed refresh leases and explicit stale flags."""

from datetime import datetime, timedelta
from decimal import Decimal

from sqlalchemy import insert, select, update
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError

from tradebot.accounts import AccountService
from tradebot.alerts import publish
from tradebot.brokers import BrokerGateway
from tradebot.config import Settings
from tradebot.database import account, monitor_lease, snapshot
from tradebot.errors import DomainError
from tradebot.history import integer
from tradebot.serialization import as_utc, dumps, loads, utc_now


def number(row: dict, key: str) -> Decimal:
    """Do not interpret missing position P&L as zero."""
    value = row.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, Decimal, float)):
        raise DomainError("Missing broker position P&L field", 409)
    result = Decimal(str(value))
    if not result.is_finite():
        raise DomainError("Invalid broker position P&L", 409)
    return result


def parse_positions(broker: str, response: dict | list) -> list[dict]:
    """Normalize only reported position values; never infer strategy ownership."""
    kite = broker == "ZERODHA"
    rows = response.get("data", {}).get("net") if kite and isinstance(response, dict) else response
    if not isinstance(rows, list):
        raise DomainError("Unexpected broker position response", 409)
    result = []
    for row in rows:
        realized = number(row, "realised" if kite else "realizedProfit")
        unrealized = number(row, "unrealised" if kite else "unrealizedProfit")
        symbol = row.get("tradingsymbol" if kite else "tradingSymbol")
        instrument = row.get("instrument_token" if kite else "securityId")
        if not symbol or instrument is None:
            raise DomainError("Missing broker instrument identity", 409)
        result.append({
            "instrumentId": str(instrument), "symbol": symbol,
            "segment": row.get("exchange" if kite else "exchangeSegment", ""),
            "product": row.get("product" if kite else "productType", ""),
            "quantity": integer(row.get("quantity" if kite else "netQty")),
            "realized": realized, "unrealized": unrealized,
            "brokerPnl": number(row, "pnl") if kite else realized + unrealized,
            "strategy": "UNASSIGNED",
        })
    return result


class PortfolioMonitor:
    """Poll positions, never orders; snapshot fetch times are not exchange quote timestamps."""

    def __init__(self, engine: Engine, settings: Settings, accounts: AccountService,
                 gateway: BrokerGateway) -> None:
        self.engine, self.settings = engine, settings
        self.accounts, self.gateway = accounts, gateway

    def list(self) -> list[dict]:
        """Flag expired credentials, failed refreshes and old cached snapshots as stale."""
        result = []
        for owner in self.accounts.list():
            item = self._load(owner["id"]) or {
                "accountId": owner["id"], "accountName": owner["name"], "broker": owner["broker"],
                "fetchedAt": None, "checkedAt": None, "positions": [], "positionPnl": None,
                "error": "No broker position snapshot yet",
            }
            fetched = datetime.fromisoformat(item["fetchedAt"]) if item["fetchedAt"] else None
            item["stale"] = bool(not owner["authenticated"] or item["error"] or not fetched
                                 or as_utc(fetched) < utc_now() - timedelta(seconds=15))
            item["monitoringEnabled"] = self._enabled(owner["id"])
            result.append(item)
        return result

    def set_monitoring(self, identifier: str, enabled: bool) -> None:
        """Require a valid broker session before enabling background monitoring."""
        owner = self.accounts.find(identifier)
        if enabled and not owner["authenticated"]:
            raise DomainError("Connect a valid broker session before enabling monitoring", 409)
        with self.engine.begin() as connection:
            connection.execute(update(account).where(account.c.id == identifier).values(
                monitoring_enabled=enabled,
            ))

    def refresh(self, identifier: str) -> bool:
        """Coalesce concurrent/manual refreshes through a short database lease."""
        owner = self.accounts.find(identifier)
        if not self._claim(identifier):
            return False
        previous = self._load(identifier)
        item = {"accountId": identifier, "accountName": owner["name"], "broker": owner["broker"],
                "checkedAt": utc_now(), "monitoringEnabled": self._enabled(identifier)}
        try:
            credentials = self.accounts.credentials(identifier)
            url = ("https://api.kite.trade/portfolio/positions" if owner["broker"] == "ZERODHA"
                   else "https://api.dhan.co/v2/positions")
            positions = parse_positions(owner["broker"], self.gateway.request(
                "GET", url, headers=credentials.headers(),
            ))
            item.update(positions=positions, positionPnl=sum(
                (p["brokerPnl"] for p in positions), Decimal(0),
            ), fetchedAt=utc_now(), error=None, stale=False)
        except (DomainError, ValueError, TypeError, KeyError):
            error = ("Broker snapshot unavailable; check session, permissions and connectivity"
                     if owner["authenticated"] else "Broker session expired or disconnected")
            item.update(positions=previous["positions"] if previous else [],
                        positionPnl=previous["positionPnl"] if previous else None,
                        fetchedAt=previous["fetchedAt"] if previous else None,
                        error=error, stale=True)
        with self.engine.begin() as connection:
            values = {"snapshot_json": dumps(item), "fetched_at": utc_now()}
            if connection.execute(update(snapshot).where(
                snapshot.c.account_id == identifier,
            ).values(**values)).rowcount == 0:
                connection.execute(insert(snapshot).values(account_id=identifier, **values))
            connection.execute(update(monitor_lease).where(
                monitor_lease.c.account_id == identifier,
            ).values(next_allowed_at=utc_now() + timedelta(seconds=5)))
            if item["error"] and (not previous or previous.get("error") != item["error"]):
                publish(connection, self.settings, "WARN", "Broker position monitoring unavailable",
                        owner["name"] + ": " + item["error"]
                        + ". Previously shown values are stale.")
            elif not item["error"] and previous and previous.get("error"):
                publish(connection, self.settings, "INFO", "Broker position monitoring restored",
                        owner["name"] + ": position snapshots are available again.")
        return True

    def poll(self) -> None:
        """Refresh enabled accounts on the monitor worker, separately from research CPU work."""
        with self.engine.connect() as connection:
            identifiers = connection.execute(select(account.c.id).where(
                account.c.monitoring_enabled.is_(True),
            )).scalars().all()
        for identifier in identifiers:
            self.refresh(identifier)

    def _load(self, identifier: str) -> dict | None:
        with self.engine.connect() as connection:
            raw = connection.execute(select(snapshot.c.snapshot_json).where(
                snapshot.c.account_id == identifier,
            )).scalar_one_or_none()
        return loads(raw) if raw else None

    def _enabled(self, identifier: str) -> bool:
        with self.engine.connect() as connection:
            return connection.execute(select(account.c.monitoring_enabled).where(
                account.c.id == identifier,
            )).scalar_one()

    def _claim(self, identifier: str) -> bool:
        try:
            with self.engine.begin() as connection:
                changed = connection.execute(update(monitor_lease).where(
                    monitor_lease.c.account_id == identifier,
                    monitor_lease.c.next_allowed_at <= utc_now(),
                ).values(next_allowed_at=utc_now() + timedelta(seconds=45))).rowcount
                if changed:
                    return True
                exists = connection.execute(select(monitor_lease.c.account_id).where(
                    monitor_lease.c.account_id == identifier,
                )).scalar_one_or_none()
                if exists:
                    return False
                connection.execute(insert(monitor_lease).values(
                    account_id=identifier, next_allowed_at=utc_now() + timedelta(seconds=45),
                ))
                return True
        except IntegrityError:
            return False
