package in.tradebot.historical;

import in.tradebot.account.AccountRepository;
import in.tradebot.broker.BrokerHttp;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.net.URI;
import java.net.URLEncoder;
import java.net.http.HttpRequest;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.time.Instant;
import java.time.LocalDate;
import java.time.OffsetDateTime;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import org.springframework.stereotype.Component;

@Component
public class BrokerHistoryClient {
    private final AccountRepository accounts;
    private final BrokerHttp http;
    private final ObjectMapper mapper;
    public BrokerHistoryClient(AccountRepository accounts, BrokerHttp http, ObjectMapper mapper) {
        this.accounts = accounts; this.http = http; this.mapper = mapper;
    }

    public synchronized List<Candle> download(HistoricalRequest request) {
        var credentials = accounts.credentials(request.accountId(), true);
        boolean kite = credentials.account().broker() == AccountRepository.Broker.ZERODHA;
        if (kite && !java.util.Set.of("NSE", "BSE").contains(request.segment())
                || !kite && !java.util.Set.of("NSE_EQ", "BSE_EQ").contains(request.segment())) {
            throw new IllegalArgumentException("Select a cash-equity segment matching this broker");
        }
        if (!kite && !java.util.Set.of(1, 5, 15, 60).contains(request.intervalMinutes())) {
            throw new IllegalArgumentException("Dhan supports 1, 5, 15 or 60 minutes in this adapter");
        }
        var all = new java.util.TreeMap<Instant, Candle>();
        for (var start = request.from(); !start.isAfter(request.to()); start = start.plusDays(20)) {
            var end = start.plusDays(19).isBefore(request.to()) ? start.plusDays(19) : request.to();
            var response = http.send(kite ? kiteRequest(credentials, request, start, end) : dhanRequest(credentials, request, start, end));
            var chunk = kite ? parseKite(response.path("data").path("candles")) : parseDhan(response);
            for (var candle : chunk) {
                var previous = all.putIfAbsent(candle.time(), candle);
                if (previous != null && !previous.equals(candle)) throw new IllegalStateException("Broker returned conflicting duplicate candles");
            }
            try { Thread.sleep(1100); }
            catch (InterruptedException exception) { Thread.currentThread().interrupt(); throw new IllegalStateException("Download interrupted"); }
        }
        if (all.size() < 2) throw new IllegalArgumentException("Broker returned insufficient historical coverage");
        return List.copyOf(all.values());
    }

    private HttpRequest kiteRequest(AccountRepository.Credentials credentials, HistoricalRequest request, LocalDate start, LocalDate end) {
        String interval = request.intervalMinutes() == 1 ? "minute" : request.intervalMinutes() + "minute";
        String url = "https://api.kite.trade/instruments/historical/" + request.instrumentId() + "/" + interval
                + "?from=" + encode(start + " 09:15:00") + "&to=" + encode(end + " 15:29:59") + "&continuous=0&oi=0";
        return HttpRequest.newBuilder(URI.create(url)).timeout(Duration.ofSeconds(30)).header("X-Kite-Version", "3")
                .header("Authorization", "token " + credentials.apiKey() + ":" + credentials.token()).GET().build();
    }

    private HttpRequest dhanRequest(AccountRepository.Credentials credentials, HistoricalRequest request, LocalDate start, LocalDate end) {
        try {
            String body = mapper.writeValueAsString(Map.of("securityId", request.instrumentId(), "exchangeSegment", request.segment(),
                    "instrument", request.instrumentType(), "interval", String.valueOf(request.intervalMinutes()),
                    "oi", false, "fromDate", start + " 09:15:00", "toDate", end + " 15:30:00"));
            return HttpRequest.newBuilder(URI.create("https://api.dhan.co/v2/charts/intraday")).timeout(Duration.ofSeconds(30))
                    .header("access-token", credentials.token()).header("client-id", credentials.account().clientId())
                    .header("Content-Type", "application/json").POST(HttpRequest.BodyPublishers.ofString(body)).build();
        } catch (com.fasterxml.jackson.core.JsonProcessingException exception) { throw new IllegalStateException("Cannot encode history request"); }
    }

    static List<Candle> parseKite(JsonNode array) {
        if (!array.isArray()) throw new IllegalStateException("Unexpected Zerodha candle response");
        var result = new ArrayList<Candle>();
        for (var row : array) {
            if (row.size() < 6) throw new IllegalStateException("Incomplete broker candle");
            result.add(new Candle(OffsetDateTime.parse(row.get(0).asText(), java.time.format.DateTimeFormatter.ofPattern("yyyy-MM-dd'T'HH:mm:ssZ")).toInstant(), row.get(1).decimalValue(),
                    row.get(2).decimalValue(), row.get(3).decimalValue(), row.get(4).decimalValue(), row.get(5).asLong()));
        }
        return result;
    }

    static List<Candle> parseDhan(JsonNode body) {
        var timestamps = body.path("timestamp");
        if (!timestamps.isArray()) throw new IllegalStateException("Unexpected Dhan candle response");
        for (var name : List.of("open", "high", "low", "close", "volume")) {
            if (!body.path(name).isArray() || body.path(name).size() != timestamps.size()) {
                throw new IllegalStateException("Mismatched Dhan candle arrays");
            }
        }
        var result = new ArrayList<Candle>();
        for (int i = 0; i < timestamps.size(); i++) {
            result.add(new Candle(Instant.ofEpochSecond(timestamps.get(i).asLong()), body.path("open").get(i).decimalValue(),
                    body.path("high").get(i).decimalValue(), body.path("low").get(i).decimalValue(),
                    body.path("close").get(i).decimalValue(), body.path("volume").get(i).asLong()));
        }
        return result;
    }
    private static String encode(String value) { return URLEncoder.encode(value, StandardCharsets.UTF_8); }
}
