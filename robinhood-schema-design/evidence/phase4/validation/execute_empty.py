#!/usr/bin/env python3
"""Runs every query on empty typed inputs (FORMAT Null) and checks the candle view arithmetic
on three hand-made trades supplied through values(). Nothing is created or stored. Read-only."""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
src = open(os.path.join(HERE, "check_queries.py")).read().split("bad = 0")[0].replace("os.path.abspath(__file__)", repr(os.path.join(HERE, "check_queries.py")))
exec(src)
bad = 0
for q in Q:
    code, out = run(prep(q["sql"]) + " FORMAT Null")
    ok = code == 0 and "Exception" not in out
    bad += not ok
    print(("OK   " if ok else "FAIL ") + q["id"] + ("" if ok else "  " + out[:300].replace("\n", " ")))
hand = """(SELECT toFixedString(unhex('7ed598bcef8bd9edd8c97a195c6d13f40801ec7e'),20) AS token, toFixedString(unhex('0000000000000000000000000000000000000000'),20) AS quote_token, toDateTime('2026-11-01 00:00:10') AS block_time, toUInt64(c1) AS block_number, toUInt32(c2) AS log_index, CAST(c3 AS Enum8('buy'=1,'sell'=2)) AS side, toFixedString(unhex(c4),20) AS trader, toUInt256(c5) AS token_amount_raw, toUInt256(c6) AS quote_amount_raw, toFloat64(c7) AS price_raw, toFloat64(c8) AS usd_per_quote_raw FROM values((100,5,'buy','aa00000000000000000000000000000000000001','1000','2000',2.0,0.5),(100,2,'sell','aa00000000000000000000000000000000000002','500','1500',3.0,0.5),(101,0,'buy','aa00000000000000000000000000000000000001','100','100',1.0,0.5)))"""
vals = "SELECT argMinMerge(open) o, argMaxMerge(close) c, max(high) h, min(low) l, argMinMerge(open_usd) ou, argMaxMerge(close_usd) cu, sum(trades) n, sum(buys) b, uniqMerge(traders) u, sum(volume_quote_raw) vq, sum(volume_usd) vu FROM (" \
    + S.CANDLE_SELECT.replace("{bucket_fn}", "toStartOfMinute").replace("{db}.trades", hand) + ") GROUP BY token, quote_token, bucket FORMAT Vertical"
code, out = run(vals)
print("== candle view arithmetic on 3 hand-made trades")
print("   expected: o=3 (block 100 log 2 is first), c=1, h=3, l=1, ou=1.5, cu=0.5, n=3, b=2, u=2, vq=3600, vu=1800")
print(out)
print("failed=", bad)
