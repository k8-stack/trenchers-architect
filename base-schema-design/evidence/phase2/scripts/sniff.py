# Poll the unsafe head fast (publicnode, 'latest'), remember hash per height, and re-read each height 30 s later from mainnet.base.org.
import json, time, os, heapq, rpc
OUT=os.environ.get("OUT","data"); DUR=float(os.environ.get("DUR","600"))
f=open(os.path.join(OUT,"sniff.jsonl"),"a")
def w(o): f.write(json.dumps(o,separators=(",",":"))+"\n"); f.flush()
seen={}  # n -> list of (t,hash,parent)
due=[]
t0=time.time(); polls=0
import threading
lock=threading.Lock()
def poller():
    global polls
    while time.time()-t0<DUR:
        r=rpc.call("eth_getBlockByNumber",["latest",False],only=rpc.FALLBACK)
        t=time.time()
        if r.get("result"):
            x=r["result"]; n=int(x["number"],16); polls+=1
            with lock:
                lst=seen.setdefault(n,[])
                if not any(e[1]==x["hash"] for e in lst):
                    lst.append((t,x["hash"],x["parentHash"],int(x["timestamp"],16)))
                    if len(lst)==1: heapq.heappush(due,(t+30,n))
                    else: w({"k":"head_hash_changed_between_polls","n":n,"hashes":[e[1] for e in lst]})
def checker():
    while True:
        with lock: item=due[0] if due else None
        if item is None:
            if time.time()-t0>DUR+5: return
            time.sleep(0.5); continue
        t,n=item
        d=t-time.time()
        if d>0: time.sleep(d); 
        with lock: heapq.heappop(due)
        r=rpc.call("eth_getBlockByNumber",[hex(n),False],only=rpc.PRIMARY)
        if r.get("result"):
            h=r["result"]["hash"]
            with lock: first=seen[n][0]
            w({"k":"chk","n":n,"same":h==first[1],"first_hash":first[1],"now_hash":h,"first_seen_age_s":round(first[0]-first[3],2),"multi":len(seen[n])})
th=threading.Thread(target=poller); th.start()
checker(); th.join()
print("polls",polls,"unique heights",len(seen),rpc.STATS)
