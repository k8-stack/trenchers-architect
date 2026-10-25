SELECT 'usd' fam, min(d), max(d), count() pairs, countIf((mint, d) NOT IN (SELECT mint, day FROM pulse.candles_1m_day_high WHERE day BETWEEN toDate('20261015') AND toDate('20261025'))) missing
FROM (SELECT DISTINCT mint, toDate(ts) d FROM pulse.candles_usd_1m WHERE toYYYYMMDD(ts) BETWEEN 20261015 AND 20261025)
SETTINGS max_rows_to_read = 20000000, max_bytes_to_read = 2000000000
