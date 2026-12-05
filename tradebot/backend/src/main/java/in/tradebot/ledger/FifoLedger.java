package in.tradebot.ledger;

import java.math.BigDecimal;
import java.math.MathContext;
import java.time.Instant;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;

public final class FifoLedger {
    public enum Side { BUY, SELL }
    public record Key(String accountId, String strategyId, String instrumentId, String product) {}
    public record Fill(String brokerFillId, Key key, Side side, int quantity, BigDecimal price, BigDecimal charges, Instant time) {
        public Fill {
            if (brokerFillId == null || key == null || side == null || quantity < 1 || price == null || price.signum() <= 0
                    || charges == null || charges.signum() < 0 || time == null) throw new IllegalArgumentException("Invalid ledger fill");
        }
    }
    public record Quote(BigDecimal price, Instant time) {}
    public record Position(Key key, int netQuantity, BigDecimal realized, BigDecimal unrealized,
                           BigDecimal charges, BigDecimal netPnl, boolean stale) {}
    private record Lot(int quantity, BigDecimal price) {}
    private FifoLedger() {}

    public static List<Position> calculate(List<Fill> input, Map<String, Quote> quotes, Instant now, long staleSeconds) {
        var groups = new HashMap<Key, List<Fill>>();
        var deduplicated = new HashMap<String, Fill>();
        for (var fill : input) {
            String identity = fill.key().accountId() + ":" + fill.brokerFillId();
            var existing = deduplicated.putIfAbsent(identity, fill);
            if (existing != null && !existing.equals(fill)) throw new IllegalArgumentException("Conflicting duplicate broker fill");
            if (existing == null) groups.computeIfAbsent(fill.key(), key -> new ArrayList<>()).add(fill);
        }
        var output = new ArrayList<Position>();
        for (var group : groups.entrySet()) {
            var lots = new ArrayDeque<Lot>();
            BigDecimal realized = BigDecimal.ZERO;
            BigDecimal charges = BigDecimal.ZERO;
            group.getValue().sort(Comparator.comparing(Fill::time).thenComparing(Fill::brokerFillId));
            for (var fill : group.getValue()) {
                int remaining = fill.side() == Side.BUY ? fill.quantity() : -fill.quantity();
                charges = charges.add(fill.charges());
                while (remaining != 0 && !lots.isEmpty() && Integer.signum(lots.peekFirst().quantity()) != Integer.signum(remaining)) {
                    var lot = lots.removeFirst();
                    int matched = Math.min(Math.abs(remaining), Math.abs(lot.quantity()));
                    realized = realized.add(fill.price().subtract(lot.price()).multiply(BigDecimal.valueOf((long) matched * Integer.signum(lot.quantity()))));
                    int rest = lot.quantity() - matched * Integer.signum(lot.quantity());
                    remaining += matched * Integer.signum(lot.quantity());
                    if (rest != 0) lots.addFirst(new Lot(rest, lot.price()));
                }
                if (remaining != 0) lots.addLast(new Lot(remaining, fill.price()));
            }
            int quantity = lots.stream().mapToInt(Lot::quantity).sum();
            var quote = quotes.get(group.getKey().instrumentId());
            boolean stale = quantity != 0 && (quote == null || quote.time().isBefore(now.minusSeconds(staleSeconds)) || quote.time().isAfter(now.plusSeconds(5)));
            BigDecimal unrealized = quantity == 0 ? BigDecimal.ZERO : quote == null ? null : lots.stream()
                    .map(lot -> quote.price().subtract(lot.price()).multiply(BigDecimal.valueOf(lot.quantity())))
                    .reduce(BigDecimal.ZERO, BigDecimal::add);
            output.add(new Position(group.getKey(), quantity, realized, unrealized, charges,
                    unrealized == null ? null : realized.add(unrealized).subtract(charges), stale));
        }
        output.sort(Comparator.comparing((Position p) -> p.key().accountId()).thenComparing(p -> p.key().instrumentId())
                .thenComparing(p -> p.key().strategyId() == null ? "" : p.key().strategyId()));
        return List.copyOf(output);
    }
}
