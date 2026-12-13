#!/usr/bin/env python3
"""Read benchmark for solana.* (schema v1). Runs on the ClickHouse VM.

For every read and every key class (busiest, p99.9, p99, median coin): one cold run
(server caches and the OS page cache dropped) and three warm runs. Each run's rows read,
bytes read, parts, marks, memory and time come from system.query_log, never from the
client. Output: bench/results.tsv and a table on stdout.
"""
import json, subprocess, sys, time, uuid

def ch(sql, fmt="TSV", qid=None, settings=""):
    cmd = ["clickhouse-client", "--format", fmt]
    if qid:
        cmd += ["--query_id", qid]
    cmd += ["-q", sql + (" SETTINGS " + settings if settings else "")]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip()[:400])
    return r.stdout.strip()

def drop_caches():
    for q in ("SYSTEM DROP MARK CACHE", "SYSTEM DROP UNCOMPRESSED CACHE", "SYSTEM DROP QUERY CACHE",
              "SYSTEM DROP PRIMARY INDEX CACHE", "SYSTEM DROP INDEX MARK CACHE", "SYSTEM DROP INDEX UNCOMPRESSED CACHE"):
        try:
            ch(q)
        except RuntimeError:
            pass
    subprocess.run(["sudo", "sh", "-c", "sync; echo 3 > /proc/sys/vm/drop_caches"], check=False)

# ---- keys -----------------------------------------------------------------
def keys():
    k = {}
    total = int(ch("SELECT count() FROM solana.coin_state"))
    ranks = {"busiest": 0, "p99.9": int(total * 0.001), "p99": int(total * 0.01), "median": int(total * 0.5)}
    for name, off in ranks.items():
        row = ch(f"SELECT hex(mint), trades + trades_off, toUnixTimestamp(first_trade_time), toUnixTimestamp(last_trade_time) "
                 f"FROM solana.coin_state ORDER BY trades + trades_off DESC, mint LIMIT 1 OFFSET {off}").split("\t")
        k[name] = {"mint": row[0], "trades": int(row[1]), "first": int(row[2]), "last": int(row[3])}
    busy = k["busiest"]["mint"]
    row = ch(f"SELECT hex(trader), sum(buys + sells) c FROM solana.positions WHERE mint = unhex('{busy}') GROUP BY trader ORDER BY c DESC LIMIT 1").split("\t")
    k["heavy_wallet"] = {"trader": row[0], "trades": int(row[1])}
    row = ch(f"SELECT hex(trader), sum(buys + sells) c FROM solana.positions WHERE mint = unhex('{busy}') GROUP BY trader HAVING c >= 20 ORDER BY c, trader LIMIT 1").split("\t")
    k["light_wallet"] = {"trader": row[0], "trades": int(row[1])}
    row = ch("SELECT hex(creator), count() c FROM solana.launches GROUP BY creator ORDER BY c DESC LIMIT 1").split("\t")
    k["creator"] = {"creator": row[0], "coins": int(row[1])}
    row = ch("SELECT symbol, count() c FROM solana.launches GROUP BY symbol ORDER BY c DESC LIMIT 1 OFFSET 100").split("\t")
    k["symbol"] = {"symbol": row[0], "coins": int(row[1])}
    hexes = ch("SELECT hex(mint) FROM solana.coin_state ORDER BY last_trade_time DESC, mint LIMIT 50").split()
    k["batch50"] = ",".join(f"unhex('{h}')" for h in hexes)
    row = ch("SELECT hex(trader), count() c FROM solana.positions_by_trader GROUP BY trader ORDER BY c DESC LIMIT 1").split("\t")
    k["bot_wallet"] = {"trader": row[0], "rows": int(row[1])}
    return k

# ---- statements -----------------------------------------------------------
def coin_reads(m, c):
    hi = c["last"] + 1
    return {
        "card_state (coin_state point read)":
            f"SELECT mint, last_price, last_trade_time, ath_price, trades, buys, sells, graduated, lp_burned FROM solana.coin_state WHERE mint = unhex('{m}') ORDER BY version DESC LIMIT 1",
        "card_launch (launches point read)":
            f"SELECT name, symbol, uri, creator, venue, block_time, decimals, supply_raw FROM solana.launches WHERE mint = unhex('{m}') ORDER BY slot LIMIT 1",
        "tape_newest_100":
            f"SELECT block_time, slot, tx_index, event_index, signature, side, trader, quote_amount_raw, token_amount_raw, price FROM solana.trades WHERE mint = unhex('{m}') ORDER BY mint DESC, slot DESC, tx_index DESC, event_index DESC LIMIT 100",
        "tape_oldest_100 (early buyers)":
            f"SELECT block_time, slot, signature, side, trader, quote_amount_raw FROM solana.trades WHERE mint = unhex('{m}') ORDER BY mint, slot, tx_index, event_index LIMIT 100",
        "chart_1m_24h":
            f"SELECT ts, argMax(open_raw, version), argMax(high_raw, version), argMax(low_raw, version), argMax(close_raw, version), argMax(vol_lamports, version), argMax(trades, version) FROM solana.candles_1m WHERE mint = unhex('{m}') AND ts >= toDateTime({hi}) - 86400 AND ts < toDateTime({hi}) GROUP BY ts ORDER BY ts LIMIT 2000",
        "chart_1m_2000_bars":
            f"SELECT ts, argMax(open_raw, version), argMax(high_raw, version), argMax(low_raw, version), argMax(close_raw, version), argMax(vol_lamports, version) FROM solana.candles_1m WHERE mint = unhex('{m}') AND ts < toDateTime({hi}) GROUP BY ts ORDER BY ts DESC LIMIT 2000",
        "chart_1h_all":
            f"SELECT ts, argMax(open_raw, version), argMax(high_raw, version), argMax(low_raw, version), argMax(close_raw, version), argMax(vol_lamports, version) FROM solana.candles_1h WHERE mint = unhex('{m}') GROUP BY ts ORDER BY ts LIMIT 5000",
        "chart_1d_all":
            f"SELECT ts, argMax(high_raw, version), argMax(low_raw, version), argMax(close_raw, version), argMax(vol_lamports, version) FROM solana.candles_1d WHERE mint = unhex('{m}') GROUP BY ts ORDER BY ts",
        "chart_1s_1000s_from_trades":
            f"SELECT toStartOfInterval(block_time, toIntervalSecond(1)) AS t, argMin(price, (slot, tx_index, event_index)), max(price), min(price), argMax(price, (slot, tx_index, event_index)), sum(quote_amount_raw), count() FROM solana.trades WHERE mint = unhex('{m}') AND block_time >= toDateTime({hi}) - 1000 AND block_time < toDateTime({hi}) AND main_pool = 1 GROUP BY t ORDER BY t LIMIT 2000",
        "chart_15s_2000_bars_from_trades":
            f"SELECT toStartOfInterval(block_time, toIntervalSecond(15)) AS t, argMin(price, (slot, tx_index, event_index)), max(price), min(price), argMax(price, (slot, tx_index, event_index)), sum(quote_amount_raw), count() FROM solana.trades WHERE mint = unhex('{m}') AND block_time >= toDateTime({hi}) - 30000 AND block_time < toDateTime({hi}) AND main_pool = 1 GROUP BY t ORDER BY t LIMIT 2000",
        "marks_24h_top3_per_minute":
            f"SELECT intDiv(toUnixTimestamp(block_time), 60) * 60 AS bucket, side, count(), groupArraySorted(3)((0 - toInt64(quote_amount_raw), toUnixTimestamp(block_time), signature, trader)) FROM solana.trades WHERE mint = unhex('{m}') AND block_time >= toDateTime({hi}) - 86400 AND block_time < toDateTime({hi}) AND main_pool = 1 GROUP BY bucket, side ORDER BY bucket",
        "top_traders_100":
            f"SELECT trader, sum(buys), sum(sells), toInt64(sum(got_lamports)) - toInt64(sum(spent_lamports) * least(1., sum(sold_raw) / greatest(sum(bought_raw), 1))) AS realized FROM solana.positions WHERE mint = unhex('{m}') GROUP BY trader ORDER BY realized DESC LIMIT 100",
        "recount_coin (audit)":
            f"SELECT count(), countIf(side = 'buy'), sum(quote_amount_raw), max(price) FROM solana.trades WHERE mint = unhex('{m}')",
    }

def other_reads(k):
    busy = k["busiest"]["mint"]
    hw, lw = k["heavy_wallet"]["trader"], k["light_wallet"]["trader"]
    return {
        ("card_batch_50 (coin_state)", "50 coins"):
            f"SELECT mint, last_price, last_trade_time, ath_price, trades, graduated FROM solana.coin_state WHERE mint IN ({k['batch50']}) ORDER BY mint, version DESC LIMIT 1 BY mint",
        ("card_batch_50 (launches)", "50 coins"):
            f"SELECT mint, name, symbol, uri, creator, venue, block_time FROM solana.launches WHERE mint IN ({k['batch50']}) ORDER BY mint, slot LIMIT 1 BY mint",
        ("card_batch_50 (token_meta)", "50 coins"):
            f"SELECT mint, image_url, twitter, website, dex_paid FROM solana.token_meta WHERE mint IN ({k['batch50']}) ORDER BY mint, version DESC LIMIT 1 BY mint",
        ("windows_24h_batch_50 (candles_1m)", "50 coins"):
            f"SELECT mint, sum(v), sum(b), sum(s), argMin(o, t), argMax(c, t) FROM (SELECT mint, ts AS t, argMax(vol_lamports, version) v, argMax(buys, version) b, argMax(sells, version) s, argMax(open_raw, version) o, argMax(close_raw, version) c FROM solana.candles_1m WHERE mint IN ({k['batch50']}) AND ts >= (SELECT max(last_trade_time) FROM solana.coin_state) - 86400 GROUP BY mint, ts) GROUP BY mint",
        ("wallet_in_coin tape, light wallet", f"busiest coin, wallet with {k['light_wallet']['trades']} trades"):
            f"SELECT block_time, slot, signature, side, quote_amount_raw, price FROM solana.trades WHERE mint = unhex('{busy}') AND trader = unhex('{lw}') ORDER BY mint DESC, slot DESC, tx_index DESC, event_index DESC LIMIT 200",
        ("wallet_in_coin tape, heavy wallet", f"busiest coin, wallet with {k['heavy_wallet']['trades']} trades"):
            f"SELECT block_time, slot, signature, side, quote_amount_raw, price FROM solana.trades WHERE mint = unhex('{busy}') AND trader = unhex('{hw}') ORDER BY mint DESC, slot DESC, tx_index DESC, event_index DESC LIMIT 200",
        ("holder_totals (mint, 200 traders)", "busiest coin"):
            f"SELECT trader, sum(buys), sum(sells), sum(bought_raw), sum(sold_raw), sum(spent_lamports), sum(got_lamports) FROM solana.positions WHERE mint = unhex('{busy}') AND trader IN (SELECT trader FROM solana.positions WHERE mint = unhex('{busy}') LIMIT 200) GROUP BY trader",
        ("wallet_page (positions_by_trader), light wallet", "all its coins"):
            f"SELECT mint, min(first_trade), max(last_trade), sum(buys), sum(sells), sum(spent_lamports), sum(got_lamports), sum(spent_usd), sum(got_usd) FROM solana.positions_by_trader WHERE trader = unhex('{lw}') GROUP BY mint ORDER BY max(last_trade) DESC LIMIT 100",
        ("wallet_page (positions_by_trader), busiest bot", "all its coins"):
            f"SELECT mint, min(first_trade), max(last_trade), sum(buys), sum(sells), sum(spent_lamports), sum(got_lamports), sum(spent_usd), sum(got_usd) FROM solana.positions_by_trader WHERE trader = unhex('{k['bot_wallet']['trader']}') GROUP BY mint ORDER BY max(last_trade) DESC LIMIT 100",
        ("wallet_in_coin tape, busiest bot", "busiest coin"):
            f"SELECT block_time, slot, signature, side, quote_amount_raw, price FROM solana.trades WHERE mint = unhex('{busy}') AND trader = unhex('{k['bot_wallet']['trader']}') ORDER BY mint DESC, slot DESC, tx_index DESC, event_index DESC LIMIT 200",
        ("wallet_page WITHOUT the copy (positions), light wallet", "all its coins"):
            f"SELECT mint, sum(buys), sum(sells), sum(spent_lamports), sum(got_lamports) FROM solana.positions WHERE trader = unhex('{lw}') GROUP BY mint ORDER BY max(last_trade) DESC LIMIT 100",
        ("dev_list (p_creator)", f"creator with {k['creator']['coins']} coins"):
            f"SELECT mint, min(block_time) AS ts FROM solana.launches WHERE creator = unhex('{k['creator']['creator']}') GROUP BY mint ORDER BY ts DESC, mint LIMIT 100",
        ("search exact symbol (p_symbol)", f"symbol on {k['symbol']['coins']} coins"):
            f"SELECT mint, creator, block_time, name, symbol FROM solana.launches WHERE symbol_lc = lower('{k['symbol']['symbol']}') ORDER BY block_time DESC LIMIT 400",
        ("search name substring (scan)", "all launches"):
            "SELECT mint, creator, block_time, name, symbol FROM solana.launches WHERE name_lc LIKE '%pepe wif 4242%' ORDER BY block_time DESC LIMIT 400",
        ("ledger rows per day", "ingest_log"):
            "SELECT toDate(first_time) d, table_name, sum(rows) FROM solana.ingest_log GROUP BY d, table_name ORDER BY d LIMIT 100",
    }

# ---- runner ---------------------------------------------------------------
def run(name, key, sql, tag):
    out = []
    for mode in ("cold", "warm", "warm", "warm"):
        if mode == "cold":
            drop_caches()
        qid = f"bench-{tag}-{uuid.uuid4().hex[:12]}"
        try:
            ch(sql, fmt="Null", qid=qid, settings="max_threads = 2, use_query_cache = 0, use_query_condition_cache = 0")
        except RuntimeError as e:
            print(f"FAILED {name} [{key}]: {e}", file=sys.stderr)
            return []
        out.append((mode, qid))
    return out

def main():
    tag = sys.argv[1] if len(sys.argv) > 1 else "run"
    k = keys()
    json.dump(k, open(f"keys-{tag}.json", "w"), indent=1, default=str)
    runs = []
    for cls in ("busiest", "p99.9", "p99", "median"):
        c = k[cls]
        for name, sql in coin_reads(c["mint"], c).items():
            for mode, qid in run(name, cls, sql, tag):
                runs.append((name, f"{cls} coin ({c['trades']} trades)", mode, qid))
    for (name, key), sql in other_reads(k).items():
        for mode, qid in run(name, key, sql, tag):
            runs.append((name, key, mode, qid))
    ch("SYSTEM FLUSH LOGS")
    time.sleep(1)
    stats = {}
    rows = ch(f"SELECT query_id, read_rows, read_bytes, result_rows, query_duration_ms, memory_usage, "
              f"ProfileEvents['SelectedParts'], ProfileEvents['SelectedMarks'] FROM system.query_log "
              f"WHERE type = 'QueryFinish' AND query_id LIKE 'bench-{tag}-%' AND event_date >= today() - 1")
    for line in rows.splitlines():
        f = line.split("\t")
        stats[f[0]] = [int(x) for x in f[1:]]
    agg = {}
    for name, key, mode, qid in runs:
        if qid not in stats:
            continue
        agg.setdefault((name, key), {"cold": [], "warm": []})[mode].append(stats[qid])
    with open(f"results-{tag}.tsv", "w") as fh:
        fh.write("read\tkey\trows_read\tbytes_read\trows_out\tparts\tmarks\tmem_mib\tcold_ms\twarm_ms_best\twarm_ms_worst\n")
        for (name, key), v in agg.items():
            w = v["warm"] or v["cold"]
            best = min(w, key=lambda s: s[3]); worst = max(w, key=lambda s: s[3])
            cold = v["cold"][0][3] if v["cold"] else -1
            fh.write(f"{name}\t{key}\t{best[0]}\t{best[1]}\t{best[2]}\t{best[5]}\t{best[6]}\t{round(best[4] / 1048576, 1)}\t{cold}\t{best[3]}\t{worst[3]}\n")
    print(open(f"results-{tag}.tsv").read())

if __name__ == "__main__":
    main()
