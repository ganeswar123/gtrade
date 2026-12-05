package in.tradebot.historical;

import java.time.LocalDate;

public record HistoricalRequest(String accountId, String label, String instrumentId, String segment,
                                String instrumentType, int intervalMinutes, LocalDate from, LocalDate to,
                                int lotSize, boolean metadataVerified, boolean acceptUnadjustedPrices) {
    public HistoricalRequest {
        if (accountId == null || label == null || label.isBlank() || label.length() > 200
                || instrumentId == null || !instrumentId.matches("[0-9]{1,20}")
                || segment == null || !segment.matches("[A-Z_]{1,30}") || instrumentType == null
                || !instrumentType.matches("[A-Z_]{1,30}") || from == null || to == null || from.isAfter(to)
                || to.isAfter(LocalDate.now(java.time.ZoneId.of("Asia/Kolkata")).minusDays(1))
                || java.time.temporal.ChronoUnit.DAYS.between(from, to) > 366 || lotSize < 1) {
            throw new IllegalArgumentException("Invalid history request; use completed days and at most 366 days per dataset");
        }
        if (!metadataVerified || !acceptUnadjustedPrices) {
            throw new IllegalArgumentException("Verify historical lot/instrument metadata and explicitly accept unadjusted-price limitations");
        }
        if (!instrumentType.equals("EQUITY")) {
            throw new IllegalArgumentException("F&O history is blocked until point-in-time exact-contract metadata and coverage are verified; only EQUITY is enabled");
        }
        if (!java.util.Set.of(1, 3, 5, 10, 15, 30, 60).contains(intervalMinutes)) {
            throw new IllegalArgumentException("Unsupported candle interval");
        }
    }
}
