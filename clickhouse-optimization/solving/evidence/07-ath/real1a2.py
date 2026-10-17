"""1a on ONE real A batch, real reads: candle branch current vs bounded (one sub-read per
bound group), per chunk of tokens sized so EXPLAIN ESTIMATE current < 15 M rows. Compares a
result hash per chunk and real read_rows/bytes from system.query_log.
usage: python3 -I real1a.py <out_file>"""
import json, re, subprocess, sys, datetime, time, uuid

OUT = sys.argv[1]
KC = ["kubectl", "--context", "franktrench-production-admin", "-n", "trenchers", "exec", "-i",
      "clickhouse-0", "-c", "clickhouse", "--", "clickhouse-client", "--readonly", "1"]
G = "SETTINGS max_rows_to_read = 20000000, max_bytes_to_read = 2000000000, read_overflow_mode = 'throw', log_comment = 'shape=adhoc_issue7_real1a'"
log = open(OUT, "a")


def ch(q, qid=None):
    a = KC + ["--format", "TSV"] + (["--query_id", qid] if qid else []) + ["-q", q]
    r = subprocess.run(a, capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(r.stderr[:400])
    return r.stdout.strip()


def say(s):
    print(s); log.write(s + "\n"); log.flush()


def est_rows(q):
    return sum(int(f[3]) for f in (l.split("\t") for l in ch("EXPLAIN ESTIMATE " + q).splitlines()) if f[1] == "candles_1m")


row = json.loads(ch("""SELECT query, toString(event_time) t FROM system.query_log WHERE event_date = today() AND event_time > now() - 3600
 AND normalized_query_hash = 13633684539976725562 AND type = 'QueryFinish' AND is_initial_query AND read_rows < 90000000
 AND toString(event_time) = '2026-10-17 10:38:49' ORDER BY event_time DESC LIMIT 1 FORMAT JSONEachRow"""))
mints = sorted(set(re.findall(r"'([1-9A-HJ-NP-Za-km-z]{32,44})'", row["query"])))
inl = ",".join(f"'{m}'" for m in mints)
first = dict(l.split("\t") for l in ch(f"""SELECT mint, toString(min(d)) FROM (SELECT mint, min(day) d FROM pulse.mint_daily WHERE mint IN ({inl}) GROUP BY mint
 UNION ALL SELECT mint, toDate(min(first_ts)) d FROM pulse.mint_price_summary WHERE mint IN ({inl}) GROUP BY mint) GROUP BY mint {G}""").splitlines())
today = datetime.datetime.now(datetime.UTC).date()
bound = {m: (datetime.date.fromisoformat(first[m]) if m in first else today) - datetime.timedelta(days=1) for m in mints}
say(f"batch at {row['t']}: {len(mints)} tokens, {len(first)} with a bound row")

CUR = "SELECT mint, maxIf(high, isFinite(high) AND high > 0) h, toInt64(min(ts)) t FROM pulse.candles_1m WHERE mint IN ({}) {}GROUP BY mint"


def cur_sql(ms):
    return CUR.format(",".join(f"'{m}'" for m in ms), "")


def bnd_sql(ms):
    groups = {}
    for m in ms:
        groups.setdefault(bound[m], []).append(m)
    return " UNION ALL ".join(CUR.format(",".join(f"'{m}'" for m in g), f"AND ts >= toDateTime('{b}', 'UTC') ") for b, g in sorted(groups.items()))


# chunk greedily on the current read's estimate
chunks, cur = [], []
for m in mints:
    if cur and est_rows(cur_sql(cur + [m])) > 15_000_000:
        chunks.append(cur); cur = []
    cur.append(m)
chunks.append(cur)
tot = {"cur": [0, 0], "bnd": [0, 0]}
same = True
for i, ms in enumerate(chunks):
    res = {}
    for kind, sql in (("cur", cur_sql(ms)), ("bnd", bnd_sql(ms))):
        qid = f"issue7-real1a-{uuid.uuid4()}"
        out = ch(f"SELECT count(), groupBitXor(cityHash64(mint, h, t)) FROM ({sql}) {G}", qid)
        res[kind] = (out, qid)
    time.sleep(8)
    for kind, (out, qid) in res.items():
        rr = ch(f"SELECT read_rows, read_bytes FROM system.query_log WHERE event_date = today() AND query_id = '{qid}' AND type = 'QueryFinish'")
        r, b = (int(x) for x in rr.split("\t"))
        tot[kind][0] += r; tot[kind][1] += b
        res[kind] = (out, r, b)
    same &= res["cur"][0] == res["bnd"][0]
    ages = sorted((today - bound[m]).days - 1 for m in ms)
    say(f"  est current={est_rows(cur_sql(ms)):,} est bounded={est_rows(bnd_sql(ms)):,} groups={len(set(bound[m] for m in ms))} ages={ages}")
    say(f"chunk {i}: {len(ms)} tokens | current {res['cur'][0]!r} rows={res['cur'][1]:,} | bounded {res['bnd'][0]!r} rows={res['bnd'][1]:,} | same={res['cur'][0] == res['bnd'][0]}")
say(f"TOTAL current rows={tot['cur'][0]:,} bytes={tot['cur'][1]/2**20:,.0f} MiB | bounded rows={tot['bnd'][0]:,} bytes={tot['bnd'][1]/2**20:,.0f} MiB | share={tot['bnd'][0]/max(tot['cur'][0],1):.3f} | all hashes equal={same}\n")
