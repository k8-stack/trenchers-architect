#!/usr/bin/env python3
"""Exactly-once proof on ft-1 for issue 9.

For every materialized view fed by pulse.trades, re-run the view's OWN SELECT
over the DEDUPLICATED raw rows of the window and compare, per key, with what
the view's target holds. A double-fold shows as actual > expected; a missed
fold as actual < expected. Also: raw duplicates (rows vs distinct keys).

usage: proof.py <W0 'YYYY-MM-DD hh:mm:ss'> <W1> <DAY YYYY-MM-DD>
"""
import subprocess, sys, json
W0, W1, DAY = sys.argv[1], sys.argv[2], sys.argv[3]
K = ["kubectl", "--context", "trenchers-testing", "-n", "ft-1", "exec", "clickhouse-0", "-c", "clickhouse", "--",
     "clickhouse-client", "--max_memory_usage", "8000000000", "-q"]
def q(sql):
    r = subprocess.run(K + [sql], capture_output=True, text=True)
    if r.returncode != 0:
        return "ERROR: " + r.stderr.strip()[:400]
    return r.stdout.strip()
as_select = {}
for line in q("SELECT name, as_select FROM system.tables WHERE database='pulse' AND engine='MaterializedView' FORMAT JSONEachRow").splitlines():
    d = json.loads(line); as_select[d["name"]] = d["as_select"]
RAW_WIN = f"(SELECT * FROM pulse.trades WHERE block_time >= toDateTime64('{W0}',3,'UTC') AND block_time < toDateTime64('{W1}',3,'UTC') + INTERVAL 1 SECOND LIMIT 1 BY slot, signature, event_index)"
RAW_DAY = f"(SELECT * FROM pulse.trades WHERE toDate(block_time) = toDate('{DAY}') LIMIT 1 BY slot, signature, event_index)"
VIEWS = [
  # mv, target, keys, counter columns, scope
  ("candles_1s_mv", "candles_1s", ["mint", "ts"], ["trades", "buys", "sells"], "win"),
  ("candles_usd_1s_mv", "candles_usd_1s", ["mint", "ts"], ["trades"], "win"),
  ("candles_q_1s_mv", "candles_q_1s", ["mint", "quote_mint", "ts"], ["trades"], "win"),
  ("pool_candles_1s_mv", "pool_candles_1s", ["mint", "pool", "ts"], ["trades"], "win"),
  ("mint_daily_mv", "mint_daily", ["mint", "day"], ["trades", "buys", "sells", "vol_lamports"], "day"),
  ("trader_pnl_daily_mv", "trader_pnl_daily", ["mint", "trader", "day"], ["buy_lamports", "sell_lamports"], "day"),
]
out = {"window": [W0, W1], "day": DAY}
out["raw_window"] = q(f"SELECT count(), uniqExact(slot, signature, event_index) FROM pulse.trades WHERE block_time >= toDateTime64('{W0}',3,'UTC') AND block_time < toDateTime64('{W1}',3,'UTC') + INTERVAL 1 SECOND")
out["raw_day"] = q(f"SELECT count(), uniqExact(slot, signature, event_index) FROM pulse.trades WHERE toDate(block_time) = toDate('{DAY}')")
for mv, tgt, keys, cols, scope in VIEWS:
    sel = as_select.get(mv)
    if not sel or "FROM pulse.trades" not in sel:
        out[mv] = "absent or not trades-fed"; continue
    src = RAW_WIN if scope == "win" else RAW_DAY
    exp_sql = sel.replace("FROM pulse.trades", "FROM " + src, 1)
    kl = ", ".join(keys)
    flt = (f"ts >= toDateTime('{W0}','UTC') AND ts <= toDateTime('{W1}','UTC')" if scope == "win" else f"day = toDate('{DAY}')")
    exp = f"SELECT {kl}, " + ", ".join(f"toInt64({c}) AS e_{c}" for c in cols) + f" FROM ({exp_sql})"
    act = f"SELECT {kl}, " + ", ".join(f"toInt64(sum({c})) AS a_{c}" for c in cols) + f" FROM pulse.{tgt} WHERE {flt} GROUP BY {kl}"
    cmp = (f"SELECT count() AS keys, countIf(" + " OR ".join(f"e_{c} != a_{c}" for c in cols) + ") AS mismatched_keys, "
           + ", ".join(f"sum(e_{c}) AS exp_{c}, sum(a_{c}) AS act_{c}" for c in cols)
           + f" FROM ({exp}) e FULL OUTER JOIN ({act}) a USING ({kl}) FORMAT JSONEachRow SETTINGS join_use_nulls = 0")
    out[mv] = q(cmp)
print(json.dumps(out, indent=1))
