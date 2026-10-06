# Per-slot processed -> confirmed delay, public RPC. slotsUpdatesSubscribe if allowed; else poll getSlot.
import asyncio, json, time, sys, statistics, urllib.request
import websockets
URL="https://api.mainnet-beta.solana.com"; WS="wss://api.mainnet-beta.solana.com"
DUR=float(sys.argv[1]) if len(sys.argv)>1 else 120
ev={}  # slot -> {type: first_ts}
async def slots_updates():
    try:
        async with websockets.connect(WS, max_size=2**22) as w:
            await w.send(json.dumps({"jsonrpc":"2.0","id":1,"method":"slotsUpdatesSubscribe"}))
            r=json.loads(await w.recv()); print("subscribe:",r, flush=True)
            if "error" in r: return False
            end=time.time()+DUR
            while time.time()<end:
                m=json.loads(await asyncio.wait_for(w.recv(),30))
                v=m.get("params",{}).get("result")
                if not v: continue
                ev.setdefault(v["slot"],{}).setdefault(v["type"],time.time())
            return True
    except Exception as e:
        print("ws error",e); return False
def rpc(method,params):
    req=urllib.request.Request(URL,json.dumps({"jsonrpc":"2.0","id":1,"method":method,"params":params}).encode(),{"Content-Type":"application/json"})
    return json.load(urllib.request.urlopen(req,timeout=5))["result"]
def poll():
    seen={"processed":{}, "confirmed":{}}
    end=time.time()+DUR; last={"processed":0,"confirmed":0}
    while time.time()<end:
        for c in ("processed","confirmed"):
            try: s=rpc("getSlot",[{"commitment":c}])
            except Exception: continue
            t=time.time()
            for x in range(max(last[c]+1, s-5), s+1): seen[c].setdefault(x,t)
            last[c]=max(last[c],s)
        time.sleep(0.15)
    d=[ (seen["confirmed"][s]-seen["processed"][s])*1000 for s in seen["processed"] if s in seen["confirmed"]]
    return d
ok=asyncio.run(slots_updates())
if ok and ev:
    types={}
    for s,e in ev.items():
        for k in e: types[k]=types.get(k,0)+1
    print("slots",len(ev),"update types seen:",types)
    for a in ("firstShredReceived","completed","createdBank","frozen"):
        d=[(e["optimisticConfirmation"]-e[a])*1000 for e in ev.values() if a in e and "optimisticConfirmation" in e]
        if d:
            d.sort(); q=lambda p:d[min(len(d)-1,int(p*len(d)))]
            print(f"{a} -> optimisticConfirmation ms: n={len(d)} p50={q(.5):.0f} p90={q(.9):.0f} p99={q(.99):.0f} max={d[-1]:.0f}")
    dead=[s for s,e in ev.items() if "dead" in e]; print("dead slots:",dead)
    never=[s for s,e in ev.items() if "optimisticConfirmation" not in e and s < max(ev)-200]
    print("seen but never confirmed (older than 200 slots before end):",len(never),{s:sorted(ev[s]) for s in sorted(never)})
else:
    d=sorted(poll()); q=lambda p:d[min(len(d)-1,int(p*len(d)))]
    print(f"poll fallback processed->confirmed ms: n={len(d)} p50={q(.5):.0f} p90={q(.9):.0f} p99={q(.99):.0f} max={d[-1]:.0f}")
