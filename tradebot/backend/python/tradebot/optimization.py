"""Bounded chronological optimization that never uses test returns to rank parameters."""

import random
import time
from collections.abc import Callable
from decimal import Decimal, localcontext

from tradebot.backtest import ratio, run_backtest, summarize
from tradebot.errors import Cancelled, DomainError
from tradebot.schemas import Candle, OptimizationRequest, WalkForwardRequest


def optimize(bars: list[Candle], request: OptimizationRequest,
             cancelled: Callable[[], bool] = lambda: False) -> dict:
    """Rank eligible EMA candidates on validation only, then evaluate one holdout."""
    validation_start = request.train_end_index + request.embargo_bars
    holdout_start = request.validation_end_index + request.embargo_bars
    if validation_start + 2 > request.validation_end_index or holdout_start + 2 > len(bars):
        raise DomainError(
            "Training, embargo, validation and untouched holdout must fit the dataset",
        )
    pairs = [(fast, slow) for fast in dict.fromkeys(request.fast_periods)
             for slow in dict.fromkeys(request.slow_periods) if fast < slow]
    if not pairs:
        raise DomainError("No valid fast < slow combinations")
    if request.search == "GRID" and len(pairs) > request.max_trials:
        raise DomainError("Grid exceeds trial budget; reduce ranges or use random search")
    if request.search == "RANDOM":
        random.Random(request.seed).shuffle(pairs)
    deadline = time.monotonic() + request.max_seconds

    def stop() -> bool:
        return cancelled() or time.monotonic() > deadline

    candidates = []
    for fast, slow in pairs[:request.max_trials]:
        if stop():
            raise Cancelled()
        config = request.base.model_copy(update={
            "strategy": request.base.strategy.model_copy(update={
                "fast_period": fast, "slow_period": slow,
            }),
        })
        training = run_backtest(bars[:request.train_end_index], config, stop)
        validation = run_backtest(bars[validation_start:request.validation_end_index], config, stop)
        candidates.append({
            "fast": fast, "slow": slow, "trainingPnl": training["netPnl"],
            "validationPnl": validation["netPnl"], "validationTrades": validation["tradeCount"],
            "eligible": (training["tradeCount"] >= request.minimum_trades
                         and validation["tradeCount"] >= request.minimum_trades),
        })
    selected = max((c for c in candidates if c["eligible"]),
                   key=lambda c: (c["validationPnl"], -c["slow"], -c["fast"]), default=None)
    holdout = None
    if selected is not None:
        config = request.base.model_copy(update={
            "strategy": request.base.strategy.model_copy(update={
                "fast_period": selected["fast"], "slow_period": selected["slow"],
            }),
        })
        holdout = run_backtest(bars[holdout_start:], config, stop)
    return {
        "objective": "Maximum validation net P&L, subject to minimum train/validation trades",
        "candidates": candidates, "selected": selected, "holdout": holdout,
        "warning": "Single chronological split; windows start flat and warm up independently. "
                   "No holdout ranking or live promotion. Repeated studies can overfit. "
                   "Python random-search sequences are versioned separately from Java studies.",
    }


def walk_forward(bars: list[Candle], request: WalkForwardRequest,
                 cancelled: Callable[[], bool] = lambda: False) -> dict:
    """Combine only disjoint out-of-sample segments with fixed, non-compounding sizing."""
    start = request.selection.validation_end_index + request.selection.embargo_bars
    if start + request.test_bars * request.fold_count > len(bars):
        raise DomainError("Dataset cannot cover every complete walk-forward test fold")
    deadline = time.monotonic() + request.selection.max_seconds

    def stop() -> bool:
        return cancelled() or time.monotonic() > deadline

    folds, trades, equity = [], [], []
    cumulative = Decimal(0)
    initial = request.selection.base.initial_capital
    peak, drawdown = initial, Decimal(0)
    with localcontext() as context:
        context.prec = 34
        for fold in range(request.fold_count):
            offset = fold * request.test_bars
            end = offset + start + request.test_bars
            study = optimize(bars[offset:end], request.selection, stop)
            if study["selected"] is None:
                raise DomainError(f"Fold {fold + 1} has no eligible candidate; no partial total")
            test = study["holdout"]
            folds.append({"number": fold + 1, "testStart": bars[offset + start].time,
                          "testEnd": bars[end - 1].time, "study": study})
            for point in test["equity"]:
                value = point["value"] + cumulative
                equity.append({"time": point["time"], "value": value})
                peak = max(peak, value)
                drawdown = max(drawdown, ratio(peak - value, peak))
            cumulative += test["netPnl"]
            trades.extend(test["trades"])
        combined = summarize(initial, initial + cumulative, drawdown, trades, equity, [
            "Only non-overlapping chronological out-of-sample test segments are combined",
            "Each fold starts flat with the same fixed capital; sizing is not compounded",
            "Parameters are selected using preceding train/validation windows only",
            "All single-run execution and estimated-cost limitations still apply",
        ])
    return {"objective": "Rolling selection by preceding validation P&L", "candidates": [],
            "selected": None, "holdout": combined, "folds": folds,
            "warning": "Research only; repeated studies can overfit. No automatic live promotion."}
