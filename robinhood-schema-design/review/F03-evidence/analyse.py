import json, collections, glob

RULES = ["full", "hook_only", "registry_pass", "archive_no_to", "archive"]
NAMES = {
    "0x1eef016f22a943abc7dd11422edee9d235942104": "long factory",
    "0xeb7c034704ef8dcd2d32324c1545f62fb4ad0862": "doppler airlock",
    "0x0000ffffbe8efe702c8703ae3477ff5de3d319c0": "pools launcher",
    "0x000000e200088d55c39a11f609e5f667729ad49b": "pools token factory",
    "0xbf1ab81f7d534b2cc0da76fcf4d541322bb0e000": "pools cca strategy",
    "0xd3f2cc1731b7fd17f28798835c2e02f0a1839a94": "clanker factory",
    "0x16cf6788b762ee8969744586ed16fc5705140dd7": "klik factory",
    "0x5bd1fbe78a78fe8236fa00cf48fbeba74ae34661": "letscash factory",
}

t = json.load(open("/tmp/r05/targeted.json"))
print("== TARGETED ==")
allrows = []
for addr, v in t.items():
    rows = v["rows"]
    allrows += rows
    print("\n", NAMES[addr], "txs_found", v["txs_found"], "sampled", v["txs_sampled"], "no_init", v["sampled_txs_without_initialize"], "pool rows", len(rows))
    fl = v["logs_per_scanned_folder"]
    nz = {int(k): n for k, n in fl.items() if n}
    print("   scanned folders with logs:", min(nz) if nz else None, "..", max(nz) if nz else None, "total logs in scanned", sum(nz.values()), "folders", len(fl))
    c = collections.Counter(tuple(r[k] for k in RULES) for r in rows)
    for k, n in c.most_common():
        print("   ", n, dict(zip(RULES, k)))
    print("    blocks", min(r["block"] for r in rows) if rows else None, max(r["block"] for r in rows) if rows else None)
    print("    n_init_in_tx", collections.Counter(r["n_init_in_tx"] for r in rows), "status", collections.Counter(r["status"] for r in rows))
    print("    to:", collections.Counter(r["to"] for r in rows).most_common(4))
    print("    ev_emit:", collections.Counter(tuple(r["ev_emit"]) for r in rows).most_common(5))
    print("    logs/tx median", sorted(r["n_logs"] for r in rows)[len(rows) // 2] if rows else None, "archive logs median", sorted(r["n_arch_logs"] for r in rows)[len(rows) // 2] if rows else None)

print("\n== distinct pools in targeted ==")
seen = {}
for r in allrows:
    seen[r["pool"]] = r
rows = list(seen.values())
print(len(rows))
for a, b in [("full", "hook_only"), ("full", "registry_pass"), ("full", "archive_no_to"), ("full", "archive")]:
    c = collections.Counter((r[a], r[b]) for r in rows)
    print(a, "vs", b, "agree", sum(n for (x, y), n in c.items() if x == y), "differ", sum(n for (x, y), n in c.items() if x != y))
    for (x, y), n in sorted(c.items()):
        print("    %-14s -> %-14s %d" % (x, y, n))

print("\n== RANDOM ==")
R = {}
for f in glob.glob("/tmp/r05/random_*.json"):
    R.update({int(k): v for k, v in json.load(open(f)).items()})
print("folders", len(R), "init logs in windows", sum(v["init_logs"] for v in R.values()), "txs", sum(v["init_txs"] for v in R.values()), "sampled txs", sum(v["sampled"] for v in R.values()))
rows = [r for v in R.values() for r in v["rows"]]
print("pool rows", len(rows), "distinct", len(set(r["pool"] for r in rows)))
for a, b in [("full", "hook_only"), ("full", "registry_pass"), ("full", "archive_no_to"), ("full", "archive")]:
    c = collections.Counter((r[a], r[b]) for r in rows)
    print(a, "vs", b, "agree", sum(n for (x, y), n in c.items() if x == y), "differ", sum(n for (x, y), n in c.items() if x != y))
    for (x, y), n in sorted(c.items()):
        if x != y:
            print("    %-14s -> %-14s %d" % (x, y, n))
print("full slugs:", collections.Counter(r["full"] for r in rows).most_common())
# weighted estimate: each folder window weight = init_txs / sampled
w_tot = 0.0
w = collections.Counter()
w_diff = collections.Counter()
for v in R.values():
    if not v["sampled"]:
        continue
    k = v["init_txs"] / v["sampled"]
    for r in v["rows"]:
        w_tot += k
        w[r["full"]] += k
        if r["full"] != r["hook_only"]:
            w_diff[(r["full"], r["hook_only"])] += k
        if r["full"] != r["archive"]:
            w_diff[("ARCHIVE_MISS", r["full"], r["archive"])] += k
print("weighted total", round(w_tot))
for k, n in w.most_common():
    print("   %-16s %8.1f %5.2f%%" % (k, n, 100 * n / w_tot))
for k, n in w_diff.most_common():
    print("   diff", k, round(n, 1), "%.2f%%" % (100 * n / w_tot))
unk = collections.Counter(r["hooks"] for r in rows if r["full"] == "unknown")
print("unknown hooks:", unk.most_common(12))
print("windows by init density (folder: logs):", {k: R[k]["init_logs"] for k in sorted(R)})
print("multi-init txs:", collections.Counter(r["n_init_in_tx"] for r in rows))
print("failed status rows", sum(1 for r in rows if r["status"] != "0x1"))
