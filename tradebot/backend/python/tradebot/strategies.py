"""Closed-bar strategy decisions with no broker or execution dependencies."""

from datetime import date, time
from decimal import Decimal
from typing import Literal

from tradebot.errors import DomainError
from tradebot.schemas import EXCHANGE_ZONE, Candle, StrategySpec

Signal = Literal["HOLD", "ENTER_LONG", "EXIT"]


class Ema:
    """A streaming crossover requiring a complete slow-period warmup."""

    def __init__(self, spec: StrategySpec) -> None:
        self.slow = spec.slow_period
        self.fast_alpha = Decimal(2) / (spec.fast_period + 1)
        self.slow_alpha = Decimal(2) / (spec.slow_period + 1)
        self.fast_value: Decimal | None = None
        self.slow_value: Decimal | None = None
        self.count = 0

    def on_closed_bar(self, candle: Candle, in_position: bool) -> Signal:
        """Use only the supplied closed bar, never a future candle."""
        was_above = self.fast_value is not None and self.fast_value > self.slow_value
        self.fast_value = self._update(self.fast_value, candle.close, self.fast_alpha)
        self.slow_value = self._update(self.slow_value, candle.close, self.slow_alpha)
        self.count += 1
        if self.count < self.slow:
            return "HOLD"
        above = self.fast_value > self.slow_value
        if not in_position and above and not was_above:
            return "ENTER_LONG"
        if in_position and not above and was_above:
            return "EXIT"
        return "HOLD"

    @staticmethod
    def _update(previous: Decimal | None, price: Decimal, alpha: Decimal) -> Decimal:
        return price if previous is None else previous + alpha * (price - previous)


class OpeningRange:
    """One daily long breakout, requiring the actual opening bar."""

    def __init__(self, spec: StrategySpec) -> None:
        self.minutes = spec.opening_range_minutes
        self.day: date | None = None
        self.high: Decimal | None = None
        self.entered = False
        self.observed_open = False

    def on_closed_bar(self, candle: Candle, in_position: bool) -> Signal:
        """Reset each exchange day and decline ranges missing the opening bar."""
        local = candle.time.astimezone(EXCHANGE_ZONE)
        if local.date() != self.day:
            self.day, self.high = local.date(), None
            self.entered, self.observed_open = False, False
        minute = local.hour * 60 + local.minute
        if local.time() < time(9, 15):
            return "HOLD"
        if local.time() == time(9, 15):
            self.observed_open = True
        if minute < 555 + self.minutes:
            self.high = candle.high if self.high is None else max(self.high, candle.high)
            return "HOLD"
        if local.time() >= time(15, 15):
            return "EXIT" if in_position else "HOLD"
        if (not self.entered and not in_position and self.observed_open
                and self.high is not None and candle.close > self.high):
            self.entered = True
            return "ENTER_LONG"
        return "HOLD"


def create_strategy(spec: StrategySpec) -> Ema | OpeningRange:
    """Reject options rather than substituting a single rolling price series."""
    if spec.kind == "EMA_CROSSOVER":
        return Ema(spec)
    if spec.kind == "OPENING_RANGE_BREAKOUT":
        return OpeningRange(spec)
    raise DomainError("Options spread requires synchronized exact-contract leg history")
