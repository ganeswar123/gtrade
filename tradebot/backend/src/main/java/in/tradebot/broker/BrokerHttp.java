package in.tradebot.broker;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.io.IOException;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;
import org.springframework.stereotype.Component;

@Component
public class BrokerHttp {
    private final HttpClient client = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(10))
            .followRedirects(HttpClient.Redirect.NEVER).build();
    private final ObjectMapper mapper;
    public BrokerHttp(ObjectMapper mapper) { this.mapper = mapper; }

    public JsonNode send(HttpRequest request) {
        try {
            var response = client.send(request, HttpResponse.BodyHandlers.ofString());
            if (response.statusCode() < 200 || response.statusCode() >= 300) {
                throw new IllegalStateException("Broker request failed with HTTP " + response.statusCode() + "; check session, entitlements and request coverage");
            }
            var body = mapper.readTree(response.body());
            if (body == null || "error".equals(body.path("status").asText()) || body.has("errorType")) {
                throw new IllegalStateException("Broker rejected the request; check session, permissions and instrument details");
            }
            return body;
        } catch (InterruptedException exception) {
            Thread.currentThread().interrupt();
            throw new IllegalStateException("Broker request interrupted");
        } catch (IOException exception) { throw new IllegalStateException("Broker connection or response failed"); }
    }
}
