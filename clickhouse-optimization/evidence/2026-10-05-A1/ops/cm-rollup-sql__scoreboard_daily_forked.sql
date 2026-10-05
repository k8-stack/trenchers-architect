INSERT INTO ops.ch_scoreboard_daily (day, measure, value)
SELECT {day:Date}, m.1, m.2
FROM
(
    SELECT count() AS n_sigs, sum(n_rows) AS n_rows_in
    FROM
    (
        SELECT cityHash64(signature) AS h, count() AS n_rows, uniqExact(slot) AS n_slots
        FROM pulse.trades
        WHERE _partition_id = formatDateTime({day:Date}, '%Y%m%d')
        GROUP BY h
        HAVING n_slots > 1
    )
)
ARRAY JOIN [('forked_signatures', toUInt64(n_sigs)), ('forked_rows', toUInt64(n_rows_in))] AS m
SETTINGS priority = 10, max_threads = 2, max_execution_time = 240, max_memory_usage = 4000000000;
