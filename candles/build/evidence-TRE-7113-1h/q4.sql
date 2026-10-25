WITH extract(query, 'mint = ''([1-9A-HJ-NP-Za-km-z]+)''') AS mint,
 toInt64OrZero(extract(query, 'ts >= fromUnixTimestamp\\((\\d+)\\)')) AS f,
 toInt64OrZero(extract(query, 'ts <  fromUnixTimestamp\\((\\d+)\\)')) AS t
SELECT normalized_query_hash h, count() calls, uniqExact(mint) mints, round(calls/mints,1) per_mint,
 quantiles(0.1,0.5,0.9)((t-f)/86400) span_days, quantiles(0.1,0.5,0.9)(toInt64(toUnixTimestamp(event_time))-t) now_minus_to,
 uniqExact(mint, f) mint_from, uniqExact(mint,t) mint_to,
 quantiles(0.5,0.9,0.99)(query_duration_ms) ms
FROM system.query_log WHERE event_date = '2026-10-24' AND type='QueryFinish' AND normalized_query_hash IN (4314881246932619730,14198015302267284060,1125226038451476187)
GROUP BY h FORMAT Vertical
