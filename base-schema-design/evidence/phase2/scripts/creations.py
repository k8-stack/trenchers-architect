import json, os, sys, time
import rpc
from topics import T
OUT=os.environ.get("OUT","data")
FACT={
 "univ3_factory":"0x33128a8fc17869897dce68ed026d694621f6fdfd",
 "univ2_factory":"0x8909dc15e40173ff4699343b6eb8132c65e18ec6",
 "aero_v2_factory":"0x420dd381b31aef6683db6b902084cb0ffece40da",
 "slipstream_factory":"0x5e7bb104d84c7cb9b682aac2f3d509f5f406809a",
 "slipstream_factory_old":"0xade65c38cd4849adba595a4323a8c7ddfe89716a",
 "pancake_v3_factory":"0x0bfbcf9fa4f9c56b0f40a671ad40e0805a091865",
 "sushi_v3_factory":"0xc35dadb65012ec5796536bd9864ed8773abc74c4",
 "baseswap_v2_factory":"0xfda619b6d20975be80a10332cd39b9a4b0faa8bb",
 "v4_poolmanager":"0x498581ff718922c3f8e6a244956af099b2652b2b",
 "zora_factory":"0x777777751622c0d3258f214f9df38e35bf45baf3",
 "clanker_v4_factory":"0xe85a59c628f7d27878aceb4bf3b35733630083a9",
 "clanker_v5_factory":"0x572e88d3cd7f23e4241eb6cedd96667271bf09a0",
 "doppler_airlock":"0xeb7c034704ef8dcd2d32324c1545f62fb4ad0862",
}
O1=["0xe3ab924c72463c1ac8d1d8352ee640b89eb1ea64","0xa52ad458ce0282a971ecc71c051a32f28946bb9f","0x1de58a6769526a03a504d9d59b8757cd8097dc57","0xff70918ef17a2d74d683a8297813b177bafad1f4","0x1176122eb77ad6a2339322cda7c4d7ea9bfa63dc","0x29cad997f3cf1aa9ca51e12be29c09e3e00f119a","0x53c59d8d335681d58f564cf62073fa3c57cf81ee","0xac7bd3254d7182a32ae3ce7fcd0ab86c88fcd91f","0xff6ff1dfa6938707db8dd78d7e74999e8177126f"]
for i,a in enumerate(O1): FACT["o1_factory_%d"%i]=a
REV={v:k for k,v in FACT.items()}
TOPS=[T[k] for k in("v2_paircreated","v3_poolcreated","v4_initialize","aero_poolcreated","slip_poolcreated","zora_coincreated_v4","zora_creatorcoin_created","clanker_v4_tokencreated","rwa_launched","doppler_create")]
TN={v:k for k,v in T.items()}
def getlogs(a,b,addrs=None):
    p={"fromBlock":hex(a),"toBlock":hex(b),"address":addrs or list(FACT.values()),"topics":[TOPS]}
    return rpc.call("eth_getLogs",[p],only=rpc.FALLBACK)
if __name__=="__main__":
    bounds=json.load(open(os.path.join(OUT,"day_bounds.json")))
    ds=sorted(int(k) for k in bounds)
    path=os.path.join(OUT,"creations.jsonl"); done=set()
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
