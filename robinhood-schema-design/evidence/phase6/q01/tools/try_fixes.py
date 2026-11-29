#!/usr/bin/env python3
"""Q01: measure the proposed rewrite of the two slow multi-token state reads (SELECT only).

Slow as written: the newest state row of N tokens is found by reading every column of every
row in the tokens' granules and sorting them (ORDER BY ... LIMIT 1 BY token).
Proposed: find (token, newest version) from the two key columns first, then read the wide
columns only for those keys. LIMIT 1 BY token stays, because two rows can share a version
(the 0007 back-fill wrote such twins).
Writes results/proposed_fix_states.tsv.
"""
import json, os, sys
sys.path.insert(0, os.path.dirname(__file__))
import ch, statements as S
from run_statements import fetch_log

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
G = json.load(open(os.path.join(HERE, "cases.json")))["global"]
STATE_SELECT, _ = S.lit(S.F_STATE, "hex(token) AS j_token, toString(version) AS j_version")
runs = []
for n in (100, 1000):
    lst = S.in_list(G["tokens_1000"][:n])
    as_written = f"SELECT {STATE_SELECT}\nFROM token_state\nWHERE token IN ({lst})\nORDER BY token, version DESC\nLIMIT 1 BY token"
    proposed = (f"SELECT {STATE_SELECT}\nFROM token_state\nWHERE token IN ({lst})\n"
                f"  AND (token, version) IN (SELECT token, max(version) FROM token_state WHERE token IN ({lst}) GROUP BY token)\n"
                f"ORDER BY token\nLIMIT 1 BY token")
    outs = {}
    for name, sql in (("as written (read_v3.rs states_sql)", as_written), ("proposed (keys first)", proposed)):
        for run in (1, 2, 3):
            qid = f"q01-fix-{n}-{name[:2]}-{run}-{os.getpid()}"
            rc, out, err, _ = ch.run(sql + "\nFORMAT JSONEachRow", qid=qid, extra={"database": "robinhood"})
            if rc != 0:
                raise SystemExit(err)
            outs[name] = sorted(out.splitlines())
            runs.append((n, name, run, qid, len(out.splitlines())))
    same = outs["as written (read_v3.rs states_sql)"] == outs["proposed (keys first)"]
    # twins of one version differ only in launch_time (0007), so compare without it too
    strip = lambda ls: sorted(json.dumps({k: v for k, v in json.loads(l).items() if k != "j_launch_time"}, sort_keys=True) for l in ls)
    same2 = strip(outs["as written (read_v3.rs states_sql)"]) == strip(outs["proposed (keys first)"])
    print(n, "tokens: identical answers", same, "| identical without launch_time", same2)
log = fetch_log([r[3] for r in runs])
with open(os.path.join(HERE, "results", "proposed_fix_states.tsv"), "w") as f:
    f.write("tokens\tstatement\trun\tms\tread_rows\tread_bytes\tmemory\trows_returned\n")
    for n, name, run, qid, rows in runs:
        l = log.get(qid, {})
        line = [n, name, run, l.get("query_duration_ms"), l.get("read_rows"), l.get("read_bytes"), l.get("memory_usage"), rows]
        f.write("\t".join(str(x) for x in line) + "\n"); print(*line, sep="\t")
