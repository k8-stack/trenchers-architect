import csv, sys, json, collections
# usage: compare.py <ref.tsv> <stored.tsv> <grad.tsv> <buys.tsv> <blocks_span.tsv> [blocks_extra.tsv ...]
DBC={'meteora_dbc','bags','moonshot','jupiter_studio','daos_fun','soar','believe','printr'}
ref=[l.rstrip('\n').split('\t') for l in open(sys.argv[1])]
def arr(s):
    s=s.strip()
    if s in ('[]',''): return set()
    return set(x.strip().strip("'") for x in s[1:-1].split(',')) - {''}
st={r['mint']:r for r in csv.DictReader(open(sys.argv[2]),delimiter='\t')}
grad={r['mint']:int(r['grad_slot']) for r in csv.DictReader(open(sys.argv[3]),delimiter='\t')}
buys=collections.defaultdict(list)
for r in csv.DictReader(open(sys.argv[4]),delimiter='\t'): buys[r['mint']].append((int(r['slot']),r['trader'],r['venue'],int(r['src'])))
blocks=collections.defaultdict(list)
for f in sys.argv[5:]:
    for r in csv.DictReader(open(f),delimiter='\t'):
        blocks[r['mint']].append((int(r['slot']),int(r['txs_all']),int(r['txs_v']),arr(r['b_all']),arr(r['b_v']),int(r['n_unpriced'])))
out=[]
for m,s,c,v,bt in ref:
    s=int(s); dbc=v in DBC; g=grad.get(m); cap=s+27000
    e = g if (g is not None and s<=g<=cap) else cap
    row=st.get(m)
    if row is None: out.append(dict(mint=m,missing=True)); continue
    S_st=arr(row['snipers']); B_st=arr(row['bundlers'])
    sn_d40={t for (sl,t,vv,src) in buys[m] if src==0 and s<=sl<=s+2 and t!=c and t}
    sn_34c={t for (sl,t,vv,src) in buys[m] if s<=sl<=s+2 and t!=c and t and (not dbc or vv==v)}
    def bl(lo,hi):
        mem=set(); nb=0; nunp=0
        for (sl,ta,tv,ba,bv,nu) in blocks[m]:
            if not (lo<=sl<=hi): continue
            if dbc:
                if tv>=4 and bv: mem|=bv; nb+=1; nunp+=(nu>0)
            else:
                if ta>=4 and ba: mem|=ba; nb+=1; nunp+=(nu>0)
        return mem,nb,nunp
    B_span,nb_span,nunp_span=bl(s,e)
    if dbc: B_span|={t for (sl,t,vv,src) in buys[m] if src==0 and sl==s and t!=c and t}
    B_after,nb_after,_=bl(e+1,10**12)       # after the era end, inside what was read
    def blv(lo,hi):
        mem=set(); nb=0
        for (sl,ta,tv,ba,bv,nu) in blocks[m]:
            if lo<=sl<=hi and tv>=4 and bv: mem|=bv; nb+=1
        return mem,nb
    B_after_v,nb_after_v=blv(e+1,10**12)    # fed-venue proxy: card venue only
    B_aftercap,nb_aftercap,_=bl(cap+1,10**12)
    # blocks after cap but before graduation (U7 strict): only when g > cap
    B_u7,nb_u7,_=bl(cap+1,g) if (g is not None and g>cap) else (set(),0,0)
    B_all=B_span|B_after
    out.append(dict(mint=m,venue=v,dbc=dbc,create_slot=s,grad=g,era_end=e,anchored=row['anchored'],sw=row['sniper_window'],upd=row['updated_at'],
        n_st_sn=len(S_st),n_d40_sn=len(sn_d40),sn_eq_d40=(S_st==sn_d40),sn_eq_34c=(S_st==sn_34c),
        sn_only_st=sorted(S_st-sn_d40),sn_only_der=sorted(sn_d40-S_st),sn_34c_extra=len(sn_34c-sn_d40),
        n_st_b=len(B_st),n_span_b=len(B_span),nb_span=nb_span,nb_span_with_unpriced=nunp_span,
        st_sup_span=B_st>=B_span,span_sup_st=B_span>=B_st,b_eq=(B_st==B_span),
        b_only_st=sorted(B_st-B_span),b_only_span=sorted(B_span-B_st),
        nb_after=nb_after,n_after_new=len(B_after-B_span),
        b_only_st_explained_after=len((B_st-B_span)&B_after),
        b_only_st_unexplained=sorted((B_st-B_span)-B_after),
        all_sup_st=B_all>=B_st, b_eq_all=(B_all==B_st), n_all_only_der=len(B_all-B_st),
        nb_after_v=nb_after_v, n_after_v_new=len(B_after_v-B_span), n_after_v_new_in_st=len((B_after_v-B_span)&B_st), n_after_v_new_not_st=len((B_after_v-B_span)-B_st),
        st_extra_expl_v=len((B_st-B_span)&B_after_v), live_eq=(B_st==(B_span|B_after_v)), live_sup_st=((B_span|B_after_v)>=B_st), st_sup_live=(B_st>=(B_span|B_after_v)),
        nb_aftercap=nb_aftercap, n_aftercap_new=len(B_aftercap-B_span), nb_u7=nb_u7, n_u7_new=len(B_u7-B_span)))
json.dump(out,open(sys.argv[1]+'.cmp.json','w'),indent=0)
o=[x for x in out if not x.get('missing')]
def cnt(f): return sum(1 for x in o if f(x))
print('mints',len(out),'missing stored',len(out)-len(o))
for grp,flt in [('ALL',lambda x:True),('non-DBC',lambda x:not x['dbc']),('DBC',lambda x:x['dbc'])]:
    oo=[x for x in o if flt(x)]
    if not oo: continue
    c=lambda f: sum(1 for x in oo if f(x))
    print(f"== {grp} n={len(oo)}")
    print(' snipers: equal(d40 rule)',c(lambda x:x['sn_eq_d40']),' equal(34c rule)',c(lambda x:x['sn_eq_34c']),
          ' members only stored',sum(len(x['sn_only_st']) for x in oo),' only derived',sum(len(x['sn_only_der']) for x in oo),
          ' stored sniper total',sum(x['n_st_sn'] for x in oo),' 34c-rule extra (dust buyers)',sum(x['sn_34c_extra'] for x in oo), 'mints with 34c extra', c(lambda x:x['sn_34c_extra']>0))
    print(' bundlers span: stored>=derived',c(lambda x:x['st_sup_span']),' derived>=stored',c(lambda x:x['span_sup_st']),' equal',c(lambda x:x['b_eq']),
          ' members only stored',sum(len(x['b_only_st']) for x in oo),' only derived',sum(len(x['b_only_span']) for x in oo),
          ' stored total',sum(x['n_st_b'] for x in oo),' derived total',sum(x['n_span_b'] for x in oo),' span blocks',sum(x['nb_span'] for x in oo), ' span blocks w/ unpriced rows',sum(x['nb_span_with_unpriced'] for x in oo))
    print(' stored extras explained by blocks after era end (read range)',sum(x['b_only_st_explained_after'] for x in oo),' unexplained',sum(len(x['b_only_st_unexplained']) for x in oo), 'mints w/ unexplained', c(lambda x:x['b_only_st_unexplained']))
    print(' with post-era blocks in read range: equal',c(lambda x:x['b_eq_all']),' all>=stored',c(lambda x:x['all_sup_st']),' members derived-not-stored',sum(x['n_all_only_der'] for x in oo))
    print(' FED-VENUE live proxy (span U card-venue blocks after era end): mints w/ such blocks',c(lambda x:x['nb_after_v']>0),' blocks',sum(x['nb_after_v'] for x in oo),
          ' new members',sum(x['n_after_v_new'] for x in oo),' of which in stored',sum(x['n_after_v_new_in_st'] for x in oo),' not in stored',sum(x['n_after_v_new_not_st'] for x in oo),
          ' | stored extras explained',sum(x['st_extra_expl_v'] for x in oo),' | stored==proxy',c(lambda x:x['live_eq']),' stored<=proxy',c(lambda x:x['live_sup_st']),' stored>=proxy',c(lambda x:x['st_sup_live']))
    print(' after cap: mints with blocks',c(lambda x:x['nb_aftercap']>0),' blocks',sum(x['nb_aftercap'] for x in oo),' new members',sum(x['n_aftercap_new'] for x in oo),
          ' | U7 strict (cap<slot<=grad): mints',c(lambda x:x['nb_u7']>0),' blocks',sum(x['nb_u7'] for x in oo),' new members',sum(x['n_u7_new'] for x in oo))
