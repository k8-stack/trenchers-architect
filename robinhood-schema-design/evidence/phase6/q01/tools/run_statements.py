#!/usr/bin/env python3
"""Q01 step 3: run every statement of tools/statements.py on the test ClickHouse.

One statement at a time, each with max_execution_time = 60 and
max_memory_usage = 3000000000 (tools/ch.py). Three runs per statement: the first, then two
more (warm). The cost of each run is read from system.query_log after SYSTEM FLUSH LOGS.

How a statement is sent:
  * read API, enrichment worker, fold: database = robinhood, and "\\nFORMAT JSONEachRow"
    appended, exactly what foldv3/ch.rs send_json_query does.
  * trading path: the constant as it is (it names its database and its format), with the
    query parameter `token` or `pool` as bare hex.
  * design catalogue: the text of queries.py with "\\nFORMAT JSONEachRow" appended.
  * a statement whose answer is too large to print (marked big): run 1 is the exact text
    with FORMAT JSONEachRow and the answer cut at about 1,000 rows by the client settings
    max_result_rows = 1000, result_overflow_mode = break (this proves the answer renders;
    its cost is partial and is not reported). Runs 2 and 3 are the exact text with
    "\\nFORMAT Null": the full cost, no output.

Usage: run_statements.py <comp> [seconds budget]      comp: api | trading | enrich | fold | design
Resumable: runs already in results/<comp>.jsonl are skipped.
"""
import sys, os, json, time, hashlib
sys.path.insert(0, os.path.dirname(__file__))
import ch, statements

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RES = os.path.join(HERE, "results")
os.makedirs(RES, exist_ok=True)
RUNS = 3


def key(s):
    return "|".join([s["comp"], s["id"], s["case"], s["variant"]])


def fetch_log(ids):
    ch.run("SYSTEM FLUSH LOGS")
    out = {}
    for i in range(0, len(ids), 200):
        part = ids[i:i + 200]
        sql = ("SELECT query_id, toString(type) AS type, read_rows, read_bytes, "
               "ProfileEvents['SelectedParts'] AS parts, ProfileEvents['SelectedMarks'] AS marks, "
               "ProfileEvents['SelectedRanges'] AS ranges, query_duration_ms, result_rows, result_bytes, "
               "memory_usage, exception_code, exception "
               "FROM system.query_log WHERE event_date >= today() - 1 AND type != 'QueryStart' AND query_id IN ("
               + ",".join("'" + x + "'" for x in part) + ") FORMAT JSONEachRow")
        rc, o, e, _ = ch.run(sql, extra={"output_format_json_quote_64bit_integers": 0})
        if rc != 0:
            raise SystemExit("query_log read failed: " + e)
        for l in o.splitlines():
            r = json.loads(l)
            out[r["query_id"]] = r
    return out


def main(comp, budget):
    t_end = time.time() + budget
    path = os.path.join(RES, comp + ".jsonl")
    done = {}
    if os.path.exists(path):
        for l in open(path):
            r = json.loads(l)
            done.setdefault(r["key"], set()).add(r["run"])
    S = [s for s in statements.build() if s["comp"] == comp]
    with open(os.path.join(RES, comp + "_statements.jsonl"), "w") as f:
        for s in S:
            f.write(json.dumps(dict(s, key=key(s))) + "\n")
    new, left = [], 0
    with open(path, "a") as f:
        for s in S:
            k = key(s)
            for run in range(1, RUNS + 1):
                if run in done.get(k, ()):
                    continue
                if time.time() > t_end:
                    left += 1
                    continue
                sql, extra, mode = s["sql"], {}, "JSONEachRow"
                if comp != "trading":
                    if s["big"] and run > 1:
                        sql, mode = sql + "\nFORMAT Null", "Null (full cost, no output)"
                    else:
                        sql = sql + "\nFORMAT JSONEachRow"
                        if s["big"]:
                            extra = {"max_result_rows": 1000, "result_overflow_mode": "break"}
                            mode = "JSONEachRow, answer cut at about 1,000 rows"
                if s["db"]:
                    extra["database"] = s["db"]
                qid = "q01-" + hashlib.sha1((k + str(run) + str(time.time())).encode()).hexdigest()[:20]
                t0 = time.time()
                rc, out, err, _ = ch.run(sql, params=s["params"], qid=qid, extra=extra, timeout=150)
                tries = 1
                # A failure that is not the server's (kubectl lost the connection) is run again,
                # under a new query id. A server error always carries "Code:".
                while rc != 0 and "Code:" not in err and tries < 3:
                    with open(os.path.join(RES, "transport_errors.log"), "a") as tf:
                        tf.write(json.dumps(dict(key=k, run=run, query_id=qid, error=err.strip()[:600])) + "\n")
                    time.sleep(3)
                    qid = "q01-" + hashlib.sha1((k + str(run) + str(time.time())).encode()).hexdigest()[:20]
                    rc, out, err, _ = ch.run(sql, params=s["params"], qid=qid, extra=extra, timeout=150)
                    tries += 1
                lines = out.splitlines()
                rec = dict(key=k, run=run, mode=mode, query_id=qid, rc=rc, client_s=round(time.time() - t0, 2),
                           rows_printed=len(lines), first_row=(lines[0][:1500] if lines else ""),
                           error=err.strip()[:4000] if rc != 0 else "")
                f.write(json.dumps(rec) + "\n"); f.flush()
                new.append(qid)
    # attach the server's own figures
    lpath = os.path.join(RES, comp + "_querylog.jsonl")
    if new:
        log = fetch_log(new)
        with open(lpath, "a") as f:
            for q in new:
                f.write(json.dumps(log.get(q, {"query_id": q, "type": "NOT IN query_log"})) + "\n")
    print(f"{comp}: ran {len(new)} runs, {left} left")
    return 0 if left == 0 else 3


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], float(sys.argv[2]) if len(sys.argv) > 2 else 500))
