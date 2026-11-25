#!/bin/bash
# Measures the COMPUTE cost of the board statement's new parts (24-hour volume from a per-row
# hourly ring, per-stage eligibility, ranking, top 100 per stage) on synthetic rows generated in
# memory by numbers(). Read-only, creates nothing, reads no stored data. It does not measure disk.
run() { kubectl --context franktrench-production-admin -n trenchers exec clickhouse-0 -c clickhouse -- clickhouse-client --readonly 1 --time --max_threads 4 -q "$1" 2>&1 | tail -1; }
for N in 20000 100000 500000; do
  Q="SELECT stage, token, vol24, rank_key FROM (
       SELECT
         reinterpretAsFixedString(sipHash128(number)) AS token,
         toUInt8(number % 10 = 0) AS graduated,
         toUInt16(cityHash64(number) % 10000) AS progress_bps,
         now() - toIntervalSecond(cityHash64(number, 1) % 700000) AS last_activity_time,
         toUInt32(intDiv(toUnixTimestamp(now()), 3600) - cityHash64(number, 2) % 30) AS vol_hour,
         arrayMap(i -> toFloat32(cityHash64(number, i) % 100000), range(24)) AS vol_usd_hourly,
         number AS launch_block, cityHash64(number, 3) % 121000000 AS last_trade_block,
         multiIf(graduated = 1, 'migrated', progress_bps >= 5000, 'about', 'new') AS stage,
         arraySum(arraySlice(vol_usd_hourly, toUInt32(least(24, intDiv(toUnixTimestamp(now()), 3600) - vol_hour)) + 1)) AS vol24,
         multiIf(stage = 'about', toFloat64(progress_bps), stage = 'migrated', toFloat64(last_trade_block), toFloat64(launch_block)) AS rank_key
       FROM numbers($N)
     )
     WHERE last_activity_time >= now() - if(stage = 'new', toIntervalDay(1), toIntervalDay(7))
     ORDER BY rank_key DESC LIMIT 100 BY stage FORMAT Null"
  for i in 1 2 3; do echo "rows=$N run=$i seconds=$(run "$Q")"; done
done
