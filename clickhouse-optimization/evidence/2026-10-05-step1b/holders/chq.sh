#!/bin/bash
# usage: chq.sh <name> "<SQL>"   -> appends SQL + raw output to <name>.txt in evidence dir
E=/home/anand/TrenchersAI/architect/clickhouse-optimization/evidence/2026-10-05-step1b/holders
name=$1; shift
{ echo "-- $(date -u +%FT%TZ)"; echo "$1"; echo "-- output:"; kubectl --context franktrench-production-admin -n trenchers exec clickhouse-0 -c clickhouse -- clickhouse-client --readonly 1 --max_execution_time 60 --format PrettyCompactMonoBlock -q "$1" 2>&1; echo; } | tee -a $E/$name.txt
