package in.tradebot;

import com.fasterxml.jackson.databind.ObjectMapper;
import java.net.CookieManager;
import java.net.CookiePolicy;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.server.LocalServerPort;
import org.springframework.security.crypto.bcrypt.BCryptPasswordEncoder;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import static org.assertj.core.api.Assertions.*;

@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT,
        properties = "spring.datasource.url=jdbc:h2:mem:http-tests;MODE=PostgreSQL;DB_CLOSE_DELAY=-1")
class SessionHttpIntegrationTest {
    @LocalServerPort int port;
    @Autowired ObjectMapper mapper;
    private final HttpClient client = HttpClient.newBuilder()
            .cookieHandler(new CookieManager(null, CookiePolicy.ACCEPT_ALL)).build();

    @DynamicPropertySource
    static void testCredentials(DynamicPropertyRegistry properties) {
        String hash = "{bcrypt}" + new BCryptPasswordEncoder().encode("test-only-password");
        properties.add("tradebot.security.password-hash", () -> hash);
    }

    @Test
    void realHttpSessionRequiresLoginAndRotatesCsrfAfterAuthentication() throws Exception {
        assertThat(get("/api/accounts").statusCode()).isEqualTo(401);
        var before = mapper.readTree(get("/api/session").body());
        String csrf = before.path("csrfToken").asText();
        var login = client.send(HttpRequest.newBuilder(uri("/api/login"))
                .header("Content-Type", "application/x-www-form-urlencoded").header("X-XSRF-TOKEN", csrf)
                .POST(HttpRequest.BodyPublishers.ofString("username=test-owner&password=test-only-password")).build(), HttpResponse.BodyHandlers.ofString());
        assertThat(login.statusCode()).isEqualTo(204);
        var after = mapper.readTree(get("/api/session").body());
        assertThat(after.path("authenticated").asBoolean()).isTrue();
        assertThat(after.path("csrfToken").asText()).isNotEmpty().isNotEqualTo(csrf);
        assertThat(get("/api/accounts").statusCode()).isEqualTo(200);
        var noCsrf = client.send(HttpRequest.newBuilder(uri("/api/accounts"))
                .header("Content-Type", "application/json").POST(HttpRequest.BodyPublishers.ofString("{}")).build(),HttpResponse.BodyHandlers.ofString());
        assertThat(noCsrf.statusCode()).isEqualTo(403);
        var logout = client.send(HttpRequest.newBuilder(uri("/api/logout"))
                .header("X-XSRF-TOKEN",after.path("csrfToken").asText()).POST(HttpRequest.BodyPublishers.noBody()).build(),HttpResponse.BodyHandlers.ofString());
        assertThat(logout.statusCode()).isEqualTo(204);
        assertThat(get("/api/accounts").statusCode()).isEqualTo(401);
    }
    private URI uri(String path) { return URI.create("http://127.0.0.1:"+port+path); }
    private HttpResponse<String> get(String path) throws Exception {
        return client.send(HttpRequest.newBuilder(uri(path)).GET().build(),HttpResponse.BodyHandlers.ofString());
    }
}
