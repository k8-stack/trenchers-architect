import json, time, heapq, os, sys
import rpc
OUT=os.environ.get("OUT","data"); os.makedirs(OUT,exist_ok=True)
log=open(os.path.join(OUT,"reorg.jsonl"),"a")
def w(o): log.write(json.dumps(o,separators=(",",":"))+"\n"); log.flush()
def hdr(tag,url=None):
    r=rpc.block(tag,False,**({"only":url} if url else {}))
    if r.get("result"): 
        x=r["result"]; return int(x["number"],16),x["hash"],x["parentHash"],int(x["timestamp"],16)
    return None
T0=time.time(); q=[]; seq=0
def push(t,item):
    global seq; seq+=1; heapq.heappush(q,(t,seq,item))
ROUNDS=5; GAP=200; BLOCKS=40
for r in range(ROUNDS): push(T0+r*GAP,("round",r))
for k in range(20): push(T0+k*30,("tags",k))
first={}
while q:
    t,_,it=heapq.heappop(q)
    d=t-time.time()
    if d>0: time.sleep(d)
    if it[0]=="round":
        h=rpc.head()-1
        for n in range(h,h-BLOCKS,-1):
            x=hdr(n)
            if not x: continue
            now=time.time(); first[n]=(x[1],x[2],now)
            w({"k":"first","n":n,"hash":x[1],"parent":x[2],"ts":x[3],"seen":now,"head_at_seen":h})
            for dt,url in ((30,None),(300,None),(300,rpc.FALLBACK),(1800,None)):
                push(now+dt,("chk",n,dt,url))
    elif it[0]=="chk":
        _,n,dt,url=it
        x=hdr(n,url)
        h0,p0,_=first[n]
        w({"k":"chk","n":n,"dt":dt,"src":(url or rpc.PRIMARY)[-14:],"same":(x is not None and x[1]==h0),"hash":x[1] if x else None,"parent":x[2] if x else None,"seen_late":time.time()-(first[n][2]+dt)})
    elif it[0]=="tags":
        lat=hdr("latest"); s=hdr("safe"); f=hdr("finalized")
        w({"k":"tags","t":time.time(),"latest":lat and [lat[0],lat[3]],"safe":s and [s[0],s[3]],"final":f and [f[0],f[3]]})
print("done",rpc.STATS)
