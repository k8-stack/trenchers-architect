#!/usr/bin/env bash
# usage: labq.sh <evidence-file> < sql   (lab clickhouse-lab-0, user lab_ro; password read inside the pod, never printed)
out="$1"; q="$(cat)"
{ echo "-- LAB run $(date -u +%FT%TZ) clickhouse-lab-0 user lab_ro"; echo "$q"; echo "-- output:"; } >> "$out"
kubectl --context franktrench-production-admin -n trenchers exec -i clickhouse-lab-0 -- sh -c 'clickhouse-client --user lab_ro --password "$CLICKHOUSE_LAB_RO_PASSWORD" --format PrettyCompactMonoBlock --multiquery' <<< "$q" 2>&1 | tee -a "$out"
echo >> "$out"
