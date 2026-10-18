"""For token-days where C's rule rejects a stored candle bar: stored candle max vs C's clean
max vs the raw-trades max under TODAY's rule (B's expression, B-sample.sql), i.e. what a
mint_daily.high column filled from pulse.trades would hold.
usage: python3 -I junkcheck.py <out_file> <B-sample.sql> <day> <n>"""
import re, subprocess, sys

OUT, BSQL, D, N = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4])
KC = ["kubectl", "--context", "franktrench-production-admin", "-n", "trenchers", "exec", "-i",
      "clickhouse-0", "-c", "clickhouse", "--", "clickhouse-client", "--readonly", "1"]
G = "SETTINGS max_rows_to_read = 20000000, max_bytes_to_read = 2000000000, read_overflow_mode = 'throw', max_threads = 4, log_comment = 'shape=adhoc_issue7_junk'"
log = open(OUT, "a")


def ch(q):
    r = subprocess.run(KC + ["--format", "TSV", "-q", q], capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(r.stderr[:300])
    return r.stdout.strip()


def say(s):
    print(s, flush=True); log.write(s + "\n"); log.flush()


b = open(BSQL).read()
head = b[: b.index("FROM pulse.trades WHERE")]
lo = f"toDateTime('{D}','UTC')"
hi = f"toDateTime('{D}','UTC') + INTERVAL 1 DAY"
bars = (f"WITH b AS (SELECT mint, ts, max(high) h FROM pulse.candles_1m WHERE ts >= {lo} - INTERVAL 1 HOUR AND ts < {hi} + INTERVAL 1 HOUR "
        f"GROUP BY mint, ts HAVING isFinite(h) AND h > 0), w AS (SELECT mint, ts, h, greatest(max(h) OVER (PARTITION BY mint ORDER BY ts ROWS BETWEEN 15 PRECEDING AND 1 PRECEDING), "
        f"max(h) OVER (PARTITION BY mint ORDER BY ts ROWS BETWEEN 1 FOLLOWING AND 15 FOLLOWING)) nb, median(h) OVER (PARTITION BY mint ORDER BY ts ROWS BETWEEN 15 PRECEDING AND 15 FOLLOWING) mh FROM b), "
        f"f AS (SELECT mint, toDateTime(min(first_ts)) fts FROM pulse.mint_price_summary WHERE mint IN (SELECT DISTINCT mint FROM pulse.candles_1m WHERE ts >= {lo} AND ts < {hi}) GROUP BY mint), "
        f"x AS (SELECT w.mint, w.ts, h, (f.fts IS NOT NULL AND w.ts < f.fts + 3600) OR ((nb = 0 OR h <= 10 * nb) AND h <= 100 * mh) clean FROM w LEFT JOIN f ON f.mint = w.mint WHERE w.ts >= {lo} AND w.ts < {hi}) "
        f"SELECT mint, max(h) raw_max, maxIf(h, clean) clean_max FROM x GROUP BY mint HAVING raw_max > clean_max ORDER BY cityHash64(mint) LIMIT {N} {G}")
rows = [l.split("\t") for l in ch(bars).splitlines()]
same = above = below = 0
for m, raw_max, clean_max in rows:
    q = head + (f"FROM pulse.trades WHERE mint = '{m}' AND block_time >= toDateTime64('{D} 00:00:00', 3, 'UTC') "
                f"AND block_time < toDateTime64('{D} 00:00:00', 3, 'UTC') + INTERVAL 1 DAY AND ohlc_side_pool = 0 AND is_wash_dust = 0) "
                f"WHERE isFinite(price_sol) AND price_sol > 0 {G}")
    try:
        today = float(ch(q) or 0)
    except RuntimeError as e:
        say(f"  {m}: skipped ({str(e)[60:140]})"); continue
    raw_max, clean_max = float(raw_max), float(clean_max)
    rel = (today - clean_max) / clean_max if clean_max > 0 else float("inf")
    tag = "column = clean (junk gone)" if abs(rel) < 1e-6 else ("column ABOVE clean (junk stays)" if today > clean_max else "column below clean")
    same += tag.startswith("column = "); above += "ABOVE" in tag; below += "below" in tag
    say(f"  {m}: candle_max={raw_max:.6g} clean_max={clean_max:.6g} today_rule_trades_max={today:.6g} -> {tag}")
say(f"day {D}: {len(rows)} token-days with a rejected top bar | column = clean: {same} | column above clean: {above} | column below clean: {below}\n")
