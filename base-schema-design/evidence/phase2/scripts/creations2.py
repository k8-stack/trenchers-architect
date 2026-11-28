import json, os, sys, time
import rpc
from topics import T
OUT=os.environ.get("OUT","data")
FACT={"doppler_airlock_base":"0x660eaaedebc968f8f3694354fa8ec0b4c5ba8d12","doppler_hook_initializer":"0xbdf938149ac6a781f94faa0ed45e6a0e984c6544"}
O1=[]
REV={v:k for k,v in FACT.items()}
TOPS=[T[k] for k in("v2_paircreated","v3_poolcreated","v4_initialize","aero_poolcreated","slip_poolcreated","zora_coincreated_v4","zora_creatorcoin_created","clanker_v4_tokencreated","rwa_launched","doppler_create")]
TN={v:k for k,v in T.items()}
def getlogs(a,b,addrs=None):
    p={"fromBlock":hex(a),"toBlock":hex(b),"address":addrs or list(FACT.values()),"topics":[TOPS]}
    return rpc.call("eth_getLogs",[p],only=rpc.FALLBACK)
if __name__=="__main__":
    bounds=json.load(open(os.path.join(OUT,"day_bounds.json")))
    ds=sorted(int(k) for k in bounds)
    path=os.path.join(OUT,"creations2.jsonl"); done=set()
    if os.path.exists(path): done={json.loads(l)["day"] for l in open(path)}
    f=open(path,"a")
    for d,e in zip(ds[:-1],ds[1:]):
        if d in done: continue
        a=bounds[str(d)]; b=bounds[str(e)]-1
        cnt={}; ids={}; size=0; calls=0; err=None; poolids={}
        s=a
        while s<=b:
            t=min(s+49999,b); res=[]
            AL=list(FACT.values())
            for g in range(0,len(AL),8):
                r=getlogs(s,t,AL[g:g+8]); calls+=1
                if "result" not in r: err=str(r.get("error"))[:100]; break
                size+=r["bytes"]; res+=r["result"]
            if err: break
            for lg in res:
                k=(REV.get(lg["address"].lower(),lg["address"]))+"|"+TN.get(lg["topics"][0],lg["topics"][0])
                cnt[k]=cnt.get(k,0)+1
                if TN.get(lg["topics"][0])=="v4_initialize": poolids[lg["topics"][1]]=1
            s=t+1
        f.write(json.dumps({"day":d,"a":a,"b":b,"blocks":b-a+1,"counts":cnt,"calls":calls,"bytes":size,"err":err,"n_v4_pools_distinct":len(poolids)})+"\n"); f.flush()
        print(d,calls,size,err,flush=True)
