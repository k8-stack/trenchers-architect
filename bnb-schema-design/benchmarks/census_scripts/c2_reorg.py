"""Census 2: finality lag + reorg sampling. Every cycle: latest, finalized, and a recheck of a head seen >=N blocks ago.
Usage: c2_reorg.py <minutes> ; writes OUT/c2_reorg.json. ~3 calls per cycle."""
import json, sys, time, collections
from common import *
minutes = float(sys.argv[1]) if len(sys.argv) > 1 else 20
RECHECK_AFTER = 30      # blocks
seen = {}               # number -> (hash, parent, t_seen)
pending = collections.deque()
lag_blocks, lag_s, rows = [], [], []
reorgs, parent_breaks, rechecks, new_heads = [], [], 0, 0
fin_hist = []
t_end = time.time() + minutes * 60
while time.time() < t_end:
    L = rpc("eth_getBlockByNumber", ["latest", False]); n = hx(L["number"]); h = L["hash"]; p = L["parentHash"]
    F = rpc("eth_getBlockByNumber", ["finalized", False]); fn = hx(F["number"])
    lag_blocks.append(n - fn); lag_s.append(hx(L["timestamp"]) - hx(F["timestamp"])); fin_hist.append((time.time(), fn))
    if n not in seen:
        new_heads += 1
        if (n - 1) in seen and seen[n - 1][0] != p:
            parent_breaks.append({"at": n, "seen_parent_hash": seen[n-1][0], "new_parent": p})
        seen[n] = (h, p, time.time()); pending.append(n)
    elif seen[n][0] != h:
        reorgs.append({"kind": "same-height head replaced at poll", "number": n, "old": seen[n][0], "new": h})
        seen[n] = (h, p, time.time())
    # recheck oldest pending that is old enough
    while pending and pending[0] <= n - RECHECK_AFTER:
        m = pending.popleft(); B = rpc("eth_getBlockByNumber", [hex(m), False]); rechecks += 1
        if B["hash"] != seen[m][0]:
            reorgs.append({"kind": "head later replaced", "number": m, "seen": seen[m][0], "canonical": B["hash"], "depth_blocks_at_recheck": n - m})
        break
out = {"minutes": minutes, "cycles": len(lag_blocks), "distinct_heads_seen": new_heads, "rechecks": rechecks,
       "reorgs": reorgs, "parent_breaks": parent_breaks,
       "latest_minus_finalized_blocks": {"min": min(lag_blocks), "median": sorted(lag_blocks)[len(lag_blocks)//2], "p95": sorted(lag_blocks)[int(len(lag_blocks)*.95)], "max": max(lag_blocks)},
       "latest_minus_finalized_seconds": {"min": min(lag_s), "median": sorted(lag_s)[len(lag_s)//2], "max": max(lag_s)},
       "finalized_first": fin_hist[0], "finalized_last": fin_hist[-1], "calls": calls_made()}
json.dump(out, open(OUT + "/c2_reorg.json", "w"), indent=1); print(json.dumps(out, indent=1))
