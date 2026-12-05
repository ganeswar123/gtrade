"""Validated camel-case API contracts shared with the unchanged Angular client."""

from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Literal, Self
from zoneinfo import ZoneInfo

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, SecretStr, model_validator
from pydantic.alias_generators import to_camel

EXCHANGE_ZONE = ZoneInfo("Asia/Kolkata")
Money = Annotated[Decimal, Field(allow_inf_nan=False, max_digits=30, decimal_places=12)]


class ApiModel(BaseModel):
    """Reject unknown fields while preserving the established JSON field names."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid")


class CreateAccount(ApiModel):
    """An account identity, never a request to trade."""

    name: str = Field(min_length=1, max_length=100, pattern=r"\S")
    broker: Literal["ZERODHA", "DHAN"]
    client_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,100}$")


class BrokerKeys(ApiModel):
    """Sensitive key input excluded from ordinary string representations."""

    api_key: str = Field(pattern=r"^[A-Za-z0-9_-]{1,200}$", repr=False)
    api_secret: SecretStr = Field(min_length=1, max_length=1024)


class DhanToken(ApiModel):
    """A daily token whose account ownership must be validated with Dhan."""

    access_token: SecretStr = Field(min_length=10, max_length=8000)
    expires_at: AwareDatetime


class Candle(ApiModel):
    """One exact, timezone-aware broker bar with consistent OHLC prices."""

    time: AwareDatetime
    open: Money = Field(gt=0)
    high: Money = Field(gt=0)
    low: Money = Field(gt=0)
    close: Money = Field(gt=0)
    volume: int = Field(ge=0, strict=True)

    @model_validator(mode="after")
    def valid_ohlc(self) -> Self:
        """Reject impossible bars instead of repairing historical prices."""
        if self.low > min(self.open, self.close) or self.high < max(self.open, self.close):
            raise ValueError("Inconsistent broker OHLC bar")
        return self


class HistoryRequest(ApiModel):
    """Broker-only equity history with explicit point-in-time metadata acknowledgement."""

    account_id: str = Field(min_length=1, max_length=36)
    label: str = Field(min_length=1, max_length=200)
    instrument_id: str = Field(pattern=r"^[0-9]{1,20}$")
    segment: str = Field(pattern=r"^[A-Z_]{1,30}$")
    instrument_type: Literal["EQUITY"]
    interval_minutes: Literal[1, 3, 5, 10, 15, 30, 60]
    from_date: date = Field(alias="from")
    to_date: date = Field(alias="to")
    lot_size: int = Field(ge=1, strict=True)
    metadata_verified: Literal[True]
    accept_unadjusted_prices: Literal[True]

    @model_validator(mode="after")
    def completed_days(self) -> Self:
        """Only completed days and bounded historical ranges may be downloaded."""
        yesterday = datetime.now(EXCHANGE_ZONE).date() - timedelta(days=1)
        if self.from_date > self.to_date or self.to_date > yesterday:
            raise ValueError("History requires an ordered range of completed days")
        if (self.to_date - self.from_date).days > 366:
            raise ValueError("Use at most 366 days per dataset")
        return self


class StrategySpec(ApiModel):
    """Version-one template parameters; options remain explicitly unsupported."""

    kind: Literal["EMA_CROSSOVER", "OPENING_RANGE_BREAKOUT", "OPTIONS_SPREAD"]
    fast_period: int = Field(ge=1, le=500, strict=True)
    slow_period: int = Field(ge=2, le=500, strict=True)
    opening_range_minutes: int = Field(ge=1, le=180, strict=True)

    @model_validator(mode="after")
    def ordered_periods(self) -> Self:
        """Require fast EMA periods to precede slow periods."""
        if self.kind == "EMA_CROSSOVER" and self.fast_period >= self.slow_period:
            raise ValueError("EMA periods must satisfy fast < slow")
        return self


class BacktestConfig(ApiModel):
    """Cash-funded simulation assumptions, independent of all order adapters."""

    strategy: StrategySpec
    initial_capital: Money = Field(gt=0)
    quantity: int = Field(ge=1, le=1_000_000, strict=True)
    lot_size: int = Field(ge=1, strict=True)
    stop_fraction: Money = Field(ge=0, lt=1)
    target_fraction: Money = Field(ge=0, lt=1)
    slippage_bps: Money = Field(ge=0, le=1000)
    charge_bps: Money = Field(ge=0, le=1000)
    fixed_charge_per_order: Money = Field(ge=0)

    @model_validator(mode="after")
    def whole_lots(self) -> Self:
        """Do not silently round requested position sizes."""
        if self.quantity % self.lot_size:
            raise ValueError("Quantity must contain whole historical lots")
        return self


class OptimizationRequest(ApiModel):
    """Bounded EMA search with chronological selection and untouched holdout."""

    base: BacktestConfig
    fast_periods: list[Annotated[int, Field(ge=1, le=500, strict=True)]] = Field(
        min_length=1, max_length=50,
    )
    slow_periods: list[Annotated[int, Field(ge=2, le=500, strict=True)]] = Field(
        min_length=1, max_length=50,
    )
    search: Literal["GRID", "RANDOM"]
    max_trials: int = Field(ge=1, le=100, strict=True)
    seed: int
    train_end_index: int = Field(ge=2, strict=True)
    validation_end_index: int = Field(ge=3, strict=True)
    embargo_bars: int = Field(ge=2, le=1000, strict=True)
    minimum_trades: int = Field(ge=1, strict=True)
    max_seconds: int = Field(ge=1, le=300, strict=True)

    @model_validator(mode="after")
    def valid_windows(self) -> Self:
        """Prevent unsupported dimensions and overlapping selection windows."""
        if self.base.strategy.kind != "EMA_CROSSOVER":
            raise ValueError("Parameter search currently supports EMA crossover only")
        if self.validation_end_index <= self.train_end_index:
            raise ValueError("Validation must follow training")
        if self.embargo_bars < max(self.slow_periods):
            raise ValueError("Embargo must cover the largest EMA lookback")
        return self


class OrderRequest(ApiModel):
    """One order intent; a repeated logical key deduplicates submissions safely."""

    account_id: str = Field(min_length=1, max_length=36)
    logical_key: str | None = Field(default=None, max_length=200)
    symbol: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_&.\-]+$")
    exchange: str = Field(min_length=1, max_length=30, pattern=r"^[A-Z_]+$")
    side: Literal["BUY", "SELL"]
    quantity: int = Field(ge=1, le=1_000_000, strict=True)
    limit_price: Money = Field(gt=0)
    product: str = Field(min_length=1, max_length=30, pattern=r"^[A-Z]+$")
    strategy_id: str | None = Field(default=None, max_length=36)


class AccountReference(ApiModel):
    """A request scoped to one configured account."""

    account_id: str = Field(min_length=1, max_length=36)


class ActivationRequest(ApiModel):
    """Explicit operator activation; LIVE requires an exact confirmation phrase."""

    account_id: str = Field(min_length=1, max_length=36)
    mode: Literal["PAPER", "LIVE"]
    confirmation: str = Field(default="", max_length=100)


class ExecutionConfigRequest(ApiModel):
    """Numerical risk budgets for one account; no permissive defaults are implied."""

    account_id: str = Field(min_length=1, max_length=36)
    max_quantity: int = Field(ge=1, strict=True)
    max_order_value: Money = Field(gt=0)
    max_exposure: Money = Field(gt=0)
    max_daily_loss: Money = Field(gt=0)
    max_quote_age_seconds: int = Field(ge=1, le=60, strict=True)
    paper_capital: Money | None = Field(default=None, gt=0)


class WalkForwardRequest(ApiModel):
    """A bounded set of disjoint out-of-sample test folds."""

    selection: OptimizationRequest
    test_bars: int = Field(ge=2, le=10000, strict=True)
    fold_count: int = Field(ge=2, le=10, strict=True)

    @model_validator(mode="after")
    def bounded_trials(self) -> Self:
        """Enforce the overall study budget rather than only a per-fold budget."""
        if self.fold_count * self.selection.max_trials > 100:
            raise ValueError("Walk-forward permits at most 100 total trials")
        return self
