import glob,collections,statistics,sys
rows=[]
for f in sorted(glob.glob('hours/*.tsv')):
    for l in open(f):
        p=l.rstrip('\n').split('\t')
        if len(p)!=10: continue
        rows.append((int(p[0]),p[1],p[2].split()[0][6:]+'/'+p[2].split()[1][5:],p[3],int(p[4]),int(p[5]),int(p[6]),int(p[7]),int(p[8]),p[9].split(',') if p[9] else []))
print('total',len(rows))
arms=collections.defaultdict(list)
for r in rows: arms[(r[2],r[1])].append(r)
def q(xs,p):
    xs=sorted(xs); return xs[min(len(xs)-1,int(p*len(xs)))]
for k in sorted(arms,key=lambda k:(k[0],-len(arms[k]))):
    a=arms[k]; n=len(a)
    nm=[len(r[9]) for r in a]
    err=sum(1 for r in a if r[3]!='QueryFinish'); ecs=collections.Counter(r[4] for r in a if r[4])
    zero=sum(1 for r in a if r[5]==0)
    print(f"\n== {k[0]} hash={k[1]} calls={n} GB={sum(r[7] for r in a)/1e9:.1f} rows/call={sum(r[6] for r in a)/n:.0f} res/call={sum(r[5] for r in a)/n:.2f} zero_res={zero} ({100*zero/n:.1f}%) err={err} {dict(ecs)} p50={q([r[8] for r in a],.5)} p95={q([r[8] for r in a],.95)} p99={q([r[8] for r in a],.99)} max={max(r[8] for r in a)}")
    print(f"   mints/call: min={min(nm)} p50={q(nm,.5)} p95={q(nm,.95)} max={max(nm)} total_mint_asks={sum(nm)}")
    per=collections.defaultdict(list)
    for r in a:
        for m in r[9]: per[m].append(r)
    cs=[len(v) for v in per.values()]
    if not cs: continue
    print(f"   distinct mints={len(per)} asks/mint mean={sum(cs)/len(cs):.1f} p50={q(cs,.5)} p90={q(cs,.9)} p99={q(cs,.99)} max={max(cs)} once={sum(1 for c in cs if c==1)}")
    b=collections.Counter()
    for c in cs:
        b['1' if c==1 else '2-5' if c<=5 else '6-20' if c<=20 else '21-48' if c<=48 else '49-144' if c<=144 else '145+']+=c
    print('   asks by repeat bucket:',dict(b))
    if max(nm)==1:
        az=[v for v in per.values() if all(r[5]==0 for r in v)]
        ch=[v for v in per.values() if len(set(r[5] for r in v))>1]
        print(f"   single-mint: mints always zero-rows={len(az)} calls on them={sum(len(v) for v in az)}; mints whose result_rows changed={len(ch)}")
        # gaps between consecutive asks of the same mint
        gaps=[]
        for v in per.values():
            ts=sorted(r[0] for r in v)
            gaps+= [(ts[i+1]-ts[i])/1000 for i in range(len(ts)-1)]
        if gaps:
            gb=collections.Counter()
            for g in gaps:
                gb['<1s' if g<1 else '1-30s' if g<30 else '30-90s' if g<90 else '90s-9m' if g<540 else '9-11m' if g<660 else '11-29m' if g<1740 else '29-31m' if g<1860 else '31m-2h' if g<7200 else '>2h']+=1
            print('   gap between repeat asks:',{k:f"{v} ({100*v/len(gaps):.0f}%)" for k,v in sorted(gb.items(),key=lambda x:-x[1])})
    top=sorted(per.items(),key=lambda x:-len(x[1]))[:5]
    print('   top mints:',[(m,len(v)) for m,v in top])
