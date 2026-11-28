"""Census 8: resolve the top swap-emitting contracts: factory(), token0(), token1(), symbols, via eth_call at the head. ~5 calls per contract."""
import json, collections, sys
from common import *
a = json.load(open(OUT + "/c7_analysis.json"))
byaddr = collections.defaultdict(lambda: {"sampled": 0, "topics": collections.Counter()})
for r in a["contracts_top"]:
    byaddr[r["address"]]["sampled"] += r["sampled"]; byaddr[r["address"]]["topics"][r["name"]] += r["sampled"]
# contracts_top is truncated at 120 rows; fine for top 60 addresses
top = sorted(byaddr.items(), key=lambda kv: -kv[1]["sampled"])[:int(sys.argv[1]) if len(sys.argv) > 1 else 60]
def call(to, data):
    try: return rpc("eth_call", [{"to": to, "data": data}, "latest"], retries=2)
    except Exception: return None
def addr(x): return "0x" + x[-40:] if x and len(x) >= 66 else None
def sym(t):
    r = call(t, "0x95d89b41")
    if not r or len(r) < 130: return None
    try:
        n = int(r[130:194], 16); return bytes.fromhex(r[194:194 + 2 * n]).decode(errors="replace")
    except Exception: 
        try: return bytes.fromhex(r[2:66]).rstrip(b"\0").decode(errors="replace")
        except Exception: return None
out = []
for ad, v in top:
    row = {"address": ad, "sampled_swap_events": v["sampled"], "topics": dict(v["topics"])}
    row["factory"] = addr(call(ad, "0xc45a0155")); t0 = addr(call(ad, "0x0dfe1681")); t1 = addr(call(ad, "0xd21220a7"))
    row["token0"], row["token1"] = t0, t1
    if t0: row["sym0"] = sym(t0)
    if t1: row["sym1"] = sym(t1)
    if not row["factory"] and not t0:
        nm = call(ad, "0x06fdde03")
        if nm and len(nm) > 130:
            try: row["name"] = bytes.fromhex(nm[194:194 + 2 * int(nm[130:194], 16)]).decode(errors="replace")
            except Exception: pass
    out.append(row); print(ad, row["factory"], row.get("sym0"), row.get("sym1"), row.get("name"), flush=True)
json.dump(out, open(OUT + "/c8_resolved.json", "w"), indent=1)
