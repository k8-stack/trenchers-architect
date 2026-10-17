"""1a effect on real batches, index-only: EXPLAIN ESTIMATE of the candle branch,
current (no time bound) vs one sub-read per bound group (bound = min(mint_daily
first day, summary first_ts day) - 1 day; no row -> today - 1 day).
usage: python3 -I est1a.py <hash> <n_batches> <out_file>"""
import json, re, subprocess, sys, datetime

H, N, OUT = sys.argv[1], int(sys.argv[2]), sys.argv[3]
KC = ["kubectl", "--context", "franktrench-production-admin", "-n", "trenchers", "exec", "-i",
      "clickhouse-0", "-c", "clickhouse", "--", "clickhouse-client", "--readonly", "1"]
log = open(OUT, "a")


def ch(q, fmt="TSV"):
    r = subprocess.run(KC + ["--format", fmt, "-q", q], capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(r.stderr[:400])
    return r.stdout


def est(q):
    rows = 0
    parts = 0
    for line in ch("EXPLAIN ESTIMATE " + q).splitlines():
        f = line.split("\t")
        if len(f) >= 5 and f[1] == "candles_1m":
            parts += int(f[2]); rows += int(f[3])
    return parts, rows


qs = ch(f"""SELECT query FROM system.query_log WHERE event_date >= yesterday() AND event_time > now() - 86400
 AND normalized_query_hash = {H} AND type = 'QueryFinish' AND is_initial_query
 ORDER BY cityHash64(query_id) LIMIT {N} FORMAT JSONEachRow""", fmt="TSV")
today = datetime.datetime.now(datetime.UTC).date()
tot_cur = tot_bnd = 0
for line in qs.splitlines():
    sql = json.loads(line)["query"]
    mints = sorted(set(re.findall(r"'([1-9A-HJ-NP-Za-km-z]{32,44})'", sql)))
    inl = ",".join(f"'{m}'" for m in mints)
    look = ch(f"""SELECT mint, toString(min(d)) FROM (SELECT mint, min(day) d FROM pulse.mint_daily WHERE mint IN ({inl}) GROUP BY mint
 UNION ALL SELECT mint, toDate(min(first_ts)) d FROM pulse.mint_price_summary WHERE mint IN ({inl}) GROUP BY mint) GROUP BY mint
 SETTINGS max_rows_to_read = 20000000, max_bytes_to_read = 2000000000, read_overflow_mode = 'throw', log_comment = 'shape=adhoc_issue7_est1a'""")
    first = dict(l.split("\t") for l in look.splitlines())
    groups = {}
    for m in mints:
        d = datetime.date.fromisoformat(first[m]) if m in first else today
        groups.setdefault(d - datetime.timedelta(days=1), []).append(m)
    cur = f"SELECT mint, max(high), min(ts) FROM pulse.candles_1m WHERE mint IN ({inl}) GROUP BY mint"
    bnd = " UNION ALL ".join(
        f"SELECT mint, max(high), min(ts) FROM pulse.candles_1m WHERE mint IN ({','.join(repr(x) for x in g)}) AND ts >= toDateTime('{b}', 'UTC') GROUP BY mint"
        for b, g in sorted(groups.items()))
    pc, rc = est(cur)
    pb, rb = est(bnd)
    tot_cur += rc; tot_bnd += rb
    ages = sorted((today - (datetime.date.fromisoformat(first[m]) if m in first else today)).days for m in mints)
    no_row = sum(1 for m in mints if m not in first)
    msg = (f"tokens={len(mints)} no_row={no_row} groups={len(groups)} age_days_p50={ages[len(ages)//2]} "
           f"under2d={sum(a < 2 for a in ages)} 31plus={sum(a >= 31 for a in ages)} | current parts={pc} rows={rc:,} | "
           f"bounded parts={pb} rows={rb:,} | share={rb / max(rc, 1):.3f}")
    print(msg); log.write(msg + "\n")
msg = f"TOTAL current rows={tot_cur:,} bounded rows={tot_bnd:,} share={tot_bnd / max(tot_cur, 1):.3f}"
print(msg); log.write(msg + "\n\n")
