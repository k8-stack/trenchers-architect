#!/bin/bash
# usage: chq.sh '<SELECT>'  -> prints the SQL and raw output (prod ClickHouse, --readonly 1)
echo "### SQL ($(date -u +%FT%TZ)):"; echo "$1"; echo "--- output:"
kubectl --context franktrench-production-admin -n trenchers exec clickhouse-0 -c clickhouse -- clickhouse-client --readonly 1 --format PrettyCompactMonoBlock -q "$1" 2>&1
echo
