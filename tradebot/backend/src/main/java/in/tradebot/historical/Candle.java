package in.tradebot.historical;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.Objects;

public record Candle(Instant time, BigDecimal open, BigDecimal high, BigDecimal low, BigDecimal close, long volume) {
    public Candle {
        Objects.requireNonNull(time, "Candle time is required");
        if (open == null || high == null || low == null || close == null
                || low.signum() <= 0 || high.compareTo(low) < 0 || open.compareTo(low) < 0
                || close.compareTo(low) < 0 || open.compareTo(high) > 0 || close.compareTo(high) > 0 || volume < 0) {
            throw new IllegalArgumentException("Invalid OHLC or volume");
        }
    }
}
