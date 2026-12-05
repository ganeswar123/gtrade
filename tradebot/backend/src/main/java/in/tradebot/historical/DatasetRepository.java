package in.tradebot.historical;

import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.sql.Timestamp;
import java.time.Instant;
import java.time.LocalTime;
import java.util.HexFormat;
import java.util.List;
import java.util.UUID;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Repository;

@Repository
public class DatasetRepository {
    public record Dataset(String id, String label, String instrumentId, String segment, int intervalMinutes,
                          Instant startAt, Instant endAt, String checksum, int barCount, String metadata) {}
    private final JdbcClient jdbc;
    private final ObjectMapper mapper;
    public DatasetRepository(JdbcClient jdbc, ObjectMapper mapper) { this.jdbc = jdbc; this.mapper = mapper; }

    public List<Dataset> list() {
        return jdbc.sql("select id,label,instrument_id,segment,interval_minutes,start_at,end_at,checksum,bar_count,metadata from historical_dataset order by created_at desc")
                .query((rs, row) -> new Dataset(rs.getString("id"), rs.getString("label"), rs.getString("instrument_id"),
                        rs.getString("segment"), rs.getInt("interval_minutes"), rs.getTimestamp("start_at").toInstant(),
                        rs.getTimestamp("end_at").toInstant(), rs.getString("checksum"), rs.getInt("bar_count"), rs.getString("metadata"))).list();
    }
    public Dataset find(String id) {
        return list().stream().filter(d -> d.id().equals(id)).findFirst().orElseThrow(() -> new IllegalArgumentException("Unknown dataset"));
    }
    public List<Candle> bars(String id) {
        var json = jdbc.sql("select candles from historical_dataset where id=?").param(id).query(String.class)
                .optional().orElseThrow(() -> new IllegalArgumentException("Unknown dataset"));
        try { return mapper.readValue(json, new TypeReference<List<Candle>>() {}); }
        catch (java.io.IOException exception) { throw new IllegalStateException("Stored dataset is unreadable"); }
    }
    public Dataset save(HistoricalRequest request, List<Candle> bars) {
        validate(bars, request.intervalMinutes());
        try {
            String json = mapper.writeValueAsString(bars);
            String metadata = mapper.writeValueAsString(request);
            String checksum = HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256")
                    .digest((metadata + "\n" + json).getBytes(StandardCharsets.UTF_8)));
            String id = UUID.randomUUID().toString();
            jdbc.sql("insert into historical_dataset(id,account_id,label,instrument_id,segment,interval_minutes,start_at,end_at,checksum,bar_count,metadata,candles,created_at) values (?,?,?,?,?,?,?,?,?,?,?,?,?)")
                    .params(id, request.accountId(), request.label(), request.instrumentId(), request.segment(), request.intervalMinutes(),
                            Timestamp.from(bars.get(0).time()), Timestamp.from(bars.get(bars.size()-1).time()), checksum, bars.size(), metadata, json,
                            Timestamp.from(Instant.now())).update();
            return find(id);
        } catch (java.security.NoSuchAlgorithmException | com.fasterxml.jackson.core.JsonProcessingException exception) {
            throw new IllegalStateException("Cannot persist historical dataset");
        }
    }

    static void validate(List<Candle> bars, int interval) {
        if (bars == null || bars.size() < 2 || bars.size() > 100000) throw new IllegalArgumentException("Dataset requires 2 to 100000 bars");
        for (int i = 0; i < bars.size(); i++) {
            var local = bars.get(i).time().atZone(in.tradebot.strategy.Strategies.EXCHANGE_ZONE);
            if (local.getDayOfWeek().getValue() > 5 || local.toLocalTime().isBefore(LocalTime.of(9,15))
                    || !local.toLocalTime().isBefore(LocalTime.of(15,30))) {
                throw new IllegalArgumentException("Nonstandard cash-equity session encountered; special-session calendar support is required");
            }
            if (i > 0) {
                var previous = bars.get(i-1).time().atZone(in.tradebot.strategy.Strategies.EXCHANGE_ZONE);
                if (!bars.get(i).time().isAfter(bars.get(i-1).time())) throw new IllegalArgumentException("Duplicate or unordered candle timestamps");
                if (previous.toLocalDate().equals(local.toLocalDate())
                        && java.time.Duration.between(previous, local).toMinutes() != interval) {
                    throw new IllegalArgumentException("Missing or irregular intra-session bars; incomplete datasets cannot be backtested");
                }
            }
        }
    }
}
