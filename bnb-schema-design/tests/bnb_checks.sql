SELECT 'C1 trades distinct keys' c, count() n, uniqExact(block_number, log_index) d, if(n=d,'PASS','FAIL') r FROM bnb.trades;
SELECT 'C2 candles_1m trades = trades' c, (SELECT sum(trades) FROM bnb.candles_1m) a, (SELECT count() FROM bnb.trades) b, if(a=b,'PASS','FAIL') r;
SELECT 'C3 trader_stats buys+sells = trades' c, (SELECT sum(buys)+sum(sells) FROM bnb.token_trader_stats) a, (SELECT count() FROM bnb.trades) b, if(a=b,'PASS','FAIL') r;
SELECT 'C4 token_state.trades = recount (tokens with mismatch)' c, countIf(s.t != r.n) bad, count() tokens, if(bad=0,'PASS','FAIL') x FROM (SELECT token, argMax(trades, version) t FROM bnb.token_state GROUP BY token) s INNER JOIN (SELECT token, count() n FROM bnb.trades GROUP BY token) r USING token;
SELECT 'C5 router as trader' c, countIf(trader IN (SELECT address FROM bnb.quote_assets)) quote_as_trader, count() n, 'see C5b' r FROM bnb.trades;
SELECT 'C6 usd 0 with no source' c, countIf(usd_per_quote_raw = 0 AND usd_source != '') bad_zero, countIf(usd_source='') unpriced, count() n, if(bad_zero=0,'PASS','FAIL') r FROM bnb.trades;
SELECT 'C7 candles unpriced shown as 0 usd' c, countIf(priced_trades=0 AND volume_usd!=0) bad, countIf(priced_trades=0) unpriced_candles, if(bad=0,'PASS','FAIL') r FROM bnb.candles_1m;
SELECT 'C8 blocks contiguous once' c, count() n, uniqExact(number) d, max(number)-min(number)+1 span, if(n=d AND d=span,'PASS','FAIL') r FROM bnb.blocks;
SELECT 'C9 trades per venue' c, venue, count() n FROM bnb.trades GROUP BY venue ORDER BY n DESC LIMIT 12;
