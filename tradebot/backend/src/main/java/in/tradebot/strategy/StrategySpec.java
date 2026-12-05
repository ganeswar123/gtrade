package in.tradebot.strategy;

public record StrategySpec(Kind kind, int fastPeriod, int slowPeriod, int openingRangeMinutes) {
    public enum Kind { EMA_CROSSOVER, OPENING_RANGE_BREAKOUT, OPTIONS_SPREAD }
    public StrategySpec {
        if (kind == null) throw new IllegalArgumentException("Strategy kind is required");
        if (kind == Kind.EMA_CROSSOVER && (fastPeriod < 1 || slowPeriod <= fastPeriod || slowPeriod > 500)) {
            throw new IllegalArgumentException("EMA periods must satisfy 1 <= fast < slow <= 500");
        }
        if (openingRangeMinutes < 1 || openingRangeMinutes > 180) {
            throw new IllegalArgumentException("Opening range must be between 1 and 180 minutes");
        }
    }
}
