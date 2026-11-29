"""Census 1: block rate now (24h), day boundaries, history milestones. ~400 RPC calls."""
import json, sys
from common import *
def blk(n):
    b = rpc("eth_getBlockByNumber", [hex(n) if isinstance(n, int) else n, False]); return b
def ts(b): return hx(b["timestamp"])
def ms(b): return hx(b["milliTimestamp"]) if "milliTimestamp" in b else ts(b) * 1000
def find_ts(target, lo, hi):
    """first block with timestamp >= target"""
    while lo < hi:
        mid = (lo + hi) // 2
        if ts(blk(mid)) >= target: hi = mid
        else: lo = mid + 1
    return lo
head = blk("latest"); H = hx(head["number"]); T = ts(head)
res = {"head": H, "head_ts": T, "head_ms": ms(head)}
# 24h ago
b24 = find_ts(T - 86400, max(0, H - 400000), H)
res["block_24h_ago"] = b24; res["blocks_last_24h"] = H - b24
res["span_s"] = T - ts(blk(b24))
res["blocks_per_s_24h"] = (H - b24) / res["span_s"]
# hourly blocks over last 24h (25 boundaries)
hours = []
prev = b24
for h in range(1, 25):
    t = T - 86400 + h * 3600
    n = find_ts(t, prev, H)
    hours.append({"hour_end_ts": t, "blocks": n - prev}); prev = n
res["hourly_blocks"] = hours
# recent ms-resolution block interval (last 2000 blocks, ends at head)
a = blk(H - 2000); res["recent_2000_block_s"] = (ms(head) - ms(a)) / 1000 / 2000
# day 2026-11-24 UTC
import calendar
d0 = calendar.timegm((2026, 11, 24, 0, 0, 0)); d1 = d0 + 86400
s = find_ts(d0, max(0, H - 700000), H); e = find_ts(d1, s, H)
res["day"] = {"date": "2026-11-24", "start_block": s, "end_block_excl": e, "blocks": e - s}
json.dump(res, open(OUT + "/c1_blockrate.json", "w"), indent=1)
print(json.dumps({k: v for k, v in res.items() if k != "hourly_blocks"}, indent=1)); print("calls", calls_made())
