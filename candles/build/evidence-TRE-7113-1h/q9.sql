SELECT name, create_table_query FROM system.tables WHERE database='pulse' AND name IN ('candles_1s_mv','candles_usd_1s_mv') FORMAT Vertical
