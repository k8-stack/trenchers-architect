#!/bin/bash
# Compute cost of the search statement's prefix filter over N synthetic tokens built in memory
# (two short lower-case strings each). Read-only, creates nothing. Does not measure disk.
run() { kubectl --context franktrench-production-admin -n trenchers exec clickhouse-0 -c clickhouse -- clickhouse-client --readonly 1 --time --max_threads 4 -q "$1" 2>&1 | tail -1; }
for N in 300000 1000000 5000000; do
  Q="SELECT token, symbol_lc FROM (SELECT reinterpretAsFixedString(sipHash128(number)) AS token, lower(hex(cityHash64(number) % 4294967296)) AS symbol_lc, concat(lower(hex(cityHash64(number, 1))), ' token') AS name_lc, number AS ver FROM numbers($N)) WHERE startsWith(symbol_lc, 'pe') OR startsWith(name_lc, 'pe') ORDER BY symbol_lc = 'pe' DESC, ver DESC LIMIT 20 FORMAT Null"
  for i in 1 2 3; do echo "tokens=$N run=$i seconds=$(run "$Q")"; done
done
