SELECT extract(query, 'toStartOfInterval\\(ts, (INTERVAL \\d+ \\w+)\\)') iv, extract(query, 'FROM (pulse\\.candles_\\w+)') tbl, count() calls, uniqExact(normalized_query_hash) hashes, round(sum(read_bytes)/1e12,4) tb, round(avg(read_rows)) rows, round(avg(result_rows),1) res
FROM system.query_log WHERE event_date='2026-10-24' AND type='QueryFinish' AND log_comment LIKE '%shape=chart_1m%'
GROUP BY iv, tbl ORDER BY tb DESC
