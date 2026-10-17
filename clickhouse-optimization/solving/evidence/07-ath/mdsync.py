"""mint_daily vs pulse.trades, every column, for a hash sample of (mint, day).
Trades side = the mint_daily_mv expressions over pulse.trades FINAL (dedup on the
ReplacingMergeTree key), ohlc_side_pool = 0, one read per mint by `mint =` + the day.
usage: python3 -I mdsync.py <out_file> <day> [<day> ...]"""
import subprocess, sys

OUT, DAYS = sys.argv[1], sys.argv[2:]
KC = ["kubectl", "--context", "franktrench-production-admin", "-n", "trenchers", "exec", "-i",
      "clickhouse-0", "-c", "clickhouse", "--", "clickhouse-client", "--readonly", "1"]
G = "SETTINGS max_rows_to_read = 20000000, max_bytes_to_read = 2000000000, read_overflow_mode = 'throw', log_comment = 'shape=adhoc_issue7_mdsync'"
N_PER_DAY = 25
COLS = ["min_slot", "max_slot", "first_sig", "first_time", "last_sig", "trades", "buys", "sells",
        "vol_lamports", "fees_lamports", "fp", "gfee_lamports", "gfee_unstamped_rows", "gfee_dust_rows"]
log = open(OUT, "a")


def ch(q):
    r = subprocess.run(KC + ["--format", "TSV", "-q", q], capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(r.stderr[:500])
    return r.stdout.strip()


def say(s):
    print(s, flush=True); log.write(s + "\n"); log.flush()


ORD = "(if(block_time >= toDateTime64('2026-08-25 00:00:00', 3, 'UTC'), (slot * 1073741824) + bitAnd(cityHash64(signature), 1073741823), slot), event_index)"
FEES = ("toUInt64(sum(multiIf(fee_lamports > toUInt64(sol_amount_lamports * if(venue = 'meteora_damm_v2', 0.55, 0.1)), toUInt64(sol_amount_lamports * 0.003), fee_lamports)"
        " + multiIf(creator_fee_lamports > toUInt64(sol_amount_lamports * if(venue = 'meteora_damm_v2', 0.55, 0.1)), toUInt64(sol_amount_lamports * 0.003), creator_fee_lamports)))")
GFEE = ("toUInt64(sum(if(fee_rule_version > 0, fee_counted_lamports, toUInt64((toUInt128(network_fee_lamports) + toUInt128(counted_tip_lamports))"
        " + intDiv((toUInt128(if(((toUInt128(router_fee_gross_lamports) * 10) > (toUInt128(sol_amount_lamports) * 9)) AND (sol_amount_lamports > 10000000), 0, router_fee_gross_lamports)) * 5000) + 5000, 10000)))))")
TR = (f"min(slot), max(slot), argMin(signature, {ORD}), toString(argMin(block_time, {ORD})), argMax(signature, {ORD}), "
      f"toUInt64(count()), toUInt64(countIf(side = 'buy')), toUInt64(countIf(side = 'sell')), toUInt64(sum(sol_amount_lamports)), {FEES}, "
      f"toUInt64(sum(cityHash64(signature, event_index))), {GFEE}, toUInt64(countIf(network_fee_lamports = 0)), toUInt64(countIf((network_fee_lamports = 0) AND (is_wash_dust = 1)))")
MD = ("min(min_slot), max(max_slot), argMinMerge(first_sig), toString(argMinMerge(first_time)), argMaxMerge(last_sig), sum(trades), sum(buys), sum(sells), "
      "sum(vol_lamports), sum(fees_lamports), sum(fp), sum(gfee_lamports), sum(gfee_unstamped_rows), sum(gfee_dust_rows)")

grand = {c: 0 for c in COLS}
grand_n = 0
for d in DAYS:
    mints = ch(f"SELECT mint FROM pulse.mint_daily WHERE day = '{d}' GROUP BY mint HAVING sum(trades) BETWEEN 3 AND 300 ORDER BY cityHash64(mint, 'mdsync') LIMIT {N_PER_DAY} {G}").split("\n")
    mism = {c: 0 for c in COLS}
    dup_days = md_eq_raw = 0
    examples = []
    n = 0
    for m in mints:
        md = ch(f"SELECT {MD} FROM pulse.mint_daily WHERE mint = '{m}' AND day = '{d}' {G}").split("\t")
        base = f"FROM pulse.trades PREWHERE mint = '{m}' WHERE mint = '{m}' AND block_time >= toDateTime64('{d} 00:00:00', 3, 'UTC') AND block_time < toDateTime64('{d} 00:00:00', 3, 'UTC') + INTERVAL 1 DAY AND ohlc_side_pool = 0"
        inner = ("SELECT slot, signature, event_index, any(block_time) block_time, any(side) side, any(sol_amount_lamports) sol_amount_lamports, any(fee_lamports) fee_lamports, "
                 "any(creator_fee_lamports) creator_fee_lamports, any(venue) venue, any(fee_rule_version) fee_rule_version, any(fee_counted_lamports) fee_counted_lamports, "
                 "any(network_fee_lamports) network_fee_lamports, any(counted_tip_lamports) counted_tip_lamports, any(router_fee_gross_lamports) router_fee_gross_lamports, "
                 "max(is_wash_dust) is_wash_dust FROM (SELECT slot, signature, event_index, block_time, side, sol_amount_lamports, fee_lamports, creator_fee_lamports, venue, fee_rule_version, fee_counted_lamports, network_fee_lamports, counted_tip_lamports, router_fee_gross_lamports, is_wash_dust " + base + ") GROUP BY slot, signature, event_index")
        try:
            tr = ch(f"SELECT {TR}, (SELECT count() {base}) FROM ({inner}) {G}").split("\t")
        except RuntimeError as e:
            say(f"   skipped {m}: {str(e)[60:160]}")
            continue
        raw_rows = tr.pop()
        n += 1
        dup_days += int(raw_rows) != int(tr[5])
        md_eq_raw += md[5] == raw_rows and raw_rows != tr[5]
        bad = [c for c, a, b in zip(COLS, md, tr) if a != b]
        for c in bad:
            mism[c] += 1
        if bad and len(examples) < 3:
            i = COLS.index(bad[0])
            examples.append(f"{m} {bad[0]}: mint_daily={md[i]} trades_dedup={tr[i]} | trade count md={md[5]} dedup={tr[5]} raw_with_dupes={raw_rows}")
    grand_n += n
    for c in COLS:
        grand[c] += mism[c]
    say(f"day {d}: {n} token-days (with unmerged duplicate rows in trades: {dup_days}; mint_daily count = raw-with-dupes there: {md_eq_raw}) | mismatched per column: " + ", ".join(f"{c}={mism[c]}" for c in COLS))
    for e in examples:
        say(f"   e.g. {e}")
say(f"TOTAL {grand_n} token-days | " + ", ".join(f"{c}={grand[c]}" for c in COLS) + "\n")
