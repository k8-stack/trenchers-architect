-- After every month is loaded: hourly and daily bars from minute bars, one state row and one
-- launch row per coin, one metadata row per coin.
INSERT INTO solana.candles_1h
SELECT mint, toStartOfHour(ts) AS h, max(version), argMin(open_raw, ts), max(high_raw), min(low_raw), argMax(close_raw, ts),
       sum(vol_lamports), sum(vol_token_raw), sum(vol_usd), sum(trades), sum(buys), sum(sells),
       sum(vol_lamports_off), sum(vol_token_raw_off), sum(trades_off), sum(buys_off), sum(sells_off)
FROM solana.candles_1m GROUP BY mint, h
SETTINGS max_threads = 8, max_memory_usage = 50000000000, max_bytes_before_external_group_by = 30000000000, insert_deduplicate = 0;

INSERT INTO solana.candles_1d
SELECT mint, toStartOfDay(ts) AS d, max(version), argMin(open_raw, ts), max(high_raw), min(low_raw), argMax(close_raw, ts),
       sum(vol_lamports), sum(vol_token_raw), sum(vol_usd), sum(trades), sum(buys), sum(sells),
       sum(vol_lamports_off), sum(vol_token_raw_off), sum(trades_off), sum(buys_off), sum(sells_off)
FROM solana.candles_1h GROUP BY mint, d
SETTINGS max_threads = 8, insert_deduplicate = 0;

INSERT INTO solana.coin_state
    (mint, version, as_of_slot, first_trade_slot, first_trade_time, last_trade_slot, last_trade_time, last_price,
     ath_price, ath_slot, ath_time, trades, buys, sells, vol_lamports, trades_off, vol_lamports_off, main_venue, reserves_known)
SELECT mint, max(slot), max(slot), min(slot), min(block_time), max(slot), max(block_time),
       argMaxIf(price, (slot, tx_index, event_index), main_pool = 1),
       maxIf(price, main_pool = 1), argMaxIf(slot, price, main_pool = 1), argMaxIf(block_time, price, main_pool = 1),
       countIf(main_pool = 1), countIf(main_pool = 1 AND side = 'buy'), countIf(main_pool = 1 AND side = 'sell'),
       sumIf(toUInt128(quote_amount_raw), main_pool = 1), countIf(main_pool = 0), sumIf(toUInt128(quote_amount_raw), main_pool = 0),
       any(venue), max(reserves_known)
FROM solana.trades GROUP BY mint
SETTINGS max_threads = 8, max_memory_usage = 50000000000, insert_deduplicate = 0;

INSERT INTO solana.launches
    (mint, slot, tx_index, block_time, signature, creator, creator_known, venue, name, symbol, uri, decimals, decimals_known, supply_raw, supply_known, token_program, decoder_version)
SELECT mint, first_trade_slot, 0, first_trade_time, randomFixedString(64),
       toFixedString(concat(reinterpretAsFixedString(sipHash128(sipHash64(mint) % 400000)), reinterpretAsFixedString(sipHash128(sipHash64(mint) % 400000, 1))), 32), 1,
       main_venue,
       concat(['Moon', 'Dog', 'Cat', 'Pepe', 'Sol', 'Ai', 'Trump', 'Baby', 'Giga', 'Frog'][1 + sipHash64(mint, 1) % 10], ' ', ['Coin', 'Inu', 'Wif', 'Hat', 'King', 'Cash', 'Bot', 'Swap', 'Meme', 'Labs'][1 + sipHash64(mint, 2) % 10], ' ', toString(sipHash64(mint, 3) % 100000)),
       upper(substring(hex(sipHash64(mint, 4)), 1, 3 + sipHash64(mint, 5) % 3)),
       concat('https://ipfs.io/ipfs/', hex(sipHash128(mint))), 6, 1, 1000000000000000, 1, 'spl-token', 1
FROM solana.coin_state
SETTINGS insert_deduplicate = 0;

INSERT INTO solana.token_meta (mint, version, state, image_url, description, twitter, website, telegram, dex_paid, dex_paid_known, fetched_at)
SELECT mint, 1, 'ok', concat('https://img.example/', hex(sipHash64(mint))), 'A coin.', '', '', '', sipHash64(mint, 9) % 20 = 0, 1, first_trade_time
FROM solana.coin_state
SETTINGS insert_deduplicate = 0;

-- The ledger: one row per day and table (the live sink writes one per batch).
INSERT INTO solana.ingest_log (first_slot, last_slot, table_name, rows, first_time, last_time, source, decoder_version, written_at)
SELECT min(slot), max(slot), 'trades', toUInt32(count()), min(block_time), max(block_time), 'synthetic', 1, now()
FROM solana.trades GROUP BY toDate(block_time)
SETTINGS max_threads = 8, insert_deduplicate = 0;
