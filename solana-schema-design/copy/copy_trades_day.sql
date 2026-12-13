-- Copy one day of pulse.trades (old indexer, production) into solana.trades (schema v1).
-- The source is read through prod.trades, a remote() table on the VM using the read-only
-- user sol_copy_ro (2 threads on production). Old columns are mapped to the new ones; values
-- the old indexer did not record get the documented "unknown" form. Benchmark data only:
-- these rows carry the old indexer's decoding, not ix's.
-- Parameters: lo, hi (DateTime strings, UTC): the half-open time range to copy.
INSERT INTO solana.trades
SELECT
    toFixedString(if(length(tryBase58Decode(mint) AS m) = 32, m, ''), 32) AS mint,
    slot,
    tx_index,
    toUInt16(least(greatest(event_index, 0), 65535)) AS event_index,
    toDateTime(block_time, 'UTC') AS block_time,
    toFixedString(if(length(tryBase58Decode(signature) AS s) = 64, s, ''), 64) AS signature,
    toFixedString(if(length(tryBase58Decode(pool) AS p) = 32, p, ''), 32) AS pool,
    venue,
    toFixedString(if(quote_mint = '', base58Decode('So11111111111111111111111111111111111111112'),
                     if(length(tryBase58Decode(quote_mint) AS q) = 32, q, '')), 32) AS quote_mint,
    if(side = 'buy', 'buy', 'sell') AS side,
    toFixedString(if(length(tryBase58Decode(trader) AS t) = 32, t, ''), 32) AS trader,
    toFixedString('', 32) AS signer,
    token_amount_raw,
    if(quote_mint = '', sol_amount_lamports, quote_amount_raw) AS quote_amount_raw,
    virtual_token_reserves,
    real_token_reserves,
    toInt128(if(quote_mint = '', toUInt128(virtual_sol_reserves), quote_virtual_reserve_raw)) AS quote_virtual_reserve_raw,
    toUInt64(least(if(quote_mint = '', toUInt128(real_sol_reserves), quote_real_reserve_raw), 18446744073709551615)) AS quote_real_reserve_raw,
    toUInt8(virtual_token_reserves > 0 OR virtual_sol_reserves > 0 OR quote_virtual_reserve_raw > 0) AS reserves_known,
    if(token_amount_raw > 0, if(quote_mint = '', sol_amount_lamports, quote_amount_raw) / token_amount_raw, 0) AS price,
    post_price_sol AS price_after,
    if(quote_mint = '', sol_usd, quote_usd) AS quote_usd,
    toUInt8(if(quote_mint = '', sol_usd, quote_usd) > 0) AS quote_usd_known,
    fee_lamports,
    creator_fee_lamports,
    buyback_fee_lamports,
    network_fee_lamports AS tx_fee_lamports,
    counted_tip_lamports AS tip_lamports,
    toUInt8(ohlc_side_pool = 0 AND ohlc_main != 0) AS main_pool,
    if(execution_route_program = '', 'direct', execution_route_program) AS route,
    toString(execution_provider) AS platform,
    toUInt16(0) AS decoder_version
FROM prod.trades
WHERE block_time >= toDateTime64({lo:String}, 3, 'UTC') AND block_time < toDateTime64({hi:String}, 3, 'UTC')
SETTINGS max_insert_threads = 6, max_threads = 2, insert_deduplicate = 0, min_insert_block_size_rows = 4000000, min_insert_block_size_bytes = 2000000000,
         connect_timeout_with_failover_ms = 10000, receive_timeout = 3600, send_timeout = 3600;
