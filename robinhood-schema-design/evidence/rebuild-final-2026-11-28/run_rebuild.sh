#!/bin/bash
set -o pipefail
# Full rebuild of robinhood from robinhood_raw (v1 + v1-tail), 32 vCPU ClickHouse. Resumable.
export KUBECONFIG=$HOME/.kube/hood-testing HOOD_DB=robinhood HOOD_ARCHIVES="v1 v1-tail v1-tail2 ch:robinhood_raw" HOOD_RAW_SOURCE=clickhouse HOOD_RAW_DB=robinhood_raw
export HOOD_NS=ft-1 HOOD_BF_UNTIL=$(cat /home/anand/TrenchersAI/architect/robinhood-schema-design/evidence/rebuild-final-2026-11-28/until.txt)
export HOOD_IMAGE_SHA=88b9aac3901824533111b9784812f820685b441c HOOD_BF_BALANCE_PAR=8 HOOD_BF_THREADS=8 HOOD_BF_SPILL=16000000000
cd /tmp/claude-1000/-home-anand-TrenchersAI/cbefb5cb-e6bc-47dd-b784-366c9913b909/scratchpad/hoodv3-final; R='s/sig=[A-Za-z0-9%]*/sig=***/g'
step(){ echo "== $1 $(date -u +%T)" >> /home/anand/TrenchersAI/architect/robinhood-schema-design/evidence/rebuild-final-2026-11-28/timeline.txt; }
FL=$(bash scripts/hood/archive_folders.sh) || { step "FOLDER LIST FAILED"; exit 1; }
NF=$(echo "$FL" | wc -l); END=$(echo "$FL" | tail -1 | cut -f2)
step "folders $NF, archive end $END"
step "start: balances, registry, prices, trades (12 workers)"
scripts/hood/backfill_parallel.sh ft-1 20 2>&1 | sed "$R" > /home/anand/TrenchersAI/architect/robinhood-schema-design/evidence/rebuild-final-2026-11-28/parallel.log || { step "PARALLEL FAILED"; exit 1; }
q0(){ kubectl -n ft-1 exec -i clickhouse-evm-0 -- sh -c 'clickhouse-client --user "$CLICKHOUSE_USER" --password "$CLICKHOUSE_PASSWORD" --multiquery' 2>&1; }
nb=$(echo "SELECT count() FROM robinhood.checkpoints WHERE lane='bf_balances' FORMAT TSV" | q0); nt=$(echo "SELECT count() FROM robinhood.trades FORMAT TSV" | q0)
step "check: balance folders $nb of $NF, trades $nt"
[ "$nb" = "$NF" ] && [ "$nt" -gt 400000000 ] || { step "CHECK FAILED after parallel"; exit 1; }
grep -q "verified" /home/anand/TrenchersAI/architect/robinhood-schema-design/evidence/rebuild-final-2026-11-28/parallel.log || { step "PARALLEL NOT VERIFIED"; exit 1; }
step "state inputs (8 at a time)"
FOLDERS=$(bash scripts/hood/archive_folders.sh | awk '{print $1}')
echo "$FOLDERS" | xargs -P 8 -I{} sh -c 'scripts/hood/backfill_state_inputs.sh ft-1 {} 2>&1 | grep -E "^OK|FAIL|rror|xception|skipping" | sed "s/sig=[A-Za-z0-9%]*/sig=***/g" | cut -c1-200' > /home/anand/TrenchersAI/architect/robinhood-schema-design/evidence/rebuild-final-2026-11-28/state_inputs.log 2>&1
grep -qiE "fail|rror|xception" /home/anand/TrenchersAI/architect/robinhood-schema-design/evidence/rebuild-final-2026-11-28/state_inputs.log && { step "STATE INPUTS FAILED"; exit 1; }
step "token state (16 shards)"
N=16; names=""; for k in $(seq 0 $((N-1))); do n="bf-state-$k-$(date +%s)"; names="$names $n"; sed -e 's/__NS__/ft-1/g' -e "s/__SHA__/$HOOD_IMAGE_SHA/g" -e "s/__NAME__/$n/g" -e 's/__MODE__/build_state/g' -e 's/__FROM__/0/g' -e 's/__UNTIL__/$END/g' -e 's/__DB__/robinhood/g' -e "s/__ARCHIVES__/v1 v1-tail v1-tail2 ch:robinhood_raw/g" -e "s/__RAW_SOURCE__/clickhouse/g" -e "s/__RAW_DB__/robinhood_raw/g" -e "s#__SHARD__#$k/$N#g" k8s/testing/evm/evm-fold-backfill-job.yaml | kubectl apply -f - >/dev/null; done
fail=0; for n in $names; do until [ "$(kubectl -n ft-1 get job $n -o jsonpath='{.status.succeeded}' 2>/dev/null)" = "1" ] || [ -n "$(kubectl -n ft-1 get job $n -o jsonpath='{.status.failed}' 2>/dev/null)" ]; do sleep 20; done; s=$(kubectl -n ft-1 get job $n -o jsonpath='{.status.succeeded}'); [ "$s" = "1" ] || fail=1; echo "$n ok=$s | $(kubectl -n ft-1 logs job/$n --tail=1 2>&1 | sed 's/\x1b\[[0-9;]*m//g' | cut -c1-200)"; done > /home/anand/TrenchersAI/architect/robinhood-schema-design/evidence/rebuild-final-2026-11-28/phaseC.log
[ $fail = 0 ] || { step "PHASE C FAILED"; exit 1; }
step "hand-over checkpoint"
scripts/hood/backfill_finish.sh ft-1 2>&1 | sed "$R" > /home/anand/TrenchersAI/architect/robinhood-schema-design/evidence/rebuild-final-2026-11-28/finish.log
step "merge closed months"
q(){ kubectl -n ft-1 exec -i clickhouse-evm-0 -- sh -c 'clickhouse-client --user "$CLICKHOUSE_USER" --password "$CLICKHOUSE_PASSWORD" --multiquery --max_execution_time=0' 2>&1; }
for t in trades candles_1m; do for p in $(echo "SELECT DISTINCT partition FROM system.parts WHERE database='robinhood' AND table='$t' AND active AND partition < '202611' ORDER BY partition FORMAT TSV" | q); do echo "OPTIMIZE TABLE robinhood.$t PARTITION $p FINAL" | q | tail -1; done & done; wait
step "DONE"
