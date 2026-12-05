package in.tradebot.order;

import java.util.Map;
import org.springframework.http.HttpStatus;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.server.ResponseStatusException;

@RestController
@RequestMapping("/api/execution")
public class LiveExecutionController {
    @GetMapping("/readiness")
    public Map<String, Object> readiness() {
        return Map.of("enabled", false, "mode", "DISABLED", "reason",
                "Live execution is not implemented or certified. Broker reconciliation, feed recovery, durable submission and approved strategy/risk configuration are required.");
    }
    @PostMapping("/orders")
    public void submit() {
        throw new ResponseStatusException(HttpStatus.CONFLICT, "Live execution is disabled; no order was submitted");
    }
}
