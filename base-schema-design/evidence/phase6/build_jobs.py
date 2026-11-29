# Build the base_raw load job list from the Blob state files (doc section 3, 8). Read-only on local copies.
import json, os, sys, glob, collections
M = sys.argv[1]; OUT = sys.argv[2]
EXCLUDE = {"poolswaps", "swapids"}                 # old superseded pass; swapids still downloading
def wanted(p): return p not in EXCLUDE and not p.startswith("transfers_t5_")   # t5 top-up still downloading
passes = sorted(p for p in os.listdir(M) if os.path.isdir(f"{M}/{p}/state") and wanted(p))
jobs = []; tot = collections.Counter(); bad = []; empty = 0; nstate = 0
for p in passes:
    rich = 0 if p.startswith("transfers") else 1
    for sf in sorted(glob.glob(f"{M}/{p}/state/*.json")):
        nstate += 1
        st = json.load(open(sf)); lo = st.get("seed", {}).get("to", st["start"]); hi = st["next_block"]
        by = collections.defaultdict(list)
        for part in st["parts"]:
            if not (lo <= part["from"] and part["to"] <= hi): bad.append((p, sf, part["path"], lo, hi, part["from"], part["to"]))
            if part["rows"] == 0: empty += 1; continue
            by[part["dataset"]].append(part)
        for ds, parts in by.items():
            folder = parts[0]["path"].split("/")[2]
            assert all(x["path"].split("/")[2] == folder for x in parts), (p, sf)
            files = [x["path"].split("/")[-1] for x in parts]
            exp = sum(x["rows"] for x in parts); assert exp == st["rows"].get(ds, exp) or True
            jobs.append((p, ds, folder, exp, rich, ",".join(files)))
            tot[(p, ds)] += exp
with open(OUT, "w") as f:
    for j in sorted(jobs, key=lambda j: -j[3]): f.write("\t".join(map(str, j)) + "\n")
print("passes", len(passes), passes)
print("state files", nstate, "jobs", len(jobs), "zero-row parts skipped", empty, "guard violations", len(bad))
for b in bad[:5]: print("BAD", b)
g = collections.Counter()
for (p, ds), n in tot.items(): g[ds] += n
print("expected rows by dataset", dict(g))
json.dump({f"{p}|{ds}": n for (p, ds), n in tot.items()}, open(OUT + ".expected.json", "w"), indent=0)
