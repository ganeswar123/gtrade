"""Java regression cases plus Python numerical and temporal boundary checks."""

from datetime import timedelta
from decimal import Decimal

import pytest
from pydantic import ValidationError

from conftest import bar, configuration, wave
from tradebot.backtest import run_backtest
from tradebot.errors import Cancelled, DomainError
from tradebot.history import validate_bars
from tradebot.optimization import optimize, walk_forward
from tradebot.schemas import OptimizationRequest, StrategySpec, WalkForwardRequest


def selection(**changes):
    values = dict(base=configuration(), fast_periods=[1, 2], slow_periods=[3, 4], search="GRID",
                  max_trials=4, seed=7, train_end_index=40, validation_end_index=80,
                  embargo_bars=5, minimum_trades=1, max_seconds=30)
    values.update(changes)
    return OptimizationRequest.model_validate(values)


def sample():
    return [bar(0, 10), bar(1, 9), bar(2, 12), bar(3, 15, 16), bar(4, 17, 18)]


def test_java_golden_next_open_and_determinism():
    result = run_backtest(sample(), configuration())
    assert len(result["trades"]) == 1
    assert result["trades"][0]["entryTime"] == sample()[3].time
    assert result["trades"][0]["entryPrice"] == Decimal(15)
    assert result["netPnl"] == Decimal(3)
    assert result == run_backtest(sample(), configuration())


def test_conservative_stop_wins_ambiguous_bar():
    bars = sample()[:3] + [bar(3, 10, 11).model_copy(update={
        "high": Decimal(12), "low": Decimal(8),
    })]
    result = run_backtest(bars, configuration(stop_fraction="0.05", target_fraction="0.05"))
    assert result["trades"][0]["exitPrice"] == Decimal("9.5")
    assert result["trades"][0]["reason"] == "STOP"


def test_future_tail_does_not_change_prior_entry():
    changed = sample()[:4] + [bar(4, 30, 50)]
    original = run_backtest(sample(), configuration())["trades"][0]
    altered = run_backtest(changed, configuration())["trades"][0]
    assert original["entryTime"] == altered["entryTime"]
    assert original["entryPrice"] == altered["entryPrice"]


def test_unsupported_options_and_bad_parameters_fail_closed():
    with pytest.raises(ValidationError):
        StrategySpec(kind="EMA_CROSSOVER", fast_period=5, slow_period=2, opening_range_minutes=15)
    options = StrategySpec(kind="OPTIONS_SPREAD", fast_period=1, slow_period=2,
                           opening_range_minutes=15)
    with pytest.raises(DomainError, match="exact-contract"):
        run_backtest(sample(), configuration(strategy=options))
    with pytest.raises(ValidationError):
        configuration(quantity=3, lot_size=2)


def test_cancellation_never_returns_partial_success():
    with pytest.raises(Cancelled):
        run_backtest(sample(), configuration(), lambda: True)


def test_exit_waits_across_illiquid_bars():
    bars = [bar(0, 10), bar(1, 9), bar(2, 12), bar(3, 13, 9),
            bar(4, 8, volume=0), bar(5, 7)]
    trade = run_backtest(bars, configuration())["trades"][0]
    assert trade["exitTime"] == bars[-1].time
    assert trade["exitPrice"] == Decimal(7)


def test_costs_and_cash_limits_are_applied():
    paid = configuration(slippage_bps=5, charge_bps=10, fixed_charge_per_order=1)
    assert run_backtest(sample(), paid)["netPnl"] < 1
    assert run_backtest(sample(), configuration(initial_capital=1))["trades"] == []


def test_zero_volume_entry_expires_and_final_illiquidity_is_rejected():
    bars = sample()
    bars[3] = bars[3].model_copy(update={"volume": 0})
    assert run_backtest(bars, configuration())["trades"] == []
    bars = sample()
    bars[-1] = bars[-1].model_copy(update={"volume": 0})
    with pytest.raises(DomainError, match="liquid final"):
        run_backtest(bars, configuration())


def test_orb_requires_real_open_and_liquid_session_end():
    strategy = StrategySpec(kind="OPENING_RANGE_BREAKOUT", fast_period=1, slow_period=2,
                            opening_range_minutes=1)
    config = configuration(strategy=strategy)
    assert run_backtest([bar(0, 10), bar(1, 12), bar(2, 13)], config)["tradeCount"] == 1
    assert run_backtest([bar(1, 12), bar(2, 13), bar(3, 14)], config)["tradeCount"] == 0
    with pytest.raises(DomainError, match="illiquid session"):
        run_backtest([bar(0, 10), bar(1, 12), bar(2, 13), bar(3, 14, volume=0)], config)


def test_dataset_rejects_gaps_weekends_and_fractional_intervals():
    validate_bars([bar(0, 10), bar(1, 11)], 1)
    with pytest.raises(DomainError, match="Missing"):
        validate_bars([bar(0, 10), bar(2, 11)], 1)
    weekend = [item.model_copy(update={"time": item.time + timedelta(days=5)})
               for item in [bar(0, 10), bar(1, 11)]]
    with pytest.raises(DomainError, match="Nonstandard"):
        validate_bars(weekend, 1)
    with pytest.raises(DomainError, match="Missing"):
        validate_bars([bar(0, 10), bar(1, 11).model_copy(update={
            "time": bar(1, 11).time + timedelta(seconds=30),
        })], 1)


def test_holdout_changes_cannot_affect_selection_or_ranking():
    bars = wave(120)
    changed = [item if i < 85 else bar(i, int(item.close) + i)
               for i, item in enumerate(bars)]
    result = optimize(bars, selection())
    altered = optimize(changed, selection())
    assert result["selected"] is not None
    assert result["selected"] == altered["selected"]
    assert result["candidates"] == altered["candidates"]
    assert result == optimize(bars, selection())


def test_random_search_replays_with_its_own_versioned_seed():
    request = selection(search="RANDOM", max_trials=2)
    assert optimize(wave(), request) == optimize(wave(), request)


def test_invalid_embargo_and_grid_budget_are_rejected():
    with pytest.raises(ValidationError):
        selection(embargo_bars=2, slow_periods=[10])
    with pytest.raises(DomainError, match="trial budget"):
        optimize(wave(), selection(max_trials=1))


def test_walk_forward_windows_are_disjoint_and_totals_match():
    request = WalkForwardRequest(selection=selection(), test_bars=20, fold_count=2)
    result = walk_forward(wave(), request)
    assert len(result["folds"]) == 2
    assert result["folds"][0]["testEnd"] < result["folds"][1]["testStart"]
    assert len(result["holdout"]["equity"]) == 40
    assert result["holdout"]["netPnl"] == sum(
        item["study"]["holdout"]["netPnl"] for item in result["folds"]
    )
    assert result == walk_forward(wave(), request)
    with pytest.raises(DomainError, match="cannot cover"):
        walk_forward(wave(110), request)


def test_no_eligible_candidate_is_not_a_holdout_recommendation():
    request = selection(minimum_trades=100)
    assert optimize(wave(), request)["holdout"] is None
    with pytest.raises(DomainError, match="no eligible"):
        walk_forward(wave(), WalkForwardRequest(selection=request, test_bars=20, fold_count=2))
