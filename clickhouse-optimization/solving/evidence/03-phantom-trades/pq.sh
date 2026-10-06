#!/bin/bash
# usage: pq.sh '<promql>' [outfile] -> prod Prometheus via port-forward 19151
q="$1"; out="${2:-/dev/stdout}"
{ echo "### PromQL (run $(date -u +%FT%TZ)): $q"
curl -s --get localhost:19151/api/v1/query --data-urlencode "query=$q" | python3 -c "
import json,sys
d=json.load(sys.stdin)
if d.get('status')!='success': print(d); sys.exit()
r=d['data']['result']
rows=[]
for x in r:
    m=x['metric']
    for k in ['instance','pod','job','endpoint','service','container','namespace','prometheus']: m.pop(k,None)
    rows.append((float(x['value'][1]),m))
rows.sort(key=lambda t:-t[0])
for v,m in rows: print(f'{v:16.2f}  {m}')
if not rows: print('(empty)')
"
echo; } | tee -a "$out"
