#!/bin/bash
# usage: pq.sh '<promql>' [eval-time RFC3339]  -> prints query + compact result (prod Prometheus via port-forward 19111)
q="$1"; t="${2:-}"
echo "### PromQL (run $(date -u +%FT%TZ)${t:+, eval at $t}): $q"
curl -s --get localhost:19111/api/v1/query --data-urlencode "query=$q" ${t:+--data-urlencode "time=$t"} | python3 -c "
import json,sys
d=json.load(sys.stdin)
if d.get('status')!='success': print(d); sys.exit()
r=d['data']['result']
rows=[]
for x in r:
    m=x['metric']
    for k in ['__name__','instance','pod','job','endpoint','service','container','namespace','prometheus']: m.pop(k,None)
    rows.append((float(x['value'][1]),m))
rows.sort(key=lambda t:-t[0])
for v,m in rows: print(f'{v:16.2f}  {m}')
if not rows: print('(empty)')
"
echo
