SELECT h, count() calls,
 countIf(rn = 1) first_of_day,
 countIf(rn > 1 AND gap <= 60) le_1m, countIf(rn > 1 AND gap <= 600) le_10m, countIf(rn > 1 AND gap <= 3600) le_1h, countIf(rn > 1 AND gap <= 21600) le_6h,
 quantilesIf(0.1,0.5,0.9)(gap, rn > 1) gap_q
FROM (
  SELECT normalized_query_hash h, m, event_time,
   row_number() OVER (PARTITION BY normalized_query_hash, m ORDER BY event_time) rn,
   toInt64(event_time) - toInt64(lagInFrame(event_time) OVER (PARTITION BY normalized_query_hash, m ORDER BY event_time ROWS BETWEEN 1 PRECEDING AND CURRENT ROW)) gap
  FROM (SELECT normalized_query_hash, event_time, extract(query, 'mint = ''([1-9A-HJ-NP-Za-km-z]+)''') m FROM system.query_log WHERE event_date='2026-10-24' AND type='QueryFinish' AND normalized_query_hash IN (4314881246932619730,14198015302267284060))
) GROUP BY h FORMAT Vertical
