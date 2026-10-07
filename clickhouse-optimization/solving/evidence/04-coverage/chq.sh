#!/usr/bin/env bash
# usage: chq.sh <evidence-file> < query.sql   (prod ClickHouse, --readonly 1; appends query + output)
set -euo pipefail
out="$1"; q="$(cat)"
{ echo "-- run $(date -u +%FT%TZ) prod clickhouse-0 --readonly 1"; echo "$q"; echo "-- output:"; } >> "$out"
kubectl --context franktrench-production-admin -n trenchers exec -i clickhouse-0 -c clickhouse -- clickhouse-client --readonly 1 -q "$q" 2>&1 | tee -a "$out"
echo >> "$out"
