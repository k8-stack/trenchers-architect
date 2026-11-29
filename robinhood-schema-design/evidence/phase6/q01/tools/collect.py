#!/usr/bin/env python3
"""Q01: join each run with its system.query_log row and write results/summary.tsv
(one line per statement and case) and results/runs.tsv (one line per run).

Columns of summary.tsv:
  status        ok | FAIL
  first_ms      server time of run 1 (query_duration_ms). For a big statement run 1 is the
                cut answer, so first_ms is the first FULL run (run 2).
  warm_ms       the smaller server time of the later full runs
  read_rows ... of the warm run it took the time from
"""
import json, os, sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RES = os.path.join(HERE, "results")
COMPS = ["api", "trading", "enrich", "fold", "design"]


def load():
    rows = []
    for comp in COMPS:
        p = os.path.join(RES, comp + ".jsonl")
        if not os.path.exists(p):
            continue
        log = {}
        lp = os.path.join(RES, comp + "_querylog.jsonl")
        if os.path.exists(lp):
            for l in open(lp):
                r = json.loads(l); log[r["query_id"]] = r
        st = {}
        for l in open(os.path.join(RES, comp + "_statements.jsonl")):
            s = json.loads(l); st[s["key"]] = s
        by = {}
        for l in open(p):
            r = json.loads(l)
            r["log"] = log.get(r["query_id"], {})
            by.setdefault(r["key"], []).append(r)
        for k, runs in by.items():
            rows.append((st[k], sorted(runs, key=lambda r: r["run"])))
    return rows


def summarise(s, runs):
    fails = [r for r in runs if r["rc"] != 0 or r["log"].get("type", "").startswith("Exception")]
    full = [r for r in runs if "cut" not in r["mode"]]
    g = lambda r, f: r["log"].get(f)
    first = full[0] if full else runs[0]
    later = [r for r in full[1:] if g(r, "query_duration_ms") is not None] or [first]
    warm = min(later, key=lambda r: g(r, "query_duration_ms") if g(r, "query_duration_ms") is not None else 1e18)
    return dict(comp=s["comp"], id=s["id"], case=s["case"], variant=s["variant"], src=s["src"],
                status="FAIL" if fails else "ok", runs=len(runs),
                first_ms=g(first, "query_duration_ms"), warm_ms=g(warm, "query_duration_ms"),
                read_rows=g(warm, "read_rows"), read_bytes=g(warm, "read_bytes"), parts=g(warm, "parts"),
                marks=g(warm, "marks"), result_rows=g(warm, "result_rows"), memory=g(warm, "memory_usage"),
                rows_printed=runs[0]["rows_printed"],
                error=(fails[0]["error"] or fails[0]["log"].get("exception", "")) if fails else "",
                big=s["big"], key=s["key"])


if __name__ == "__main__":
    rows = load()
    cols = ["comp", "id", "case", "variant", "status", "first_ms", "warm_ms", "read_rows", "read_bytes", "parts", "marks",
            "result_rows", "rows_printed", "memory", "runs", "src", "error"]
    out = [summarise(s, runs) for s, runs in rows]
    with open(os.path.join(RES, "summary.tsv"), "w") as f:
        f.write("\t".join(cols) + "\n")
        for o in out:
            f.write("\t".join(str(o[c]).replace("\n", " ").replace("\t", " ") for c in cols) + "\n")
    with open(os.path.join(RES, "runs.tsv"), "w") as f:
        f.write("comp\tid\tcase\tvariant\trun\tmode\tquery_id\ttype\tquery_duration_ms\tread_rows\tread_bytes\tparts\tmarks\tresult_rows\tmemory_usage\trows_printed\terror\n")
        for s, runs in rows:
            for r in runs:
                l = r["log"]
                f.write("\t".join(str(x).replace("\n", " ").replace("\t", " ") for x in [
                    s["comp"], s["id"], s["case"], s["variant"], r["run"], r["mode"], r["query_id"], l.get("type"),
                    l.get("query_duration_ms"), l.get("read_rows"), l.get("read_bytes"), l.get("parts"), l.get("marks"),
                    l.get("result_rows"), l.get("memory_usage"), r["rows_printed"], r["error"] or l.get("exception", "")]) + "\n")
    want = sys.argv[1] if len(sys.argv) > 1 else None
    for o in out:
        if want and o["comp"] != want:
            continue
        print(f"{o['comp'][:6]:6} {o['id'][:58]:58} {o['case'][:7]:7} {('now=data' if o['variant'] != 'as written' else ''):8} {o['status']:4} "
              f"first {o['first_ms']} warm {o['warm_ms']} ms rows {o['read_rows']} bytes {o['read_bytes']} parts {o['parts']} marks {o['marks']} "
              f"out {o['result_rows']} mem {o['memory']} {o['error'][:300]}")
    print(len(out), "statements,", sum(o["status"] == "FAIL" for o in out), "failed")
