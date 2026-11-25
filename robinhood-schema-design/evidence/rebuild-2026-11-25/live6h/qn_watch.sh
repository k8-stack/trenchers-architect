#!/bin/bash
# Every 30 min: one cheap QuickNode check (eth_blockNumber over WSS). When it answers, turn the live path back on and start the 6 h collector.
export KUBECONFIG=$HOME/.kube/hood-testing; E=$(dirname "$0")
while true; do
  U=$(kubectl -n ft-1 get secret evm-fold-secrets -o jsonpath='{.data.ST_EVM_FOLD_WSS_URL}' | base64 -d)
  r=$(U="$U" timeout 20 python3 -c "
import asyncio,json,os,websockets
async def m():
    async with websockets.connect(os.environ['U'],open_timeout=10) as w:
        await w.send(json.dumps({'jsonrpc':'2.0','id':1,'method':'eth_blockNumber','params':[]})); print(await w.recv())
asyncio.run(m())" 2>&1 | head -c 200 | sed -E 's#wss://[^ ]*#<url>#g'); unset U
  echo "$(date -u +%T) $r" >> $E/qn_watch.log
  if echo "$r" | grep -q '"result"'; then
    kubectl -n ft-1 set env deploy/evm-fold ST_EVM_FOLD_LIVE=1 ST_EVM_FOLD_WSS_URL- >> $E/qn_watch.log 2>&1
    echo "$(date -u +%T) QuickNode answers again; live path ON; collector started" >> $E/qn_watch.log
    exec $E/collect.sh
  fi
  sleep 1800
done
