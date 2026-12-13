-- Gate B1: a retried insert (same token) must change nothing in any table it reaches,
-- the materialized-view target included. Runs in database sol_test (the v1 DDL with the name swapped).
TRUNCATE TABLE sol_test.trades; TRUNCATE TABLE sol_test.positions; TRUNCATE TABLE sol_test.positions_by_trader;

-- A batch of 5 trades, written once.
INSERT INTO sol_test.trades (mint, slot, tx_index, event_index, block_time, signature, trader, side, token_amount_raw, quote_amount_raw)
SETTINGS insert_deduplication_token = 'trades:100:102', deduplicate_blocks_in_dependent_materialized_views = 1
SELECT toFixedString(repeat('m', 32), 32), 100 + number % 3, number, 0, toDateTime('2026-12-01 00:00:00', 'UTC') + number,
       toFixedString(repeat(toString(number), 64), 64), toFixedString(repeat('t', 32), 32), 'buy', 1000, 2000 FROM numbers(5);
INSERT INTO sol_test.positions (mint, trader, first_trade, last_trade, buys, sells, bought_raw, sold_raw, spent_lamports, got_lamports, spent_usd, got_usd, usd_trades, fees_lamports)
SETTINGS insert_deduplication_token = 'positions:100:102', deduplicate_blocks_in_dependent_materialized_views = 1
VALUES (toFixedString(repeat('m', 32), 32), toFixedString(repeat('t', 32), 32), '2026-12-01 00:00:00', '2026-12-01 00:00:04', 5, 0, 5000, 0, 10000, 0, 1.5, 0, 5, 25);

SELECT 'after first write' AS step, (SELECT count() FROM sol_test.trades) AS trades,
       (SELECT sum(buys) FROM sol_test.positions) AS pos_buys, (SELECT sum(buys) FROM sol_test.positions_by_trader) AS pos_by_trader_buys;

-- The same batch again, same tokens (the retry after a crash).
INSERT INTO sol_test.trades (mint, slot, tx_index, event_index, block_time, signature, trader, side, token_amount_raw, quote_amount_raw)
SETTINGS insert_deduplication_token = 'trades:100:102', deduplicate_blocks_in_dependent_materialized_views = 1
SELECT toFixedString(repeat('m', 32), 32), 100 + number % 3, number, 0, toDateTime('2026-12-01 00:00:00', 'UTC') + number,
       toFixedString(repeat(toString(number), 64), 64), toFixedString(repeat('t', 32), 32), 'buy', 1000, 2000 FROM numbers(5);
INSERT INTO sol_test.positions (mint, trader, first_trade, last_trade, buys, sells, bought_raw, sold_raw, spent_lamports, got_lamports, spent_usd, got_usd, usd_trades, fees_lamports)
SETTINGS insert_deduplication_token = 'positions:100:102', deduplicate_blocks_in_dependent_materialized_views = 1
VALUES (toFixedString(repeat('m', 32), 32), toFixedString(repeat('t', 32), 32), '2026-12-01 00:00:00', '2026-12-01 00:00:04', 5, 0, 5000, 0, 10000, 0, 1.5, 0, 5, 25);

SELECT 'after retry, same token' AS step, (SELECT count() FROM sol_test.trades) AS trades,
       (SELECT sum(buys) FROM sol_test.positions) AS pos_buys, (SELECT sum(buys) FROM sol_test.positions_by_trader) AS pos_by_trader_buys;

-- The next batch: byte-identical rows under a new token must be kept (the token decides, not the data).
INSERT INTO sol_test.positions (mint, trader, first_trade, last_trade, buys, sells, bought_raw, sold_raw, spent_lamports, got_lamports, spent_usd, got_usd, usd_trades, fees_lamports)
SETTINGS insert_deduplication_token = 'positions:103:105', deduplicate_blocks_in_dependent_materialized_views = 1
VALUES (toFixedString(repeat('m', 32), 32), toFixedString(repeat('t', 32), 32), '2026-12-01 00:00:00', '2026-12-01 00:00:04', 5, 0, 5000, 0, 10000, 0, 1.5, 0, 5, 25);

SELECT 'after next batch, new token' AS step, (SELECT count() FROM sol_test.trades) AS trades,
       (SELECT sum(buys) FROM sol_test.positions) AS pos_buys, (SELECT sum(buys) FROM sol_test.positions_by_trader) AS pos_by_trader_buys;
