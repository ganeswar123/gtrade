package in.tradebot.risk;

import java.math.BigDecimal;
import java.time.Instant;
import java.time.LocalTime;
import java.time.ZoneId;
import java.util.ArrayList;
import java.util.List;

public final class RiskPolicy {
    public record Limits(int maxQuantity, BigDecimal maxOrderValue, BigDecimal maxExposure, BigDecimal maxDailyLoss, long maxQuoteAgeSeconds) {
        public Limits {
            if (maxQuantity < 1 || maxOrderValue == null || maxOrderValue.signum() <= 0 || maxExposure == null || maxExposure.signum() <= 0
                    || maxDailyLoss == null || maxDailyLoss.signum() <= 0 || maxQuoteAgeSeconds < 1 || maxQuoteAgeSeconds > 60) {
                throw new IllegalArgumentException("All risk budgets must be explicitly positive");
            }
        }
    }
    public record Context(boolean active, boolean authenticated, boolean reconciled, boolean tradingDayVerified,
                          int quantity, int lotSize, BigDecimal price, Instant quoteTime, BigDecimal availableFunds,
                          BigDecimal openExposure, BigDecimal pendingExposure, BigDecimal dailyPnl, Instant now) {}
    private RiskPolicy() {}
    public static List<String> violations(Limits limits, Context context) {
        var errors = new ArrayList<String>();
        if (!context.active()) errors.add("Trading is disabled");
        if (!context.authenticated()) errors.add("Broker session is not ready");
        if (!context.reconciled()) errors.add("Account reconciliation required");
        if (!context.tradingDayVerified()) errors.add("Exchange trading day not verified");
        if (context.quantity() < 1 || context.quantity() > limits.maxQuantity() || context.lotSize() < 1 || context.quantity() % context.lotSize() != 0) errors.add("Quantity/lot limit exceeded");
        if (context.price() == null || context.price().signum() <= 0 || context.availableFunds() == null || context.openExposure() == null
                || context.pendingExposure() == null || context.dailyPnl() == null || context.now() == null) {
            errors.add("Missing verified risk inputs");
            return List.copyOf(errors);
        }
        if (context.quoteTime() == null || context.quoteTime().isBefore(context.now().minusSeconds(limits.maxQuoteAgeSeconds()))
                || context.quoteTime().isAfter(context.now().plusSeconds(2))) errors.add("Price is stale or future-dated");
        var local = context.now().atZone(ZoneId.of("Asia/Kolkata"));
        if (local.getDayOfWeek().getValue() > 5 || local.toLocalTime().isBefore(LocalTime.of(9,15))
                || !local.toLocalTime().isBefore(LocalTime.of(15,20))) errors.add("Outside configured cash-equity entry window");
        var value = context.price().multiply(BigDecimal.valueOf(context.quantity()));
        if (value.compareTo(limits.maxOrderValue()) > 0) errors.add("Order value limit exceeded");
        if (value.add(context.openExposure().abs()).add(context.pendingExposure().abs()).compareTo(limits.maxExposure()) > 0) errors.add("Exposure including pending orders exceeds limit");
        if (value.add(context.pendingExposure().abs()).compareTo(context.availableFunds()) > 0) errors.add("Insufficient unreserved funds");
        if (context.dailyPnl().compareTo(limits.maxDailyLoss().negate()) <= 0) errors.add("Daily loss limit reached");
        return List.copyOf(errors);
    }
}
