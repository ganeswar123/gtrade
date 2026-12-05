"""Broker-only immutable datasets with strict cash-session and gap validation."""

from __future__ import annotations

import hashlib
import threading
import time
from datetime import UTC, datetime, timedelta
from datetime import time as clock_time
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import insert, select
from sqlalchemy.engine import Engine

from tradebot.accounts import AccountService
from tradebot.brokers import BrokerGateway
from tradebot.database import dataset
from tradebot.errors import DomainError
from tradebot.schemas import EXCHANGE_ZONE, Candle, HistoryRequest
from tradebot.serialization import as_utc, dumps, loads, utc_now


def integer(value: object) -> int:
    """Accept numeric integers without silently truncating broker quantities or volumes."""
    if type(value) is int:
        return value
    if isinstance(value, Decimal) and value.is_finite() and value == value.to_integral_value():
        return int(value)
    raise DomainError("Broker returned a nonintegral quantity, timestamp or volume", 409)


def validate_bars(bars: list[Candle], interval: int) -> None:
    """Reject missing intraday bars; exchange-holiday completeness remains unverified."""
    if not 2 <= len(bars) <= 100000:
        raise DomainError("Dataset requires 2 to 100000 bars")
    previous = None
    for bar in bars:
        local = bar.time.astimezone(EXCHANGE_ZONE)
        if local.weekday() >= 5 or not clock_time(9, 15) <= local.time() < clock_time(15, 30):
            raise DomainError("Nonstandard cash-equity session; special calendar support required")
        if previous is not None:
            if local <= previous:
                raise DomainError("Duplicate or unordered candle timestamps")
            if (local.date() == previous.date()
                    and (local - previous).total_seconds() != interval * 60):
                raise DomainError("Missing or irregular intra-session bars; dataset is incomplete")
        previous = local


def dataset_view(row) -> dict:
    """Expose metadata without returning the stored candle payload."""
    return {"id": row["id"], "label": row["label"], "instrumentId": row["instrument_id"],
            "segment": row["segment"], "intervalMinutes": row["interval_minutes"],
            "startAt": row["start_at"], "endAt": row["end_at"], "checksum": row["checksum"],
            "barCount": row["bar_count"], "metadata": row["metadata"]}


class DatasetRepository:
    """Store immutable source bars and reproducible assumption manifests."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    def list(self) -> list[dict]:
        """Do not fetch all historical candles just to populate a selector."""
        columns = [column for column in dataset.c if column.name != "candles"]
        with self.engine.connect() as connection:
            return [dataset_view(row) for row in connection.execute(
                select(*columns).order_by(dataset.c.created_at.desc()),
            ).mappings()]

    def find(self, identifier: str) -> dict:
        """Retrieve one immutable dataset's public metadata."""
        found = next((x for x in self.list() if x["id"] == identifier), None)
        if found is None:
            raise DomainError("Unknown dataset")
        return found

    def bars(self, identifier: str) -> list[Candle]:
        """Read exact numeric candles, including datasets originally serialized by Java."""
        with self.engine.connect() as connection:
            raw = connection.execute(select(dataset.c.candles).where(
                dataset.c.id == identifier,
            )).scalar_one_or_none()
        if raw is None:
            raise DomainError("Unknown dataset")
        return [Candle.model_validate(value) for value in loads(raw)]

    def save(self, request: HistoryRequest, bars: list[Candle]) -> dict:
        """Validate coverage and checksum metadata together with the actual source bars."""
        validate_bars(bars, request.interval_minutes)
        if any(not request.from_date <= b.time.astimezone(EXCHANGE_ZONE).date() <= request.to_date
               for b in bars):
            raise DomainError("Broker returned bars outside the requested date range")
        candles, metadata = dumps(bars), dumps(request)
        checksum = hashlib.sha256((metadata + "\n" + candles).encode()).hexdigest()
        identifier = str(uuid4())
        with self.engine.begin() as connection:
            connection.execute(insert(dataset).values(
                id=identifier, account_id=request.account_id, label=request.label,
                instrument_id=request.instrument_id, segment=request.segment,
                interval_minutes=request.interval_minutes, start_at=as_utc(bars[0].time),
                end_at=as_utc(bars[-1].time), checksum=checksum, bar_count=len(bars),
                metadata=metadata, candles=candles, created_at=utc_now(),
            ))
        return self.find(identifier)


def parse_kite(response: dict) -> list[Candle]:
    """Parse fixed-instrument Kite OHLCV rows without fabricating missing values."""
    rows = response.get("data", {}).get("candles")
    if not isinstance(rows, list):
        raise DomainError("Unexpected Zerodha candle response", 409)
    bars = []
    for row in rows:
        if not isinstance(row, list) or len(row) < 6:
            raise DomainError("Incomplete broker candle", 409)
        bars.append(Candle(time=datetime.fromisoformat(row[0]), open=row[1], high=row[2],
                           low=row[3], close=row[4], volume=integer(row[5])))
    return bars


def parse_dhan(response: dict) -> list[Candle]:
    """Validate all parallel arrays before interpreting Unix-second timestamps."""
    names = ("timestamp", "open", "high", "low", "close", "volume")
    if not all(isinstance(response.get(name), list) for name in names):
        raise DomainError("Unexpected Dhan candle response", 409)
    if len({len(response[name]) for name in names}) != 1:
        raise DomainError("Mismatched Dhan candle arrays", 409)
    return [Candle(time=datetime.fromtimestamp(integer(timestamp), UTC),
                   open=response["open"][i], high=response["high"][i], low=response["low"][i],
                   close=response["close"][i], volume=integer(response["volume"][i]))
            for i, timestamp in enumerate(response["timestamp"])]


class HistoryDownloader:
    """Serialize chunked history requests; no order placement or third-party feeds."""

    def __init__(self, accounts: AccountService, gateway: BrokerGateway) -> None:
        self.accounts, self.gateway = accounts, gateway
        self._lock = threading.Lock()

    def download(self, request: HistoryRequest) -> list[Candle]:
        """Fetch broker pages with conservative pacing and conflicting-duplicate detection."""
        credentials = self.accounts.credentials(request.account_id)
        kite = credentials.account["broker"] == "ZERODHA"
        segments = {"NSE", "BSE"} if kite else {"NSE_EQ", "BSE_EQ"}
        if request.segment not in segments:
            raise DomainError("Select a cash-equity segment matching this broker")
        if not kite and request.interval_minutes not in {1, 5, 15, 60}:
            raise DomainError("Dhan supports 1, 5, 15 or 60 minutes in this adapter")
        all_bars: dict[datetime, Candle] = {}
        with self._lock:
            start = request.from_date
            while start <= request.to_date:
                end = min(start + timedelta(days=19), request.to_date)
                if kite:
                    interval = ("minute" if request.interval_minutes == 1
                                else f"{request.interval_minutes}minute")
                    url = ("https://api.kite.trade/instruments/historical/"
                           f"{request.instrument_id}/{interval}")
                    response = self.gateway.request(
                        "GET", url, headers=credentials.headers(), params={
                        "from": f"{start} 09:15:00", "to": f"{end} 15:29:59",
                        "continuous": "0", "oi": "0",
                    })
                    chunk = parse_kite(response)
                else:
                    response = self.gateway.request("POST", "https://api.dhan.co/v2/charts/intraday",
                        headers=credentials.headers(), json={
                            "securityId": request.instrument_id, "exchangeSegment": request.segment,
                            "instrument": "EQUITY", "interval": str(request.interval_minutes),
                            "oi": False, "fromDate": f"{start} 09:15:00",
                            "toDate": f"{end} 15:30:00",
                        })
                    chunk = parse_dhan(response)
                for candle in chunk:
                    previous = all_bars.setdefault(candle.time, candle)
                    if previous != candle:
                        raise DomainError("Broker returned conflicting duplicate candles", 409)
                if len(all_bars) > 100000:
                    raise DomainError("Dataset exceeds 100000 bars")
                start += timedelta(days=20)
                if start <= request.to_date:
                    time.sleep(1.1)
        return [all_bars[timestamp] for timestamp in sorted(all_bars)]
