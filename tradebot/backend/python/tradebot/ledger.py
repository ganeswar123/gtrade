"""Pure FIFO lot attribution; broker net positions never imply strategy ownership."""

from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal, localcontext
from typing import Literal

from tradebot.errors import DomainError

ZERO = Decimal(0)


@dataclass(frozen=True)
class PositionKey:
    """Separate lots by account, strategy, instrument and broker product."""

    account_id: str
    strategy_id: str | None
    instrument_id: str
    product: str


@dataclass(frozen=True)
class Fill:
    """An immutable verified fill with account-scoped broker identity."""

    broker_fill_id: str
    key: PositionKey
    side: Literal["BUY", "SELL"]
    quantity: int
    price: Decimal
    charges: Decimal
    time: datetime

    def __post_init__(self) -> None:
        if (not self.broker_fill_id or self.side not in {"BUY", "SELL"}
                or type(self.quantity) is not int or self.quantity < 1
                or not self.price.is_finite() or self.price <= 0
                or not self.charges.is_finite() or self.charges < 0 or self.time.tzinfo is None):
            raise DomainError("Invalid ledger fill")


@dataclass(frozen=True)
class Quote:
    """A positive market price carrying its original timestamp."""

    price: Decimal
    time: datetime

    def __post_init__(self) -> None:
        if not self.price.is_finite() or self.price <= 0 or self.time.tzinfo is None:
            raise DomainError("Invalid ledger quote")


@dataclass(frozen=True)
class LedgerPosition:
    """Attributable results with unknown/unreliable valuation made explicit."""

    key: PositionKey
    net_quantity: int
    realized: Decimal
    unrealized: Decimal | None
    charges: Decimal
    net_pnl: Decimal | None
    stale: bool


@dataclass
class _Lot:
    quantity: int
    price: Decimal


def calculate(input_fills: list[Fill], quotes: dict[str, Quote], now: datetime,
              stale_seconds: int) -> list[LedgerPosition]:
    """Deduplicate exact fills, reject conflicts and match signed FIFO lots deterministically."""
    if now.tzinfo is None or stale_seconds < 1:
        raise DomainError(
            "A timezone-aware valuation time and positive freshness limit are required",
        )
    groups = defaultdict(list)
    identities = {}
    for fill in input_fills:
        identity = (fill.key.account_id, fill.broker_fill_id)
        previous = identities.get(identity)
        if previous is not None:
            if previous != fill:
                raise DomainError("Conflicting duplicate broker fill")
            continue
        identities[identity] = fill
        groups[fill.key].append(fill)
    output = []
    with localcontext() as context:
        context.prec = 34
        for key, fills in groups.items():
            lots = deque()
            realized, charges = ZERO, ZERO
            for fill in sorted(fills, key=lambda item: (item.time, item.broker_fill_id)):
                remaining = fill.quantity if fill.side == "BUY" else -fill.quantity
                charges += fill.charges
                while remaining and lots and lots[0].quantity * remaining < 0:
                    lot = lots.popleft()
                    sign = 1 if lot.quantity > 0 else -1
                    matched = min(abs(remaining), abs(lot.quantity))
                    realized += (fill.price - lot.price) * matched * sign
                    remaining += matched * sign
                    lot.quantity -= matched * sign
                    if lot.quantity:
                        lots.appendleft(lot)
                if remaining:
                    lots.append(_Lot(remaining, fill.price))
            quantity = sum(lot.quantity for lot in lots)
            quote = quotes.get(key.instrument_id)
            stale = bool(quantity and (quote is None
                         or quote.time < now - timedelta(seconds=stale_seconds)
                         or quote.time > now + timedelta(seconds=5)))
            unrealized = (ZERO if not quantity else None if quote is None else
                          sum(((quote.price - lot.price) * lot.quantity for lot in lots), ZERO))
            output.append(LedgerPosition(key, quantity, realized, unrealized, charges,
                          realized + unrealized - charges if unrealized is not None else None,
                          stale))
    return sorted(output, key=lambda item: (item.key.account_id, item.key.instrument_id,
                                           item.key.strategy_id or "", item.key.product))
