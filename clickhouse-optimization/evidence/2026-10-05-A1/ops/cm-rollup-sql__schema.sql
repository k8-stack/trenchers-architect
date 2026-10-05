CREATE DATABASE IF NOT EXISTS ops;

-- One row per (hour, lane, outcome, table, query shape, bounded-ness).
-- `lane` is what the app said it was: the ops MCP and st-ai users are
-- their own lanes; then the `lane=` token the app stamps in
-- `log_comment` (unit P2: interactive | background | writer | ops | ai,
-- st_common::ch_shapes::lane_of reads it the same way); then priority
-- 1/10 = interactive/background; anything else is `unlaned`. `outcome`
-- splits the rows that finished from the ones that died, because on
-- 2026-09-16 the dead ones read more from Blob than the live ones.
-- `bounded` is whether
-- the query text carried a slot / block_time / partition predicate, the
-- single most important attribute of a pulse.trades read.
CREATE TABLE IF NOT EXISTS ops.ch_query_shapes_hourly
(
    hour DateTime,
    lane LowCardinality(String),
    outcome LowCardinality(String),
    main_table LowCardinality(String),
    query_kind LowCardinality(String),
    shape_hash UInt64,
    bounded UInt8,
    calls UInt64,
    read_rows UInt64,
    read_bytes UInt64,
    result_rows UInt64,
    written_rows UInt64,
    azure_bytes UInt64,
    azure_get UInt64,
    cache_bytes UInt64,
    duration_ms_sum UInt64,
    duration_ms_p50 Float32,
    duration_ms_p95 Float32,
    duration_ms_p99 Float32,
    memory_peak_max UInt64,
    shape LowCardinality(String) DEFAULT ''
)
ENGINE = MergeTree
PARTITION BY toYYYYMM(hour)
ORDER BY (hour, lane, outcome, main_table, shape_hash)
TTL hour + INTERVAL 400 DAY;

-- `shape` (unit P2, 2026-10-01): the stable family name the app stamps
-- as `log_comment = 'shape=<id> lane=<lane>'` (st_common::ch_shapes),
-- falling back to toString(shape_hash) for a statement with no shape
-- token (ad-hoc ops reads, the rollup itself, any client not yet
-- attributed). Rows rolled up before the column existed read ''.
-- shape_hash stays: it still splits one family's SQL variants.
ALTER TABLE ops.ch_query_shapes_hourly
    ADD COLUMN IF NOT EXISTS shape LowCardinality(String) DEFAULT '';

-- Decoder ring for shape_hash: the NORMALIZED text only (literals are
-- replaced by `?`, so no mint, wallet or signature value leaves
-- query_log), with the same 400-day retention as everything else here.
CREATE TABLE IF NOT EXISTS ops.ch_query_shapes
(
    shape_hash UInt64,
    main_table LowCardinality(String),
    last_seen DateTime,
    normalized String
)
ENGINE = ReplacingMergeTree(last_seen)
ORDER BY shape_hash
TTL last_seen + INTERVAL 400 DAY;

-- Parts created / merged / moved / removed per table per hour, from
-- system.part_log: the write-amplification and parts-bomb inputs.
CREATE TABLE IF NOT EXISTS ops.ch_parts_hourly
(
    hour DateTime,
    table LowCardinality(String),
    event_type LowCardinality(String),
    events UInt64,
    rows UInt64,
    bytes UInt64,
    read_bytes UInt64,
    duration_ms_sum UInt64,
    errors UInt64
)
ENGINE = MergeTree
PARTITION BY toYYYYMM(hour)
ORDER BY (hour, table, event_type)
TTL hour + INTERVAL 400 DAY;

-- Which partitions the trades/transfers reads actually touched, by the
-- partition's age at read time. This is the tiering question: if reads
-- are age-uniform, an age-based hot/cold boundary cannot reduce them.
CREATE TABLE IF NOT EXISTS ops.ch_partition_age_reads_hourly
(
    hour DateTime,
    table LowCardinality(String),
    age_bucket LowCardinality(String),
    partition_reads UInt64,
    queries UInt64
)
ENGINE = MergeTree
PARTITION BY toYYYYMM(hour)
ORDER BY (hour, table, age_bucket)
TTL hour + INTERVAL 400 DAY;

-- Hourly snapshot of system.parts per table and disk: hot vs cold bytes,
-- part counts, tiny-part counts (the never-merging cold fragments).
CREATE TABLE IF NOT EXISTS ops.ch_storage_snapshot
(
    ts DateTime,
    table LowCardinality(String),
    disk_name LowCardinality(String),
    parts UInt64,
    tiny_parts UInt64,
    partitions UInt64,
    rows UInt64,
    bytes_on_disk UInt64,
    uncompressed_bytes UInt64,
    oldest_partition String,
    newest_partition String
)
ENGINE = MergeTree
PARTITION BY toYYYYMM(ts)
ORDER BY (ts, table, disk_name)
TTL ts + INTERVAL 400 DAY;

-- Hourly key/value snapshot of the server counters the audit used
-- (cache, disk, memory, cumulative ProfileEvents). Prometheus keeps the
-- same series for 45 days; this keeps them for 400.
CREATE TABLE IF NOT EXISTS ops.ch_server_snapshot
(
    ts DateTime,
    metric LowCardinality(String),
    value Float64
)
ENGINE = MergeTree
PARTITION BY toYYYYMM(ts)
ORDER BY (metric, ts)
TTL ts + INTERVAL 400 DAY;

-- ---------------------------------------------------------------------
-- Evaluation views: the audit's questions, as SELECTs.
-- ---------------------------------------------------------------------

-- Bytes, rows, Blob and wall time per day per lane and outcome.
CREATE OR REPLACE VIEW ops.v_ch_reads_daily AS
SELECT
    toDate(hour) AS day,
    lane,
    outcome,
    sum(calls) AS total_calls,
    sum(read_bytes) AS total_read_bytes,
    sum(read_rows) AS total_read_rows,
    sum(azure_bytes) AS total_azure_bytes,
    sum(azure_get) AS total_azure_get,
    sum(cache_bytes) AS total_cache_bytes,
    round(sum(duration_ms_sum) / 3600000, 1) AS wall_hours
FROM ops.ch_query_shapes_hourly
WHERE query_kind = 'Select'
GROUP BY day, lane, outcome
ORDER BY day DESC, total_read_bytes DESC;

-- The top shapes per day with their amplification. `rows_read_per_row_out`
-- was 10^5..10^6 for the four audited shapes; the target is < 1000.
CREATE OR REPLACE VIEW ops.v_ch_top_shapes_daily AS
SELECT
    toDate(hour) AS day,
    shape_hash,
    main_table,
    lane,
    sum(calls) AS total_calls,
    sumIf(calls, outcome = 'timeout') AS timeouts,
    sumIf(calls, outcome = 'memory') AS memory_kills,
    sum(read_bytes) AS total_read_bytes,
    sum(read_rows) AS total_read_rows,
    sum(result_rows) AS total_result_rows,
    round(sum(read_rows) / greatest(sum(result_rows), 1)) AS rows_read_per_row_out,
    sum(azure_bytes) AS total_azure_bytes,
    sum(azure_get) AS total_azure_get,
    round(sum(duration_ms_sum) / greatest(sum(calls), 1)) AS avg_ms,
    max(duration_ms_p99) AS worst_hour_p99_ms,
    max(bounded) AS ever_bounded
FROM ops.ch_query_shapes_hourly
WHERE query_kind = 'Select'
GROUP BY day, shape_hash, main_table, lane
ORDER BY day DESC, total_read_bytes DESC;

-- The single most important number: unbounded pulse.trades scans per day.
CREATE OR REPLACE VIEW ops.v_ch_trades_scans_daily AS
SELECT
    toDate(hour) AS day,
    bounded,
    sum(calls) AS total_calls,
    sumIf(calls, outcome != 'finished') AS failed_calls,
    sum(read_bytes) AS total_read_bytes,
    sum(read_rows) AS total_read_rows,
    sum(azure_bytes) AS total_azure_bytes,
    round(sum(duration_ms_sum) / 3600000, 1) AS wall_hours
FROM ops.ch_query_shapes_hourly
WHERE main_table = 'pulse.trades' AND query_kind = 'Select'
GROUP BY day, bounded
ORDER BY day DESC, bounded;

-- Write amplification per table per day: merge bytes / new-part bytes.
CREATE OR REPLACE VIEW ops.v_ch_writes_daily AS
SELECT
    toDate(hour) AS day,
    table,
    sumIf(events, event_type = 'NewPart') AS new_parts,
    sumIf(bytes, event_type = 'NewPart') AS new_bytes,
    round(sumIf(rows, event_type = 'NewPart') / greatest(sumIf(events, event_type = 'NewPart'), 1)) AS rows_per_part,
    sumIf(events, event_type = 'MergeParts') AS merges,
    sumIf(bytes, event_type = 'MergeParts') AS merge_bytes,
    round(sumIf(bytes, event_type = 'MergeParts') / greatest(sumIf(bytes, event_type = 'NewPart'), 1), 1) AS write_amplification,
    sumIf(events, event_type = 'MovePart') AS moves,
    sum(errors) AS errors
FROM ops.ch_parts_hourly
GROUP BY day, table
ORDER BY day DESC, merge_bytes DESC;

-- Share of partition reads by partition age, per day and table.
CREATE OR REPLACE VIEW ops.v_ch_partition_age_daily AS
SELECT
    toDate(hour) AS day,
    table,
    age_bucket,
    sum(partition_reads) AS reads,
    round(100 * sum(partition_reads) / sum(sum(partition_reads)) OVER (PARTITION BY day, table), 1) AS pct
FROM ops.ch_partition_age_reads_hourly
GROUP BY day, table, age_bucket
ORDER BY day DESC, table, age_bucket;

-- Latest storage picture per table and disk.
CREATE OR REPLACE VIEW ops.v_ch_storage_latest AS
SELECT *
FROM ops.ch_storage_snapshot
WHERE ts = (SELECT max(ts) FROM ops.ch_storage_snapshot)
ORDER BY bytes_on_disk DESC;

-- Daily deltas of the cumulative server counters (Blob bytes, GETs,
-- cache bytes, merged bytes, inserted rows): the same numbers Prometheus
-- has, kept for 400 days. A server restart resets the counters; the
-- `greatest(.., 0)` clamps that hour to zero instead of a negative.
CREATE OR REPLACE VIEW ops.v_ch_counters_daily AS
SELECT
    toDate(ts) AS day,
    metric,
    sum(greatest(delta, 0)) AS value
FROM
(
    SELECT
        ts,
        metric,
        value - lagInFrame(value, 1, value) OVER (PARTITION BY metric ORDER BY ts) AS delta
    FROM ops.ch_server_snapshot
    WHERE metric LIKE 'ProfileEvent_%'
)
GROUP BY day, metric
ORDER BY day DESC, metric;

-- ---------------------------------------------------------------------
-- Scoreboard (ClickHouse optimization program, unit P4a, 2026-10-02).
--
-- The 18 numbers the program is judged on (architect/clickhouse-
-- optimization/00-plan.md §5, query contract evidence/scoreboard.sql)
-- were measured once by hand at P4. These three tables fold the
-- SQL-only ones every hour so st-indexerd can publish them as
-- Prometheus gauges (st_indexer_ch_scoreboard, crates/st-indexer/src/
-- ch_scoreboard.rs) and the recording rules in k8s/frankfurt/monitoring/
-- clickhouse-scoreboard-rules.yaml can name them clickhouse:scoreboard:*.
-- Definitions are the P4 statements verbatim except where a comment
-- says otherwise; checked against the P4 baseline day 2026-09-30.
-- ---------------------------------------------------------------------

-- One row per (hour, family, shape, outcome) of SELECTs.
-- family 'all' = every SELECT of every user (scoreboard 1-4, 11),
-- shape ''. The other families are scoreboard 5-7, with the P4
-- membership predicates (evidence/scoreboard.sql §5-§7):
--   counters                 pulse.trades counter rebuild (hash list,
--                            `toUInt64(count()) AS tx_count`, or P2
--                            shape=counters_rebuild), all users
--   point_coverage / point_creates / point_holder_book_meta
--                            first table + `LIMIT 1`, user trenchers
--   point_graduations / point_mint_daily
--                            first table, user trenchers
--   chart_1s / chart_1m / chart_1h / chart_1d
--                            candles_1s '1 SECOND', candles_1m '1 MINUTE'
--                            / '1 HOUR' / '1 DAY', user trenchers
-- `shape` is the P2 shape id from log_comment (`shape=<id>`) when the
-- statement carries one, else toString(normalized_query_hash), the same
-- fallback ops.ch_query_shapes_hourly.shape uses once P2 lands. So the
-- families key by hash today and light up by shape id with no change
-- here. `outcome` is finished (QueryFinish) or killed
-- (ExceptionWhileProcessing), the P4 split. `latency` merges across
-- hours (quantilesTDigestMerge); on 2026-09-30 it read 6 / 62.7 / 785.7
-- ms against the exact 6 / 63 / 786.
CREATE TABLE IF NOT EXISTS ops.ch_scoreboard_reads_hourly
(
    hour DateTime,
    family LowCardinality(String),
    shape String,
    outcome LowCardinality(String),
    calls UInt64,
    c159 UInt64,
    read_rows UInt64,
    read_bytes UInt64,
    result_rows UInt64,
    azure_get UInt64,
    azure_bytes UInt64,
    latency AggregateFunction(quantilesTDigest(0.5, 0.95, 0.99), UInt64)
)
ENGINE = MergeTree
PARTITION BY toYYYYMM(hour)
ORDER BY (hour, family, shape, outcome)
TTL hour + INTERVAL 400 DAY;

-- Hourly counts for scoreboard 8-10: part_log of database `pulse`
-- (new_parts, merge_write_bytes, mutate_parts; ops.ch_parts_hourly has
-- no database column and also folds `wt`, so it reads ~1.7 % high
-- against the P4 definition) and finished ALTER/DELETE statements
-- (alter_update, alter_delete, lightweight_delete, drop_partition).
CREATE TABLE IF NOT EXISTS ops.ch_scoreboard_events_hourly
(
    hour DateTime,
    measure LowCardinality(String),
    value UInt64
)
ENGINE = MergeTree
PARTITION BY toYYYYMM(hour)
ORDER BY (hour, measure)
TTL hour + INTERVAL 400 DAY;

-- Once a day, for the last complete UTC day partition of pulse.trades:
-- scoreboard 15 (forked_signatures, forked_rows) and 16
-- (dup_rows_sig_evt, dup_rows_full_key). ~10 s each on one partition,
-- so they run once per day, not hourly (the job script skips a day
-- already present).
CREATE TABLE IF NOT EXISTS ops.ch_scoreboard_daily
(
    day Date,
    measure LowCardinality(String),
    value UInt64,
    measured_at DateTime DEFAULT now()
)
ENGINE = MergeTree
PARTITION BY toYYYYMM(day)
ORDER BY (day, measure)
TTL day + INTERVAL 400 DAY;
