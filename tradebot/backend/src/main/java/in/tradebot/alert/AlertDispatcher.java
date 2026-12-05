package in.tradebot.alert;

import com.fasterxml.jackson.databind.ObjectMapper;
import in.tradebot.broker.BrokerHttp;
import jakarta.annotation.PostConstruct;
import jakarta.annotation.PreDestroy;
import java.net.URI;
import java.net.http.HttpRequest;
import java.sql.Timestamp;
import java.time.Duration;
import java.time.Instant;
import java.util.List;
import java.util.Map;
import java.util.concurrent.Executors;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.atomic.AtomicBoolean;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.mail.SimpleMailMessage;
import org.springframework.mail.javamail.JavaMailSenderImpl;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

@Component
public class AlertDispatcher {
    private record Delivery(String id, String channel, int attempts, String title, String detail) {}
    private final JdbcClient jdbc;
    private final AlertSettings settings;
    private final BrokerHttp http;
    private final ObjectMapper mapper;
    private final JavaMailSenderImpl mail;
    private final AtomicBoolean busy = new AtomicBoolean();
    private final ExecutorService worker = Executors.newSingleThreadExecutor(runnable -> {
        var thread = new Thread(runnable, "alert-delivery");
        thread.setDaemon(true);
        return thread;
    });

    public AlertDispatcher(JdbcClient jdbc, AlertSettings settings, BrokerHttp http, ObjectMapper mapper) {
        this.jdbc = jdbc;
        this.settings = settings;
        this.http = http;
        this.mapper = mapper;
        mail = new JavaMailSenderImpl();
        if (settings.emailEnabled()) {
            mail.setHost(settings.smtpHost());
            mail.setPort(settings.smtpPort());
            mail.setUsername(settings.smtpUsername());
            mail.setPassword(settings.smtpPassword());
            var properties = mail.getJavaMailProperties();
            properties.setProperty("mail.smtp.auth", "true");
            properties.setProperty("mail.smtp.starttls.enable", "true");
            properties.setProperty("mail.smtp.starttls.required", "true");
            properties.setProperty("mail.smtp.ssl.checkserveridentity", "true");
            properties.setProperty("mail.smtp.connectiontimeout", "10000");
            properties.setProperty("mail.smtp.timeout", "10000");
            properties.setProperty("mail.smtp.writetimeout", "10000");
        }
    }

    @PostConstruct
    void recover() {
        jdbc.sql("update alert_delivery set status='PENDING' where status='SENDING'").update();
    }

    @PreDestroy
    void shutdown() { worker.shutdownNow(); }

    @Scheduled(fixedDelay = 5000)
    void tick() {
        if ((!settings.emailEnabled() && !settings.telegramEnabled()) || !busy.compareAndSet(false, true)) return;
        worker.submit(() -> {
            try { deliverDue(); }
            finally { busy.set(false); }
        });
    }

    void deliverDue() {
        List<Delivery> due = jdbc.sql("select d.id,d.channel,d.attempts,a.title,a.detail from alert_delivery d join alert_event a on a.id=d.alert_id where d.status='PENDING' and d.next_attempt_at<=? order by d.next_attempt_at limit 10")
                .param(Timestamp.from(Instant.now())).query((rs, row) -> new Delivery(rs.getString("id"), rs.getString("channel"),
                        rs.getInt("attempts"), rs.getString("title"), rs.getString("detail"))).list();
        for (var delivery : due) {
            if (Thread.currentThread().isInterrupted()) return;
            boolean enabled = delivery.channel().equals("EMAIL") ? settings.emailEnabled() : settings.telegramEnabled();
            if (!enabled) continue;
            if (jdbc.sql("update alert_delivery set status='SENDING',attempts=attempts+1 where id=? and status='PENDING'")
                    .param(delivery.id()).update() == 0) continue;
            try {
                if (delivery.channel().equals("TELEGRAM")) telegram(delivery);
                else email(delivery);
                jdbc.sql("update alert_delivery set status='SENT',last_error=null where id=?").param(delivery.id()).update();
            } catch (RuntimeException exception) {
                int attempts = delivery.attempts() + 1;
                jdbc.sql("update alert_delivery set status=?,last_error=?,next_attempt_at=? where id=?")
                        .params(attempts >= 5 ? "FAILED" : "PENDING", "Provider delivery failed; check credentials, recipient and network. Delivery may have occurred before a timeout.",
                                Timestamp.from(Instant.now().plusSeconds(Math.min(600, 10L << attempts))), delivery.id()).update();
            }
        }
    }

    private void telegram(Delivery delivery) {
        try {
            String body = mapper.writeValueAsString(Map.of("chat_id", settings.telegramChatId(), "text", delivery.title() + "\n" + delivery.detail()));
            var response = http.send(HttpRequest.newBuilder(URI.create("https://api.telegram.org/bot" + settings.telegramToken() + "/sendMessage"))
                    .timeout(Duration.ofSeconds(15)).header("Content-Type", "application/json")
                    .POST(HttpRequest.BodyPublishers.ofString(body)).build());
            if (!response.path("ok").asBoolean()) throw new IllegalStateException("Telegram did not acknowledge delivery");
        } catch (com.fasterxml.jackson.core.JsonProcessingException exception) {
            throw new IllegalStateException("Cannot encode alert");
        }
    }

    private void email(Delivery delivery) {
        var message = new SimpleMailMessage();
        message.setFrom(settings.emailFrom());
        message.setTo(settings.emailTo());
        message.setSubject("Tradebot | " + delivery.title());
        message.setText(delivery.detail());
        mail.send(message);
    }
}
