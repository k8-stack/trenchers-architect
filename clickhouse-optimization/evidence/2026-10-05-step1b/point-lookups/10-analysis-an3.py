import glob,collections,bisect
A={'4606877484984550836':'genesis','10408035028725610466':'create_anchor','14087932174195370166':'creates_floor','18301733352434587862':'grad_time','13957654366702969828':'grad_slot','6412803169857033964':'card1','12720331212694678937':'cardN'}
ev=collections.defaultdict(lambda: collections.defaultdict(list)) # arm -> mint -> [t]
res={}
for f in sorted(glob.glob('hours/*.tsv')):
    for l in open(f):
        p=l.rstrip('\n').split('\t')
        if len(p)!=10 or p[1] not in A: continue
        a=A[p[1]]
        for m in p[9].split(','):
            ev[a][m].append((int(p[0])/1000, int(p[5])))
for a in ev:
    for m in ev[a]: ev[a][m].sort()
def paired(a,b,lo,hi):
    """count calls of arm a that have a call of arm b for same mint with dt=tb-ta in [lo,hi]"""
    n=tot=0
    for m,ts in ev[a].items():
        tb=[t for t,_ in ev[b].get(m,[])]
        for t,_ in ts:
            tot+=1
            i=bisect.bisect_left(tb,t+lo)
            if i<len(tb) and tb[i]<=t+hi: n+=1
    return n,tot
for a,b,lo,hi in [('genesis','grad_time',-5,0.001),('grad_time','genesis',0,5),('create_anchor','grad_slot',0,60),('grad_slot','create_anchor',-60,0.001),('genesis','card1',-31,0.001),('genesis','cardN',-31,0.001),('grad_time','card1',-31,0.001),('create_anchor','genesis',-5,5),('create_anchor','card1',-5,5),('grad_slot','grad_time',-5,5),('creates_floor','create_anchor',-5,5)]:
    n,t=paired(a,b,lo,hi); print(f"{a} calls with a {b} call for the same mint within [{lo},{hi}]s: {n}/{t} ({100*n/t:.1f}%)")
# genesis: positive vs negative split by pairing with grad_time
pos=neg=pp=npn=0
for m,ts in ev['genesis'].items():
    tb=[t for t,_ in ev['grad_time'].get(m,[])]
    for t,r in ts:
        i=bisect.bisect_left(tb,t-5); pr= i<len(tb) and tb[i]<=t
        if r: pos+=1; pp+=pr
        else: neg+=1; npn+=pr
print(f"genesis positive calls={pos} of which right after grad_time={pp}; negative calls={neg} of which right after grad_time={npn}")
# overlap of mint sets
for a,b in [('genesis','grad_time'),('create_anchor','grad_slot'),('card1','genesis'),('card1','create_anchor')]:
    sa,sb=set(ev[a]),set(ev[b]); print(f"mints {a}={len(sa)} {b}={len(sb)} both={len(sa&sb)}")
# create_anchor found vs not; and when found, how old the lookup is relative to... (unknown without creates export)
ca=ev['create_anchor']; f1=sum(1 for m,ts in ca.items() if any(r for _,r in ts)); print('create_anchor mints found',f1,'never',len(ca)-f1)
