"""Durable order intents with risk gates; live placement requires explicit activation."""

from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import insert, select, update
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import IntegrityError

from tradebot.accounts import AccountService
from tradebot.alerts import publish
from tradebot.brokers import BrokerGateway, Credentials
from tradebot.config import Settings
from tradebot.database import (
    execution_config,
    execution_order,
    execution_recon,
    fill,
    intent,
)
from tradebot.errors import DomainError
from tradebot.ledger import Fill, PositionKey, calculate
from tradebot.risk import RiskContext, RiskLimits, violations
from tradebot.schemas import (
    EXCHANGE_ZONE,
    ActivationRequest,
    ExecutionConfigRequest,
    OrderRequest,
)
from tradebot.serialization import as_utc, dumps, loads, utc_now

OPEN_INTENT_STATES = ("PENDING", "WORKING")
FINAL_INTENT_STATES = ("FILLED", "CANCELLED", "REJECTED", "FAILED")
LIVE_CONFIRMATION = "ENABLE LIVE TRADING"
ZERODHA_PRODUCTS = {"CNC", "MIS", "NRML"}
DHAN_PRODUCTS = {"CNC", "INTRADAY", "MARGIN", "MTF", "BO", "CO"}
RECON_INTERVAL = timedelta(seconds=60)


class BrokerOrderClient:
    """Order/fill/fund endpoints for both brokers; placement is never retried implicitly."""

    def __init__(self, gateway: BrokerGateway) -> None:
        self.gateway = gateway

    def place_order(self, credentials: Credentials, request: OrderRequest,
                    correlation_id: str) -> str:
        """Submit one limit order and return the broker order identifier."""
        broker = credentials.account["broker"]
        if broker == "ZERODHA":
            if request.product not in ZERODHA_PRODUCTS:
                raise DomainError("Unsupported Zerodha product for this order")
            response = self.gateway.request(
                "POST", "https://api.kite.trade/orders/regular",
                headers=credentials.headers(), data={
                    "tradingsymbol": request.symbol, "exchange": request.exchange,
                    "transaction_type": request.side, "order_type": "LIMIT",
                    "price": str(request.limit_price), "quantity": request.quantity,
                    "product": request.product, "validity": "DAY",
                })
            order_id = response.get("data", {}).get("order_id") if isinstance(response, dict) \
                else None
        else:
            if request.product not in DHAN_PRODUCTS:
                raise DomainError("Unsupported Dhan product for this order")
            response = self.gateway.request(
                "POST", "https://api.dhan.co/v2/orders",
                headers=credentials.headers(), json={
                    "dhanClientId": credentials.account["clientId"],
                    "correlationId": correlation_id,
                    "transactionType": request.side,
                    "exchangeSegment": request.exchange,
                    "productType": request.product, "orderType": "LIMIT",
                    "validity": "DAY", "securityId": request.symbol,
                    "quantity": request.quantity, "price": float(request.limit_price),
                })
            order_id = response.get("orderId") if isinstance(response, dict) else None
        if not isinstance(order_id, str) or not order_id:
            raise DomainError("Broker did not acknowledge the order", 409)
        return order_id

    def orders(self, credentials: Credentials) -> list[dict]:
        """Return the broker's order list for status and fill correlation."""
        if credentials.account["broker"] == "ZERODHA":
            response = self.gateway.request("GET", "https://api.kite.trade/orders",
                                            headers=credentials.headers())
            return response if isinstance(response, list) else response.get("data", [])
        response = self.gateway.request("GET", "https://api.dhan.co/v2/orders",
                                        headers=credentials.headers())
        return response if isinstance(response, list) else []

    def trades(self, credentials: Credentials) -> list[dict]:
        """Return the broker's executed trade list for fill attribution."""
        if credentials.account["broker"] == "ZERODHA":
            response = self.gateway.request("GET", "https://api.kite.trade/trades",
                                            headers=credentials.headers())
            return response if isinstance(response, list) else response.get("data", [])
        response = self.gateway.request("GET", "https://api.dhan.co/v2/trades",
                                        headers=credentials.headers())
        return response if isinstance(response, list) else []

    def last_price(self, credentials: Credentials, request: OrderRequest) -> Decimal:
        """Fetch one last-traded price; the fetch time is the quote time."""
        if credentials.account["broker"] == "ZERODHA":
            key = request.exchange + ":" + request.symbol
            response = self.gateway.request(
                "GET", "https://api.kite.trade/quote/ltp", params={"i": key},
                headers=credentials.headers())
            data = response.get("data", {}).get(key, {}) if isinstance(response, dict) else {}
            price = data.get("last_price")
        else:
            response = self.gateway.request(
                "POST", "https://api.dhan.co/v2/marketfeed/ltp",
                headers=credentials.headers(), json={request.exchange: [int(request.symbol)]})
            data = (response.get("data", {}).get(request.exchange, {})
                    .get(request.symbol, {})) if isinstance(response, dict) else {}
            price = data.get("last_price")
        if not isinstance(price, (int, float, Decimal)) or price <= 0:
            raise DomainError("Broker did not provide a usable price", 409)
        return Decimal(str(price))

    def available_funds(self, credentials: Credentials) -> Decimal:
        """Fetch available cash/margin for the risk reservation check."""
        if credentials.account["broker"] == "ZERODHA":
            response = self.gateway.request("GET", "https://api.kite.trade/user/margins/equity",
                                            headers=credentials.headers())
            data = response.get("data", {}) if isinstance(response, dict) else {}
            value = data.get("net", data.get("available", {}).get("cash"))
        else:
            response = self.gateway.request("GET", "https://api.dhan.co/v2/fundlimit",
                                            headers=credentials.headers())
            value = response.get("availabelBalance") if isinstance(response, dict) else None
        if not isinstance(value, (int, float, Decimal)):
            raise DomainError("Broker did not provide account funds", 409)
        return Decimal(str(value))


def _order_view(order_row, intent_row) -> dict:
    """Return safe order/intent fields for the dashboard."""
    return {
        "id": intent_row["id"], "logicalKey": intent_row["logical_key"],
        "accountId": intent_row["account_id"], "strategyId": intent_row["strategy_id"],
        "instrumentId": intent_row["instrument_id"], "side": intent_row["side"],
        "quantity": intent_row["quantity"], "limitPrice": intent_row["limit_price"],
        "status": intent_row["status"], "brokerOrderId": intent_row["broker_order_id"],
        "orderStatus": order_row["status"] if order_row else None,
        "correlationId": order_row["correlation_id"] if order_row else None,
        "createdAt": as_utc(intent_row["created_at"]),
    }


def _fill_view(row) -> dict:
    """Return safe fill fields for the dashboard."""
    return {
        "id": row["id"], "accountId": row["account_id"], "intentId": row["intent_id"],
        "brokerFillId": row["broker_fill_id"], "strategyId": row["strategy_id"],
        "instrumentId": row["instrument_id"], "product": row["product"],
        "side": row["side"], "quantity": row["quantity"], "price": row["price"],
        "charges": row["charges"], "tradedAt": as_utc(row["traded_at"]),
    }


class ExecutionService:
    """Risk-gated intent lifecycle, paper fills, broker placement and reconciliation."""

    def __init__(self, engine: Engine, settings: Settings, accounts: AccountService,
                 gateway: BrokerGateway) -> None:
        self.engine, self.settings, self.accounts = engine, settings, accounts
        self.orders = BrokerOrderClient(gateway)

    def config_view(self, account_id: str | None = None) -> list[dict]:
        """List execution configuration without credential material."""
        with self.engine.connect() as connection:
            rows = connection.execute(select(execution_config)).mappings().all()
        return [{
            "accountId": row["account_id"], "mode": row["mode"],
            "tradingEnabled": row["trading_enabled"], "limits": loads(row["limits_json"]),
            "paperCapital": row["paper_capital"], "updatedAt": as_utc(row["updated_at"]),
        } for row in rows if account_id is None or row["account_id"] == account_id]

    def readiness(self) -> list[dict]:
        """Report per-account trading readiness without enabling anything."""
        configured = {row["accountId"]: row for row in self.config_view()}
        with self.engine.connect() as connection:
            latest_recon = self._latest_recon(connection)
        output = []
        for owner in self.accounts.list():
            config = configured.get(owner["id"])
            recon = latest_recon.get(owner["id"])
            output.append({
                "accountId": owner["id"], "broker": owner["broker"],
                "mode": config["mode"] if config else "PAPER",
                "tradingEnabled": bool(config and config["tradingEnabled"]),
                "limitsConfigured": config is not None,
                "authenticated": owner["authenticated"],
                "lastReconciledAt": recon["checked_at"] if recon else None,
                "reconciled": bool(recon and recon["ok"]),
            })
        return output

    def configure(self, request: ExecutionConfigRequest) -> dict:
        """Store numerical risk budgets; configuration never enables trading by itself."""
        owner = self.accounts.find(request.account_id)
        limits = RiskLimits(
            max_quantity=request.max_quantity, max_order_value=request.max_order_value,
            max_exposure=request.max_exposure, max_daily_loss=request.max_daily_loss,
            max_quote_age_seconds=request.max_quote_age_seconds,
        )
        if request.paper_capital is not None and request.paper_capital < request.max_exposure:
            raise DomainError("Paper capital must cover the configured exposure limit")
        values = {"limits_json": dumps(limits.model_dump(mode="json")),
                  "paper_capital": request.paper_capital, "updated_at": utc_now()}
        with self.engine.begin() as connection:
            existing = connection.execute(select(execution_config).where(
                execution_config.c.account_id == owner["id"],
            )).mappings().first()
            if existing:
                connection.execute(update(execution_config).where(
                    execution_config.c.account_id == owner["id"],
                ).values(**values))
            else:
                connection.execute(insert(execution_config).values(
                    account_id=owner["id"], mode="PAPER", trading_enabled=False, **values,
                ))
        return self.config_view(owner["id"])[0]

    def activate(self, request: ActivationRequest) -> dict:
        """Enable trading only after limits exist; LIVE additionally requires the phrase
        and an authenticated broker session."""
        owner = self.accounts.find(request.account_id)
        config = next(iter(self.config_view(owner["id"])), None)
        if config is None:
            raise DomainError("Configure numerical risk limits before activating trading")
        if request.mode == "PAPER" and config["paperCapital"] is None:
            raise DomainError("Configure paper capital before activating paper trading")
        if request.mode == "LIVE":
            if request.confirmation != LIVE_CONFIRMATION:
                raise DomainError("Type the exact confirmation phrase to enable live trading")
            if not owner["authenticated"]:
                raise DomainError("Reconnect the broker session before enabling live trading", 409)
        with self.engine.begin() as connection:
            connection.execute(update(execution_config).where(
                execution_config.c.account_id == owner["id"],
            ).values(mode=request.mode, trading_enabled=True, updated_at=utc_now()))
        return self.config_view(owner["id"])[0]

    def halt(self, account_id: str) -> dict:
        """Disable new orders immediately; working broker orders are not auto-cancelled."""
        owner = self.accounts.find(account_id)
        with self.engine.begin() as connection:
            connection.execute(update(execution_config).where(
                execution_config.c.account_id == owner["id"],
            ).values(trading_enabled=False, updated_at=utc_now()))
            publish(connection, self.settings, "WARN", "Trading halted",
                    "New orders are disabled for account " + owner["name"]
                    + "; manage working broker orders manually.")
        return self.config_view(owner["id"])[0]

    def submit(self, request: OrderRequest) -> dict:
        """Create one deduplicated, risk-checked intent; execution happens in the worker."""
        owner = self.accounts.find(request.account_id)
        config = next(iter(self.config_view(owner["id"])), None)
        if config is None or not config["tradingEnabled"]:
            raise DomainError("Trading is not enabled for this account", 409)
        with self.engine.connect() as connection:
            errors = self._risk_check(connection, request, owner, config)
            if errors:
                raise DomainError("; ".join(errors), 409)
        identifier = str(uuid4())
        with self.engine.begin() as connection:
            logical_key = request.logical_key or "manual-" + identifier
            try:
                connection.execute(insert(intent).values(
                    id=identifier, logical_key=logical_key, account_id=owner["id"],
                    strategy_id=request.strategy_id, instrument_id=request.symbol,
                    side=request.side, quantity=request.quantity,
                    limit_price=request.limit_price, status="PENDING",
                    created_at=utc_now(),
                ))
                connection.execute(insert(execution_order).values(
                    id=str(uuid4()), intent_id=identifier, account_id=owner["id"],
                    correlation_id="tb-" + uuid4().hex[:20], status="PENDING",
                    detail_json=dumps(request.model_dump(mode="json", by_alias=True)),
                    created_at=utc_now(), updated_at=utc_now(),
                ))
            except IntegrityError:
                raise DomainError("This order was already submitted; duplicates are blocked",
                                  409) from None
        return self.find_intent(identifier)

    def find_intent(self, identifier: str) -> dict:
        """Return one intent with its order state."""
        with self.engine.connect() as connection:
            row = connection.execute(select(intent).where(
                intent.c.id == identifier,
            )).mappings().first()
            if row is None:
                raise DomainError("Unknown order intent")
            order_row = connection.execute(select(execution_order).where(
                execution_order.c.intent_id == identifier,
            )).mappings().first()
        return _order_view(order_row, row)

    def list_intents(self) -> list[dict]:
        """List intents newest-first for the dashboard."""
        with self.engine.connect() as connection:
            intents = connection.execute(
                select(intent).order_by(intent.c.created_at.desc()),
            ).mappings().all()
            orders = {row["intent_id"]: row for row in connection.execute(
                select(execution_order),
            ).mappings()}
        return [_order_view(orders.get(row["id"]), row) for row in intents]

    def list_fills(self) -> list[dict]:
        """List fills newest-first for the dashboard."""
        with self.engine.connect() as connection:
            rows = connection.execute(
                select(fill).order_by(fill.c.traded_at.desc()),
            ).mappings().all()
        return [_fill_view(row) for row in rows]

    def run_once(self) -> bool:
        """Process pending placements then poll working orders and broker fills."""
        busy = self._place_pending()
        busy = self._poll_live_accounts() or busy
        return busy

    def reconcile_due_accounts(self) -> None:
        """Run bounded reconciliation for enabled live accounts."""
        for config in self.config_view():
            if config["mode"] != "LIVE":
                continue
            with self.engine.connect() as connection:
                latest = self._latest_recon(connection).get(config["accountId"])
            if latest is None or latest["checked_at"] < utc_now() - RECON_INTERVAL:
                try:
                    self.reconcile(config["accountId"])
                except DomainError:
                    continue

    def reconcile(self, account_id: str) -> dict:
        """Compare broker trades/orders with stored intents and fills; unknown broker
        activity is imported as Unassigned and reported, never hidden."""
        owner = self.accounts.find(account_id)
        credentials = self.accounts.credentials(account_id)
        trades = self.orders.trades(credentials)
        unknown = 0
        with self.engine.begin() as connection:
            for trade in trades:
                unknown += self._ingest_trade(connection, owner, trade, alert_on_unknown=True)
            open_orders = sum(1 for row in connection.execute(
                select(execution_order).where(
                    execution_order.c.account_id == account_id,
                    execution_order.c.status == "WORKING",
                )).mappings())
            detail = (f"{len(trades)} broker trades checked, {unknown} imported as Unassigned, "
                      f"{open_orders} orders still working")
            connection.execute(insert(execution_recon).values(
                id=str(uuid4()), account_id=account_id, ok=unknown == 0,
                detail=detail[:500], checked_at=utc_now(),
            ))
        return {"accountId": account_id, "ok": unknown == 0, "detail": detail}

    def _config_row(self, connection: Connection, account_id: str):
        return connection.execute(select(execution_config).where(
            execution_config.c.account_id == account_id,
        )).mappings().first()

    def _latest_recon(self, connection: Connection) -> dict[str, dict]:
        rows = connection.execute(
            select(execution_recon).order_by(execution_recon.c.checked_at.desc()),
        ).mappings().all()
        latest = {}
        for row in rows:
            latest.setdefault(row["account_id"], {
                "ok": row["ok"], "checked_at": as_utc(row["checked_at"]),
            })
        return latest

    def _risk_check(self, connection: Connection, request: OrderRequest, owner: dict,
                    config: dict) -> list[str]:
        """Assemble verified inputs and apply the fail-closed pure risk checks."""
        live = config["mode"] == "LIVE"
        reconciled = True
        if live:
            latest = self._latest_recon(connection).get(owner["id"])
            reconciled = bool(latest and latest["ok"]
                              and latest["checked_at"] > utc_now() - timedelta(hours=24))
        local_now = utc_now().astimezone(EXCHANGE_ZONE)
        pending = Decimal(0)
        for row in connection.execute(select(intent).where(
                intent.c.account_id == owner["id"],
                intent.c.status.in_(OPEN_INTENT_STATES))).mappings():
            pending += row["limit_price"] * row["quantity"]
        open_exposure, daily_pnl = self._exposure_and_pnl(connection, owner["id"], local_now)
        credentials = None
        quote, quote_time, funds = None, None, None
        if live:
            credentials = self.accounts.credentials(owner["id"])
            quote = self.orders.last_price(credentials, request)
            quote_time = utc_now()
            funds = self.orders.available_funds(credentials)
        else:
            quote, quote_time, funds = request.limit_price, utc_now(), config["paperCapital"]
        context = RiskContext(
            active=True, authenticated=owner["authenticated"] or not live,
            reconciled=reconciled, trading_day_verified=local_now.weekday() < 5,
            quantity=request.quantity, lot_size=1, price=quote, quote_time=quote_time,
            available_funds=funds, open_exposure=open_exposure,
            pending_exposure=pending, daily_pnl=daily_pnl, now=utc_now(),
        )
        return violations(RiskLimits.model_validate(config["limits"]), context)

    def _exposure_and_pnl(self, connection: Connection, account_id: str,
                          local_now) -> tuple[Decimal, Decimal]:
        """Estimate open exposure and today's realized P&L from recorded fills only."""
        rows = connection.execute(select(fill).where(
            fill.c.account_id == account_id,
        )).mappings().all()
        day_start = local_now.replace(hour=0, minute=0, second=0, microsecond=0)
        ledger_fills = [
            Fill(row["broker_fill_id"], PositionKey(row["account_id"], row["strategy_id"],
                 row["instrument_id"], row["product"]), row["side"], row["quantity"],
                 row["price"], row["charges"], as_utc(row["traded_at"]))
            for row in rows
        ]
        positions = calculate(ledger_fills, {}, utc_now(), 3600)
        exposure = Decimal(0)
        for position in positions:
            if position.net_quantity:
                lots_price = next((f.price for f in ledger_fills
                                   if f.key == position.key), Decimal(1))
                exposure += abs(position.net_quantity) * lots_price
        today = [f for f in ledger_fills if f.time.astimezone(EXCHANGE_ZONE) >= day_start]
        realized = calculate(today, {}, utc_now(), 3600)
        daily = sum((position.net_pnl or position.realized - position.charges
                     for position in realized), Decimal(0))
        return exposure, daily

    def _place_pending(self) -> bool:
        """Claim and execute PENDING orders one at a time inside short transactions."""
        with self.engine.begin() as connection:
            row = connection.execute(select(execution_order).where(
                execution_order.c.status == "PENDING",
            ).order_by(execution_order.c.created_at).limit(1)
            .with_for_update(skip_locked=True)).mappings().first()
            if row is None:
                return False
            claimed = dict(row)
            connection.execute(update(execution_order).where(
                execution_order.c.id == row["id"],
            ).values(status="PLACING", updated_at=utc_now()))
        request = OrderRequest.model_validate(loads(claimed["detail_json"]))
        config = next(iter(self.config_view(claimed["account_id"])))
        try:
            if config["mode"] == "LIVE":
                credentials = self.accounts.credentials(claimed["account_id"])
                broker_id = self.orders.place_order(credentials, request,
                                                    claimed["correlation_id"])
                status, intent_status = "WORKING", "WORKING"
            else:
                broker_id, status, intent_status = None, "SIMULATED", "FILLED"
        except DomainError:
            broker_id, status, intent_status = None, "FAILED", "FAILED"
        with self.engine.begin() as connection:
            if intent_status == "FILLED":
                self._record_fill(connection, claimed, request, broker_fill_id=None,
                                  price=request.limit_price, charges=Decimal(0))
            connection.execute(update(execution_order).where(
                execution_order.c.id == claimed["id"],
            ).values(status=status, broker_order_id=broker_id, updated_at=utc_now()))
            connection.execute(update(intent).where(
                intent.c.id == claimed["intent_id"],
            ).values(status=intent_status, broker_order_id=broker_id))
            if intent_status == "FAILED":
                publish(connection, self.settings, "ERROR", "Order placement failed",
                        "Order " + claimed["correlation_id"]
                        + " could not be placed; check broker connectivity and limits.")
        return True

    def _poll_live_accounts(self) -> bool:
        """Refresh working orders and ingest fills for each live-configured account."""
        worked = False
        for config in self.config_view():
            if config["mode"] != "LIVE":
                continue
            try:
                credentials = self.accounts.credentials(config["accountId"])
            except DomainError:
                continue
            try:
                broker_orders = self.orders.orders(credentials)
                broker_trades = self.orders.trades(credentials)
            except DomainError:
                continue
            worked = True
            with self.engine.begin() as connection:
                self._sync_orders(connection, config["accountId"], broker_orders)
                for trade in broker_trades:
                    self._ingest_trade(connection, config["accountId"], trade,
                                       alert_on_unknown=True)
        return worked

    def _sync_orders(self, connection: Connection, account_id: str,
                     broker_orders: list[dict]) -> None:
        """Map broker order states onto stored orders without inventing fills."""
        mapping = {}
        for item in broker_orders:
            order_id = item.get("order_id") or item.get("orderId")
            if order_id:
                mapping[str(order_id)] = item
        for row in connection.execute(select(execution_order).where(
                execution_order.c.account_id == account_id,
                execution_order.c.status == "WORKING")).mappings():
            broker = mapping.get(row["broker_order_id"])
            if broker is None:
                continue
            raw = (broker.get("status") or broker.get("orderStatus") or "").upper()
            final = {"COMPLETE": ("COMPLETE", "FILLED"), "FILLED": ("COMPLETE", "FILLED"),
                     "TRADED": ("COMPLETE", "FILLED"),
                     "REJECTED": ("REJECTED", "REJECTED"),
                     "CANCELLED": ("CANCELLED", "CANCELLED")}.get(raw)
            if final is None:
                continue
            order_status, intent_status = final
            connection.execute(update(execution_order).where(
                execution_order.c.id == row["id"],
            ).values(status=order_status, updated_at=utc_now()))
            connection.execute(update(intent).where(
                intent.c.id == row["intent_id"],
            ).values(status=intent_status))

    def _record_fill(self, connection: Connection, order_row: dict, request: OrderRequest,
                     broker_fill_id: str | None, price: Decimal, charges: Decimal) -> None:
        """Insert one attributed fill; broker fill identity deduplicates real fills."""
        connection.execute(insert(fill).values(
            id=str(uuid4()), account_id=order_row["account_id"],
            intent_id=order_row["intent_id"],
            broker_fill_id=broker_fill_id or "sim-" + uuid4().hex,
            strategy_id=request.strategy_id, instrument_id=request.symbol,
            product=request.product, side=request.side, quantity=request.quantity,
            price=price, charges=charges, traded_at=utc_now(),
        ))

    def _ingest_trade(self, connection: Connection, owner: dict | str, trade: dict,
                      alert_on_unknown: bool) -> int:
        """Store a broker trade once; unmapped trades become Unassigned fills."""
        account_id = owner if isinstance(owner, str) else owner["id"]
        broker = owner["broker"] if isinstance(owner, dict) else None
        if broker == "ZERODHA" or (broker is None and trade.get("trade_id")):
            fill_id, order_id = trade.get("trade_id"), trade.get("order_id")
            symbol = trade.get("tradingsymbol", "")
            side = (trade.get("transaction_type") or "").upper()
            quantity, price = trade.get("quantity"), trade.get("price")
            product = "UNKNOWN"
        else:
            fill_id = trade.get("exchangeTradeId") or trade.get("tradeId")
            order_id = trade.get("orderId")
            symbol = str(trade.get("securityId", ""))
            side = (trade.get("transactionType") or "").upper()
            quantity, price = trade.get("tradedQuantity"), trade.get("tradedPrice")
            product = trade.get("productType", "UNKNOWN")
        if not fill_id or side not in {"BUY", "SELL"} or not quantity or not price:
            return 0
        exists = connection.execute(select(fill.c.id).where(
            fill.c.account_id == account_id, fill.c.broker_fill_id == str(fill_id),
        )).first()
        if exists:
            return 0
        order_row = connection.execute(select(execution_order).where(
            execution_order.c.account_id == account_id,
            execution_order.c.broker_order_id == str(order_id or ""),
        )).mappings().first()
        intent_row = connection.execute(select(intent).where(
            intent.c.id == order_row["intent_id"],
        )).mappings().first() if order_row else None
        connection.execute(insert(fill).values(
            id=str(uuid4()), account_id=account_id,
            intent_id=order_row["intent_id"] if order_row else None,
            broker_fill_id=str(fill_id),
            strategy_id=intent_row["strategy_id"] if intent_row else None,
            instrument_id=str(symbol), product=product, side=side,
            quantity=int(quantity), price=Decimal(str(price)), charges=Decimal(0),
            traded_at=utc_now(),
        ))
        if order_row is None and alert_on_unknown:
            publish(connection, self.settings, "WARN", "Unassigned broker fill",
                    "A broker trade not linked to a bot order was imported for account "
                    + account_id + "; verify external orders before attributing P&L.")
        return 1 if order_row is None else 0
