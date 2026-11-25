#!/usr/bin/env python3
"""Runs the design's read statements against rh_bench on ft-1 (real trades converted from the old lane plus
one synthetic 20M-trade token) and reports rows read, bytes read, parts, marks and time from system.query_log."""
import json, os, re, subprocess, sys, uuid
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "queries"))
from queries import Q
DB = os.environ.get("BENCH_DB", "rh_bench")
KC = "/tmp/claude-1000/-home-anand-TrenchersAI/cbefb5cb-e6bc-47dd-b784-366c9913b909/scratchpad/kubeconfig-testing"
ENV = dict(os.environ, KUBECONFIG=KC)
def sec(k):
    import base64
    v = subprocess.run(["kubectl", "-n", "ft-1", "get", "secret", "evm-clickhouse", "-o", "jsonpath={.data." + k + "}"], capture_output=True, text=True, env=ENV).stdout
    return base64.b64decode(v).decode()
U, P = sec("CH_USER"), sec("CH_PASSWORD")
def ch(sql, qid=None):
    cmd = ["kubectl", "-n", "ft-1", "exec", "-i", "clickhouse-evm-0", "--", "env", "CLICKHOUSE_PASSWORD=" + P, "clickhouse-client", "--user", U, "--multiquery"]
    if qid: cmd += ["--query_id", qid]
    r = subprocess.run(cmd, input=sql, capture_output=True, text=True, env=ENV)
    return (r.stdout + r.stderr).strip()
fx = lambda h, n: f"toFixedString(unhex('{h}'), {n})"
SEL = f"lower(hex(token)), lower(hex(any(quote_token))), lower(hex(topK(1)(trader)[1])), count() AS n, toString(min(block_time)), toString(max(block_time)) FROM {DB}.trades"
BIG = "toFixedString(unhex('b16b16b16b16b16b16b16b16b16b16b16b16b16b'),20)"
if DB == "rh_bench":
    rows = [ch(f"SELECT 'median token (8 trades)', {SEL} GROUP BY token HAVING n = 8 ORDER BY token LIMIT 1 FORMAT TSV"),
            ch(f"SELECT 'p99 token (about 780 trades)', {SEL} GROUP BY token HAVING n BETWEEN 760 AND 800 ORDER BY token LIMIT 1 FORMAT TSV"),
            ch(f"SELECT 'busiest real token', {SEL} WHERE token != {BIG} GROUP BY token ORDER BY n DESC LIMIT 1 FORMAT TSV")]
else:
    X = " SETTINGS max_execution_time = 0 FORMAT TSV"
    def pick(label, cond, order="token", off=0):
        t = ch(f"SELECT lower(hex(token)) FROM {DB}.token_state FINAL WHERE {cond} ORDER BY {order} LIMIT 1 OFFSET {off} FORMAT TSV")
        return ch(f"SELECT '{label}', {SEL} WHERE token = toFixedString(unhex('{t}'),20) GROUP BY token{X}")
    rows = [pick('median token', 'trades = 7'), pick('99th percentile token', 'trades BETWEEN 3100 AND 3250'),
            pick('99.9th percentile token', 'trades BETWEEN 31000 AND 33500'), pick('busiest real token', '1', 'trades DESC'),
            pick('3rd busiest real token', '1', 'trades DESC', 2)]
cases = [r.split("\t") for r in rows]
if DB == "rh_bench": cases.append(["synthetic 20M-trade token, light wallet", "b16b16b16b16b16b16b16b16b16b16b16b16b16b", "00" * 20, "ff" + "01000000" + "00" * 15, "20000000", "2026-09-08 00:00:00", "2026-09-17 23:59:59"])
if DB == "rh_bench": cases.append(["synthetic 20M-trade token, heavy wallet (1%)", "b16b16b16b16b16b16b16b16b16b16b16b16b16b", "00" * 20, "ee" + "00" * 18 + "01", "20000000", "2026-09-08 00:00:00", "2026-09-17 23:59:59"])
WANT = os.environ.get("WANT", "TP1,TP2,TP3,C1,C2,C2U,C3,H2,TT1,HO2,EB1,M1,K5").split(",")
pending = []
for label, tok, quote, trader, n, t0, t1 in cases:
    for q in Q:
        if q["id"] not in WANT: continue
        sql = q["sql"].replace("robinhood.", DB + ".")
        b = {"{token}": fx(tok, 20), "{quote}": fx(quote, 20), "{creator}": fx(trader, 20), "{wallet}": fx(trader, 20),
             "{wallets}": fx(trader, 20), "{b}": "999999999", "{l}": "0",
             "{from}": f"toDateTime('{t1}') - INTERVAL 1000 SECOND" if q["id"] == "C3" else (f"toDateTime('{t1}') - INTERVAL 7 DAY" if q["id"] in ("C1","C2U","M1") else f"toDateTime('{t0}')"),
             "{to}": f"toDateTime('{t1}') + INTERVAL 1 SECOND"}
        for k, v in b.items(): sql = sql.replace(k, v)
        sql = sql.replace("now()", f"toDateTime('{t1}')")
        qid = "bench-" + uuid.uuid4().hex
        err = ""
        for rep in range(2):   # second run = warm
            e = ch(sql + " FORMAT Null", qid + f"-{rep}")
            if "xception" in e: err = e[:120]
        pending.append((label, n, q["id"], qid, err))
ch("SYSTEM FLUSH LOGS")
for label, n, q_id, qid, err in pending:
    r = ch(f"SELECT read_rows, formatReadableSize(read_bytes), ProfileEvents['SelectedParts'], ProfileEvents['SelectedMarks'], query_duration_ms, result_rows FROM system.query_log WHERE query_id = '{qid}-1' AND type = 'QueryFinish' FORMAT TSV")
    print("\t".join([label, str(n), q_id] + (r.split("\t") if r and not err else ["ERR " + (err or r)[:100]])), flush=True)
