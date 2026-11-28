"""Polite JSON-RPC client. stdlib only. Per-endpoint rate limit, 429 backoff, fallback.
Never prints URLs with keys (only public endpoints are configured)."""
import json, time, threading, urllib.request, urllib.error, os
PRIMARY="https://mainnet.base.org"; FALLBACK="https://base-rpc.publicnode.com"
MAXRPS=float(os.environ.get("MAXRPS","3.0"))
_lock=threading.Lock(); _last={}; _cool={}
STATS={"req":0,"429":0,"err":0,"bytes":0,"by":{}}
def _wait(u):
    with _lock:
        now=time.time(); t=max(now,_last.get(u,0)+1.0/MAXRPS); _last[u]=t
    d=t-now
    if d>0: time.sleep(d)
def call(method, params, prefer=None, retries=8, timeout=60, only=None):
    body=json.dumps({"jsonrpc":"2.0","id":1,"method":method,"params":params}).encode()
    back=1.0; last_err=None
    for a in range(retries):
        order=[only] if only else ([prefer] if prefer else [PRIMARY,FALLBACK])
        if not only and not prefer:
            # use primary unless cooling down
            u=PRIMARY if time.time()>=_cool.get(PRIMARY,0) else FALLBACK
        else: u=order[0]
        _wait(u); t0=time.time()
        try:
            req=urllib.request.Request(u,body,{"Content-Type":"application/json","User-Agent":"base-workload-measure/1.0"})
            raw=urllib.request.urlopen(req,timeout=timeout).read()
            dt=time.time()-t0
            STATS["req"]+=1; STATS["bytes"]+=len(raw); STATS["by"][u]=STATS["by"].get(u,0)+1
            j=json.loads(raw)
            if "error" in j:
                msg=str(j["error"]).lower(); last_err=j["error"]
                if "limit" in msg or "rate" in msg or "429" in msg:
                    STATS["429"]+=1; _cool[u]=time.time()+10*back; time.sleep(min(back,5)); back=min(back*2,30); continue
                return {"error":j["error"],"ms":dt*1000,"bytes":len(raw),"url":u}
            return {"result":j["result"],"ms":dt*1000,"bytes":len(raw),"url":u}
        except urllib.error.HTTPError as e:
            last_err=e.code
            if e.code==429: STATS["429"]+=1; _cool[u]=time.time()+10*back
            else: STATS["err"]+=1
            time.sleep(min(back,5)); back=min(back*2,30)
        except Exception as e:
            last_err=str(e)[:80]; STATS["err"]+=1; time.sleep(min(back,5)); back=min(back*2,30)
    return {"error":"exhausted:"+str(last_err),"ms":0,"bytes":0,"url":None}
def head(): return int(call("eth_blockNumber",[])["result"],16)
def block(n,full=False,**k):
    return call("eth_getBlockByNumber",[n if isinstance(n,str) else hex(n),full],**k)
