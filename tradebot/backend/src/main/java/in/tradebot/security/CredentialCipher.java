package in.tradebot.security;

import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.SecureRandom;
import java.util.Base64;
import javax.crypto.Cipher;
import javax.crypto.spec.GCMParameterSpec;
import javax.crypto.spec.SecretKeySpec;
import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.stereotype.Component;

@Component
public class CredentialCipher {
    @ConfigurationProperties("tradebot.credentials")
    public record Settings(String encryptionKey) {
        @Override public String toString() { return "CredentialSettings[REDACTED]"; }
    }
    private final SecretKeySpec key;
    private final SecureRandom random = new SecureRandom();

    public CredentialCipher(Settings settings) {
        byte[] bytes;
        try { bytes = Base64.getDecoder().decode(settings.encryptionKey()); }
        catch (RuntimeException exception) { throw new IllegalArgumentException("BROKER_ENCRYPTION_KEY must be base64 encoded"); }
        if (bytes.length != 32) throw new IllegalArgumentException("BROKER_ENCRYPTION_KEY must encode exactly 32 bytes");
        key = new SecretKeySpec(bytes, "AES");
    }

    public String encrypt(String value) {
        if (value == null || value.isBlank()) throw new IllegalArgumentException("Credential cannot be empty");
        byte[] iv = new byte[12];
        random.nextBytes(iv);
        try {
            var cipher = Cipher.getInstance("AES/GCM/NoPadding");
            cipher.init(Cipher.ENCRYPT_MODE, key, new GCMParameterSpec(128, iv));
            return Base64.getEncoder().encodeToString(iv) + "." + Base64.getEncoder().encodeToString(cipher.doFinal(value.getBytes(StandardCharsets.UTF_8)));
        } catch (GeneralSecurityException exception) { throw new IllegalStateException("Credential encryption failed"); }
    }

    public String decrypt(String encrypted) {
        if (encrypted == null) throw new IllegalStateException("Broker credentials are not configured");
        try {
            var parts = encrypted.split("\\.", 2);
            var cipher = Cipher.getInstance("AES/GCM/NoPadding");
            cipher.init(Cipher.DECRYPT_MODE, key, new GCMParameterSpec(128, Base64.getDecoder().decode(parts[0])));
            return new String(cipher.doFinal(Base64.getDecoder().decode(parts[1])), StandardCharsets.UTF_8);
        } catch (GeneralSecurityException | RuntimeException exception) { throw new IllegalStateException("Broker credential cannot be decrypted"); }
    }
}
