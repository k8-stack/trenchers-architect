-- =====================================================================================================
-- ClickHouse optimization program: SCOREBOARD QUERIES (the contract for 00-plan.md §5)
-- Created by unit P4 (baseline) on 2026-10-01. Reuse VERBATIM; change only the window line.
--
-- Run each statement ON ITS OWN via ops MCP ch_query (user ops_mcp_ro, read-only). The proxy fails
-- with 503 "error trying to reach service: EOF" when >2 queries run concurrently: one at a time,
-- retry once. Never use system.parts_columns.
--
-- WINDOW. Every query_log / part_log query starts with a window line. Two standard windows:
--   (a) last complete UTC day:  WITH toDateTime('YYYY-MM-DD 00:00:00', 'UTC') AS t0, t0 + INTERVAL 1 DAY AS t1
--   (b) trailing 24 h:          WITH now() - INTERVAL 24 HOUR AS t0, now() AS t1
-- The text below uses window (a) for the P4 baseline day 2026-09-30. The event_date predicate keeps
-- the scan on the two date partitions of the log table.
--
-- PromQL is in comment blocks (prom_query on cluster franktrench-production). For "last complete day"
-- append `@ <epoch of t1>` to the range selector (2026-10-01 00:00 UTC = 1790812800); for trailing
-- 24 h drop the `@`.
--
-- After unit P2 ships (log_comment shape ids), metrics 5-7 must be re-keyed on
-- extract(log_comment, 'shape=([^ ]+)') instead of normalized_query_hash / tables[1] / regex.
-- =====================================================================================================


-- -----------------------------------------------------------------------------------------------------
-- 1-4. SELECT bytes/day (finished vs killed), rows read per row returned, SELECT p50/p95/p99,
--      Code-159 kills/day.
--   unit: rb_TB = TB (1e12 bytes) read; rows_per_result_row = read_rows / result_rows (finished row is
--         the scoreboard number; killed rows return 0 so their ratio is meaningless);
--         p50/p95/p99 = query_duration_ms, exact quantiles; c159 = count of exception_code 159.
--   scope: all users (trenchers + ops_mcp_ro + ...), query_kind = 'Select'.
--   Scoreboard: "SELECT bytes/day" = rb_TB(QueryFinish) + rb_TB(ExceptionWhileProcessing);
--               "p50/p95/p99" = QueryFinish row; "killed/day" = c159 of the ExceptionWhileProcessing row.
-- -----------------------------------------------------------------------------------------------------
WITH toDateTime('2026-09-30 00:00:00', 'UTC') AS t0, t0 + INTERVAL 1 DAY AS t1
SELECT now() AS ts, type, count() AS n, round(sum(read_rows)/1e9,2) AS rr_G, round(sum(read_bytes)/1e12,2) AS rb_TB, sum(result_rows) AS res_rows,
  round(sum(read_rows)/greatest(sum(result_rows),1)) AS rows_per_result_row,
  quantileExact(0.5)(query_duration_ms) AS p50, quantileExact(0.95)(query_duration_ms) AS p95, quantileExact(0.99)(query_duration_ms) AS p99,
  countIf(exception_code = 159) AS c159
FROM system.query_log
WHERE event_date IN (toDate(t0), toDate(t1)) AND event_time >= t0 AND event_time < t1
  AND type IN ('QueryFinish','ExceptionWhileProcessing') AND query_kind = 'Select'
GROUP BY type ORDER BY type LIMIT 10;


-- -----------------------------------------------------------------------------------------------------
-- 5. Single-mint counter family: rows read per call on pulse.trades.
--   Family = the two known hashes plus any variant whose text contains `toUInt64(count()) AS tx_count`.
--   unit: rows_per_call = sum(read_rows)/calls (scoreboard number, all variants weighted by calls);
--         rows_p50 shows the skew (most calls are small mints, the mean is carried by hot mints).
-- -----------------------------------------------------------------------------------------------------
WITH toDateTime('2026-09-30 00:00:00', 'UTC') AS t0, t0 + INTERVAL 1 DAY AS t1
SELECT now() AS ts, normalized_query_hash AS h, any(user) AS usr, count() AS calls, countIf(type != 'QueryFinish') AS killed,
  round(sum(read_rows)/count()) AS rows_per_call, round(quantileExact(0.5)(read_rows)) AS rows_p50, round(sum(read_bytes)/1e12,2) AS rb_TB,
  quantileExact(0.95)(query_duration_ms) AS p95_ms, min(event_time) AS first_seen, max(event_time) AS last_seen
FROM system.query_log
WHERE event_date IN (toDate(t0), toDate(t1)) AND event_time >= t0 AND event_time < t1
  AND type IN ('QueryFinish','ExceptionWhileProcessing') AND query_kind = 'Select'
  AND has(tables, 'pulse.trades')
  AND (normalized_query_hash IN (1980060604353290175, 9599371870107165099) OR position(query, 'toUInt64(count()) AS tx_count') > 0)
GROUP BY h ORDER BY calls DESC LIMIT 20;


-- -----------------------------------------------------------------------------------------------------
-- 6. Point-lookup tables: rows read per call (coverage, creates, holder_book_meta, graduations, mint_daily).
--   Keyed by first table and by "LIMIT 1" shape (limit1 = 1 is the point shape; for graduations and
--   mint_daily every family is a point/few-row shape without LIMIT 1, result_rows_per_call ~1-2).
--   unit: rows_per_call (mean), rows_p50/p95, result_rows_per_call. User trenchers only.
-- -----------------------------------------------------------------------------------------------------
WITH toDateTime('2026-09-30 00:00:00', 'UTC') AS t0, t0 + INTERVAL 1 DAY AS t1
SELECT now() AS ts, arrayElement(tables,1) AS tbl, match(query, '(?i)LIMIT\\s+1\\b') AS limit1, count() AS calls, uniq(normalized_query_hash) AS families,
  round(sum(read_rows)/count()) AS rows_per_call, quantileExact(0.5)(read_rows) AS rows_p50, quantileExact(0.95)(read_rows) AS rows_p95,
  round(sum(result_rows)/count(),2) AS result_rows_per_call, quantileExact(0.95)(query_duration_ms) AS p95_ms
FROM system.query_log
WHERE event_date IN (toDate(t0), toDate(t1)) AND event_time >= t0 AND event_time < t1
  AND type IN ('QueryFinish','ExceptionWhileProcessing') AND query_kind = 'Select' AND user = 'trenchers'
  AND arrayElement(tables,1) IN ('pulse.coverage','pulse.creates','pulse.holder_book_meta','pulse.graduations','pulse.mint_daily')
GROUP BY tbl, limit1 ORDER BY tbl, limit1 LIMIT 20;


-- -----------------------------------------------------------------------------------------------------
-- 7. Chart reads: rows per call by resolution on candles_1s / candles_1m.
--   Resolution = extract(query, 'toStartOfInterval\(ts, INTERVAL (\d+ \w+)\)'); '' = no bucketing
--   (raw rung read). Scoreboard: 1 s = candles_1s '1 SECOND'; 1 m = candles_1m '1 MINUTE';
--   1 h = candles_1m '1 HOUR'; 1 d = candles_1m '1 DAY'. User trenchers only.
-- -----------------------------------------------------------------------------------------------------
WITH toDateTime('2026-09-30 00:00:00', 'UTC') AS t0, t0 + INTERVAL 1 DAY AS t1
SELECT now() AS ts, arrayElement(tables,1) AS tbl, extract(query, 'toStartOfInterval\\(ts, INTERVAL (\\d+ \\w+)\\)') AS ivl, count() AS calls, uniq(normalized_query_hash) AS families,
  round(sum(read_rows)/count()) AS rows_per_call, quantileExact(0.5)(read_rows) AS rows_p50, quantileExact(0.95)(read_rows) AS rows_p95,
  round(sum(result_rows)/count()) AS result_rows_per_call, quantileExact(0.95)(query_duration_ms) AS p95_ms, countIf(type != 'QueryFinish') AS killed
FROM system.query_log
WHERE event_date IN (toDate(t0), toDate(t1)) AND event_time >= t0 AND event_time < t1
  AND type IN ('QueryFinish','ExceptionWhileProcessing') AND query_kind = 'Select' AND user = 'trenchers'
  AND arrayElement(tables,1) IN ('pulse.candles_1s','pulse.candles_1m')
GROUP BY tbl, ivl ORDER BY tbl, calls DESC LIMIT 30;


-- -----------------------------------------------------------------------------------------------------
-- 8-9. New parts/day and merge write bytes/day (database pulse), plus mutation part rewrites.
--   unit: new_parts = count NewPart; merge_write_GB = sum(size_in_bytes) of MergeParts / 1e9.
--   mutate_write_GB is NOMINAL (size of the resulting part); lightweight-DELETE mutations hard-link
--   unchanged columns, so it is not physical write volume. Use it as a trend, not as disk bytes.
-- -----------------------------------------------------------------------------------------------------
WITH toDateTime('2026-09-30 00:00:00', 'UTC') AS t0, t0 + INTERVAL 1 DAY AS t1
SELECT now() AS ts, countIf(event_type = 'NewPart') AS new_parts, countIf(event_type = 'MergeParts') AS merges,
  round(sumIf(size_in_bytes, event_type = 'MergeParts')/1e9,1) AS merge_write_GB, round(sumIf(size_in_bytes, event_type = 'NewPart')/1e9,2) AS inserted_GB,
  countIf(event_type = 'MutatePart') AS mutate_parts, round(sumIf(size_in_bytes, event_type = 'MutatePart')/1e9,1) AS mutate_write_GB, countIf(error != 0) AS errors
FROM system.part_log
WHERE event_date IN (toDate(t0), toDate(t1)) AND event_time >= t0 AND event_time < t1 AND database = 'pulse'
LIMIT 5;

-- 8b. Same, per table (who creates the parts).
WITH toDateTime('2026-09-30 00:00:00', 'UTC') AS t0, t0 + INTERVAL 1 DAY AS t1
SELECT now() AS ts, table, countIf(event_type = 'NewPart') AS new_parts, countIf(event_type = 'MergeParts') AS merges,
  round(sumIf(size_in_bytes, event_type = 'MergeParts')/1e9,1) AS merge_write_GB, countIf(event_type = 'MutatePart') AS mutate_parts, round(sumIf(size_in_bytes, event_type = 'MutatePart')/1e9,1) AS mutate_GB
FROM system.part_log
WHERE event_date IN (toDate(t0), toDate(t1)) AND event_time >= t0 AND event_time < t1 AND database = 'pulse'
GROUP BY table ORDER BY new_parts DESC LIMIT 25;


-- -----------------------------------------------------------------------------------------------------
-- 10. Mutations (ALTER UPDATE) and lightweight DELETEs per day (+ DROP PARTITION and other ALTERs).
--   unit: n = finished statements. Scoreboard "mutations + lightweight deletes/day" =
--         alter_update + alter_delete + lightweight_delete.
-- -----------------------------------------------------------------------------------------------------
WITH toDateTime('2026-09-30 00:00:00', 'UTC') AS t0, t0 + INTERVAL 1 DAY AS t1
SELECT now() AS ts, query_kind,
  multiIf(match(query, '(?i)^\\s*ALTER\\s+TABLE\\s+\\S+\\s+UPDATE'), 'alter_update', match(query, '(?i)^\\s*ALTER\\s+TABLE\\s+\\S+\\s+DELETE'), 'alter_delete', match(query, '(?i)DROP\\s+PARTITION'), 'drop_partition', query_kind = 'Delete', 'lightweight_delete', 'other') AS kind,
  arrayElement(tables,1) AS tbl, count() AS n, uniq(toStartOfHour(event_time)) AS hours_active, max(event_time) AS last_at,
  quantileExact(0.5)(query_duration_ms) AS p50_ms
FROM system.query_log
WHERE event_date IN (toDate(t0), toDate(t1)) AND event_time >= t0 AND event_time < t1
  AND type = 'QueryFinish' AND query_kind IN ('Alter','Delete')
GROUP BY query_kind, kind, tbl ORDER BY n DESC LIMIT 20;

-- 10b. Per hour (conditions note: when lightweight deletes / re-seed DROP PARTITIONs ran).
SELECT now() AS ts, toStartOfHour(event_time) AS hr, countIf(query_kind = 'Delete') AS lw_deletes, countIf(query_kind = 'Alter' AND match(query, '(?i)\\sUPDATE\\s')) AS alter_updates,
  countIf(query_kind = 'Alter' AND match(query, '(?i)DROP\\s+PARTITION')) AS drop_partitions
FROM system.query_log
WHERE event_date >= toDate('2026-09-30') AND event_time >= toDateTime('2026-09-30 00:00:00', 'UTC') AND type = 'QueryFinish' AND query_kind IN ('Alter','Delete')
GROUP BY hr ORDER BY hr LIMIT 60;


-- -----------------------------------------------------------------------------------------------------
-- 11. Azure Blob GETs and bytes from SELECTs, finished vs killed.
--   unit: azure_gets = sum ProfileEvents['AzureGetObject']; azure_GB = ReadBufferFromAzureBytes / 1e9.
--   Scoreboard "Azure GETs/day" = sum of both rows; killed share = killed row / total.
-- -----------------------------------------------------------------------------------------------------
WITH toDateTime('2026-09-30 00:00:00', 'UTC') AS t0, t0 + INTERVAL 1 DAY AS t1
SELECT now() AS ts, type, count() AS calls, countIf(ProfileEvents['AzureGetObject'] > 0) AS calls_touching_blob,
  sum(ProfileEvents['AzureGetObject']) AS azure_gets, round(sum(ProfileEvents['ReadBufferFromAzureBytes'])/1e9,1) AS azure_GB,
  sum(ProfileEvents['ReadBufferFromAzureRequestsErrors']) AS azure_req_errors
FROM system.query_log
WHERE event_date IN (toDate(t0), toDate(t1)) AND event_time >= t0 AND event_time < t1
  AND type IN ('QueryFinish','ExceptionWhileProcessing') AND query_kind = 'Select'
GROUP BY type ORDER BY type LIMIT 5;


-- -----------------------------------------------------------------------------------------------------
-- 12. Disk busy on the ClickHouse data disk (PromQL). Node aks-chpoole4-36914366-vmss000000,
--     node-exporter instance 10.224.1.38:9100, device sdb (the P20 PVC). Re-check the instance with
--     node_uname_info if the node pool is replaced.
--   unit: fraction of wall time the device is busy (0-1), 5 m rate sampled every 1 m over 24 h.
--
--   avg (last complete day; drop "@ ..." for trailing 24 h):
--     avg_over_time((rate(node_disk_io_time_seconds_total{instance="10.224.1.38:9100",device="sdb"}[5m]))[24h:1m] @ 1790812800)
--   p95:
--     quantile_over_time(0.95, (rate(node_disk_io_time_seconds_total{instance="10.224.1.38:9100",device="sdb"}[5m]))[24h:1m] @ 1790812800)
--   instance discovery:
--     avg_over_time((rate(node_disk_io_time_seconds_total{device="sdb"}[5m]) * on(instance) group_left(nodename) node_uname_info)[24h:1m])
-- -----------------------------------------------------------------------------------------------------


-- -----------------------------------------------------------------------------------------------------
-- 13. pulse.trades on disk (point in time): active parts, partitions, rows, GiB, bytes/row, per disk.
--   (sum the two rows for the total; WITH TOTALS is dropped by the MCP proxy.)
-- -----------------------------------------------------------------------------------------------------
SELECT now() AS ts, disk_name, count() AS parts, uniq(partition_id) AS partitions, sum(rows) AS row_count, round(sum(bytes_on_disk)/pow(1024,3),2) AS GiB,
  round(sum(bytes_on_disk)/greatest(sum(rows),1),1) AS bytes_per_row
FROM system.parts WHERE database = 'pulse' AND table = 'trades' AND active
GROUP BY disk_name ORDER BY disk_name LIMIT 10;


-- -----------------------------------------------------------------------------------------------------
-- 14. Rows dropped by the indexer's ClickHouse writer, 7 d (PromQL). ALWAYS filter namespace="trenchers":
--     staging's st-indexerd exports the same series into the same Prometheus (the 2026-09-30
--     "5.70 M dropped / 7 d" was namespace="staging").
--   unit: rows.
--     sum by (namespace, table, outcome) (increase(st_indexer_ch_rows_total{outcome=~".*drop.*|.*shed.*|.*refused.*|.*abandon.*|lossy.*"}[7d])) > 0
--   scoreboard number = prod sum of outcome in (dropped, send_dropped, enqueue_dropped, dropped_catchup, dropped_catchup_too_old):
--     sum(increase(st_indexer_ch_rows_total{namespace="trenchers",outcome=~"dropped|send_dropped|enqueue_dropped|dropped_catchup|dropped_catchup_too_old"}[7d]))
--   companions (not drops, but loss-adjacent):
--     sum by (namespace) (increase(st_indexer_ingest_queue_saturated_total[7d]))
--     sum by (namespace) (increase(st_indexer_ch_flush_errors_total[7d]))
--     sum(increase(st_indexer_ch_rows_total{namespace="trenchers",outcome="heal_enqueue_refused"}[7d]))
-- -----------------------------------------------------------------------------------------------------


-- -----------------------------------------------------------------------------------------------------
-- 15. Forked (phantom) rows visible on one day partition of pulse.trades: same signature landed in
--     more than one slot. Bounded to ONE partition (~20 M rows, ~10 s, hashes instead of strings to
--     keep memory small). Set the partition to the last complete UTC day.
--   unit: forked_signatures; rows_in_forked_sigs counts every copy (originals + re-lands).
-- -----------------------------------------------------------------------------------------------------
SELECT now() AS ts, count() AS forked_signatures, sum(n_rows) AS rows_in_forked_sigs, sum(n_slots) AS slots_sum, max(n_slots) AS max_slots_per_sig, min(slot_gap) AS min_slot_gap, max(slot_gap) AS max_slot_gap
FROM (SELECT cityHash64(signature) AS h, count() AS n_rows, uniqExact(slot) AS n_slots, max(slot) - min(slot) AS slot_gap FROM pulse.trades WHERE _partition_id = '20260930' GROUP BY h HAVING n_slots > 1)
LIMIT 1;


-- -----------------------------------------------------------------------------------------------------
-- 16. Duplicate keys on one day partition: count() vs distinct (signature, event_index) and vs the
--     full sort key (slot, signature, event_index). No FINAL (what readers without FINAL see).
--   unit: rows. dup_rows_sig_evt = rows a reader would double-count if it keyed on (signature,
--   event_index) = fork re-lands; dup_rows_full_key = unmerged exact duplicates.
--   uniqExact over cityHash64 (collision odds ~1e-5 at 20 M rows); uniqCombined64 is too coarse
--   for counting a few hundred duplicates in 20 M.
-- -----------------------------------------------------------------------------------------------------
SELECT now() AS ts, count() AS rows_total, uniqExact(cityHash64(signature, event_index)) AS uniq_sig_evt, uniqExact(cityHash64(slot, signature, event_index)) AS uniq_slot_sig_evt,
  count() - uniqExact(cityHash64(signature, event_index)) AS dup_rows_sig_evt, count() - uniqExact(cityHash64(slot, signature, event_index)) AS dup_rows_full_key
FROM pulse.trades WHERE _partition_id = '20260930' LIMIT 1;


-- -----------------------------------------------------------------------------------------------------
-- 17. Rollup answers refused by the gate (PromQL). refused = every reason except "ok"
--     (gate_closed + zero_flag_off + zero_unanchored + query_error + ...).
--   unit: answers; scoreboard = refused / all.
--     sum by (reason) (increase(st_indexer_rollup_answer_total{namespace="trenchers"}[24h] @ 1790812800)) > 0
--     sum by (namespace, reason) (increase(st_indexer_rollup_answer_total[24h]))
--     sum by (namespace, reason) (increase(st_indexer_rollup_answer_total[7d]))
-- -----------------------------------------------------------------------------------------------------


-- -----------------------------------------------------------------------------------------------------
-- 18. Backup age (PromQL). Empty result = no backup sidecar / no backup ever.
--     clickhouse_backup_last_create_remote_finish or clickhouse_backup_last_backup_end or up{endpoint="backup-metrics"}
--   age in hours once the series exists:
--     (time() - clickhouse_backup_last_create_remote_finish) / 3600
-- -----------------------------------------------------------------------------------------------------


-- =====================================================================================================
-- EXTRAS
-- =====================================================================================================

-- X1. Active parts (server, pulse) and the largest parts-per-partition (MaxPartCountForPartition).
SELECT now() AS ts, count() AS active_parts_all, countIf(database = 'pulse') AS active_parts_pulse,
  (SELECT max(c) FROM (SELECT count() AS c FROM system.parts WHERE active GROUP BY database, table, partition_id)) AS max_parts_per_partition,
  (SELECT value FROM system.asynchronous_metrics WHERE metric = 'MaxPartCountForPartition') AS async_MaxPartCountForPartition
FROM system.parts WHERE active LIMIT 1;

-- X1b. Which partitions carry the most parts.
SELECT now() AS ts, database, table, partition_id, count() AS parts, sum(rows) AS row_count, round(sum(bytes_on_disk)/1e6,1) AS MB FROM system.parts WHERE active GROUP BY database, table, partition_id ORDER BY parts DESC LIMIT 8;

-- X2. MemoryTracking peak (PromQL), bytes:
--     max_over_time(ClickHouseMetrics_MemoryTracking[24h] @ 1790812800)      -- last complete day
--     max_over_time(ClickHouseMetrics_MemoryTracking[24h])                    -- trailing 24 h
--   cap: max_server_memory_usage 18.63 GiB = 20.0 GB.

-- X3. ClickHouse error counters, 24 h increase (PromQL):
--     sum(increase(ClickHouseErrorMetric_TIMEOUT_EXCEEDED{pod="clickhouse-0"}[24h] @ 1790812800))
--     sum(increase(ClickHouseErrorMetric_READONLY{pod="clickhouse-0"}[24h] @ 1790812800))
--     sum(increase(ClickHouseErrorMetric_CANNOT_PARSE_INPUT_ASSERTION_FAILED{pod="clickhouse-0"}[24h] @ 1790812800))

-- =====================================================================================================
-- CONDITIONS DURING THE WINDOW (record with every scoreboard run)
-- =====================================================================================================

-- C1. candles_1m re-seed activity (ledger + the INSERT ... SELECT runs that do the work).
SELECT now() AS ts, seed_version, state, count() AS days, min(day) AS min_day, max(day) AS max_day, min(done_at) AS first_done_at, max(done_at) AS last_done_at, countIf(done_at >= toDateTime('2026-09-30 00:00:00')) AS done_since_0930
FROM pulse.candles_1m_backfill_ledger FINAL GROUP BY seed_version, state ORDER BY seed_version, state LIMIT 20;

SELECT now() AS ts, toDate(event_time) AS d, count() AS reseed_inserts, min(event_time) AS first_at, max(event_time) AS last_at, round(sum(read_rows)/1e9,2) AS read_G_rows, round(sum(read_bytes)/1e9,1) AS read_GB
FROM system.query_log WHERE event_date >= toDate('2026-09-30') AND type = 'QueryFinish' AND query_kind = 'Insert' AND position(query, 'candles_1m_backfill_null') > 0
GROUP BY d ORDER BY d LIMIT 5;

-- C2. Trades live-lane insert cadence (gap between consecutive live inserts), 6 h buckets, and the
--     largest gaps (indexer restarts show up as gaps >> 5 s).
SELECT now() AS ts, toStartOfInterval(t, INTERVAL 6 HOUR) AS bucket, count() AS inserts, round(quantile(0.5)(gap_ms)/1000,2) AS p50_gap_s, round(quantile(0.99)(gap_ms)/1000,2) AS p99_gap_s, round(max(gap_ms)/1000,1) AS max_gap_s
FROM (SELECT t, dateDiff('millisecond', lagInFrame(t) OVER (ORDER BY t ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW), t) AS gap_ms, row_number() OVER (ORDER BY t) AS rn
      FROM (SELECT event_time_microseconds AS t FROM system.query_log
            WHERE event_date >= toDate('2026-09-30') AND event_time >= toDateTime('2026-09-30 00:00:00', 'UTC') AND type = 'QueryFinish' AND query_kind = 'Insert'
              AND match(query, '^INSERT INTO trades[ (]') AND log_comment LIKE '%lane=live%' /* P2 live since 2026-10-02 13:00 UTC: log_comment = shape=<id> lane=<lane> */))
WHERE rn > 1 GROUP BY bucket ORDER BY bucket LIMIT 20;

SELECT now() AS ts, prev_t, t, round(gap_ms/1000,1) AS gap_s
FROM (SELECT t, lagInFrame(t) OVER (ORDER BY t ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS prev_t, dateDiff('millisecond', prev_t, t) AS gap_ms, row_number() OVER (ORDER BY t) AS rn
      FROM (SELECT event_time_microseconds AS t FROM system.query_log
            WHERE event_date >= toDate('2026-09-30') AND event_time >= toDateTime('2026-09-30 00:00:00', 'UTC') AND type = 'QueryFinish' AND query_kind = 'Insert'
              AND match(query, '^INSERT INTO trades[ (]') AND log_comment LIKE '%lane=live%' /* P2 live since 2026-10-02 13:00 UTC: log_comment = shape=<id> lane=<lane> */))
WHERE rn > 1 AND gap_ms > 9000 ORDER BY gap_ms DESC LIMIT 10;

-- C3. Restarts and pod starts (PromQL):
--     sum by (namespace, pod, container) (increase(kube_pod_container_status_restarts_total{pod=~"clickhouse.*|st-indexer.*"}[2d]))
--     max_over_time(kube_pod_start_time{namespace="trenchers",pod=~"st-indexerd.*"}[2d])     -- one series per pod = one rollout
--     kube_pod_start_time{pod=~"clickhouse.*"}
