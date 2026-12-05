package in.tradebot.historical;

import com.fasterxml.jackson.databind.ObjectMapper;
import org.junit.jupiter.api.Test;
import static org.assertj.core.api.Assertions.*;

class BrokerHistoryClientTest {
    private final ObjectMapper mapper = new ObjectMapper();
    @Test void parsesKiteOffsetAndDhanEpochWithoutNetwork() throws Exception {
        var kite = BrokerHistoryClient.parseKite(mapper.readTree("[[\"2025-01-06T09:15:00+0530\",10,12,9,11,100]]"));
        var dhan = BrokerHistoryClient.parseDhan(mapper.readTree("{\"timestamp\":[1736135100],\"open\":[10],\"high\":[12],\"low\":[9],\"close\":[11],\"volume\":[100]}"));
        assertThat(kite).isEqualTo(dhan);
    }
    @Test void rejectsMismatchedArraysAndInvalidOhlc() throws Exception {
        var bad = mapper.readTree("{\"timestamp\":[1],\"open\":[],\"high\":[],\"low\":[],\"close\":[],\"volume\":[]}");
        assertThatThrownBy(() -> BrokerHistoryClient.parseDhan(bad)).hasMessageContaining("Mismatched");
        assertThatThrownBy(() -> BrokerHistoryClient.parseKite(mapper.readTree("[[\"2025-01-06T09:15:00+0530\",10,8,9,11,100]]")))
                .isInstanceOf(IllegalArgumentException.class);
    }
}
