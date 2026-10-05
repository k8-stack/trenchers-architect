import glob,collections,datetime,hashlib
rows=[]
for f in sorted(glob.glob('hours/*.tsv')):
    for l in open(f):
        p=l.rstrip('\n').split('\t')
        if len(p)!=10: continue
        rows.append((int(p[0])/1000,p[1],p[2],p[3],int(p[4]),int(p[5]),p[9].split(',')))
def hr(t): return datetime.datetime.fromtimestamp(t,datetime.UTC).strftime('%d-%H')
# wt_token_identity
w=[r for r in rows if 'wt_token_identity' in r[2]]
w.sort()
print('wt_token_identity calls',len(w),'errors',[(hr(r[0]),r[4],len(r[6])) for r in w if r[3]!='QueryFinish'])
print(' per hour:',sorted(collections.Counter(hr(r[0]) for r in w).items()))
scans=[];cur=[]
for r in w:
    if cur and r[0]-cur[-1][0]>3: scans.append(cur);cur=[]
    cur.append(r)
if cur: scans.append(cur)
sz=[sum(len(r[6]) for r in s) for s in scans]
print(' scans (calls within 3s grouped):',len(scans),'mints/scan p50',sorted(sz)[len(sz)//2],'max',max(sz),'scans>1000 mints',sum(1 for x in sz if x>1000))
sig=collections.Counter(hashlib.md5(','.join(sorted(m for r in s for m in r[6])).encode()).hexdigest() for s in scans)
print(' distinct mint-sets:',len(sig),'top repeats:',sig.most_common(5))
big=sorted(scans,key=lambda s:-sum(len(r[6]) for r in s))[:8]
print(' biggest scans:',[(hr(s[0][0]),len(s),sum(len(r[6]) for r in s)) for s in big])
found=sum(r[5] for r in w); asked=sum(len(r[6]) for r in w); print(f' mint asks={asked} rows returned={found} ({100*found/asked:.1f}% found)')
# api_identity
a=[r for r in rows if 'api_identity' in r[2]]
print('\napi_identity calls',len(a),'per hour:',sorted(collections.Counter(hr(r[0]) for r in a).items()))
asked=sum(len(r[6]) for r in a); found=sum(r[5] for r in a)
print(f' mint asks={asked} rows returned={found} ({100*found/asked:.1f}% found)  -> negative mint-asks={asked-found}')
per=collections.Counter(m for r in a for m in r[6])
print(' distinct mints',len(per),' asks on mints asked>=24 times:',sum(c for c in per.values() if c>=24),'mints:',sum(1 for c in per.values() if c>=24))
print(' top 12:',per.most_common(12))
# identity_lookup (indexer)
for name,hs in [('identity rung1 wt.token_identity',('9421138780635998006','1304163293069688974')),('identity rung2 pulse.creates',('13972497452371788556','12535925981454212358'))]:
    x=[r for r in rows if r[1] in hs]
    asked=sum(len(r[6]) for r in x); found=sum(r[5] for r in x)
    per=collections.Counter(m for r in x for m in r[6])
    print(f"\n{name}: calls={len(x)} mint asks={asked} rows returned={found} ({100*found/asked:.1f}%) distinct mints={len(per)} asks/mint={asked/len(per):.2f}")
    print(' per hour:',sorted(collections.Counter(hr(r[0]) for r in x).items()))
