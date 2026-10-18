#!/usr/bin/env python3
"""Completeness of ft-1 trades vs production for a slot range, per mint, on
the mints ft-1's tee sample admits (same FNV-1a rule as st-indexer
tee::SinkSampler::mint_passes). Production read is read-only and bounded
(one day partition + slot range on the slot-first key).

usage: complete.py <slot_from> <slot_to> <yyyymmdd> <sample_bps>
"""
import subprocess, sys, json
a, b, day, bps = int(sys.argv[1]), int(sys.argv[2]), sys.argv[3], int(sys.argv[4])
ALPH = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
def b58decode(s):
    n = 0
    for ch in s: n = n * 58 + ALPH.index(ch)
    raw = n.to_bytes((n.bit_length() + 7) // 8, "big") if n else b""
    pad = len(s) - len(s.lstrip("1"))
    return b"\x00" * pad + raw
def fnv1a(bs):
    h = 0xcbf29ce484222325
    for x in bs: h ^= x; h = (h * 0x100000001b3) & 0xFFFFFFFFFFFFFFFF
    return h
def passes(m):
    try: return fnv1a(b58decode(m)) % 10000 < bps
    except ValueError: return False
SQL = (f"SELECT mint, count() AS n, sum(h) AS fp FROM (SELECT mint, cityHash64(signature, event_index) AS h FROM pulse.trades "
       f"WHERE toYYYYMMDD(block_time) = {day} AND slot BETWEEN {a} AND {b} LIMIT 1 BY slot, signature, event_index) GROUP BY mint SETTINGS log_comment = 'shape=dw_e2e_complete lane=ops' FORMAT JSONEachRow")
def rows(cmd):
    r = subprocess.run(cmd + [SQL], capture_output=True, text=True)
    if r.returncode: sys.exit("query failed: " + r.stderr[:300])
    return {d["mint"]: (int(d["n"]), int(d["fp"])) for d in map(json.loads, r.stdout.splitlines())}
prod = rows(["kubectl","--context","franktrench-production-admin","-n","trenchers","exec","clickhouse-0","-c","clickhouse","--",
             "clickhouse-client","--readonly","1","-q"])
ft1 = rows(["kubectl","--context","trenchers-testing","-n","ft-1","exec","clickhouse-0","-c","clickhouse","--","clickhouse-client","-q"])
sampled = {m: v for m, v in prod.items() if passes(m)}
res = {"slot_range": [a, b], "prod_mints": len(prod), "prod_rows": sum(v[0] for v in prod.values()),
       "sampled_mints": len(sampled), "sampled_rows": sum(v[0] for v in sampled.values()),
       "ft1_mints": len(ft1), "ft1_rows": sum(v[0] for v in ft1.values()),
       "ft1_mints_outside_sample": sum(1 for m in ft1 if m not in sampled)}
exact = missing_rows = extra_rows = 0; miss_mints = []
for m, (n, fp) in sampled.items():
    fn, ffp = ft1.get(m, (0, 0))
    if fn == n and ffp == fp: exact += 1
    else:
        if fn < n: missing_rows += n - fn
        else: extra_rows += fn - n
        miss_mints.append((m, n, fn))
res.update(exact_mints=exact, mismatched_mints=len(miss_mints), rows_missing_on_ft1=missing_rows,
           rows_extra_on_ft1=extra_rows, sample_of_mismatches=miss_mints[:10])
print(json.dumps(res, indent=1))
