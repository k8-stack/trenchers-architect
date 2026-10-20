"""Statement-for-statement rehearsal of wallet_links_relayout.rs on a scratch
ClickHouse (HTTP 127.0.0.1:19501). Mirrors the module's steps and SQL text.
Usage: drive.py setup | switch [crash_at] | revert | state | writer <secs>
"""
import sys, time, json, urllib.request, urllib.parse, threading, re

URL = "http://127.0.0.1:19501/"
LIVE, STAGING = "wallet_links", "wallet_links_relayout_next"
PREFIX = "wallet_links_relayout v1"
HEAVY = {"max_threads": "2", "max_insert_threads": "1", "max_memory_usage": "2000000000", "max_execution_time": "120"}
ENGINE_HEAD = "ReplacingMergeTree(first_seen) ORDER BY wallet"


def q(sql, opts=None, fmt=None):
    params = dict(opts or {})
    if fmt:
        sql = sql + " FORMAT " + fmt
    data = sql.encode()
    req = urllib.request.Request(URL + "?" + urllib.parse.urlencode(params), data=data)
    with urllib.request.urlopen(req, timeout=300) as r:
        return r.read().decode()


def rows(sql, opts=None):
    out = q(sql, opts, "JSONEachRow")
    return [json.loads(l) for l in out.splitlines() if l.strip()]


def tables():
    return {r["name"]: r for r in rows(
        "SELECT name, toString(uuid) AS uuid, engine_full, comment, create_table_query "
        "FROM system.tables WHERE database = 'pulse' AND (name = 'wallet_links' OR name = "
        "'wallet_links_relayout_next' OR startsWith(name, 'wallet_links_prev_'))")}


def parse_marker(c):
    c = c.strip()
    if not c.startswith(PREFIX):
        return None
    d = {}
    for tok in c[len(PREFIX):].split():
        k, v = tok.split("=")
        d[k] = v
    return {"src": d["src"], "block": int(d["block"]), "late_done": d.get("late") == "done"}


def comment(m):
    return f"{PREFIX} src={m['src']} block={m['block']}" + (" late=done" if m["late_done"] else "")


def gran(engine_full):
    m = re.search(r"index_granularity = (\d+)", engine_full)
    return int(m.group(1)) if m else 8192


def hash_expr(table):
    cols = rows(f"SELECT name, type FROM system.columns WHERE database = 'pulse' AND table = '{table}' ORDER BY position")
    terms = []
    for c in cols:
        if c["type"].startswith("Nullable("):
            terms.append(f"isNull({c['name']}), assumeNotNull({c['name']})")
        else:
            terms.append(c["name"])
    return "cityHash64(" + ", ".join(terms) + ")"


def digest(table, filt, h, final=False):
    r = rows(f"SELECT toUInt64(count()) AS rows, sum({h}) AS digest FROM pulse.{table}{' FINAL' if final else ''} WHERE {filt}", HEAVY)[0]
    return int(r["rows"]), int(r["digest"])


def parts(table):
    return rows(f"SELECT name, toUInt64(min_block_number) AS min_block, toUInt64(max_block_number) AS max_block FROM system.parts WHERE database = 'pulse' AND table = '{table}' AND active ORDER BY name")


def part_filter(names):
    return "0" if not names else "_part IN (" + ", ".join(f"'{n}'" for n in names) + ")"


WRITERS = ("SELECT count() FROM system.processes WHERE query_id != queryID() AND NOT match(upper(query), "
           "'^[[:space:]]*(SELECT|WITH|EXPLAIN|SHOW|DESCRIBE)') AND positionCaseInsensitive(query, 'wallet_links') > 0")


def wait_quiet(table, mutations):
    t0 = time.time()
    while True:
        w = int(q(WRITERS).strip())
        p = int(q(f"SELECT count() FROM system.mutations WHERE database = 'pulse' AND table = '{table}' AND NOT is_done").strip()) if mutations else 0
        if w == 0 and p == 0:
            return
        if time.time() - t0 > 30:
            raise RuntimeError(f"busy {w} {p}")
        time.sleep(0.5)


def plan(target):
    t = tables()
    live, st = t.get(LIVE), t.get(STAGING)
    if live is None:
        return ("nothing",)
    drop = False
    if st is not None:
        lm, sm = parse_marker(live["comment"]), parse_marker(st["comment"])
        if lm and lm["src"] == st["uuid"]:
            return ("resume", lm, gran(st["engine_full"]))
        if sm and sm["src"] == live["uuid"]:
            drop = True
        else:
            return ("refuse", "unknown_staging")
    frm = gran(live["engine_full"])
    to = target if target else frm
    if frm == to:
        return ("switch", frm, to, drop) if drop else ("nothing",)
    if f"wallet_links_prev_g{frm}" in t:
        return ("refuse", "prev_exists")
    return ("switch", frm, to, drop)


class Crash(Exception):
    pass


def finish(m, old):
    q(f"SYSTEM START MERGES pulse.{LIVE}")
    wait_quiet(STAGING, False)
    if not m["late_done"]:
        q(f"SYSTEM STOP MERGES pulse.{STAGING}")
        ps = parts(STAGING)
        for p in ps:
            if int(p["min_block"]) <= m["block"] < int(p["max_block"]):
                raise RuntimeError("mixed_part " + p["name"])
        late = [p["name"] for p in ps if int(p["min_block"]) > m["block"]]
        if late:
            filt = part_filter(late)
            h = hash_expr(STAGING)
            n, d = digest(STAGING, filt, h, True)
            token = f"wallet_links_relayout:{m['src']}:{m['block']}:{n}:{d & 0xffffffffffffffff:016x}"
            print(f"  late parts {len(late)} rows(FINAL) {n}; copying with token")
            opts = dict(HEAVY, insert_deduplicate="1", insert_deduplication_token=token,
                        max_insert_block_size="1000000000", min_insert_block_size_rows="1000000000",
                        min_insert_block_size_bytes="100000000000")
            q(f"INSERT INTO pulse.{LIVE} SELECT * FROM pulse.{STAGING} FINAL WHERE {filt}", opts)
            if CRASH == "after_late_copy":
                raise Crash("after late copy, before late=done")
            q(f"ALTER TABLE pulse.{LIVE} MODIFY COMMENT '{comment(dict(m, late_done=True))}'")
    lm = int(q(f"SELECT count() FROM system.mutations WHERE database = 'pulse' AND table = '{STAGING}' AND toUInt64OrZero(extract(mutation_id, '[0-9]+')) > {m['block']}").strip())
    if lm > 0:
        raise RuntimeError(f"late_mutation {lm}")
    prev = f"wallet_links_prev_g{old}"
    q(f"RENAME TABLE pulse.{STAGING} TO pulse.{prev}")
    q(f"SYSTEM START MERGES pulse.{prev}")


def switch(frm, to, drop):
    if drop:
        print("  dropping stale copy")
        q(f"SYSTEM START MERGES pulse.{LIVE}")
        q(f"DROP TABLE IF EXISTS pulse.{STAGING} SYNC")
    if frm == to:
        return
    live = tables()[LIVE]
    h = hash_expr(LIVE)
    wait_quiet(LIVE, True)
    m = {"src": live["uuid"], "block": 0, "late_done": False}
    cq = live["create_table_query"]
    head = f"CREATE TABLE pulse.{LIVE} ("
    cut = cq.find(") ENGINE = ")
    cols = cq[len(head):cut]
    settings = [f"index_granularity = {to}"]
    for pair in live["engine_full"][len(ENGINE_HEAD):].strip().removeprefix("SETTINGS ").split(", "):
        if pair and not pair.startswith("index_granularity"):
            settings.append(pair)
    if not any(x.startswith("non_replicated_deduplication_window") for x in settings):
        settings.append("non_replicated_deduplication_window = 1000")
    q(f"CREATE TABLE pulse.{STAGING} ({cols}) ENGINE = {ENGINE_HEAD} SETTINGS {', '.join(settings)} COMMENT '{comment(m)}'")
    q(f"SYSTEM STOP MERGES pulse.{STAGING}")
    q(f"SYSTEM STOP MERGES pulse.{LIVE}")
    if CRASH == "before_snapshot":
        raise Crash("staging made, merges stopped, no snapshot")
    snap = parts(LIVE)
    m["block"] = max(int(p["max_block"]) for p in snap)
    names = [p["name"] for p in snap]
    filt = part_filter(names)
    q(f"ALTER TABLE pulse.{STAGING} MODIFY COMMENT '{comment(m)}'")
    t0 = time.time()
    q(f"INSERT INTO pulse.{STAGING} SELECT * FROM pulse.{LIVE} WHERE {filt}", dict(HEAVY, insert_deduplicate="0", optimize_on_insert="0"))
    still = {p["name"] for p in parts(LIVE)}
    assert all(n in still for n in names), "part changed during copy"
    print(f"  copied {len(names)} parts, block {m['block']}, {time.time()-t0:.1f}s")
    if CRASH == "after_copy":
        raise Crash("copied, not verified")
    src = digest(LIVE, filt, h)
    dst = digest(STAGING, "1", h)
    print(f"  verify live {src} copy {dst} -> {'EQUAL' if src == dst else 'MISMATCH'}")
    if src != dst:
        raise RuntimeError("verify_mismatch")
    late_mut = int(q(f"SELECT count() FROM system.mutations WHERE database = 'pulse' AND table = '{LIVE}' AND toUInt64OrZero(extract(mutation_id, '[0-9]+')) > {m['block']}").strip())
    assert late_mut == 0
    q(f"EXCHANGE TABLES pulse.{LIVE} AND pulse.{STAGING}")
    print("  EXCHANGED")
    if CRASH == "after_exchange":
        raise Crash("exchanged, not finished")
    finish(m, frm)


def run(target):
    p = plan(target)
    print("plan:", p[0], p[1:] if len(p) > 1 else "")
    if p[0] == "switch":
        switch(*p[1:])
    elif p[0] == "resume":
        finish(p[1], p[2])


CRASH = None

if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "setup":
        q("CREATE DATABASE IF NOT EXISTS pulse")
        for t in tables():
            q(f"DROP TABLE IF EXISTS pulse.{t} SYNC")
        q("CREATE TABLE pulse.wallet_links (`wallet` String, `funder` String, `source` LowCardinality(String), `first_seen` DateTime64(3, 'UTC'), `venue` LowCardinality(String) DEFAULT 'pump.fun', `funded_lamports` Nullable(UInt64), `funded_at` Nullable(DateTime('UTC'))) ENGINE = ReplacingMergeTree(first_seen) ORDER BY wallet SETTINGS index_granularity = 8192")
        q("SYSTEM STOP MERGES pulse.wallet_links")
        b = [0, 4313, 6150, 7930, 9212, 9639, 9924, 9995, 10000]
        for lo, hi in zip(b, b[1:]):
            q(f"INSERT INTO pulse.wallet_links SELECT * FROM t.src WHERE cityHash64(wallet, first_seen) % 10000 >= {lo} AND cityHash64(wallet, first_seen) % 10000 < {hi}", {"optimize_on_insert": "0"})
        q("SYSTEM START MERGES pulse.wallet_links")
        print("setup parts", len(parts(LIVE)))
    elif cmd == "switch":
        CRASH = sys.argv[2] if len(sys.argv) > 2 else None
        try:
            run(256)
        except Crash as e:
            print("  CRASH:", e)
    elif cmd == "revert":
        run(8192)
    elif cmd == "off":
        run(None)
    elif cmd == "state":
        for n, t in tables().items():
            print(n, t["uuid"], gran(t["engine_full"]), repr(t["comment"]))
        h = hash_expr(LIVE)
        print("live FINAL digest", digest(LIVE, "1", h, True), "stored", digest(LIVE, "1", h))
    elif cmd == "writer":
        # concurrent writer: inserts small batches of NEW wallets for N seconds
        secs = float(sys.argv[2]); i = 0; t0 = time.time()
        while time.time() - t0 < secs:
            try:
                q(f"INSERT INTO pulse.wallet_links (wallet, funder, source, first_seen, venue, funded_lamports, funded_at) SELECT concat('W', toString({i}), '_', toString(number)), 'F', 'rehearsal', now64(3), 'pump.fun', if(number % 2 = 0, NULL, number), NULL FROM numbers(5)")
                i += 1
            except Exception as e:
                print("writer error", e)
            time.sleep(0.02)
        print("writer inserted batches", i, "rows", i * 5)
