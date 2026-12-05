package in.tradebot.account;

import in.tradebot.security.CredentialCipher;
import java.sql.Timestamp;
import java.time.Instant;
import java.util.List;
import java.util.UUID;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Repository;

@Repository
public class AccountRepository {
    public enum Broker { ZERODHA, DHAN }
    public record Account(String id, String name, Broker broker, String clientId, Instant tokenExpiresAt,
                          boolean authenticated, String tradingMode) {}
    public record Credentials(Account account, String apiKey, String apiSecret, String token) {
        @Override public String toString() { return "Credentials[REDACTED]"; }
    }
    private final JdbcClient jdbc;
    private final CredentialCipher cipher;

    public AccountRepository(JdbcClient jdbc, CredentialCipher cipher) { this.jdbc = jdbc; this.cipher = cipher; }

    public List<Account> list() {
        return jdbc.sql("select id, name, broker, client_id, token_expires_at from broker_account order by created_at")
                .query((rs, row) -> {
                    var expires = rs.getTimestamp("token_expires_at");
                    Instant instant = expires == null ? null : expires.toInstant();
                    return new Account(rs.getString("id"), rs.getString("name"), Broker.valueOf(rs.getString("broker")),
                            rs.getString("client_id"), instant, instant != null && instant.isAfter(Instant.now()), "DISABLED");
                }).list();
    }

    public Account create(String name, Broker broker, String clientId) {
        if (broker == null || name == null || name.isBlank() || name.length() > 100 || clientId == null
                || !clientId.matches("[A-Za-z0-9_-]{1,100}")) throw new IllegalArgumentException("Valid account name, broker and client ID are required");
        String id = UUID.randomUUID().toString();
        if (list().stream().anyMatch(a -> a.broker() == broker && a.clientId().equals(clientId))) {
            throw new IllegalArgumentException("This broker account already exists");
        }
        jdbc.sql("insert into broker_account(id,name,broker,client_id,created_at) values (?,?,?,?,?)")
                .params(id, name, broker.name(), clientId, Timestamp.from(Instant.now())).update();
        return find(id);
    }

    public Account find(String id) {
        return list().stream().filter(a -> a.id().equals(id)).findFirst()
                .orElseThrow(() -> new IllegalArgumentException("Unknown account"));
    }

    public void saveKeys(String id, String apiKey, String apiSecret) {
        find(id);
        if (apiKey == null || !apiKey.matches("[A-Za-z0-9_-]{1,200}")) throw new IllegalArgumentException("Invalid API key");
        jdbc.sql("update broker_account set api_key=?, api_secret=? where id=?")
                .params(apiKey, cipher.encrypt(apiSecret), id).update();
    }

    public void saveToken(String id, String token, Instant expiry) {
        find(id);
        if (expiry == null || !expiry.isAfter(Instant.now()) || expiry.isAfter(Instant.now().plusSeconds(90000))) {
            throw new IllegalArgumentException("Token expiry must be within the next 25 hours");
        }
        jdbc.sql("update broker_account set access_token=?, token_expires_at=? where id=?")
                .params(cipher.encrypt(token), Timestamp.from(expiry), id).update();
    }

    public Credentials credentials(String id, boolean requireSession) {
        var account = find(id);
        if (requireSession && !account.authenticated()) throw new IllegalStateException("Broker session is missing or expired; reconnect the account");
        return jdbc.sql("select api_key, api_secret, access_token from broker_account where id=?").param(id)
                .query((rs, row) -> new Credentials(account, rs.getString("api_key"),
                        rs.getString("api_secret") == null ? null : cipher.decrypt(rs.getString("api_secret")),
                        rs.getString("access_token") == null ? null : cipher.decrypt(rs.getString("access_token")))).single();
    }
}
