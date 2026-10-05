-- Parameter: {window_hours:UInt32}.

INSERT INTO ops.ch_scoreboard_reads_hourly
    (hour, family, shape, outcome, calls, c159, read_rows, read_bytes,
     result_rows, azure_get, azure_bytes, latency)
SELECT
    hr,
    fs.1 AS fam_out,
    fs.2 AS shape_out,
    oc,
    count() AS n_calls,
    countIf(exception_code = 159) AS n_c159,
    sum(read_rows) AS s_read_rows,
    sum(read_bytes) AS s_read_bytes,
    sum(result_rows) AS s_result_rows,
    sum(ProfileEvents['AzureGetObject']) AS s_azure_get,
    sum(ProfileEvents['ReadBufferFromAzureBytes']) AS s_azure_bytes,
    quantilesTDigestState(0.5, 0.95, 0.99)(query_duration_ms) AS lat
FROM
(
    SELECT
        toStartOfHour(event_time) AS hr,
        if(type = 'QueryFinish', 'finished', 'killed') AS oc,
        exception_code, read_rows, read_bytes, result_rows, ProfileEvents, query_duration_ms,
        extract(query, 'toStartOfInterval\\(ts, INTERVAL (\\d+ \\w+)\\)') AS ivl,
        match(query, '(?i)LIMIT\\s+1\\b') AS limit1,
        arrayElement(tables, 1) AS t1,
        extract(log_comment, 'shape=(\\w+)') AS p2_shape,
        if(p2_shape != '', p2_shape, toString(normalized_query_hash)) AS shp,
        multiIf(
            has(tables, 'pulse.trades')
              AND (normalized_query_hash IN (1980060604353290175, 9599371870107165099)
                   OR position(query, 'toUInt64(count()) AS tx_count') > 0
                   OR p2_shape = 'counters_rebuild'), 'counters',
            user != 'trenchers', '',
            t1 = 'pulse.coverage' AND limit1, 'point_coverage',
            t1 = 'pulse.creates' AND limit1, 'point_creates',
            t1 = 'pulse.holder_book_meta' AND limit1, 'point_holder_book_meta',
            t1 = 'pulse.graduations', 'point_graduations',
            t1 = 'pulse.mint_daily', 'point_mint_daily',
            t1 = 'pulse.candles_1s' AND ivl = '1 SECOND', 'chart_1s',
            t1 = 'pulse.candles_1m' AND ivl = '1 MINUTE', 'chart_1m',
            t1 = 'pulse.candles_1m' AND ivl = '1 HOUR', 'chart_1h',
            t1 = 'pulse.candles_1m' AND ivl = '1 DAY', 'chart_1d',
            '') AS fam,
        arrayJoin(if(fam = '', [('all', '')], [('all', ''), (fam, shp)])) AS fs
    FROM system.query_log
    WHERE event_date >= toDate(now() - INTERVAL {window_hours:UInt32} HOUR) - 1
      AND event_time >= toStartOfHour(now()) - INTERVAL {window_hours:UInt32} HOUR
      AND event_time < toStartOfHour(now())
      AND type IN ('QueryFinish', 'ExceptionWhileProcessing')
      AND query_kind = 'Select'
      AND toStartOfHour(event_time) NOT IN
          (SELECT DISTINCT hour FROM ops.ch_scoreboard_reads_hourly
            WHERE hour >= toStartOfHour(now()) - INTERVAL {window_hours:UInt32} HOUR)
)
GROUP BY hr, fam_out, shape_out, oc;

-- part_log, database pulse only (the P4 definition of 8-9). Every hour
-- of the window gets its three rows, zeros included (a quiet hour must
-- not look like a missed fold to st-indexerd's completeness check), but
-- only hours part_log still covers, so a long backfill window never
-- writes zeros for hours whose events have expired.
INSERT INTO ops.ch_scoreboard_events_hourly (hour, measure, value)
SELECT hr, m.1 AS measure_out, m.2 AS value_out
FROM
(
    SELECT h.hr AS hr, p.n_new AS n_new, p.merge_b AS merge_b, p.n_mut AS n_mut
    FROM
    (
        SELECT arrayJoin(arrayMap(i -> toStartOfHour(now()) - toIntervalHour(i),
                                  range(1, {window_hours:UInt32} + 1))) AS hr
    ) AS h
    LEFT JOIN
    (
        SELECT
            toStartOfHour(event_time) AS hr,
            countIf(event_type = 'NewPart') AS n_new,
            sumIf(size_in_bytes, event_type = 'MergeParts') AS merge_b,
            countIf(event_type = 'MutatePart') AS n_mut
        FROM system.part_log
        WHERE event_date >= toDate(now() - INTERVAL {window_hours:UInt32} HOUR) - 1
          AND event_time >= toStartOfHour(now()) - INTERVAL {window_hours:UInt32} HOUR
          AND event_time < toStartOfHour(now())
          AND database = 'pulse'
        GROUP BY hr
    ) AS p ON h.hr = p.hr
    WHERE h.hr >= (SELECT toStartOfHour(min(event_time)) FROM system.part_log
                    WHERE event_date >= toDate(now() - INTERVAL {window_hours:UInt32} HOUR) - 1)
      AND h.hr NOT IN
          (SELECT DISTINCT hour FROM ops.ch_scoreboard_events_hourly
            WHERE measure = 'new_parts'
              AND hour >= toStartOfHour(now()) - INTERVAL {window_hours:UInt32} HOUR)
)
ARRAY JOIN [('new_parts', toUInt64(n_new)), ('merge_write_bytes', toUInt64(merge_b)), ('mutate_parts', toUInt64(n_mut))] AS m;

-- Finished mutations and lightweight deletes (the P4 definition of 10).
-- Same hour grid as the parts fold: every hour query_log still covers
-- gets its four rows, zeros included.
INSERT INTO ops.ch_scoreboard_events_hourly (hour, measure, value)
SELECT hr, m.1 AS measure_out, m.2 AS value_out
FROM
(
    SELECT h.hr AS hr, q.n_upd AS n_upd, q.n_del AS n_del, q.n_lwd AS n_lwd, q.n_drop AS n_drop
    FROM
    (
        SELECT arrayJoin(arrayMap(i -> toStartOfHour(now()) - toIntervalHour(i),
                                  range(1, {window_hours:UInt32} + 1))) AS hr
    ) AS h
    LEFT JOIN
    (
        SELECT
            toStartOfHour(event_time) AS hr,
            countIf(query_kind = 'Alter' AND match(query, '(?i)^\\s*ALTER\\s+TABLE\\s+\\S+\\s+UPDATE')) AS n_upd,
            countIf(query_kind = 'Alter' AND match(query, '(?i)^\\s*ALTER\\s+TABLE\\s+\\S+\\s+DELETE')) AS n_del,
            countIf(query_kind = 'Delete') AS n_lwd,
            countIf(query_kind = 'Alter' AND match(query, '(?i)DROP\\s+PARTITION')) AS n_drop
        FROM system.query_log
        WHERE event_date >= toDate(now() - INTERVAL {window_hours:UInt32} HOUR) - 1
          AND event_time >= toStartOfHour(now()) - INTERVAL {window_hours:UInt32} HOUR
          AND event_time < toStartOfHour(now())
          AND type = 'QueryFinish' AND query_kind IN ('Alter', 'Delete')
        GROUP BY hr
    ) AS q ON h.hr = q.hr
    WHERE h.hr >= (SELECT toStartOfHour(min(event_time)) FROM system.query_log
                    WHERE event_date >= toDate(now() - INTERVAL {window_hours:UInt32} HOUR) - 1)
      AND h.hr NOT IN
          (SELECT DISTINCT hour FROM ops.ch_scoreboard_events_hourly
            WHERE measure = 'alter_update'
              AND hour >= toStartOfHour(now()) - INTERVAL {window_hours:UInt32} HOUR)
)
ARRAY JOIN [('alter_update', toUInt64(n_upd)), ('alter_delete', toUInt64(n_del)),
            ('lightweight_delete', toUInt64(n_lwd)), ('drop_partition', toUInt64(n_drop))] AS m;
