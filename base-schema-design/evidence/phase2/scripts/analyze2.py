import io, contextlib, json, os, random, statistics as st, math, datetime
from collections import Counter, defaultdict
with contextlib.redirect_stdout(io.StringIO()):
    import analyze as A
from analyze import *
R2={}
pools={}
for r in jl(D+"/pools.jsonl"): pools[tuple(r["key"])]=r
FN={"0x33128a8fc17869897dce68ed026d694621f6fdfd":"Uniswap v3","0x8909dc15e40173ff4699343b6eb8132c65e18ec6":"Uniswap v2","0x420dd381b31aef6683db6b902084cb0ffece40da":"Aerodrome v2","0x5e7bb104d84c7cb9b682aac2f3d509f5f406809a":"Aerodrome Slipstream","0xade65c38cd4849adba595a4323a8c7ddfe89716a":"Aerodrome Slipstream (old)","0x0bfbcf9fa4f9c56b0f40a671ad40e0805a091865":"PancakeSwap v3","0xc35dadb65012ec5796536bd9864ed8773abc74c4":"SushiSwap v3","0xfda619b6d20975be80a10332cd39b9a4b0faa8bb":"BaseSwap v2"}
def venue(kind,a):
    if kind=="v4": return "Uniswap v4 (all hooks)"
    p=pools.get((kind,a))
    if not p or not p["factory"]: return "unprobed %s"%kind
    return FN.get(p["factory"],"unidentified factory %s... (%s-style)"%(p["factory"][:10],kind))
runs={}
for nm in ("peak_weekday","peak_weekend","quiet_weekday","quiet_weekend"):
    rr=[r for r in jl(D+"/run_%s.jsonl"%nm) if "ts" in r]
    if rr: runs[nm]=sorted(rr,key=lambda r:r["n"])
def all_blocks(): return fast
# ---------- swaps per venue (fast days sample), swaps per day
sw=[s for r in fast for s in r["swaps"]]
nb=len(fast)
print("\n## swaps per venue (fast sample: %d blocks, %d swap logs)"%(nb,len(sw)))
vc=Counter(venue(s[0],s[1]) for s in sw)
print("| venue | per block | per day (ESTIMATE) | share |\n|---|---|---|---|")
for v,c in vc.most_common(): print("| %s | %.3f | %s | %.1f%% |"%(v,c/nb,fmt(c/nb*432000),100*c/len(sw)))
cov=sum(1 for s in sw if s[0] in("v2","v3","aero") and (s[0],s[1]) in pools)/max(1,sum(1 for s in sw if s[0] in("v2","v3","aero")))
print("pool-factory lookup covers %.1f%% of v2/v3/aero swaps in the sample"%(100*cov))
# swaps by kind
kc=Counter(s[0] for s in sw); print("by event kind:",{k:fmt(v/nb*432000) for k,v in kc.items()}, "total/day",fmt(len(sw)/nb*432000))
R2["swap_total_day"]=len(sw)/nb*432000
# per-day swap totals across full fast days with spread
pdv=[]
for d in sorted(byday):
    if d in full_fast:
        g=[r for r in byday[d]]
        pdv.append(sum(len(r["swaps"]) for r in g)/len(g)*432000)
print("swaps/day over %d full fast days: mean %s min %s max %s sd %s"%(len(pdv),fmt(st.mean(pdv)),fmt(min(pdv)),fmt(max(pdv)),fmt(st.stdev(pdv)) if len(pdv)>1 else ""))
R2["swap_day_perday"]=pdv
# swaps per tx
txs=Counter()
for r in fast:
    for s in r["swaps"]: txs[(r["n"],s[6])]+=1
nsw_tx=Counter(txs.values()); tot_tx=len(txs)
print("txs with >=1 swap log: %d; swaps/tx mean %.2f; share of swaps in txs with >=2 swaps: %.1f%%; max %d"%(tot_tx,len(sw)/tot_tx,100*sum(v*k for k,v in nsw_tx.items() if k>=2)/len(sw),max(nsw_tx)))
print("swap-bearing txs as share of all txs: %.1f%%"%(100*tot_tx/sum(r["ntx"] for r in fast)))
# ---------- distinct pools, tokens
print("\n## distinct pools and tokens (sample; lower bounds)")
def chao1(c):
    f1=sum(1 for v in c.values() if v==1); f2=sum(1 for v in c.values() if v==2)
    return len(c)+(f1*f1/(2*f2) if f2 else f1*(f1-1)/2)
rows=[]
for d in sorted(byday):
    if d not in full_fast: continue
    g=byday[d]; pc=Counter(); tcn=Counter(); sc=0
    for r in g:
        for s in r["swaps"]:
            pc[(s[0],s[1]) if s[0]!="v4" else ("v4",s[2])]+=1; sc+=1
        for a,v in r["xfer"].items(): tcn[a]+=v
    rows.append((d,len(g),sc,len(pc),chao1(pc),len(tcn),chao1(tcn)))
print("| day | blocks sampled | swaps sampled | distinct pools seen | Chao1 lower bound | distinct ERC-20 emitters seen | Chao1 |\n|---|---|---|---|---|---|---|")
for d,n,sc,dp,c1,dt,c2 in rows: print("| %s | %d | %d | %d | %.0f | %d | %.0f |"%(dstr(d),n,sc,dp,c1,dt,c2))
if rows:
    print("mean over days: pools seen %.0f Chao1 %.0f ; tokens seen %.0f Chao1 %.0f"%tuple(st.mean(x[i] for x in rows) for i in (3,4,5,6)))
    R2["distinct_rows"]=[(dstr(r[0]),)+r[1:] for r in rows]
# power law on subsets of blocks
def curve(blocks_list,ks,key):
    out={}
    rnd=random.Random(3)
    for k in ks:
        vals=[]
        for _ in range(40):
            sub=rnd.sample(blocks_list,min(k,len(blocks_list)))
            if key=="pool": s=set((x[0],x[1]) if x[0]!="v4" else ("v4",x[2]) for r in sub for x in r["swaps"])
            else: s=set(a for r in sub for a in r["xfer"])
            vals.append(len(s))
        out[k]=st.mean(vals)
    return out
if full_fast:
    d0=[r for d in full_fast for r in byday[d]]
    # pool all fast days: scattered samples of k blocks from the same day pool is not same-day; use per-day pooled subsets
    ks=[5,10,20,30]
    res={"pool":defaultdict(list),"tok":defaultdict(list)}
    for d in full_fast:
        g=byday[d]
        if len(g)<30: continue
        for key in("pool","tok"):
            c=curve(g,ks,key)
            for k,v in c.items(): res[key][k].append(v)
    for key in("pool","tok"):
        xs=[math.log(k) for k in ks if res[key][k]]; ys=[math.log(st.mean(res[key][k])) for k in ks if res[key][k]]
        if len(xs)>=3:
            n=len(xs); mx=sum(xs)/n; my=sum(ys)/n
            b=sum((x-mx)*(y-my) for x,y in zip(xs,ys))/sum((x-mx)**2 for x in xs); a=math.exp(my-b*mx)
            print("%s: distinct(k blocks) ~ %.1f * k^%.2f ; k=30 observed %.0f; extrapolate to 432000 blocks: %.0f (ESTIMATE, wide)"%(key,a,b,st.mean(res[key][30]),a*432000**b))
            R2["fit_"+key]={"a":a,"b":b,"pts":{k:st.mean(res[key][k]) for k in ks}}
# runs: contiguous distinct
print("\n## contiguous 1,000-block runs")
RUN=[]
for nm,rr in runs.items():
    if len(rr)<900: continue
    ts0=rr[0]["ts"]; ts1=rr[-1]["ts"]
    sws=[s for r in rr for s in r["swaps"]]
    pc=Counter((s[0],s[1]) if s[0]!="v4" else ("v4",s[2]) for s in sws)
    tk=Counter(a for r in rr for a in r["xfer"])
    # contiguity check
    brk=sum(1 for a,b in zip(rr,rr[1:]) if b["parent"]!=a["hash"])
    row={"run":nm,"start":rr[0]["n"],"utc":datetime.datetime.fromtimestamp(ts0,datetime.timezone.utc).strftime("%a %Y-%m-%d %H:%M"),"seconds":ts1-ts0,"tx":sum(r["ntx"] for r in rr),"logs":sum(r["nlogs"] for r in rr),"log_MB":sum(r["log_bytes_td"] for r in rr)/1e6,"swaps":len(sws),"pools":len(pc),"tokens":len(tk),"parent_breaks":brk,"r_MB":sum(r["r_bytes"] for r in rr)/1e6,"tx_blk_p99":pct([r["ntx"] for r in rr],99),"logs_blk_max":max(r["nlogs"] for r in rr)}
    RUN.append(row)
    # growth in distinct pools
    gr={}
    for k in (100,250,500,1000):
        s=set((x[0],x[1]) if x[0]!="v4" else ("v4",x[2]) for r in rr[:k] for x in r["swaps"]); gr[k]=len(s)
    row["pool_growth"]=gr
    # busiest pool share
    top=pc.most_common(3); row["top_pool_share"]=[round(100*c/max(1,len(sws)),1) for _,c in top]
    # busiest token share via probed pools
    tc=Counter(); unk=0
    for (k,a),c in pc.items():
        p=pools.get((k,a))
        if p and p["t0"]:
            tc[p["t0"]]+=c; tc[p["t1"]]+=c
        else: unk+=c
    row["tok_cov"]=1-unk/max(1,len(sws))
    QUOTE={"0x4200000000000000000000000000000000000006":"WETH","0x833589fcd6edb6e08f4c7c32d4f71b54bda02913":"USDC","0xcbb7c0000ab88b473b1f5afd9ef808440eed33bf":"cbBTC","0x50c5725949a6f0c72e6c4a641f24049a917db0cb":"DAI","0xfde4c96c8593536e31f229ea8f37b2ada2699bb2":"USDT","0xd9aaec86b65d86f6a7b5b1b0c42ffa531710b6ca":"USDbC","0x2ae3f1ec7f1f5012cfeab0185bfc7aa3cf0dec22":"cbETH"}
    nonq=[(t,c) for t,c in tc.most_common() if t not in QUOTE]
    row["top_nonquote_token"]=[(t,c,round(100*c/max(1,len(sws)),1)) for t,c in nonq[:3]]
    row["quote_share"]={QUOTE[t]:round(100*c/max(1,len(sws)),1) for t,c in tc.items() if t in QUOTE}
    # per-second
    row["swaps_per_s"]=len(sws)/max(1,(ts1-ts0))
print("| run | start UTC | seconds | tx | logs | log MB | swaps | distinct pools | distinct ERC-20 | parent breaks |\n|---|---|---|---|---|---|---|---|---|---|")
for r in RUN: print("| %s | %s | %d | %d | %d | %.1f | %d | %d | %d | %d |"%(r["run"],r["utc"],r["seconds"],r["tx"],r["logs"],r["log_MB"],r["swaps"],r["pools"],r["tokens"],r["parent_breaks"]))
for r in RUN: print(r["run"],"pool growth",r["pool_growth"],"top pool share %",r["top_pool_share"],"nonquote token top",r["top_nonquote_token"],"coverage %.0f%%"%(100*r["tok_cov"]),"quote",r["quote_share"])
R2["runs"]=RUN
# ---------- busiest pool/token on fast days (scattered)
print("\n## busiest pool / token share in day samples (fast full days)")
for d in full_fast[-5:]:
    g=byday[d]; pc=Counter((s[0],s[1]) if s[0]!="v4" else ("v4",s[2]) for r in g for s in r["swaps"]); n=sum(pc.values())
    tc=Counter()
    for (k,a),c in pc.items():
        p=pools.get((k,a))
        if p and p["t0"]: tc[p["t0"]]+=c; tc[p["t1"]]+=c
    nonq=[(t,c) for t,c in tc.most_common() if t not in QUOTE]
    print(dstr(d),"swaps",n,"top pool share %.1f%%"%(100*pc.most_common(1)[0][1]/n),"top non-quote token %s share %.1f%%"%(nonq[0][0][:10] if nonq else "?",100*nonq[0][1]/n if nonq else 0))
# ---------- trader attribution
ROUT={"0x6ff5693b99212da76ad316178a184ab56d299b43":"Uniswap Universal Router","0x3fc91a3afd70395cd496c647d5a6cc9d4b2b7fad":"Uniswap Universal Router (old)","0x2626664c2603336e57b271c5c0b26f421741e481":"Uniswap SwapRouter02","0xcf77a3ba9a5ca399b7c97c74d54e5b1beb874e43":"Aerodrome Router","0x6cb442acf35158d5eda88fe602221b67b400be3e":"Aerodrome Universal Router","0xdef1c0ded9bec7f1a1670819833240f027b25eff":"0x ExchangeProxy","0x0000000000001ff3684f28c67538d4d072c22734":"0x AllowanceHolder","0x111111125421ca6dc452d289314280a0f8842a65":"1inch v6","0x1111111254eeb25477b68fb85ed929f73a960582":"1inch v5","0x19ceead7105607cd444f5ad10dd51356436095a1":"Odos v2","0x6a000f20005980200259b80c5102003040001068":"ParaSwap Augustus v6","0x6131b5fae19ea4f9d964eac0408e4408b66337b5":"Kyber","0x6352a56caadc4f1e25cd6c75970fa768a3304e64":"OpenOcean","0x1231deb6f5749ef6ce6943a275a1d3e7486f4eae":"LI.FI diamond","0x5ff137d4b0fdcd49dca30c7cf57e578a026d2789":"ERC-4337 EntryPoint v0.6","0x0000000071727de22e5e9d8baf0edac6f37da032":"ERC-4337 EntryPoint v0.7","0x4337084d9e255ff0702461cf8895ce9e3b5ff108":"ERC-4337 EntryPoint v0.8"}
def a20(t): return "0x"+t[-40:] if t else None
def classify(s):
    kind,pool,t1,t2,frm,to,ti,li=s
    sender=a20(t1) if kind!="v4" else a20(t2)
    recip=a20(t2) if kind in("v2","v3","aero") else None
    c={}
    c["from==recipient"]= recip is not None and frm==recip
    c["from==sender"]= sender is not None and frm==sender
    c["to_router"]=ROUT.get(to)
    c["to_is_pool"]= to==pool
    c["recipient==to"]= recip is not None and recip==to
    c["recipient_is_router"]= recip in ROUT if recip else False
    c["sender_is_router"]= sender in ROUT
    return c,sender,recip
POOLSET={s[1] for r in fast for s in r['swaps']}|{s[1] for rr in runs.values() for r in rr for s in r['swaps']}
def attribution(sample,label):
    n=len(sample); cnt=Counter(); rn=Counter(); by=Counter(); un=Counter()
    for s in sample:
        c,sender,recip=classify(s)
        for k in("from==recipient","from==sender","to_is_pool","recipient==to","recipient_is_router","sender_is_router"): cnt[k]+=c[k]
        if c["to_router"]: rn[c["to_router"]]+=1
        isep=(s[5] in ("0x5ff137d4b0fdcd49dca30c7cf57e578a026d2789","0x0000000071727de22e5e9d8baf0edac6f37da032","0x4337084d9e255ff0702461cf8895ce9e3b5ff108"))
        cnt["entrypoint"]+=isep
        cnt["to_known_router_any"]+= bool(c["to_router"])
        # category
        if isep: cat="ERC-4337 bundle (tx.to = EntryPoint)"
        elif c["to_router"]: cat="known router/aggregator"
        elif c["to_is_pool"]: cat="direct to pool"
        elif c["from==recipient"] or (s[0]=="v4" and c["from==sender"]): cat="unlisted contract, beneficiary is tx.from"
        else: cat="unlisted contract, beneficiary differs from tx.from"
        by[cat]+=1
        if cat.startswith("unlisted"): un[s[5]]+=1
        # L8 outcome: use recipient unless it is a router/pool/tx.to; else tx.from
        if recip is not None:
            frm=s[4]; to=s[5]
            if recip in POOLSET: cnt["recipient_is_pool_in_sample"]+=1
            if recip==frm: cnt["L8_recipient_is_from"]+=1
            elif c["recipient==to"] or c["recipient_is_router"] or recip==s[1]: cnt["L8_falls_back_to_tx_from"]+=1
            else: cnt["L8_recipient_other_address"]+=1
    print("\n### %s (n=%d swaps)"%(label,n))
    print("| property | share |\n|---|---|")
    for k in("from==recipient","from==sender","to_known_router_any","entrypoint","to_is_pool","recipient==to","recipient_is_router","sender_is_router"):
        print("| %s | %.1f%% |"%(k,100*cnt[k]/n))
    nr=sum(1 for s in sample if s[0]!="v4")
    for k in("recipient_is_pool_in_sample","L8_recipient_is_from","L8_falls_back_to_tx_from","L8_recipient_other_address"):
        print("| %s (of v2/v3/aero swaps, n=%d) | %.1f%% |"%(k,nr,100*cnt[k]/max(1,nr)))
    print("categories:",{k:"%.1f%%"%(100*v/n) for k,v in by.most_common()})
    print("router split:",{k:"%.1f%%"%(100*v/n) for k,v in rn.most_common()})
    print("top unlisted tx.to:",[(str(a)[:12],"%.1f%%"%(100*v/n)) for a,v in un.most_common(10)])
    return {"n":n,"cnt":dict(cnt),"cats":dict(by),"routers":dict(rn),"top_unlisted":un.most_common(15)}
rnd=random.Random(500)
if sw:
    R2["attr500"]=attribution(rnd.sample(sw,min(500,len(sw))),"random 500 swaps from fast day samples")
    R2["attr_all"]=attribution(sw,"all swaps in fast day samples")
    for k in ("v2","v3","v4","aero"):
        sub=[s for s in sw if s[0]==k]
        if len(sub)>30: R2["attr_"+k]=attribution(sub,"kind "+k)
json.dump(R2,open(D+"/analysis_part2.json","w"),default=str,indent=1)

# ---------- extras: attribution on runs, top tx.to full addresses, token growth
runsw=[s for nm,rr in runs.items() for r in rr for s in r["swaps"]]
if runsw:
    R2["attr_runs"]=attribution(runsw,"all swaps in the contiguous runs (%d runs)"%len(runs))
    for nm,rr in runs.items():
        sub=[s for r in rr for s in r["swaps"]]
        if len(sub)>100: R2["attr_run_"+nm]=attribution(sub,"run "+nm)
allsw=sw+runsw
tot_to=Counter(s[5] for s in allsw)
print("\n### top 15 tx.to of all swaps (sample + runs, n=%d); distinct tx.to %d"%(len(allsw),len(tot_to)))
for a,c in tot_to.most_common(15): print("| %s | %s | %.1f%% |"%(a,ROUT.get(a,"unlisted"),100*c/len(allsw)))
top5=sum(c for a,c in tot_to.most_common(5))/len(allsw); top20=sum(c for a,c in tot_to.most_common(20))/len(allsw)
print("top 5 tx.to cover %.1f%% of swaps, top 20 cover %.1f%%"%(100*top5,100*top20))
R2["top_to"]=[(a,ROUT.get(a),c/len(allsw)) for a,c in tot_to.most_common(25)]
print("\n### growth of distinct ERC-20 emitters and pools over contiguous windows (mean over runs)")
for key in("pool","tok"):
    row={}
    for k in (50,100,250,500,1000):
        vals=[]
        for nm,rr in runs.items():
            if len(rr)<1000: continue
            for off in (0,500) if k<=500 else (0,):
                sub=rr[off:off+k]
                if len(sub)<k: continue
                if key=="pool": s=set((x[0],x[1]) if x[0]!="v4" else ("v4",x[2]) for r in sub for x in r["swaps"])
                else: s=set(a for r in sub for a in r["xfer"])
                vals.append(len(s))
        if vals: row[k]=st.mean(vals)
    print(key,{k:round(v) for k,v in row.items()})
    ks=sorted(row)
    sl=[(math.log(row[b])-math.log(row[a]))/(math.log(b)-math.log(a)) for a,b in zip(ks,ks[1:])]
    print("   local log-log slopes",[round(x,2) for x in sl])
    R2["growth_"+key]=row
json.dump(R2,open(D+"/analysis_part2.json","w"),default=str,indent=1)
