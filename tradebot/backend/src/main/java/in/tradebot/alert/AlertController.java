package in.tradebot.alert;

import java.time.Instant;
import java.util.List;
import java.util.Map;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequestMapping("/api/alerts")
public class AlertController {
    public record Delivery(String id, String alertId, String channel, String status, int attempts,
                           Instant nextAttemptAt, String lastError) {}
    private final AlertSettings settings;
    private final JdbcClient jdbc;
    public AlertController(AlertSettings settings, JdbcClient jdbc) { this.settings = settings; this.jdbc = jdbc; }

    @GetMapping("/channels")
    Map<String, Object> channels() {
        return Map.of("dashboard", true, "telegram", settings.telegramEnabled(), "email", settings.emailEnabled(),
                "semantics", "External notifications are retried up to five times; duplicates are possible after timeouts. Browser notifications require an open dashboard.");
    }

    @GetMapping("/deliveries")
    List<Delivery> deliveries() {
        return jdbc.sql("select * from alert_delivery order by next_attempt_at desc limit 100")
                .query((rs, row) -> new Delivery(rs.getString("id"), rs.getString("alert_id"), rs.getString("channel"),
                        rs.getString("status"), rs.getInt("attempts"), rs.getTimestamp("next_attempt_at").toInstant(),
                        rs.getString("last_error"))).list();
    }
}
