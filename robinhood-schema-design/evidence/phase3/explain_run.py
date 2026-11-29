"""Runs EXPLAIN indexes=1 on the heaviest production statement of selected families (read-only, EXPLAIN does not read table data)."""
import csv,subprocess,re,sys
csv.field_size_limit(10**9)
def unesc(s): return s.replace("\\'","'").replace("\\\\","\\").replace("\\n"," ").replace("\\t"," ")
def explain(sql):
    sql=re.sub(r'\s+FORMAT\s+\w+\s*$','',sql.strip()); sql=re.sub(r'\s+SETTINGS\s+[^()]*$','',sql)  # read-only session cannot carry SETTINGS
    p=subprocess.run(['kubectl','--context','franktrench-production-admin','-n','trenchers','exec','-i','clickhouse-0','-c','clickhouse','--','clickhouse-client','--readonly','1','--max_execution_time','60'],input='EXPLAIN indexes = 1 '+sql,capture_output=True,text=True)
    if p.returncode: return [('ERROR',p.stderr.strip()[:200])]
    out=[];tbl=None;stage=None
    for l in p.stdout.splitlines():
        t=l.strip()
        m=re.match(r'ReadFromMergeTree \((.*)\)',t)
        if m: tbl=m.group(1)
        if t in('MinMax','Partition','PrimaryKey','Skip'): stage=t
        if t.startswith('Name:'): stage='Skip '+t[5:].strip()
        if t.startswith('Parts:'): parts=t[6:].strip()
        if t.startswith('Granules:'): out.append((tbl,stage,parts,t[9:].strip()))
    return out
want=sys.argv[1].split(',')
src=sys.argv[2]; key='fam' if 'pulse' in src else 'log_comment'
seen=set(); rows=[]
for x in csv.DictReader(open(src),delimiter='\t'):
    f=x[key]
    if f in want and f not in seen:
        seen.add(f)
        for r in explain(unesc(x['q'])): rows.append((f,)+r)
w=csv.writer(sys.stdout,delimiter='\t'); w.writerow(['family','table','index_stage','parts','granules']); w.writerows(rows)
