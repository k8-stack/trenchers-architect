#!/bin/bash
# usage: chq.sh <name> "<SQL>"  -> appends SQL + raw output to evidence/<name>.txt and prints it
E=/home/anand/TrenchersAI/architect/clickhouse-optimization/evidence/2026-10-05-step1b/cohorts
n=$1; shift
{ echo "### $(date -u +%FT%TZ)"; echo "SQL: $1"; echo "--- output"; kubectl --context franktrench-production-admin -n trenchers exec clickhouse-0 -c clickhouse -- clickhouse-client --readonly 1 --format PrettyCompactMonoBlock -q "$1" 2>&1; echo; } | tee -a $E/$n.txt
