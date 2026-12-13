-- After a server restart: the first batch once more under its old token. Still nothing may change.
INSERT INTO sol_test.positions (mint, trader, first_trade, last_trade, buys, sells, bought_raw, sold_raw, spent_lamports, got_lamports, spent_usd, got_usd, usd_trades, fees_lamports)
SETTINGS insert_deduplication_token = 'positions:100:102', deduplicate_blocks_in_dependent_materialized_views = 1
VALUES (toFixedString(repeat('m', 32), 32), toFixedString(repeat('t', 32), 32), '2026-12-01 00:00:00', '2026-12-01 00:00:04', 5, 0, 5000, 0, 10000, 0, 1.5, 0, 5, 25);
INSERT INTO sol_test.trades (mint, slot, tx_index, event_index, block_time, signature, trader, side, token_amount_raw, quote_amount_raw)
SETTINGS insert_deduplication_token = 'trades:100:102', deduplicate_blocks_in_dependent_materialized_views = 1
SELECT toFixedString(repeat('m', 32), 32), 100 + number % 3, number, 0, toDateTime('2026-12-01 00:00:00', 'UTC') + number,
       toFixedString(repeat(toString(number), 64), 64), toFixedString(repeat('t', 32), 32), 'buy', 1000, 2000 FROM numbers(5);
SELECT 'after restart + retry' AS step, (SELECT count() FROM sol_test.trades) AS trades,
       (SELECT sum(buys) FROM sol_test.positions) AS pos_buys, (SELECT sum(buys) FROM sol_test.positions_by_trader) AS pos_by_trader_buys;
