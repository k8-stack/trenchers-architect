"""Census 11: (a) 300 random headers from the last 24h: difficulty (in-turn 2 / out-of-turn 1), sha3Uncles, distinct miners, gas used/limit, block size;
(b) hash-chain continuity check on 600 consecutive blocks (parentHash == previous hash); (c) refine block-time regime changes to ~100 blocks."""
import json, random
from common import *
random.seed(3)
c1 = json.load(open(OUT + "/c1_blockrate.json")); H = c1["head"]
def blk(n): return rpc("eth_getBlockByNumber", [hex(n), False])
res = {}
diff = {}; miners = {}; unc = set(); gu = []; gl = set(); sz = []
for _ in range(300):
    b = blk(random.randrange(c1["block_24h_ago"], H - 100))
    diff[hx(b["difficulty"])] = diff.get(hx(b["difficulty"]), 0) + 1; miners[b["miner"]] = miners.get(b["miner"], 0) + 1; unc.add(b["sha3Uncles"]); gu.append(hx(b["gasUsed"])); gl.add(hx(b["gasLimit"])); sz.append(hx(b["size"]))
    res_uncles = len(b.get("uncles", []))
res["headers"] = {"n": 300, "difficulty_counts": diff, "distinct_sha3Uncles": sorted(unc), "distinct_miners_in_300": len(miners), "gas_limit_values": sorted(gl),
                  "avg_gas_used": sum(gu) / len(gu), "avg_block_size_B": sum(sz) / len(sz), "max_block_size_B": max(sz), "top_miner_share": max(miners.values()) / 300}
# hash chain continuity: 600 consecutive blocks ending 3000 blocks behind head
end = H - 3000; prev = None; breaks = 0; n = 0
for b in range(end - 599, end + 1):
    x = blk(b)
    if prev and x["parentHash"] != prev: breaks += 1
    prev = x["hash"]; n += 1
res["chain_continuity"] = {"blocks": n, "parent_hash_breaks": breaks}
# fork refinement
bt = json.load(open(OUT + "/c4_history_blocktime.json"))
def ts(n): return hx(blk(n)["timestamp"])
ref = []
for c in bt["refined_changes"][1:]:
    a, b = c["approx_block"] - 20000, c["approx_block"] + 20000; mid = (c["before_s"] + c["after_s"]) / 2
    while b - a > 200:
        m = (a + b) // 2; r = (ts(m + 200) - ts(m)) / 200
        if (c["before_s"] > c["after_s"] and r > mid) or (c["before_s"] < c["after_s"] and r < mid): a = m
        else: b = m
    ref.append({"first_block_at_new_interval_approx": (a + b) // 2, "ts": ts((a + b) // 2), "before_s": c["before_s"], "after_s": c["after_s"]})
res["fork_refined"] = ref
json.dump(res, open(OUT + "/c11_headers_forks.json", "w"), indent=1); print(json.dumps(res, indent=1)); print("calls", calls_made())
