# fetch raw receipts+blocks for contiguous blocks to measure columnar compressibility. Stores compact binary-ish columns only in memory, outputs sizes.
import json, os, sys, zlib, lzma, struct, subprocess
import rpc
from concurrent.futures import ThreadPoolExecutor
OUT=os.environ.get("OUT","data")
def hb(x): 
    x=x[2:]; 
    if len(x)%2: x="0"+x
    return bytes.fromhex(x)
def fetch(n):
    rb=rpc.call("eth_getBlockReceipts",[hex(n)],only=rpc.FALLBACK)
    bb=rpc.call("eth_getBlockByNumber",[hex(n),True],only=rpc.FALLBACK)
    return n,rb.get("result"),bb.get("result")
FILT=os.environ.get("FILT")
from topics import T
F1T={T[k] for k in("v2_swap","v2_sync","v3_swap","v3_mint","v3_burn","v4_swap","v4_modifyliq","aero_swap","aero_sync","zora_swapped","rwa_trade","v2_paircreated","v3_poolcreated","v4_initialize","aero_poolcreated","slip_poolcreated","zora_coincreated_v4","zora_creatorcoin_created","clanker_v4_tokencreated","rwa_launched","doppler_create")}
def run(name,start,count):
    with ThreadPoolExecutor(3) as ex: res=list(ex.map(fetch,range(start,start+count)))
    cols={k:bytearray() for k in ("l_block","l_txidx","l_logidx","l_txhash","l_addr","l_t0","l_t1","l_t2","l_t3","l_data","l_all")}
    tx={k:bytearray() for k in ("hash","from","to","selector","input_rest","value","gas","nonce","misc","all")}
    rc={k:bytearray() for k in ("status","gasused","cum","egp","l1fee","l1gas","l1price","l1bfs","l1blob","l1blobs","misc")}
    bl=bytearray(); nlog=0; ntx=0; rawlog_td=0
    for n,recs,blk in res:
        if not recs or not blk: continue
        if FILT:
            keep={r["transactionHash"] for r in recs if any(lg["topics"] and lg["topics"][0] in F1T for lg in r["logs"])}
            recs=[dict(r,logs=[lg for lg in r["logs"] if lg["topics"] and lg["topics"][0] in F1T]) for r in recs if r["transactionHash"] in keep]
            blk=dict(blk,transactions=[t for t in blk["transactions"] if t["hash"] in keep])
        bl+=hb(blk["hash"])+hb(blk["parentHash"])+struct.pack(">QQQQ",n,int(blk["timestamp"],16),int(blk["gasUsed"],16),int(blk.get("baseFeePerGas","0x0"),16))
        for t in blk["transactions"]:
            ntx+=1
            tx["hash"]+=hb(t["hash"]); tx["from"]+=hb(t["from"]); tx["to"]+=hb(t["to"]) if t.get("to") else b"\0"*20
            inp=hb(t.get("input","0x")) if len(t.get("input","0x"))>2 else b""
            tx["selector"]+=(inp[:4]+b"\0\0\0\0")[:4]; tx["input_rest"]+=inp[4:]
            tx["value"]+=int(t.get("value","0x0"),16).to_bytes(16,"big",signed=False) if int(t.get("value","0x0"),16)<2**128 else b"\xff"*16
            tx["gas"]+=struct.pack(">Q",int(t["gas"],16)); tx["nonce"]+=struct.pack(">Q",int(t["nonce"],16))
            tx["misc"]+=struct.pack(">QQQ",int(t.get("gasPrice","0x0"),16)&(2**64-1),int(t.get("maxFeePerGas","0x0"),16)&(2**64-1),int(t.get("maxPriorityFeePerGas","0x0"),16)&(2**64-1))
        for r in recs:
            rc["status"]+=bytes([1 if r.get("status")=="0x1" else 0]); rc["gasused"]+=struct.pack(">Q",int(r["gasUsed"],16)); rc["cum"]+=struct.pack(">Q",int(r["cumulativeGasUsed"],16)); rc["egp"]+=struct.pack(">Q",int(r["effectiveGasPrice"],16)&(2**64-1))
            for key,col in (("l1Fee","l1fee"),("l1GasUsed","l1gas"),("l1GasPrice","l1price"),("l1BaseFeeScalar","l1bfs"),("l1BlobBaseFee","l1blob"),("l1BlobBaseFeeScalar","l1blobs")):
                rc[col]+=struct.pack(">Q",int(r.get(key,"0x0") or "0x0",16)&(2**64-1))
            for lg in r["logs"]:
                nlog+=1; tp=lg["topics"]; d=hb(lg["data"]) if len(lg["data"])>2 else b""
                rawlog_td+=32*len(tp)+len(d)
                cols["l_block"]+=struct.pack(">Q",n); cols["l_txidx"]+=struct.pack(">H",int(lg["transactionIndex"],16)); cols["l_logidx"]+=struct.pack(">H",int(lg["logIndex"],16))
                cols["l_addr"]+=hb(lg["address"]); cols["l_txhash"]+=hb(r["transactionHash"])
                for i,c in enumerate(("l_t0","l_t1","l_t2","l_t3")): cols[c]+=hb(tp[i]) if i<len(tp) else b"\0"*32
                cols["l_data"]+=d+b""  # no length column: add
                cols["l_all"]+=struct.pack(">I",len(d))
    def zs(b,l):
        return len(subprocess.run(["zstd","-q","-c","-%d"%l],input=b,capture_output=True).stdout)
    def sz(b):
        b=bytes(b); return len(b),len(zlib.compress(b,9)),len(lzma.compress(b,preset=6)),zs(b,3),zs(b,19)
    out={"name":name,"start":start,"blocks":count,"nlog":nlog,"ntx":ntx,"rawlog_td":rawlog_td}
    for grp,name2 in ((cols,"logs"),(tx,"tx"),(rc,"receipts")):
        tot=[0,0,0,0,0]; per={}
        for k,v in grp.items():
            if k in("l_all","all"): continue
            s=sz(v); per[k]=s
            for i in range(5): tot[i]+=s[i]
        if name2=="logs":
            s=sz(cols["l_all"]); per["l_datalen"]=s
            for i in range(5): tot[i]+=s[i]
        out[name2]={"total":tot,"per_col":per}
    out["blocks_tbl"]=sz(bl)
    return out
if __name__=="__main__":
    rr=json.load(open(os.path.join(OUT,"runs_meta.json")))
    res=[]
    for nm in sys.argv[1:]:
        res.append(run(nm,rr[nm]["start"],300)); print(nm,"done",flush=True)
        json.dump(res,open(os.path.join(OUT,(os.environ.get("RAWOUT","rawsample.json"))),"w"),indent=1)
