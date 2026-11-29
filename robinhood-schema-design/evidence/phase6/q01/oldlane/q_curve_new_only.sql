SELECT toDate(block_time) AS d, block_number < 58092878 AS below_old_backfill_floor,
       count() AS new_only_curve_trades, uniqExact(token) AS tokens,
       countIf(token IN (SELECT toFixedString(unhex(substring(token, 3)), 20) FROM pulse_evm.trades)) AS on_tokens_the_old_lane_has,
       min(block_number) AS first_block, max(block_number) AS last_block
FROM robinhood.trades
WHERE ((block_number BETWEEN 57814698 AND 65149874) OR (block_number BETWEEN 107453284 AND 107974511))
  AND venue = 'pons-v2' AND market_kind = 'curve'
  AND (token, block_number, log_index) NOT IN
  (
      SELECT toFixedString(unhex(substring(token, 3)), 20), block_number, log_index
      FROM pulse_evm.trades
  )
GROUP BY d, below_old_backfill_floor
ORDER BY d, below_old_backfill_floor DESC
