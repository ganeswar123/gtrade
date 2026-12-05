package in.tradebot.alert;

import java.sql.Timestamp;
import java.time.Instant;
import java.util.UUID;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

@Service
public class AlertPublisher {
    private final JdbcClient jdbc;
    private final AlertSettings settings;
    public AlertPublisher(JdbcClient jdbc, AlertSettings settings) { this.jdbc = jdbc; this.settings = settings; }

    @Transactional
    public String publish(String severity, String title, String detail) {
        if (!java.util.Set.of("INFO", "WARN", "ERROR").contains(severity) || title == null || title.isBlank()
                || title.length() > 200 || detail == null || detail.length() > 1000) {
            throw new IllegalArgumentException("Invalid alert event");
        }
        String id = UUID.randomUUID().toString();
        var time = Timestamp.from(Instant.now());
        jdbc.sql("insert into alert_event(id,severity,title,detail,created_at) values (?,?,?,?,?)")
                .params(id, severity, title, detail, time).update();
        if (settings.telegramEnabled()) enqueue(id, "TELEGRAM", time);
        if (settings.emailEnabled()) enqueue(id, "EMAIL", time);
        return id;
    }

    private void enqueue(String alertId, String channel, Timestamp time) {
        jdbc.sql("insert into alert_delivery(id,alert_id,channel,status,attempts,next_attempt_at) values (?,?,?,'PENDING',0,?)")
                .params(UUID.randomUUID().toString(), alertId, channel, time).update();
    }
}
