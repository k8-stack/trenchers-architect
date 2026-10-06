#!/bin/bash
echo "-- PromQL @ $(date -u +%FT%TZ): $1"
curl -s --get localhost:19141/api/v1/query --data-urlencode "query=$1" | python3 -c "
import json,sys
d=json.load(sys.stdin)
if d.get('status')!='success': print(d); sys.exit()
for r in d['data']['result']:
  m={k:v for k,v in r['metric'].items() if k not in ('instance','job','service','endpoint','container','namespace','pod','prometheus','id','image','name')}
  print('  ',m, r['value'][1])
if not d['data']['result']: print('   (empty)')
"
echo
