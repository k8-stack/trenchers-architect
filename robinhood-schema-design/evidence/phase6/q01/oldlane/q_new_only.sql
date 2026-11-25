SELECT
    if(block_number <= 65149874, 'A: blocks 57,814,698 to 65,149,874', 'B: blocks 107,453,284 to 107,974,511') AS block_range,
    venue, toString(market_kind) AS market_kind,
    token IN (SELECT toFixedString(unhex(substring(token, 3)), 20) FROM pulse_evm.trades) AS token_is_in_old_lane,
    count() AS new_only_trades, uniqExact(token) AS tokens
FROM robinhood.trades
WHERE ((block_number BETWEEN 57814698 AND 65149874) OR (block_number BETWEEN 107453284 AND 107974511))
  AND (token, block_number, log_index) NOT IN
  (
      SELECT toFixedString(unhex(substring(token, 3)), 20), block_number, log_index
      FROM pulse_evm.trades
  )
GROUP BY block_range, venue, market_kind, token_is_in_old_lane
ORDER BY block_range, new_only_trades DESC
