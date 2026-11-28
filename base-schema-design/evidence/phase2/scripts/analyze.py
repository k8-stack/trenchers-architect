import json, os, sys, random, statistics as st, datetime, math
from collections import Counter, defaultdict
from topics import T, NAME
D=os.environ.get("OUT","data")
SW=53556127; SWTS=1793901601
def jl(p):
    if not os.path.exists(p): return []
    out=[]
    for l in open(p):
        try: out.append(json.loads(l))
        except: pass
    return out
def pct(v,p):
    v=sorted(v); 
    if not v: return None
    k=(len(v)-1)*p/100; f=int(k); c=min(f+1,len(v)-1); return v[f]+(v[c]-v[f])*(k-f)
def fmt(x,d=1):
    if x is None: return "n/a"
    if abs(x)>=1e9: return "%.2fG"%(x/1e9)
    if abs(x)>=1e6: return "%.2fM"%(x/1e6)
    if abs(x)>=1e4: return "%.1fk"%(x/1e3)
    return ("%."+str(d)+"f")%x
def meansd(v): 
    return (st.mean(v), st.stdev(v) if len(v)>1 else 0.0)
def day_of(ts): return (ts//86400)*86400
def dstr(d): return datetime.datetime.fromtimestamp(d,datetime.timezone.utc).strftime("%Y-%m-%d")
bounds={int(k):v for k,v in json.load(open(D+"/day_bounds.json")).items()}
dkeys=sorted(bounds)[:-1]
bpd={d:bounds[e]-bounds[d] for d,e in zip(dkeys,sorted(bounds)[1:])}
days=[r for r in jl(D+"/days.jsonl") if "ts" in r]
print("day-sample blocks",len(days),"errors",len([r for r in jl(D+"/days.jsonl") if "ts" not in r]))
byday=defaultdict(list)
for r in days: byday[day_of(r["ts"])].append(r)
fast=[r for r in days if r["n"]>=SW]; slow=[r for r in days if r["n"]<SW]
R={}
def blockstats(g,label):
    out={}
    for key in ("ntx","nlogs","log_bytes_td","log_bytes_full","r_bytes","b_bytes","r_ms","b_ms","gas_used","input_bytes"):
        v=[r[key] for r in g]
        out[key]={"mean":st.mean(v),"sd":st.stdev(v),"p5":pct(v,5),"p50":pct(v,50),"p95":pct(v,95),"p99":pct(v,99),"max":max(v),"n":len(v)}
    return out
print("\n## per block (all sampled, per regime)")
for lab,g,bt in (("2 s blocks (before 2026-11-05 18:00 UTC)",slow,2.0),("0.2 s blocks (after)",fast,0.2)):
    if not g: continue
    s=blockstats(g,lab); R["block_"+lab[:3].strip()]=s
    print("###",lab,"n=",len(g))
    print("| metric | mean | sd | p5 | p50 | p95 | p99 | max |\n|---|---|---|---|---|---|---|---|")
    for k,v in s.items():
        print("| %s | %s | %s | %s | %s | %s | %s | %s |"%(k,fmt(v["mean"]),fmt(v["sd"]),fmt(v["p5"]),fmt(v["p50"]),fmt(v["p95"]),fmt(v["p99"]),fmt(v["max"])))
    print("per second: tx %.1f/s logs %.1f/s log bytes(topics+data) %s/s"%(s["ntx"]["mean"]/bt,s["nlogs"]["mean"]/bt,fmt(s["log_bytes_td"]["mean"]/bt)))
# per day
print("\n## per day")
print("| day (UTC) | blocks | samples | tx/block | tx/day | logs/block | logs/day (+-1 SE) | log MB/day (topics+data) | r_bytes GB/day |")
print("|---|---|---|---|---|---|---|---|---|")
PD={}
for d in dkeys:
    g=byday.get(d,[])
    if len(g)<5: continue
    B=bpd[d]
    tx=[r["ntx"] for r in g]; lg=[r["nlogs"] for r in g]; lb=[r["log_bytes_td"] for r in g]; rb=[r["r_bytes"] for r in g]
    PD[d]={"blocks":B,"n":len(g),"tx_day":st.mean(tx)*B,"logs_day":st.mean(lg)*B,"logs_se":st.stdev(lg)/math.sqrt(len(g))*B,"lb_day":st.mean(lb)*B,"rb_day":st.mean(rb)*B,"tx_blk":st.mean(tx),"logs_blk":st.mean(lg)}
    p=PD[d]
    print("| %s | %d | %d | %.1f | %s | %.1f | %s +-%s | %.0f | %.1f |"%(dstr(d),B,len(g),p["tx_blk"],fmt(p["tx_day"]),p["logs_blk"],fmt(p["logs_day"]),fmt(p["logs_se"]),p["lb_day"]/1e6,p["rb_day"]/1e9))
full_fast=[d for d in PD if PD[d]["blocks"]>400000 and d>=day_of(SWTS)+86400]
full_slow=[d for d in PD if PD[d]["blocks"]<50000]
R["perday"]={dstr(d):v for d,v in PD.items()}
for lab,ds in (("fast full days",full_fast),("slow full days",full_slow)):
    if not ds: continue
    print("\n**%s** (%d days)"%(lab,len(ds)))
    for key in ("tx_day","logs_day","lb_day","rb_day"):
        v=[PD[d][key] for d in ds]; print(" ",key,"mean",fmt(st.mean(v)),"min",fmt(min(v)),"max",fmt(max(v)),"sd",fmt(st.stdev(v)) if len(v)>1 else "")
    R["days_"+lab[:4]]={k:{"mean":st.mean([PD[d][k] for d in ds]),"min":min(PD[d][k] for d in ds),"max":max(PD[d][k] for d in ds)} for k in ("tx_day","logs_day","lb_day","rb_day")}
# weekday vs weekend, hour profile
print("\n## hour of day (fast regime), logs/block mean [n]")
byh=defaultdict(list)
for r in fast: byh[(r["ts"]%86400)//3600].append(r["nlogs"])
print(" ".join("%02d:%.0f[%d]"%(h,st.mean(v),len(v)) for h,v in sorted(byh.items())))
wk=[r["nlogs"] for r in fast if datetime.datetime.fromtimestamp(r["ts"],datetime.timezone.utc).weekday()<5]
we=[r["nlogs"] for r in fast if datetime.datetime.fromtimestamp(r["ts"],datetime.timezone.utc).weekday()>=5]
print("weekday logs/block %.1f (n=%d) weekend %.1f (n=%d)"%(st.mean(wk),len(wk),st.mean(we),len(we)))
R["hour"]={h:st.mean(v) for h,v in byh.items()}
# receipt cost
print("\n## RPC fetch cost per block (fast regime)")
for k in("r_bytes","r_ms","b_bytes","b_ms"):
    v=[r[k] for r in fast]; print(k,"mean %.0f p50 %.0f p95 %.0f p99 %.0f max %.0f"%(st.mean(v),pct(v,50),pct(v,95),pct(v,99),max(v)))
bpl=[r["r_bytes"]/r["nlogs"] for r in fast if r["nlogs"]]
print("receipt JSON bytes per log (incl. tx overhead): mean %.0f"%st.mean(bpl))
print("log bytes topics+data per log: mean %.1f ; with address %.1f"%(sum(r["log_bytes_td"] for r in fast)/sum(r["nlogs"] for r in fast),sum(r["log_bytes_full"] for r in fast)/sum(r["nlogs"] for r in fast)))
print("input bytes per tx: %.0f ; JSON block-with-txs bytes per tx %.0f"%(sum(r["input_bytes"] for r in fast)/sum(r["ntx"] for r in fast),sum(r["b_bytes"] for r in fast)/sum(r["ntx"] for r in fast)))
# topics
print("\n## topic0 counts (fast regime): per block mean, per day = x432000")
tc=Counter(); nb=len(fast)
for r in fast:
    for k,v in r["tc"].items(): tc[k]+=v
cand=json.load(open("cand_topics.json"))
def nm(k):
    t,n=k.split(":")
    if t==T["erc20_transfer"]: return "ERC-20 Transfer" if n=="3" else "ERC-721 Transfer (4 topics)"
    if t==T["erc20_approval"]: return "ERC-20 Approval" if n=="3" else "ERC-721 Approval (4 topics)"
    return NAME.get(t) or cand.get(t) or t[:12]+"..."
tot=sum(tc.values())
print("| topic0 | topics | per block | per day (ESTIMATE) | share of logs |\n|---|---|---|---|---|")
for k,v in tc.most_common(30):
    print("| %s | %s | %.3f | %s | %.1f%% |"%(nm(k),k.split(":")[1],v/nb,fmt(v/nb*432000),100*v/tot))
R["topics"]={nm(k):v/nb*432000 for k,v in tc.most_common(60)}
print("\n## key events per day (ESTIMATE from sample; fast regime), with day-to-day sd over full fast days")
KEY=["v2_swap","v2_sync","v2_paircreated","v3_swap","v3_poolcreated","v3_mint","v3_burn","v4_swap","v4_initialize","v4_modifyliq","aero_swap","aero_sync","aero_poolcreated","slip_poolcreated","zora_swapped","zora_coincreated_v4","zora_creatorcoin_created","clanker_v4_tokencreated","rwa_launched","rwa_trade","doppler_create","weth_deposit","weth_withdrawal"]
print("| event | per block | per day (all fast samples) | per-day min..max over days | 95% CI (day-bootstrap) |\n|---|---|---|---|---|")
byd_fast=defaultdict(list)
for r in fast: byd_fast[day_of(r["ts"])].append(r)
def cnt_of(r,name):
    t=T[name]; return sum(v for k,v in r["tc"].items() if k.startswith(t))
rnd=random.Random(1)
for name in KEY+["erc20_transfer"]:
    tot_c=sum(cnt_of(r,name) for r in fast)
    if name=="erc20_transfer": tot_c=sum(v for r in fast for k,v in r["tc"].items() if k==T[name]+":3")
    perday=[]
    for d in sorted(byd_fast):
        g=byd_fast[d]
        if d in full_fast and len(g)>=20:
            c=sum((cnt_of(r,name) if name!="erc20_transfer" else r["tc"].get(T[name]+":3",0)) for r in g)/len(g)*432000; perday.append(c)
    lo=hi=None
    if len(perday)>3:
        bs=sorted(st.mean(rnd.choices(perday,k=len(perday))) for _ in range(500)); lo,hi=bs[12],bs[487]
    print("| %s | %.3f | %s | %s..%s | %s..%s |"%(name,tot_c/nb,fmt(tot_c/nb*432000),fmt(min(perday)) if perday else "n/a",fmt(max(perday)) if perday else "n/a",fmt(lo),fmt(hi)))
    R.setdefault("events",{})[name]={"per_block":tot_c/nb,"per_day":tot_c/nb*432000,"perday_min":min(perday) if perday else None,"perday_max":max(perday) if perday else None}
json.dump(R,open(D+"/analysis_part1.json","w"),default=str,indent=1)
