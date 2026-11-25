import json, glob, collections

t = json.load(open("/tmp/r05/targeted.json"))
L = "0x0000ffffbe8efe702c8703ae3477ff5de3d319c0"
F = "0x000000e200088d55c39a11f609e5f667729ad49b"
for a in (L, F):
    for r in t[a]["rows"]:
        if r["full"] == "uniswap":
            print(a[:10], r["block"], r["tx"], "to", r["to"], "hooks", r["hooks"][:10], "fee", r["fee"], "ts", r["ts"], r["ev_emit"])
print(collections.Counter((r["fee"], r["ts"]) for a in (L, F) for r in t[a]["rows"] if r["full"] == "pools-instant"))
R = {}
for f in glob.glob("/tmp/r05/random_*.json"):
    R.update(json.load(open(f)))
rr = [r for v in R.values() for r in v["rows"]]
tp = set(r["pool"] for v in t.values() for r in v["rows"])
rp = set(r["pool"] for r in rr)
print("targeted", len(tp), "random", len(rp), "overlap", len(tp & rp), "union", len(tp | rp))
# random: launcher-in-to-only cases
n = 0
for r in rr + [r for v in t.values() for r in v["rows"]]:
    if r["archive"] != r["archive_no_to"]:
        n += 1
print("rows where `to` changes the archive answer:", n)
print("random pools-instant blocks", min(r["block"] for r in rr if r["full"] == "pools-instant"), max(r["block"] for r in rr if r["full"] == "pools-instant"))
print("random long blocks", min(r["block"] for r in rr if r["full"] == "long-xyz"), max(r["block"] for r in rr if r["full"] == "long-xyz"))
print("hookless non-pools 2500/25 named uniswap in random:", sum(1 for r in rr if r["full"] == "uniswap" and r["fee"] == 2500 and r["ts"] == 25))
print("clanker hooks:", collections.Counter(r["hooks"] for r in rr + t["0xd3f2cc1731b7fd17f28798835c2e02f0a1839a94"]["rows"] if r["full"] == "clanker").most_common(6))
print("letscash unknown hooks:", collections.Counter(r["hooks"] for r in rr + t["0x5bd1fbe78a78fe8236fa00cf48fbeba74ae34661"]["rows"] if r["full"] == "letscash" and r["hook_only"] == "unknown").most_common(6))
