#!/bin/bash
set -o pipefail
export KUBECONFIG=$HOME/.kube/hood-testing; N=/home/anand/TrenchersAI/architect/robinhood-schema-design/evidence/rebuild-final-2026-11-28
q(){ kubectl -n ft-1 exec -i clickhouse-evm-0 -- sh -c 'clickhouse-client --user "$CLICKHOUSE_USER" --password "$CLICKHOUSE_PASSWORD" --multiquery --max_execution_time=0' 2>&1; }
kubectl -n ft-1 scale deploy/evm-fold deploy/evm-enrich --replicas=0 >/dev/null; kubectl -n ft-1 wait --for=delete pod -l app=evm-fold --timeout=180s >/dev/null 2>&1
C=$(echo "SELECT max(block_number) FROM robinhood.checkpoints WHERE lane='ingest' FORMAT TSV" | q); L=$(echo "SELECT max(window_end) FROM robinhood.ingest_log FORMAT TSV" | q)
R=$(echo "SELECT max(number), count(), max(number)+1-count() FROM robinhood_raw.blocks FORMAT TSV" | q)
echo "live checkpoint $C, last ingest_log window end $L, robinhood_raw blocks (max, count, gap) $R" | tee $N/stop_point.txt
[ "$C" = "$L" ] || { echo "checkpoint != last window: not a clean stop"; exit 1; }
[ "$(echo "$R" | cut -f3)" = "0" ] || { echo "robinhood_raw has gaps"; exit 1; }
[ "$(echo "$R" | cut -f1)" = "$C" ] || { echo "robinhood_raw max block != checkpoint"; exit 1; }
echo $((C+1)) > $N/until.txt
until kubectl get nodes --no-headers | grep ft1evm32 | grep -q " Ready"; do sleep 15; done
kubectl -n ft-1 patch resourcequota tenant-budget --type merge -p '{"spec":{"hard":{"limits.cpu":"96","limits.memory":"260Gi","requests.cpu":"64","requests.memory":"200Gi"}}}' >/dev/null
kubectl -n ft-1 get cm clickhouse-evm-config -o json | python3 -I -c "
import sys,json,re
d=json.load(sys.stdin); l=d['data']['limits.xml']; u=d['data']['users-limits.xml']
l=re.sub(r'<max_server_memory_usage>\d+<','<max_server_memory_usage>95000000000<',l); l=re.sub(r'<background_pool_size>\d+<','<background_pool_size>24<',l); l=re.sub(r'<merges_mutations_memory_usage_soft_limit>\d+<','<merges_mutations_memory_usage_soft_limit>30000000000<',l); l=re.sub(r'<mark_cache_size>\d+<','<mark_cache_size>4294967296<',l)
u=re.sub(r'<max_memory_usage>\d+<','<max_memory_usage>40000000000<',u); u=re.sub(r'<max_memory_usage_for_user>\d+<','<max_memory_usage_for_user>85000000000<',u); u=re.sub(r'<max_threads>\d+<','<max_threads>24<',u)
d['data']['limits.xml']=l; d['data']['users-limits.xml']=u
for k in ('resourceVersion','uid','creationTimestamp','managedFields'): d['metadata'].pop(k,None)
d['metadata'].get('annotations',{}).pop('kubectl.kubernetes.io/last-applied-configuration',None)
json.dump(d,sys.stdout)" | kubectl apply -f - >/dev/null
kubectl cordon aks-ft1evm-17066989-vmss000008 >/dev/null
kubectl -n ft-1 patch sts clickhouse-evm --type json -p '[{"op":"replace","path":"/spec/template/spec/containers/0/resources","value":{"requests":{"cpu":"20","memory":"100Gi"},"limits":{"cpu":"24","memory":"110Gi"}}}]' >/dev/null
kubectl -n ft-1 rollout status sts/clickhouse-evm --timeout=900s >/dev/null; kubectl uncordon aks-ft1evm-17066989-vmss000008 >/dev/null
echo "clickhouse on: $(kubectl -n ft-1 get pod clickhouse-evm-0 -o jsonpath='{.spec.nodeName}')"
echo "DROP DATABASE IF EXISTS robinhood SYNC SETTINGS max_table_size_to_drop=0, max_partition_size_to_drop=0" | q
for f in /tmp/claude-1000/-home-anand-TrenchersAI/cbefb5cb-e6bc-47dd-b784-366c9913b909/scratchpad/hoodv3-final/migrations/clickhouse-robinhood/*.sql; do o=$(q < $f | cut -c1-200); [ -n "$o" ] && { echo "migration $(basename $f): $o"; exit 1; }; done
echo "robinhood recreated: $(echo "SELECT count() FROM system.tables WHERE database='robinhood' FORMAT TSV" | q) tables; raw logs $(echo "SELECT count() FROM robinhood_raw.logs FORMAT TSV" | q); free $(echo "SELECT formatReadableSize(free_space) FROM system.disks FORMAT TSV" | q)"
echo PREPARED
