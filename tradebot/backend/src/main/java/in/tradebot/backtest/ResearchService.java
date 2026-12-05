package in.tradebot.backtest;

import com.fasterxml.jackson.databind.ObjectMapper;
import in.tradebot.historical.Candle;
import in.tradebot.historical.DatasetRepository;
import in.tradebot.optimization.OptimizationEngine;
import in.tradebot.optimization.WalkForwardEngine;
import in.tradebot.strategy.StrategySpec;
import jakarta.annotation.PostConstruct;
import jakarta.annotation.PreDestroy;
import java.sql.Timestamp;
import java.time.Instant;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.ArrayBlockingQueue;
import java.util.concurrent.CancellationException;
import java.util.concurrent.RejectedExecutionException;
import java.util.concurrent.ThreadPoolExecutor;
import java.util.concurrent.TimeUnit;
import java.util.function.BiFunction;
import java.util.function.BooleanSupplier;
import org.springframework.jdbc.core.RowMapper;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Service;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;

@Service
public class ResearchService {
    public record Submission(String datasetId, BacktestConfig config) {}
    public record StudySubmission(String datasetId, OptimizationEngine.Request study) {}
    public record WalkForwardSubmission(String datasetId, WalkForwardEngine.Request study) {}
    public record Job(String id, String kind, String status, String datasetId, String requestJson,
                      String resultJson, String errorMessage, boolean cancelRequested, Instant createdAt) {}

    private static final RowMapper<Job> JOB_MAPPER = (rs, row) -> new Job(rs.getString("id"), rs.getString("kind"),
            rs.getString("status"), rs.getString("dataset_id"), rs.getString("request_json"), rs.getString("result_json"),
            rs.getString("error_message"), rs.getBoolean("cancel_requested"), rs.getTimestamp("created_at").toInstant());
    private final ThreadPoolExecutor worker = new ThreadPoolExecutor(1, 1, 0, TimeUnit.SECONDS,
            new ArrayBlockingQueue<>(8), runnable -> {
                var thread = new Thread(runnable, "research-worker");
                thread.setDaemon(true);
                return thread;
            });
    private final JdbcClient jdbc;
    private final DatasetRepository datasets;
    private final BacktestEngine engine;
    private final OptimizationEngine optimization;
    private final WalkForwardEngine walkForward;
    private final ObjectMapper mapper;
    private final TransactionTemplate transaction;
    private final in.tradebot.alert.AlertPublisher alerts;

    public ResearchService(JdbcClient jdbc, DatasetRepository datasets, BacktestEngine engine,
                           OptimizationEngine optimization, WalkForwardEngine walkForward,
                           ObjectMapper mapper, PlatformTransactionManager transactions, in.tradebot.alert.AlertPublisher alerts) {
        this.jdbc = jdbc;
        this.datasets = datasets;
        this.engine = engine;
        this.optimization = optimization;
        this.walkForward = walkForward;
        this.mapper = mapper;
        this.transaction = new TransactionTemplate(transactions);
        this.alerts = alerts;
    }

    @PostConstruct
    void recover() {
        jdbc.sql("update research_job set status='INTERRUPTED', error_message='Application restarted; submit a new reproducible run', updated_at=? where status in ('QUEUED','RUNNING')")
                .param(Timestamp.from(Instant.now())).update();
    }

    @PreDestroy
    void shutdown() { worker.shutdownNow(); }

    public List<Job> list() {
        return jdbc.sql("select id,kind,status,dataset_id,request_json,cast(null as text) as result_json,error_message,cancel_requested,created_at from research_job order by created_at desc limit 100")
                .query(JOB_MAPPER).list();
    }

    public Job find(String id) {
        return jdbc.sql("select * from research_job where id=?").param(id).query(JOB_MAPPER).optional()
                .orElseThrow(() -> new IllegalArgumentException("Unknown research job"));
    }

    public Job submit(Submission request) {
        if (request.config() == null) throw new IllegalArgumentException("Backtest configuration is required");
        return enqueue("BACKTEST", request.datasetId(), request.config(), request.config(),
                (bars, cancelled) -> engine.run(bars, request.config(), cancelled));
    }

    public Job submit(StudySubmission request) {
        if (request.study() == null) throw new IllegalArgumentException("Optimization configuration is required");
        return enqueue("OPTIMIZATION", request.datasetId(), request.study().base(), request.study(),
                (bars, cancelled) -> optimization.run(bars, request.study(), cancelled));
    }

    public Job submit(WalkForwardSubmission request) {
        if (request.study() == null) throw new IllegalArgumentException("Walk-forward configuration is required");
        return enqueue("WALK_FORWARD", request.datasetId(), request.study().selection().base(), request.study(),
                (bars, cancelled) -> walkForward.run(bars, request.study(), cancelled));
    }

    private Job enqueue(String kind, String datasetId, BacktestConfig config, Object configuration,
                        BiFunction<List<Candle>, BooleanSupplier, Object> work) {
        var dataset = datasets.find(datasetId);
        if (config.strategy().kind() == StrategySpec.Kind.OPENING_RANGE_BREAKOUT
                && config.strategy().openingRangeMinutes() % dataset.intervalMinutes() != 0) {
            throw new IllegalArgumentException("Opening range must be an exact multiple of the dataset interval");
        }
        try {
            if (mapper.readTree(dataset.metadata()).path("lotSize").asInt() != config.lotSize()) {
                throw new IllegalArgumentException("Run lot size must match the dataset's verified historical metadata");
            }
        } catch (com.fasterxml.jackson.core.JsonProcessingException exception) {
            throw new IllegalStateException("Dataset metadata unreadable");
        }
        String id = UUID.randomUUID().toString();
        var now = Timestamp.from(Instant.now());
        String manifest = json(Map.of("dataset", dataset, "configuration", configuration,
                "engineVersion", "bar-engine-1", "strategyVersion", "templates-1",
                "calendar", "NSE/BSE standard cash session Asia/Kolkata; no holiday completeness guarantee"));
        jdbc.sql("insert into research_job(id,kind,status,dataset_id,request_json,created_at,updated_at) values (?,?,'QUEUED',?,?,?,?)")
                .params(id, kind, datasetId, manifest, now, now).update();
        try {
            worker.execute(() -> execute(id, datasetId, work));
        } catch (RejectedExecutionException exception) {
            finish(id, "REJECTED", null, "Research queue is full; retry after a job finishes");
        }
        return find(id);
    }

    private void execute(String id, String datasetId, BiFunction<List<Candle>, BooleanSupplier, Object> work) {
        if (find(id).cancelRequested()) {
            finish(id, "CANCELLED", null, "Cancelled before execution");
            return;
        }
        jdbc.sql("update research_job set status='RUNNING', updated_at=? where id=?")
                .params(Timestamp.from(Instant.now()), id).update();
        try {
            var cancelled = new BooleanSupplier() {
                private long nextCheck;
                private boolean requested;
                public boolean getAsBoolean() {
                    if (System.nanoTime() > nextCheck) {
                        requested = find(id).cancelRequested();
                        nextCheck = System.nanoTime() + 100_000_000L;
                    }
                    return requested || Thread.currentThread().isInterrupted();
                }
            };
            Object result = work.apply(datasets.bars(datasetId), cancelled);
            if (find(id).cancelRequested()) finish(id, "CANCELLED", null, "Cancellation requested");
            else finish(id, "COMPLETED", json(result), null);
        } catch (CancellationException exception) {
            finish(id, "CANCELLED", null, "Cancelled or time budget reached");
        } catch (IllegalArgumentException exception) {
            finish(id, "FAILED", null, exception.getMessage());
        } catch (RuntimeException exception) {
            finish(id, "FAILED", null, "Research failed; inspect server diagnostics without sharing credentials");
        }
    }

    public void cancel(String id) {
        find(id);
        jdbc.sql("update research_job set cancel_requested=true where id=? and status in ('QUEUED','RUNNING')").param(id).update();
    }

    private void finish(String id, String status, String result, String error) {
        String safeError = error == null ? null : error.substring(0, Math.min(error.length(), 500));
        transaction.executeWithoutResult(ignored -> {
            jdbc.sql("update research_job set status=?,result_json=?,error_message=?,updated_at=? where id=?")
                    .param(status).param(result).param(safeError).param(Timestamp.from(Instant.now())).param(id).update();
            alerts.publish("FAILED".equals(status) || "REJECTED".equals(status) ? "WARN" : "INFO",
                    "Research " + status.toLowerCase(), "Run " + id + (safeError == null
                            ? " finished. Open its report to review assumptions and results." : ": " + safeError));
        });
    }

    private String json(Object value) {
        try { return mapper.writeValueAsString(value); }
        catch (com.fasterxml.jackson.core.JsonProcessingException exception) {
            throw new IllegalArgumentException("Cannot serialize research configuration");
        }
    }
}
