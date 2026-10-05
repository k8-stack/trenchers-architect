INSERT INTO ops.ch_scoreboard_daily (day, measure, value)
SELECT {day:Date}, m.1, m.2
FROM
(
    SELECT
        count() - uniqExact(cityHash64(signature, event_index)) AS d_sig_evt,
        count() - uniqExact(cityHash64(slot, signature, event_index)) AS d_full
    FROM pulse.trades
    WHERE _partition_id = formatDateTime({day:Date}, '%Y%m%d')
)
ARRAY JOIN [('dup_rows_sig_evt', toUInt64(d_sig_evt)), ('dup_rows_full_key', toUInt64(d_full))] AS m
SETTINGS priority = 10, max_threads = 2, max_execution_time = 240, max_memory_usage = 4000000000;
