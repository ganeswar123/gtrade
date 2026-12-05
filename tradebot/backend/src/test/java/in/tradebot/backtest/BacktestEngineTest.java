package in.tradebot.backtest;

import in.tradebot.historical.Candle;
import in.tradebot.strategy.StrategySpec;
import java.math.BigDecimal;
import java.time.Instant;
import java.util.List;
import org.junit.jupiter.api.Test;
import static org.assertj.core.api.Assertions.*;

class BacktestEngineTest {
    private final BacktestEngine engine = new BacktestEngine();

    @Test
    void closeSignalFillsOnlyAtFollowingOpenAndRunIsDeterministic() {
        var bars = List.of(bar(0, 10, 10), bar(1, 9, 9), bar(2, 12, 12), bar(3, 15, 16), bar(4, 17, 18));
        var config = config(new StrategySpec(StrategySpec.Kind.EMA_CROSSOVER, 1, 2, 15));
        var result = engine.run(bars, config, () -> false);
        assertThat(result.trades()).hasSize(1);
        assertThat(result.trades().get(0).entryTime()).isEqualTo(bars.get(3).time());
        assertThat(result.trades().get(0).entryPrice()).isEqualByComparingTo("15");
        assertThat(result.netPnl()).isEqualByComparingTo("3");
        assertThat(engine.run(bars, config, () -> false)).isEqualTo(result);
    }

    @Test
    void bothStopAndTargetUsesConservativeStopAndGapUsesOpen() {
        var spec = new StrategySpec(StrategySpec.Kind.EMA_CROSSOVER, 1, 2, 15);
        var config = new BacktestConfig(spec, new BigDecimal("1000"), 1, 1, new BigDecimal("0.05"),
                new BigDecimal("0.05"), BigDecimal.ZERO, BigDecimal.ZERO, BigDecimal.ZERO);
        var bars = List.of(bar(0, 10, 10), bar(1, 9, 9), bar(2, 12, 12),
                new Candle(time(3), new BigDecimal("10"), new BigDecimal("12"), new BigDecimal("8"), new BigDecimal("11"), 100));
        var result = engine.run(bars, config, () -> false);
        assertThat(result.trades().get(0).exitPrice()).isEqualByComparingTo("9.5");
        assertThat(result.trades().get(0).reason()).isEqualTo("STOP");
    }

    @Test
    void noFutureBarCanChangeEarlierSignals() {
        var bars = List.of(bar(0, 10, 10), bar(1, 9, 9), bar(2, 12, 12), bar(3, 15, 16), bar(4, 17, 18));
        var config = config(new StrategySpec(StrategySpec.Kind.EMA_CROSSOVER, 1, 2, 15));
        var changed = List.of(bars.get(0), bars.get(1), bars.get(2), bars.get(3), bar(4, 30, 50));
        assertThat(engine.run(bars, config, () -> false).trades().get(0).entryTime())
                .isEqualTo(engine.run(changed, config, () -> false).trades().get(0).entryTime());
    }

    @Test
    void invalidParametersAndUnsupportedOptionsFailClosed() {
        assertThatThrownBy(() -> config(new StrategySpec(StrategySpec.Kind.EMA_CROSSOVER, 5, 2, 15)))
                .isInstanceOf(IllegalArgumentException.class);
        var spec = new StrategySpec(StrategySpec.Kind.OPTIONS_SPREAD, 1, 2, 15);
        assertThatThrownBy(() -> engine.run(List.of(bar(0, 10, 10), bar(1, 11, 11)), config(spec), () -> false))
                .isInstanceOf(IllegalArgumentException.class).hasMessageContaining("exact-contract");
    }

    @Test
    void cancellationDoesNotReturnPartialSuccess() {
        assertThatThrownBy(() -> engine.run(List.of(bar(0, 10, 10), bar(1, 11, 11)),
                config(new StrategySpec(StrategySpec.Kind.EMA_CROSSOVER, 1, 2, 15)), () -> true))
                .isInstanceOf(java.util.concurrent.CancellationException.class);
    }

    @Test
    void exitRemainsPendingAcrossAnIlliquidBar() {
        var bars = List.of(bar(0,10,10), bar(1,9,9), bar(2,12,12), bar(3,13,9),
                new Candle(time(4), new BigDecimal("8"), new BigDecimal("8"), new BigDecimal("8"), new BigDecimal("8"), 0), bar(5,7,7));
        var result = engine.run(bars, config(new StrategySpec(StrategySpec.Kind.EMA_CROSSOVER,1,2,15)), () -> false);
        assertThat(result.trades()).hasSize(1);
        assertThat(result.trades().get(0).exitTime()).isEqualTo(time(5));
        assertThat(result.trades().get(0).exitPrice()).isEqualByComparingTo("7");
    }

    @Test
    void feesAndSlippageReduceReturnsAndInsufficientCapitalPreventsEntry() {
        var bars = List.of(bar(0,10,10),bar(1,9,9),bar(2,12,12),bar(3,15,16),bar(4,17,18));
        var spec = new StrategySpec(StrategySpec.Kind.EMA_CROSSOVER,1,2,15);
        var paid = new BacktestConfig(spec,new BigDecimal("1000"),1,1,BigDecimal.ZERO,BigDecimal.ZERO,
                new BigDecimal("5"),new BigDecimal("10"),BigDecimal.ONE);
        assertThat(engine.run(bars,paid,()->false).netPnl()).isLessThan(new BigDecimal("1"));
        var poor = new BacktestConfig(spec,BigDecimal.ONE,1,1,BigDecimal.ZERO,BigDecimal.ZERO,BigDecimal.ZERO,BigDecimal.ZERO,BigDecimal.ZERO);
        assertThat(engine.run(bars,poor,()->false).trades()).isEmpty();
    }

    static BacktestConfig config(StrategySpec spec) {
        return new BacktestConfig(spec, new BigDecimal("1000"), 1, 1, BigDecimal.ZERO,
                BigDecimal.ZERO, BigDecimal.ZERO, BigDecimal.ZERO, BigDecimal.ZERO);
    }

    static Instant time(int minute) { return Instant.parse("2025-01-06T03:45:00Z").plusSeconds(minute * 60L); }
    static Candle bar(int minute, int open, int close) {
        return new Candle(time(minute), BigDecimal.valueOf(open), BigDecimal.valueOf(Math.max(open, close)),
                BigDecimal.valueOf(Math.min(open, close)), BigDecimal.valueOf(close), 1000);
    }
}
