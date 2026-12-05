package in.tradebot.historical;

import java.util.List;
import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/api/datasets")
public class HistoricalController {
    private final DatasetRepository datasets;
    private final BrokerHistoryClient history;
    public HistoricalController(DatasetRepository datasets, BrokerHistoryClient history) {
        this.datasets = datasets; this.history = history;
    }
    @GetMapping public List<DatasetRepository.Dataset> list() { return datasets.list(); }
    @PostMapping("/download") public DatasetRepository.Dataset download(@RequestBody HistoricalRequest request) {
        return datasets.save(request, history.download(request));
    }
}
