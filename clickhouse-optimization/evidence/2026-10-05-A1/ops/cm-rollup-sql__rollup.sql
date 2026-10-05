-- Parameter: {window_hours:UInt32}. Every INSERT skips hours already
-- present, so the job is idempotent and self-healing after a missed run.

INSERT INTO ops.ch_query_shapes_hourly
    (hour, lane, outcome, main_table, query_kind, shape_hash, bounded, calls,
     read_rows, read_bytes, result_rows, written_rows, azure_bytes, azure_get,
     cache_bytes, duration_ms_sum, duration_ms_p50, duration_ms_p95,
     duration_ms_p99, memory_peak_max, shape)
SELECT
    toStartOfHour(event_time) AS hour,
    multiIf(user = 'ops_mcp_ro', 'ops', user = 'st_ai_ro', 'ai',
            extract(log_comment, '(?:^|\\s)lane=(interactive|background|writer|ops|ai)(?:\\s|$)') != '',
            extract(log_comment, '(?:^|\\s)lane=(interactive|background|writer|ops|ai)(?:\\s|$)'),
            Settings['priority'] = '1', 'interactive',
            Settings['priority'] = '10', 'background', 'unlaned') AS lane,
    multiIf(type = 'QueryFinish', 'finished',
            exception_code = 159, 'timeout',
            exception_code = 241, 'memory',
            exception_code IN (158, 307), 'read_limit',
            exception_code = 394, 'cancelled', 'error') AS outcome,
    if(empty(tables), 'none',
       arrayFirst(t -> NOT startsWith(t, 'system.'), arrayConcat(tables, ['other']))) AS main_table,
    query_kind,
    normalized_query_hash AS shape_hash,
    toUInt8(match(query, 'slot\\s*(>|>=|BETWEEN)')
         OR match(query, 'block_time\\s*(>|>=|BETWEEN)')
         OR match(query, 'toYYYYMMDD\\(block_time\\)')
         OR match(query, '_partition_id')) AS bounded,
    count() AS calls,
    sum(read_rows) AS read_rows_sum,
    sum(read_bytes) AS read_bytes_sum,
    sum(result_rows) AS result_rows_sum,
    sum(written_rows) AS written_rows_sum,
    sum(ProfileEvents['ReadBufferFromAzureBytes']) AS azure_bytes,
    sum(ProfileEvents['AzureGetObject']) AS azure_get,
    sum(ProfileEvents['CachedReadBufferReadFromCacheBytes']) AS cache_bytes,
    sum(query_duration_ms) AS duration_ms_sum,
    toFloat32(quantile(0.5)(query_duration_ms)) AS duration_ms_p50,
    toFloat32(quantile(0.95)(query_duration_ms)) AS duration_ms_p95,
    toFloat32(quantile(0.99)(query_duration_ms)) AS duration_ms_p99,
    max(memory_usage) AS memory_peak_max,
    if(extract(log_comment, 'shape=(\\w+)') = '',
       toString(normalized_query_hash),
       extract(log_comment, 'shape=(\\w+)')) AS shape
FROM system.query_log
WHERE event_date >= toDate(now() - INTERVAL {window_hours:UInt32} HOUR) - 1
  AND event_time >= toStartOfHour(now()) - INTERVAL {window_hours:UInt32} HOUR
  AND event_time < toStartOfHour(now())
  AND type != 'QueryStart'
  AND toStartOfHour(event_time) NOT IN
      (SELECT DISTINCT hour FROM ops.ch_query_shapes_hourly
        WHERE hour >= toStartOfHour(now()) - INTERVAL {window_hours:UInt32} HOUR)
GROUP BY hour, lane, outcome, main_table, query_kind, shape_hash, bounded, shape;

INSERT INTO ops.ch_query_shapes
SELECT
    normalized_query_hash AS shape_hash,
    if(empty(tables), 'none',
       arrayFirst(t -> NOT startsWith(t, 'system.'), arrayConcat(tables, ['other']))) AS main_table,
    max(event_time) AS last_seen,
    -- 24.8 has no normalized_query column; normalizeQuery() derives it
    -- and replaces every literal with `?`.
    substring(normalizeQuery(argMax(query, event_time)), 1, 4000) AS normalized
FROM system.query_log
WHERE event_date >= toDate(now() - INTERVAL {window_hours:UInt32} HOUR) - 1
  AND event_time >= toStartOfHour(now()) - INTERVAL {window_hours:UInt32} HOUR
  AND event_time < toStartOfHour(now())
  AND type != 'QueryStart'
  AND normalized_query_hash NOT IN
      (SELECT shape_hash FROM ops.ch_query_shapes
        WHERE last_seen >= now() - INTERVAL 7 DAY)
GROUP BY shape_hash, main_table;

INSERT INTO ops.ch_parts_hourly
SELECT
    toStartOfHour(event_time) AS hour,
    table,
    event_type,
    count() AS events,
    sum(rows) AS rows_sum,
    sum(size_in_bytes) AS bytes_sum,
    sum(read_bytes) AS read_bytes_sum,
    sum(duration_ms) AS duration_ms_sum,
    countIf(error != 0) AS errors
FROM system.part_log
WHERE event_date >= toDate(now() - INTERVAL {window_hours:UInt32} HOUR) - 1
  AND event_time >= toStartOfHour(now()) - INTERVAL {window_hours:UInt32} HOUR
  AND event_time < toStartOfHour(now())
  AND database IN ('pulse', 'wt')
  AND toStartOfHour(event_time) NOT IN
      (SELECT DISTINCT hour FROM ops.ch_parts_hourly
        WHERE hour >= toStartOfHour(now()) - INTERVAL {window_hours:UInt32} HOUR)
GROUP BY hour, table, event_type;

-- On this server (24.8.14.39, measured 2026-09-16) query_log.partitions
-- holds `database.table.partition_id`, e.g. `pulse.trades.20260916` or
-- `pulse.creates.all` for a tuple()-partitioned table. Only the daily
-- partitions of trades/transfers are age-classifiable; everything else is
-- dropped by the regex BEFORE any date parsing, and the parse itself is the
-- OrNull form, so an unexpected element can never abort the multiquery
-- (which would also skip the storage and server snapshots after it).
INSERT INTO ops.ch_partition_age_reads_hourly
SELECT
    hour,
    tbl,
    multiIf(age_days <= 1, '0-1d', age_days <= 7, '2-7d', age_days <= 30, '8-30d',
            age_days <= 60, '31-60d', age_days <= 180, '61-180d', '>180d') AS age_bucket,
    count() AS partition_reads,
    uniq(query_id) AS queries
FROM
(
    SELECT
        hour,
        query_id,
        p,
        splitByChar('.', p)[2] AS tbl,
        dateDiff('day', toDate(parseDateTimeBestEffortOrNull(splitByChar('.', p)[-1])), toDate(hour)) AS age_days
    FROM
    (
        SELECT toStartOfHour(event_time) AS hour, query_id, arrayJoin(partitions) AS p
        FROM system.query_log
        WHERE event_date >= toDate(now() - INTERVAL {window_hours:UInt32} HOUR) - 1
          AND event_time >= toStartOfHour(now()) - INTERVAL {window_hours:UInt32} HOUR
          AND event_time < toStartOfHour(now())
          AND type != 'QueryStart'
          AND (has(tables, 'pulse.trades') OR has(tables, 'pulse.transfers'))
          AND toStartOfHour(event_time) NOT IN
              (SELECT DISTINCT hour FROM ops.ch_partition_age_reads_hourly
                WHERE hour >= toStartOfHour(now()) - INTERVAL {window_hours:UInt32} HOUR)
    )
    WHERE match(p, '^pulse\\.(trades|transfers)\\.\\d{8}$')
)
WHERE age_days IS NOT NULL
GROUP BY hour, tbl, age_bucket;

INSERT INTO ops.ch_storage_snapshot
SELECT
    toStartOfHour(now()) AS ts,
    table,
    disk_name,
    count() AS parts,
    countIf(bytes_on_disk < 10485760) AS tiny_parts,
    uniq(partition) AS partitions,
    sum(rows) AS rows_sum,
    sum(bytes_on_disk) AS bytes_on_disk_sum,
    sum(data_uncompressed_bytes) AS uncompressed_sum,
    min(partition) AS oldest_partition,
    max(partition) AS newest_partition
FROM system.parts
WHERE active AND database IN ('pulse', 'wt')
  AND toStartOfHour(now()) NOT IN
      (SELECT DISTINCT ts FROM ops.ch_storage_snapshot WHERE ts >= now() - INTERVAL 1 DAY)
GROUP BY table, disk_name;

INSERT INTO ops.ch_server_snapshot
SELECT ts, metric, value
FROM
(
    SELECT toStartOfHour(now()) AS ts, metric, value
    FROM system.asynchronous_metrics
    WHERE metric IN ('FilesystemCacheBytes', 'MarkCacheBytes', 'IndexMarkCacheBytes', 'MemoryResident',
                     'OSMemoryCached', 'OSMemoryAvailable', 'DiskUsed_default', 'DiskAvailable_default',
                     'TotalPartsOfMergeTreeTables', 'TotalBytesOfMergeTreeTables', 'MaxPartCountForPartition', 'Uptime')
    UNION ALL
    SELECT toStartOfHour(now()), 'FilesystemCacheUsedBytes', toFloat64(sum(size)) FROM system.filesystem_cache
    UNION ALL
    SELECT toStartOfHour(now()), 'FilesystemCacheSegments', toFloat64(count()) FROM system.filesystem_cache
    UNION ALL
    SELECT toStartOfHour(now()), concat('ProfileEvent_', event), toFloat64(value)
    FROM system.events
    WHERE event IN ('ReadBufferFromAzureBytes', 'AzureGetObject', 'AzureUpload',
                    'CachedReadBufferReadFromCacheBytes', 'CachedReadBufferReadFromSourceBytes',
                    'FilesystemCacheEvictedBytes', 'MergedUncompressedBytes', 'MergedRows',
                    'InsertedRows', 'InsertQuery', 'SelectQuery', 'FailedSelectQuery',
                    'SelectedRows', 'ReadCompressedBytes', 'OSReadBytes')
    UNION ALL
    SELECT toStartOfHour(now()), concat('Metric_', metric), toFloat64(value)
    FROM system.metrics
    WHERE metric IN ('PartsActive', 'PartsOutdated', 'PartsCompact', 'PartsWide', 'Query', 'Merge', 'MemoryTracking')
)
WHERE ts NOT IN (SELECT DISTINCT ts FROM ops.ch_server_snapshot WHERE ts >= now() - INTERVAL 1 DAY);
