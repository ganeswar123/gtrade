"""FIFO and risk cases retain the fail-closed Java behavior without broker connectivity."""

from datetime import timedelta
from decimal import Decimal

import pytest
from pydantic import ValidationError

from conftest import START
from tradebot.errors import DomainError
from tradebot.ledger import Fill, PositionKey, Quote, calculate
from tradebot.risk import RiskContext, RiskLimits, violations

KEY = PositionKey("account", "strategy", "ABC", "CNC")


def fill(identifier, side, quantity, price, **changes):
    values = dict(broker_fill_id=identifier, key=KEY, side=side, quantity=quantity,
                  price=Decimal(price), charges=Decimal(1), time=START)
    values.update(changes)
    return Fill(**values)


def test_fifo_realized_unrealized_and_duplicate_fills():
    buy, sell = fill("1", "BUY", 10, "100"), fill("2", "SELL", 5, "120")
    result = calculate([buy, buy, sell], {"ABC": Quote(Decimal(110), START)}, START, 5)[0]
    assert result.net_quantity == 5
    assert result.realized == 100
    assert result.unrealized == 50
    assert result.charges == 2
    assert result.net_pnl == 148
    assert not result.stale


def test_conflicting_fill_identity_is_rejected():
    with pytest.raises(DomainError, match="Conflicting"):
        calculate([fill("1", "BUY", 1, "100"), fill("1", "BUY", 2, "100")], {}, START, 5)


def test_missing_or_future_quotes_remain_unknown_or_stale():
    trade = fill("1", "BUY", 1, "100")
    missing = calculate([trade], {}, START, 5)[0]
    assert missing.unrealized is None and missing.net_pnl is None and missing.stale
    future = calculate([trade], {"ABC": Quote(Decimal(110), START + timedelta(seconds=6))},
                       START, 5)[0]
    assert future.stale


def test_closed_positions_and_short_lots_are_accounted_for():
    closed = calculate([fill("1", "BUY", 1, "100"), fill("2", "SELL", 1, "120")],
                       {}, START, 5)[0]
    assert closed.net_pnl == 18 and not closed.stale
    short = calculate([fill("1", "SELL", 10, "120"), fill("2", "BUY", 4, "100")],
                      {"ABC": Quote(Decimal(110), START)}, START, 5)[0]
    assert short.realized == 80 and short.unrealized == 60 and short.net_quantity == -6


def test_strategies_and_products_are_not_netted_together():
    other = PositionKey("account", None, "ABC", "MIS")
    result = calculate([fill("1", "BUY", 1, "100"), fill("2", "SELL", 1, "100", key=other)],
                       {}, START, 5)
    assert len(result) == 2
    assert {item.key.strategy_id for item in result} == {"strategy", None}


def limits():
    return RiskLimits(max_quantity=10, max_order_value=1000, max_exposure=5000,
                      max_daily_loss=100, max_quote_age_seconds=5)


def context(**changes):
    values = dict(active=True, authenticated=True, reconciled=True, trading_day_verified=True,
                  quantity=5, lot_size=1, price=100, quote_time=START + timedelta(minutes=15),
                  available_funds=5000, open_exposure=0, pending_exposure=0,
                  daily_pnl=0, now=START + timedelta(minutes=15))
    values.update(changes)
    return RiskContext.model_validate(values)


def test_valid_verified_risk_inputs_have_no_violations():
    assert violations(limits(), context()) == []


def test_stale_unreconciled_disabled_or_closed_day_fails_closed():
    result = violations(limits(), context(active=False, authenticated=False, reconciled=False,
                                         trading_day_verified=False, quote_time=START))
    assert "Trading is disabled" in result
    assert "Account reconciliation required" in result
    assert "Exchange trading day not verified" in result
    assert "Price is stale or future-dated" in result


def test_pending_exposure_reserves_cash_and_counts_toward_budget():
    result = violations(limits(), context(pending_exposure=4600, daily_pnl=-100))
    assert "Insufficient unreserved funds" in result
    assert "Exposure including pending orders exceeds limit" in result
    assert "Daily loss limit reached" in result


def test_missing_inputs_and_nonpositive_budgets_cannot_authorize_orders():
    assert "Missing verified risk inputs" in violations(limits(), context(price=None))
    with pytest.raises(ValidationError):
        RiskLimits(max_quantity=0, max_order_value=0, max_exposure=0,
                   max_daily_loss=0, max_quote_age_seconds=0)
