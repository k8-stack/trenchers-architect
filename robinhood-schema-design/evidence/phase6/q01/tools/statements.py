#!/usr/bin/env python3
"""Q01 step 2: every statement the new code runs, with its source file and line.

The SQL text is NOT retyped. Each Rust string literal is cut out of the source file as it
is on origin/feat/hood-v3 (tools/extract_src.py copies the files to /tmp/q01src), its Rust
escapes are resolved the way rustc resolves them, and the `format!` holes are filled with
real values (cases.json). Where the Rust code assembles a statement from several literals
(the H2 windows, the chart, the tape) the same assembly is done here, line for line.

build() returns a list of dicts:
  id        this report's id
  comp      design | api | trading | enrich | fold
  src       file:line of the statement text
  case      the token label, or '-' for a statement without a token
  variant   'as written', or what was changed and why (only: the clock)
  sql       the text sent
  db        database of the session (the Rust client sets it; '' = none)
  params    clickhouse query parameters (trading path)
  big       the answer is too large to print: see run_statements.py
"""
import json, os, re, sys

SRC = "/tmp/q01src"
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DESIGN = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, os.path.join(DESIGN, "evidence", "phase4", "queries"))

F_READ = "crates/st-indexerd-evm/src/read_v3.rs"
F_DIR = "crates/st-api/src/hood/robinhood_directory.rs"
F_ENRICH = "crates/st-indexerd-evm/src/foldv3/enrich.rs"
F_FOLD = "crates/st-indexerd-evm/src/foldv3/fold.rs"
F_RUN = "crates/st-indexerd-evm/src/foldv3/run.rs"
F_STATE = "crates/st-indexerd-evm/src/foldv3/state.rs"
F_LEASE = "crates/st-indexerd-evm/src/foldv3/lease.rs"

_text = {}


def text(f):
    if f not in _text:
        _text[f] = open(os.path.join(SRC, f)).read()
    return _text[f]


def _resolve(t, i):
    """The value of the Rust string literal whose opening quote is at t[i]."""
    j = i + 1
    out = []
    while True:
        ch = t[j]
        if ch == '"':
            return "".join(out)
        if ch == "\\":
            n = t[j + 1]
            if n == "\n":  # line continuation: the newline and the next line's leading blanks go
                j += 2
                while t[j] in " \t\n\r":
                    j += 1
                continue
            out.append({"n": "\n", '"': '"', "\\": "\\", "t": "\t", "'": "'", "r": "\r", "0": "\0"}[n])
            j += 2
            continue
        out.append(ch)
        j += 1


def lit(f, prefix, after=None):
    """The Rust string literal of file f whose VALUE starts with `prefix` (the first one
    after the text `after`, if given). Returns (value, line number of its first line)."""
    t = text(f)
    pos = t.index(after) if after else 0
    while True:
        i = t.index('"' + prefix[:6], pos)
        try:
            v = _resolve(t, i)
        except (KeyError, IndexError):
            v = ""
        if v.startswith(prefix):
            return v, t.count("\n", 0, i) + 1
        pos = i + 1


def rfmt(_t, *pos, **named):
    t = _t
    """Rust `format!`: `{}` positional, `{name}` named, `{{` and `}}` literal braces."""
    out, i, p = [], 0, 0
    while i < len(t):
        c = t[i]
        if c == "{":
            if t[i + 1] == "{":
                out.append("{"); i += 2; continue
            j = t.index("}", i)
            name = t[i + 1:j]
            if name == "":
                out.append(str(pos[p])); p += 1
            else:
                out.append(str(named[name]))
            i = j + 1
            continue
        if c == "}" and t[i + 1:i + 2] == "}":
            out.append("}"); i += 2; continue
        out.append(c); i += 1
    assert p == len(pos), (p, len(pos), t[:80])
    return "".join(out)


def in_list(xs):  # read_v3.rs in_list, fold.rs in_list, enrich.rs in_list: the same text
    return ", ".join(f"unhex('{x}')" for x in xs)


ZERO20 = "00" * 20
POOL_MANAGER = "8366a39cc670b4001a1121b8f6a443a643e40951"  # st-evm-core/src/registry.rs:13
FLAP_PORTAL = "26605f322f7ff986f381bb9a6e3f5dab0beaeb09"   # venues/flap.rs:38
PONS_VENUE = "pons-v2"                                      # venues/pons.rs:45
LEASE_LANE = "writer_lease"                                 # foldv3/lease.rs:62
TABLE_ORDER = ["blocks", "raw_transactions", "raw_logs", "tokens", "pools", "quote_prices_1m",
               "token_events", "trades", "balances", "token_state"]  # foldv3/commit.rs:17


def build():
    d = json.load(open(os.path.join(HERE, "cases.json")))
    G, CASES = d["global"], d["cases"]
    out = []

    def add(id, comp, src, sql, case="-", variant="as written", db="robinhood", params=None, big=False, note=""):
        out.append(dict(id=id, comp=comp, src=src, case=case, variant=variant, sql=sql, db=db,
                        params=params or {}, big=big, note=note))

    chain_now = f"toDateTime({G['chain_now']})"

    def with_clock(id, comp, src, sql, clock, case="-", **kw):
        """A statement that reads the server clock: once as written, once with now() set to
        the newest time in the data (the data ends two days before the server's clock)."""
        add(id, comp, src, sql, case=case, **kw)
        if "now()" in sql:
            add(id, comp, src, sql.replace("now()", clock), case=case,
                variant="now() replaced by the newest time in the data", **kw)

    STATE_SELECT, _ = lit(F_STATE, "hex(token) AS j_token, toString(version) AS j_version")
    META_SELECT, _ = lit(F_ENRICH, "hex(token) AS j_token, decimals, decimals_known")
    ENRICH_SELECT, _ = lit(F_ENRICH, "enrich_state, enrich_attempts,")
    TRADER_STATS_SELECT, _ = lit(F_READ, "hex(trader) AS j_trader, toString(sum(buys)) AS j_buys")
    TRADE_SELECT, _ = lit(F_READ, "toString(block_number) AS j_block, log_index, ")

    # ------------------------------------------------------------------ the read API (read_v3.rs)
    R = lambda id, line, sql, **kw: add(id, "api", f"{F_READ}:{line}", sql, **kw)

    t, ln = lit(F_READ, "SELECT\n    multiIf(graduated = 1, 'migrated'")
    for pads, tag in (([], ""), (["pons-v2", "flap"], " (two launchpads)")):
        pf = "" if not pads else rfmt("\n  AND launchpad IN ({})", ", ".join(f"'{p}'" for p in pads))
        with_clock("B1 board_sql" + tag, "api", f"{F_READ}:{ln}",
                   rfmt(t, STATE_SELECT=STATE_SELECT, pad_filter=pf, BOARD_PER_STAGE=100), chain_now)

    t, ln = lit(F_READ, "SELECT hex(address) AS j_address, symbol, decimals")
    R("QUOTE_ASSETS_SQL", ln, t)
    t, ln = lit(F_READ, "SELECT hex(quote_token) AS j_quote, argMax(usd_per_unit, minute)")
    with_clock("QR1 RATES_SQL", "api", f"{F_READ}:{ln}", t, chain_now)
    t, ln = lit(F_READ, "SELECT toString(block_number) AS j_block\nFROM checkpoints")
    R("K1 CHECKPOINT_SQL", ln, t)

    # board cache misses: B2 and T1 for a set of tokens (300 = three stages of 100)
    set300 = G["tokens_1000"][:300]
    t, ln = lit(F_READ, "SELECT {META_SELECT}\nFROM token_meta")
    meta_t, meta_ln = t, ln
    R("B2 meta_sql (300 tokens)", ln, rfmt(t, in_list(set300), META_SELECT=META_SELECT))
    t, ln = lit(F_READ, "SELECT hex(token) AS j_token, toString(launch_block) AS j_launch_block,\n       toUnixTimestamp(launch_time) AS j_launch_time, hex(creator)")
    ident_t, ident_ln = t, ln
    R("T1 identity_sql (300 tokens)", ln, rfmt(t, in_list(set300)))
    t, ln = lit(F_READ, "SELECT {STATE_SELECT}\nFROM token_state\nWHERE token IN ({})")
    states_t, states_ln = t, ln
    R("D2 states_sql (100 tokens)", ln, rfmt(t, in_list(G["tokens_1000"][:100]), STATE_SELECT=STATE_SELECT))

    # dev tokens: a creator's launches (the four test tokens name no creator)
    t1_, ln1 = lit(F_READ, "SELECT hex(token) AS j_token, toString(launch_block) AS j_launch_block,\n       toUnixTimestamp(launch_time) AS j_launch_time\nFROM tokens_by_creator")
    t2_, ln2 = lit(F_READ, "SELECT toString(uniqExact(token)) AS j_total")
    for who, tag in ((G["creator_most_launches"], f"creator with the most launches, {G['creator_most_launches_n']}"),
                     (G["creator_one_launch"], "creator with one launch")):
        R(f"D1 creator_tokens_sql ({tag})", ln1, rfmt(t1_, who, limit=100))
        R(f"D1 creator_total_sql ({tag})", ln2, rfmt(t2_, who))

    # search
    t, ln = lit(F_READ, "SELECT hex(m.token) AS j_token, m.name AS j_name")
    for prefix in ("pe", "nvda"):
        R(f"S1 search_sql (prefix '{prefix}')", ln, rfmt(t, p=f"unhex('{prefix.encode().hex()}')", limit=50))
    t, ln = lit(F_READ, "SELECT hex(t.token) AS j_token, toString(t.launch_block) AS j_launch_block,\n       toUnixTimestamp(t.launch_time) AS j_launch_time,\n       s.state_known")
    R("S3 search_facts_sql (50 tokens)", ln, rfmt(t, list=in_list(G["tokens_1000"][:50])))

    for c in CASES:
        L, tok, quote = c["label"], c["token"], c["quote"]
        clock = f"toDateTime({c['t1'] + 1})"
        R("B2 meta_sql (1 token)", meta_ln, rfmt(meta_t, in_list([tok]), META_SELECT=META_SELECT), case=L)
        R("T1 identity_sql (1 token)", ident_ln, rfmt(ident_t, in_list([tok])), case=L)
        t, ln = lit(F_READ, "SELECT {STATE_SELECT}\nFROM token_state\nWHERE token = unhex('{}')")
        R("T2 state_sql", ln, rfmt(t, tok, STATE_SELECT=STATE_SELECT), case=L)

        # H2 windows_sql: the assembly of read_v3.rs lines 647 to 681
        cols = []
        for w, iv in (("1m", "1 MINUTE"), ("5m", "5 MINUTE"), ("30m", "30 MINUTE"), ("1h", "1 HOUR"), ("6h", "6 HOUR")):
            cnd = f"bucket >= now() - INTERVAL {iv}"
            cols += [f"toString(sumIf(trades, {cnd})) AS trades_{w}",
                     f"toString(sumIf(buys, {cnd})) AS buys_{w}",
                     f"sumIf(volume_usd, {cnd}) AS volume_usd_{w}",
                     f"sumIf(buy_volume_usd, {cnd}) AS buy_volume_usd_{w}",
                     f"toString(sumIf(volume_quote_raw, {cnd})) AS volume_quote_raw_{w}",
                     f"toString(sumIf(buy_volume_quote_raw, {cnd})) AS buy_volume_quote_raw_{w}",
                     f"toString(uniqMergeIf(traders, {cnd})) AS traders_{w}",
                     f"argMaxMergeIf(close, bucket < now() - INTERVAL {iv}) AS ref_price_{w}"]
        cols += ["toString(sum(trades)) AS trades_24h", "toString(sum(buys)) AS buys_24h",
                 "sum(volume_usd) AS volume_usd_24h", "sum(buy_volume_usd) AS buy_volume_usd_24h",
                 "toString(sum(volume_quote_raw)) AS volume_quote_raw_24h",
                 "toString(sum(buy_volume_quote_raw)) AS buy_volume_quote_raw_24h",
                 "toString(uniqMerge(traders)) AS traders_24h"]
        t, ln = lit(F_READ, "SELECT\n    {}\nFROM candles_1m")
        with_clock("H2 windows_sql", "api", f"{F_READ}:{ln}", rfmt(t, ",\n    ".join(cols), tok, quote), clock, case=L)

        # the panels
        t, ln = lit(F_READ, "SELECT hex(holder) AS j_holder, toString(sum(delta_raw)) AS j_balance_raw\nFROM balances\nWHERE token = unhex('{t}')")
        R("HO1 holders_sql (limit 100)", ln, rfmt(t, t=tok, custodians=in_list([POOL_MANAGER, FLAP_PORTAL]), limit=100), case=L)
        t, ln = lit(F_READ, "SELECT {TRADER_STATS_SELECT}\nFROM token_trader_stats\nWHERE token = unhex('{}') AND quote_token = unhex('{}') AND trader IN")
        R(f"HO2 trader_stats_sql ({len(c['holders_top100'])} holders)", ln,
          rfmt(t, tok, quote, in_list(c["holders_top100"]), TRADER_STATS_SELECT=TRADER_STATS_SELECT), case=L)
        R(f"HO2 trader_stats_sql ({len(c['early_buyers'])} early buyers)", ln,
          rfmt(t, tok, quote, in_list(c["early_buyers"]), TRADER_STATS_SELECT=TRADER_STATS_SELECT), case=L)
        t, ln = lit(F_READ, "SELECT {TRADER_STATS_SELECT},\n       if(sum(bought_token_raw) > 0")
        R("TT1 top_traders_sql (limit 200)", ln, rfmt(t, tok, quote, TRADER_STATS_SELECT=TRADER_STATS_SELECT, limit=200), case=L)
        t, ln = lit(F_READ, "SELECT hex(wallet) AS j_wallet, toString(cohort) AS j_cohort")
        R("CM1 cohorts_sql", ln, rfmt(t, tok), case=L)
        t, ln = lit(F_READ, "SELECT hex(holder) AS j_holder, toString(sum(delta_raw)) AS j_balance_raw\nFROM balances\nWHERE token = unhex('{}') AND holder IN")
        R(f"EB2 balances_sql ({len(c['early_buyers'])} early buyers)", ln, rfmt(t, tok, in_list(c["early_buyers"])), case=L)
        t, ln = lit(F_READ, "SELECT hex(trader) AS j_trader, toString(block_number) AS j_block, log_index AS j_log_index")
        R("EB1 early_buyers_sql", ln, rfmt(t, tok, EARLY_BUYS_READ=2000, EARLY_BUYERS_MAX=100), case=L)

        # the tape: tape_sql, read_v3.rs lines 2237 to 2262
        t, ln = lit(F_READ, "SELECT {TRADE_SELECT}\nFROM trades")
        tape = lambda trader, before: rfmt(t, tok, TRADE_SELECT=TRADE_SELECT, trader=trader, before=before, limit=101)
        R("TP1 tape_sql (newest 100)", ln, tape("", ""), case=L)
        R("TP2 tape_sql (page before a cursor)", ln,
          tape("", f" AND (block_number, log_index) < ({c['cursor_block']}, {c['cursor_log_index']})"), case=L)
        R("TP3 tape_sql (one trader, the token's most active)", ln, tape(f" AND trader = unhex('{c['top_trader']}')", ""), case=L)
        R("TP3 tape_sql (one trader that never traded the token)", ln, tape(f" AND trader = unhex('{'ab' * 20}')", ""), case=L)

        # the chart: candles_sql, read_v3.rs lines 2548 to 2620
        fig = {
            ("trades", True): lit(F_READ, "argMin(price_raw, (block_number, log_index)) AS o,")[0],
            ("trades", False): lit(F_READ, "argMinIf(price_raw * usd_per_quote_raw, (block_number, log_index), usd_per_quote_raw > 0) AS o,")[0],
            ("bars", True): lit(F_READ, "argMinMerge(open) AS o,")[0],
            ("bars", False): lit(F_READ, "argMinMerge(open_usd) AS o,")[0],
        }
        t, ln = lit(F_READ, "SELECT intDiv(toUnixTimestamp({time}), {step}) * {step} AS ts,")
        to = c["t1"] + 1

        def candles(step, q, frm):
            table = "trades" if step < 60 else ("candles_1m" if step < 3600 else "candles_1h")
            time = "block_time" if table == "trades" else "bucket"
            figures = fig[("trades" if table == "trades" else "bars", q is not None)]
            quote_f = "" if q is None else f" AND quote_token = unhex('{q}')"
            return rfmt(t, time=time, step=step, figures=figures, table=table, token=tok, quote=quote_f,
                        **{"from": max(0, frm), "to": to})

        for name, step, q in (("C3 candles_sql (1 s bars, quote, 2,000 bars)", 1, quote),
                              ("C3 candles_sql (15 s bars, dollars, 2,000 bars)", 15, None),
                              ("C1 candles_sql (1 min bars, quote, 2,000 bars)", 60, quote),
                              ("C1 candles_sql (5 min bars, quote, 2,000 bars)", 300, quote),
                              ("C2U candles_sql (15 min bars, dollars, 2,000 bars)", 900, None),
                              ("C2 candles_sql (1 h bars, quote, 2,000 bars)", 3600, quote),
                              ("C2 candles_sql (1 day bars, quote, 2,000 bars)", 86400, quote),
                              ("C2U candles_sql (1 day bars, dollars, 2,000 bars)", 86400, None)):
            R(name, ln, candles(step, q, to - 2000 * step), case=L)

        # chart marks: marks_sql. The four tokens name no creator and cohort_members is empty,
        # so the API would send no M1 for them. The wallets here are the token's most active
        # trader and its first 20 early buyers (what a sniper list would hold).
        wallets = [c["top_trader"]] + [w for w in c["early_buyers"][:20] if w != c["top_trader"]]
        t, ln = lit(F_READ, "SELECT intDiv(toUnixTimestamp(block_time), {bucket_secs}) * {bucket_secs} AS bucket_ts,")
        marks = lambda secs, frm: rfmt(t, bucket_secs=secs, top=3, token=tok, wallets=in_list(wallets),
                                       limit=20001, **{"from": max(0, frm), "to": to})
        R(f"M1 marks_sql (60 s buckets, 1,000 buckets, {len(wallets)} wallets)", ln, marks(60, to - 60000), case=L)
        R(f"M1 marks_sql (1 day buckets, 1,000 buckets, {len(wallets)} wallets)", ln, marks(86400, to - 86400000), case=L)

    # ------------------------------------------------------------------ the trading path
    for name, prefix in (("T1 TOKEN_SQL", "SELECT launchpad, concat('0x', lower(hex(curve))) AS curve_hex"),
                         ("P3 STATE_SQL", "SELECT graduated, toString(as_of_block) AS as_of"),
                         ("P2 POOLS_OF_TOKEN_SQL", "SELECT concat('0x', lower(hex(pool_id))) AS pool_hex, concat('0x', lower(hex(token))) AS token_hex, concat('0x', lower(hex(currency0))) AS c0_hex, concat('0x', lower(hex(currency1))) AS c1_hex, fee, tick_spacing, concat('0x', lower(hex(hooks))) AS hooks_hex, venue FROM robinhood.pools_by_token")):
        t, ln = lit(F_DIR, prefix.split(", concat('0x', lower(hex(token)))")[0] if "pool_hex" in prefix else prefix,
                    after="const POOLS_OF_TOKEN_SQL" if "pools_by_token" in prefix else None)
        for c in CASES:
            add(name, "trading", f"{F_DIR}:{ln}", t, case=c["label"], db="", params={"token": c["token"]})
    t, ln = lit(F_DIR, "SELECT concat('0x', lower(hex(pool_id))) AS pool_hex", after="const POOL_BY_ID_SQL")
    for c in CASES:
        add(f"P1 POOL_BY_ID_SQL", "trading", f"{F_DIR}:{ln}", t, case=c["label"], db="", params={"pool": c["pool"]},
            note=f"pool kind {c['pool_kind']}")
    t, ln = lit(F_DIR, "SELECT toString(block_number) AS fold_block")
    add("K1 FOLD_POSITION_SQL", "trading", f"{F_DIR}:{ln}", t, db="")

    # ------------------------------------------------------------------ the enrichment worker
    E = lambda id, line, sql, **kw: add(id, "enrich", f"{F_ENRICH}:{line}", sql, **kw)
    t, ln = lit(F_ENRICH, "SELECT count() AS n FROM system.tables WHERE database = '{}' AND name IN ('token_meta'")
    E("check_schema: tables", ln, rfmt(t, "robinhood"))
    t, ln = lit(F_ENRICH, "SELECT count() AS n FROM system.columns WHERE database = '{}' AND table = 'token_meta'")
    E("check_schema: retry columns", ln, rfmt(t, "robinhood"))
    BATCH = 64  # ST_EVM_ENRICH_BATCH default, enrich.rs:229
    t, ln = lit(F_ENRICH, "SELECT hex(token) AS j_token FROM token_board FINAL WHERE token NOT IN")
    E("unresolved: board first (limit 64)", ln, rfmt(t, limit=BATCH))
    t, ln = lit(F_ENRICH, "SELECT hex(token) AS j_token FROM tokens WHERE token NOT IN")
    E("unresolved: every other token (limit 64)", ln, rfmt(t, limit=BATCH))
    t, ln = lit(F_ENRICH, "SELECT hex(token) AS j_token, launchpad, hex(curve) AS j_curve")
    E("registry (64 tokens)", ln, rfmt(t, in_list(G["tokens_1000"][:BATCH])))
    t, ln = lit(F_ENRICH, "SELECT {META_SELECT}, {ENRICH_SELECT} FROM token_meta FINAL")
    pending = lambda flt, order, limit: rfmt(t, META_SELECT=META_SELECT, ENRICH_SELECT=ENRICH_SELECT, filter=flt, order=order, limit=limit)
    now_s = G["chain_now"]
    f1, l1 = lit(F_ENRICH, "enrich_state IN ('retry', 'gave_up') AND enrich_next_try_at <= toDateTime({now_s})")
    E("retries_due (limit 16)", ln, pending(rfmt(f1, now_s=now_s), "enrich_next_try_at, token", 16), note=f"filter text at line {l1}")
    f2, l2 = lit(F_ENRICH, "curve_reserves_known = 0 AND enrich_state IN ('settled', 'curve_retry', 'curve_gave_up')")
    E("pending_curves (limit 64)", ln, pending(rfmt(f2, PONS_VENUE, ZERO20, now_s=now_s), "ver DESC, token", BATCH), note=f"filter text at line {l2}")
    E("pending_images (limit 64)", ln, pending("image_uri != '' AND image_key = ''", "ver DESC, token", BATCH))
    t, ln = lit(F_ENRICH, "SELECT toString(block_number) AS j_b, toString(toUnixTimestamp64Milli(written_at)) AS j_ms FROM checkpoints")
    E("fold_checkpoint", ln, t)
    t, ln = lit(F_ENRICH, "SELECT graduated, liquidity_market_kind = 'curve' AS on_curve, liquidity_known")
    for c in CASES:
        E("curve_state", ln, rfmt(t, c["token"]), case=c["label"])
    t, ln = lit(F_ENRICH, "SELECT (SELECT uniqExact(token) FROM tokens WHERE token NOT IN (SELECT token FROM token_meta)) AS unresolved")
    E("backlog", ln, t)

    # ------------------------------------------------------------------ the fold's boot reads
    FR = lambda id, line, sql, **kw: add(id, "fold", f"{F_RUN}:{line}", sql, **kw)
    FF = lambda id, line, sql, **kw: add(id, "fold", f"{F_FOLD}:{line}", sql, **kw)
    names = ",".join(f"'{x}'" for x in TABLE_ORDER + ["checkpoints", "ingest_log", "reorg_log", "token_board"])
    t, ln = lit(F_RUN, "SELECT count() AS n FROM system.tables WHERE database = '{}' AND name IN ({})")
    FR("check_schema: 14 tables", ln, rfmt(t, "robinhood", names))
    for name, prefix in (("check_schema: receipt_known (0002)", "SELECT count() AS n FROM system.columns WHERE database = '{}' AND table = 'raw_transactions'"),
                         ("check_schema: version columns (0003)", "SELECT count() AS n FROM system.columns WHERE database = '{}' AND table = 'ingest_log'"),
                         ("check_schema: correction_log (0006)", "SELECT count() AS n FROM system.tables WHERE database = '{}' AND name = 'correction_log'"),
                         ("check_schema: launch_time (0007)", "SELECT count() AS n FROM system.columns WHERE database = '{}' AND table IN ('token_state', 'token_board') AND name = 'launch_time'"),
                         ("check_schema: pool liquidity columns (0008)", "SELECT count() AS n FROM system.columns WHERE database = '{}' AND table IN ('token_state', 'token_board') AND name IN")):
        t, ln = lit(F_RUN, prefix)
        FR(name, ln, rfmt(t, "robinhood"))
    t, ln = lit(F_RUN, "SELECT toString(block_number) AS j_b, hex(block_hash) AS j_h, fork_epoch FROM checkpoints")
    FR("K1 read_checkpoint", ln, t)
    t, ln = lit(F_RUN, "SELECT toString(number) AS j_n, hex(hash) AS j_h FROM blocks{filter}")
    FR("K6 read_ring (no finalized block: newest 16,384)", ln, rfmt(t, filter="", limit=16384))
    FR("K6 read_ring (from a finalized block 100 below the head)", ln,
       rfmt(t, filter=f" WHERE number >= {int(G['head_block']) - 100}", limit=65536))
    t, ln = lit(F_RUN, "SELECT toString(toUnixTimestamp(block_time)) AS j_t FROM blocks WHERE number = {number}")
    FR("read_block_time", ln, rfmt(t, number=G["head_block"]))
    t, ln = lit(F_RUN, "SELECT toString(window_end) AS j_e FROM ingest_log WHERE window_start = {}")
    FR("K10 settle_window_in_doubt", ln, rfmt(t, G["ingest_log_newest_window"], epoch=0))
    t, ln = lit(F_RUN, "SELECT toString(fork_block) AS j_f, fork_epoch, max(depth) AS j_depth")
    FR("unfinished_repair", ln, rfmt(t, 1, epoch=0, REORG_DETECTED=1))
    t, ln = lit(F_RUN, "SELECT toString(trades_removed) AS j_t FROM correction_log")
    FR("close_repair", ln, rfmt(t, 0))
    t, ln = lit(F_RUN, "SELECT count() AS n FROM reorg_log WHERE fork_block = {fork_block}")
    FR("reorg_already_logged", ln, rfmt(t, fork_block=G["head_block"], epoch=0))

    t, ln = lit(F_FOLD, "SELECT hex(token) AS j_token, toString(launch_block) AS j_lb, launch_log_index")
    FF("K7 load_boot: token registry (whole table)", ln, t, big=True)
    t, ln = lit(F_FOLD, "SELECT hex(pool_id) AS j_id, toUInt8(kind) AS kind, hex(currency0) AS j_c0")
    FF("K8 load_boot: pool registry (whole table, sorted)", ln, t, big=True)
    t, ln = lit(F_FOLD, "SELECT {STATE_SELECT} FROM token_board FINAL WHERE last_activity_time >= now() - INTERVAL 7 DAY")
    with_clock("K2 load_boot: active set", "fold", f"{F_FOLD}:{ln}", rfmt(t, STATE_SELECT=STATE_SELECT), chain_now, big=True)
    t, ln = lit(F_FOLD, "SELECT hex(quote_token) AS j_q, toUnixTimestamp(max(minute)) AS j_m")
    FF("K9 load_boot: newest on-chain rates", ln, t)
    t, ln = lit(F_FOLD, "SELECT {STATE_SELECT} FROM token_state WHERE token IN ({})")
    FF("fetch_states (1,000 tokens, one batch)", ln, rfmt(t, in_list(G["tokens_1000"]), STATE_SELECT=STATE_SELECT))
    FF("fetch_states (the 4 test tokens)", ln, rfmt(t, in_list([c["token"] for c in CASES]), STATE_SELECT=STATE_SELECT))
    t, ln = lit(F_FOLD, "SELECT hex(token) AS j_token, hex(holder) AS j_holder, toString(sum(delta_raw)) AS j_bal")
    FF("K3 fetch_ledgers (200 tokens, one batch)", ln, rfmt(t, in_list(G["tokens_1000"][:200])), big=True)
    for c in CASES:
        FF("K3 fetch_ledgers (1 token)", ln, rfmt(t, in_list([c["token"]])), case=c["label"], big=c["label"] == "busiest")
    t, ln = lit(F_FOLD, "SELECT hex(token) AS j_token, toUInt8(cohort) AS j_cohort, hex(wallet) AS j_wallet")
    FF("fetch_members (200 tokens, one batch)", ln, rfmt(t, in_list(G["tokens_1000"][:200])))
    t, ln = lit(F_LEASE, "SELECT hex(block_hash) AS j_holder, toString(max(seq)) AS j_last")
    add("lease read_holders (horizon 180 s)", "fold", f"{F_LEASE}:{ln}", rfmt(t, LANE=LEASE_LANE, horizon_ms=180000))
    t, ln = lit(F_LEASE, "SELECT toString(toUInt64(toUnixTimestamp64Milli(now64(3)))) AS j_now")
    add("lease server clock", "fold", f"{F_LEASE}:{ln}", t)

    # ------------------------------------------------------------------ the design catalogue (queries.py)
    from queries import Q
    fx = lambda h, n=20: f"toFixedString(unhex('{h}'), {n})"
    qpath = "evidence/phase4/queries/queries.py"
    qtext = open(os.path.join(DESIGN, qpath)).read()
    per_token = lambda s: any(k in s for k in ("{token}", "{quote}", "{wallet}", "{wallets}", "{pool}", "{from}", "{l}"))
    for q in Q:
        m = re.search(r'^q\("%s",' % re.escape(q["id"]), qtext, re.M)
        src = f"{qpath}:{qtext.count(chr(10), 0, m.start()) + 1}"
        sql = q["sql"]
        if not per_token(sql):
            b = {"{tokens}": ", ".join(fx(x) for x in G["tokens_1000"][:100]),
                 "{creator}": fx(G["creator_most_launches"]), "{prefix}": "'pe'",
                 "{b}": G["ingest_log_newest_window"], "{epoch}": "0"}
            if q["id"] == "K4":
                b["{b}"] = "120600000"
            for k, v in b.items():
                sql = sql.replace(k, v)
            with_clock(q["id"], "design", src, sql, chain_now, db="", big=q["id"] in ("K2", "K7", "K8"))
            continue
        for c in CASES:
            t1 = c["t1"]
            frm = (f"toDateTime({t1}) - INTERVAL 1000 SECOND" if q["id"] == "C3" else
                   f"toDateTime({t1}) - INTERVAL 7 DAY" if q["id"] in ("C1", "C2U", "M1") else f"toDateTime({c['t0']})")
            wallets = c["holders_top100"] if q["id"] in ("HO2", "EB2") else [c["top_trader"]] + c["early_buyers"][:20]
            b = {"{token}": fx(c["token"]), "{quote}": fx(c["quote"]), "{wallet}": fx(c["top_trader"]),
                 "{wallets}": ", ".join(fx(x) for x in wallets), "{excluded}": ", ".join(fx(x) for x in (POOL_MANAGER, FLAP_PORTAL)),
                 "{pool}": fx(c["pool"], 32), "{b}": str(c["cursor_block"]), "{l}": str(c["cursor_log_index"]),
                 "{from}": frm, "{to}": f"toDateTime({t1}) + INTERVAL 1 SECOND", "{bucket_secs}": "60",
                 "{tokens}": ", ".join(fx(x) for x in G["tokens_1000"][:100])}
            s = sql
            for k, v in b.items():
                s = s.replace(k, v)
            with_clock(q["id"], "design", src, s, f"toDateTime({t1 + 1})", case=c["label"], db="",
                       big=(q["id"] == "K3" and c["label"] == "busiest"))
    for s in out:
        assert "{" not in re.sub(r"'[^']*'", "", s["sql"]) or s["comp"] == "trading", (s["id"], s["sql"][:300])
    return out


if __name__ == "__main__":
    S = build()
    want = sys.argv[1] if len(sys.argv) > 1 else None
    seen = set()
    for s in S:
        key = (s["comp"], s["id"], s["variant"])
        if want is None:
            if key not in seen:
                print(f"{s['comp']:8} {s['id']:70} {s['src']}")
            seen.add(key)
        elif want in s["id"] and (len(sys.argv) < 3 or sys.argv[2] == s["case"]):
            print(f"-- {s['comp']} | {s['id']} | {s['case']} | {s['variant']} | {s['src']} | db={s['db']} params={s['params']}")
            print(s["sql"]); print()
    if want is None:
        print(len(S), "statement runs,", len(seen), "distinct statements")
