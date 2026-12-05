package in.tradebot.alert;

import java.util.List;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.jdbc.datasource.embedded.EmbeddedDatabase;
import org.springframework.jdbc.datasource.embedded.EmbeddedDatabaseBuilder;
import static org.assertj.core.api.Assertions.*;

class AlertPublisherTest {
    private JdbcClient jdbc;
    private EmbeddedDatabase database;
    @org.junit.jupiter.api.AfterEach void close() { if (database != null) database.shutdown(); }
    @BeforeEach void database() {
        database = new EmbeddedDatabaseBuilder().setType(org.springframework.jdbc.datasource.embedded.EmbeddedDatabaseType.H2).generateUniqueName(true)
                .addScript("db/migration/V1__foundation.sql").addScript("db/migration/V2__notifications_and_monitoring.sql").build();
        jdbc = JdbcClient.create(database);
    }
    @Test void configuredChannelsAreDurablyQueuedWithoutSendingAnything() {
        var settings = new AlertSettings(true,"123:test_token","123",true,"smtp.example.test",587,"test","test-only","sender@example.test","owner@example.test");
        var publisher = new AlertPublisher(jdbc,settings);
        String id = publisher.publish("INFO","Research completed","Results ready");
        assertThat(jdbc.sql("select count(*) from alert_event where id=?").param(id).query(Integer.class).single()).isEqualTo(1);
        assertThat(jdbc.sql("select channel from alert_delivery where alert_id=? order by channel").param(id).query(String.class).list())
                .containsExactly("EMAIL","TELEGRAM");
        assertThat(jdbc.sql("select status from alert_delivery").query(String.class).list()).containsOnly("PENDING");
    }
    @Test void disabledProvidersOnlyCreateInAppEventAndSettingsNeverRevealSecrets() {
        var settings = new AlertSettings(false,null,null,false,null,0,null,null,null,null);
        new AlertPublisher(jdbc,settings).publish("WARN","Connection lost","Reconnect your broker");
        assertThat(jdbc.sql("select count(*) from alert_delivery").query(Integer.class).single()).isZero();
        assertThat(settings.toString()).contains("REDACTED");
    }
    @Test void invalidProviderConfigurationFailsBeforeAnyDelivery() {
        assertThatThrownBy(() -> new AlertSettings(true,"bad","123",false,null,0,null,null,null,null))
                .isInstanceOf(IllegalArgumentException.class);
        assertThatThrownBy(() -> new AlertSettings(false,null,null,true,"smtp.example.test",587,"user","secret","bad\r\naddress","owner@example.test"))
                .isInstanceOf(IllegalArgumentException.class);
    }
}
