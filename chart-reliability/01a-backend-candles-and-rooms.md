# 01a - Backend audit: candle production, /candles reads, room live_bars

Scope: BACKEND half of the terminal chart pipeline, repo solana-terminal, worktree
`st-wt-chart-reliability` (detached at origin/main 25a5fc2605). Read-only; no cargo run.
Incident: 2026-10-31, 1s chart on a busy token (~100 trades/min) did a full TradingView
series rebuild every 8-30 s; browser counter says every reload ask was `older_bucket`.

Labels: CODE = read in code (file:line). MEASURED = a metric/log someone gave me (none was
given to me for this audit, so there is no MEASURED claim except where the repo's own docs
quote one, marked "DOC-MEASURED"). INFERRED = derived by reasoning from CODE. UNKNOWN = could
not establish.

Paths are relative to `crates/st-indexer/src/` unless they start with `crates/`.
`rb` = terminal/room_bars.rs, `rooms` = terminal/rooms.rs, `c` = terminal/candles.rs,
`http` = http_server.rs.

---------------------------------------------------------------------------------------------

## 0. The answer to the headline question (read this first)

**Yes. A CLOSED 1 s bucket is re-sent by the room, with the SAME values, as a normal part of
the protocol: roughly once per traded second, about 6-12 s after it closed.**

Mechanism (all CODE):

1. A bar goes on the wire the first time as `closed: true, provisional: true` when the next
   bucket's first trade arrives (OpenBar::fold returns the closed bar, rooms.rs:1005-1043;
   offer() sets `closed = closed || !provisional`, rb:1980-2000). The room records it in
   `Lane.unconfirmed` (rb:2058-2083).
2. Once `complete_to` passes the bucket end, `finalize_lane` CONFIRMS every unconfirmed bar
   "Sent even when nothing changed, so the client can mark it confirmed" (rb:2110-2113).
   The confirmation is `closed: true, provisional: false`, built from the stored copy
   (`current_version` -> `unconfirmed.get(ts).to_candle()`, rb:2096-2110, 2150-2160).
3. It goes in `bars` only if it is still the newest bucket the lane sent
   (`in_order = ts > last_sent.ts || (ts == last_sent.ts && !last_sent.closed)`, rb:2163-2168).
   On a lane that sends a new bucket every ~1 s and finalises 6-12 s later, it is NEVER the
   newest, so the confirmation goes in `finals` (rb:2199-2207), i.e. it is by construction
   OLDER than a bar the client already holds (that is the stated reason `finals` exists:
   rooms.rs:2448-2466, terminal.md "finals").
4. The `complete_to` that gates step 2 sits ~6-7 s behind now at the median and ~12 s at p95
   on a steady pod (DOC-MEASURED prod 2026-09-30, complete_to.rs:57-75; terminal.md "Finality").
   Minutes after a burst/deploy.

Rate at 100 trades/min (INFERRED): ~1.67 trades/s Poisson -> P(second has a trade) = 1-e^-1.67
= 0.81 -> ~49 traded 1 s buckets/min -> ~49 FINAL confirmations/min via `finals` (on the 1s lane
alone; the other 13 lanes add far fewer). Each bucket is therefore sent ~3 times: forming
update(s) (`closed:false`, ~1 per trade, up to 4 Hz on the 250 ms tick or immediately with
instant flush), the `closed:true provisional:true` bar, and the `closed:true provisional:false`
confirmation. The existing metric that counts exactly this is
`st_indexer_room_bar_finalized_total{via="finals"}` (metrics.rs:23150-23157; rb:2085-2094).
I was not given its value. UNKNOWN until read.

**The documented client rule "a closed:true bucket is never resent" (terminal.md, Client rules)
is false for the FINAL confirmation.** It holds only for closed *provisional* bars. (CODE vs DOC
mismatch.) The same doc says elsewhere that the browser "compares it with what it drew and
swaps the window in only when it differs" (terminal.md ~3924). So whether a confirmation causes
a rebuild is decided by whether the FINAL bar differs from the provisional one the client drew.

**Can the confirmed values differ from what was drawn?** Two server paths, very different:

* Path A, confirm from the room's own fold (`finalize_lane`, no reload pending): the FINAL
  bar is a bit-for-bit copy of the last provisional version sent (same OHLC, volume, counts,
  `bridged`, `usd`), only `provisional` flips. CODE rb:2096-2110, 2137-2160. If the client
  rebuilds on these, the difference is client-side (e.g. it treats any `finals` entry with
  ts < its newest bar as `older_bucket`), not a server value change.
* Path B, the bucket was "tainted" and is RELOADED from ClickHouse (late fill into a closed
  non-final bucket, revision, retraction, mailbox drop, rejected closed bar, 1,024-bar cap, or
  ANY earlier pending reload on that lane): the FINAL bar is rebuilt from `/candles`-style rows
  (rb:1271-1349) and differs from the provisional in these CODE-provable ways:
    - `usd` leg is ABSENT (seed/reload bars are built from `CandleBar::empty` with `usd: None`;
      rooms.rs:571-585 comment, room_seed.rs:229-262) while the provisional bar had it;
    - volume/trades/open may differ because CH has fills the room folded differently or
      did not see (that is why it was reloaded);
    - float volume sum order differs (room: arrival order f64 add, rooms.rs:~760; CH: merge-
      order `sum(vol_sol)`): last-ulp differences are possible (INFERRED);
    - `bridged`/open recomputed against `held_close_before` (0.0 => unbridged first bar,
      rb:1356-1375).
  Path B is a CASCADE: `reload_pending(i, ts)` is true for every bucket `>= r.from` on the lane
  (rb:1205-1218), so after ONE late fill every later bucket that finalises before the reload
  lands is also dropped from the fold and reloaded (rb:2128-2146), at most one reload read per
  room per second (RELOAD_MIN_INTERVAL, rb:466). On a 1s lane with 6-12 s of finality lag that
  is on the order of 10 buckets turned from "copy of provisional" into "CH-derived, no usd".

**Does the room bar differ from the HTTP /candles bar for the same bucket?** For buckets AFTER
complete_to: no by design, /candles merges the room tail over CH when the room has >= as many
trades (live_tail.rs:75-130, http finish_served_candles 1100-1190). For FINAL buckets /candles
is pure ClickHouse (MV `candles_1s`), the room's confirmation is the room's fold: same
formulas pinned by golden tapes (candle_fold_golden.tsv, room_bars doc) but not provably
identical: arrival-order tie-breaks when `chain_order` is missing, summation order, fills the
room folded at `processed` that are later retracted, fills CH has that the room never saw.
Magnitude and frequency UNKNOWN (no parity metric on live-vs-CH per bucket; see section 6).

---------------------------------------------------------------------------------------------

## 1. Candle storage and read paths

### 1.1 Tables (CODE, migrations/clickhouse)
* `pulse.candles_1s` (0009): AggregatingMergeTree, ORDER BY (mint, ts), PARTITION by day,
  `TTL ts + 30 DAY`. open/close = `argMin/argMax` STATE keyed by `ord` tuple `(UInt64, Int32)`
  (chain order, later migrations 0039/0125 changed ord to slot/tx order), high/low =
  SimpleAggregate max/min, `vol_sol`, `vol_token` Float64 sums, trades/buys/sells UInt64 sums.
  Fed by MV `candles_1s_mv` at INSERT time per block; later migrations add price guards
  (0101 exec-price guard, 0122 pre-trade open, 0127 main pool, 0132/0159 dust never prices,
  0141/0142 split main-pool volume, 0166 wash dust).
* `pulse.candles_1m` (0015, cascaded from 1s with `-MergeState`; 365 d retention per
  c:1195-1210 comment and DEFAULT_MV_MAX_FLOOR_DAYS_1M=365).
* USD rung: `pulse.candles_usd_1s` (30 d) / `candles_usd_1m` (365 d), migration 0136:
  each row priced at ITS OWN trade-time `sol_usd` (stamped on `pulse.trades.sol_usd`); a row
  with no rate keeps volume, moves no USD price. Volume is SOL (whole mint, no main-pool
  split). Read by `build_usd_candles_sql`, c:622-654; dropped unpriced by
  `keep_priced_usd_bars`, c:656-668. Selected by `?unit=usd` (http serve_usd_candles :2025).
* Quote rung `candles_q_1s/1m` for `?unit=quote` (0136; not relevant to this incident).
* Per-pool candle tables (0163) for `?pool=` charts; pool charts never use the ring/MV
  ladder for the mint (http :1514-1560).
* Resolutions served: 14 (CandleResolution::ALL, c:~95-130). 1s,5s,15s,30s read `candles_1s`;
  >= 1 min read `candles_1m` when `TERMINAL_CANDLE_1M_READ` is on (prod sets "1",
  k8s/frankfurt/apps/st-indexerd.yaml:1695). `pick_candle_rung` c:1010-1018.
  NOTE: TradingView `res=60` means 60 MINUTES = H1 (`from_tv_str("60")`, c:~141-156), served
  from the 1m rung.

### 1.2 `complete_to` / trusted boundary
* `complete_to` (terminal/complete_to.rs): unix s; every trade with block_time < it is durably
  in `pulse.trades` (and so in the MVs, which fold before the insert is acked).
  Computation: `C = PersistFrontier::committed_through()` (min across ingest lanes, lowered
  by unrepaired writer loss and boot hole) -> slot -> block time of newest `BlockMeta`
  anchor <= S via `Anchors::proven_time_at` (min over later anchors, fork-safe) -> minus
  `BLOCK_TIME_SKEW_SECS = 1` (complete_to.rs:99, 255, 279). Recomputed at most every 100 ms
  (RECOMPUTE_MS :112). Monotone within a process. Held below a boot hole up to 600 s
  (BOOT_HOLD_MAX_SECS :105) and below stream-loss for LOSS_HOLD_MAX_SECS. `None` when
  unproven (standby pod, before first flush). A bucket is FINAL iff `ts+res <= complete_to`
  (`is_final`, complete_to.rs:523). `/candles` echoes it aligned down to the resolution
  (`live_tail::echo`, live_tail.rs:~290).
* Trusted boundary (different thing): `TERMINAL_CANDLE_MV_TRUSTED_AFTER_UNIX`, positive exact
  UTC midnight not in the future (c:1315-1330); prod value 1787011200 = 2026-08-18
  (k8s/frankfurt/apps/st-indexerd.yaml:1535). A request whose whole effective range starts
  at/after it may use the MV; otherwise the whole response goes to raw `pulse.trades`
  (`candle_mv_range_is_trusted`, c:1333). Per-day trust (`pulse.candle_day_trust`, 0104,
  candle_trust.rs) can EXTEND only the 1m rung backwards beyond the 28-day legacy window up to
  365 days across contiguous trusted UTC days (`plan_candle_route`, c:1517-1578;
  `trusted_run_start` c:1580). Trust-vouched reads are never memoised by ring or edge
  (`CandleRoute::trust_vouched`, c:~1450-1465).

### 1.3 Retention floors: why a `res=60 from=0` probe returns 32 days, not 28
Three different numbers (all CODE):
* **32 d** = `MAX_CANDLE_RETENTION_SPAN_SECS` (http:820): "current 30-day candle retention window
  plus the existing two-day part-drop allowance". Applied in `resolve_candle_window`
  (http:1267-1300): `from = max(from, to - 32d, to - 2000 bars)`. This is a REQUEST clamp,
  independent of rung, and is what makes `from=0` become `to-32d`. At 1s the 2000-bar cap
  binds first (33 min).
* **28 d** = `DEFAULT_MV_FLOOR_DAYS` (c:1136): "Both candle rungs carry a 30-day TTL, so 28
  leaves a 2-day margin". Applied in the READ (`clamp_from_to_mv_floor`, c:1274) for the 1s
  rung and as the legacy window for the 1m rung. `mv_floor_days` c:1254.
* **365 d** = 1m rung max depth when per-day trust is active (c:1201, 1208).
So a 32-day span for res=60 means the read went down the trust-EXTENDED route
(`TrustRoute::Extended`, c:1566-1572: floor_from = to-32d < legacy_from = now-28d and the
whole run trusted) and `served_from` (echoed as `from`) = the 32-day edge. If trust were
inactive/stale you would see 28 d. INFERRED (I cannot see the trust snapshot); the metric
`st_indexer_candle_trust_routes_total{route}` (c:1380-1410) says which route served.
`first_candle::served_floor_for` (first_candle.rs:100) and count-mode `page::served_floor`
(page.rs:~170) use the same arithmetic but WITHOUT the 32 d request cap (count mode pages up
to 7 days per request, PAGE_MAX_LOOKBACK_SECS page.rs:~108).

### 1.4 Read paths of `GET /terminal/{mint}/candles` (http:1396 handle_candles_tagged)
Order of arms (c:2510-3110 fetch_candles_shaped_with_trust):
1. Pool-narrowed (`?pool=`): raw only, no ring (http:1514+). Not relevant to a mint chart.
2. `serve_candles_via_ring` (http:2389): closed-candle RAM ring memoises the SETTLED prefix
   (buckets older than `settle_secs` = 90 s, `DEFAULT_SETTLE_SECS` candle_ring.rs:265; raised
   to the live complete_to lag by `complete_to::effective_settle` :532); partial hit reads only
   the tail. Ring refuses trust-vouched reads, empty reads, and arm mismatch (F1-F4).
3. `fetch_candles_shaped_with_trust`: plan route -> MV (mv-hit) -> if MV empty, arbitrate by
   probe -> MV pressure ladder (`degrade_windows`) -> raw `pulse.trades` aggregation
   (`query-time`, 2-permit semaphore CANDLE_RAW_CONCURRENCY=2, wait 2.5 s then SHED, c:1941).
4. Singleflight coalescer (`candle_coalesce.rs`): identical in-flight reads share one query.
5. Response edge `finish_served_candles` (http:1100): drop carried bars (mint chart main-pool
   only, c:2351) -> merge provisional tail: memory_tail (this process's just-written rows)
   then room tail (`live_tail::merge_tail_taken`: for buckets after complete_to the room bar
   wins if it has >= trades) -> `keep_newest` (count mode) -> bridge + last-line OHLCV guard
   `finish_api_candles` (rb:2311) -> `mark_sources` stamps `provisional` per bar -> genesis bar
   overlay.
6. Edge cache headers `candle_edge_policy` (http:~2817-2860): only a fully settled (90 s),
   MV-arm, non-empty, non-narrowed, canonical-URL, fresh-sol_usd, non-trust-vouched window gets
   `s-maxage`; anything touching the live edge is `no-store`.
7. Count mode (`limit=`): `serve_candle_page` (http:2222) -> candles/page.rs: newest N
   traded buckets before `to`; step 1 = 1 day, deep step to 7 days only if the MV serves it
   (RawArm::Refused); in-RAM 'page_cache' for settled pages.

Response envelope (CandlesResponse, http:1022-1080): `mint,res,from(=served_from),to,count,
sol_usd (CURRENT rate, not per bar), pool?, next_before?, exhausted?, complete_to?, epoch?,
bar_seq?, empty_reason?, degraded?, candles[]`. Candle JSON: `ts, open, high, low, close,
volume_sol, volume_token, trades, buys, sells, carried, bridged, provisional?` (c:~180-240).
No market cap in either HTTP or WS bars; no per-bar USD in SOL reads (USD = `?unit=usd` read,
or the room's `usd` leg).

### 1.5 The read log line (`info!` "terminal candle read", c:2815 and following)
Fields: `mint, res, span_secs (= requested to-from BEFORE floor clamp), path, rows, elapsed_ms`.
* `path=mv-hit`: MV answered non-empty (`unpriced` = rows that were all-dust, carried).
* `path=mv-empty`: MV answered empty; then `trades_in_span` = the existence probe
  (`SELECT 1 FROM pulse.trades WHERE mint=? AND ohlc_side_pool=0 AND block_time in
  [raw_from,to) LIMIT 1`, c:1787): `Some(true)` trades exist the MV missed -> fall back to raw;
  `Some(false)` genuinely empty -> serve empty as final; `None` probe errored/skipped -> serve
  empty. `fallback` = `probe_bounded && (qt_on_empty || trades_in_span==Some(true))`
  (`mv_empty_should_fallback`, c:1809). `probe_neg_cached=true` means `Some(false)` came from
  the in-process 10 s negative cache keyed `(mint, floor(log2(span)))`
  (`TERMINAL_CANDLE_PROBE_NEG_TTL_SECS`, c:2018-2060; bypassed when `memory_tail::holds(mint)`,
  i.e. this process just wrote rows for the mint; never used by count-mode reads).
* `path=mv-empty-unprobed` (mini charts), `mv-degraded` (narrowed under CH memory/time
  pressure, `served_from` > requested), `floor-clamp` (request predates floor),
  `inverted-window` (clamp pushed from >= to, answered empty), `raw-refused`,
  `query-time` / `query-time-cutoff` (raw arm; `-cutoff` = MV blocked by the trusted boundary,
  adds `mv_blocked_untrusted, mv_trusted_after_unix`).
* Page log "terminal candle page" (page.rs:~557): `before, limit, rows, covered_from,
  exhausted, deep, steps, elapsed_ms, path="page"`.
* Neither line carries: caller/warm tag, route (`trust` route is only on floor-clamp line),
  served_from (except degraded), ring vs CH, whether the room tail was merged, `complete_to`.

---------------------------------------------------------------------------------------------

## 2. Room `live_bars` frames

### 2.1 Frame schema (CODE, rooms.rs:2448-2466, rb:73-122; msgpack MAP `to_vec_named`, JSON-able)
`live_bars`: `{kind, epoch:u64, bar_seq:u64, bars:[LiveBar], complete_to?:i64, finals?:[LiveBar]}`
(`complete_to`/`finals` omitted when None/empty). `LiveBar`: `res_secs, ts (aligned), open,
high, low, close (f64 SOL/token), volume_sol (f64 SOL, main-pool fills that priced the bar),
trades, buys, sells (u32), carried (always false from a room since 2026-10-05), bridged,
closed, provisional (serde default false), usd? {open,high,low,close} (USD/token at per-fill
trade-time rate; key omitted when None)`. `volume_token` is `serde(skip)` - NOT on the wire.
There is NO market-cap field, NO USD volume, NO per-bar `bar_seq`. `epoch` = room instance
(`next_room_epoch`, rb:432: boot millis, strictly increasing) - changes on every room
(re)creation, process restart or eviction+recreate.
Other bar frames: `bar_reset{epoch,bar_seq,from_ts,reason,patch_follows?}` (rooms.rs:2469),
`bar_patch{epoch,bar_seq,from_ts,visible,reason,bars<=60,complete_to?}` (:2497), legacy
`bar{res_secs,bar,closed,seq}`, pool variants `pool_live_bars/pool_bar_reset`, and the control
frame `refresh` (section 3). `live_bars`/`bar_reset`/`bar_patch` share ONE counter `bar_seq`
(contiguous per epoch) and use room `seq=0`.

### 2.2 When each thing is sent
* Cadence: with `TERMINAL_ROOM_INSTANT_FLUSH` (default ON) a drain runs on the actor turn of
  the input that produced it once the mailbox is empty; the residual timer is
  `TERMINAL_COALESCE_MS` = 250 ms (rooms.rs:5442). So the forming bar of a 1s lane can go out
  once per trade; all 14 lanes' changed bars ride one frame.
* **Forming bar**: any lane whose open bar changed since last drain (`dirty`) is offered each
  drain (rb:1887-1898) as `closed:false, provisional:true`.
* **Closing**: OpenBar closes a bucket ONLY when a trade for a strictly newer bucket arrives
  (rooms.rs:1030-1042). A quiet token's last bar stays "open" until finalisation closes it by
  confirmation (`bars` path in finalize_lane).
* **Provisional closed bar**: `closed:true, provisional:true` (rb:1873-1881).
* **FINAL confirmation**: see section 0. Also `closed = closed || !provisional` means a bar the
  room considers FINAL is always `closed:true`.
* **Late trade into closed, not-final bucket** (`fold`, rb:1584-1596 / rooms.rs:1043): the
  trade is NOT folded (OpenBar leaves it out: "dropped from BAR-building only"); `taint(...,
  "late_trade")` drops the room's provisional bar for that bucket and reloads it from CH once
  FINAL (`reload_request` rb:1127, read via room_seed::read_rows, <=1 per second per room);
  no reset. The reload result is sent in `bars` if still newest, else `finals`
  (`confirm_reloaded`, rb:1453-1510).
* **Late trade into a SEALED (FINAL-sent) bucket**: `bar_reset{reason=late_trade}`; if
  `sealed_reach` allows (<=60 buckets over all lanes, lane recorded every bar it sent,
  mint room) it is `patch_follows:true` and the corrected bars come as `bar_patch` (capable
  client) or `finals` (legacy), else a real reset. rb:1598-1611, 1006-1031. FE subscribes with
  `caps: roomClientCaps()` (fe src/lib/ws.ts:2283), so patch-capable if that list includes
  `bar_patch` (UNKNOWN: contents of roomClientCaps).
* **Revision** (candle_revision.rs): repair/heal/backfill/redrive/candle-repair commits,
  live-send loss, lost writer batch, WAL replay, boot-band replay -> `RoomInput::CandleRevision`
  -> `revise` -> `bar_reset{revision}` coalesced to one per RESET_MIN_INTERVAL = 2 s (rb:779)
  plus reloads of every touched provisional bucket, and the open buckets reached stop
  publishing (`held_before`, `withheld{revised_open}`).
* **Retraction** (I3-T03): fills of an abandoned `processed` slot are taken back ->
  `revise_retraction(lo,hi)` -> `bar_reset{retraction}` + reloads (rooms.rs:4599).
* **Mailbox drop**: a full room mailbox refuses the trade -> `note_missed_input` ->
  `revise_as("mailbox_drop")` (rooms.rs:5213); a sealed reach here is always a real reset.
* **Heartbeat**: a VIEWED room with nothing to send emits an empty `live_bars` carrying only
  `complete_to` every `HEARTBEAT_INTERVAL` = 1 s (rb:499; the module comment still says
  "contract asks for one every 2 s") once complete_to is known (rb:1925-1950). Not a replay of
  any bar.
* **Catch-up on subscribe**: NONE at the relay - "pub/sub replays nothing" (st-ws manager.rs
  ~3378). A new ROOM (first viewer) SEEDS from CH (room_seed.rs): lanes fold only from
  `fold_from = created + 5 s` rounded up; earlier buckets are the seed's and go out as
  provisional bars, or FINAL in `finals` when the seed is exact. Inexact seeds are re-read
  every 5 s (SEED_POLL_SECS room_seed.rs:~150) and, if a re-read differs, "a changed seed bar
  or final bar goes out in `finals` only" (terminal.md). A second viewer joining an existing
  room gets nothing replayed and must GET /candles.
* **Coalescing downstream**: st-ws parks live_bars in backlog slot `{mint}|bars`
  (room_backlog_scope, st-ws manager.rs:1213); on a SLOW session a newer bar frame supersedes
  a parked one (keep-latest), the lost bars are the "gap evidence" in the next `bar_seq`.
  Egress channel (ROOM_EGRESS_CAP 8192) full -> frame dropped; only `bar_reset`/`bar_patch`
  are re-queued (rooms.rs `redeliver_dropped` ~5240-5290), a dropped `live_bars` is NOT
  redelivered although the book already recorded it as sent. The ws relay does not track
  `bar_seq` at all (live_bars has room seq 0 => "unsequenced", redis_bridge.rs:1588-1650).

### 2.3 Can a closed bucket be re-sent, and how often per minute?
| Case | Same values? | Sent in | Frequency (busy 1s token) |
|---|---|---|---|
| FINAL confirmation of a fold-sourced provisional bar | yes (bit copy, `provisional` flips) | `finals` almost always | ~ number of traded seconds/min (~49 at 100 trades/min, INFERRED) |
| Reload FINAL after late fill / revision / retraction / mailbox_drop / rejected_closed / cap | no: from CH, `usd` dropped, volume/open may differ | `finals` or `bar_patch` | per taint event x cascade (all later buckets within the finality lag); rate UNKNOWN: metric `st_indexer_room_bar_finalized_total{via=reload_finals|reload_bars}`, `..._reset_total{reason}`, `..._patch_total{reason}` |
| Seed re-read differing | no | `finals` | new/inexact rooms, every 5 s for first ~120 s then slower (SEED_POLL_SLOW_AFTER_SECS=120) |
| Sealed-bucket late fill | no | `bar_reset`+`bar_patch`/`finals` | per late fill into a FINAL bucket |
| Heartbeat | n/a | empty frame | 1/s per viewed room |

### 2.4 Room vs `/candles` for the same bucket - rounding, units, basis, stitching
* Units/basis equal by construction: SOL per token on the candle basis (post-trade pool
  price), `volume_sol` = SOL legs of main-pool priced fills only, since 0141 (rb header,
  rooms.rs:~725-735 vs c `candle_main_volume_projection_sql`). Neither carries USD volume
  or market cap. `/candles` adds `volume_token`; the room wire does not (merged from CH).
* Rounding: both f64, no explicit rounding anywhere; room sums fills in arrival order,
  CH `sum(vol_sol)` over a different order/merge tree => ulp-level differences possible
  (INFERRED). Prices are copied, not summed, so equal if the same fill is picked as open/close.
* Open/close selection: room uses chain order when each fill carries `CandleChainOrder`
  (`BarOrder::precedes`, rooms.rs:~790-815), else ARRIVAL order; CH uses `ord`
  (slot, tx position/hash, event_index). candle_ring.rs header: "Same trades, different bars".
* Open stitching: both bridge a priced bar whose open misses the previous close by >0.1 %
  (BRIDGE_TOLERANCE_REL rb:281; HandoffLedger suppresses across main-pool handoff). The room
  bridges against its lane's last close including closes from a seed; `/candles` bridges
  against the previous bar IN THE RESPONSE and NEVER bridges the first bar of a response
  (rb:312-340 `bridge_series`: "a window read and a live bar can therefore differ at the very
  left edge of what a client loaded"). Reload bars bridge to `held_close_before` (0.0 when
  the lane knows none -> unbridged).
* USD: room `usd` = per-fill `price x row rate`, max/min over both prices, not bridged; CH
  `candles_usd_1s` same by the golden test `should_fold_the_live_usd_leg_the_way_the_stored_
  usd_view_does` (DOC). Differences: (a) reload/seed bars carry no `usd`, (b) `usd_gap` fills
  withhold the leg (`served`, rooms.rs:~866), (c) `/candles?unit=usd` has whole-mint volume
  (no main-pool split) but the SOL read has main-pool volume.
* `sol_usd` in the HTTP envelope is the CURRENT oracle rate and changes every fetch
  (`current_sol_usd`, http:1317); any client that derives USD from SOL x `sol_usd` will see the
  same SOL bar produce different USD on a reload than on the live frame drawn earlier
  (INFERRED, FE-side question).

---------------------------------------------------------------------------------------------

## 3. Refresh / invalidation frames

| Frame | Producer | Driver / frequency | Client should |
|---|---|---|---|
| `refresh{scope=global,reason=rollover}` | resync.rs `ResyncPublisher` (:521-531) | once per boot, only AFTER the boot force-heal closes the deploy boundary (RolloverGate) | refetch everything it holds |
| `refresh{global,loss}` | resync.rs :563 from `pulse.ingest_breaks` rows (LOSS_BREAK_KINDS :1918) | per detected ingest break | refetch |
| `refresh{mint,gap_heal}` | resync.rs :637-666 (+ `hold_with` pending repairs :1305-1343) | each per-mint gap heal that lands rows | refetch the window it shows (watermark_slot authoritative, from/to advisory) |
| `refresh{mint,loss}` | rooms.rs `publish_room_resync` (:7029) on room teardown of a viewed room / return of a recently torn-down room; `marks_refresh_frame` (:3607) when owed marks overflow (>512 ids/256 KiB) | room churn; mark overflow | refetch tape/holders/header/candles |
| `bar_reset` | `LiveBarBook::queue_reset/queue_covered_reset` (rb:1622-1645); reasons `RESET_REASONS` (rb:240-251): late_trade, revision, retraction, mailbox_drop, redelivered, reload_failed, reload_too_wide, reload_removed, rejected_closed(unused), finalize(unused) | coalesced to 1 per 2 s per room; `patch_follows` only when every merged reset was covered and complete_to known | reload `[bucket_start(from_ts,res), now)` for each res shown, unless it advertised `bar_patch` and `patch_follows` (relay replaces it with an empty invisible `bar_patch`) |
| `bar_patch` | drain (rb:1894-1909) after a reload landed | per reload; <=60 bars | replace by (res_secs, ts) in place; `visible` = moved >0.1 % of old close |
| `epoch` change | new room instance | room (re)creation, eviction, indexer restart | restart sequence tracking; reload |
| `bar_seq` gap | not produced as a frame; client-detected | slow-session keep-latest supersede (st-ws manager.rs:1213), egress full drop, Redis publish loss | reload window (client rule) |
| `epoch` announce `{kind:epoch}` | resync.rs `start_epoch_announce` every 5 s on GLOBAL_ROUTE | st-ws only; never forwarded | n/a |
| `gap_heal` as a metric label | `st_indexer_room_control_frames_total{trigger}` (rooms.rs:2825-2841 + metrics_rev5.rs:1224) | | |

Client expectation is written in terminal.md ("Client rules" + "bar_reset"); no frame named
`bar_reset` is ever sent for a plain FINAL confirmation.

---------------------------------------------------------------------------------------------

## 4. Ordering, identity, dedup, late trades, revisions

* Trade -> candle (live): every venue row ends at one choke point (`send_trade_and_stamp`) and
  `room_feed::feed_rooms_from_record` builds the `RoomTrade` from the row with the SAME
  verdict function as the MV (`candle_verdict`, room_feed.rs header). The room is fed BEFORE
  the writer's `try_send` (candle_revision.rs `note_live_send_lost` doc), at `processed`
  commitment, in arrival order across lanes.
* Identity/dedup: ClickHouse: `LIMIT 1 BY signature, event_index` on the raw arm (c:~455) and
  insert-identity dedup for MV (a re-inserted duplicate would double count, 0009 caveat). Room:
  `FedKeys::claim` refuses `Replayed`, `Duplicate`, `OutOfOrder` recovered rows
  (room_feed.rs:36-70); "the room fold does not dedup" itself.
* Late/out-of-order: `OpenBar::fold` ignores a trade older than the live bucket (rooms.rs:
  1043) and `LiveBarBook::fold` converts that into taint/reload or sealed reset (rb:1557-1611).
  The test is per 1-s block_time second, so any arrival that is a second behind the newest
  seen is "late" on the 1s lane (and almost never on coarser lanes). Block times are
  non-decreasing along a fork but the stream is `processed` and multi-lane, so cross-lane
  delivery skew or abandoned-fork sibling stamps can produce this (frequency UNKNOWN).
* Revisions after the fact: see section 2.2 (candle_revision lanes: gap_heal, chain_catchup,
  history walk/heal, 7-day backfill, redrive, candle_repair, live_loss, write_log_replay,
  boot_band_replay). Ring is fenced by F3 on the same inserts (candle_ring.rs).
* Retention: see 1.3. TTL 30 d (1s) / 365 d (1m); HTTP window cap 32 d; MV floor 28 d.
* Unpriced buckets: mint chart drops any bucket without a priced fill (since 2026-10-05) -
  room `is_unpriced_head` withholds, `/candles` `drop_carried_bars`.

---------------------------------------------------------------------------------------------

## 5. Latency and settle windows

* Ingest -> visible in the ROOM: effectively immediate (processed stream, fold on arrival,
  instant flush). ingest lag p50 1.4 s / p99 2.5 s (DOC-MEASURED 2026-09-30,
  `st_indexer_ingest_lag_ms`, complete_to.rs:70-72).
* Ingest -> visible in CH `/candles` for FINAL buckets: after writer flush;
  `applied - committed` 5-11 slots median (2-4.5 s), p99 12-18 slots steady, 263-1,099 slots
  (1.8-7.3 min) after bursts (DOC-MEASURED same date). MV folds at insert, so no extra delay.
* `/candles` provisional tail covers `[complete_to, now)` from memory_tail + room tail.
* **FINAL latency**: complete_to ~ now - (ingest lag + committed lag + 1 s skew + bucket
  whole second) = ~6-7 s median, ~12 s p95 (DOC-MEASURED). Therefore **a 1s bucket stays
  `provisional` and its room version can still be replaced for ~6-12 s after it closed**;
  that is exactly the window in which a late fill taints it and swaps in a CH-derived bar.
  No 90 s here.
* 90 s is a CACHE settle margin only: the ring's F1 fence and the edge policy
  (`DEFAULT_SETTLE_SECS = 90`, candle_ring.rs:265; edge condition 1, http:2818-2822); it is
  raised to the actual complete_to lag when larger (`effective_settle`). It does not delay
  what the room or an uncached /candles read returns.
* Probe negative cache 10 s (c:2018), MV-empty only. Coalescer: in-flight only.
* Reload timing: at most 1 CH read per room per second (rb:466) and only once complete_to has
  passed the last bucket of the range; seed poll 5 s (then slower).
* Resync poll from the FE: every 2 s at 1S from the cache's settle mark (candle_ring header,
  FE #6410) - it reads the tail, which includes provisional room bars.

What explains a 1s bucket changing seconds after it closed (CODE): (1) the provisional ->
FINAL flip itself (values equal), (2) a late fill in the 6-12 s window (reload from CH),
(3) retraction of a processed fill, (4) revision from a heal lane, (5) seed re-read after
room creation, (6) bridging restated when an earlier bucket's reload changes its close
(`follow_new_close`, rb:1409-1450 re-sends the open bar with a new `open`).

---------------------------------------------------------------------------------------------

## 6. Observability

Present (names from CODE; labels in parens):
* Reads: `st_indexer_candle_reads_total{path,outcome,kind}` + `st_indexer_candle_read_seconds`
  (metrics.rs ~16432-16600, `record_candle_read`), `st_indexer_candles_request_duration_seconds
  {resolution,source}`, `st_indexer_candles_rows_returned`, `st_http_candles_total{unit,caller,
  warm}`, `st_indexer_candle_requests_total{caller,unit}`, `st_indexer_candle_trust_routes_
  total{route}`, `st_indexer_candle_cutoff_fallbacks_total`, `st_indexer_candle_page_cache_
  total`, `st_indexer_candle_api_provisional_total{source=room|memory|clickhouse}`,
  `st_indexer_candle_api_bar_rejected_total`, `st_indexer_candle_bridged_total{surface}`,
  `st_indexer_candle_genesis_bars_total`, `st_indexer_ch_cache_requests_total{cache=
  chart_probe_negative}`.
* Finality: `st_indexer_candle_complete_to_lag_seconds`, `..._complete_to_boot_total{outcome}`.
* Room bars: `st_indexer_room_bar_rejected_total{reason}` (10 reasons incl. `older_bucket`,
  `reopened_closed` - SERVER-side sequence guard, same word as the browser counter; do not
  conflate), `st_indexer_room_bar_withheld_total{reason}`, `st_indexer_room_bar_reset_total
  {reason,covered}`, `st_indexer_room_bar_patch_total{reason}`, `st_indexer_room_bar_finalized
  _total{via=bars|finals|reload_bars|reload_finals}`, `st_indexer_room_bar_reload_reads_total
  {outcome}`, `st_indexer_room_seed_reads_total{outcome}`, `st_indexer_candle_revisions_total
  {lane,outcome}`, `st_indexer_room_control_frames_total{trigger}`; realtime hop metrics
  `rt_events_total{hop=produced,event=room_bar}`, `rt_events_dropped_total{reason=egress_full|
  conflated|mailbox_full}`, `ws_room_frames_total{verdict}`.
* Logs: "terminal candle read/page" (above); warn "terminal candles query failed"; reload/
  seed failures only as metrics.

MISSING to explain a client rebuild from the server side:
1. No per-frame record of what a client was sent: nothing links a browser `older_bucket`
   reload to a server frame. Needed: a debug/sampled log (mint, epoch, bar_seq, kind,
   n_bars, n_finals, per-final {res,ts,via,changed_vs_provisional}) behind a flag.
2. No metric of "FINAL differed from the provisional the room had sent" (value-change
   counter by field: ohlc / volume / trades / usd_dropped) - the only direct test of whether
   Path A vs Path B is driving rebuilds. `finalized_total{via}` counts but does not compare.
3. No counter of `finals` entries per frame or per res (only per bar via), no gauge of the
   unconfirmed book size, no lag histogram of (confirmation time - bucket close).
4. No late-fill counter by lane/resolution before the reset decision (only
   `reset_total{reason=late_trade}` after coalescing; a tainted-then-reloaded late fill into a
   non-final bucket is counted only as a reload read).
5. No room-vs-CH parity metric per bucket (`st_indexer_candle_fold_mismatches` /
   `candle_parity*` are SQL fold/offline checks, not live room vs stored).
6. No `bar_seq` continuity tracking at the relay (live_bars is `seq=0` => "unsequenced"),
   so slow-session supersedes and Redis loss of a live_bars frame are invisible server-side
   except `conflated`/`egress_full` drops by event label.
7. Read log lacks `served_from`, trust route, ring/CH source, and the room-tail merge count.

---------------------------------------------------------------------------------------------

## 7. Defect candidates and non-issues

### Defect candidates (ordered by relevance to the incident)
| # | Candidate | Evidence | Severity |
|---|---|---|---|
| D1 | Protocol: every traded 1s bucket is re-sent as a FINAL confirmation in `finals` ~6-12 s after close, although docs say a closed bucket is "never resent". A client that treats any bar older than its newest as `older_bucket` / needs-reload will rebuild ~once per traded second; one that compares values will rebuild only on a mismatch. | CODE rb:2110-2113, 2163-2207, rooms.rs:2448-2466; terminal.md Client rules vs Finality. Rate INFERRED ~49/min | HIGH (design/contract; plausible direct trigger) |
| D2 | Reload-built FINAL bars drop the `usd` leg and may change volume/open; a reload cascades to every later bucket within the finality lag; so one late fill turns ~10 s of 1s bars into "different from drawn". | CODE rooms.rs:571-585, room_seed.rs:229-262, rb:1205-1218, 2128-2146, 1409-1450 | HIGH for USD-mode charts; MEDIUM otherwise |
| D3 | Late-fill detection is per whole second on the 1s lane; cross-lane skew / `processed` forks / retractions make "late" common on a busy token, and each is a CH round trip (<=1/s/room) plus swap. Frequency UNKNOWN. | CODE rooms.rs:1043, rb:1584-1596; metrics `reset_total{late_trade}`, `finalized_total{via=reload_*}` not provided | MEDIUM (needs metric) |
| D4 | `follow_new_close` re-sends the OPEN bar with a restated `open` after a reload changes the previous close, so a forming bar's open can change seconds later (visible price change). | CODE rb:1409-1450 | MEDIUM |
| D5 | Dropped `live_bars` frames (egress full / slow-session keep-latest) are not repaired server-side while the book believes they were sent; only the client's `bar_seq` gap rule saves it. | CODE rooms.rs `redeliver_dropped` ~5240-5290 (only BarReset/BarPatch), st-ws manager.rs:1213 | MEDIUM |
| D6 | Float last-ulp differences between room fold (arrival-order f64 sum) and CH (`sum`) for `volume_sol`; an exact-equality client comparator would call them different. | CODE rooms.rs apply(); candles_1s Float64 sums. Whether FE compares exactly: UNKNOWN | LOW-MEDIUM |
| D7 | `/candles` never bridges the first bar of a response; the live room bridges it, so the left-edge bar can differ between a reload and a live frame. | CODE rb:312-340 | LOW |
| D8 | Room open/close use arrival order when `chain_order` is missing, CH uses `(slot, hash, event_index)`. | CODE rooms.rs BarOrder; candle_ring.rs header | LOW (golden-tested path), UNKNOWN residual |
| D9 | HTTP `sol_usd` is the current rate, not a per-bar rate. | CODE http:1317, 1060 | depends on FE USD derivation (UNKNOWN) |
| D10 | Heartbeat comment says 2 s, code 1 s; doc client rule contradicts code (D1). | CODE rb:496-499 | trivial / docs |

### Non-issues ruled out
* A closed bucket being re-opened by a later trade: impossible; OpenBar ignores older trades,
  `ReopenedClosed` guard rejects a same-ts update after closed (rb:2214-2245), a FINAL bucket
  is sealed (late fill => reset/patch, never a reopen).
* `bar_reset` storms for plain confirmations: confirmations never reset. Resets are coalesced
  to one per 2 s per room (rb:779) and are `patch_follows` for revision/retraction/late_trade
  when sealed reach <= 60 buckets and the lane has a complete sealed record.
* The 90 s settle: cache-only (ring F1, edge policy), does not delay or alter room/uncached
  /candles output.
* 32 d vs 28 d: not a bug, three deliberate constants (1.3); only surprising because trust
  extension serves the 4 extra days.
* Heartbeats do not replay bars.
* The two `older_bucket` names: server `BarRejection::OlderBucket` is the room refusing to
  send an older non-final bar in `bars` (rb:2236); the browser counter is a different thing.
  Server-side effect is `st_indexer_room_bar_rejected_total{reason="older_bucket"}`, not
  provided; check it too.
* MV/raw divergence for the same read: arms are never mixed within one response; ring/edge
  key on arm (candle_ring F4, coalescer key).

### Suggested next measurements (cheap, no code)
`rate(st_indexer_room_bar_finalized_total[5m])` by via on the incident pod; `..._reset_total`
by reason/covered; `..._patch_total`; `..._reload_reads_total`; `st_indexer_candle_
complete_to_lag_seconds`; `st_indexer_candle_revisions_total` by lane; `rt_events_dropped_total
{event_type="room_bar"}`. If `via="finals"` ~ traded seconds/min and reset/patch are near zero,
the browser rebuild is a client reaction to D1 (Path A), not a server value change.
