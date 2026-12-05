package in.tradebot.broker;

import java.util.List;
import java.util.Map;
import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/api/portfolio")
public class PortfolioController {
    public record Monitoring(boolean enabled) {}
    private final PortfolioMonitor monitor;
    public PortfolioController(PortfolioMonitor monitor) { this.monitor = monitor; }
    @GetMapping public List<PortfolioMonitor.Snapshot> list() { return monitor.list(); }
    @PostMapping("/{id}/monitoring") public void monitoring(@PathVariable String id, @RequestBody Monitoring request) {
        monitor.setMonitoring(id, request.enabled());
    }
    @PostMapping("/{id}/refresh") public Map<String, String> refresh(@PathVariable String id) {
        monitor.refresh(id);
        return Map.of("status", "Refresh queued; snapshots are REST responses, not tick-level valuations");
    }
}
