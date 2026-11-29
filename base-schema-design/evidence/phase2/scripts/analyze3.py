import io, contextlib, json, os, random, statistics as st, math, datetime
from collections import Counter, defaultdict
with contextlib.redirect_stdout(io.StringIO()):
    import analyze as A
from analyze import *
R3={}
# ---------------- reorg
rr=jl(D+"/reorg.jsonl")
first={r["n"]:r for r in rr if r["k"]=="first"}
chk=[r for r in rr if r["k"]=="chk"]
print("## reorg: head blocks observed: %d (rounds of %d), checks %d"%(len(first),40,len(chk)))
tab=defaultdict(lambda:[0,0,0])
for c in chk:
    key=(c["dt"],c["src"]); tab[key][0]+=1
    if c["hash"] is None: tab[key][2]+=1
    elif not c["same"]: tab[key][1]+=1
print("| recheck after | source | checks | replaced (hash differs) | no answer |\n|---|---|---|---|---|")
for (dt,src),(n,rep,na) in sorted(tab.items()): print("| %ds | %s | %d | %d | %d |"%(dt,src,n,rep,na))
R3["reorg"]={"%s|%s"%k:v for k,v in tab.items()}
# parent consistency at first sight
bad=0;tot=0
for n,r in first.items():
    p=first.get(n-1)
    if p: tot+=1; bad+= (r["parent"]!=p["hash"])
print("parent-hash chain broken between adjacent head blocks fetched in one pass: %d of %d"%(bad,tot))
# age of first sight: seen - ts
ages=[r["seen"]-r["ts"] for r in first.values()]
print("age of block at first fetch (s): p50 %.1f p95 %.1f"%(pct(ages,50),pct(ages,95)))
tags=[r for r in rr if r["k"]=="tags" and r["latest"] and r["safe"] and r["final"]]
if tags:
    sl=[t["latest"][0]-t["safe"][0] for t in tags]; fl=[t["latest"][0]-t["final"][0] for t in tags]
    ss=[t["latest"][1]-t["safe"][1] for t in tags]; fs=[t["latest"][1]-t["final"][1] for t in tags]
    print("tags polled %d times"%len(tags))
    print("| tag | lag blocks min/median/max | lag seconds min/median/max |\n|---|---|---|")
    print("| safe | %d / %d / %d | %d / %d / %d |"%(min(sl),pct(sl,50),max(sl),min(ss),pct(ss,50),max(ss)))
    print("| finalized | %d / %d / %d | %d / %d / %d |"%(min(fl),pct(fl,50),max(fl),min(fs),pct(fs,50),max(fs)))
    # advance rate of safe/final
    t0,t1=tags[0],tags[-1]
    print("safe advanced %d blocks in %.0f s; finalized advanced %d blocks in %.0f s"%(t1["safe"][0]-t0["safe"][0],t1["t"]-t0["t"],t1["final"][0]-t0["final"][0],t1["t"]-t0["t"]))
    R3["tags"]={"safe_lag_blocks":[min(sl),pct(sl,50),max(sl)],"safe_lag_s":[min(ss),pct(ss,50),max(ss)],"final_lag_blocks":[min(fl),pct(fl,50),max(fl)],"final_lag_s":[min(fs),pct(fs,50),max(fs)]}
# ---------------- L1 fee
allb=fast+slow
runsall=[]
for nm in ("peak_weekday","peak_weekend","quiet_weekday","quiet_weekend"):
    runsall+=[r for r in jl(D+"/run_%s.jsonl"%nm) if "ts" in r]
print("\n## L1 fee (sampled blocks: %d day-sample + %d run blocks)"%(len(allb),len(runsall)))
for lab,g in (("fast (0.2 s)",fast+[r for r in runsall if r["n"]>=SW]),("slow (2 s)",slow)):
    if not g: continue
    ntx=sum(r["ntx"] for r in g); ndep=sum(r["ndeposit"] for r in g); nl1=sum(r["n_l1"] for r in g); z=sum(r["l1_zero"] for r in g)
    nd=ntx-ndep
    l1=sum(r["l1_fee"] for r in g); l2=sum(r["l2_fee"] for r in g)
    shares=[r["l1_fee"]/(r["l1_fee"]+r["l2_fee"]) for r in g if r["l1_fee"]+r["l2_fee"]>0]
    print("%s: txs %d, deposit txs %d (%.2f per block), receipts with l1Fee field %.1f%% of all, l1Fee==0 on %d (deposits %d); non-deposit txs %d"%(lab,ntx,ndep,ndep/len(g),100*nl1/ntx,z,ndep,nd))
    print("   mean l1Fee per non-deposit tx %.3e wei (%.3e ETH); mean L2 fee (gasUsed*effectiveGasPrice) per non-deposit tx %.3e wei; L1 share of total fee: overall %.1f%%, per-block p5 %.1f%% p50 %.1f%% p95 %.1f%%"%(l1/nd,l1/nd/1e18,l2/nd,100*l1/(l1+l2),100*pct(shares,5),100*pct(shares,50),100*pct(shares,95)))
    print("   mean l1GasUsed per non-deposit tx %.0f ; failed txs %.2f%%"%(sum(r["l1_gas"] for r in g)/nd,100*sum(r["failed"] for r in g)/ntx))
    R3["l1_"+lab[:4]]={"share":l1/(l1+l2),"l1_per_tx":l1/nd,"l2_per_tx":l2/nd,"p5":pct(shares,5),"p50":pct(shares,50),"p95":pct(shares,95),"deposit_per_block":ndep/len(g)}
fc=Counter()
for r in fast: 
    for f in r["l1_fields"]: fc[f]+=1
print("receipt fields present (share of fast blocks having >=1 receipt with the field):",{k:"%.0f%%"%(100*v/len(fast)) for k,v in sorted(fc.items()) if k.startswith("l1") or k in("daFootprintGasScalar","blobGasUsed","depositNonce","depositReceiptVersion")})
tt=Counter()
for r in fast+slow:
    for k,v in r["types"].items(): tt[k]+=v
tot=sum(tt.values()); print("tx types:",{k:"%.1f%%"%(100*v/tot) for k,v in tt.most_common()})
print("contract creations: %.2f%% of txs"%(100*sum(r["creates"] for r in allb)/sum(r["ntx"] for r in allb)))
# ---------------- creations (getLogs MEASURED)
cr=jl(D+"/creations.jsonl")
print("\n## creation events per day (MEASURED by eth_getLogs over the whole day; %d days)"%len(cr))
GROUPS={"Uniswap v2 PairCreated":["univ2_factory|v2_paircreated"],"Uniswap v3 PoolCreated":["univ3_factory|v3_poolcreated"],"Aerodrome v2 PoolCreated":["aero_v2_factory|aero_poolcreated"],"Slipstream PoolCreated":["slipstream_factory|slip_poolcreated","slipstream_factory_old|slip_poolcreated"],"Pancake v3 PoolCreated":["pancake_v3_factory|v3_poolcreated"],"Sushi v3 PoolCreated":["sushi_v3_factory|v3_poolcreated"],"BaseSwap v2 PairCreated":["baseswap_v2_factory|v2_paircreated"],"Uniswap v4 Initialize":["v4_poolmanager|v4_initialize"],"Zora coins (CoinCreatedV4 + CreatorCoinCreated)":["zora_factory|zora_coincreated_v4","zora_factory|zora_creatorcoin_created"],"Clanker v4 TokenCreated":["clanker_v4_factory|clanker_v4_tokencreated"],"Clanker v5 + o1 Launched":["clanker_v5_factory|rwa_launched"]+["o1_factory_%d|rwa_launched"%i for i in range(9)],"Doppler Airlock Create":["doppler_airlock|doppler_create"]}
def day_total(c,keys): return sum(c["counts"].get(k,0) for k in keys)
rowsd={}
for c in cr:
    if c["err"]: continue
    rowsd[c["day"]]={g:day_total(c,ks) for g,ks in GROUPS.items()}
    rowsd[c["day"]]["_blocks"]=c["blocks"]; rowsd[c["day"]]["_v4_distinct"]=c["n_v4_pools_distinct"]
fd=[d for d in rowsd if rowsd[d]["_blocks"]>400000 and d>=day_of(SWTS)+86400]; sd=[d for d in rowsd if rowsd[d]["_blocks"]<50000]
print("| event | per full 0.2 s day: mean | min | max | per 2 s day: mean | min | max |\n|---|---|---|---|---|---|---|")
for g in GROUPS:
    a=[rowsd[d][g] for d in fd]; b=[rowsd[d][g] for d in sd]
    if a: print("| %s | %s | %s | %s | %s | %s | %s |"%(g,fmt(st.mean(a)),fmt(min(a)),fmt(max(a)),fmt(st.mean(b)) if b else "n/a",fmt(min(b)) if b else "n/a",fmt(max(b)) if b else "n/a"))
if fd:
    pools_new=lambda d: sum(rowsd[d][g] for g in("Uniswap v2 PairCreated","Uniswap v3 PoolCreated","Aerodrome v2 PoolCreated","Slipstream PoolCreated","Pancake v3 PoolCreated","Sushi v3 PoolCreated","BaseSwap v2 PairCreated","Uniswap v4 Initialize"))
    launches=lambda d: sum(rowsd[d][g] for g in("Zora coins (CoinCreatedV4 + CreatorCoinCreated)","Clanker v4 TokenCreated","Clanker v5 + o1 Launched","Doppler Airlock Create"))
    a=[pools_new(d) for d in fd]; l=[launches(d) for d in fd]
    print("new pools/day (all listed factories + v4): mean %s min %s max %s ; launchpad launches/day: mean %s min %s max %s"%(fmt(st.mean(a)),fmt(min(a)),fmt(max(a)),fmt(st.mean(l)),fmt(min(l)),fmt(max(l))))
    R3["new_pools_day"]=[st.mean(a),min(a),max(a)]; R3["launches_day"]=[st.mean(l),min(l),max(l)]
R3["creation_rows"]={dstr(d):v for d,v in rowsd.items()}
# ---------------- history
hist=[r for r in jl(D+"/history.jsonl")]
errs=[r for r in hist if "ts" not in r]
hist=[r for r in hist if "ts" in r]
hist.sort(key=lambda r:r["n"])
pts=[]; cur=[]
for r in hist:
    if cur and r["n"]-cur[-1]["n"]>1000: pts.append(cur); cur=[]
    cur.append(r)
if cur: pts.append(cur)
print("\n## history sample: %d points, %d blocks, %d errors"%(len(pts),len(hist),len(errs)))
print("| block | UTC date | blk time s (to next pt) | tx/block | logs/block | log bytes/block | receipts JSON KB/block |\n|---|---|---|---|---|---|---|")
H=[]
for i,p in enumerate(pts):
    n=p[0]["n"]; ts=p[0]["ts"]
    H.append({"n":n,"ts":ts,"tx":st.mean(r["ntx"] for r in p),"logs":st.mean(r["nlogs"] for r in p),"lb":st.mean(r["log_bytes_td"] for r in p),"rb":st.mean(r["r_bytes"] for r in p),"bb":st.mean(r["b_bytes"] for r in p),"inp":st.mean(r["input_bytes"] for r in p),"k":len(p)})
for i,h in enumerate(H):
    bt=(H[i+1]["ts"]-h["ts"])/(H[i+1]["n"]-h["n"]) if i+1<len(H) else float("nan")
    print("| %s | %s | %.2f | %.1f | %.1f | %s | %.0f |"%(fmt(h["n"]),datetime.datetime.fromtimestamp(h["ts"],datetime.timezone.utc).strftime("%Y-%m-%d"),bt,h["tx"],h["logs"],fmt(h["lb"]),h["rb"]/1e3))
def trapz(key,upto=None):
    s=0
    for a,b in zip(H,H[1:]): s+=(a[key]+b[key])/2*(b["n"]-a["n"])
    return s
if len(H)>3:
    span=H[-1]["n"]-H[0]["n"]
    tot={k:trapz(k) for k in("tx","logs","lb","rb","bb","inp")}
    # add head part: from last point to head (use fast mean) and before first point (use first point values)
    HEAD=62120000
    extra_tail=HEAD-H[-1]["n"]; extra_head=H[0]["n"]
    for k in tot:
        tot[k]+=extra_tail*H[-1][k]+extra_head*H[0][k]
    print("integrated 0..head (ESTIMATE, trapezoid over %d points; head %d): txs %s logs %s log bytes(topics+data) %s GB receipts-JSON %s TB block-JSON %s TB calldata %s GB"%(len(H),HEAD,fmt(tot["tx"]),fmt(tot["logs"]),fmt(tot["lb"]/1e9*1e9) ,"%.1f"%(tot["rb"]/1e12),"%.1f"%(tot["bb"]/1e12),"%.0f"%(tot["inp"]/1e9)))
    R3["hist_total"]=tot; R3["hist_points"]=H
    # sample variation: per-point std of logs between blocks
json.dump(R3,open(D+"/analysis_part3.json","w"),default=str,indent=1)
