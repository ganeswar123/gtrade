"""Fail-closed pure risk checks; this module does not authorize live execution."""

from datetime import time, timedelta

from pydantic import AwareDatetime, Field

from tradebot.schemas import EXCHANGE_ZONE, ApiModel, Money


class RiskLimits(ApiModel):
    """Explicit numerical budgets; there are no permissive live defaults."""

    max_quantity: int = Field(ge=1, strict=True)
    max_order_value: Money = Field(gt=0)
    max_exposure: Money = Field(gt=0)
    max_daily_loss: Money = Field(gt=0)
    max_quote_age_seconds: int = Field(ge=1, le=60, strict=True)


class RiskContext(ApiModel):
    """Verified account and quote inputs; missing values remain unknown, not zero."""

    active: bool
    authenticated: bool
    reconciled: bool
    trading_day_verified: bool
    quantity: int
    lot_size: int
    price: Money | None
    quote_time: AwareDatetime | None
    available_funds: Money | None
    open_exposure: Money | None
    pending_exposure: Money | None
    daily_pnl: Money | None
    now: AwareDatetime | None


def violations(limits: RiskLimits, context: RiskContext) -> list[str]:
    """Reject stale/unverified inputs and reserve pending exposure when checking funds."""
    errors = []
    for valid, message in (
        (context.active, "Trading is disabled"),
        (context.authenticated, "Broker session is not ready"),
        (context.reconciled, "Account reconciliation required"),
        (context.trading_day_verified, "Exchange trading day not verified"),
    ):
        if not valid:
            errors.append(message)
    if (not 1 <= context.quantity <= limits.max_quantity or context.lot_size < 1
            or context.quantity % context.lot_size):
        errors.append("Quantity/lot limit exceeded")
    if (context.price is None or context.price <= 0 or context.available_funds is None
            or context.open_exposure is None or context.pending_exposure is None
            or context.daily_pnl is None or context.now is None):
        return errors + ["Missing verified risk inputs"]
    if (context.quote_time is None
            or context.quote_time < context.now - timedelta(seconds=limits.max_quote_age_seconds)
            or context.quote_time > context.now + timedelta(seconds=2)):
        errors.append("Price is stale or future-dated")
    local = context.now.astimezone(EXCHANGE_ZONE)
    if local.weekday() >= 5 or not time(9, 15) <= local.time() < time(15, 20):
        errors.append("Outside configured cash-equity entry window")
    value = context.price * context.quantity
    if value > limits.max_order_value:
        errors.append("Order value limit exceeded")
    if value + abs(context.open_exposure) + abs(context.pending_exposure) > limits.max_exposure:
        errors.append("Exposure including pending orders exceeds limit")
    if value + abs(context.pending_exposure) > context.available_funds:
        errors.append("Insufficient unreserved funds")
    if context.daily_pnl <= -limits.max_daily_loss:
        errors.append("Daily loss limit reached")
    return errors
