import csv,sys,collections
S=sys.argv[1]
days=['20260930','20261001','20261002','20261003','20261004','20261005']
prev={}  # h -> (f_last, f_max_running, sc_last, t_last, tx_last)
print("cross-day continuity: for each mint seen on day D and on an earlier day, compare first trade-frame value of D with last value / running max of earlier days")
for d in days:
    rows=list(csv.reader(open(f"{S}/day_{d}.tsv"),delimiter='\t'))
    st=collections.Counter(); sol=0.0
    for r in rows:
        h=r[0]; f_first=float(r[1]); sc_first=r[2]; mw=r[3]; ph=r[4]; f_last=float(r[6]); f_max=float(r[9]); tx_first=int(r[11])
        cls=('launch' if ph!='migrated' else ('migr-wit' if mw=='1' else 'migr-notwit'))+' sc='+sc_first
        st[('seen',cls)]+=1
        if h in prev:
            pl,pm,psc,pt,ptx=prev[h]
            st[('returning',cls)]+=1
            if f_first < pl*(1-1e-9):
                st[('drop_vs_prev_last',cls)]+=1; sol+=pl-f_first
                for fl in (1,5,20):
                    if pl>=fl and f_first<fl: st[(f'flip{fl}',cls)]+=1
                if psc=='1' and sc_first=='1': st[('drop_sc1_to_sc1',cls)]+=1
                if psc=='1' and sc_first=='0': st[('drop_sc1_to_sc0',cls)]+=1
            if psc=='1' and sc_first=='0': st[('sc_1_to_0',cls)]+=1
            if tx_first < ptx: st[('txcount_went_down',cls)]+=1
            pm=max(pm,f_max)
        else: pm=f_max
        prev[h]=(f_last,pm,r[7],r[8],int(r[12]))
    print(f"\n== day {d}: mints with trade frames {len(rows)}; SOL understated at cross-day drops {sol:.1f}")
    for k in sorted(st): print("  ",k[0].ljust(22),k[1].ljust(22),st[k])
