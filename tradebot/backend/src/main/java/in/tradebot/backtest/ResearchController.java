package in.tradebot.backtest;

import java.util.List;
import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/api/research")
public class ResearchController {
    private final ResearchService research;
    public ResearchController(ResearchService research) { this.research = research; }
    @GetMapping public List<ResearchService.Job> list() { return research.list(); }
    @GetMapping("/{id}") public ResearchService.Job find(@PathVariable String id) { return research.find(id); }
    @PostMapping("/backtests") public ResearchService.Job backtest(@RequestBody ResearchService.Submission request) { return research.submit(request); }
    @PostMapping("/optimizations") public ResearchService.Job optimize(@RequestBody ResearchService.StudySubmission request) { return research.submit(request); }
    @PostMapping("/walkforwards") public ResearchService.Job walkForward(@RequestBody ResearchService.WalkForwardSubmission request) { return research.submit(request); }
    @PostMapping("/{id}/cancel") public void cancel(@PathVariable String id) { research.cancel(id); }
}
