#!/usr/bin/env python3
"""Q01: the statement tables of the report, generated from results/summary.tsv.
Writes report_tables.md (one table per component). Nothing here is typed by hand."""
import csv, os
from collections import OrderedDict

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
rows = list(csv.DictReader(open(os.path.join(HERE, "results", "summary.tsv")), delimiter="\t"))
ORDER = ["median", "p99", "p99.9", "busiest"]
TITLE = OrderedDict([
    ("api", "Read API (`crates/st-indexerd-evm/src/read_v3.rs`)"),
    ("trading", "Trading path (`crates/st-api/src/hood/robinhood_directory.rs`)"),
    ("enrich", "Enrichment worker (`crates/st-indexerd-evm/src/foldv3/enrich.rs`)"),
    ("fold", "Fold boot and first-touch reads (`crates/st-indexerd-evm/src/foldv3/`)"),
    ("design", "Design catalogue (`evidence/phase4/queries/queries.py`)"),
])


def n(x):
    return "" if x in ("None", "", None) else f"{int(x):,}"


def size(x):
    if x in ("None", "", None):
        return ""
    b = int(x)
    for unit, d in (("GiB", 2 ** 30), ("MiB", 2 ** 20), ("KiB", 2 ** 10)):
        if b >= d:
            return f"{b / d:.1f} {unit}"
    return f"{b} B"


out = []
for comp, title in TITLE.items():
    groups = OrderedDict()
    for r in rows:
        if r["comp"] == comp:
            groups.setdefault((r["id"], r["variant"]), []).append(r)
    out.append(f"### {title}\n")
    out.append("| Statement | Line | Result | Warm ms | First run ms | Rows read | Bytes read | Parts | Marks | Rows returned |")
    out.append("|---|---|---|---|---|---|---|---|---|---|")
    for (id, variant), rs in groups.items():
        per = {r["case"]: r for r in rs}
        name = id + ("" if variant == "as written" else " **(clock set to the end of the data)**")
        line = rs[0]["src"].rsplit(":", 1)[1]
        if comp == "fold":
            line = rs[0]["src"].rsplit("/", 1)[1]
        status = "pass" if all(r["status"] == "ok" for r in rs) else "FAIL"
        if "-" in per:
            r = per["-"]
            cells = [n(r["warm_ms"]), n(r["first_ms"]), n(r["read_rows"]), size(r["read_bytes"]), n(r["parts"]), n(r["marks"]), n(r["result_rows"])]
        else:
            seq = [per[c] for c in ORDER if c in per]
            j = lambda f, fmt=n: " / ".join(fmt(r[f]) for r in seq)
            cells = [j("warm_ms"), j("first_ms"), j("read_rows"), size(seq[-1]["read_bytes"]), j("parts"), j("marks"), j("result_rows")]
        out.append("| " + " | ".join([name, line, status] + cells) + " |")
    out.append("")
open(os.path.join(HERE, "report_tables.md"), "w").write("\n".join(out))
print(len(out), "lines")
