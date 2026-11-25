#!/usr/bin/env python3
"""Q01 step 1: apply ONE migration file to database `robinhood`, statement by statement.

- Each statement is one clickhouse-client call with max_execution_time = 60 and
  max_memory_usage = 3000000000 (tools/ch.py).
- Before an INSERT ... SELECT, the SELECT is run through EXPLAIN ESTIMATE. The
  statement is skipped if the estimate is above 5 billion rows.
- Every statement, its estimate and its result are appended to
  migrations/apply_log.jsonl.
Usage: apply_migration.py <file.sql>
"""
import sys, os, re, json, time
sys.path.insert(0, os.path.dirname(__file__))
import ch

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOG = os.path.join(HERE, "migrations", "apply_log.jsonl")
os.makedirs(os.path.dirname(LOG), exist_ok=True)
LIMIT = 5_000_000_000


def statements(text):
    lines = [l for l in text.splitlines() if not l.lstrip().startswith("--")]
    out, cur = [], []
    for l in lines:
        cur.append(l)
        if l.rstrip().endswith(";"):
            s = "\n".join(cur).strip().rstrip(";").strip()
            if s:
                out.append(s)
            cur = []
    tail = "\n".join(cur).strip()
    if tail:
        out.append(tail)
    return out


def main(path):
    name = os.path.basename(path)
    for i, st in enumerate(statements(open(path).read()), 1):
        rec = {"file": name, "n": i, "statement": st}
        if not re.search(r"\brobinhood\.", st) or re.search(r"\b(DROP|TRUNCATE|DELETE|OPTIMIZE)\b", st.split("\n")[0], re.I):
            rec["result"] = "REFUSED by the Q01 guard (not robinhood, or a forbidden verb)"
            print(json.dumps(rec)[:300]); open(LOG, "a").write(json.dumps(rec) + "\n")
            return 1
        if st.upper().startswith("INSERT"):
            m = re.search(r"^SELECT\b", st, re.M)
            sel = st[m.start():]
            rc, out, err, _ = ch.run("EXPLAIN ESTIMATE " + sel, fmt="TSVWithNames")
            rec["explain_estimate"] = out.strip() if rc == 0 else "ERROR " + err.strip()
            rows = 0
            for l in out.strip().splitlines()[1:]:
                rows += int(l.split("\t")[3])
            rec["estimate_rows"] = rows
            if rc != 0 or rows > LIMIT:
                rec["result"] = "SKIPPED: estimate failed or above 5 billion rows"
                print(json.dumps(rec)[:600]); open(LOG, "a").write(json.dumps(rec) + "\n")
                continue
        t = time.time()
        rc, out, err, qid = ch.run(st, timeout=150)
        rec.update({"query_id": qid, "rc": rc, "client_seconds": round(time.time() - t, 2),
                    "stdout": out.strip()[:2000], "result": "ok" if rc == 0 else "ERROR: " + err.strip()[:3000]})
        open(LOG, "a").write(json.dumps(rec) + "\n")
        print(name, i, st.split("\n")[0][:90], "=>", rec["result"][:400], rec.get("estimate_rows", ""), rec["client_seconds"], "s")
        if rc != 0:
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
