#!/bin/bash
# usage: labf.sh '<SQL with {SKIPPED}>' outfile  (lab ClickHouse, lab_ro; password read at run time, never printed)
D=$(dirname "$0")
L=$(python3 -c "import json;print(','.join(map(str,json.load(open('$D/30-skipped-slots-public-rpc.json'))['skipped'])))")
P=$(kubectl --context franktrench-production-admin -n trenchers get secret clickhouse-lab-secrets -o jsonpath='{.data.CLICKHOUSE_LAB_RO_PASSWORD}' | base64 -d)
SQL="$1"
{ echo "-- LAB SQL (clickhouse-lab-0, lab_ro) @ $(date -u +%FT%TZ) [{SKIPPED}=30-skipped-slots-public-rpc.json]: $SQL"
echo "${SQL//\{SKIPPED\}/$L}" | kubectl --context franktrench-production-admin -n trenchers exec -i clickhouse-lab-0 -- clickhouse-client --user lab_ro --password "$P" --max_execution_time 120 --format PrettyCompactMonoBlock 2>&1; echo; } | tee -a "$2"
