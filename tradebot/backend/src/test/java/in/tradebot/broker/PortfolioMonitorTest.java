package in.tradebot.broker;

import com.fasterxml.jackson.databind.ObjectMapper;
import in.tradebot.account.AccountRepository.Broker;
import org.junit.jupiter.api.Test;
import static org.assertj.core.api.Assertions.*;

class PortfolioMonitorTest {
    private final ObjectMapper mapper = new ObjectMapper();
    @Test void normalizesBothBrokersWithoutInventingStrategyAttribution() throws Exception {
        var kite = PortfolioMonitor.parsePositions(Broker.ZERODHA, mapper.readTree("{\"data\":{\"net\":[{\"instrument_token\":123,\"tradingsymbol\":\"ABC\",\"exchange\":\"NSE\",\"product\":\"CNC\",\"quantity\":2,\"realised\":10,\"unrealised\":20,\"pnl\":30}]}}"));
        var dhan = PortfolioMonitor.parsePositions(Broker.DHAN, mapper.readTree("[{\"securityId\":\"123\",\"tradingSymbol\":\"ABC\",\"exchangeSegment\":\"NSE_EQ\",\"productType\":\"CNC\",\"netQty\":2,\"realizedProfit\":10,\"unrealizedProfit\":20}]"));
        assertThat(kite.get(0).brokerPnl()).isEqualByComparingTo(dhan.get(0).brokerPnl());
        assertThat(kite.get(0).strategy()).isEqualTo("UNASSIGNED");
        assertThat(dhan.get(0).quantity()).isEqualTo(2);
    }
    @Test void missingPnlIsNotReportedAsZeroAndEmptyPositionsAreValid() throws Exception {
        var invalid = mapper.readTree("[{\"securityId\":\"123\",\"netQty\":1}]");
        assertThatThrownBy(() -> PortfolioMonitor.parsePositions(Broker.DHAN,invalid)).hasMessageContaining("Missing");
        assertThat(PortfolioMonitor.parsePositions(Broker.DHAN,mapper.readTree("[]"))).isEmpty();
    }
}
