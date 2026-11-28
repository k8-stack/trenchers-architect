import json, sys, os, time, random, threading, datetime, gzip
from concurrent.futures import ThreadPoolExecutor
import rpc
from topics import T, NAME
OUT=os.environ.get("OUT","/tmp/claude-1000/-home-anand-TrenchersAI/64c32c04-ec3b-4d5a-99f1-f8f342daf754/scratchpad/phase2/data")
os.makedirs(OUT,exist_ok=True)
LABELS=json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)),"pass1_labels.json")))
SWAPT={T["v2_swap"]:"v2",T["v3_swap"]:"v3",T["v4_swap"]:"v4",T["aero_swap"]:"aero"}
CREATET={T[k]:k for k in("v2_paircreated","v3_poolcreated","v4_initialize","aero_poolcreated","slip_poolcreated","zora_coincreated_v4","zora_creatorcoin_created","clanker_v4_tokencreated","rwa_launched","doppler_create")}
def addr(t): return "0x"+t[-40:]
def process(n):
    rb=rpc.call("eth_getBlockReceipts",[hex(n)])
    bb=rpc.block(n,True)
    if "result" not in rb or rb["result"] is None or "result" not in bb or bb["result"] is None:
        return {"n":n,"err":str(rb.get("error"))[:60]+"|"+str(bb.get("error"))[:60]}
    recs=rb["result"]; blk=bb["result"]; txs=blk["transactions"]
    rec={"n":n,"ts":int(blk["timestamp"],16),"hash":blk["hash"],"parent":blk["parentHash"],"ntx":len(txs),
         "gas_used":int(blk["gasUsed"],16),"gas_limit":int(blk["gasLimit"],16),"size":int(blk.get("size","0x0"),16),
         "base_fee":int(blk.get("baseFeePerGas","0x0"),16),"r_bytes":rb["bytes"],"r_ms":round(rb["ms"]),"b_bytes":bb["bytes"],"b_ms":round(bb["ms"]),"rurl":rb["url"][-12:]}
    types={};failed=0;creates=0;inp=0
    for t in txs:
        types[t.get("type","?")]=types.get(t.get("type","?"),0)+1
        if t.get("to") is None: creates+=1
        inp+=(len(t.get("input","0x"))-2)//2
    rec["types"]=types;rec["creates"]=creates;rec["input_bytes"]=inp
    fields=set();l1fee=0;l1gas=0;l2fee=0;n_l1=0;ndep=0;l1_zero=0
    nlogs=0;lb_td=0;lb_full=0;tc={};swaps=[];xfer={};launch={};created=[];addr_ev={}
    txmap={t["hash"]:t for t in txs}
    for r in recs:
        for k in r: fields.add(k)
        if r.get("status")=="0x0": failed+=1
        gu=int(r["gasUsed"],16); egp=int(r.get("effectiveGasPrice","0x0"),16)
        l2fee+=gu*egp
        if r.get("type")=="0x7e": ndep+=1
        if "l1Fee" in r and r["l1Fee"] is not None:
            f=int(r["l1Fee"],16); l1fee+=f; n_l1+=1
            if f==0: l1_zero+=1
            l1gas+=int(r.get("l1GasUsed","0x0"),16)
        tfrom=r["from"]; tto=r.get("to")
        for lg in r["logs"]:
            nlogs+=1; tp=lg["topics"]; d=(len(lg["data"])-2)//2
            lb_td+=32*len(tp)+d; lb_full+=20+32*len(tp)+d
            t0=tp[0] if tp else "none"; key=t0+":"+str(len(tp)) 
            tc[key]=tc.get(key,0)+1
            a=lg["address"].lower()
            if a in LABELS:
                k=LABELS[a]+"|"+t0; launch[k]=launch.get(k,0)+1
            if t0 in SWAPT:
                kind=SWAPT[t0]
                if kind=="v4" and len(tp)<3: kind="v4?"
                swaps.append([kind,a,tp[1] if len(tp)>1 else "",tp[2] if len(tp)>2 else "",tfrom.lower(),tto.lower() if tto else None,int(r["transactionIndex"],16),int(lg["logIndex"],16)])
                ae=addr_ev.setdefault(kind,{}); ae[a]=ae.get(a,0)+1
            elif t0==T["erc20_transfer"] and len(tp)==3:
                xfer[a]=xfer.get(a,0)+1
            if t0 in CREATET:
                created.append([CREATET[t0],a,[x for x in tp[1:]],lg["data"][:2+64*6]])
    rec.update({"nlogs":nlogs,"log_bytes_td":lb_td,"log_bytes_full":lb_full,"failed":failed,"l1_fields":sorted(fields),
                "l1_fee":l1fee,"l1_gas":l1gas,"l2_fee":l2fee,"n_l1":n_l1,"l1_zero":l1_zero,"ndeposit":ndep,"tc":tc,"swaps":swaps,
                "xfer":xfer,"launch":launch,"created":created})
    return rec
def run_blocks(blocks,fname,workers=3):
    path=os.path.join(OUT,fname)
    done=set()
    if os.path.exists(path):
        for l in open(path):
            try: done.add(json.loads(l)["n"])
            except: pass
    todo=[b for b in blocks if b not in done]
    print(fname,"todo",len(todo),"done",len(done),flush=True)
    lock=threading.Lock(); f=open(path,"a"); cnt=[0]
    def work(n):
        r=process(n)
        with lock:
            f.write(json.dumps(r,separators=(",",":"))+"\n"); f.flush(); cnt[0]+=1
            if cnt[0]%100==0: print(fname,cnt[0],"/",len(todo),time.strftime("%H:%M:%S"),rpc.STATS["req"],rpc.STATS["429"],flush=True)
    with ThreadPoolExecutor(workers) as ex: list(ex.map(work,todo))
    f.close()
def block_ts(n):
    r=rpc.block(n,False); return int(r["result"]["timestamp"],16)
def block_at(T0,H,TH,lo=40000000):
    """first block with timestamp >= T0; bracket + interpolation/bisect (block time changed 2s->0.2s)"""
    tlo=block_ts(lo); thi=TH; hi=H
    it=0
    while hi-lo>1:
        it+=1
        if it%2==1 and thi>tlo:
            g=lo+int((T0-tlo)/(thi-tlo)*(hi-lo)); g=min(max(g,lo+1),hi-1)
        else: g=(lo+hi)//2
        t=block_ts(g)
        if t>=T0: hi,thi=g,t
        else: lo,tlo=g,t
    return hi
if __name__=="__main__":
    stage=sys.argv[1]
    H=rpc.head()-300; TH=block_ts(H)
    print("head-300",H,TH,flush=True)
    if stage=="days":
        midnight=(TH//86400)*86400
        days=[midnight-86400*k for k in range(30,0,-1)]  # 30 complete UTC days before today
        bounds={}
        bp=os.path.join(OUT,"day_bounds.json")
        if os.path.exists(bp): bounds=json.load(open(bp))
        prev=40000000
        for d in days+[midnight]:
            if str(d) in bounds: prev=bounds[str(d)]; continue
            bounds[str(d)]=block_at(d,H,TH,lo=prev); prev=bounds[str(d)]; print("bound",d,bounds[str(d)],flush=True)
            json.dump(bounds,open(bp,"w"))
        rnd=random.Random(20261125)
        per=int(os.environ.get("PER_DAY","50")); blocks=[]
        for d in days:
            a=bounds[str(d)]; b=bounds[str(d+86400)]; w=(b-a)/per
            for i in range(per): blocks.append(int(a+i*w+rnd.random()*w))
        rnd.shuffle(blocks)
        run_blocks(blocks,"days.jsonl")
    elif stage=="runs":
        bounds=json.load(open(os.path.join(OUT,"day_bounds.json")))
        recs=[json.loads(l) for l in open(os.path.join(OUT,"days.jsonl"))]
        recs=[r for r in recs if "ts" in r]
        byh={}
        for r in recs: byh.setdefault((r["ts"]%86400)//3600,[]).append(r["ntx"])
        avg={h:sum(v)/len(v) for h,v in byh.items()}
        peak=max(avg,key=avg.get); quiet=min(avg,key=avg.get)
        print("hour avg tx",{h:round(v,1) for h,v in sorted(avg.items())},"peak",peak,"quiet",quiet,flush=True)
        days=sorted(int(k) for k in bounds)[:-1]
        def dow(d): return datetime.datetime.utcfromtimestamp(d).weekday()
        wk=[d for d in days if dow(d)<5][-1]; we=[d for d in days if dow(d)>=5][-1]
        plan=[("peak_weekday",wk,peak),("peak_weekend",we,peak),("quiet_weekday",wk,quiet),("quiet_weekend",we,quiet)]
        meta={}
        for name,d,h in plan:
            start=block_at(d+h*3600+1200,H,TH)  # 20 min into the hour
            meta[name]={"day":d,"hour":h,"start":start}
            json.dump(meta,open(os.path.join(OUT,"runs_meta.json"),"w"))
            run_blocks(list(range(start,start+1000)),"run_%s.jsonl"%name)
    elif stage=="history":
        rnd=random.Random(7); pts=[]
        for i in range(1,33):
            c=int(H*i/32)-1000; c=max(c,1000)
            s=c+rnd.randint(0,40000) if i<32 else H-100000
            pts+= list(range(s,s+12))
        run_blocks(pts,"history.jsonl")
    print("STATS",rpc.STATS,flush=True)
