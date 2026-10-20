"""Scratch-ClickHouse proof of the 0179 stage-check-swap repair.

Server: clickhouse/clickhouse-server:24.8.14.39 (prod's exact image) in ft-1.
Schema: prod's own DDL (system.tables.create_table_query, read 2026-10-20),
minus the cold-volume TTL/storage policy. Rebuild statements: three statements
prod ran on 2026-10-19 (system.query_log), verbatim. New statements: rendered
exactly as the branch's format strings render them.
"""
import json
import re
import sys
import time
import urllib.parse
import urllib.request

URL = "http://localhost:18123/"
DAY = 20261018
DAY_START = 1792281600  # 2026-10-18 00:00:00 UTC
OWNER = "789a5775-c8a2-4d85-b28d-778b5ed0d559"
RESULTS = []


def q(sql, **settings):
    params = {k: str(v) for k, v in settings.items()}
    url = URL + ("?" + urllib.parse.urlencode(params) if params else "")
    req = urllib.request.Request(url, data=sql.encode(), method="POST")
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            return r.read().decode()
    except urllib.error.HTTPError as e:
        raise RuntimeError(e.read().decode()[:600]) from None


def rows(sql, **s):
    out = q(sql + " FORMAT JSONCompact", **s)
    return json.loads(out)["data"]


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), detail))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail else ""))


def ddl(name):
    s = open(f"ddl_{name}.sql").read().strip()
    s = re.sub(r" TTL toDateTime\(block_time\) \+ toIntervalDay\(60\) TO VOLUME 'cold'", "", s)
    s = s.replace("storage_policy = 'hot_cold', ", "")
    return s


# ---------------------------------------------------------------- setup
q("DROP DATABASE IF EXISTS pulse SYNC")
q("CREATE DATABASE pulse")
for t in [
    "trades", "sol_usd_minute", "candle_repair_owner",
    "candles_1s", "candles_1m", "candles_q_1s", "candles_q_1m",
    "candles_usd_1s", "candles_usd_1m",
    "candles_1s_mv", "candles_1m_mv", "candles_q_1s_mv", "candles_q_1m_mv",
    "candles_usd_1s_mv", "candles_usd_1m_mv",
]:
    q(ddl(t))
mig = open(sys.argv[1]).read()
mig = "\n".join(l for l in mig.splitlines() if not l.lstrip().startswith("--"))
for stmt in [s.strip() for s in mig.split(";") if s.strip()]:
    q(stmt)
q(f"INSERT INTO pulse.candle_repair_owner (lane, owner) VALUES ('candle_repair', '{OWNER}')")

prod = {t: open(f"prod_reinsert_{t}.sql").read().strip() for t in ["candles_1s", "candles_q_1s", "candles_usd_1s"]}
MINTS = re.search(r"mint IN \(([^)]*)\)", prod["candles_1s"]).group(1)
mint_list = [m.strip().strip("'") for m in MINTS.split(",")]
A, B = mint_list[0], mint_list[1]
assert f"candle_rebuild_day:{DAY}" in prod["candles_1s"]

# Seed: trades for the batch's mints on DAY (quote leg on half of them, a
# trade-time sol_usd on every row), plus one mint OUTSIDE the batch.
OTHER = "OtherMintOutsideTheBatch1111111111111111pump"
def seed(mint, n, slot0, dedup=1):
    q(f"""INSERT INTO pulse.trades (block_time, slot, signature, event_index, mint, trader, creator,
        side, ix_name, sol_amount_lamports, token_amount_raw, token_decimals, token_decimals_known,
        fee_lamports, creator_fee_lamports, buyback_fee_lamports, is_mayhem,
        virtual_sol_reserves, virtual_token_reserves, real_sol_reserves, real_token_reserves,
        venue, quote_mint, quote_amount_raw, quote_decimals, quote_usd, sol_usd,
        pre_price_sol, post_price_sol, ohlc_main, tx_index)
      SELECT toDateTime64({DAY_START}, 3, 'UTC') + number * 41, {slot0} + number * 3,
        concat('{mint}', 'sig', toString(number)), toInt32(number % 2), '{mint}', 'trader', 'creator',
        if(number % 3 = 0, 'sell', 'buy'), if(number % 3 = 0, 'sell', 'buy'),
        100000000 + number * 1000, 5000000000 + number * 7, 6, 1, 0, 0, 0, 0,
        30000000000 + number * 1000, 1000000000000000 - number * 1000, 1000, 1000,
        'pump.fun', if(number % 2 = 0, 'USDCmint', ''), if(number % 2 = 0, 1000000 + number, 0),
        if(number % 2 = 0, 6, 0), if(number % 2 = 0, 1., 0.), 180. + (number % 7),
        0.00000003 + number * 1e-12, 0.000000031 + number * 1e-12, 2, toUInt32(number % 50)
      FROM numbers({n})""", insert_deduplicate=dedup)

seed(A, 300, 380_000_000)
seed(B, 120, 380_100_000)
for m in mint_list[2:]:
    seed(m, 40, 380_200_000 + hash(m) % 1000 * 100)
seed(OTHER, 50, 380_400_000)

def live(table, mints=None):
    where = f"WHERE mint IN ({', '.join(repr(m) for m in (mints or mint_list))})"
    r = rows(f"SELECT mint, toUInt64(sum(trades)), toUInt64(sum(buys)), toUInt64(sum(sells)) FROM pulse.{table} {where} AND toYYYYMMDD(ts) = {DAY} GROUP BY mint ORDER BY mint")
    return {m: (int(t), int(b), int(s)) for m, t, b, s in r}

def raw(mints=None):
    ms = ", ".join(repr(m) for m in (mints or mint_list))
    r = rows(f"SELECT mint, toUInt64(count()), toUInt64(countIf(side = 'buy')), toUInt64(countIf(side != 'buy')) FROM pulse.trades FINAL WHERE mint IN ({ms}) AND toYYYYMMDD(block_time) = {DAY} GROUP BY mint ORDER BY mint", do_not_merge_across_partitions_select_final=1)
    return {m: (int(t), int(b), int(s)) for m, t, b, s in r}

truth = raw()
check("views folded the seeded trades exactly once (1s, 1m, usd_1m)",
      live("candles_1s") == truth and live("candles_1m") == truth and live("candles_usd_1m") == truth,
      f"truth A={truth[A]}")

# Break mint A the way prod breaks: a replay that trades dedups away but the
# views fold again (insert_deduplicate=0 on a new block = a second physical row).
q(f"INSERT INTO pulse.trades SELECT * FROM pulse.trades WHERE mint = '{A}' SETTINGS insert_deduplicate = 0")
q("OPTIMIZE TABLE pulse.trades FINAL")
broken = live("candles_1m")
check("mint A is double-folded in every rung, trades still exact",
      broken[A][0] == 2 * truth[A][0] and live("candles_usd_1m")[A][0] == 2 * truth[A][0] and raw() == truth,
      f"1m A={broken[A]}")

FAMILIES = {
    "candles_1s": ("mint, ts, open, high, low, close, vol_sol, vol_token, trades, buys, sells, vol_sol_off, vol_token_off, trades_off, buys_off, sells_off, split_trades", "mint, ts"),
    "candles_q_1s": ("mint, quote_mint, ts, open, high, low, close, vol_sol, vol_quote, vol_token, trades, buys, sells, vol_quote_off, vol_token_off, trades_off, buys_off, sells_off, split_trades", "mint, quote_mint, ts"),
    "candles_usd_1s": ("mint, ts, open, high, low, close, vol_sol, vol_usd, vol_token, trades, buys, sells", "mint, ts"),
}
OWNER_IS = f"(SELECT argMax(owner, at) FROM pulse.candle_repair_owner WHERE lane = 'candle_repair') = '{OWNER}'"
SETTINGS = re.search(r"(SETTINGS max_threads = 1, .*use_skip_indexes_if_final = 1)", prod["candles_1s"]).group(1)
MARKER = f"/* candle_rebuild_day:{DAY} */"
STAGES = [f"pulse.{t}_repair_stage" for t in ["candles_1s", "candles_q_1s", "candles_usd_1s", "candles_1m", "candles_q_1m", "candles_usd_1m"]]

def clear_stage_sql(stage, owner=OWNER):
    return (f"DELETE FROM {stage} WHERE toYYYYMMDD(ts) = {DAY} AND "
            f"(SELECT argMax(owner, at) FROM pulse.candle_repair_owner WHERE lane = 'candle_repair') = '{owner}' "
            f"SETTINGS lightweight_deletes_sync = 2, max_execution_time = 300 {MARKER}")

def stage_insert_sql(table):
    s = prod[table]
    return s.replace(f"INSERT INTO pulse.{table} (", f"INSERT INTO pulse.{table}_repair_stage (", 1)

def publish_sql(table, owner=OWNER):
    cols, order = FAMILIES[table]
    return (f"INSERT INTO pulse.{table} ({cols}) SELECT {cols} FROM pulse.{table}_repair_stage "
            f"WHERE toYYYYMMDD(ts) = {DAY} AND mint IN ({MINTS}) AND "
            f"(SELECT argMax(owner, at) FROM pulse.candle_repair_owner WHERE lane = 'candle_repair') = '{owner}' "
            f"ORDER BY {order} {SETTINGS} {MARKER}")

def delete_sql(table):
    return (f"DELETE FROM pulse.{table} WHERE mint IN ({MINTS}) AND ts >= toDateTime({DAY_START}) "
            f"AND ts < toDateTime({DAY_START + 86400}) AND {OWNER_IS} "
            f"SETTINGS lightweight_deletes_sync = 2, max_execution_time = 300 {MARKER}")

def stage_all():
    for st in STAGES:
        q(clear_stage_sql(st))
    for t in prod:
        q(stage_insert_sql(t), insert_deduplicate=0, max_query_size=4194304)

def staged(table):
    r = rows(f"SELECT mint, toUInt64(sum(trades)), toUInt64(sum(buys)), toUInt64(sum(sells)) FROM pulse.{table}_repair_stage WHERE toYYYYMMDD(ts) = {DAY} AND mint IN ({MINTS}) GROUP BY mint ORDER BY mint")
    return {m: (int(t), int(b), int(s)) for m, t, b, s in r}

def swap(token):
    for t in ["candles_1m", "candles_q_1m", "candles_usd_1m", "candles_1s", "candles_q_1s", "candles_usd_1s"]:
        q(delete_sql(t))
    for t, sfx in [("candles_1s", ""), ("candles_q_1s", ":quote"), ("candles_usd_1s", ":usd")]:
        q(publish_sql(t), insert_deduplicate=1, deduplicate_blocks_in_dependent_materialized_views=1, insert_deduplication_token=token + sfx, max_query_size=4194304)

def snapshot():
    return {t: live(t, mint_list + [OTHER]) for t in ["candles_1s", "candles_1m", "candles_q_1m", "candles_usd_1s", "candles_usd_1m"]}

# ---------------------------------------------------------------- 1. stage
before = snapshot()
stage_all()
check("STAGE: prod's rebuild statements run unchanged into the stage tables",
      staged("candles_1s") == truth and staged("candles_usd_1s") == truth, f"staged A={staged('candles_1s').get(A)}")
check("STAGE: no live rung changed (no view reads a stage; 1m not cascaded)", snapshot() == before)
q_staged = rows(f"SELECT count() FROM pulse.candles_q_1s_repair_stage WHERE toYYYYMMDD(ts) = {DAY}")[0][0]
check("STAGE: the quote family staged too", int(q_staged) > 0, f"rows={q_staged}")

# Restaging after a clear leaves exactly one copy (no dedup window on stages).
stage_all()
check("RESTAGE: clear-then-stage again holds one copy, not two", staged("candles_1s") == truth)

# A stage attempt that FAILS part way (memory limit), then a retry.
try:
    for st in STAGES:
        q(clear_stage_sql(st))
    q(stage_insert_sql("candles_1s").replace("max_memory_usage = 4000000000", "max_memory_usage = 3000000"),
      insert_deduplicate=0, max_query_size=4194304)
    check("FAIL-STAGE: the memory limit was hit", False, "insert unexpectedly succeeded")
except RuntimeError as e:
    check("FAIL-STAGE: the memory limit was hit (Code 241)", "241" in e.args[0] or "MEMORY_LIMIT" in e.args[0], e.args[0][:90])
check("FAIL-STAGE: every live row is as it was", snapshot() == before)
stage_all()
check("FAIL-STAGE: the retry from a cleared stage is exact", staged("candles_1s") == truth)

# ---------------------------------------------------------------- 2. ledger + fence
def mark(state, owner=OWNER, ver=None):
    ver = ver or int(time.time() * 1000) * 1024 + (1 if state == "published" else 0)
    q(f"INSERT INTO pulse.candle_repair_publish (day, state, target, mints, owner, ver) "
      f"SELECT {DAY}, '{state}', '1s', [{MINTS}], '{owner}', {ver} WHERE "
      f"(SELECT argMax(owner, at) FROM pulse.candle_repair_owner WHERE lane = 'candle_repair') = '{owner}'")

PENDING = ("SELECT day, last_target, last_mints FROM (SELECT day, argMax(state, ver) AS last_state, "
           "argMax(target, ver) AS last_target, argMax(mints, ver) AS last_mints "
           "FROM pulse.candle_repair_publish GROUP BY day) WHERE last_state = 'publishing' "
           "ORDER BY day DESC SETTINGS max_threads = 1, max_execution_time = 30")
mark("publishing", owner="someone-else")
check("FENCE: a ledger write from a stepped-down worker lands nothing",
      rows("SELECT count() FROM pulse.candle_repair_publish")[0][0] in (0, "0"))
mark("publishing")
pend = rows(PENDING)
check("LEDGER: the 'publishing' row reads back as owed, with its mints",
      len(pend) == 1 and pend[0][0] == DAY and pend[0][1] == "1s" and sorted(pend[0][2]) == sorted(mint_list), str(pend)[:120])

# ---------------------------------------------------------------- 3. swap
try:
    q(publish_sql("candles_1s", owner="someone-else"), insert_deduplicate=1, deduplicate_blocks_in_dependent_materialized_views=1, insert_deduplication_token="x", max_query_size=4194304)
except RuntimeError as e:
    print("note:", e.args[0][:120])
check("FENCE: a copy from a stepped-down worker lands nothing",
      all(live("candles_1s").get(m) == before["candles_1s"].get(m) for m in mint_list))

swap("candle-repair:20261018:1:0")
after = snapshot()
check("SWAP: 1s exact for every batch mint", after["candles_1s"] == {**truth, OTHER: before["candles_1s"][OTHER]})
check("SWAP: 1m exact through the cascade (not doubled)", after["candles_1m"] == {**truth, OTHER: before["candles_1m"][OTHER]})
check("SWAP: USD 1s and 1m exact", after["candles_usd_1m"] == {**truth, OTHER: before["candles_usd_1m"][OTHER]}
      and after["candles_usd_1s"] == {**truth, OTHER: before["candles_usd_1s"][OTHER]})
check("SWAP: quote 1m rebuilt through its own cascade", after["candles_q_1m"].get(A, (0,))[0] > 0 and
      after["candles_q_1m"].get(A) != before["candles_q_1m"].get(A), f"{before['candles_q_1m'].get(A)} -> {after['candles_q_1m'].get(A)}")
check("SWAP: the mint outside the batch untouched", all(after[t][OTHER] == before[t][OTHER] for t in after))

# Retry of a copy the server already applied, same token: dropped, not doubled.
for t, sfx in [("candles_1s", ""), ("candles_q_1s", ":quote"), ("candles_usd_1s", ":usd")]:
    q(publish_sql(t), insert_deduplicate=1, deduplicate_blocks_in_dependent_materialized_views=1, insert_deduplication_token="candle-repair:20261018:1:0" + sfx, max_query_size=4194304)
check("RETRY: a re-sent copy under its own token is deduplicated in 1s AND in every cascaded 1m rung", snapshot() == after)

# The trap the per-run token avoids: the SAME token after a DELETE is dropped.
for t in ["candles_1m", "candles_1s"]:
    q(delete_sql(t))
q(publish_sql("candles_1s"), insert_deduplicate=1, deduplicate_blocks_in_dependent_materialized_views=1, insert_deduplication_token="candle-repair:20261018:1:0", max_query_size=4194304)
trap = live("candles_1s")
check("TRAP (why every run takes a fresh token): an old token after a DELETE copies nothing", A not in trap, str(trap.get(A)))

# RESUME after a copy that never landed: delete again + copy under a NEW token.
swap("candle-repair:20261018:2:0")
check("RESUME: delete + copy from the same stage, new token, is exact again",
      live("candles_1s") == truth and live("candles_1m") == truth and live("candles_usd_1m") == truth)

# A copy that FAILS after the delete (memory limit on the copy), then the resume.
for t in ["candles_1m", "candles_q_1m", "candles_usd_1m", "candles_1s", "candles_q_1s", "candles_usd_1s"]:
    q(delete_sql(t))
try:
    q(publish_sql("candles_1s").replace("max_memory_usage = 4000000000", "max_memory_usage = 1000"),
      insert_deduplicate=1, deduplicate_blocks_in_dependent_materialized_views=1, insert_deduplication_token="candle-repair:20261018:3:0", max_query_size=4194304)
    print("note: tiny-memory copy succeeded")
except RuntimeError as e:
    print("copy failed as injected:", e.args[0][:100])
check("FAIL-COPY: the stage still holds the batch after a failed copy", staged("candles_1s") == truth)
swap("candle-repair:20261018:4:0")
check("FAIL-COPY: the resumed copy is exact (no half-landed blocks doubled)",
      live("candles_1s") == truth and live("candles_1m") == truth and live("candles_usd_1m") == truth)

mark("published")
check("LEDGER: a 'published' row clears the owed state", rows(PENDING) == [])
for st in STAGES:
    q(clear_stage_sql(st))
check("CLEAR: the stage reads empty after the clear", staged("candles_1s") == {})

# A trade of the batch landing AFTER the stage read: the check sees it.
stage_all()
q(f"""INSERT INTO pulse.trades (block_time, slot, signature, event_index, mint, trader, creator, side, ix_name,
     sol_amount_lamports, token_amount_raw, token_decimals, token_decimals_known, fee_lamports, creator_fee_lamports,
     buyback_fee_lamports, is_mayhem, virtual_sol_reserves, virtual_token_reserves, real_sol_reserves,
     real_token_reserves, venue, sol_usd, pre_price_sol, post_price_sol, ohlc_main)
   VALUES (toDateTime64({DAY_START} + 50000, 3, 'UTC'), 380099999, 'latesig', 0, '{A}', 't', 'c', 'buy', 'buy',
     100000000, 5000000000, 6, 1, 0, 0, 0, 0, 30000000000, 1000000000000000, 1000, 1000, 'pump.fun', 181.,
     0.00000003, 0.000000031, 2)""")
check("CHECK: a trade landing after the stage read makes the stage disagree (no delete)",
      staged("candles_1s")[A][0] + 1 == raw()[A][0])

print()
fails = [n for n, ok, _ in RESULTS if not ok]
print(f"{len(RESULTS) - len(fails)}/{len(RESULTS)} passed")
sys.exit(1 if fails else 0)
