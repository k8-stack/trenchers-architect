#!/usr/bin/env python3
"""Q01 step 3, preparation: real parameters for the four test tokens.

The four tokens were chosen by trade count from a full recount of robinhood.trades
(picks_raw.txt): the element at ceil(p * N) of the tokens sorted by (trade count, address),
N = 1,801,696 tokens with at least one trade.

Writes cases.json. Every value in it was read from the server by this script.
"""
import json, os, sys
sys.path.insert(0, os.path.dirname(__file__))
import ch

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOKENS = [
    ("median", "ca2f1299b6141f727fead98f4c84143b96176587"),
    ("p99", "9fa4398f6af8bd5b7ace3a4a176faacaeb9942e6"),
    ("p99.9", "4c4cddb8138c97b123375cf65b0456ae877410da"),
    ("busiest", "d0601ce157db5bdc3162bbac2a2c8af5320d9eec"),
]


def rows(sql):
    rc, out, err, _ = ch.run(sql + "\nFORMAT JSONEachRow")
    if rc != 0:
        raise SystemExit("prepare failed: " + err + "\n" + sql)
    return [json.loads(l) for l in out.splitlines() if l.strip()]


def one(sql):
    r = rows(sql)
    return r[0] if r else {}


cases = []
for label, t in TOKENS:
    T = f"unhex('{t}')"
    c = {"label": label, "token": t}
    c.update(one(f"""SELECT count() AS trades, countIf(side = 'buy') AS buys, uniqExact(trader) AS traders,
        toUnixTimestamp(min(block_time)) AS t0, toUnixTimestamp(max(block_time)) AS t1,
        toString(max(block_time)) AS t1_text, min(block_number) AS b0, max(block_number) AS b1,
        lower(hex(topK(1)(trader)[1])) AS top_trader, lower(hex(topK(1)(quote_token)[1])) AS most_traded_quote,
        uniqExact(quote_token) AS quotes
        FROM robinhood.trades WHERE token = {T}"""))
    c.update(one(f"""SELECT lower(hex(quote_token)) AS quote, lower(hex(creator)) AS creator, launchpad,
        toString(launch_kind) AS launch_kind, toString(asset_kind) AS asset_kind, toString(launch_block) AS launch_block
        FROM robinhood.tokens FINAL WHERE token = {T}"""))
    # the cursor of the second tape page: the 101st newest trade
    cur = rows(f"""SELECT toString(block_number) AS b, log_index AS l FROM robinhood.trades WHERE token = {T}
        ORDER BY block_number DESC, log_index DESC LIMIT 1 OFFSET 100""")
    if not cur:  # fewer than 101 trades: the cursor is the token's newest trade
        cur = rows(f"""SELECT toString(block_number) AS b, log_index AS l FROM robinhood.trades WHERE token = {T}
            ORDER BY block_number DESC, log_index DESC LIMIT 1""")
    c["cursor_block"], c["cursor_log_index"] = int(cur[0]["b"]), int(cur[0]["l"])
    c["holders_top100"] = [r["h"] for r in rows(f"""SELECT lower(hex(holder)) AS h FROM robinhood.balances
        WHERE token = {T} GROUP BY holder HAVING sum(delta_raw) > 0 ORDER BY sum(delta_raw) DESC, holder LIMIT 100""")]
    c["early_buyers"] = [r["w"] for r in rows(f"""SELECT lower(hex(trader)) AS w FROM
        (SELECT trader, block_number, log_index FROM robinhood.trades WHERE token = {T} AND side = 'buy'
         ORDER BY block_number ASC, log_index ASC LIMIT 2000)
        ORDER BY block_number ASC, log_index ASC LIMIT 1 BY trader LIMIT 100""")]
    pools = rows(f"""SELECT lower(hex(pool_id)) AS p, toString(kind) AS k FROM robinhood.pools_by_token FINAL
        WHERE token = {T} ORDER BY kind = 'v4' DESC, pool_id LIMIT 1""")
    c["pool"], c["pool_kind"] = (pools[0]["p"], pools[0]["k"]) if pools else ("00" * 32, "none")
    c["v4_pools"] = int(one(f"SELECT uniqExact(pool_id) AS n FROM robinhood.pools_by_token WHERE token = {T} AND kind = 'v4'")["n"])
    cases.append(c)

glob = {}
glob.update(one("SELECT toUnixTimestamp(max(block_time)) AS chain_now, toString(max(block_time)) AS chain_now_text, toString(max(number)) AS head_block FROM robinhood.blocks"))
glob.update(one("SELECT toString(now()) AS server_now, toString(uptime()) AS server_uptime_s, version() AS version"))
cr = rows("SELECT lower(hex(creator)) AS c, uniqExact(token) AS n FROM robinhood.tokens_by_creator GROUP BY creator ORDER BY n DESC, creator LIMIT 1")
glob["creator_most_launches"], glob["creator_most_launches_n"] = cr[0]["c"], int(cr[0]["n"])
cr = rows("SELECT lower(hex(creator)) AS c, uniqExact(token) AS n FROM robinhood.tokens_by_creator GROUP BY creator HAVING n = 1 ORDER BY creator LIMIT 1")
glob["creator_one_launch"] = cr[0]["c"]
w = one("SELECT toString(max(window_start)) AS w, toString(min(window_start)) AS w0, count() AS n FROM robinhood.ingest_log")
glob["ingest_log_newest_window"], glob["ingest_log_oldest_window"], glob["ingest_log_rows"] = w["w"], w["w0"], int(w["n"])
glob["tokens_1000"] = [r["t"] for r in rows("SELECT lower(hex(token)) AS t FROM robinhood.token_board GROUP BY token ORDER BY max(last_activity_time) DESC, token LIMIT 1000")]
glob["tx_hash"] = one("SELECT lower(hex(tx_hash)) AS h FROM robinhood.raw_transactions ORDER BY block_number DESC LIMIT 1").get("h", "")
json.dump({"global": glob, "cases": cases}, open(os.path.join(HERE, "cases.json"), "w"), indent=1)
for c in cases:
    print({k: (v if not isinstance(v, list) else len(v)) for k, v in c.items()})
print({k: (v if not isinstance(v, list) else len(v)) for k, v in glob.items()})
