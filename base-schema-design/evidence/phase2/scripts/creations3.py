import json, os, sys, time
import rpc
from topics import T
OUT=os.environ.get("OUT","data")
FACT={"unid_9cb22058":"0x9cb220581b91b0c83223012fe69688b92ad07a76","unid_f8f2eb49":"0xf8f2eb4940cfe7d13603dddd87f123820fc061ef","unid_70fe4a44":"0x70fe4a44ea505cfa3a57b95cf2862d4fd5f0f687","alienbase_0fd83557":"0x0fd83557b2be93617c9c1c1b6fd549401c74558c","unid_8e6a9fcd":"0x8e6a9fcd1d638cc760ffba397605fe3355de76d2","unid_f4502a98":"0xf4502a98a15e82d66d28d2381e2f3a407ea45b83","unid_aa5865dc":"0xaa5865dc3a60b25d305226d66fd573021f0d8ffb"}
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
    path=os.path.join(OUT,"creations3.jsonl"); done=set()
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
