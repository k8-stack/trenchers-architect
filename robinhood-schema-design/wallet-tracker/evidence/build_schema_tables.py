"""Builds evidence/schema_tables_fragment.md: one section per wallet_tracker table, merging
production measurements (sizes, parts, inserts, reads, per-column usage) with the column meanings
traced from the code (evidence/column-meaning-code-trace.md)."""
import csv,re
from collections import defaultdict
csv.field_size_limit(10**9)
E='evidence/'
def rd(f,base=E): return list(csv.DictReader(open(base+f),delimiter='\t'))
cols=[c for c in rd('columns.tsv','../evidence/phase1/') if c['database']=='wallet_tracker']
bycol=defaultdict(list)
for c in cols: bycol[c['table']].append(c)
tables={t['tbl']:t for t in rd('wt_tables_now.tsv')}
ins={t['tbl'].split('.')[1]:t for t in rd('wt_inserts_6d.tsv')}
use={u['col']:u for u in rd('wt_column_usage_6d.tsv')}
stm=rd('wt_statements_6d.tsv')
reads=defaultdict(lambda:[0,0.0,set()])
for s in stm:
    for t in s['tbls'].split(','):
        if t.startswith('wallet_tracker.'):
            r=reads[t.split('.')[1]]; r[0]+=float(s['calls_d']); r[1]+=float(s['gb_d']); r[2].add(s['stmt'][3:])
# parse the meaning file
txt=open(E+'column-meaning-code-trace.md').read().split('\n')
mean=defaultdict(dict); grain={}; cur=None; intable=False
for i,l in enumerate(txt):
    m=re.match(r'^## \d+\. (wallet_tracker|wt)\.(\w+)',l)
    if m: cur=(m.group(1),m.group(2)); intable=False; continue
    if l.startswith('## '): cur=None
    if cur and cur[0]=='wallet_tracker':
        if cur[1] not in grain and l.startswith('- One row'): grain[cur[1]]=re.sub(r'\s*\(`[^`]*`\)','',l[2:]).strip()
        if l.startswith('| column | type |'): intable=True; continue
        if intable:
            if l.startswith('|---'): continue
            if not l.startswith('|'): intable=False; continue
            cells=[c.strip() for c in l.strip().strip('|').split(' | ')]
            if len(cells)>=7:
                names=[n.strip('` ') for n in re.split(r',\s*', cells[0])]
                for n in names: mean[cur[1]][n]={'meaning':cells[2],'read':cells[4],'needed':cells[5],'dup':cells[6]}
def sz(b):
    b=int(b)
    for u,d in(('GiB',2**30),('MiB',2**20),('KiB',2**10)):
        if b>=d: return f"{b/d:.2f} {u}"
    return f"{b} B"
def clean(s): return re.sub(r'\s*\(?`[A-Z0-9/_.a-z]+:[0-9][0-9,\- ]*`\)?','',s).replace('|','\\|').strip()
order=['raw_tx','wallet_tx','legs','pos_state','wallet_bucket','wallet_card','pos_ckpt','wallet_card_pending','wallet_card_coverage','slot_log','gap_log','armed_log','watermarks','writer_epochs','quarantine','sol_usd_minute','copy_outbox','schema_log','legacy_fills']
out=[]; miss=0; tot=0
for t in order:
    T=tables[t]; rows=int(T['n_rows'] or 0); db=int(T['disk_bytes'] or 0); rb=int(T['raw_bytes'] or 0)
    out+=[f"### `wallet_tracker.{t}`",""]
    if t in grain: out+=[grain[t],""]
    i=ins.get(t); r=reads.get(t)
    out+=["| Property | Value |","|---|---|",f"| Engine | {T['engine']} |",f"| PARTITION BY | {'`'+T['partition_key']+'`' if T['partition_key'] else 'none'} |",f"| ORDER BY and PRIMARY KEY | `{T['sorting_key']}` |",
          f"| Index granularity | {T['gran']} |",f"| Merge cap on the table | {'16 GiB' if T['merge_cap'] else 'none (server default 150 GiB)'} |",f"| TTL | {'`'+T['ttl'].replace(chr(92),'')+'`' if T['ttl'] else 'none'} |",
          f"| Rows | {rows:,} |",f"| Size on disk | {sz(db)} (uncompressed {sz(rb)}, ratio {rb/max(db,1):.1f}) |",
          f"| Active parts / partitions | {T['n_parts'] or 0} / {T['n_partitions'] or 0} |",f"| Average part size / largest part | {T['avg_part_mb'] or 0} MB / {T['max_part_gb'] or 0} GB |",
          f"| Parts under 1,000 rows | {T['tiny'] or 0} |",
          f"| Writes per day | {int(float(i['inserts_d'])):,} inserts, {int(float(i['rows_d'])):,} rows, {i['rows_per_insert']} rows per insert, {i['avg_ms']} ms average |" if i else "| Writes per day | none in the 6 days |",
          f"| Reads per day | {int(r[0]):,} queries, {r[1]:,.1f} GB, by {len(r[2])} statements: {', '.join(sorted(r[2])[:8])}{' ...' if len(r[2])>8 else ''} |" if r else "| Reads per day | none in the 6 days |",
          f"| Skip indexes, projections, materialized views, sampling key | none |",""]
    ctot=sum(int(c['data_compressed_bytes']) for c in bycol[t]) or 1
    out+=["| Column | Type | Meaning (from the code) | Stored size | Share | Bytes per row | Ratio | Codec | Selected by queries per day | Needed? | Also stored in |","|---|---|---|---:|---:|---:|---:|---|---:|---|---|"]
    for c in bycol[t]:
        tot+=1
        m=mean[t].get(c['name'])
        if not m: miss+=1
        cb=int(c['data_compressed_bytes']); ub=int(c['data_uncompressed_bytes'])
        u=use.get(f"wallet_tracker.{t}.{c['name']}")
        codec=c['compression_codec'][6:-1] if c['compression_codec'].startswith('CODEC(') else 'default (LZ4)'
        ty=c['type'].replace("\\'","'").replace('|','\\|'); null='Nullable' in ty
        out.append(f"| `{c['name']}` | `{ty}` | {clean(m['meaning']) if m else ('same meaning as the column of that name in the older `wt.fills` table; this table has 0 rows' if t=='legacy_fills' else 'not traced')} | {sz(cb)} | {100*cb/ctot:.1f}% | {cb/max(rows,1):.1f} | {ub/max(cb,1):.1f} | {codec} | {int(float(u['selects_per_day'])):,} | {clean(m['needed']) if m else ''} | {clean(m['dup']) if m else ''} |" if u else
                   f"| `{c['name']}` | `{ty}` | {clean(m['meaning']) if m else ('same meaning as the column of that name in the older `wt.fills` table; this table has 0 rows' if t=='legacy_fills' else 'not traced')} | {sz(cb)} | {100*cb/ctot:.1f}% | {cb/max(rows,1):.1f} | {ub/max(cb,1):.1f} | {codec} | 0 | {clean(m['needed']) if m else ''} | {clean(m['dup']) if m else ''} |")
    out.append("")
open(E+'schema_tables_fragment.md','w').write('\n'.join(out))
print('columns',tot,'without a traced meaning',miss, 'lines',len(out))
