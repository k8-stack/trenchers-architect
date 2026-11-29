#!/bin/bash
# T6: board read (statement B1, with FINAL) on token_board holding N active tokens, with unmerged newer versions on top.
S=/tmp/claude-1000/-home-anand-TrenchersAI/cbefb5cb-e6bc-47dd-b784-366c9913b909/scratchpad
N=$1
INS() { # $1 = how many rows, $2 = version offset, $3 = token modulus
$S/tch.sh "INSERT INTO rh_bench.token_state (token, version, as_of_block, last_activity_time, launch_block, launchpad, graduated, progress_bps, last_price_raw, last_usd_per_quote_raw, last_trade_block, last_trade_time, trades, buys, sells, volume_usd, vol_hour, vol_usd_hourly, holders, ledger_ok)
SELECT reinterpretAsFixedString(sipHash128(cityHash64(number, $2) % $3)), (121000000 + $2) * 1048576 + number % 1000, 121000000 + $2,
       now() - toIntervalSecond(cityHash64(number, 1) % 600000), 100000000 + cityHash64(number, 2) % 21000000, 'pons-v2', toUInt8(cityHash64(number, 3) % 10 = 0), toUInt16(cityHash64(number, 4) % 10000),
       1e-9, 1743e-18, 121000000, now(), number % 5000, number % 3000, number % 2000, toFloat64(number % 100000),
       toUInt32(intDiv(toUnixTimestamp(now()), 3600)), arrayMap(i -> toFloat32(cityHash64(number, i) % 1000), range(24)), toUInt32(number % 900), 1
FROM numbers($1)"; }
$S/tch.sh "TRUNCATE TABLE rh_bench.token_state; TRUNCATE TABLE rh_bench.token_board"
INS $N 0 $N
$S/tch.sh "OPTIMIZE TABLE rh_bench.token_board FINAL"
for i in $(seq 1 30); do INS 300 $i $N; done      # 30 commit windows, 300 tokens touched each, left unmerged
$S/tch.sh "SELECT 'token_board', sum(rows), count() AS parts, formatReadableSize(sum(data_compressed_bytes)), formatReadableSize(sum(data_uncompressed_bytes)) FROM system.parts WHERE database='rh_bench' AND table='token_board' AND active"
