"""Census 5 (NOT USABLE on the public RPC): exact per-day counts via eth_getLogs. bsc-dataseed.bnbchain.org answers every eth_getLogs (even 1 block, address+topic) with -32005 limit exceeded, measured 2026-11-25. Kept as evidence; launch counts come from the receipt sample (c3/c7).
Covers launchpad creates and trades and DEX factory creations. Day = 2026-11-24 UTC (blocks from c1)."""
import json, sys, time
from common import *
import urllib.request, gzip
def getlogs(addr, t0, a, b):
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "eth_getLogs", "params": [{"fromBlock": hex(a), "toBlock": hex(b), "address": addr, "topics": [t0]}]}).encode()
    for i in range(5):
        LIM.wait()
        try:
            req = urllib.request.Request(RPC, body, {"content-type": "application/json", "accept-encoding": "gzip", "user-agent": "bnb-census/1"})
            with urllib.request.urlopen(req, timeout=60) as r:
                raw = r.read()
                if r.headers.get("content-encoding") == "gzip": raw = gzip.decompress(raw)
            j = json.loads(raw)
        except Exception: time.sleep(1 + i); continue
        if "error" in j:
            m = str(j["error"])
            if "limit" in m or "range" in m or "10000" in m or "exceed" in m: return None
            time.sleep(1 + i); continue
        return j["result"]
    return None
def count(addr, t0, a, b, keep=False):
    total = 0; kept = []
    step = 20000; cur = a
    while cur < b:
        end = min(b - 1, cur + step - 1)
        r = getlogs(addr, t0, cur, end)
        if r is None:
            if step <= 250: raise RuntimeError(f"cannot fetch {addr} {cur}")
            step //= 2; continue
        total += len(r)
        if keep: kept += r
        cur = end + 1
    return total, kept
c1 = json.load(open(OUT + "/c1_blockrate.json")); S, E = c1["day"]["start_block"], c1["day"]["end_block_excl"]
T = {
 "fourmeme_TokenCreate": ("0x5c952063c7fc8610ffdb798152d69f0b9550762b", "0x396d5e902b675b032348d3d2e9517ee8f0c4a926603fbc075d3d282ff00cad20"),
 "fourmeme_TokenPurchase": ("0x5c952063c7fc8610ffdb798152d69f0b9550762b", "0x7db52723a3b2cdd6164364b3b766e65e540d7be48ffa89582956d8eaebe62942"),
 "fourmeme_TokenSale": ("0x5c952063c7fc8610ffdb798152d69f0b9550762b", "0x0a5575b3648bae2210cee56bf33254cc1ddfbc7bf637c0af2ac18b14fb1bae19"),
 "fourmeme_TradeStop(graduation)": ("0x5c952063c7fc8610ffdb798152d69f0b9550762b", "0x8f9ab4bd7eff0d085f91575d50cd83f97aa5258e24ded7630d4fd6739e857132"),
 "flap_TokenCreated": ("0xe2ce6ab80874fa9fa2aae65d277dd6b8e65c9de0", "0x504e7f360b2e5fe33cbaaae4c593bc55305328341bf79009e43e0e3b7f699603"),
 "flap_TokenBought": ("0xe2ce6ab80874fa9fa2aae65d277dd6b8e65c9de0", "0xa800a2038683844fac66747f771bfdfae862eb28b16bcfa387afa9fbacce8ff7"),
 "flap_TokenSold": ("0xe2ce6ab80874fa9fa2aae65d277dd6b8e65c9de0", "0x03a4693e592f5e75dc7c136acb39b146d2b4966c0e509c34f362dee02b3b861a"),
 "flap_LaunchedToDEX": ("0xe2ce6ab80874fa9fa2aae65d277dd6b8e65c9de0", "0x6e4f47630b8745b8cacbd44f42a8a33e7eea7cc08ef22fc7630f4f385784ff7d"),
 "pancake_v2_PairCreated": ("0xca143ce32fe78f1f7019d7d551a6402fc5350c73", topic("PairCreated(address,address,address,uint256)")),
 "pancake_v3_PoolCreated": ("0x0bfbcf9fa4f9c56b0f40a671ad40e0805a091865", topic("PoolCreated(address,address,uint24,int24,address)")),
 "uniswap_v3_PoolCreated": ("0xdb1d10011ad0ff90774d0c6bb92e5c5c8b4461f7", topic("PoolCreated(address,address,uint24,int24,address)")),
 "uniswap_v2_PairCreated": ("0x8909dc15e40173ff4699343b6eb8132c65e18ec6", topic("PairCreated(address,address,address,uint256)")),
 "openfour_core_topic_7dae": ("0xebe7b6c1089d9f72ad07f34e36d898e44e5e27f3", "0x7dae4dcd1b20eb0445e7cc1d02b3e2e7f32fa63081a0e764732c269f2b8f228f"),
 "openfour_core_topic_8728": ("0xebe7b6c1089d9f72ad07f34e36d898e44e5e27f3", "0x8728ba77a8dc0cbf185f23fe65b61fc658a37975e027062c3114394222a10f3f"),
 "openfour_core_topic_147a": ("0xebe7b6c1089d9f72ad07f34e36d898e44e5e27f3", "0x147a4684ffc452d571b9faa729585d977e7c7caf3f0eb09bcc430ca605e0f8ff"),
}
only = sys.argv[1:] 
res = {}
try: res = json.load(open(OUT + "/c5_launches.json"))
except Exception: pass
for k, (a, t) in T.items():
    if only and k not in only: continue
    if k in res: continue
    n, kept = count(a, t, S, E, keep=(k == "fourmeme_TokenCreate" or k.endswith("Created")))
    res[k] = {"count": n}
    if kept and ("Token" in k):
        # distinct token addresses in data word 0..: store first 4 words of data of the first rows for decode checks
        res[k]["sample_data"] = [x["data"][:2 + 64 * 4] for x in kept[:3]]
    if k in ("fourmeme_TokenCreate",): res[k]["blocks_with_create"] = len({x["blockNumber"] for x in kept})
    print(k, n, "calls", calls_made(), flush=True)
    json.dump(res, open(OUT + "/c5_launches.json", "w"), indent=1)
