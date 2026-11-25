-- Benchmark data only. Converts the OLD lane's trades (pulse_evm.trades, Sept 8 to Nov 6 2026) into the new
-- trades layout in the throwaway database rh_bench. Old semantics are kept (old trader rule, no tx_from, no USD
-- rate), so this is for READ and MERGE measurements, not for product correctness.
-- Inserted day by day, so parts and merges build up the way live ingestion would produce them (coarser).
INSERT INTO rh_bench.trades
SELECT
    toFixedString(unhex(substring(token, 3)), 20),
    block_number, log_index, toDateTime(block_time),
    toFixedString(unhex(substring(tx_hash, 3)), 32),
    CAST(side AS Enum8('buy' = 1, 'sell' = 2)),
    toFixedString(unhex(substring(trader, 3)), 20),
    toFixedString(unhex(substring(trader, 3)), 20),
    toFixedString(unhex(leftPad(substring(pool, 3), 64, '0')), 32),
    if(length(pool) = 42, 'curve', 'v4'),
    if(venue = 'pons', 'pons-v2', venue),
    toFixedString(unhex(substring(quote_token, 3)), 20),
    toUInt256(token_amount_raw), toUInt256(quote_amount_raw), toUInt256(fee_raw), toUInt256(0), fee_known,
    if(token_amount_raw > 0, toFloat64(quote_amount_raw) / toFloat64(token_amount_raw), 0),
    if(quote_token = '0x0000000000000000000000000000000000000000', 1743e-18, 0), if(quote_token = '0x0000000000000000000000000000000000000000', 'onchain', 'none')
FROM pulse_evm.trades FINAL
WHERE is_deleted = 0 AND side IN ('buy', 'sell') AND trader != '' AND toDate(block_time) = {d:Date}
SETTINGS deduplicate_blocks_in_dependent_materialized_views = 1
