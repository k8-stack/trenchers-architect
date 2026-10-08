import re,sys,collections
f=sys.argv[1]
kv=lambda l:dict(re.findall(r'(\w+)=("?[^ "]*"?)',l))
last_restore={}
out=collections.Counter(); bdiff=collections.Counter(); sdiff=collections.Counter()
settle_src=collections.Counter()
restored=0; settled_after=0
for l in open(f):
    d=kv(l); m=d.get('mint')
    if 'settled cohort restored' in l:
        restored+=1; last_restore[m]=d
    elif 'membership settled' in l:
        settle_src[(d.get('source'),d.get('anchored'))]+=1
        r=last_restore.pop(m,None)
        if r is None: continue
        settled_after+=1
        b0=int(r['bundlers']); b1=int(d['bundlers']); s0=int(r['snipers']); s1=int(d['snipers'])
        out[(d.get('source'), d.get('sniper_set'), 'legacy' if r.get('legacy')=='true' else 'v2')]+=1
        bdiff['scan>stored' if b1>b0 else ('scan==stored' if b1==b0 else 'scan<stored')]+=1
        sdiff['snipers same' if s1==s0 else 'snipers differ']+=1
print('restored lines',restored,'restored then settled (evidence applied)',settled_after,'restored with no settle line (scan settled empty or unanswered)',len(last_restore))
print('settle lines by (source,anchored):',dict(settle_src))
print('after-restore settle by (source,sniper_set,row):',dict(out))
print('bundler count scan vs stored:',dict(bdiff))
print('sniper count:',dict(sdiff))
