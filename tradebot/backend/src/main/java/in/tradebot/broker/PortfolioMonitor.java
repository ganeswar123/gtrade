package in.tradebot.broker;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import in.tradebot.account.AccountRepository;
import in.tradebot.alert.AlertPublisher;
import jakarta.annotation.PreDestroy;
import java.math.BigDecimal;
import java.net.URI;
import java.net.http.HttpRequest;
import java.sql.Timestamp;
import java.time.Duration;
import java.time.Instant;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.ArrayBlockingQueue;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.ThreadPoolExecutor;
import java.util.concurrent.TimeUnit;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Service;
import org.springframework.transaction.support.TransactionTemplate;
import org.springframework.transaction.PlatformTransactionManager;

@Service
public class PortfolioMonitor {
    public record Position(String instrumentId, String symbol, String segment, String product, int quantity,
                           BigDecimal realized, BigDecimal unrealized, BigDecimal brokerPnl, String strategy) {}
    public record Snapshot(String accountId, String accountName, String broker, Instant fetchedAt, Instant checkedAt,
                           List<Position> positions, BigDecimal positionPnl, String error, boolean stale, boolean monitoringEnabled) {}
    private final AccountRepository accounts;
    private final BrokerHttp http;
    private final JdbcClient jdbc;
    private final ObjectMapper mapper;
    private final AlertPublisher alerts;
    private final TransactionTemplate transaction;
    private final Set<String> inFlight = ConcurrentHashMap.newKeySet();
    private final Map<String, Instant> lastRequest = new ConcurrentHashMap<>();
    private final ThreadPoolExecutor workers = new ThreadPoolExecutor(2, 2, 0, TimeUnit.SECONDS,
            new ArrayBlockingQueue<>(16), runnable -> {
                var thread = new Thread(runnable, "portfolio-monitor");
                thread.setDaemon(true);
                return thread;
            });

    public PortfolioMonitor(AccountRepository accounts, BrokerHttp http, JdbcClient jdbc, ObjectMapper mapper,
                            AlertPublisher alerts, PlatformTransactionManager transactions) {
        this.accounts = accounts;
        this.http = http;
        this.jdbc = jdbc;
        this.mapper = mapper;
        this.alerts = alerts;
        this.transaction = new TransactionTemplate(transactions);
    }

    @PreDestroy
    void shutdown() { workers.shutdownNow(); }

    public List<Snapshot> list() {
        return accounts.list().stream().map(account -> {
            var stored = load(account.id());
            boolean enabled = monitoringEnabled(account.id());
            if (stored == null) return new Snapshot(account.id(), account.name(), account.broker().name(), null, null,
                    List.of(), null, "No broker position snapshot yet", true, enabled);
            return new Snapshot(account.id(), account.name(), account.broker().name(), stored.fetchedAt(), stored.checkedAt(),
                    stored.positions(), stored.positionPnl(), stored.error(), !account.authenticated() || stored.error() != null
                            || stored.fetchedAt() == null || stored.fetchedAt().isBefore(Instant.now().minusSeconds(15)), enabled);
        }).toList();
    }

    public void setMonitoring(String id, boolean enabled) {
        var account = accounts.find(id);
        if (enabled && !account.authenticated()) throw new IllegalStateException("Connect a valid broker session before enabling monitoring");
        jdbc.sql("update broker_account set monitoring_enabled=? where id=?").params(enabled, id).update();
        if (enabled) refresh(id);
    }

    public void refresh(String id) {
        accounts.find(id);
        if (!inFlight.add(id)) return;
        var previous = lastRequest.get(id);
        if (previous != null && previous.plusSeconds(5).isAfter(Instant.now())) {
            inFlight.remove(id);
            return;
        }
        lastRequest.put(id, Instant.now());
        try {
            workers.execute(() -> {
                try { fetch(id); }
                finally { inFlight.remove(id); }
            });
        } catch (java.util.concurrent.RejectedExecutionException exception) {
            inFlight.remove(id);
            throw new IllegalStateException("Portfolio monitoring queue is full");
        }
    }

    @Scheduled(fixedDelay = 5000)
    void poll() {
        for (String id : jdbc.sql("select id from broker_account where monitoring_enabled=true").query(String.class).list()) {
            try { refresh(id); }
            catch (IllegalStateException exception) { return; }
        }
    }

    private void fetch(String id) {
        var account = accounts.find(id);
        var previous = load(id);
        Snapshot next;
        try {
            var credentials = accounts.credentials(id, true);
            boolean kite = account.broker() == AccountRepository.Broker.ZERODHA;
            var request = HttpRequest.newBuilder(URI.create(kite ? "https://api.kite.trade/portfolio/positions" : "https://api.dhan.co/v2/positions"))
                    .timeout(Duration.ofSeconds(15));
            if (kite) request.header("X-Kite-Version", "3").header("Authorization", "token " + credentials.apiKey() + ":" + credentials.token());
            else request.header("access-token", credentials.token()).header("client-id", account.clientId());
            var positions = parsePositions(account.broker(), http.send(request.GET().build()));
            var total = positions.stream().map(Position::brokerPnl).reduce(BigDecimal.ZERO, BigDecimal::add);
            next = new Snapshot(id, account.name(), account.broker().name(), Instant.now(), Instant.now(), positions, total, null, false, monitoringEnabled(id));
        } catch (RuntimeException exception) {
            String error = account.authenticated() ? "Broker snapshot unavailable; check session, permissions and connectivity" : "Broker session expired or disconnected";
            next = new Snapshot(id, account.name(), account.broker().name(), previous == null ? null : previous.fetchedAt(), Instant.now(),
                    previous == null ? List.of() : previous.positions(), previous == null ? null : previous.positionPnl(), error, true, monitoringEnabled(id));
        }
        save(next);
        if (next.error() != null && (previous == null || !next.error().equals(previous.error()))) {
            alerts.publish("WARN", "Broker position monitoring unavailable", account.name() + ": " + next.error() + ". Previously shown values are stale.");
        } else if (next.error() == null && previous != null && previous.error() != null) {
            alerts.publish("INFO", "Broker position monitoring restored", account.name() + ": position snapshots are available again.");
        }
    }

    private boolean monitoringEnabled(String id) {
        return jdbc.sql("select monitoring_enabled from broker_account where id=?").param(id).query(Boolean.class).single();
    }

    private Snapshot load(String id) {
        var stored = jdbc.sql("select snapshot_json from portfolio_snapshot where account_id=?").param(id).query(String.class).optional();
        if (stored.isEmpty()) return null;
        try { return mapper.readValue(stored.get(), Snapshot.class); }
        catch (java.io.IOException exception) { throw new IllegalStateException("Stored portfolio snapshot cannot be read"); }
    }

    private void save(Snapshot snapshot) {
        try {
            String json = mapper.writeValueAsString(snapshot);
            transaction.executeWithoutResult(ignored -> {
                int changed = jdbc.sql("update portfolio_snapshot set snapshot_json=?,fetched_at=? where account_id=?")
                        .params(json, Timestamp.from(snapshot.checkedAt()), snapshot.accountId()).update();
                if (changed == 0) jdbc.sql("insert into portfolio_snapshot(account_id,snapshot_json,fetched_at) values (?,?,?)")
                        .params(snapshot.accountId(), json, Timestamp.from(snapshot.checkedAt())).update();
            });
        } catch (com.fasterxml.jackson.core.JsonProcessingException exception) {
            throw new IllegalStateException("Cannot persist portfolio snapshot");
        }
    }

    static List<Position> parsePositions(AccountRepository.Broker broker, JsonNode response) {
        boolean kite = broker == AccountRepository.Broker.ZERODHA;
        var array = kite ? response.path("data").path("net") : response;
        if (!array.isArray()) throw new IllegalStateException("Unexpected broker position response");
        var result = new ArrayList<Position>();
        for (var row : array) {
            var realized = number(row, kite ? "realised" : "realizedProfit");
            var unrealized = number(row, kite ? "unrealised" : "unrealizedProfit");
            var pnl = kite ? number(row, "pnl") : realized.add(unrealized);
            String quantityKey = kite ? "quantity" : "netQty";
            if (!row.path(quantityKey).canConvertToInt()) throw new IllegalStateException("Missing broker position quantity");
            String symbol = row.path(kite ? "tradingsymbol" : "tradingSymbol").asText();
            String instrument = row.path(kite ? "instrument_token" : "securityId").asText();
            if (symbol.isBlank() || instrument.isBlank()) throw new IllegalStateException("Missing broker instrument identity");
            result.add(new Position(instrument, symbol, row.path(kite ? "exchange" : "exchangeSegment").asText(),
                    row.path(kite ? "product" : "productType").asText(), row.path(quantityKey).asInt(), realized, unrealized, pnl, "UNASSIGNED"));
        }
        return List.copyOf(result);
    }

    private static BigDecimal number(JsonNode node, String field) {
        if (!node.path(field).isNumber()) throw new IllegalStateException("Missing broker position P&L field");
        return node.path(field).decimalValue();
    }
}
