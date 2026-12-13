-- Solana ix schema v1: the reads, rewritten for solana.* (ddl/solana_v1.sql).
-- 2026-12-12. DRAFT: not executed. Each statement keeps its log_comment name so the
-- benchmark compares it with the 11 Dec numbers in 01-read-inventory.md.
-- Parameters are ClickHouse query parameters. A key arrives as base58 text and is
-- decoded once: base58Decode({mint:String}) gives the 32 raw bytes of the column.

-- serve:token_card / token_card_batch  (was pulse.token_card FINAL: 57,437 rows read a call)
-- Three point reads by coin, 256 rows a granule, no FINAL. Run together, joined in the API.
SELECT base58Encode(mint) AS mint, name, symbol, uri, base58Encode(creator) AS creator, creator_known,
       venue AS launchpad, toUnixTimestamp(block_time) AS created, slot AS create_slot,
       decimals, decimals_known, supply_raw, supply_known, token_program
FROM solana.launches
WHERE mint IN (SELECT base58Decode(arrayJoin({mints:Array(String)})))
ORDER BY mint, slot
LIMIT 1 BY mint;

SELECT base58Encode(mint) AS mint, state, image_url, description, twitter, website, telegram,
       dex_paid, dex_paid_known, toUnixTimestamp(dex_paid_at) AS dex_paid_at
FROM solana.token_meta
WHERE mint IN (SELECT base58Decode(arrayJoin({mints:Array(String)})))
ORDER BY mint, version DESC
LIMIT 1 BY mint;

-- serve:token_flags, *:last_close_*, serve:trade_minutes, serve:trade_extent (lifetime part),
-- serve:first_candle, adoption:mint_adoption_ath  -> one state row a coin.
SELECT base58Encode(mint) AS mint, as_of_slot, last_price, toUnixTimestamp(last_trade_time) AS last_trade,
       toUnixTimestamp(first_trade_time) AS first_trade, first_trade_slot, last_trade_slot,
       ath_price, ath_slot, trades, buys, sells, vol_lamports,
       graduated, toUnixTimestamp(graduated_time) AS graduated_at, target_dex,
       lp_burned, lp_burned_known, reserves_known,
       snipers, snipers_known, bundlers, bundlers_known, insiders, insiders_known
FROM solana.coin_state
WHERE mint IN (SELECT base58Decode(arrayJoin({mints:Array(String)})))
ORDER BY mint, version DESC
LIMIT 1 BY mint;

-- board:windows_ix / serve:windows_ix: 24 h of minute bars for a batch of coins.
-- Newest version per (mint, ts) without FINAL.
SELECT base58Encode(mint) AS mint,
       sumIf(v, t >= {t_1m:UInt32}) AS v_1m, sumIf(v, t >= {t_5m:UInt32}) AS v_5m,
       sumIf(v, t >= {t_1h:UInt32}) AS v_1h, sumIf(v, t >= {t_6h:UInt32}) AS v_6h, sum(v) AS v_24h,
       sumIf(b, t >= {t_1h:UInt32}) AS b_1h, sumIf(s, t >= {t_1h:UInt32}) AS s_1h,
       argMinIf(o, t, o > 0) AS open_24h, argMaxIf(c, t, c > 0) AS close_24h
FROM
(
    SELECT mint, toUnixTimestamp(ts) AS t,
           argMax(vol_lamports, version) AS v, argMax(buys, version) AS b, argMax(sells, version) AS s,
           argMax(open_raw, version) AS o, argMax(close_raw, version) AS c
    FROM solana.candles_1m
    WHERE mint IN (SELECT base58Decode(arrayJoin({mints:Array(String)})))
      AND ts >= toDateTime({t_24h:UInt32})
    GROUP BY mint, ts
)
GROUP BY mint;

-- serve:candles_ix, 1-minute tier (the 1h and 1d tiers are the same statement on candles_1h / candles_1d).
SELECT toUnixTimestamp(ts) AS t,
       argMax(open_raw, version) AS o, argMax(high_raw, version) AS h,
       argMax(low_raw, version) AS l, argMax(close_raw, version) AS c,
       argMax(vol_lamports, version) AS vol_lamports, argMax(vol_token_raw, version) AS vol_token,
       argMax(vol_usd, version) AS vol_usd, argMax(trades, version) AS n
FROM solana.candles_1m
WHERE mint = base58Decode({mint:String})
  AND ts >= toDateTime({lo:UInt32}) AND ts < toDateTime({hi:UInt32})
GROUP BY ts
ORDER BY ts
LIMIT 2000;

-- serve:candles_ix, sub-minute tiers: computed from the coin's own trades (benchmark gate B4).
SELECT toUnixTimestamp(toStartOfInterval(block_time, toIntervalSecond({step:UInt32}))) AS t,
       argMin(price, (slot, tx_index, event_index)) AS o, max(price) AS h, min(price) AS l,
       argMax(price, (slot, tx_index, event_index)) AS c,
       sum(quote_amount_raw) AS vol_quote, sum(token_amount_raw) AS vol_token, count() AS n
FROM solana.trades
WHERE mint = base58Decode({mint:String})
  AND block_time >= toDateTime({lo:UInt32}) AND block_time < toDateTime({hi:UInt32})
  AND main_pool = 1
GROUP BY t
ORDER BY t
LIMIT 2000;

-- serve:trades_ix: one page of the tape, newest first. The signature is in the row,
-- so serve:trades_ix_sigs goes away. No FINAL: an event row is stored once.
SELECT toUnixTimestamp(block_time) AS ts, slot, tx_index, event_index, base58Encode(signature) AS signature,
       side, base58Encode(trader) AS trader, base58Encode(quote_mint) AS quote_mint,
       quote_amount_raw, token_amount_raw, price, price_after, quote_usd, quote_usd_known, main_pool
FROM solana.trades
WHERE mint = base58Decode({mint:String})
  AND (slot, tx_index, event_index) < ({cs:UInt64}, {ct:UInt32}, {ce:UInt16})
ORDER BY mint DESC, slot DESC, tx_index DESC, event_index DESC
LIMIT {rows:UInt32};

-- serve:trades_ix with a wallet filter: the same, plus the trader bloom filter (idx_trader).
SELECT toUnixTimestamp(block_time) AS ts, slot, tx_index, event_index, base58Encode(signature) AS signature,
       side, quote_amount_raw, token_amount_raw, price
FROM solana.trades
WHERE mint = base58Decode({mint:String}) AND trader = base58Decode({trader:String})
ORDER BY mint DESC, slot DESC, tx_index DESC, event_index DESC
LIMIT {rows:UInt32};

-- serve:marks_ix: the top three trades of each chart bucket, in a time window.
SELECT intDiv(toUnixTimestamp(block_time), {step:UInt32}) * {step:UInt32} AS bucket, side,
       count() AS n,
       groupArraySorted(3)((0 - toInt64(quote_amount_raw), toUnixTimestamp(block_time),
                            base58Encode(signature), base58Encode(trader))) AS top
FROM solana.trades
WHERE mint = base58Decode({mint:String})
  AND block_time >= toDateTime({lo:UInt32}) AND block_time < toDateTime({hi:UInt32})
  AND main_pool = 1
GROUP BY bucket, side
ORDER BY bucket;

-- serve:dev_list / dev_total / dev_new / dev_old: a creator's coins (projection p_creator).
SELECT base58Encode(mint) AS mint, min(toUnixTimestamp(block_time)) AS ts
FROM solana.launches
WHERE creator = base58Decode({creator:String})
GROUP BY mint
ORDER BY ts DESC, mint
LIMIT {rows:UInt32};

-- serve:search_mints, exact symbol (projection p_symbol). The name search stays a scan of
-- name_lc until gate B8 says it needs its own index.
SELECT base58Encode(mint) AS mint, base58Encode(creator) AS creator, toUnixTimestamp(block_time) AS created, name, symbol
FROM solana.launches
WHERE symbol_lc = lower({q:String})
ORDER BY block_time DESC
LIMIT 400;

-- Holders' lifetime totals in a coin (replaces adoption:adoption and adoption:adoption_ix).
SELECT base58Encode(trader) AS trader, min(first_trade) AS first_trade, max(last_trade) AS last_trade,
       sum(buys) AS buys, sum(sells) AS sells, sum(bought_raw) AS bought_raw, sum(sold_raw) AS sold_raw,
       sum(spent_lamports) AS spent_lamports, sum(got_lamports) AS got_lamports,
       sum(spent_usd) AS spent_usd, sum(got_usd) AS got_usd, sum(usd_trades) AS usd_trades
FROM solana.positions
WHERE mint = base58Decode({mint:String})
  AND trader IN (SELECT base58Decode(arrayJoin({traders:Array(String)})))
GROUP BY trader;

-- Top traders of a coin by realized SOL (average cost, from four sums). New read.
SELECT base58Encode(trader) AS trader, sum(buys) AS buys, sum(sells) AS sells,
       sum(got_lamports) AS got, sum(spent_lamports) AS spent,
       toInt64(sum(got_lamports)) - toInt64(sum(spent_lamports) * least(1., sum(sold_raw) / greatest(sum(bought_raw), 1))) AS realized_lamports
FROM solana.positions
WHERE mint = base58Decode({mint:String})
GROUP BY trader
ORDER BY realized_lamports DESC
LIMIT 100;

-- Wallet PnL across every coin it traded. New read; needs positions_by_trader (gate B6).
SELECT base58Encode(mint) AS mint, min(first_trade) AS first_trade, max(last_trade) AS last_trade,
       sum(buys) AS buys, sum(sells) AS sells, sum(bought_raw) AS bought_raw, sum(sold_raw) AS sold_raw,
       sum(spent_lamports) AS spent_lamports, sum(got_lamports) AS got_lamports,
       sum(spent_usd) AS spent_usd, sum(got_usd) AS got_usd
FROM solana.positions_by_trader
WHERE trader = base58Decode({trader:String})
GROUP BY mint
ORDER BY last_trade DESC
LIMIT {rows:UInt32};

-- Cohort members of a coin (replaces the address arrays of ix.cohorts).
-- Newest row per member first, then drop the withdrawn ones.
SELECT cohort, base58Encode(wallet) AS wallet, first_slot, detector, detector_version
FROM
(
    SELECT cohort, wallet, first_slot, detector, detector_version, is_member
    FROM solana.cohort_members
    WHERE mint = base58Decode({mint:String})
    ORDER BY mint, cohort, wallet, version DESC
    LIMIT 1 BY mint, cohort, wallet
)
WHERE is_member = 1;

-- Checks that must not scan trades by day: rows per day and table from the ledger.
SELECT toDate(first_time) AS day, table_name, sum(rows) AS rows, count() AS batches
FROM solana.ingest_log
WHERE first_time >= toDateTime({lo:UInt32}) AND first_time < toDateTime({hi:UInt32})
GROUP BY day, table_name
ORDER BY day, table_name;
