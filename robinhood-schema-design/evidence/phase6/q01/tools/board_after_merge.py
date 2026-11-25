#!/usr/bin/env python3
"""Q01: the statements that read token_board, run again after the board's TTL merge had
removed the rows the 0007 back-fill put there. Same text as in the main run, three runs.
Writes results/board_after_ttl_merge.tsv."""
import os, sys, time, hashlib
sys.path.insert(0, os.path.dirname(__file__))
import ch, statements as S
from run_statements import fetch_log, key

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
rc, out, err, _ = ch.run("SELECT count() FROM robinhood.token_board FORMAT TSV")
board_rows = out.strip()
want = [s for s in S.build() if (s["comp"], s["id"]) in (
    ("api", "B1 board_sql"), ("api", "B1 board_sql (two launchpads)"), ("fold", "K2 load_boot: active set"),
    ("enrich", "unresolved: board first (limit 64)"), ("design", "B1"), ("design", "K2"))]
runs = []
for s in want:
    for run in (1, 2, 3):
        sql = s["sql"] + ("\nFORMAT Null" if s["big"] else "\nFORMAT JSONEachRow")
        qid = "q01-board2-" + hashlib.sha1((key(s) + str(run) + str(time.time())).encode()).hexdigest()[:16]
        extra = {"database": s["db"]} if s["db"] else {}
        rc, out, err, _ = ch.run(sql, qid=qid, extra=extra)
        tries = 1
        while rc != 0 and "Code:" not in err and tries < 3:
            time.sleep(3)
            qid = qid[:-2] + "r%d" % tries
            rc, out, err, _ = ch.run(sql, qid=qid, extra=extra); tries += 1
        runs.append((s, run, qid, rc, err.strip()[:300]))
log = fetch_log([r[2] for r in runs])
with open(os.path.join(HERE, "results", "board_after_ttl_merge.tsv"), "w") as f:
    f.write(f"# token_board rows when this ran: {board_rows}\n")
    f.write("comp\tstatement\tvariant\tsrc\trun\tstatus\tms\tread_rows\tread_bytes\tparts\tmarks\tresult_rows\tmemory\n")
    for s, run, qid, rc, err in runs:
        l = log.get(qid, {})
        line = [s["comp"], s["id"], s["variant"], s["src"], run, "ok" if rc == 0 else "FAIL " + err, l.get("query_duration_ms"),
                l.get("read_rows"), l.get("read_bytes"), l.get("parts"), l.get("marks"), l.get("result_rows"), l.get("memory_usage")]
        f.write("\t".join(str(x) for x in line) + "\n")
        print("\t".join(str(x) for x in line[:3] + line[4:]))
