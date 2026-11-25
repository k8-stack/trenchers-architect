#!/bin/bash
# Snapshot evm-fold live metrics every 10 minutes for 6 hours.
export KUBECONFIG=$HOME/.kube/hood-testing; E=$(dirname "$0")
for i in $(seq 0 36); do
  t=$(date -u +%Y%m%dT%H%M%S)
  P=$(kubectl -n ft-1 get pod -l app=evm-fold -o jsonpath='{.items[0].metadata.name}')
  kubectl -n ft-1 exec $P -c evm-fold -- sh -c 'curl -s localhost:8792/metrics' > $E/m-$t.prom 2>/dev/null
  echo "$t pod=$P restarts=$(kubectl -n ft-1 get pod $P -o jsonpath='{.status.containerStatuses[0].restartCount}') pub=$(grep '^evm_live_frames_published_total' $E/m-$t.prom | awk '{print $2}') drop=$(grep '^evm_live_frames_dropped_total' $E/m-$t.prom | awk '{print $2}') reconn=$(grep '^evm_live_socket_reconnects_total' $E/m-$t.prom | awk '{print $2}')" >> $E/summary.log
  [ $i -lt 36 ] && sleep 600
done
echo DONE >> $E/summary.log
