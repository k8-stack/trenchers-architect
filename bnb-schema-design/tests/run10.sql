WITH (SELECT max(block_number)-200 FROM bnb.trades) AS b0,
swaps AS (
  SELECT block_number, log_index, address, lower(hex(topic0)) t FROM bnb.raw_logs
  WHERE block_number > b0 AND block_number <= b0+150 AND lower(hex(topic0)) IN ('d78ad95fa46c994b6551d0da85fc275fe613ce37657fb8d5e3d130840159d822','c42079f94a6350d7e6235f29174924f928cc2ac818eb64fed8004e115fbcca67','19b47279256b2a23a1665c810c8d55a1758940ee09377d4f8d26497a3577dc83')),
p AS (SELECT substring(pool_id, 13, 20) addr, argMax(token, ver) token, argMax(quote_token, ver) q FROM bnb.pools WHERE kind IN (2,3) GROUP BY pool_id),
tr AS (SELECT block_number, log_index FROM bnb.trades WHERE block_number > b0 AND block_number <= b0+150)
SELECT
  multiIf((s.block_number, s.log_index) IN (SELECT block_number, log_index FROM tr), 'trade',
          p.addr = '', 'pool not registered',
          p.token = toFixedString(unhex(repeat('00',20)),20), 'quote-quote pool (no traded token)',
          'registered pool, no trade') AS outcome,
  count() n
FROM swaps s LEFT JOIN p ON p.addr = s.address
GROUP BY outcome ORDER BY n DESC;
