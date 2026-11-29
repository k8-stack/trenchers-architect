SELECT
    countIf(block_number BETWEEN 57814698 AND 65149874) AS both_range_a,
    countIf(block_number BETWEEN 107453284 AND 107974511) AS both_range_b,
    count() AS both_all
FROM robinhood.trades
WHERE ((block_number BETWEEN 57814698 AND 65149874) OR (block_number BETWEEN 107453284 AND 107974511))
  AND (token, block_number, log_index) IN
  (
      SELECT toFixedString(unhex(substring(token, 3)), 20), block_number, log_index
      FROM pulse_evm.trades
  )
