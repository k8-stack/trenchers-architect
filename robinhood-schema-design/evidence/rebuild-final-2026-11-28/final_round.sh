#!/bin/bash
set -o pipefail
export KUBECONFIG=$HOME/.kube/hood-testing; N=/home/anand/TrenchersAI/architect/robinhood-schema-design/evidence/rebuild-final-2026-11-28
q(){ kubectl -n ft-1 exec -i clickhouse-evm-0 -- sh -c 'clickhouse-client --user "$CLICKHOUSE_USER" --password "$CLICKHOUSE_PASSWORD" --multiquery --max_execution_time=0' 2>&1; }
until [ -s /home/anand/TrenchersAI/architect/robinhood-schema-design/orchestration/image_ready.json ]; do sleep 60; done; cat /home/anand/TrenchersAI/architect/robinhood-schema-design/orchestration/image_ready.json
[ "$(python3 -c "import json;print(json.load(open('/home/anand/TrenchersAI/architect/robinhood-schema-design/orchestration/image_ready.json'))['conclusion'])")" = "success" ] || { echo IMAGE FAILED; exit 1; }
T=$(python3 -c "import json;print(json.load(open('/home/anand/TrenchersAI/architect/robinhood-schema-design/orchestration/image_ready.json'))['image_tag'])"); echo $T > $N/image_tag_final.txt
for d in evm-fold evm-enrich; do kubectl -n ft-1 set image deploy/$d $d=ghcr.io/trenchersai/solana-terminal/evm-indexer:$T >/dev/null; done; kubectl -n ft-1 set image deploy/evm-api '*'=ghcr.io/trenchersai/solana-terminal/evm-api:$T >/dev/null
for d in evm-fold evm-enrich evm-api; do kubectl -n ft-1 rollout status deploy/$d --timeout=300s | tail -1; done; sleep 60
for t in token_state token_board; do echo "ALTER TABLE robinhood.$t UPDATE liquidity_quote_raw = 0, liquidity_token_raw = 0 WHERE liquidity_known = 0 AND (liquidity_quote_raw > 0 OR liquidity_token_raw > 0) SETTINGS mutations_sync = 2" | q; done
echo "== ClickHouse back to the small node"
kubectl cordon $(kubectl get nodes -o name | grep -E "ft1evm32|ft1evmxl" | sed 's#node/##') >/dev/null
kubectl -n ft-1 get cm clickhouse-evm-config -o json | python3 -I -c "
import sys,json,re
d=json.load(sys.stdin); l=d['data']['limits.xml']; u=d['data']['users-limits.xml']
l=re.sub(r'<max_server_memory_usage>\d+<','<max_server_memory_usage>6000000000<',l); l=re.sub(r'<background_pool_size>\d+<','<background_pool_size>4<',l); l=re.sub(r'<merges_mutations_memory_usage_soft_limit>\d+<','<merges_mutations_memory_usage_soft_limit>2400000000<',l); l=re.sub(r'<mark_cache_size>\d+<','<mark_cache_size>536870912<',l)
u=re.sub(r'<max_memory_usage>\d+<','<max_memory_usage>2000000000<',u); u=re.sub(r'<max_memory_usage_for_user>\d+<','<max_memory_usage_for_user>4000000000<',u); u=re.sub(r'<max_threads>\d+<','<max_threads>4<',u)
d['data']['limits.xml']=l; d['data']['users-limits.xml']=u
for k in ('resourceVersion','uid','creationTimestamp','managedFields'): d['metadata'].pop(k,None)
d['metadata'].get('annotations',{}).pop('kubectl.kubernetes.io/last-applied-configuration',None)
json.dump(d,sys.stdout)" | kubectl apply -f - >/dev/null
kubectl -n ft-1 patch sts clickhouse-evm --type json -p '[{"op":"replace","path":"/spec/template/spec/containers/0/resources","value":{"requests":{"cpu":"1500m","memory":"6Gi"},"limits":{"cpu":"3","memory":"8Gi"}}}]' >/dev/null
kubectl -n ft-1 rollout status sts/clickhouse-evm --timeout=900s | tail -1; echo "clickhouse on: $(kubectl -n ft-1 get pod clickhouse-evm-0 -o jsonpath='{.spec.nodeName}')"
for d in evm-fold evm-enrich evm-api; do kubectl -n ft-1 rollout restart deploy/$d >/dev/null; kubectl -n ft-1 rollout status deploy/$d --timeout=300s | tail -1; done
kubectl -n ft-1 patch resourcequota tenant-budget --type merge -p '{"spec":{"hard":{"limits.cpu":"20","limits.memory":"42Gi","requests.cpu":"6750m","requests.memory":"26112Mi"}}}' >/dev/null
for np in ft1evm32 ft1evmxl; do az aks nodepool delete -g trenchers-testing --cluster-name staging -n $np --no-wait 2>&1 | grep -v WARNING | head -1; done; echo "big pools delete requested"
sleep 120; echo "fold commits last minute: $(kubectl -n ft-1 logs deploy/evm-fold --since=60s 2>&1 | grep -c 'window committed')"
echo "== reconcile (sample 500) on the small node"; cd /tmp/claude-1000/-home-anand-TrenchersAI/cbefb5cb-e6bc-47dd-b784-366c9913b909/scratchpad/hoodv3-final; HOOD_DB=robinhood timeout 3000 bash scripts/hood/reconcile.sh ft-1 --sample 500 > $N/reconcile_final_sample.txt 2>&1; tail -16 $N/reconcile_final_sample.txt
echo DONE
