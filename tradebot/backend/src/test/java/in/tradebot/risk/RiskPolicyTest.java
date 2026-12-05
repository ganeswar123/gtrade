package in.tradebot.risk;

import java.math.BigDecimal;
import java.time.Instant;
import org.junit.jupiter.api.Test;
import static org.assertj.core.api.Assertions.*;

class RiskPolicyTest {
    private BigDecimal value(int amount) { return BigDecimal.valueOf(amount); }
    private final Instant now = Instant.parse("2025-01-06T04:00:00Z");
    private final RiskPolicy.Limits limits = new RiskPolicy.Limits(100,BigDecimal.valueOf(10000),BigDecimal.valueOf(20000),BigDecimal.valueOf(1000),5);
    @Test void reservationsConsumeBothExposureAndAvailableFunds() {
        var context = new RiskPolicy.Context(true,true,true,true,100,1,value(100),now,value(15000),value(5000),value(6000),value(0),now);
        assertThat(RiskPolicy.violations(limits,context)).contains("Exposure including pending orders exceeds limit","Insufficient unreserved funds");
    }
    @Test void disabledExpiredUnreconciledStaleAndDailyLossFailClosed() {
        var context = new RiskPolicy.Context(false,false,false,false,1,1,value(100),now.minusSeconds(10),value(15000),value(0),value(0),value(-1000),now);
        assertThat(RiskPolicy.violations(limits,context)).hasSize(6).contains("Trading is disabled","Daily loss limit reached");
    }
    @Test void verifiedWithinBudgetIsAccepted() {
        var context = new RiskPolicy.Context(true,true,true,true,1,1,value(100),now,value(15000),value(0),value(0),value(0),now);
        assertThat(RiskPolicy.violations(limits,context)).isEmpty();
    }
}
