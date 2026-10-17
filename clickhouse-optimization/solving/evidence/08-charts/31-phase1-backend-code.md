# 08-charts / 31: phase 1 backend code facts (USD route through ring + coalescer)

Read-only research at **f16360f82** (deployed st-indexerd). Between ebd949373 and f16360f82 the only change in these files is `handle_dev_tokens` in http_server.rs (around 6311), which is not on the candle path. Line numbers in 30-code-references.md still hold at f16360f82, with the exceptions noted below.

Labels: **MEASURED** = read in the code at the cited line. **INFERRED** = follows from code I read, not observed running. **UNKNOWN** = needs prod data or code I did not read.

Paths: `ring` = crates/st-indexer/src/terminal/candle_ring.rs, `http` = crates/st-indexer/src/http_server.rs, `candles` = crates/st-indexer/src/terminal/candles.rs, `coal` = crates/st-indexer/src/terminal/candle_coalesce.rs, `cqb` = crates/st-indexer/src/candle_quote_backfill.rs, `repair` = crates/st-indexer/src/candle_repair.rs, `ch` = crates/st-indexer/src/persistence/clickhouse.rs, `ct` = crates/st-indexer/src/terminal/complete_to.rs.

---

## A. candle_ring.rs

### Data structure (MEASURED)
* Key `RingKey { mint: String, res_secs: i64 }`, ring:659-662. **There is no unit field.**
* `Entry { bars: Vec<Candle>, covers_from, covers_to, state: u64 (F3 history word at fill), arm: CandleArm, used (LRU), bytes }`, ring:665-683. The bars are SPARSE. Coverage comes from the range, not from `bars.len()` (ring:666-669).
* `Inner { map: HashMap<RingKey, Entry>, bytes, clock }` sits behind one `std::sync::Mutex`, ring:686-690 and 699-713. There is one process-global ring, `global()`, ring:1150-1163.

### What decides "settled" (MEASURED)
* `settled_to(now, settle, res) = align_down(now - settle, res)`, ring:523-525.
* The settle margin is **not** the raw 90 s. `RingCtx::sample` sets `settle = complete_to::effective_settle(now, settle_secs(), complete_to::current())`, ring:636-651, and `effective_settle = settle.max(now - complete_to)` (ct:519-521). So the settled edge is `align_down(min(now - 90, complete_to), res)`. **Both the 90 s rule and `complete_to` apply, and the more conservative one wins.** When `complete_to` is `None`, only the 90 s wall-clock rule applies (ct:519-521, ct:480-485).
* `TERMINAL_CANDLE_RING_SETTLE_SECS` defaults to 90 and is clamped to 5..=3600 (ring:265, 302-306, 319-328).

### Lookup outcomes, `get` (ring:781-870, MEASURED)
* `split = settled_to(now, settle, res).min(align_down(to, res))` (ring:799). If `split <= from`, the result is a Miss (ring:801-804).
* Miss when there is no entry (813-816), when **F3** fails (`e.state != ctx.state`, which removes the entry and counts an invalidation, 821-828), when **F4** fails (arm mismatch, entry kept, 833-837), or when the left edge is not covered (`covers_from > from`, 842-845).
* Otherwise `serve_hi = min(split, covers_to)`. The result is `Hit{bars in [from, serve_hi), tail_from: Some(serve_hi) if serve_hi < to else None}` (852-869).
* Reads are not gated on `hot` (docs ring:178-180).

### Fill and extend (ring:895-1073, MEASURED)
* Order: hot gate (913-916) → F4 (`ctx.arm == None || ctx.arm != read.arm` refuses, 922-925) → split computed the same way as in `get` (935) → F3 `state_admits_fill(ctx.state, history_state(mint))` (942-945) → keep only `bars < split` (946-947) → an empty prefix is refused unless the arm is Raw (961-963).
* Extend (`try_extend`, 1035-1073) happens when the state matches, the arm matches and `covers_from <= served_from <= covers_to`. It appends only `[covers_to, split)`, and only while the entry stays within cap/8 (1056).
* Otherwise the entry is replaced. An entry larger than cap/8 is refused (984-987). LRU eviction then runs until the new entry fits (991, 1077-1093).
* Coverage is recorded from `read.served_from` (F2, 908).

### Hot gate (MEASURED)
* In the HTTP path, `hot = interest.is_viewing(mint)` (http:1941-1946). `warm=1` does not mark interest (http:1214-1217, `warm_prefetch_skips_interest` http:894-896).
* Boot hydration is a second population: `hot = is_seeded_at || is_viewing_at`, terminal/ring_hydrate.rs:629-631, fill at :651.

### Eviction and byte budget (MEASURED)
* The cap is `TERMINAL_CANDLE_RING_MB`, default 256 MiB, clamp 1024, `0` disables (ring:259, 290-296).
* `entry_bytes = n * size_of::<Candle>() + mint.len() + 128` (ring:278, 283, 693-695).
* Sweep: the prewarm task runs every 1 s (terminal/prewarm.rs:41, :183) and calls `global().sweep(|m| is_viewing_at || is_seeded_at)` (prewarm.rs:390-393). This drops every entry, whatever its res, for a mint that is not viewed or seeded. `sweep` and `drop_mint` match on `k.mint` only (ring:1107-1146).

### Invalidation paths, one by one

| Path | Function / file:line | Keyed by | Touches ring? |
|---|---|---|---|
| **F3 history-write fence, live flush** | `HistoryWriteGuard::arm(self.rows (mint, block_time))` in `TradeBatchState::flush`, ch:20116-20120 | mint-hash slot (`epoch_slot`, ring:358-365; 2^18 slots, ring:270). Effectively **(mint)**, all res, all ranges | Yes. The word moves on arm (+in-flight) and on drop (+gen), ring:440-473. `get` drops the entry on mismatch (ring:821-828). The fill is refused if the word moved or was in flight (ring:942) |
| F3, old-partition lane | `insert_old_batch` arm, ch:4934-4940 | (mint) | Yes |
| F3, candle repair | `HistoryWriteGuard::arm(mints.iter().map(|m| (m, start)))`, repair:2676-2679, held across every delete and reinsert step (repair:2680-2700) | (mint) | Yes. **This covers the USD rung too**: repair rewrites `candles_usd_1s` and `_1m` (repair:810-878) under the same guard |
| Qualifying rule | `is_history_rewrite(ts, now, settle) = ts < now - settle_secs()` (ring:407-409, used at :444-447). It uses the raw 90 s, not effective_settle | | INFERRED airtight: a row lands after the fill, so `now_write > now_fill`, and every cached bucket has `ts < covers_to <= now_fill - 90 < now_write - 90`. So any row that lands in a cached bucket arms |
| **F4 arm fence** | `get` ring:833-837, `fill` ring:922-925, `splice_decision` ring:586-604 | (mint, res) entry | Miss without removal |
| **candle_revision / bar_reset** | candle_revision.rs header (1-55): `note_committed`, `note_lost_batch`, `note_rebuilt` → room `CandleRevision` → `bar_reset` frame | room | **Does not touch the ring.** The doc says so: "The server-side candle cache needs nothing new: ... F3 is armed around these same two INSERT paths" (candle_revision.rs:50-54). The revision itself does not invalidate anything. It relies on F3 having already fired at the insert |
| **Retraction (issue 3, `trades_retracted`)** | live_retract.rs:1-35 boundary table: "holders, bots, KOL, cohorts, ClickHouse: neither". The rollout flags are gone (live_retract.rs:74). grep finds no candle_ring, history_state or HistoryWriteGuard in live_retract.rs or registry/live_retract_card.rs | n/a | **No.** It rewrites room tape/bars and `memory_tail` only, never ClickHouse and never the ring. A phantom trade stays in `pulse.trades` until the fork re-inclusion ledgers drive a candle repair (repair:125-130), and that repair arms F3. So the ring always equals what ClickHouse holds (invariant 1 holds in the sense "shown = stored") |
| **Restart** | `global()` is a process `OnceLock` (ring:1150), and `history_table()` is also a process `OnceLock` (ring:351-354) | all | The ring starts empty on every boot (INFERRED from statics). Hydration then refills SOL only (ring_hydrate.rs:651) |
| Sweep / drop_mint | ring:1107-1146, prewarm.rs:390 | (mint) | Yes. Eviction, not a correctness fence |
| Edge cache | `candle_edge_policy` http:2265-2330 | URL | Not purgeable. `s-maxage` is at most 60 s (http:~2140). Never for a window past effective settle (http:1427-1440, condition (1) http:2282-2285) |

### Writers of pulse.candles_usd_1s (MEASURED)
1. **Live MV `pulse.candles_usd_1s_mv`**, migrations/clickhouse/0136_candles_quote.sql:291-372: `FROM pulse.trades WHERE block_time >= '__CANDLE_USD_LIVE_FROM__'`, `rate = sol_usd` (the trade row's own stamp), `price_u = price_sol * rate`, `eligible_u = ohlc_eligible AND rate > 0`. Its query was modified by 0159 (ch:7812, ch:32005) and by the 0165/0166 boot repair (ch:14066-14110). **It is fed by the same `pulse.trades` INSERTs as the SOL MV**, so every live, late or heal row that reaches `candles_1s` reaches `candles_usd_1s` in the same insert, and F3 is armed around that insert.
2. **Owner backfill `candle_quote_backfill`** (cqb:1-42, `rebuild_day` cqb:947-1000+): `DROP PARTITION` then `INSERT` per day (cqb:440, 1913). **It arms NO HistoryWriteGuard** (grep: the only arm sites are repair:2676, ch:4934, ch:20116, plus tests). It is refused for any day `>= owned_from` (`refusal`, cqb:313-324), so it rewrites only days before the live view existed. Readers are protected by coverage instead: `started` → wait `READER_DRAIN` = COVERAGE_TTL 60 s + read max + 10 s → drop → insert → `done` (cqb:918-925, 977-991).
3. **Candle repair** (repair:810-878 USD delete/reinsert, usd_rates_ready repair:1112, gating at repair:2611-2639): F3 is armed (repair:2676), followed by `candle_revision::note_rebuilt` (repair:2549).
4. **The "quote-price bridge"**: no such writer exists. The USD "bridge" is the read-time OHLC continuity fix `room_bars::finish_api_candles` (room_bars.rs:2115), applied in serve_usd_candles at http:1760-1764 after the read. It writes nothing.
5. No `ALTER ... UPDATE sol_usd` on `pulse.trades` found (grep over crates/ and migrations/; INFERRED none, grep-based).

### Can a USD bucket change while the SOL bucket stays the same (the risk for sharing SOL invalidation)?
* **Live, late fill, heal, redrive, old-partition:** the MV is fed by the same insert, and F3 fires on the shared slot. **Covered** (MEASURED for the arm sites; INFERRED that no trades insert path bypasses them, which the ring docs claim at ring:63-69).
* **Candle repair that changes only USD** (e.g. pricing rows from `sol_usd_minute`, repair:816-870, 1007-1035): F3 is armed per mint across the whole run. **Covered** (MEASURED repair:2676).
* **Owner backfill rebuild of a pre-`owned_from` day:** this changes USD bars and leaves SOL alone, and **it does not move the F3 word.** **NOT covered by F3.** It is covered only through `usd_from` (coverage). This is the one real gap if a USD ring entry could hold days before `owned_from`.
* **A late trade into a `done` pre-owned day:** the live USD MV does not fold it (the WHERE clause is `block_time >= LIVE_FROM`), the SOL MV does, and F3 fires anyway (the trade insert). Coverage then re-opens the day through the watermark (cqb:597-621), so `usd_from` moves forward (INFERRED via `covered_from`, cqb:1089-1105).
* **USD 1s TTL** (`CANDLES_USD_1S_TTL_DAYS`, 1..30, ch:7752-7765) can be shorter than SOL's. `ttl_only_drop_parts` silently drops old USD days with no fence. Coverage moves `usd_from` (cqb:352-359). This does not matter for 1,500 s windows (INFERRED).
* **F3 is per process** (atomics in a process `OnceLock`, ring:351). If another process wrote `pulse.trades` or ran the candle repair, the serving process's word would not move. This is the same for SOL today. Whether any second writer process exists in prod is **UNKNOWN** (the repair has a leader election, repair:118-123; `complete_to` mentions standby and shadow pods, ct:66-68).

---

## B. serve_candles_via_ring flow (http:1920-2028, MEASURED)
1. If the ring is disabled, it does a plain `fetch_candles_with_client` (http:1929-1932).
2. `ctx = RingCtx::sample(mint, now, preferred_candle_arm(res, from, to, now), is_viewing(mint))` (http:1941-1946). This samples the history word **before** any read.
3. `ring.get(...)` (http:1947):
   * **Hit, no tail**: rows come from RAM, `served_from = from`, source `"ring"`, recorded `ring_full` (http:1948-1962). Zero ClickHouse reads.
   * **Hit with tail `split`** (= `min(settled_to, covers_to)`): it reads `fetch_candles_with_client(split, to)`, which runs through the coalescer (http:1967). Then `splice_decision(ctx.state, history_state(mint) re-read, split, tail.served_from, ctx.arm, tail.arm)` (http:1972-1979): `Refetch` → full read (http:1986-1988), `TailOnly` (narrowed tail) → tail only (1989-1992), `Splice` → `splice_ring_tail` offers the tail back to `fill` (which extends `covers_to`), then concatenates (http:1993-2004, 2032-2045). Source `"mixed"`, recorded `ring_partial`.
   * **Miss**: full read, then `ring.fill(mint, res, to, ctx, &read)` (http:2010-2015).
4. The caller then runs `finish_served_candles` (http:1396-1404, defined at http:965-1059): `drop_carried_bars`, the memory_tail plus room provisional tail **only for buckets after complete_to**, then the bridge (`finish_api_candles`), then `mark_sources` / provisional. The ring stores pre-bridge ClickHouse rows; the bridge always runs on the served vector.
5. The response's `complete_to` is `live_tail::echo(finality.complete_to, res)` (http:1470-1473). `complete_to` was sampled once at http:1225, **before** the read. The response also carries room `epoch` and `bar_seq` (1474-1475). There is **no `revision` field** in the response. Revisions travel only as room `bar_reset` frames.
6. Edge cache: `candle_edge_policy(budget, &window, &read, now, effective_settle(...))` (http:1426-1440). There are 7 conditions (http:2225-2264): fully settled below effective settle, MV arm, non-empty, not narrowed, canonical URL, SOL/USD freshness, not trust-vouched. The 1,500 s window reaching now always fails (1), so the answer is `no-store`.
7. `warm`: only skips `interest.mark` and room opening (http:1214-1217, 1259-1266). Reads still hit the ring. Fills are refused because `hot` is false (the `cold` counter, ring:913-916).
8. The `source` label is `ring_source.unwrap_or(candle_arm_source(read.arm))` (http:1406-1411): `ring` / `mixed` / `mv` / `raw` / `none`.

## C. serve_usd_candles / fetch_usd_candles (MEASURED)
* Dispatch: `unit == Usd`, then `inc_http_candles("usd")` and `serve_usd_candles(...)`, recorded with source `"usd"` (http:1280-1294). This happens **before** the SOL page and ring branch. `complete_to` is the one sampled at http:1225.
* Coverage: `candle_quote_backfill::coverage(client, RungFamily::Usd)` gives `covered_from(res, now)` = `usd_from` (http:1726-1734). Coverage is cached per process for **60 s** (`COVERAGE_TTL`, cqb:1108, 1141-1150). A cache miss costs 3 background-lane reads (cqb:1132-1180). A pool chart gets no client, so `usd_from = None` and no bars (http:1722-1725).
* Window: count mode uses `read_from = usd_page_read_from(res, to, n)` = `to - n * res * USD_PAGE_SPAN(8)`, bucket-aligned (candles:652-661). A window request uses `read_from = from` (http:1737-1740). Then `usd_read_window(read_from, to, usd_from)` = `[max(from, usd_from), to)` or `None` (candles:642-645).
* Read: `fetch_usd_candles` → `build_usd_candles_sql(res)` → `bind_candles_query(...).fetch_all::<Candle>()` → `keep_priced_usd_bars` (candles:684-697). **This calls the driver directly: no `run_candles_query`, no coalescer, no ring.** The SQL is at candles:594-623. The table is `usd_rung_table`: `candles_usd_1s` when res < 60, `candles_usd_1m` when res >= 60 (candles:570-576). Unpriced bars (`high = 0` / `low = inf`) are dropped (candles:628-637). Volumes are whole-mint, with no main-pool split (doc candles:589-592).
* Post-processing: `keep_newest(rows, limit)` (http:1756), the bridge `finish_api_candles(Some(mint), res, rows)` (http:1760-1764), then `live_tail::mark(rows, res, complete_to, 0)`, which sets the provisional flags (http:1765). There is **no room or memory tail merge**: buckets after complete_to come from ClickHouse only.
* `UsdCandlesResponse { unit: "usd", usd_from, #[flatten] candles: CandlesResponse }` (http:880-885). `CandlesResponse` includes `complete_to` (http:899-946). **So yes, the USD response carries `complete_to`** = `echo(complete_to, res)` (http:1786), with `epoch` and `bar_seq` set to `None` (1787-1788).
* No `Cache-Control` header is set on the USD response (http:1771-1791; the doc says "Not edge-cached and not ring-cached", http:1704).
* The `source="usd"` histogram is recorded in `record_candles_response` (http:1293). `execute_candles_query` is not used, so `st_indexer_candle_reads_total` does not see USD (see D).

## D. The coalescer (MEASURED unless noted)
* Key `CoalesceKey { mint, sql (full text), arm, from_unix, to_unix, history_word }`, coal:159-170. It is built in `run_candles_query_admitted` with `history_state(mint)` sampled at query stage (candles:3474-3481). It is a moka `try_get_with` singleflight, invalidated as soon as the leader resolves, with a 1 s leak TTL and 4,096 keys (coal:117-130, 302-357). **It is not a result cache.**
* The SQL text is deterministic per (res, rung, guard). `candle_query_guard_for` holds only static settings (candles:1913-1927). So the key varies only through **from/to and the history word**.
* Why joins are about 0: at 1S the FE window is `[now-1500, now)`. `resolve_candle_window` caps `to` at now (http:1124) and aligns `from` (http:1139). Both move every second, so two requests share a key only if they arrive in the **same wall second while the leader is still in flight** (p50 is a few ms). Ring tail reads have the same problem: `split = align_down(min(now - 90, complete_to))` and `to = now` both advance each second (INFERRED from ring:799 and http:1124). So **no key choice can make different-second requests merge without serving a stored result after it resolved**, which would break invariant 2 for buckets after complete_to.
* For USD: `candle_arm_for_sql` / `candle_read_path` do not recognise `candles_usd_*`, so they return path `"trades"` and arm `Raw` (candles:3287-3320). Harmless for keying, because the SQL text differs, but the metric label would be wrong if USD went through `execute_candles_query` (candles:3545-3582).
* A key that would make companions from many tabs merge: the only legal merge is an identical statement in flight at the same time. Aligning the window does not help at 1S, where windows are already whole seconds. The win from phase 1 is **rows/bytes per read** (1,500 buckets → about 90-130 tail buckets) plus zero-read full hits on historical windows. It is not the call count (INFERRED). Cutting calls needs the FE (no companion on `warm=1`, or only in USD display mode) or a fold-fed tail (phase 2).

## E. A second series in the ring
* **No unit dimension exists.** `RingKey` is (mint, res_secs) (ring:659-662), and nothing in `CandleRing` is generic over the series.
* USD rows are the **same `Candle` type** (`fetch_all::<Candle>`, candles:695; struct at candles:222-279), so `Entry.bars: Vec<Candle>` can hold them unchanged. The minimal change is to add a `unit`/`series` field to `RingKey` (and to `get`/`fill` arguments). `sweep`/`drop_mint` match on mint only, so they cover both automatically (ring:1107-1146). F3 is per mint slot, so it covers both automatically.
* Memory: `Candle` is 10 × 8-byte fields plus `carried: bool`, `bridged: bool`, `provisional: Option<bool>` (candles:256-279), so `size_of` is about **88 B** after padding (INFERRED; the ring comment ring:243 says 80 and is stale). A full 1S entry is 1,500 × 88 = **132 KB** + 128 + mint ≈ 132.2 KB. 256 MiB holds about 2,000 such entries. With the USD leg added, every viewed mint costs about 2× (INFERRED). Real ring bytes and entries are **UNKNOWN** here (ops MCP RO was unavailable): read `st_indexer_candle_ring_bytes` / `_entries`.

## F. Room seed (MEASURED)
* `seed_request` (room_bars.rs:1468-1500): returns nothing if not viewing, a read is already in flight, `seed_exact()`, or the poll is not yet due (1476-1481). `plan(lanes, ctx.complete_to, now)` (1493). Minute rows are **reused only** when `seed_minute_final && p.lo == plan.lo && p.split == plan.split` (1494-1497).
* `room_seed::plan` (room_seed.rs:104-133): `ct = complete_to or now - 120`, `split = max(floor60(fine_from), floor60(hi - 3600))`, `hi = max lane fold_from`, `exact = complete_to >= hi` **at plan time** (before the read).
* `read_rows_scoped_with_client` (room_seed.rs:398-440): if minute rows are reused, it skips M1. It **always** reads `fetch(S1, plan.split, plan.hi)`, which is the WHOLE second part (431-435). It goes through `fetch_candles_with_client`, so it uses the coalescer but **not the ring**.
* `seed_arrived` (room_bars.rs:1504-1525) **replaces** `self.seed` wholesale (1516). Second rows below complete_to from the previous poll are **not kept**.
* Cadence `poll_after` (room_seed.rs:137-146): 1 s while `now < hi + 120`, then 10 s, until `exact`. A failure retries in 5 s (room_bars.rs:1521-1523). The tick spawns the read at terminal/rooms.rs:4941-4953.
* So with complete_to lag L, a seed polls about every 1 s from room creation until `complete_to >= hi`, where `hi` ≈ creation + 5 s rounded up to the minute for the coarse lanes. Each poll re-reads all of `[split, hi)`. With L ≈ 40 s median, that is about 40-100 S1 reads per seed (INFERRED from cadence; the prod median is from the caller).

---

## Phase-1 change spec (INFERRED design, from the facts above)

1. **ring**: add `unit: CandleSeries { Sol, Usd }` to `RingKey`. Thread it through `get(mint, unit, res, ...)` and `fill(mint, unit, res, ...)`. The entry layout, fences, extend, LRU, sweep and `drop_mint` stay as they are.
2. **candles**: add `fetch_usd_read(client, mint, res, lo, hi) -> CandleRead { served_from: lo, rows, arm: Mv, trust_vouched: false }` that calls `run_candles_query` (coalescer, `RawAdmission::NotRequired`) and then `keep_priced_usd_bars`. Teach `candle_read_path` the paths `usd_1s` / `usd_1m` → arm `Mv` (candles:3287-3320), so metrics and the key arm are honest.
3. **http**: add `serve_usd_via_ring`, a copy of `serve_candles_via_ring` with `ctx.arm = Mv` forced. Call it from `serve_usd_candles` for window mode only (count mode stays direct), on `window = usd_read_window(...)`.
4. **USD-only fence (closes the backfill gap)**: fill a USD entry only when `served_from >= coverage.owned_from`, i.e. days the live view owns. The backfill is refused there (cqb:317). Also store `usd_from` in the entry, or check `usd_from <= from` at lookup. Alternatively, arm `HistoryWriteGuard` in `rebuild_day`, but that is day-wide with no mint list, so the owned_from rule is simpler.
5. **Invariant 2**: unchanged. The split is `<= complete_to` (ct:519 + ring:799), so every bucket at or after complete_to is read fresh on the tail. Optional stricter rule: refuse a USD fill when `complete_to` is `None`.
6. **Invariant 3**: unchanged. The ring stores only `candles_usd_1s` rows. Nothing multiplies SOL by a rate.
7. **Population**: with today's hot gate and the 1 s sweep, a `warm=1` companion never fills, for SOL or USD. If most S1 traffic is board warms (UNKNOWN: no warm label, see 30 §7), phase 1 helps only viewed mints. To reach board traffic, add a bounded "recently warmed" population to both the fill gate and the sweep predicate, the way the hydrate seed set is done (ring_hydrate.rs:629-631, prewarm.rs:390-393).
8. **Seed (separate win)**: route the seed's S1 part through the ring, or re-read only `[max(split, previous complete_to), hi)`, keeping the final rows. Today every poll re-reads the whole second part (room_seed.rs:431-435, room_bars.rs:1516).

Risks to invariants: (a) the backfill rebuild has no F3, so it must be handled by rule 4; (b) F3 is per process, so another writer process is UNKNOWN; (c) when `complete_to` is `None`, settle falls back to 90 s wall clock (same as SOL today); (d) the coalescer cannot cut calls without violating invariant 2.
