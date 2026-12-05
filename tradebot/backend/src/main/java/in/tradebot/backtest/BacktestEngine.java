package in.tradebot.backtest;

import in.tradebot.historical.Candle;
import in.tradebot.strategy.Strategies;
import in.tradebot.strategy.Strategy;
import in.tradebot.strategy.StrategySpec;
import java.math.BigDecimal;
import java.math.RoundingMode;
import java.time.Instant;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.CancellationException;
import java.util.function.BooleanSupplier;
import org.springframework.stereotype.Component;

@Component
public class BacktestEngine {
    public BacktestResult run(List<Candle> bars, BacktestConfig config, BooleanSupplier cancelled) {
        if (bars == null || bars.size() < 2) throw new IllegalArgumentException("At least two bars are required");
        for (int i = 1; i < bars.size(); i++) {
            if (!bars.get(i).time().isAfter(bars.get(i - 1).time())) {
                throw new IllegalArgumentException("Bars must have strictly increasing timestamps");
            }
        }
        Strategy strategy = Strategies.create(config.strategy());
        var state = new State(config);
        var pending = Strategy.Signal.HOLD;
        var points = new ArrayList<BacktestResult.EquityPoint>();
        BigDecimal peak = config.initialCapital();
        BigDecimal drawdown = BigDecimal.ZERO;
        for (int i = 0; i < bars.size(); i++) {
            if (cancelled.getAsBoolean() || Thread.currentThread().isInterrupted()) throw new CancellationException();
            var bar = bars.get(i);
            boolean sameDay = i == 0 || bars.get(i - 1).time().atZone(Strategies.EXCHANGE_ZONE).toLocalDate()
                    .equals(bar.time().atZone(Strategies.EXCHANGE_ZONE).toLocalDate());
            boolean intraday = config.strategy().kind() == StrategySpec.Kind.OPENING_RANGE_BREAKOUT;
            if (bar.volume() > 0 && (!intraday || sameDay)) {
                if (pending == Strategy.Signal.EXIT && state.inPosition()) state.exit(bar.time(), bar.open(), "SIGNAL");
                if (pending == Strategy.Signal.ENTER_LONG && !state.inPosition()) state.enter(bar);
            }
            if (bar.volume() > 0 || intraday && !sameDay || pending == Strategy.Signal.ENTER_LONG) {
                pending = Strategy.Signal.HOLD;
            }
            if (state.inPosition() && bar.volume() > 0) {
                var stop = state.entry.multiply(BigDecimal.ONE.subtract(config.stopFraction()));
                var target = state.entry.multiply(BigDecimal.ONE.add(config.targetFraction()));
                if (config.stopFraction().signum() > 0 && bar.low().compareTo(stop) <= 0) {
                    state.exit(bar.time(), bar.open().min(stop), "STOP");
                } else if (config.targetFraction().signum() > 0 && bar.high().compareTo(target) >= 0) {
                    state.exit(bar.time(), target, "TARGET");
                }
            }
            var signal = strategy.onClosedBar(bar, state.inPosition());
            if (signal != Strategy.Signal.HOLD) pending = signal;
            boolean dayEnd = i + 1 == bars.size() || !bar.time().atZone(Strategies.EXCHANGE_ZONE).toLocalDate()
                    .equals(bars.get(i + 1).time().atZone(Strategies.EXCHANGE_ZONE).toLocalDate());
            if (state.inPosition() && intraday && dayEnd && bar.volume() == 0) {
                throw new IllegalArgumentException("ORB cannot liquidate at an illiquid session end; run is incomplete");
            }
            if (state.inPosition() && bar.volume() > 0 && (i + 1 == bars.size() || intraday && dayEnd)) {
                state.exit(bar.time(), bar.close(), i + 1 == bars.size() ? "END_OF_RUN" : "SESSION_END");
            }
            var equity = state.cash.add(state.inPosition() ? bar.close().multiply(BigDecimal.valueOf(config.quantity())) : BigDecimal.ZERO);
            peak = peak.max(equity);
            if (peak.signum() > 0) drawdown = drawdown.max(peak.subtract(equity).divide(peak, 10, RoundingMode.HALF_UP));
            points.add(new BacktestResult.EquityPoint(bar.time(), equity));
        }
        if (state.inPosition()) throw new IllegalArgumentException("No liquid final bar available for the configured end-of-run liquidation");
        BigDecimal gains = BigDecimal.ZERO;
        BigDecimal losses = BigDecimal.ZERO;
        int wins = 0;
        for (var trade : state.trades) {
            if (trade.netPnl().signum() > 0) { gains = gains.add(trade.netPnl()); wins++; }
            else losses = losses.add(trade.netPnl().abs());
        }
        var winRate = state.trades.isEmpty() ? null : BigDecimal.valueOf(wins).divide(BigDecimal.valueOf(state.trades.size()), 10, RoundingMode.HALF_UP);
        var profitFactor = losses.signum() == 0 ? null : gains.divide(losses, 10, RoundingMode.HALF_UP);
        return new BacktestResult("bar-engine-1", state.cash.subtract(config.initialCapital()), state.cash,
                drawdown, state.trades.size(), winRate, profitFactor, List.copyOf(state.trades), List.copyOf(points),
                List.of("Long-only, fully cash-funded individual contracts; no leverage or short-selling simulation",
                        "Closed-bar signals: entries attempt the next bar open and expire if illiquid; exits wait for a liquid open", 
                        "All fills include configured adverse slippage; final close liquidation is an explicit simulation assumption",
                        "Stop wins ambiguous stop/target candles; gaps can exceed the stop; target gaps fill at target",
                        "Costs are explicit estimates, not finalized broker taxes/charges",
                        "Positive bar volume does not guarantee liquidity; zero-volume bars cannot fill",
                        "Open positions liquidate at final liquid close; ORB positions also close at session end",
                        "Corporate actions, historical margins and contract rolls require separately verified coverage"));
    }

    private static final class State {
        private final BacktestConfig config;
        private BigDecimal cash;
        private BigDecimal entry;
        private BigDecimal entryCharge;
        private Instant entryTime;
        private final List<BacktestResult.Trade> trades = new ArrayList<>();

        State(BacktestConfig config) { this.config = config; cash = config.initialCapital(); }
        boolean inPosition() { return entry != null; }
        BigDecimal price(BigDecimal raw, boolean buy) {
            var fraction = config.slippageBps().movePointLeft(4);
            return raw.multiply(buy ? BigDecimal.ONE.add(fraction) : BigDecimal.ONE.subtract(fraction));
        }
        BigDecimal charge(BigDecimal value) { return value.multiply(config.chargeBps().movePointLeft(4)).add(config.fixedChargePerOrder()); }
        void enter(Candle bar) {
            var fill = price(bar.open(), true);
            var value = fill.multiply(BigDecimal.valueOf(config.quantity()));
            var cost = charge(value);
            if (value.add(cost).compareTo(cash) > 0) return;
            entry = fill;
            entryCharge = cost;
            entryTime = bar.time();
            cash = cash.subtract(value).subtract(cost);
        }
        void exit(Instant time, BigDecimal raw, String reason) {
            var fill = price(raw, false);
            var value = fill.multiply(BigDecimal.valueOf(config.quantity()));
            var cost = charge(value);
            cash = cash.add(value).subtract(cost);
            var charges = entryCharge.add(cost);
            var pnl = fill.subtract(entry).multiply(BigDecimal.valueOf(config.quantity())).subtract(charges);
            trades.add(new BacktestResult.Trade(entryTime, time, entry, fill, config.quantity(), charges, pnl, reason));
            entry = null;
        }
    }
}
