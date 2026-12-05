package in.tradebot.strategy;

import in.tradebot.historical.Candle;
import java.math.BigDecimal;
import java.math.MathContext;
import java.time.LocalDate;
import java.time.LocalTime;
import java.time.ZoneId;

public final class Strategies {
    public static final ZoneId EXCHANGE_ZONE = ZoneId.of("Asia/Kolkata");
    private Strategies() {}

    public static Strategy create(StrategySpec spec) {
        return switch (spec.kind()) {
            case EMA_CROSSOVER -> new Ema(spec.fastPeriod(), spec.slowPeriod());
            case OPENING_RANGE_BREAKOUT -> new OpeningRange(spec.openingRangeMinutes());
            case OPTIONS_SPREAD -> throw new IllegalArgumentException(
                    "Options spread requires synchronized exact-contract leg history; single-series backtests are blocked");
        };
    }

    private static final class Ema implements Strategy {
        private final int slow;
        private final BigDecimal fastAlpha;
        private final BigDecimal slowAlpha;
        private BigDecimal fastValue;
        private BigDecimal slowValue;
        private int count;

        Ema(int fast, int slow) {
            this.slow = slow;
            fastAlpha = BigDecimal.valueOf(2).divide(BigDecimal.valueOf(fast + 1L), MathContext.DECIMAL128);
            slowAlpha = BigDecimal.valueOf(2).divide(BigDecimal.valueOf(slow + 1L), MathContext.DECIMAL128);
        }

        public Signal onClosedBar(Candle candle, boolean inPosition) {
            boolean wasAbove = fastValue != null && fastValue.compareTo(slowValue) > 0;
            fastValue = update(fastValue, candle.close(), fastAlpha);
            slowValue = update(slowValue, candle.close(), slowAlpha);
            if (++count < slow) return Signal.HOLD;
            boolean above = fastValue.compareTo(slowValue) > 0;
            if (!inPosition && above && !wasAbove) return Signal.ENTER_LONG;
            if (inPosition && !above && wasAbove) return Signal.EXIT;
            return Signal.HOLD;
        }

        private BigDecimal update(BigDecimal previous, BigDecimal price, BigDecimal alpha) {
            return previous == null ? price : previous.add(alpha.multiply(price.subtract(previous), MathContext.DECIMAL128));
        }
    }

    private static final class OpeningRange implements Strategy {
        private final int minutes;
        private LocalDate day;
        private BigDecimal high;
        private boolean entered;
        private boolean observedOpen;

        OpeningRange(int minutes) { this.minutes = minutes; }

        public Signal onClosedBar(Candle candle, boolean inPosition) {
            var local = candle.time().atZone(EXCHANGE_ZONE);
            if (!local.toLocalDate().equals(day)) {
                day = local.toLocalDate();
                high = null;
                entered = false;
                observedOpen = false;
            }
            var time = local.toLocalTime();
            if (time.isBefore(LocalTime.of(9, 15))) return Signal.HOLD;
            if (time.equals(LocalTime.of(9, 15))) observedOpen = true;
            if (time.isBefore(LocalTime.of(9, 15).plusMinutes(minutes))) {
                high = high == null ? candle.high() : high.max(candle.high());
                return Signal.HOLD;
            }
            if (!time.isBefore(LocalTime.of(15, 15))) return inPosition ? Signal.EXIT : Signal.HOLD;
            if (!entered && !inPosition && observedOpen && high != null && candle.close().compareTo(high) > 0) {
                entered = true;
                return Signal.ENTER_LONG;
            }
            return Signal.HOLD;
        }
    }
}
