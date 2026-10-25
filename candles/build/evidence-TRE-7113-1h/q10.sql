SELECT 'sol' fam, d, count() pairs, countIf((mint, d) NOT IN (SELECT mint, day FROM pulse.candles_1m_day_high WHERE day IN ('2026-10-10','2026-10-20','2026-10-24'))) missing
FROM (SELECT DISTINCT mint, toDate(ts) d FROM pulse.candles_1m WHERE toYYYYMMDD(ts) IN (20261010, 20261020, 20261024)) GROUP BY d
UNION ALL
SELECT 'usd' fam, d, count() pairs, countIf((mint, d) NOT IN (SELECT mint, day FROM pulse.candles_1m_day_high WHERE day IN ('2026-10-07','2026-10-10','2026-10-20','2026-10-24'))) missing
FROM (SELECT DISTINCT mint, toDate(ts) d FROM pulse.candles_usd_1m WHERE toYYYYMMDD(ts) IN (20261007, 20261010, 20261020, 20261024)) GROUP BY d
ORDER BY fam, d
SETTINGS max_rows_to_read = 20000000, max_bytes_to_read = 2000000000
