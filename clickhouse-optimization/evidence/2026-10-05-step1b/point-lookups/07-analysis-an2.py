import glob,collections
g={}
for l in open('grads.tsv'):
    p=l.rstrip('\n').split('\t')
    if len(p)==5: g[p[0]]=(int(p[1]),int(p[2]),int(p[3]))
print('graduation mints',len(g))
arms=collections.defaultdict(list)
for f in sorted(glob.glob('hours/*.tsv')):
    for l in open(f):
        p=l.rstrip('\n').split('\t')
        if len(p)!=10 or 'graduations_lookup' not in p[2]: continue
        arms[p[1]].append((int(p[0])/1000,p[9]))
for h,a in arms.items():
    per=collections.defaultdict(list)
    for t,m in a: per[m].append(t)
    hit=miss=before=0; hm=mm=0; hits_calls=collections.Counter()
    age=collections.Counter()
    for m,ts in per.items():
        if m in g:
            hm+=1
            for t in ts:
                if t < g[m][2]: before+=1
                else:
                    hit+=1
                    d=t-g[m][1]
                    age['<10m' if d<600 else '10m-1h' if d<3600 else '1-24h' if d<86400 else '1-7d' if d<604800 else '>7d']+=1
        else: mm+=1; miss+=len(ts)
    n=len(a)
    hitm=[len(ts) for m,ts in per.items() if m in g]
    print(f"\nhash {h}: calls={n} mints={len(per)}")
    print(f"  mints with a graduation row (as of export)={hm} calls={sum(hitm)} of which asked BEFORE the row was ingested={before}, answered with a row={hit} ({100*hit/n:.1f}%)")
    print(f"  mints with NO graduation row={mm} calls={miss} ({100*miss/n:.1f}%)  -> negative total incl. asked-before={miss+before} ({100*(miss+before)/n:.1f}%)")
    print(f"  age of graduation at time of a positive answer: {dict(age)}")
    hc=collections.Counter('1' if c==1 else '2-5' if c<=5 else '6+' for c in hitm)
    print(f"  repeat on mints that HAVE a row: {dict(hc)} max={max(hitm) if hitm else 0}")
