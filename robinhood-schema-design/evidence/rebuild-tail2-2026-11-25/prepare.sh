#!/bin/bash
# 1) verify v1-tail2 in robinhood_raw against its manifest  2) ClickHouse to the 32 vCPU node  3) fresh robinhood
set -o pipefail
export KUBECONFIG=$HOME/.kube/hood-testing
q(){ kubectl -n ft-1 exec -i clickhouse-evm-0 -- sh -c 'clickhouse-client --user "$CLICKHOUSE_USER" --password "$CLICKHOUSE_PASSWORD" --multiquery --max_execution_time=0' 2>&1; }
SAS=$(tr -d '\n\r ' < ~/.hood-read-sas); SAS=${SAS#\?}
printf 'url = "https://hoodbfd1f2b8.blob.core.windows.net/hood-backfill/v1-tail2/manifest.json?%s"\n' "$SAS" | curl -fsS -K - -o /home/anand/TrenchersAI/architect/robinhood-schema-design/evidence/rebuild-tail2-2026-11-25/tail2_manifest.json || { echo "no v1-tail2 manifest"; exit 1; }; unset SAS
read FROM END B T LG < <(python3 -c "
import json;m=json.load(open('/home/anand/TrenchersAI/architect/robinhood-schema-design/evidence/rebuild-tail2-2026-11-25/tail2_manifest.json'));import collections;c=collections.Counter()
for p in m['parts']: c[p['dataset']]+=p['rows']
print(m['meta']['from_block'], m['meta']['end_block'], c['blocks'], c['transactions'], c['logs'])")
echo "manifest v1-tail2: $FROM..$END blocks=$B tx=$T logs=$LG"
[ "$FROM" = "122923203" ] || { echo "v1-tail2 does not start at 122923203"; exit 1; }
got=$(echo "SELECT (SELECT count() FROM robinhood_raw.blocks WHERE number >= $FROM AND number < $END), (SELECT count() FROM robinhood_raw.transactions WHERE block_number >= $FROM AND block_number < $END), (SELECT count() FROM robinhood_raw.logs WHERE block_number >= $FROM AND block_number < $END) FORMAT TSV" | q)
echo "robinhood_raw:     blocks/tx/logs = $got"
[ "$got" = "$(printf '%s\t%s\t%s' $B $T $LG)" ] || { echo "ROW COUNTS DIFFER"; exit 1; }
dup=$(echo "SELECT count() - (max(number) - min(number) + 1) FROM robinhood_raw.blocks FORMAT TSV" | q); [ "$dup" = "0" ] || { echo "DUPLICATE BLOCKS $dup"; exit 1; }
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
for f in /tmp/claude-1000/-home-anand-TrenchersAI/55d2b13c-46c1-40f0-a4c6-ab5d133de480/scratchpad/hoodv3-tree/migrations/clickhouse-robinhood/*.sql; do o=$(q < $f | cut -c1-200); [ -n "$o" ] && { echo "migration $(basename $f): $o"; exit 1; }; done
echo "robinhood recreated: $(echo "SELECT count() FROM system.tables WHERE database='robinhood' FORMAT TSV" | q) tables; free $(echo "SELECT formatReadableSize(free_space) FROM system.disks FORMAT TSV" | q)"
echo PREPARED
