#!/usr/bin/env python3
"""Q01 step 4: are the answers right, not only free of errors? 20 sampled tokens.

The sample (deterministic, written to sanity/sample.tsv):
  * the 4 test tokens (median, 99th, 99.9th percentile, busiest),
  * 8 tokens with at least one trade, 4 with at least 1,000 trades and 4 with at least
    50,000 trades, each group ordered by cityHash64(token) (a fixed pseudo-random order).

Per token:
  A. header state (token_state FINAL) against a recount from trades;
  B. the tape (the read API's TP1 text) is in chain order, newest first, with no key twice,
     and starts at the token's newest trade;
  C. the bars (candles_1m, candles_1h) and token_trader_stats add up to the trade count.
Writes sanity/checks.tsv (one line per token and check) and prints a summary.
"""
import json, os, sys
sys.path.insert(0, os.path.dirname(__file__))
import ch, statements

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(HERE, "sanity")
os.makedirs(OUT, exist_ok=True)


def rows(sql, db=None):
    rc, out, err, _ = ch.run(sql + "\nFORMAT JSONEachRow", extra={"database": db} if db else None)
    if rc != 0:
        raise SystemExit("sanity statement failed: " + err + "\n" + sql)
    return [json.loads(l) for l in out.splitlines() if l.strip()]


cases = json.load(open(os.path.join(HERE, "cases.json")))["cases"]
sample = [(c["label"], c["token"]) for c in cases]
have = {t for _, t in sample}
for label, floor, n in (("any size", 1, 8), ("1,000 trades or more", 1000, 4), ("50,000 trades or more", 50000, 4)):
    got = rows(f"""SELECT lower(hex(token)) AS t FROM robinhood.token_state FINAL
                   WHERE trades >= {floor} ORDER BY cityHash64(token) LIMIT {n + 8}""")
    k = 0
    for r in got:
        if r["t"] not in have and k < n:
            sample.append((label, r["t"])); have.add(r["t"]); k += 1
with open(os.path.join(OUT, "sample.tsv"), "w") as f:
    for label, t in sample:
        f.write(f"{label}\t{t}\n")

TRADE_SELECT, _ = statements.lit(statements.F_READ, "toString(block_number) AS j_block, log_index, ")
TAPE, _ = statements.lit(statements.F_READ, "SELECT {TRADE_SELECT}\nFROM trades")

checks = []


def check(token, label, name, state, recount, ok, note=""):
    checks.append(dict(token=token, group=label, check=name, stored=state, recount=recount, ok=ok, note=note))


def close(a, b, rel=1e-6):
    a, b = float(a), float(b)
    return abs(a - b) <= rel * max(abs(a), abs(b), 1e-300)


for label, t in sample:
    T = f"unhex('{t}')"
    s = rows(f"""SELECT toString(trades) AS trades, toString(buys) AS buys, toString(sells) AS sells,
        toString(last_trade_block) AS last_trade_block, toUnixTimestamp(last_trade_time) AS last_trade_time,
        last_price_raw, volume_usd, toString(volume_quote_raw) AS volume_quote_raw, lower(hex(quote_token)) AS quote,
        ath_price_raw, launchpad, toString(holders) AS holders, ledger_ok, graduated,
        toString(as_of_block) AS as_of_block, count() AS state_rows
        FROM robinhood.token_state FINAL WHERE token = {T}
        GROUP BY ALL""")
    if len(s) != 1:
        check(t, label, "one state row", len(s), 1, False, "token_state FINAL returned %d rows" % len(s))
        continue
    s = s[0]
    Q = f"unhex('{s['quote']}')"
    r = rows(f"""SELECT toString(count()) AS trades, toString(countIf(side = 'buy')) AS buys,
        toString(countIf(side = 'sell')) AS sells, toString(max(block_number)) AS last_trade_block,
        toUnixTimestamp(max(block_time)) AS last_trade_time,
        argMax(price_raw, (block_number, log_index)) AS last_price_any_quote,
        argMaxIf(price_raw, (block_number, log_index), quote_token = {Q}) AS last_price_primary_quote,
        sum(toFloat64(quote_amount_raw) * usd_per_quote_raw) AS volume_usd,
        toString(sum(quote_amount_raw)) AS volume_quote_all, toString(sumIf(quote_amount_raw, quote_token = {Q})) AS volume_quote_primary,
        max(price_raw) AS max_price_any_quote, maxIf(price_raw, quote_token = {Q}) AS max_price_primary_quote,
        toString(uniqExact(block_number, log_index)) AS distinct_keys, toString(uniqExact(quote_token)) AS quotes,
        toString(countIf(usd_per_quote_raw = 0)) AS trades_without_rate
        FROM robinhood.trades WHERE token = {T}""")[0]
    note = f"launchpad {s['launchpad']}, {r['quotes']} quote asset(s)"
    for f in ("trades", "buys", "sells", "last_trade_block", "last_trade_time"):
        check(t, label, "state." + f, s[f], r[f], str(s[f]) == str(r[f]), note)
    check(t, label, "no trade key twice", r["trades"], r["distinct_keys"], r["trades"] == r["distinct_keys"], note)
    lp_ok = close(s["last_price_raw"], r["last_price_any_quote"]) or close(s["last_price_raw"], r["last_price_primary_quote"])
    check(t, label, "state.last_price_raw", s["last_price_raw"],
          f"{r['last_price_any_quote']} (any quote) / {r['last_price_primary_quote']} (primary quote)", lp_ok, note)
    check(t, label, "state.volume_usd", s["volume_usd"], r["volume_usd"], close(s["volume_usd"], r["volume_usd"], 1e-6),
          note + f", {r['trades_without_rate']} trades without a dollar rate")
    vq_ok = s["volume_quote_raw"] in (r["volume_quote_all"], r["volume_quote_primary"])
    check(t, label, "state.volume_quote_raw", s["volume_quote_raw"],
          f"{r['volume_quote_all']} (all quotes) / {r['volume_quote_primary']} (primary quote)", vq_ok, note)
    ath_ok = close(s["ath_price_raw"], r["max_price_any_quote"]) or close(s["ath_price_raw"], r["max_price_primary_quote"])
    check(t, label, "state.ath_price_raw", s["ath_price_raw"],
          f"{r['max_price_any_quote']} (any quote) / {r['max_price_primary_quote']} (primary quote)", ath_ok, note)

    # B. the tape, the read API's own text
    tape = rows(statements.rfmt(TAPE, t, TRADE_SELECT=TRADE_SELECT, trader="", before="", limit=101), db="robinhood")
    keys = [(int(x["j_block"]), int(x["log_index"])) for x in tape]
    ordered = all(keys[i] > keys[i + 1] for i in range(len(keys) - 1))
    check(t, label, "tape newest first, strictly descending (block, log index)", len(keys), min(101, int(r["trades"])),
          ordered and len(keys) == min(101, int(r["trades"])), note)
    check(t, label, "tape starts at the newest trade", keys[0][0] if keys else "", r["last_trade_block"],
          bool(keys) and str(keys[0][0]) == r["last_trade_block"], note)
    times = [int(x["j_time"]) for x in tape]
    check(t, label, "tape times never increase going down", "", "", all(times[i] >= times[i + 1] for i in range(len(times) - 1)), note)

    # C. bars and trader totals add up to the trades
    b = rows(f"""SELECT
        (SELECT (toString(sum(trades)), toString(sum(buys)), sum(volume_usd)) FROM robinhood.candles_1m WHERE token = {T}) AS m,
        (SELECT (toString(sum(trades)), toString(sum(buys)), sum(volume_usd)) FROM robinhood.candles_1h WHERE token = {T}) AS h,
        (SELECT (toString(sum(buys)), toString(sum(sells))) FROM robinhood.token_trader_stats WHERE token = {T}) AS ts""")[0]
    check(t, label, "candles_1m sum(trades)", b["m"][0], r["trades"], b["m"][0] == r["trades"], note)
    check(t, label, "candles_1m sum(buys)", b["m"][1], r["buys"], b["m"][1] == r["buys"], note)
    check(t, label, "candles_1m sum(volume_usd)", b["m"][2], r["volume_usd"], close(b["m"][2], r["volume_usd"], 1e-6), note)
    check(t, label, "candles_1h sum(trades)", b["h"][0], r["trades"], b["h"][0] == r["trades"], note)
    check(t, label, "candles_1h sum(buys)", b["h"][1], r["buys"], b["h"][1] == r["buys"], note)
    check(t, label, "candles_1h sum(volume_usd)", b["h"][2], r["volume_usd"], close(b["h"][2], r["volume_usd"], 1e-6), note)
    check(t, label, "token_trader_stats sum(buys)", b["ts"][0], r["buys"], b["ts"][0] == r["buys"], note)
    check(t, label, "token_trader_stats sum(sells)", b["ts"][1], r["sells"], b["ts"][1] == r["sells"], note)

with open(os.path.join(OUT, "checks.tsv"), "w") as f:
    f.write("token\tgroup\tcheck\tstored\trecount\tok\tnote\n")
    for c in checks:
        f.write("\t".join(str(c[k]) for k in ("token", "group", "check", "stored", "recount", "ok", "note")) + "\n")
by = {}
for c in checks:
    by.setdefault(c["check"], [0, 0])[0 if c["ok"] else 1] += 1
for k, (ok, bad) in by.items():
    print(f"{k:60} ok {ok:3}  differs {bad}")
for c in checks:
    if not c["ok"]:
        print("DIFF", c["token"], c["group"], "|", c["check"], "| stored", c["stored"], "| recount", c["recount"], "|", c["note"])
