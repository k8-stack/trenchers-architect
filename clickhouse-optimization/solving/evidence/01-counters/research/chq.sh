#!/bin/bash
# usage: chq.sh '<SELECT>' [outfile]  -> appends SQL + raw output (prod ClickHouse, --readonly 1)
out="${2:-/dev/stdout}"
{ echo "### SQL ($(date -u +%FT%TZ)):"; echo "$1"; echo "--- output:"
kubectl --context franktrench-production-admin -n trenchers exec clickhouse-0 -c clickhouse -- clickhouse-client --readonly 1 --max_execution_time 60 --format PrettyCompactMonoBlock -q "$1" 2>&1
echo; } | tee -a "$out"
