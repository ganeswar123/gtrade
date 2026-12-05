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

class WalkForwardEngineTest {
    @Test void testWindowsNeverOverlapAndFutureDataCannotAffectEarlierSelection() {
        var engine = new WalkForwardEngine(new OptimizationEngine(new BacktestEngine()));
        var config = new BacktestConfig(new StrategySpec(StrategySpec.Kind.EMA_CROSSOVER,1,2,15),new BigDecimal("1000"),1,1,
                BigDecimal.ZERO,BigDecimal.ZERO,BigDecimal.ZERO,BigDecimal.ZERO,BigDecimal.ZERO);
        var selection = new OptimizationEngine.Request(config,List.of(1,2),List.of(3,4),OptimizationEngine.Search.GRID,4,7,40,80,5,1,30);
        var request = new WalkForwardEngine.Request(selection,20,2);
        var bars = IntStream.range(0,125).mapToObj(i -> {
            var price = BigDecimal.valueOf(10 + (i % 8 < 4 ? i % 4 : 4 - i % 4));
            return new Candle(Instant.parse("2025-01-06T03:45:00Z").plusSeconds(i*60L),price,price,price,price,100);
        }).toList();
        var result = engine.run(bars,request,()->false);
        assertThat(result.folds()).hasSize(2);
        assertThat(result.folds().get(0).testEnd()).isBefore(result.folds().get(1).testStart());
        assertThat(result.holdout().equity()).hasSize(40);
        assertThat(result.holdout().netPnl()).isEqualByComparingTo(result.folds().stream()
                .map(f -> f.study().holdout().netPnl()).reduce(BigDecimal.ZERO,BigDecimal::add));
        assertThat(result).isEqualTo(engine.run(bars,request,()->false));
        assertThatThrownBy(() -> engine.run(bars.subList(0,110),request,()->false)).hasMessageContaining("cannot cover");
    }
}
