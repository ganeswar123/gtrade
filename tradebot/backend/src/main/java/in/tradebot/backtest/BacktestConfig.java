package in.tradebot.backtest;

import in.tradebot.strategy.StrategySpec;
import java.math.BigDecimal;

public record BacktestConfig(StrategySpec strategy, BigDecimal initialCapital, int quantity, int lotSize,
                             BigDecimal stopFraction, BigDecimal targetFraction, BigDecimal slippageBps,
                             BigDecimal chargeBps, BigDecimal fixedChargePerOrder) {
    public BacktestConfig {
        if (strategy == null || initialCapital == null || initialCapital.signum() <= 0
                || quantity < 1 || quantity > 1000000 || lotSize < 1 || quantity % lotSize != 0) {
            throw new IllegalArgumentException("Valid capital, strategy and quantity in whole lots are required");
        }
        if (stopFraction == null || targetFraction == null || slippageBps == null || chargeBps == null
                || fixedChargePerOrder == null || stopFraction.signum() < 0 || stopFraction.compareTo(BigDecimal.ONE) >= 0
                || targetFraction.signum() < 0 || targetFraction.compareTo(BigDecimal.ONE) >= 0
                || slippageBps.signum() < 0 || slippageBps.compareTo(BigDecimal.valueOf(1000)) > 0
                || chargeBps.signum() < 0 || chargeBps.compareTo(BigDecimal.valueOf(1000)) > 0
                || fixedChargePerOrder.signum() < 0) {
            throw new IllegalArgumentException("Invalid stop, target, slippage or estimated charge assumptions");
        }
    }
}
