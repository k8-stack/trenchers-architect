#!/bin/bash
set -o pipefail
export KUBECONFIG=$HOME/.kube/hood-testing; N=/home/anand/TrenchersAI/architect/robinhood-schema-design/evidence/rebuild-final-2026-11-28
q(){ kubectl -n ft-1 exec -i clickhouse-evm-0 -- sh -c 'clickhouse-client --user "$CLICKHOUSE_USER" --password "$CLICKHOUSE_PASSWORD" --multiquery --max_execution_time=0' 2>&1; }
until [ -s /home/anand/TrenchersAI/architect/robinhood-schema-design/orchestration/image_ready.json ]; do sleep 60; done; cat /home/anand/TrenchersAI/architect/robinhood-schema-design/orchestration/image_ready.json
[ "$(python3 -c "import json;print(json.load(open('/home/anand/TrenchersAI/architect/robinhood-schema-design/orchestration/image_ready.json'))['conclusion'])")" = "success" ] || { echo IMAGE FAILED; exit 1; }
T=$(python3 -c "import json;print(json.load(open('/home/anand/TrenchersAI/architect/robinhood-schema-design/orchestration/image_ready.json'))['image_tag'])"); echo $T > $N/image_tag_w9.txt
echo "== deploy $T"; kubectl -n ft-1 set image deploy/evm-fold evm-fold=ghcr.io/trenchersai/solana-terminal/evm-indexer:$T >/dev/null; kubectl -n ft-1 set image deploy/evm-enrich evm-enrich=ghcr.io/trenchersai/solana-terminal/evm-indexer:$T >/dev/null; kubectl -n ft-1 set image deploy/evm-api '*'=ghcr.io/trenchersai/solana-terminal/evm-api:$T >/dev/null
for d in evm-fold evm-enrich evm-api; do kubectl -n ft-1 rollout status deploy/$d --timeout=300s | tail -1; done
sleep 60; echo "fold commits last minute: $(kubectl -n ft-1 logs deploy/evm-fold --since=60s 2>&1 | grep -c 'window committed')"; kubectl -n ft-1 logs deploy/evm-fold --since=120s 2>&1 | sed 's/\x1b\[[0-9;]*m//g' | grep -E "refus|ERROR" | head -3
echo "== one-time liquidity encoding (W9 rule) on existing rows"
for t in token_state token_board; do echo "ALTER TABLE robinhood.$t UPDATE liquidity_quote_raw = 0, liquidity_token_raw = 0 WHERE liquidity_known = 0 AND (liquidity_quote_raw > 0 OR liquidity_token_raw > 0) SETTINGS mutations_sync = 2" | q; done
echo "SELECT 'unknown but nonzero now', countIf(liquidity_known=0 AND (liquidity_quote_raw>0 OR liquidity_token_raw>0)) FROM robinhood.token_state FINAL" | q
echo "== reconcile (full)"; cd /tmp/claude-1000/-home-anand-TrenchersAI/cbefb5cb-e6bc-47dd-b784-366c9913b909/scratchpad/hoodv3-final; git -C /home/anand/TrenchersAI/st-wt-hood-integ fetch -q origin feat/hood-v3; git -C /home/anand/TrenchersAI/st-wt-hood-integ archive origin/feat/hood-v3 scripts/hood | tar -x -C /tmp/claude-1000/-home-anand-TrenchersAI/cbefb5cb-e6bc-47dd-b784-366c9913b909/scratchpad/hoodv3-final; HOOD_DB=robinhood timeout 4000 bash scripts/hood/reconcile.sh ft-1 --full > $N/reconcile_full_2.txt 2>&1; tail -16 $N/reconcile_full_2.txt
echo DONE
