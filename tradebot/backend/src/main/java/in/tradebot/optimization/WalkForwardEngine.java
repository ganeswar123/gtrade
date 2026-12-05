package in.tradebot.optimization;

import in.tradebot.backtest.BacktestResult;
import in.tradebot.historical.Candle;
import java.math.BigDecimal;
import java.math.RoundingMode;
import java.time.Instant;
import java.util.ArrayList;
import java.util.List;
import java.util.function.BooleanSupplier;
import org.springframework.stereotype.Component;

@Component
public class WalkForwardEngine {
    public record Request(OptimizationEngine.Request selection, int testBars, int foldCount) {
        public Request {
            if (selection == null || testBars < 2 || testBars > 10000 || foldCount < 2 || foldCount > 10
                    || (long) foldCount * selection.maxTrials() > 100) {
                throw new IllegalArgumentException("Walk-forward requires 2–10 folds, 2–10000 test bars, and at most 100 total trials");
            }
        }
    }
    public record Fold(int number, Instant testStart, Instant testEnd, OptimizationEngine.Result study) {}
    public record Result(String objective, List<OptimizationEngine.Candidate> candidates,
                         OptimizationEngine.Candidate selected, BacktestResult holdout, String warning, List<Fold> folds) {}
    private final OptimizationEngine optimization;
    public WalkForwardEngine(OptimizationEngine optimization) { this.optimization = optimization; }

    public Result run(List<Candle> bars, Request request, BooleanSupplier cancelled) {
        int testStart = request.selection().validationEndIndex() + request.selection().embargoBars();
        if ((long) testStart + (long) request.testBars() * request.foldCount() > bars.size()) {
            throw new IllegalArgumentException("Dataset cannot cover every complete walk-forward test fold");
        }
        long deadline = System.nanoTime() + request.selection().maxSeconds() * 1_000_000_000L;
        BooleanSupplier stop = () -> cancelled.getAsBoolean() || System.nanoTime() > deadline;
        var folds = new ArrayList<Fold>();
        var trades = new ArrayList<BacktestResult.Trade>();
        var equity = new ArrayList<BacktestResult.EquityPoint>();
        BigDecimal cumulative = BigDecimal.ZERO;
        BigDecimal initial = request.selection().base().initialCapital();
        BigDecimal peak = initial;
        BigDecimal drawdown = BigDecimal.ZERO;
        for (int fold = 0; fold < request.foldCount(); fold++) {
            int offset = fold * request.testBars();
            int end = offset + testStart + request.testBars();
            var study = optimization.run(bars.subList(offset, end), request.selection(), stop);
            if (study.selected() == null) {
                throw new IllegalArgumentException("Fold " + (fold + 1) + " has no eligible candidate; no incomplete walk-forward total is reported");
            }
            var test = study.holdout();
            folds.add(new Fold(fold + 1, bars.get(offset + testStart).time(), bars.get(end - 1).time(), study));
            for (var point : test.equity()) {
                var value = point.value().add(cumulative);
                equity.add(new BacktestResult.EquityPoint(point.time(), value));
                peak = peak.max(value);
                drawdown = drawdown.max(peak.subtract(value).divide(peak, 10, RoundingMode.HALF_UP));
            }
            cumulative = cumulative.add(test.netPnl());
            trades.addAll(test.trades());
        }
        BigDecimal gain = trades.stream().map(BacktestResult.Trade::netPnl).filter(p -> p.signum() > 0).reduce(BigDecimal.ZERO, BigDecimal::add);
        BigDecimal loss = trades.stream().map(BacktestResult.Trade::netPnl).filter(p -> p.signum() < 0).reduce(BigDecimal.ZERO, BigDecimal::add).abs();
        long wins = trades.stream().filter(t -> t.netPnl().signum() > 0).count();
        var combined = new BacktestResult("bar-engine-1", cumulative, initial.add(cumulative), drawdown, trades.size(),
                trades.isEmpty() ? null : BigDecimal.valueOf(wins).divide(BigDecimal.valueOf(trades.size()),10,RoundingMode.HALF_UP),
                loss.signum() == 0 ? null : gain.divide(loss,10,RoundingMode.HALF_UP), List.copyOf(trades),List.copyOf(equity),
                List.of("Only non-overlapping chronological out-of-sample test segments are combined",
                        "Each fold starts flat with the same fixed capital; sizing is not compounded across folds",
                        "Parameters are reselected using preceding train/validation windows only",
                        "All single-run execution and estimated-cost limitations still apply"));
        return new Result("Rolling selection by preceding validation P&L", List.of(), null, combined,
                "Research only: repeated studies and parameter selection can overfit. No automatic live promotion.", List.copyOf(folds));
    }
}
