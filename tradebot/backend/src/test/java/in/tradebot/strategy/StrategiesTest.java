package in.tradebot.strategy;

import in.tradebot.historical.Candle;
import java.math.BigDecimal;
import java.time.Instant;
import org.junit.jupiter.api.Test;
import static org.assertj.core.api.Assertions.*;

class StrategiesTest {
    private Candle bar(String time, int price) {
        var value = BigDecimal.valueOf(price);
        return new Candle(Instant.parse(time),value,value,value,value,100);
    }
    @Test void openingRangeRequiresObservedOpenAndOnlyOneEntryPerSession() {
        var strategy = Strategies.create(new StrategySpec(StrategySpec.Kind.OPENING_RANGE_BREAKOUT,1,2,15));
        assertThat(strategy.onClosedBar(bar("2025-01-06T03:45:00Z",100),false)).isEqualTo(Strategy.Signal.HOLD);
        assertThat(strategy.onClosedBar(bar("2025-01-06T03:59:00Z",101),false)).isEqualTo(Strategy.Signal.HOLD);
        assertThat(strategy.onClosedBar(bar("2025-01-06T04:00:00Z",102),false)).isEqualTo(Strategy.Signal.ENTER_LONG);
        assertThat(strategy.onClosedBar(bar("2025-01-06T04:01:00Z",103),false)).isEqualTo(Strategy.Signal.HOLD);
        assertThat(strategy.onClosedBar(bar("2025-01-06T09:45:00Z",104),true)).isEqualTo(Strategy.Signal.EXIT);
        assertThat(strategy.onClosedBar(bar("2025-01-07T04:00:00Z",200),false)).isEqualTo(Strategy.Signal.HOLD);
    }
}
