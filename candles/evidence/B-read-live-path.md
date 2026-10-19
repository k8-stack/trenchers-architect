# Lane B: candle READ and LIVE path, stored candles to browser bytes

Read-only. Backend `solana-terminal` at **97913ebbf** (prod st-indexerd and st-ws-server images both `97913ebbfda1786fa5e87761a4b5d7943fb1a3db`, checked with kubectl 2026-10-19).
Labels: MEASURED (seen in prod logs/pod spec), CONFIRMED-CODE (read at the cited line), INFERRED, ESTIMATE, UNKNOWN.
Paths: `http` = crates/st-indexer/src/http_server.rs, `cdl` = crates/st-indexer/src/terminal/candles.rs, `ring` = terminal/candle_ring.rs, `rb` = terminal/room_bars.rs, `rs` = terminal/room_seed.rs, `rooms` = terminal/rooms.rs, `ct` = terminal/complete_to.rs, `lt` = terminal/live_tail.rs, `rbr` = crates/st-indexer/src/fanout/room_bridge.rs, `wsrb` = crates/st-ws-server/src/redis_bridge.rs, `mgr` = crates/st-ws/src/manager.rs, `rsy` = crates/st-ws-server/src/resync.rs.

## 0. Prod config that matters (MEASURED, pod env)

| Item | Value |
|---|---|
| `TERMINAL_CANDLE_RING_MB` | **64** (not the 256 code default) |
| `TERMINAL_CANDLE_RING_HYDRATE` | unset = ON |
| `CANDLE_1M_BACKFILL` | 1 (walk every 6 h; last "walk ended end=Clean" 16:27:55Z) |
| `ST_ROOM_INTEREST_WS` / `WS_ROOM_INTEREST_PUBLISH` | 1 / 1 |
| `WS_ROOM_REREGISTER_ON_EPOCH` | unset = ON |
| `WS_VISIBILITY_PROTOCOL` | 1 |
| `CH_DURABLE_LOG` | 0 |
| st-indexerd | 1 replica, RollingUpdate maxSurge 1 / maxUnavailable 0 |
| st-ws-server | 3 replicas |

Last indexer roll (MEASURED): container start 10:16:20Z, Ready 10:18:46Z, ws pods log "indexer epoch changed; re-registering held rooms" 10:19:08Z (pairs 5 and 6), global force-refresh forwarded 10:19:31Z.

## 1. History over HTTP

### Routes (CONFIRMED-CODE)
| Route | Handler | Notes |
|---|---|---|
| `GET /terminal/{mint}/candles` | `handle_candles` http:1298 (route http:9452) | `unit=sol` (default), `unit=usd`, `unit=quote`; `limit` = count mode; `pool`; `warm` |
| `POST /terminal/candles/mini` | `handle_candles_mini` http:6401, module terminal/candles/mini.rs | up to 25 series, 30..240 bars, MV only, no ring, no tail, no interest |
| `GET /terminal/{mint}/open` | `handle_terminal_open` http:5515 | candle window via `fetch_candles_with_client` (no ring), joined with status + cold card |
| WS resync lane (`kind=candles`) | rsy | st-ws-server calls in-cluster `GET http://st-indexerd/terminal/{mint}/candles` (no `unit`, no `warm`) for the FE live poll; timeout 3 s (rsy:82), 4 per socket, 64 per pod |

Resolutions: 1S 5S 15S 30S 1 3 5 15 30 60 240 360 720 1D (cdl:128-146). Anything else = 400.

### Window semantics (CONFIRMED-CODE, http:1189-1287)
* `to = min(to or now, now)`, NOT aligned (the newest bucket is the forming one).
* `from` default = 1,000 bars before `to` (DEFAULT_CANDLE_BARS http:788).
* `from >= to` = 400.
* Span clamp: at most MAX_CANDLE_BARS = 2,000 buckets (cdl:78) and 32 days (http:793). Clamped `from` is echoed.
* `from` aligned DOWN to the bucket (so the oldest bucket is whole), UP only when the 32-day cap set it (http:1269-1278).
* SQL is `ts >= from AND ts < to` (half open). Response `from` = what was served (`read.served_from`), which can be later than asked (pressure narrowing, retention clamp).

### SOL window flow (CONFIRMED-CODE)
1. `interest.mark(mint)` unless `warm=1` (http:1318-1321). Then `open_viewed_room` (http:1368-1369) opens or LRU-evicts for a room.
2. `complete_to::current()` sampled BEFORE any read (http:1329).
3. `serve_candles_via_ring` (http:2128-2225): `RingCtx::sample` (ring:636) with `hot = is_viewing(mint)` (http:2153).
   * full hit: zero CH reads, source `ring`.
   * partial hit: tail `[split, to)` read, `splice_decision` re-checks the history word after the read (http:2180), source `mixed`.
   * miss: full read then `ring.fill`.
4. `finish_served_candles` (http:1036-1123): drop carried bars (main pool only), memory tail then room tail merged only for buckets after `complete_to`, bridge + OHLCV guard (`finish_api_candles` rb:2115), `provisional` flags.
5. Response `complete_to = echo(complete_to, res)` aligned down (lt:206), `epoch` / `bar_seq` of the room tail if merged (http:1604-1609).
6. Error: `warn!("terminal candles query failed")`, metric source `error`, **HTTP 500 "candles query failed"** (http:1617-1626). The doc comment at http:1293-1297 says "returns an empty candle list (200) when ClickHouse is unset", which is true only for "no client".

### Fetch arms below the ring (CONFIRMED-CODE, cdl:2624-3030)
* MV arm first. MV error that is not resource pressure: falls to raw. Resource pressure (codes 241/307/159): narrowing ladder on the MV arm (cdl:2861-2929), `served_from` moves up.
* MV empty: one existence probe on `pulse.trades`. Probe empty = authoritative empty. **Probe failed = the empty MV read is returned as final** (cdl:2849-2856).
* Raw arm: 2 permits (`CANDLE_RAW_CONCURRENCY` cdl:1898). **Shed on wait timeout returns `CandleRead::empty` = 200 with zero candles, arm None, source `none`** (cdl:3003-3016). The mint chart response carries no `degraded` marker for this (only `?pool=` gets `degraded`).
* Every SQL runs with `max_execution_time` 5 s, 20M rows, 1 GiB (cdl:1940).

### USD route (CONFIRMED-CODE, http:1896-1983, cdl:711-723)
* Coverage lookup (60 s cache) gives `usd_from`; window `[max(from, usd_from), to)`.
* `fetch_usd_candles` calls `bind_candles_query(...).fetch_all()` directly: **no ring, no coalescer, no pressure ladder, no edge header**. CONFIRMED uncached.
* No memory tail and no room tail: buckets after `complete_to` come from ClickHouse only, so the USD live edge lags the SOL one by the flush delay (INFERRED, ~ the 5 s batch).
* Same bridge as SOL with the SOL handoff ledger (http:1947). Provisional flags from `complete_to` (http:1952).
* Error = 500.

### Empty-response cases (CONFIRMED-CODE)
| Case | Answer |
|---|---|
| unknown / wrong mint (safe base58) | 200, empty candles; room open counted `unknown_mint` |
| bad resolution, inverted window, `from`+`limit`, `limit=0`, bad unit, bad pool | 400 |
| window older than retention | clamped `from`, possibly empty |
| raw arm shed | **200 empty, no marker** (source `none`) |
| MV empty + probe failed | **200 empty, no marker** |
| USD with pool | 200, `usd_unavailable: pool_selected` |
| USD window before `usd_from` | 200, no bars, `usd_from` echoed |
| CH error/timeout (non-pressure, or ladder exhausted and raw fails) | 500 |

## 2. Candle ring

* Key `(mint, res_secs)`, no unit (ring:659-662). Sparse bars, coverage by range.
* Settled edge `settled_to = align_down(now - settle, res)` (ring:523), `settle = max(90, now - complete_to)` (`effective_settle` ct:515-517, used in `RingCtx::sample` ring:636-651). With `complete_to = None`, only 90 s applies.
* get (ring:781-): `split = min(settled_to, align_down(to))`; F3 state mismatch removes the entry; F4 arm mismatch misses; partial left coverage misses.
* fill (ring:895-): hot gate first (`cold` counter, ring:913), F4, split, F3 `state_admits_fill`, keep bars `< split`, empty prefix refused unless Raw.
* F3 write fence `HistoryWriteGuard::arm` (ring:440): arms only rows with `ts < now - 90` (raw 90, ring:407). Arm sites at 97913ebbf: live flush clickhouse.rs:20451, old-partition lane clickhouse.rs:5092, candle repair candle_repair.rs:2678, **new: write-log replay ch_wal.rs:1715**.
* Sweep every 1 s drops every entry of a mint that is not viewed and not hydrate-seeded (prewarm.rs:390-393).

### Can the ring serve a stale bucket?
* Live writes, late fills, heals, redrives, old-partition, candle repair, WAL replay: fenced. Airtight by the clock argument (a cached bucket is `< now_fill - 90 < now_write - 90`). INFERRED airtight, same as 31-phase1 §A.
* Phantom repair: lightweight `DELETE FROM pulse.trades` (consistency_jobs/phantom_repair.rs:373) does not change `candles_1s`; it queues a candle repair before and after the delete (:762, :815), and the repair arms F3. Shown = stored at every step. OK.
* **Not fenced (CONFIRMED-CODE):**
  1. `candle_backfill` (1m rung) `ALTER TABLE pulse.candles_1m DROP PARTITION` + reinsert (candle_backfill.rs:578), running in prod every 6 h, adopting cascade days older than ~21 days. No `HistoryWriteGuard`. A coarse-resolution entry (1h/4h/6h/12h/1D windows reach 32 days) that spans an adopted day keeps the pre-rebuild bars until evicted, and a read landing between DROP and INSERT can cache a hole. Exposure: viewed mints only (sweep), about one day rebuilt per calendar day. INFERRED low.
  2. `candle_quote_backfill` (USD/quote rungs, pre-`owned_from` days). Not in the ring today (USD uncached), so no effect now.
  3. Operator binaries `bin/quote_scale_repair`, `bin/graduate_quote_repair`, `bin/fold_settle` lightweight-DELETE and re-insert `candles_1s` / `candles_1m` from ANOTHER process (quote_scale_repair.rs:961-977, settle.rs:745). The fence is per process, so st-indexerd's ring and rooms are not told (no F3, no `candle_revision`). One-shot, operator-run. INFERRED low.
  4. TTL drops (`MATERIALIZE TTL`, `ttl_only_drop_parts`): only bars past retention.
* `complete_to = None` (boot, unproven): the ring caches up to `now - 90`. If ingest lags more than 90 s, a bucket can be cached short; the late rows then arm F3 and drop it. Self-healing. INFERRED.

## 3. Rooms

### Creation and cap (CONFIRMED-CODE)
* `activate_for_viewer_outcome` rooms:5104: existing, or under `viewer_open` lock evict an unviewed, invisible LRU room (`free_slot_for_viewer`, up to 8 attempts) else `Refused` (`rt_events_dropped_total{hop="ingest",event_type="room_open",reason="ceiling"}`).
* Cap: `TERMINAL_MAX_ROOMS` default 2,000 (prewarm.rs:29), +256 viewer headroom (rooms:1609), viewed ceiling 5,000 (rooms:1666).
* Callers: `/candles` (non-warm), `/open`, `room:interest` subscribe/refresh, live trades `route_or_activate`.
* "viewing" for a room = interest set marked within 600 s (`drain_ctx_now` rooms:4415-4421, `INTEREST_TTL_SECS` interest.rs:19). A ws unsubscribe only removes the viewer key (room_interest.rs header), so a closed tab keeps its room "viewed" (seeds, reloads, 1 s heartbeats, ring fills) for up to 10 min.

### Seed (CONFIRMED-CODE)
* `lane_fold_from = created + 5 s`, rounded up to `min(res, 60)` (rb:731-740). Trades before it are the seed's.
* `plan` (rs:104-133): `ct = complete_to or now-120`; `lo` = earliest non-final bucket start; `hi` = max lane fold_from; `split` = minute floor of the finest need, at least `hi - 3600`; `exact = complete_to >= hi`.
* Read (rs:391-435): `M1 [lo, split)` (reused only if final and same plan) + `S1 [split, hi)` **always whole**.
* `seed_arrived` replaces the seed wholesale (rb:1518). `poll_after` (rs:137-146): 1 s while `now < hi + 120`, then 10 s, until `exact`. Failure: retry 5 s (rb:1523).
* Seed and reload reads go through `fetch_candles_with_client` (coalescer, not ring).
* Before the first seed lands, the straddle bucket of every lane coarser than 1 min is withheld (`st_indexer_room_bar_withheld_total{reason="before_coverage"}`, rb:1765-1767).

### Live bar book (CONFIRMED-CODE, rb)
* 14 lanes (rb:60). One `live_bars` frame per drain with changed bars, `finals`, `complete_to`, `epoch`, `bar_seq`.
* Heartbeat every 1 s **only when viewing AND `complete_to` is known** (rb:1731-1735). With `complete_to` unproven, a viewed quiet room sends nothing.
* Late fill into a closed, non-final bucket: taint, reload from CH once final, sent in place (`finals` or `bar_patch`). Into a sealed final bucket: `bar_reset` (rb:1379-1431).
* Revisions (repairs, live loss, retraction, mailbox drop) go through `revise_as` (rb:866-908): hold the open bucket, taint, reset (covered => `patch_follows`).
* Finalization: an untainted fold bar is sealed FINAL from the fold itself once `complete_to` passes it, with no ClickHouse check (`finalize_lane` rb:1918-). There is no runtime comparison of room-final bars against stored bars (the J4 `st_indexer_candle_fold_*` gauges compare CH rungs to raw trades, not rooms).
* Resets coalesced to one per 2 s (rb:725). Reload at most 1 per s, one in flight, at most 900 buckets and 3,600 s of 1 s rows; wider = `bar_reset reload_too_wide` (rb:1013-1045).

### Bridge (F-199, CONFIRMED-CODE rb:260-292)
* `BRIDGE_TOLERANCE_REL = 1e-3`. A priced bar whose open is more than 0.1 % from the previous close is opened AT the previous close and widened, unless the in-memory handoff ledger shows a main-pool handoff.
* First bar of any HTTP response is never bridged (rb:296-300), so the same bucket can differ between a full window and a tail read, and between HTTP and the room. The handoff ledger is process memory: after a restart a real handoff can be bridged over. USD bars bridge on the same rule, where SOL/USD drift between trades also moves the open (INFERRED: more USD bridging than SOL).

## 4. Propagation

### Indexer to Redis (CONFIRMED-CODE)
* Room actor drain -> in-process broadcast + single egress mpsc cap 8,192 (rooms:4433). Egress full: `rt_events_dropped_total{hop="produced",reason="egress_full"}` and `redeliver_dropped` (rooms:4994-4999), which re-queues lost `bar_reset` / `bar_patch` as a reset (rooms:4217-4234).
* `room_bridge` PUBLISHes `<mint>|msgpack` to Redis pub/sub `room:events` in batches of 256 (rbr:47, :217). On `lock_vacant` or publish error the batch is DROPPED (rbr:238-281); only control frames (`resync::note_undelivered`) and pool frames + `BarPatch` (`pool_rooms::hand_back_undelivered` pool_rooms.rs:42-100) are handed back. **A mint room `live_bars` (with `finals`) or `bar_reset` lost here is not redelivered.**
* `pulse:events` (cards, terminal_trade, etc.) goes through `fanout/redis_bridge.rs` from a tokio broadcast receiver: Lagged = events skipped, `rt_events_dropped_total{hop="published",event_type="other",reason="lagged"}`, then a resync is owed (redis_bridge.rs:744-757). WS-012 mechanism unchanged. Room frames do not use this path.

### Redis to ws-server to browser (CONFIRMED-CODE)
* `room_events_loop` wsrb:1379: pub/sub, reconnect with backoff 1..30 s; **pub/sub has no replay**, a reconnect loses what was published meanwhile. Gaps counted by `ws_room_seq_gap_total` (room `seq` only; `live_bars` / `bar_reset` use `bar_seq`, outside the room seq).
* Per session (mgr:5976-6150): `live_bars`, `bar_reset`, `bar_patch` share a keep-latest slot `"{mint}|bars"` (mgr:1207-1209). Under backpressure a newer frame SUPERSEDES a parked one; the browser must notice the `bar_seq` skip and reload (fe#7162). Trades/stats/cohorts/legacy bar are FIFO ordered streams; overflow owes a per-mint refresh.
* Hidden tab (`WS_VISIBILITY_PROTOCOL=1`): Latest and Ordered frames are NOT sent and not parked (mgr:4209-4224, `ws_hidden_suppressed_total{kind}`). On visible again, one resync if anything was suppressed (mgr:5709-5728).
* Slow session queue full: kicked (`ws_forced_disconnects_total{reason}`).

### Reconnect and resume
* `Resume {last_epoch,last_seq}` is accepted and IGNORED (mgr:563-569, 5736-5737, TRE-4694). There is no room resume from seq. A reconnect = re-subscribe + client refetch. (The `/pulse` socket has its own ring resume; user facts have `last_useq`.)

### Indexer restart / deploy
* Lost: ring (process OnceLock), interest set, every room (new epoch), viewer keys, handoff ledger, memory tail, coverage cache, `complete_to` proof until re-proved.
* WS-011 fix in code: indexer announces its process epoch every 5 s on the global route of `room:events`, only after its `room:interest` subscriber attached (resync.rs:1079, room_interest.rs:225); ws pods re-register held rooms (st-ws/src/room_reregister.rs, debounce 1 s, batch 256 per 250 ms, retries x5). MEASURED working on the 10-19 10:19Z roll: re-register 22 s after Ready.
* After restart the FE gets a new `epoch` and a global force-refresh: every viewer refetches its window (HTTP), every room re-seeds (CH), ring is cold (boot hydration 180 s budget on the background lane).

## 5. Read amplification (CONFIRMED-CODE unless noted)
| Source | Rate | Shared across viewers? |
|---|---|---|
| FE live poll via WS resync lane | every 2 s per open chart at 1S (rsy:5-10 doc; FE cadence owned by lane C) | No. Each poll = ring partial hit + CH tail read; the coalescer joins only identical in-flight SQL, and windows move every second |
| Room seed | 1 s then 10 s until `complete_to >= hi`, whole S1 part each time | Yes, per room |
| Room reload | at most 1/s per room | per room |
| USD companion | per FE history read; no ring, no coalescer | No |
| `/open` | one full window per open, no ring | No |
| Mini | per position card refresh, MV only | coalescer only |
| Boot hydration | once per boot, background lane | n/a |
| Global force-refresh (WS-012 lag, deploys) | every browser at once | No |

## 6. Issues (see the final report for the ranked list)

B1 silent empty window on raw shed / failed probe; B2 heartbeat stops while `complete_to` unproven; B3 room-final bars never checked against stored bars; B4 room frames dropped at the Redis bridge not redelivered (live_bars/finals/bar_reset); B5 keep-latest `bars` slot can supersede a `bar_reset`/`finals` (relies on FE bar_seq gap logic); B6 seed re-reads whole S1 part (H5); B7 600 s interest TTL keeps closed tabs' rooms "viewed"; B8 bridge differs by window start and after restart (F-199); B9 USD uncached + no live tail; B10 unfenced 1m backfill and operator repair binaries; B11 restart gap (~20-30 s room silence, full refetch storm); B12 WS-012 lag forces global refresh; B13 `/open` 500s the whole bundle on a candle error; B14 no room resume.

## 7. Metrics (name | labels | where defined)
See final report section 3 (copied from st-common/src/metrics.rs, metrics_realtime.rs, metrics_rev5.rs, ch_metrics.rs, st-indexer/src/daemon_metrics.rs at 97913ebbf).
