package in.tradebot.dashboard;

import java.io.IOException;
import java.time.Instant;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.atomic.AtomicLong;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.servlet.mvc.method.annotation.SseEmitter;

@RestController
public class DashboardController {
    public record Alert(String id, String severity, String title, String detail, Instant createdAt) {}
    private final JdbcClient jdbc;
    private final Map<String, SseEmitter> clients = new ConcurrentHashMap<>();
    private final AtomicLong sequence = new AtomicLong();
    public DashboardController(JdbcClient jdbc) { this.jdbc = jdbc; }

    @GetMapping("/api/alerts")
    public List<Alert> alerts() {
        return jdbc.sql("select * from alert_event order by created_at desc limit 100")
                .query((rs, row) -> new Alert(rs.getString("id"), rs.getString("severity"), rs.getString("title"),
                        rs.getString("detail"), rs.getTimestamp("created_at").toInstant())).list();
    }
    @GetMapping(value = "/api/dashboard/events", produces = "text/event-stream")
    public SseEmitter events() {
        if (clients.size() >= 8) throw new IllegalStateException("Too many open dashboard connections");
        var emitter = new SseEmitter(60_000L);
        String id = UUID.randomUUID().toString();
        clients.put(id, emitter);
        emitter.onCompletion(() -> clients.remove(id));
        emitter.onTimeout(() -> { clients.remove(id); emitter.complete(); });
        emitter.onError(error -> clients.remove(id));
        try { emitter.send(SseEmitter.event().name("revision").id(String.valueOf(sequence.incrementAndGet())).data(revision())); }
        catch (IOException exception) { clients.remove(id); emitter.completeWithError(exception); }
        return emitter;
    }
    @Scheduled(fixedDelay = 3000)
    void publish() {
        if (clients.isEmpty()) return;
        String revision = revision();
        String eventId = String.valueOf(sequence.incrementAndGet());
        clients.forEach((id, emitter) -> {
            try { emitter.send(SseEmitter.event().name("revision").id(eventId).data(revision)); }
            catch (IOException | IllegalStateException exception) { clients.remove(id); emitter.complete(); }
        });
    }
    private String revision() {
        var research = jdbc.sql("select id,status,cancel_requested from research_job order by created_at desc limit 100")
                .query((rs, row) -> rs.getString("id") + rs.getString("status") + rs.getBoolean("cancel_requested")).list();
        var counts = jdbc.sql("select (select count(*) from broker_account) + (select count(*) from historical_dataset) + (select count(*) from alert_event)")
                .query(Long.class).single();
        var snapshots = jdbc.sql("select account_id,fetched_at from portfolio_snapshot order by account_id")
                .query((rs, row) -> rs.getString("account_id") + rs.getTimestamp("fetched_at")).list();
        return counts + ":" + Integer.toHexString(research.hashCode()) + ":" + Integer.toHexString(snapshots.hashCode())
                + ":" + Instant.now().getEpochSecond() / 15;
    }
}
