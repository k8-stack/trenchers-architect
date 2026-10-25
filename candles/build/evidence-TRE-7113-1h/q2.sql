SELECT table, engine_full, partition_key, sorting_key FROM system.tables WHERE database='pulse' AND name IN ('candles_1m','candles_usd_1m','candles_1s','candles_usd_1s') FORMAT Vertical;
