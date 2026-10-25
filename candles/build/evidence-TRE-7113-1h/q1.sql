SELECT normalized_query_hash h, event_date d, count() calls, round(sum(read_bytes)/1e12,3) tb, round(avg(read_bytes)/1e6,1) mb, round(avg(read_rows)) rows, round(avg(result_rows)) res, any(substring(query,1,1500)) q
FROM system.query_log WHERE event_date >= '2026-10-22' AND type='QueryFinish' AND normalized_query_hash IN (4314881246932619730,14198015302267284060,1125226038451476187)
GROUP BY h,d ORDER BY h,d FORMAT Vertical
