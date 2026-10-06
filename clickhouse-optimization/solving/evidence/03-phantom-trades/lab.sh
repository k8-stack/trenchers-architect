#!/bin/bash
echo "-- LAB SQL (clickhouse-lab-0, user lab_ro) @ $(date -u +%FT%TZ): $1"
P=$(kubectl --context franktrench-production-admin -n trenchers get secret clickhouse-lab-secrets -o jsonpath='{.data.CLICKHOUSE_LAB_RO_PASSWORD}' | base64 -d)
kubectl --context franktrench-production-admin -n trenchers exec clickhouse-lab-0 -- clickhouse-client --user lab_ro --password "$P" --max_execution_time 120 -q "$1" 2>&1
echo
