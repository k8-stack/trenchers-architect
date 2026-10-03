#!/usr/bin/env bash
# F-226 / TRE-5830 "done when" check, step 1 of 2.
# Snapshots the 7 board lists at one instant T0 from pulse-production.trenchers.ai
# and prints the ClickHouse SQL to run (ops MCP ch_query) for 5m over (T0-300, T0].
# Step 2: save the ch_query rows as "<mint8> b5 s5 v5 last_t" lines to ch.txt and run compare.py.
set -euo pipefail
cd "${1:-.}"
T0=$(date -u +%s); echo "$T0" > t0
for p in discover/trending discover/top discover/surging discover/early pulse/new pulse/final_stretch pulse/migrated; do
  curl -s --max-time 15 -A 'Mozilla/5.0' "https://pulse-production.trenchers.ai/$p" > "b_${p//\//_}.json" &
done; wait
python3 - <<'PY'
import json,glob
cards={}
for f in glob.glob('b_*.json'):
    for c in json.load(open(f))['states']: cards[c['mint']]=c
json.dump(cards,open('cards.json','w'))
T0=int(open('t0').read())
ms=",".join("'%s'"%m for m in cards)
print(f"-- {len(cards)} cards, T0={T0}")
print(f"SELECT mint, countIf(side='buy' AND block_time > toDateTime({T0}-300)) b5, countIf(side='sell' AND block_time > toDateTime({T0}-300)) s5, round(sumIf(sol_amount_lamports, block_time > toDateTime({T0}-300))/1e9,3) v5, toUnixTimestamp(max(block_time)) last_t FROM pulse.trades WHERE block_time > toDateTime({T0}-3600) AND block_time <= toDateTime({T0}) AND mint IN ({ms}) GROUP BY mint")
PY
