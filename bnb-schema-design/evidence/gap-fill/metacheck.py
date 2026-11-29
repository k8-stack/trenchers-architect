import json, metafetch as m
out = m.ch(f"SELECT hex(token), launch_block, launch_log_index, decimals, name, symbol, toString(total_supply_raw) FROM {m.DB}.token_meta FINAL WHERE enrich_state='settled' AND decimals_known=1 AND supply_known=1 ORDER BY ver DESC LIMIT 300 FORMAT TSV")
ref = [l.split("\t") for l in out.split("\n") if l]
got = {r["token"]: r for r in m.batch([(a.lower(), int(b), int(c)) for a, b, c, *_ in ref])}
same = diff = miss = 0
for a, b, c, d, nm, sy, su in ref:
    g = got.get(a.lower())
    if g is None: miss += 1; continue
    if (str(g["decimals"]), g["name"], g["symbol"], g["supply"]) == (d, nm.replace("\\'", "'"), sy.replace("\\'", "'"), su): same += 1
    else:
        diff += 1
        if diff <= 3: print("DIFF", a, (d, nm, sy, su), (g["decimals"], g["name"], g["symbol"], g["supply"]))
print(f"compared {len(ref)}: same {same}, diff {diff}, not written {miss}")
