import re,sys,collections
kv=lambda l:dict(re.findall(r'(\w+)=("?[^ "]*"?)',l))
last={}; t=collections.Counter(); nrest=collections.Counter(); seen=collections.Counter()
for l in open(sys.argv[1]):
    d=kv(l); m=d.get('mint')
    if 'settled cohort restored' in l:
        seen[m]+=1; last[m]=(d,seen[m])
    elif 'membership settled' in l and m in last:
        r,k=last.pop(m); b0=int(r['bundlers']); b1=int(d['bundlers'])
        rel='scan>stored' if b1>b0 else ('scan==stored' if b1==b0 else 'scan<stored')
        t[(d.get('sniper_set').strip('"'), 'legacy' if r.get('legacy')=='true' else 'v2', 'restore#1' if k==1 else 'restore#2+', rel)]+=1
for m,(r,k) in last.items(): nrest['restore#1' if k==1 else 'restore#2+']+=1
for k in sorted(t): print(k, t[k])
print('restores with no settle line:',dict(nrest))
print('distinct restored mints',len(seen),'restores',sum(seen.values()))
