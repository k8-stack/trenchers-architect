# Reorg watch (BR-07): every 2 s record (number, hash) of new head blocks from the public RPC; re-read each block's hash
# 30 s, 5 min and 30 min later and log any replaced block. Runs for DURATION seconds. Read-only. stdlib only.
import json, time, urllib.request, sys
RPC = "https://mainnet.base.org"; DURATION = int(sys.argv[1]) if len(sys.argv) > 1 else 21600
OUT = sys.argv[2] if len(sys.argv) > 2 else "reorg_watch.jsonl"
def call(m, p):
    for i in range(5):
        try:
            r = urllib.request.Request(RPC, json.dumps({"jsonrpc":"2.0","id":1,"method":m,"params":p}).encode(), {"content-type":"application/json","User-Agent":"base-reorg-watch/1.0"})
            return json.load(urllib.request.urlopen(r, timeout=15))["result"]
        except Exception:
            time.sleep(1 + i)
    return None
seen = {}; checks = {}; start = time.time(); last = None; stats = {"blocks":0,"rechecks":0,"replaced":0}
f = open(OUT, "a")
while time.time() - start < DURATION:
    h = call("eth_blockNumber", [])
    if h:
        n = int(h, 16)
        lo = n if last is None else last + 1
        for b in range(max(lo, n - 20), n + 1):
            blk = call("eth_getBlockByNumber", [hex(b), False])
            if blk:
                seen[b] = blk["hash"]; stats["blocks"] += 1
                for d in (30, 300, 1800): checks.setdefault(time.time() + d, []).append((b, d))
        last = n
    now = time.time()
    for t in sorted([t for t in checks if t <= now])[:40]:
        for b, d in checks.pop(t):
            blk = call("eth_getBlockByNumber", [hex(b), False]); stats["rechecks"] += 1
            if blk and blk["hash"] != seen.get(b):
                stats["replaced"] += 1
                f.write(json.dumps({"event":"replaced","block":b,"after_s":d,"old":seen.get(b),"new":blk["hash"],"t":now}) + "\n"); f.flush()
    loops = globals().get("loops", 0) + 1; globals()["loops"] = loops
    if loops % 60 == 0:
        f.write(json.dumps({"event":"progress","t":now, **stats}) + "\n"); f.flush()
    if stats["blocks"] == 0 and time.time() - start > 300:
        f.write(json.dumps({"event":"error","why":"no blocks read in 5 min","t":time.time()}) + "\n"); f.close(); sys.exit(2)
    time.sleep(2)
f.write(json.dumps({"event":"done","t":time.time(), **stats}) + "\n"); f.close()
