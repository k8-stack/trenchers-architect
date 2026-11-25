#!/usr/bin/env python3
"""Type-check every view body and every query of the design on the production server
WITHOUT creating anything: each table name is replaced by null('<structure>'), an empty
typed input, and the statement is analysed with DESCRIBE. Read-only session. No data is read.
"""
import json, os, re, subprocess, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "queries"))
sys.path.insert(0, os.path.join(HERE, "..", "schema"))
from queries import Q
import build_schema as S

STRUCT = json.load(open(os.path.join(HERE, "..", "ddl", "structures.json")))
A = "toFixedString(unhex('7ed598bcef8bd9edd8c97a195c6d13f40801ec7e'), 20)"
P = "toFixedString(unhex('" + "ab" * 32 + "'), 32)"
BIND = {"{token}": A, "{quote}": "toFixedString(unhex('" + "00" * 20 + "'), 20)", "{creator}": A, "{wallet}": A,
        "{pool}": P, "{tokens}": A + ", " + A, "{wallets}": A + ", " + A,
        "{from}": "toDateTime('2026-11-01 00:00:00')", "{to}": "toDateTime('2026-11-02 00:00:00')",
        "{b}": "120000000", "{l}": "5", "{prefix}": "'pe'",
        "{bucket_secs}": "300", "{excluded}": A + ", " + A, "{epoch}": "0"}

def prep(sql):
    for k, v in BIND.items():
        sql = sql.replace(k, v)
    sql = re.sub(r"\s+FINAL\b", "", sql)
    def sub(m):
        return "null('" + STRUCT[m.group(1)].replace("'", "\\'") + "')"
    return re.sub(r"robinhood\.([a-z0-9_]+)", sub, sql)

def run(sql):
    r = subprocess.run(["kubectl", "--context", "franktrench-production-admin", "-n", "trenchers", "exec", "-i", "clickhouse-0",
                        "-c", "clickhouse", "--", "clickhouse-client", "--readonly", "1", "--multiquery"],
                       input=sql, capture_output=True, text=True)
    return r.returncode, (r.stdout + r.stderr).strip()

bad = 0
print("== product and operational queries")
for q in Q:
    code, out = run("DESCRIBE (" + prep(q["sql"]) + ") FORMAT TSV")
    ok = code == 0 and "Exception" not in out
    bad += not ok
    print(("OK   " if ok else "FAIL ") + q["id"] + ("" if ok else "  " + out[:400].replace("\n", " ")))

print("== materialized view bodies: output columns against the target table")
for t in S.T:
    if not t.get("mv"):
        continue
    name, src, sel = t["mv"]
    code, out = run("DESCRIBE (" + prep(sel.replace("{db}", "robinhood")) + ") FORMAT TSV")
    if code != 0 or "Exception" in out:
        bad += 1; print("FAIL " + name + "  " + out[:400].replace("\n", " ")); continue
    got = {l.split("\t")[0]: l.split("\t")[1] for l in out.splitlines()}
    # A column DEFAULT is part of the DDL, not of the type the view must return.
    want = {c[0]: c[1].split(" MATERIALIZED ")[0].split(" DEFAULT ")[0] for c in S.cols_of(t) if " MATERIALIZED " not in c[1]}
    diffs = []
    for c, ty in want.items():
        if c not in got:
            diffs.append(f"missing {c}"); continue
        g = got[c]
        inner = re.sub(r"^SimpleAggregateFunction\(\w+, (.*)\)$", r"\1", ty)
        if g != ty and g != inner:
            diffs.append(f"{c}: view gives {g}, table wants {ty}")
    extra = [c for c in got if c not in want]
    if extra: diffs.append("extra " + ",".join(extra))
    print(("OK   " if not diffs else "DIFF ") + name + ("" if not diffs else "  " + "; ".join(diffs)))
    bad += bool([d for d in diffs if d.startswith("missing") or d.startswith("extra")])
print(f"failed={bad}")
