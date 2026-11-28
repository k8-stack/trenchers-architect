#!/bin/bash
# T11m on the paid socket: snapshot evm-fold live metrics and data every 10 minutes for 6 hours.
export KUBECONFIG=$HOME/.kube/hood-testing; E=$(dirname "$0")
q(){ kubectl -n ft-1 exec -i clickhouse-evm-0 -- sh -c 'clickhouse-client --user "$CLICKHOUSE_USER" --password "$CLICKHOUSE_PASSWORD" --multiquery' 2>&1; }
for i in $(seq 0 36); do
  t=$(date -u +%Y%m%dT%H%M%S); P=$(kubectl -n ft-1 get pod -l app=evm-fold -o jsonpath='{.items[0].metadata.name}')
  kubectl -n ft-1 exec $P -c evm-fold -- curl -s localhost:8792/metrics > $E/m-$t.prom 2>/dev/null
  head=$(curl -s -X POST -H 'content-type: application/json' --data '{"jsonrpc":"2.0","id":1,"method":"eth_blockNumber","params":[]}' https://rpc.mainnet.chain.robinhood.com | python3 -c "import json,sys;print(int(json.load(sys.stdin)['result'],16))" 2>/dev/null)
  ck=$(echo "SELECT max(block_number) FROM robinhood.checkpoints WHERE lane='ingest' FORMAT TSV" | q)
  g(){ grep "^$1 " $E/m-$t.prom | awk '{print $2}'; }
  echo "$t pod=$P restarts=$(kubectl -n ft-1 get pod $P -o jsonpath='{.status.containerStatuses[0].restartCount}') behind=$((head-ck)) pub=$(g evm_live_frames_published_total) drop=$(g evm_live_frames_dropped_total) late=$(g evm_live_frames_late_total) reconn=$(g evm_live_socket_reconnects_total) gaps=$(g evm_live_gaps_total) taken_back=$(grep '^evm_live_frames_taken_back_total' $E/m-$t.prom | awk '{s+=$2} END{print s}') rss=$(g process_resident_memory_bytes) r429=$(g evm_rpc_http_429_total)" >> $E/summary.log
  [ $i -lt 36 ] && sleep 600
done; echo DONE >> $E/summary.log
