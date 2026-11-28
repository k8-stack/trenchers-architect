"""Census 4: block-time history (timestamp every 1M blocks, then bisect regime changes) and per-height volume samples.
Part A: ts at heights 0,1M,...; B: rate changes refined; C: 20 random blocks within +-50k of heights -> tx/block, logs/block, receipts JSON bytes."""
import json, random, sys
from common import *
head = hx(rpc("eth_blockNumber", []))
def ts(n): return hx(rpc("eth_getBlockByNumber", [hex(n), False])["timestamp"])
res = {"head": head}
hs = list(range(0, head, 1_000_000)) + [head]
T = {h: ts(h) for h in hs}
seg = []
for a, b in zip(hs, hs[1:]): seg.append({"from": a, "to": b, "ts_from": T[a], "avg_block_s": (T[b] - T[a]) / (b - a)})
res["segments_1M"] = seg
res["genesis_ts"] = T[0]
# refine regime changes: segments whose avg differs by >15% from previous
def rate(a, b): return (ts(b) - ts(a)) / (b - a)
changes = []
for p, c in zip(seg, seg[1:]):
    if abs(c["avg_block_s"] - p["avg_block_s"]) / p["avg_block_s"] > 0.12: changes.append((p["from"], c["to"], p["avg_block_s"], c["avg_block_s"]))
res["coarse_changes"] = changes
refined = []
for lo, hi, ra, rb in changes:
    # bisect: first height where local rate (over 2000 blocks) is closer to rb than ra
    a, b = lo, hi
    mid_t = (ra + rb) / 2
    while b - a > 20000:
        m = (a + b) // 2
        r = (ts(m + 2000) - ts(m)) / 2000
        if (ra > rb and r > mid_t) or (ra < rb and r < mid_t): a = m
        else: b = m
    refined.append({"approx_block": (a + b) // 2, "ts": ts((a + b) // 2), "before_s": ra, "after_s": rb})
res["refined_changes"] = refined
json.dump(res, open(OUT + "/c4_history_blocktime.json", "w"), indent=1)
print(json.dumps(res["refined_changes"], indent=1), "calls", calls_made())
