package in.tradebot.alert;

import org.springframework.boot.context.properties.ConfigurationProperties;

@ConfigurationProperties("tradebot.alerts")
public record AlertSettings(boolean telegramEnabled, String telegramToken, String telegramChatId,
                            boolean emailEnabled, String smtpHost, int smtpPort, String smtpUsername,
                            String smtpPassword, String emailFrom, String emailTo) {
    public AlertSettings {
        if (telegramEnabled && (telegramToken == null || !telegramToken.matches("[0-9]+:[A-Za-z0-9_-]+")
                || telegramChatId == null || !telegramChatId.matches("-?[0-9]+"))) {
            throw new IllegalArgumentException("Enabled Telegram delivery requires a bot token and numeric chat ID");
        }
        if (emailEnabled && (smtpHost == null || !smtpHost.matches("[A-Za-z0-9.-]+") || smtpPort < 1 || smtpPort > 65535
                || smtpUsername == null || smtpUsername.isBlank() || smtpPassword == null || smtpPassword.isBlank()
                || !validEmail(emailFrom) || !validEmail(emailTo))) {
            throw new IllegalArgumentException("Enabled email delivery requires valid SMTP, sender and recipient settings");
        }
    }
    private static boolean validEmail(String value) {
        return value != null && value.matches("[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9.-]+\\.[A-Za-z]{2,}");
    }
    @Override public String toString() { return "AlertSettings[credentials REDACTED]"; }
}
