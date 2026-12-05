"""Deterministic bar simulation isolated from every broker order endpoint."""

from collections.abc import Callable
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal, localcontext

from tradebot.errors import Cancelled, DomainError
from tradebot.schemas import EXCHANGE_ZONE, BacktestConfig, Candle
from tradebot.strategies import create_strategy

ZERO = Decimal(0)
ONE = Decimal(1)
ENGINE_VERSION = "bar-engine-py-1"
ASSUMPTIONS = [
    "Long-only, fully cash-funded equities; no leverage or short-selling simulation",
    "Closed-bar entries attempt the next open and expire if illiquid; exits wait for liquidity",
    "All fills include adverse slippage; final-close liquidation is a simulation assumption",
    "Stop wins ambiguous stop/target candles; gaps can exceed stops; target gaps fill at target",
    "Costs are explicit estimates, not finalized broker taxes/charges",
    "Positive bar volume does not guarantee liquidity; zero-volume bars cannot fill",
    "ORB positions close at session end; missing liquid liquidation bars invalidate the run",
    "Corporate actions, historical margins and contract rolls require verified coverage",
]


def ratio(numerator: Decimal | int, denominator: Decimal | int) -> Decimal:
    """Round displayed ratios consistently with the preserved Java reports."""
    return (Decimal(numerator) / Decimal(denominator)).quantize(
        Decimal("0.0000000001"), rounding=ROUND_HALF_UP,
    )


class Simulation:
    """Cash, fills and estimated charges for one isolated research run."""

    def __init__(self, config: BacktestConfig) -> None:
        self.config = config
        self.cash = config.initial_capital
        self.entry: Decimal | None = None
        self.entry_charge = ZERO
        self.entry_time: datetime | None = None
        self.trades: list[dict] = []

    def price(self, raw: Decimal, buy: bool) -> Decimal:
        """Apply configured adverse slippage on both sides."""
        fraction = self.config.slippage_bps / 10000
        return raw * (ONE + fraction if buy else ONE - fraction)

    def charge(self, value: Decimal) -> Decimal:
        """Estimate per-order fixed and notional costs."""
        return value * self.config.charge_bps / 10000 + self.config.fixed_charge_per_order

    def enter(self, bar: Candle) -> None:
        """Decline entries whose full value plus costs exceeds available cash."""
        fill = self.price(bar.open, True)
        value = fill * self.config.quantity
        cost = self.charge(value)
        if value + cost <= self.cash:
            self.entry, self.entry_charge, self.entry_time = fill, cost, bar.time
            self.cash -= value + cost

    def exit(self, timestamp: datetime, raw: Decimal, reason: str) -> None:
        """Close the full simulated position without sending any external request."""
        fill = self.price(raw, False)
        value = fill * self.config.quantity
        cost = self.charge(value)
        charges = self.entry_charge + cost
        self.cash += value - cost
        self.trades.append({
            "entryTime": self.entry_time, "exitTime": timestamp, "entryPrice": self.entry,
            "exitPrice": fill, "quantity": self.config.quantity, "charges": charges,
            "netPnl": (fill - self.entry) * self.config.quantity - charges, "reason": reason,
        })
        self.entry = None


def summarize(initial: Decimal, ending: Decimal, drawdown: Decimal,
              trades: list[dict], equity: list[dict], assumptions: list[str]) -> dict:
    """Build common single-run and combined out-of-sample metrics."""
    gain = sum((x["netPnl"] for x in trades if x["netPnl"] > 0), ZERO)
    loss = -sum((x["netPnl"] for x in trades if x["netPnl"] < 0), ZERO)
    wins = sum(x["netPnl"] > 0 for x in trades)
    return {
        "engineVersion": ENGINE_VERSION, "netPnl": ending - initial, "endingEquity": ending,
        "maxDrawdown": drawdown, "tradeCount": len(trades),
        "winRate": ratio(wins, len(trades)) if trades else None,
        "profitFactor": ratio(gain, loss) if loss else None,
        "trades": trades, "equity": equity, "assumptions": assumptions,
    }


def run_backtest(bars: list[Candle], config: BacktestConfig,
                 cancelled: Callable[[], bool] = lambda: False) -> dict:
    """Run with Decimal arithmetic and closed-bar/next-open execution semantics."""
    if not 2 <= len(bars) <= 100000:
        raise DomainError("A backtest requires 2 to 100000 bars")
    if any(b.time <= a.time for a, b in zip(bars, bars[1:], strict=False)):
        raise DomainError("Bars must have strictly increasing timestamps")
    with localcontext() as context:
        context.prec = 34
        return _simulate(bars, config, cancelled)


def _simulate(bars: list[Candle], config: BacktestConfig, cancelled: Callable[[], bool]) -> dict:
    strategy = create_strategy(config.strategy)
    state = Simulation(config)
    pending = "HOLD"
    points: list[dict] = []
    peak, drawdown = config.initial_capital, ZERO
    intraday = config.strategy.kind == "OPENING_RANGE_BREAKOUT"
    days = [bar.time.astimezone(EXCHANGE_ZONE).date() for bar in bars]
    for index, bar in enumerate(bars):
        if cancelled():
            raise Cancelled()
        same_day = index == 0 or days[index - 1] == days[index]
        if bar.volume > 0 and (not intraday or same_day):
            if pending == "EXIT" and state.entry is not None:
                state.exit(bar.time, bar.open, "SIGNAL")
            if pending == "ENTER_LONG" and state.entry is None:
                state.enter(bar)
        if bar.volume > 0 or (intraday and not same_day) or pending == "ENTER_LONG":
            pending = "HOLD"
        if state.entry is not None and bar.volume > 0:
            stop = state.entry * (ONE - config.stop_fraction)
            target = state.entry * (ONE + config.target_fraction)
            if config.stop_fraction > 0 and bar.low <= stop:
                state.exit(bar.time, min(bar.open, stop), "STOP")
            elif config.target_fraction > 0 and bar.high >= target:
                state.exit(bar.time, target, "TARGET")
        signal = strategy.on_closed_bar(bar, state.entry is not None)
        if signal != "HOLD":
            pending = signal
        final = index + 1 == len(bars)
        day_end = final or days[index] != days[index + 1]
        if state.entry is not None and intraday and day_end and bar.volume == 0:
            raise DomainError("ORB cannot liquidate at an illiquid session end")
        if state.entry is not None and bar.volume > 0 and (final or (intraday and day_end)):
            state.exit(bar.time, bar.close, "END_OF_RUN" if final else "SESSION_END")
        equity = state.cash + (bar.close * config.quantity if state.entry is not None else ZERO)
        peak = max(peak, equity)
        drawdown = max(drawdown, ratio(peak - equity, peak))
        points.append({"time": bar.time, "value": equity})
    if state.entry is not None:
        raise DomainError("No liquid final bar available for end-of-run liquidation")
    return summarize(
        config.initial_capital, state.cash, drawdown, state.trades, points, ASSUMPTIONS,
    )
