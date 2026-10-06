#!/bin/bash
# usage: ch.sh "<SQL>"  -- prints SQL and result
echo "-- SQL @ $(date -u +%FT%TZ): $1"
kubectl --context franktrench-production-admin -n trenchers exec clickhouse-0 -c clickhouse -- clickhouse-client --readonly 1 --max_execution_time 120 -q "$1" 2>&1
echo
