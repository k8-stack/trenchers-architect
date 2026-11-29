#!/usr/bin/env python3
"""Q01: where does the time of the multi-token state read go? Three variants, SELECT only.
Writes results/proposed_fix_states_2.tsv."""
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
    tail = "\nFROM token_state\nWHERE token IN (" + lst + ")\nORDER BY token, version DESC\nLIMIT 1 BY token"
    variants = {
        "keys first, in PREWHERE": "SELECT " + STATE_SELECT + "\nFROM token_state\nPREWHERE (token, version) IN (SELECT token, max(version) FROM token_state WHERE token IN (" + lst + ") GROUP BY token)\nWHERE token IN (" + lst + ")\nORDER BY token\nLIMIT 1 BY token",
        "three narrow columns only": "SELECT hex(token) AS j_token, toString(version) AS j_version, graduated" + tail,
        "as written without vol_usd_hourly": "SELECT " + STATE_SELECT.replace("vol_usd_hourly, ", "") + tail,
    }
    for name, sql in variants.items():
        for run in (1, 2, 3):
            qid = "q01-fix2-%d-%s-%d-%d" % (n, name[:6].replace(" ", "_").replace(",", ""), run, os.getpid())
            rc, out, err, _ = ch.run(sql + "\nFORMAT JSONEachRow", qid=qid, extra={"database": "robinhood"})
            if rc:
                print("ERR", name, err[:300]); break
            runs.append((n, name, run, qid, len(out.splitlines())))
log = fetch_log([r[3] for r in runs])
with open(os.path.join(HERE, "results", "proposed_fix_states_2.tsv"), "w") as f:
    f.write("tokens\tstatement\trun\tms\tread_rows\tread_bytes\tmemory\trows_returned\n")
    for n, name, run, qid, rows in runs:
        l = log.get(qid, {})
        line = [n, name, run, l.get("query_duration_ms"), l.get("read_rows"), l.get("read_bytes"), l.get("memory_usage"), rows]
        f.write("\t".join(str(x) for x in line) + "\n"); print(*line, sep="\t")
