package in.tradebot.account;

import in.tradebot.broker.BrokerHttp;
import jakarta.servlet.http.HttpSession;
import java.net.URI;
import java.net.URLEncoder;
import java.net.http.HttpRequest;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.time.Duration;
import java.time.Instant;
import java.time.LocalDate;
import java.time.LocalTime;
import java.time.ZoneId;
import java.util.HexFormat;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/api/accounts")
public class AccountController {
    private final AccountRepository accounts;
    private final BrokerHttp http;
    public AccountController(AccountRepository accounts, BrokerHttp http) { this.accounts = accounts; this.http = http; }
    public record Create(String name, AccountRepository.Broker broker, String clientId) {}
    public record Keys(String apiKey, String apiSecret) {
        @Override public String toString() { return "Keys[REDACTED]"; }
    }
    public record Token(String accessToken, Instant expiresAt) {
        @Override public String toString() { return "Token[REDACTED]"; }
    }

    @GetMapping public List<AccountRepository.Account> list() { return accounts.list(); }
    @PostMapping public AccountRepository.Account create(@RequestBody Create request) {
        return accounts.create(request.name(), request.broker(), request.clientId());
    }
    @PostMapping("/{id}/keys") public void keys(@PathVariable String id, @RequestBody Keys request) {
        accounts.saveKeys(id, request.apiKey(), request.apiSecret());
    }
    @PostMapping("/{id}/dhan-token") public void dhanToken(@PathVariable String id, @RequestBody Token request) {
        var account = accounts.find(id);
        if (account.broker() != AccountRepository.Broker.DHAN) throw new IllegalArgumentException("Use Zerodha's official login flow");
        if (request.accessToken() == null || !request.accessToken().matches("[A-Za-z0-9._-]{10,8000}")) {
            throw new IllegalArgumentException("Invalid token format");
        }
        var profile = http.send(HttpRequest.newBuilder(URI.create("https://api.dhan.co/v2/profile"))
                .timeout(Duration.ofSeconds(15)).header("access-token", request.accessToken()).GET().build());
        if (!account.clientId().equals(profile.path("dhanClientId").asText())) {
            throw new IllegalArgumentException("Token does not belong to the configured Dhan account");
        }
        accounts.saveToken(id, request.accessToken(), request.expiresAt());
    }
    @PostMapping("/{id}/zerodha-login") public Map<String, String> login(@PathVariable String id, HttpSession session) {
        var credentials = accounts.credentials(id, false);
        if (credentials.account().broker() != AccountRepository.Broker.ZERODHA || credentials.apiKey() == null || credentials.apiSecret() == null) {
            throw new IllegalArgumentException("Configure Zerodha API keys before login");
        }
        String state = UUID.randomUUID().toString();
        session.setAttribute("brokerState", state);
        session.setAttribute("brokerAccount", id);
        session.setAttribute("brokerLoginAt", Instant.now());
        return Map.of("url", "https://kite.zerodha.com/connect/login?v=3&api_key=" + encode(credentials.apiKey())
                + "&redirect_params=" + encode("state=" + state));
    }
    @GetMapping("/zerodha-callback") public Map<String, String> callback(@RequestParam String state,
            @RequestParam("request_token") String requestToken, HttpSession session) {
        var stored = session.getAttribute("brokerState");
        var accountId = session.getAttribute("brokerAccount");
        var loginAt = session.getAttribute("brokerLoginAt");
        session.removeAttribute("brokerState");
        session.removeAttribute("brokerAccount");
        session.removeAttribute("brokerLoginAt");
        if (!state.equals(stored) || !(accountId instanceof String id) || !(loginAt instanceof Instant started)
                || started.plusSeconds(300).isBefore(Instant.now())) throw new IllegalArgumentException("Broker login expired or state mismatch");
        var credentials = accounts.credentials(id, false);
        String checksum;
        try {
            checksum = HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(
                    (credentials.apiKey() + requestToken + credentials.apiSecret()).getBytes(StandardCharsets.UTF_8)));
        } catch (java.security.NoSuchAlgorithmException exception) { throw new IllegalStateException("SHA-256 unavailable"); }
        var body = "api_key=" + encode(credentials.apiKey()) + "&request_token=" + encode(requestToken) + "&checksum=" + checksum;
        var data = http.send(HttpRequest.newBuilder(URI.create("https://api.kite.trade/session/token"))
                .timeout(Duration.ofSeconds(15)).header("X-Kite-Version", "3")
                .header("Content-Type", "application/x-www-form-urlencoded")
                .POST(HttpRequest.BodyPublishers.ofString(body)).build()).path("data");
        if (!credentials.account().clientId().equals(data.path("user_id").asText())) {
            throw new IllegalArgumentException("Logged-in Zerodha user differs from configured account");
        }
        var zone = ZoneId.of("Asia/Kolkata");
        var expiry = LocalDate.now(zone).plusDays(1).atTime(LocalTime.of(6, 0)).atZone(zone).toInstant();
        accounts.saveToken(id, data.path("access_token").asText(), expiry);
        return Map.of("status", "Connected. Return to the dashboard; live trading remains disabled.");
    }
    private static String encode(String value) { return URLEncoder.encode(value, StandardCharsets.UTF_8); }
}
