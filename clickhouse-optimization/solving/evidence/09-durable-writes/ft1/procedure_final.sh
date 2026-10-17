#!/usr/bin/env bash
# ft-1 e2e: baseline 2m -> ClickHouse down -> 3m -> restart st-indexerd during
# the outage -> 3m -> ClickHouse back -> wait for recovery. Logs timestamps.
K="kubectl --context trenchers-testing -n ft-1"
log() { echo "$(date -u +%FT%TZ) $*"; }
log "T0 baseline start"
sleep 120
log "T1 ClickHouse STOP (sts clickhouse -> 0)"
$K scale sts clickhouse --replicas=0
$K wait --for=delete pod/clickhouse-0 --timeout=180s && log "clickhouse-0 gone"
sleep 180
OLD=$($K get pods -l app=st-indexerd -o jsonpath='{.items[0].metadata.name}')
log "T2 CRASH st-indexerd during the outage (SIGKILL, no grace) (delete $OLD)"
$K delete pod "$OLD" --grace-period=0 --force
$K wait --for=delete pod/"$OLD" --timeout=180s && log "old indexer pod gone"
sleep 180
log "T3 ClickHouse START (sts clickhouse -> 1)"
$K scale sts clickhouse --replicas=1
$K wait --for=condition=Ready pod/clickhouse-0 --timeout=600s && log "clickhouse-0 Ready"
$K wait --for=condition=Ready pod -l app=st-indexerd --timeout=900s && log "st-indexerd Ready"
sleep 600
log "T4 end of observation"
