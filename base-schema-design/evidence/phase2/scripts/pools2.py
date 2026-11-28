import json, os, random, sys
import rpc
OUT=os.environ.get("OUT","data")
def ethcall(to,sel):
    r=rpc.call("eth_call",[{"to":to,"data":sel},"latest"],only=rpc.FALLBACK,retries=4)
    return r.get("result") if "result" in r else None
cnt={}
import glob
for fn in ["days.jsonl"]+[os.path.basename(x) for x in glob.glob(OUT+"/run_*.jsonl")]:
    for l in open(os.path.join(OUT,fn)):
        r=json.loads(l)
        for s in r.get("swaps",[]):
            if s[0] in("v2","v3","aero"): cnt[(s[0],s[1])]=cnt.get((s[0],s[1]),0)+1
ranked=sorted(cnt.items(),key=lambda x:-x[1])
rnd=random.Random(5)
top=[k for k,_ in ranked[:450]]
rest=[k for k,_ in ranked[450:]]
pick=top+rnd.sample(rest,min(250,len(rest)))
print("distinct pools",len(cnt),"probing",len(pick),flush=True)
path=os.path.join(OUT,"pools.jsonl"); done=set()
if os.path.exists(path): done={tuple(json.loads(l)["key"]) for l in open(path)}
f=open(path,"a")
for k in pick:
    if k in done: continue
    kind,a=k
    fac=ethcall(a,"0xc45a0155"); t0=ethcall(a,"0x0dfe1681"); t1=ethcall(a,"0xd21220a7")
    ok=lambda x: ("0x"+x[-40:]) if x and len(x)>=66 else None
    f.write(json.dumps({"key":[kind,a],"factory":ok(fac),"t0":ok(t0),"t1":ok(t1),"swaps_in_sample":cnt[k]})+"\n"); f.flush()
print("done",rpc.STATS)
