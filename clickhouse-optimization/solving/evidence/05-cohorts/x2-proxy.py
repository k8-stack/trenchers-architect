import json,csv,collections,sys
# usage: proxy.py <ref.tsv> <stored.tsv> <blocks files...>  live proxy = span U (post-era blocks if never graduated); DBC excluded from proxy (airdrop arm not reproduced)
ref=sys.argv[1]; o=json.load(open(ref+'.cmp.json'))
def arr(s):
    s=s.strip(); return set() if s in ('[]','') else set(x.strip().strip("'") for x in s[1:-1].split(','))-{''}
st={r['mint']:r for r in csv.DictReader(open(sys.argv[2]),delimiter='\t')}
bl=collections.defaultdict(list)
for f in sys.argv[3:]:
    for r in csv.DictReader(open(f),delimiter='\t'): bl[r['mint']].append((int(r['slot']),int(r['txs_all']),arr(r['b_all'])))
tot=collections.Counter()
for x in o:
    if x.get('missing') or x['dbc']: continue
    m=x['mint']; s=x['create_slot']; e=x['era_end']; B=arr(st[m]['bundlers'])
    span=set(); post=set(); npost=0
    for sl,ta,ba in bl[m]:
        if ta>=4 and ba:
            if s<=sl<=e: span|=ba
            elif sl>e and x['grad'] is None: post|=ba; npost+=1
    prox=span|post
    tot['mints']+=1
    tot['eq']+= prox==B; tot['prox_sup_st']+= prox>=B; tot['st_sup_prox']+= B>=prox
    tot['only_st']+=len(B-prox); tot['only_prox']+=len(prox-B); tot['post_blocks']+=npost; tot['post_new']+=len(post-span)
    tot['mints_post']+= npost>0
    tot['post_new_in_st']+=len((post-span)&B)
    if prox!=B: print('DIFF',m[:12],'grad',x['grad'],'stored',len(B),'proxy',len(prox),'only_st',len(B-prox),'only_proxy',len(prox-B),'post_blocks',npost,'upd',x['upd'])
print(dict(tot))
