package in.tradebot.ledger;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.Test;
import static org.assertj.core.api.Assertions.*;

class FifoLedgerTest {
    private final Instant now = Instant.parse("2025-01-06T04:00:00Z");
    private FifoLedger.Fill fill(String id, String strategy, FifoLedger.Side side, int quantity, String price, int seconds) {
        return new FifoLedger.Fill(id, new FifoLedger.Key("account",strategy,"NSE:ABC","CNC"), side,quantity,new BigDecimal(price),BigDecimal.ONE,now.plusSeconds(seconds));
    }
    @Test void partialCloseUsesFifoAndChargesAndDeduplicates() {
        var first = fill("1","ema",FifoLedger.Side.BUY,10,"100",0);
        var fills = List.of(first, first, fill("2","ema",FifoLedger.Side.BUY,5,"120",1),fill("3","ema",FifoLedger.Side.SELL,12,"130",2));
        var result = FifoLedger.calculate(fills, Map.of("NSE:ABC",new FifoLedger.Quote(new BigDecimal("125"),now)),now,5).get(0);
        assertThat(result.realized()).isEqualByComparingTo("320");
        assertThat(result.unrealized()).isEqualByComparingTo("15");
        assertThat(result.netPnl()).isEqualByComparingTo("332");
        assertThat(result.netQuantity()).isEqualTo(3);
    }
    @Test void shortsUnassignedAndOtherStrategiesRemainSeparateAndMissingQuoteIsNotZeroPnl() {
        var fills = List.of(fill("1",null,FifoLedger.Side.SELL,5,"100",0),fill("2",null,FifoLedger.Side.BUY,2,"90",1),
                fill("3","orb",FifoLedger.Side.BUY,1,"100",2));
        var result = FifoLedger.calculate(fills, Map.of(),now,5);
        assertThat(result).hasSize(2).allSatisfy(p -> { assertThat(p.stale()).isTrue(); assertThat(p.netPnl()).isNull(); });
        assertThat(result.get(0).realized()).isEqualByComparingTo("20");
    }
    @Test void conflictingBrokerIdsFailInsteadOfSilentlyChangingAttribution() {
        assertThatThrownBy(() -> FifoLedger.calculate(List.of(fill("1","ema",FifoLedger.Side.BUY,1,"100",0),
                fill("1","orb",FifoLedger.Side.BUY,1,"100",0)),Map.of(),now,5)).hasMessageContaining("Conflicting");
    }
}
