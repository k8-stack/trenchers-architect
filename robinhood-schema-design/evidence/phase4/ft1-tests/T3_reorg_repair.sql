-- T3: the reorganisation repair of 04g section 5.1, on rh_bench.
-- Scenario: every block from W = 107,960,000 on is "replaced". For the test the replacement blocks hold the
-- same trades, so a correct repair must end in exactly the state it started from.
DROP TABLE IF EXISTS rh_bench.t3_removed; DROP TABLE IF EXISTS rh_bench.t3_before;
CREATE TABLE rh_bench.t3_before ENGINE = Memory AS
SELECT 'trades' AS t, toUInt64(count()) AS n, sum(cityHash64(token, block_number, log_index)) AS h FROM rh_bench.trades
UNION ALL SELECT 'candles_1m', toUInt64(sum(n)), sum(cityHash64(token, quote_token, bucket, n, o, c, hi, lo, vq)) FROM (SELECT token, quote_token, bucket, sum(trades) n, argMinMerge(open) o, argMaxMerge(close) c, max(high) hi, min(low) lo, sum(volume_quote_raw) vq FROM rh_bench.candles_1m GROUP BY token, quote_token, bucket)
UNION ALL SELECT 'candles_1h', toUInt64(sum(n)), sum(cityHash64(token, quote_token, bucket, n, o, c, hi, lo, vq)) FROM (SELECT token, quote_token, bucket, sum(trades) n, argMinMerge(open) o, argMaxMerge(close) c, max(high) hi, min(low) lo, sum(volume_quote_raw) vq FROM rh_bench.candles_1h GROUP BY token, quote_token, bucket)
UNION ALL SELECT 'token_trader_stats', toUInt64(sum(b) + sum(s)), sum(cityHash64(token, trader, quote_token, b, s, bt, sq, ft, lt)) FROM (SELECT token, trader, quote_token, sum(buys) b, sum(sells) s, sum(bought_token_raw) bt, sum(spent_quote_raw) sq, min(first_time) ft, max(last_time) lt FROM rh_bench.token_trader_stats GROUP BY token, trader, quote_token);

CREATE TABLE rh_bench.t3_removed ENGINE = MergeTree ORDER BY (token, block_number, log_index) AS SELECT * FROM rh_bench.trades WHERE block_number >= 107960000;
SELECT 'removed trades', count(), 'affected tokens', uniqExact(token), 'first time', min(block_time) FROM rh_bench.t3_removed;

-- step 5: bars and trader totals of the affected tokens
ALTER TABLE rh_bench.candles_1m DELETE WHERE token IN (SELECT token FROM rh_bench.t3_removed) AND bucket >= (SELECT toStartOfMinute(min(block_time)) FROM rh_bench.t3_removed) SETTINGS mutations_sync = 2;
ALTER TABLE rh_bench.candles_1h DELETE WHERE token IN (SELECT token FROM rh_bench.t3_removed) AND bucket >= (SELECT toStartOfHour(min(block_time)) FROM rh_bench.t3_removed) SETTINGS mutations_sync = 2;
ALTER TABLE rh_bench.token_trader_stats DELETE WHERE token IN (SELECT token FROM rh_bench.t3_removed) SETTINGS mutations_sync = 2;
-- step 6: events (lightweight delete)
DELETE FROM rh_bench.trades WHERE block_number >= 107960000;
SELECT 'after delete: trades left at or after W (expect 0)', count() FROM rh_bench.trades WHERE block_number >= 107960000;

-- step 7: the fold writes the replacement blocks with a new fork epoch; the views refill from W on
INSERT INTO rh_bench.trades SELECT * FROM rh_bench.t3_removed SETTINGS insert_deduplication_token = 'trades:107960000:1', deduplicate_blocks_in_dependent_materialized_views = 1;
-- the part before W: first bucket for bars, whole history for trader totals, affected tokens only.
-- (inserted straight into the view targets, so the views do not fire again)
INSERT INTO rh_bench.candles_1m SELECT token, quote_token, toStartOfMinute(block_time) AS bucket, argMinState(price_raw, block_number * 1048576 + log_index), argMaxState(price_raw, block_number * 1048576 + log_index), max(price_raw), min(price_raw), argMinState(price_raw * usd_per_quote_raw, if(usd_per_quote_raw > 0, block_number * 1048576 + log_index, 18446744073709551615)), argMaxState(price_raw * usd_per_quote_raw, if(usd_per_quote_raw > 0, block_number * 1048576 + log_index, 0)), max(price_raw * usd_per_quote_raw), min(if(usd_per_quote_raw > 0, price_raw * usd_per_quote_raw, inf)), sum(token_amount_raw), sum(quote_amount_raw), sumIf(quote_amount_raw, side = 'buy'), sum(toFloat64(quote_amount_raw) * usd_per_quote_raw), sumIf(toFloat64(quote_amount_raw) * usd_per_quote_raw, side = 'buy'), count(), countIf(side = 'buy'), uniqState(trader)
FROM rh_bench.trades WHERE token IN (SELECT token FROM rh_bench.t3_removed) AND block_time >= (SELECT toStartOfMinute(min(block_time)) FROM rh_bench.t3_removed) AND block_number < 107960000 GROUP BY token, quote_token, bucket;
INSERT INTO rh_bench.candles_1h SELECT token, quote_token, toStartOfHour(block_time) AS bucket, argMinState(price_raw, block_number * 1048576 + log_index), argMaxState(price_raw, block_number * 1048576 + log_index), max(price_raw), min(price_raw), argMinState(price_raw * usd_per_quote_raw, if(usd_per_quote_raw > 0, block_number * 1048576 + log_index, 18446744073709551615)), argMaxState(price_raw * usd_per_quote_raw, if(usd_per_quote_raw > 0, block_number * 1048576 + log_index, 0)), max(price_raw * usd_per_quote_raw), min(if(usd_per_quote_raw > 0, price_raw * usd_per_quote_raw, inf)), sum(token_amount_raw), sum(quote_amount_raw), sumIf(quote_amount_raw, side = 'buy'), sum(toFloat64(quote_amount_raw) * usd_per_quote_raw), sumIf(toFloat64(quote_amount_raw) * usd_per_quote_raw, side = 'buy'), count(), countIf(side = 'buy'), uniqState(trader)
FROM rh_bench.trades WHERE token IN (SELECT token FROM rh_bench.t3_removed) AND block_time >= (SELECT toStartOfHour(min(block_time)) FROM rh_bench.t3_removed) AND block_number < 107960000 GROUP BY token, quote_token, bucket;
INSERT INTO rh_bench.token_trader_stats SELECT token, trader, quote_token, countIf(side = 'buy'), countIf(side = 'sell'), sumIf(token_amount_raw, side = 'buy'), sumIf(token_amount_raw, side = 'sell'), sumIf(quote_amount_raw, side = 'buy'), sumIf(toUInt256(quote_amount_raw - fee_raw - tax_raw), side = 'sell'), sumIf(toFloat64(quote_amount_raw) * usd_per_quote_raw, side = 'buy'), sumIf(toFloat64(quote_amount_raw - fee_raw - tax_raw) * usd_per_quote_raw, side = 'sell'), min(block_time), max(block_time)
FROM rh_bench.trades WHERE token IN (SELECT token FROM rh_bench.t3_removed) AND block_number < 107960000 GROUP BY token, trader, quote_token;

-- compare with the state before
SELECT b.t, b.n AS n_before, a.n AS n_after, b.h = a.h AS identical FROM rh_bench.t3_before b JOIN (
SELECT 'trades' AS t, toUInt64(count()) AS n, sum(cityHash64(token, block_number, log_index)) AS h FROM rh_bench.trades
UNION ALL SELECT 'candles_1m', toUInt64(sum(n)), sum(cityHash64(token, quote_token, bucket, n, o, c, hi, lo, vq)) FROM (SELECT token, quote_token, bucket, sum(trades) n, argMinMerge(open) o, argMaxMerge(close) c, max(high) hi, min(low) lo, sum(volume_quote_raw) vq FROM rh_bench.candles_1m GROUP BY token, quote_token, bucket)
UNION ALL SELECT 'candles_1h', toUInt64(sum(n)), sum(cityHash64(token, quote_token, bucket, n, o, c, hi, lo, vq)) FROM (SELECT token, quote_token, bucket, sum(trades) n, argMinMerge(open) o, argMaxMerge(close) c, max(high) hi, min(low) lo, sum(volume_quote_raw) vq FROM rh_bench.candles_1h GROUP BY token, quote_token, bucket)
UNION ALL SELECT 'token_trader_stats', toUInt64(sum(b) + sum(s)), sum(cityHash64(token, trader, quote_token, b, s, bt, sq, ft, lt)) FROM (SELECT token, trader, quote_token, sum(buys) b, sum(sells) s, sum(bought_token_raw) bt, sum(spent_quote_raw) sq, min(first_time) ft, max(last_time) lt FROM rh_bench.token_trader_stats GROUP BY token, trader, quote_token)
) a ON a.t = b.t ORDER BY b.t;
