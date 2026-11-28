SELECT 'blocks' c, count() n, uniqExact(number) d, max(number)-min(number)+1 span, if(n=d AND d=span,'PASS','FAIL') r FROM bnb.blocks;
SELECT 'trade keys' c, count() n, uniqExact(block_number, log_index) d, if(n=d,'PASS','FAIL') r FROM bnb.trades;
SELECT 'candles = trades' c, (SELECT sum(trades) FROM bnb.candles_1m) a, (SELECT count() FROM bnb.trades) b, if(a=b,'PASS','FAIL') r;
SELECT 'trader stats = trades' c, (SELECT sum(buys)+sum(sells) FROM bnb.token_trader_stats) a, (SELECT count() FROM bnb.trades) b, if(a=b,'PASS','FAIL') r;
