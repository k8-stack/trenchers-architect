#!/usr/bin/env python3
"""Q01: overall counts from results/summary.tsv and the list of runs slower than 100 ms warm."""
import csv, os
from collections import Counter

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
rows = list(csv.DictReader(open(os.path.join(HERE, "results", "summary.tsv")), delimiter="\t"))
print(len(rows), "statement and case combinations;",
      len({(r["comp"], r["id"]) for r in rows}), "statement ids;",
      len({r["src"] for r in rows}), "source sites;",
      sum(int(r["runs"]) for r in rows), "runs;",
      sum(r["status"] != "ok" for r in rows), "failed")
print("combinations by component", dict(Counter(r["comp"] for r in rows)))
print("source sites by component", dict(Counter(c for c, _ in {(r["comp"], r["src"]) for r in rows})))
for r in rows:
    if r["warm_ms"] not in ("None", "") and int(r["warm_ms"]) > 100:
        print("SLOW", r["comp"], "|", r["id"], "|", r["case"], "|", r["variant"][:10], "| warm", r["warm_ms"], "ms | rows", r["read_rows"], "| bytes", r["read_bytes"], "| mem", r["memory"])
