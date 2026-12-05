package in.tradebot.historical;

import java.math.BigDecimal;
import java.time.Instant;
import java.time.LocalDate;
import java.util.List;
import org.junit.jupiter.api.Test;
import static org.assertj.core.api.Assertions.*;

class DatasetValidationTest {
    private Candle candle(String time) {
        return new Candle(Instant.parse(time),BigDecimal.TEN,BigDecimal.TEN,BigDecimal.TEN,BigDecimal.TEN,100);
    }
    @Test void missingIntradayBarsAndDuplicatesAreRejected() {
        var first = candle("2025-01-06T03:45:00Z");
        var missing = candle("2025-01-06T03:47:00Z");
        assertThatThrownBy(() -> DatasetRepository.validate(List.of(first,missing),1)).hasMessageContaining("Missing");
        assertThatThrownBy(() -> DatasetRepository.validate(List.of(first,first),1)).hasMessageContaining("Duplicate");
        assertThatCode(() -> DatasetRepository.validate(List.of(first,candle("2025-01-06T03:46:00Z")),1)).doesNotThrowAnyException();
    }
    @Test void optionsAndUnverifiedMetadataFailClosed() {
        assertThatThrownBy(() -> new HistoricalRequest("account","test","1","NSE_FNO","OPTIDX",1,
                LocalDate.of(2025,1,6),LocalDate.of(2025,1,7),75,true,true)).hasMessageContaining("F&O history is blocked");
        assertThatThrownBy(() -> new HistoricalRequest("account","test","1","NSE","EQUITY",1,
                LocalDate.of(2025,1,6),LocalDate.of(2025,1,7),1,false,true)).hasMessageContaining("Verify");
    }
}
