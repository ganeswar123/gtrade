package in.tradebot.backtest;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.List;

public record BacktestResult(String engineVersion, BigDecimal netPnl, BigDecimal endingEquity,
                             BigDecimal maxDrawdown, int tradeCount, BigDecimal winRate,
                             BigDecimal profitFactor, List<Trade> trades, List<EquityPoint> equity,
                             List<String> assumptions) {
    public record Trade(Instant entryTime, Instant exitTime, BigDecimal entryPrice, BigDecimal exitPrice,
                        int quantity, BigDecimal charges, BigDecimal netPnl, String reason) {}
    public record EquityPoint(Instant time, BigDecimal value) {}
}
