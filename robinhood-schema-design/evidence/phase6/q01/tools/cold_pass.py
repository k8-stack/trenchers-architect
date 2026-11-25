#!/usr/bin/env python3
"""Q01 step 3, cold reads. The four test tokens were read while their parameters were being
collected, so their "first run" is not a cold one. This pass takes four OTHER tokens of the
same sizes that nothing in this session has read from `trades`, the bars or the trader
totals, and runs the main page reads on each: run 1 is the first touch since the server
started, run 2 the same statement again.

Parameters come from `tokens` and `token_state` only (not from `trades`), so nothing is
warmed before run 1. The token's last trade time stands in for now() in H2 and ends the
chart window. Writes results/cold.jsonl, results/cold_querylog.jsonl, results/cold.tsv.
"""
import json, os, sys, time, hashlib
sys.path.insert(0, os.path.dirname(__file__))
import ch
import statements as S
from run_statements import fetch_log

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RES = os.path.join(HERE, "results")


def rows(sql):
    rc, out, err, _ = ch.run(sql + "\nFORMAT JSONEachRow")
    if rc != 0:
        raise SystemExit(err)
    return [json.loads(l) for l in out.splitlines() if l.strip()]


used = {c["token"] for c in json.load(open(os.path.join(HERE, "cases.json")))["cases"]}
picks = []
for label, lo, hi in (("median size (6 trades)", 6, 6), ("99th percentile size", 2880, 2950),
                      ("99.9th percentile size", 18800, 19400), ("third busiest", 5000000, 5200000)):
    r = rows(f"""SELECT lower(hex(token)) AS t, toString(trades) AS n, lower(hex(quote_token)) AS q,
                 toUnixTimestamp(last_trade_time) AS t1
                 FROM robinhood.token_state FINAL WHERE trades BETWEEN {lo} AND {hi}
                 ORDER BY cityHash64(token) LIMIT 5""")
    r = [x for x in r if x["t"] not in used][0]
    picks.append(dict(label=label, token=r["t"], trades=r["n"], quote=r["q"], t1=int(r["t1"])))

STATE_SELECT, _ = S.lit(S.F_STATE, "hex(token) AS j_token, toString(version) AS j_version")
TRADE_SELECT, _ = S.lit(S.F_READ, "toString(block_number) AS j_block, log_index, ")
TSS, _ = S.lit(S.F_READ, "hex(trader) AS j_trader, toString(sum(buys)) AS j_buys")
all_api = {(s["id"], s["case"]): s for s in S.build() if s["comp"] == "api"}


def swap(id, variant_now, c):
    """The statement built for the 'busiest' test token, with this token's values put in."""
    base = [s for s in S.build() if s["comp"] == "api" and s["id"] == id and s["case"] == "busiest"
            and (s["variant"] != "as written") == variant_now][0]
    return base


cases = json.load(open(os.path.join(HERE, "cases.json")))["cases"]
B = [c for c in cases if c["label"] == "busiest"][0]
built = [s for s in S.build() if s["comp"] == "api" and s["case"] == "busiest"]
WANT = [("T2 state_sql", False), ("TP1 tape_sql (newest 100)", False), ("H2 windows_sql", True),
        ("C1 candles_sql (5 min bars, quote, 2,000 bars)", False), ("C2 candles_sql (1 day bars, quote, 2,000 bars)", False),
        ("HO1 holders_sql (limit 100)", False), ("TT1 top_traders_sql (limit 200)", False), ("EB1 early_buyers_sql", False)]
runs = []
with open(os.path.join(RES, "cold.jsonl"), "w") as f:
    for p in picks:
        for id, pinned in WANT:
            base = [s for s in built if s["id"] == id and (s["variant"] != "as written") == pinned][0]
            sql = base["sql"].replace(B["token"], p["token"])
            # the quote filter and the clock of the busiest token become this token's
            sql = sql.replace(f"quote_token = unhex('{B['quote']}')", f"quote_token = unhex('{p['quote']}')")
            sql = sql.replace(str(B["t1"] + 1), str(p["t1"] + 1))
            for step in (300, 86400):
                sql = sql.replace(str(B["t1"] + 1 - 2000 * step), str(max(0, p["t1"] + 1 - 2000 * step)))
            assert B["token"] not in sql
            for run in (1, 2):
                qid = "q01-cold-" + hashlib.sha1((p["token"] + id + str(run) + str(time.time())).encode()).hexdigest()[:16]
                rc, out, err, _ = ch.run(sql + "\nFORMAT JSONEachRow", qid=qid, extra={"database": "robinhood"})
                rec = dict(label=p["label"], token=p["token"], trades=p["trades"], id=id, src=base["src"], run=run,
                           query_id=qid, rc=rc, rows_printed=len(out.splitlines()), error=err.strip()[:2000] if rc else "")
                f.write(json.dumps(rec) + "\n"); f.flush(); runs.append(rec)
log = fetch_log([r["query_id"] for r in runs])
with open(os.path.join(RES, "cold_querylog.jsonl"), "w") as f:
    for r in runs:
        f.write(json.dumps(log.get(r["query_id"], {"query_id": r["query_id"]})) + "\n")
with open(os.path.join(RES, "cold.tsv"), "w") as f:
    f.write("token_size\ttoken\ttrades\tstatement\trun\tstatus\tms\tread_rows\tread_bytes\tparts\tmarks\tresult_rows\n")
    for r in runs:
        l = log.get(r["query_id"], {})
        line = [r["label"], r["token"], r["trades"], r["id"], r["run"], "ok" if r["rc"] == 0 else "FAIL " + r["error"][:200],
                l.get("query_duration_ms"), l.get("read_rows"), l.get("read_bytes"), l.get("parts"), l.get("marks"), l.get("result_rows")]
        f.write("\t".join(str(x) for x in line) + "\n")
        print("\t".join(str(x) for x in line))
