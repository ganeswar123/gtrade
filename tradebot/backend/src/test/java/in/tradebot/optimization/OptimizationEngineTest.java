package in.tradebot.optimization;

import in.tradebot.backtest.*;
import in.tradebot.historical.Candle;
import in.tradebot.strategy.StrategySpec;
import java.math.BigDecimal;
import java.time.Instant;
import java.util.List;
import java.util.stream.IntStream;
import org.junit.jupiter.api.Test;
import static org.assertj.core.api.Assertions.*;

class OptimizationEngineTest {
    private final OptimizationEngine engine = new OptimizationEngine(new BacktestEngine());
    private final BacktestConfig base = new BacktestConfig(new StrategySpec(StrategySpec.Kind.EMA_CROSSOVER, 1, 2, 15),
            new BigDecimal("1000"), 1, 1, BigDecimal.ZERO, BigDecimal.ZERO, BigDecimal.ZERO, BigDecimal.ZERO, BigDecimal.ZERO);
    private List<Candle> bars(boolean alterHoldout) {
        return IntStream.range(0, 120).mapToObj(i -> {
            var value = BigDecimal.valueOf(10 + (i % 8 < 4 ? i % 4 : 4 - i % 4) + (alterHoldout && i >= 85 ? i : 0));
            return new Candle(Instant.parse("2025-01-06T03:45:00Z").plusSeconds(60L*i), value,value,value,value,100);
        }).toList();
    }
    private OptimizationEngine.Request request() {
        return new OptimizationEngine.Request(base, List.of(1,2), List.of(3,4), OptimizationEngine.Search.GRID, 4, 7, 40,80,5,1,30);
    }
    @Test void holdoutCannotAffectRankingAndReplayIsDeterministic() {
        var first = engine.run(bars(false), request(), () -> false);
        var changed = engine.run(bars(true), request(), () -> false);
        assertThat(first.selected()).isNotNull().isEqualTo(changed.selected());
        assertThat(first.candidates()).isEqualTo(changed.candidates());
        assertThat(first).isEqualTo(engine.run(bars(false), request(), () -> false));
    }
    @Test void invalidEmbargoAndExceededGridBudgetAreRejected() {
        assertThatThrownBy(() -> new OptimizationEngine.Request(base,List.of(1),List.of(10),OptimizationEngine.Search.GRID,1,1,40,80,2,1,30))
                .isInstanceOf(IllegalArgumentException.class);
        var overBudget = new OptimizationEngine.Request(base,List.of(1,2),List.of(3,4),OptimizationEngine.Search.GRID,1,1,40,80,5,1,30);
        assertThatThrownBy(() -> engine.run(bars(false), overBudget, () -> false)).hasMessageContaining("trial budget");
    }
}
