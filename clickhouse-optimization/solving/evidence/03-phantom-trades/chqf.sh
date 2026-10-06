#!/bin/bash
# usage: chqf.sh <sqlfile with {SKIPPED} placeholder> <outfile> ; substitutes the skipped-slot list from 30-skipped-slots-public-rpc.json
D=$(dirname "$0")
L=$(python3 -c "import json;print(','.join(map(str,json.load(open('$D/30-skipped-slots-public-rpc.json'))['skipped'])))")
SQL=$(cat "$1")
{ echo "### SQL ($(date -u +%FT%TZ)) [{SKIPPED} = 1361 finalized-skipped slots from 30-skipped-slots-public-rpc.json]:"; echo "$SQL"; echo "--- output:"
echo "${SQL//\{SKIPPED\}/$L}" | kubectl --context franktrench-production-admin -n trenchers exec -i clickhouse-0 -c clickhouse -- clickhouse-client --readonly 1 --max_execution_time 120 --format PrettyCompactMonoBlock 2>&1
echo; } | tee -a "$2"
