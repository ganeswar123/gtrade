package in.tradebot.optimization;

import in.tradebot.backtest.*;
import in.tradebot.historical.Candle;
import in.tradebot.strategy.StrategySpec;
import java.math.BigDecimal;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Random;
import java.util.concurrent.CancellationException;
import java.util.function.BooleanSupplier;
import org.springframework.stereotype.Component;

@Component
public class OptimizationEngine {
    public enum Search { GRID, RANDOM }
    public record Request(BacktestConfig base, List<Integer> fastPeriods, List<Integer> slowPeriods,
                          Search search, int maxTrials, long seed, int trainEndIndex, int validationEndIndex,
                          int embargoBars, int minimumTrades, int maxSeconds) {
        public Request {
            if (base == null || fastPeriods == null || slowPeriods == null || fastPeriods.isEmpty() || slowPeriods.isEmpty()
                    || fastPeriods.size() > 50 || slowPeriods.size() > 50 || search == null || maxTrials < 1 || maxTrials > 100
                    || minimumTrades < 1 || maxSeconds < 1 || maxSeconds > 300 || trainEndIndex < 2 || validationEndIndex <= trainEndIndex) {
                throw new IllegalArgumentException("Invalid bounded optimization request");
            }
            fastPeriods = List.copyOf(fastPeriods);
            slowPeriods = List.copyOf(slowPeriods);
            if (base.strategy().kind() != StrategySpec.Kind.EMA_CROSSOVER) {
                throw new IllegalArgumentException("Parameter search currently supports EMA crossover; other template dimensions require explicit ranges");
            }
            int longest = slowPeriods.stream().mapToInt(Integer::intValue).max().orElseThrow();
            if (longest > 500 || embargoBars < longest || embargoBars > 1000) {
                throw new IllegalArgumentException("Embargo must cover the largest EMA lookback, with a maximum of 1000 bars");
            }
        }
    }
    public record Candidate(int fast, int slow, BigDecimal trainingPnl, BigDecimal validationPnl,
                            int validationTrades, boolean eligible) {}
    public record Result(String objective, List<Candidate> candidates, Candidate selected,
                         BacktestResult holdout, String warning) {}
    private final BacktestEngine engine;
    public OptimizationEngine(BacktestEngine engine) { this.engine = engine; }

    public Result run(List<Candle> bars, Request request, BooleanSupplier cancelled) {
        int validationStart = request.trainEndIndex() + request.embargoBars();
        int holdoutStart = request.validationEndIndex() + request.embargoBars();
        if (validationStart + 2 > request.validationEndIndex() || holdoutStart + 2 > bars.size()) {
            throw new IllegalArgumentException("Training, embargo, validation and untouched holdout must all fit the dataset");
        }
        var combinations = new ArrayList<int[]>();
        for (int fast : new LinkedHashSet<>(request.fastPeriods())) {
            for (int slow : new LinkedHashSet<>(request.slowPeriods())) {
                if (fast < 1 || slow < 2 || slow > 500) throw new IllegalArgumentException("EMA periods are outside supported bounds");
                if (fast < slow) combinations.add(new int[] {fast, slow});
            }
        }
        if (combinations.isEmpty()) throw new IllegalArgumentException("No valid fast < slow combinations");
        if (request.search() == Search.GRID && combinations.size() > request.maxTrials()) {
            throw new IllegalArgumentException("Grid exceeds trial budget; reduce ranges or use random search");
        }
        if (request.search() == Search.RANDOM) java.util.Collections.shuffle(combinations, new Random(request.seed()));
        long deadline = System.nanoTime() + request.maxSeconds() * 1_000_000_000L;
        BooleanSupplier stop = () -> cancelled.getAsBoolean() || System.nanoTime() > deadline;
        var candidates = new ArrayList<Candidate>();
        for (var pair : combinations.subList(0, Math.min(combinations.size(), request.maxTrials()))) {
            if (stop.getAsBoolean()) throw new CancellationException("Optimization cancelled or time budget reached");
            var config = withPeriods(request.base(), pair[0], pair[1]);
            var train = engine.run(bars.subList(0, request.trainEndIndex()), config, stop);
            var validation = engine.run(bars.subList(validationStart, request.validationEndIndex()), config, stop);
            candidates.add(new Candidate(pair[0], pair[1], train.netPnl(), validation.netPnl(), validation.tradeCount(),
                    train.tradeCount() >= request.minimumTrades() && validation.tradeCount() >= request.minimumTrades()));
        }
        var selected = candidates.stream().filter(Candidate::eligible)
                .max(Comparator.comparing(Candidate::validationPnl).thenComparing(c -> -c.slow()).thenComparing(c -> -c.fast()))
                .orElse(null);
        var holdout = selected == null ? null : engine.run(bars.subList(holdoutStart, bars.size()),
                withPeriods(request.base(), selected.fast(), selected.slow()), stop);
        return new Result("Maximum validation net P&L, subject to minimum training and validation trades", List.copyOf(candidates), selected, holdout,
                "Single chronological split; windows start flat and warm up independently. No holdout-based ranking or live promotion. Repeated manual studies can still overfit the holdout.");
    }
    private BacktestConfig withPeriods(BacktestConfig base, int fast, int slow) {
        return new BacktestConfig(new StrategySpec(StrategySpec.Kind.EMA_CROSSOVER, fast, slow, base.strategy().openingRangeMinutes()),
                base.initialCapital(), base.quantity(), base.lotSize(), base.stopFraction(), base.targetFraction(),
                base.slippageBps(), base.chargeBps(), base.fixedChargePerOrder());
    }
}
