-- Rebuild one month of the derived tables from solana.trades, in SQL, for one hash bucket of coins.
-- This is also the correction path: every derived table can be rebuilt from trades by a scoped statement.
-- Parameters: m (YYYYMM), k (bucket), nb (number of buckets).
INSERT INTO solana.candles_1m
    (mint, ts, version, open_raw, high_raw, low_raw, close_raw, vol_lamports, vol_token_raw, vol_usd,
     trades, buys, sells, vol_lamports_off, vol_token_raw_off, trades_off, buys_off, sells_off)
SELECT mint, toStartOfMinute(block_time) AS ts, max(slot),
       argMinIf(price, (slot, tx_index, event_index), main_pool = 1), maxIf(price, main_pool = 1),
       minIf(price, main_pool = 1), argMaxIf(price, (slot, tx_index, event_index), main_pool = 1),
       sumIf(quote_amount_raw, main_pool = 1), sumIf(toUInt128(token_amount_raw), main_pool = 1),
       sumIf(quote_amount_raw * quote_usd / 1e9, main_pool = 1),
       countIf(main_pool = 1), countIf(main_pool = 1 AND side = 'buy'), countIf(main_pool = 1 AND side = 'sell'),
       sumIf(quote_amount_raw, main_pool = 0), sumIf(toUInt128(token_amount_raw), main_pool = 0),
       countIf(main_pool = 0), countIf(main_pool = 0 AND side = 'buy'), countIf(main_pool = 0 AND side = 'sell')
FROM solana.trades
WHERE toYYYYMM(block_time) = {m:UInt32} AND cityHash64(mint) % {nb:UInt8} = {k:UInt8}
GROUP BY mint, ts
SETTINGS insert_deduplicate = 0;

INSERT INTO solana.positions
SELECT mint, trader, min(block_time), max(block_time),
       countIf(side = 'buy'), countIf(side = 'sell'),
       sumIf(toUInt128(token_amount_raw), side = 'buy'), sumIf(toUInt128(token_amount_raw), side = 'sell'),
       sumIf(quote_amount_raw, side = 'buy'), sumIf(quote_amount_raw, side = 'sell'),
       sumIf(quote_amount_raw * quote_usd / 1e9, side = 'buy'), sumIf(quote_amount_raw * quote_usd / 1e9, side = 'sell'),
       countIf(quote_usd_known = 1), sum(fee_lamports)
FROM solana.trades
WHERE toYYYYMM(block_time) = {m:UInt32} AND cityHash64(mint) % {nb:UInt8} = {k:UInt8}
GROUP BY mint, trader
SETTINGS insert_deduplicate = 0;
