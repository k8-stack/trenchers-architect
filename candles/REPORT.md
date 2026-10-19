# Candle investigation 2026-10-19: correctness, missing data, latency, read cost

**Status:** INVESTIGATION ONLY. Nothing built, nothing changed in production or code. Every fix below needs Anand's go.
**Code read:** backend `solana-terminal` `97913ebbf` (all prod pods), frontend `trenchers_fe` `eb0431013` (Vercel prod).
**Evidence:** `candles/evidence/` (lanes A to E2, plus `F-followup.txt` for the orchestrator's own checks). Every claim has a label:
- **MEASURED:** prod data with its query in the evidence file.
- **CODE:** read in code at the commits above, with file:line in the lane notes.
- **INFERRED:** follows from measured facts or code, not checked directly.
- **ESTIMATE:** arithmetic on measured rates.
- **UNKNOWN:** not settled; the settling read is named.

Lane files: A `A-write-path.md` (ingest to stored candles), B `B-read-live-path.md` (HTTP, ring, rooms, Redis, WS), C `C-frontend.md`, D `D-correctness.md` (recompute from trades), E1 `E1-ch-workload.md` (ClickHouse cost and health), E2 `E2-metrics.md` (latency, delivery, telemetry, alerts).

---

## 1. Executive summary

**Live candles written today are correct.** A recompute from raw trades matches the stored candles bucket for bucket on 10-11 to 10-15, 10-17 and 10-19 (MEASURED, D). Ordering, dedup, block time (F-176 fixed) and trade-time USD rates are clean on new data (MEASURED, D).

The real problems, ranked:

| # | Problem | Why it matters | Label |
|---|---|---|---|
| 1 | **10-10 lost all candles for 1,429 mints (28 % of that day's trades).** A repair deleted them, the re-insert failed 5 times on the memory limit, and the queue marked them `failed`. Nothing restores them. The repair design can do this again on any day. | Charts show nothing for those mints on 10-10, in 1s, 1m and USD | MEASURED + CODE |
| 2 | **The `complete_to` watermark regressed from 3-6 s to 40-48 s on 2026-10-08 ~10:30Z.** Commit `aa8b3df36` (`CH_CONFIRMED_GATE_ALL=1`) made the candle watermark wait on every table's write buffer (holder state, transfers, creates...), not only trades. | Bars stay provisional for ~40 s, seeds re-read ~26-40 times, the FE re-settles 40 s of chart, and freezes of 6-19 min follow deploys and stalls | MEASURED (timing) + CODE (mechanism) |
| 3 | **Some inserts reach `trades` but not the candle views.** 10,626 trades on 10-16 (the ClickHouse OOM day) have no candles; the USD view lost a different set. | Silent missing or short bars; never repaired | MEASURED; cause INFERRED |
| 4 | **USD bars go unpriced after an ingest stall.** 14,042 trades on 10-18 were written with `sol_usd = 0` during the catch-up after the 17:12Z stall; 4,961 USD 1s buckets have trades but no price. | USD chart (the default view) has holes where SOL has bars | MEASURED + CODE |
| 5 | **The FE still draws some USD bars as SOL x one pinned rate.** Bars without a stored USD leg (all history before 10-04, late pages, live-formed buckets) use one series rate. | Violates the trade-time USD rule; error equals SOL's move since the bar | CODE |
| 6 | **The browser sends far more USD reads than it needs.** H6 (memo needs a moving `to`), plus USD sent in SOL mode, a 28-day USD floor probe, uncached count pages, and USD on every catch-up read. A covered 1S cache hit also blocks the chart up to 1.5 s waiting for USD. | Slower opens and toggles; ~2x read cost | CODE; volume MEASURED |
| 7 | **Chart reads are now a small part of candle-table cost.** On 10-18 candle tables read 12.57 TB: ATH lanes 10.95 TB (issue 7), chart reads 1.44 TB. | Chart cost fixes are worth ~1 TB/day, not 10 | MEASURED |
| 8 | **Observability cannot see candle failures.** No alert on `complete_to`, no bar canary, no live-vs-stored check, no FE chart telemetry since September, and five alerts fire 100 % of the time. | Problems 1, 3 and 4 were found by hand | MEASURED |

The live delivery path is healthy: publish to ws-server p50 7 ms, zero room-bar drops in 48 h, 0.0025 % canary misses (MEASURED, E2 and F-followup). The HTTP candle API is fast: p50 27 ms, p99 233 ms (MEASURED, E2).

**What to do first:** restore 10-10 and make repairs unable to delete without re-inserting (1); scope `complete_to` to the trades frontier (2); then the data repairs for 3 and 4 and the FE USD fixes (5, 6). Details in §6.

---

## 2. Architecture map (trade to rendered candle)

All CODE unless marked. Paths are in the lane notes.

### 2.1 Write path (lane A)
1. **Ingest:** Helius LaserStream gRPC at PROCESSED. A router splits the stream into ingest lanes; each lane emits a `LaneMark` per BlockMeta.
2. **Block time:** the Clock sysvar per slot is recorded before any lane sees that slot's transactions (`trade_block_time.rs`). F-176 is fixed (MEASURED: 0 early rows in 16,627 slots).
3. **Decode:** per-venue parsers fill pre/post pool price, reserves and decimals. The PumpSwap virtual-reserve check (F-196) is in.
4. **Store rule:** dust, side pools and quarantine are excluded.
5. **Channel:** one bounded mpsc (100 k). A full channel drops the row, counts it and hands it to the gap healer.
6. **Confirmation gate:** every row kind with a slot waits for CONFIRMED (cap 30 s). Abandoned-slot rows are dropped; bypassed slots are held until finality (up to 60 s). Prod `ST_SLOT_STATUS=1`, `CH_CONFIRMED_GATE_ALL=1`.
7. **Key door:** a 15-minute recent-key window plus fork pins; live vs old-partition routing.
8. **Trade flush:** 5,000 rows or 5 s, with a dedup token.
9. **Fold proof:** probes before and after each INSERT; if the views did not fold, the same token is re-driven for up to 120 s, then the cells are queued to `candle_repair_queue` as `fold_unproven`.
10. **`pulse.trades`:** ReplacingMergeTree(block_time), ORDER BY (slot, signature, event_index), daily partitions.
11. **Views:** `candles_1s_mv`, `candles_usd_1s_mv` (from 2026-10-06), `candles_q_1s_mv` read the trades insert. `candles_1m_mv` cascades from the `candles_1s` insert. OHLC is `argMinIf(pre price, ord)` / `argMaxIf(post price, ord)` with `ord = (slot*2^30 + tx_index, event_index)`; high/low include both prices. Unpriceable rows are dropped whole.
12. **Frontier:** `committed_through` (C) moves at each durable trade flush, clamped by the gate floor and by every non-trade table's unflushed floor (`UnflushedFloors`).
13. **`complete_to`** = proven time of C minus 1 s, monotonic (`terminal/complete_to.rs`).
14. **Corrections:** repair lanes commit, then `candle_revision` sends `bar_reset` to rooms. Repairs are a lightweight DELETE, then a separate re-insert.
15. **Writer:** only st-indexerd inserts into trades and candle tables (MEASURED); 1 replica, RollingUpdate.

### 2.2 History read path (lane B)
1. `GET /terminal/{mint}/candles?res&from&to&unit` goes to `handle_candles` (http_server.rs:1298). It marks interest unless `warm=1`.
2. `complete_to` is sampled before any read. The window is half-open `[from, to)`; `from` is aligned down; at most 2,000 bars and 32 days.
3. **SOL:** `serve_candles_via_ring`, then the MV or raw arms. The ring settles a bucket when it is older than max(90 s, now - complete_to); the F3 history-write fence invalidates per mint. A coalescer joins identical in-flight reads.
4. **USD:** `serve_usd_candles` goes to ClickHouse directly: no ring, no coalescer, no live tail.
5. `finish_served_candles` merges the memory and room tails after `complete_to`, applies the bridge (F-199) and guard, and sets `provisional`.
6. The response carries `complete_to`, room `epoch` and `bar_seq`. Any error is HTTP 500.
7. Also: `/terminal/{mint}/open` (window read without the ring; 500 for the whole bundle on a candle error) and `/candles/mini` (MV only).

### 2.3 Live path (lanes B, C)
1. **Room:** created by `/open` or `activate_for_viewer`; cap 2,000 plus headroom; LRU eviction (~46 per minute, MEASURED).
2. **Seed:** `room_seed::plan` reads `[split, hi)` whole, then re-polls every 1 s and later every 10 s until `complete_to >= hi`. The live fold starts at creation + 5 s, so the seed and fold do not leave a gap by design.
3. **Fold:** `LiveBarBook::fold` folds each trade at PROCESSED in arrival order, in SOL only. It emits `bar_reset`, `bar_patch` and `live_bars{bars, finals, complete_to, epoch, bar_seq}`. A viewed room heartbeats every 1 s, but only when `complete_to` is known.
4. **Redis:** `room_bridge` PUBLISHes msgpack to pub/sub `room:events` (no replay).
5. **ws-server:** per session, `live_bars`/`bar_reset`/`bar_patch` share one keep-latest slot; hidden tabs get nothing and one resync on return; a full queue kicks the session.
6. **Reconnect:** the `Resume` message is ignored. Recovery is a re-subscribe plus the FE seq proof: ok means no read, a gap or a new epoch means a reset read, and no frame within 5 s means a read from screen start.
7. **Indexer restart:** ring, rooms, interest, viewer keys and the `complete_to` proof are lost. The epoch announce makes ws pods re-register rooms (~22 s after Ready, MEASURED 10-19), then clients refetch.

### 2.4 Frontend (lane C)
1. **Open 1S:** `/open` (skipped if cached), instant preview (always USD market cap), `resolveSymbol`, `getBars` for the canonical 1,500-bucket window, a wait of up to 700 ms for the `/open` seed, then SOL + USD.
2. **Concurrent reads:** a floor probe (res=60 from 0, SOL + USD, 5 min memo) and a count top-up when fewer than 300 bars (SOL + USD per page).
3. **Drawing:** bars use trade-time USD legs when present, else SOL x one pinned series rate (seed rate 150 if no rate after 500 ms).
4. **subscribeBars:** a catch-up read every 1 s until it meets the buffered room bars; then server mode with settle reads at 0 s and every 20 s until the bar is 95 s old.
5. **Steady state:** `live_bars` go to `onTick`; a changed older bucket triggers a reset read and a full `resetData` (at most 12 a minute).
6. **Cache:** `pulse-candles.ts` keyed (mint, res); `usdAskedFor` memo; up to 400 bars persisted to localStorage for 90 s.

---

## 3. Issue register

Severity: **Critical** = stored data wrong or missing with no self-heal; **High** = users see wrong, missing or stale bars regularly; **Medium** = bounded or rare user impact, or large cost; **Low** = cost or hygiene only.
Confidence: **Confirmed** (measured or read in code end to end), **Strongly suspected**, **Unverified**.

### 3.1 Data correctness and loss

| ID | Problem | Root cause | Evidence | User impact | Correctness risk | Perf impact | Frequency | Severity | Confidence | Proposed fix | Validation |
|---|---|---|---|---|---|---|---|---|---|---|---|
| K1 | 10-10 has no candles for 1,429 mints | `candle_repair` does a lightweight DELETE, then a separate re-insert. The re-insert hit the 3.73 GiB query memory limit (code 241) 5 times; `MAX_ATTEMPTS=5` sets `failed`. Nothing retries a failed row, and the DELETE has already run. | D-correctness.md D1; F-followup.txt (1,429 failed, 1,429 without candles; failed days 09-22..09-30 kept their candles, 0 missing) | Empty chart for those mints on 10-10 at every resolution and unit | Missing (5.26 M of 18.54 M trades) | none | One day so far; any repair failure after the DELETE repeats it | Critical | Confirmed | (a) Data: re-run the 1,429 repairs in smaller batches (prod write, needs go). (b) Code: insert the new rows before removing old ones (version column or build-then-swap per mint-day), so a failed insert leaves the old candles. (c) Alert on `failed` > 0. | D1 regression SQL returns 0 `without_candles`; a fault-injection test that fails the re-insert leaves the old rows |
| K2 | Inserts land in `trades` but not in candle views | During the 10-16 ClickHouse OOM, view pushes failed; the retried block was deduplicated in `trades` (INFERRED). The fold proof should re-drive or queue `fold_unproven`; these cells were not repaired. | D2: 10,626 trades in 4 minutes (17:56, 17:57, 19:03, 20:00); inserts at 20:00:32.104 and .444 have no candles; USD lost a different set (1,124 buckets missing, 6,011 count mismatches) | Missing or short bars | Missing | none | Bursts on ClickHouse OOM days | High | Confirmed (data); cause Strongly suspected | Find why the fold proof missed it (writer logs and `query_log` for those inserts); repair the four minutes; make a view failure fail the INSERT (`materialized_views_ignore_errors=0` check) | D-reg-trades-vs-candles-1m.sql gives 0 short minutes for 10-16; an OOM injection test on ft-1 |
| K3 | USD bars unpriced after an ingest stall | Rows written during the catch-up after the 10-18 17:12Z stall have `sol_usd = 0`; the USD view needs `rate > 0` (`eligible_u`) | D5: 14,042 trades, 4,961 USD 1s buckets with trades and no price | Holes in the default USD chart where SOL has bars | Missing | none | Every catch-up after a stall (INFERRED) | High | Confirmed | Do not write a trade until its trade-time rate is known (hold, or look up `quote_price_log` by block time); re-price and re-fold the 10-18 rows | D5 query returns no rows; USD-vs-SOL bucket parity per day = 0 |
| K4 | FE draws bars without a USD leg as SOL x one pinned rate | Bars with no stored USD (before 10-04, late pages, live-formed buckets, legless room bars) use the series pin rate (`pulse-candles.ts:461-473`, datafeed :3250-3281); the room folds only SOL | C-frontend.md C7; A-write-path.md A11 | Old USD history and the live edge are off by SOL's move since the bar (F-198 residual) | Wrong | none | Every USD chart wider than the USD history, and every live bar | High | Confirmed | Fold USD in the room (per-trade `sol_usd`) and send it on `live_bars`/`bar_patch`; for history before USD coverage, serve per-bucket `sol_usd` or mark it SOL-only | Unit test: no bar drawn in USD mode without a trade-time rate; prod sample of USD 1D vs `?unit=usd` |
| K5 | No USD candles before 2026-10-04 | The USD view folds from 10-06; the owner backfill never ran (`candles_q_days` = 0 rows) | A-write-path.md A5 | Feeds K4: older USD history is synthesized | Missing (USD) | none | All history before 10-04 | Medium | Confirmed | Run the USD backfill for the retained window, or set a product rule for pre-coverage history | `candles_usd_1m` coverage starts at the first trade of each mint |
| K6 | A trade re-inserted later is counted twice | `trades` is ReplacingMergeTree (merges the copy away), but the views sum both inserts. Fork re-inclusion (same signature at two slots) also folds twice unless the 15-minute key door catches it. | D3 (2 trades in 7 days now; 48-79 k extra trades per event in September); A7 (2,519 such repairs done) | Inflated volume and counts; possibly wrong wicks | Wrong | none | Rare now, larger after heals and restarts | Medium | Confirmed | Make the restart heal and gap heal skip keys already stored (key probe), and queue a repair when a duplicate is found; long term see L-1 | Restart-heal test inserts a known key twice; daily count parity trades FINAL vs candles = 0 |
| K7 | Views never un-fold | A phantom deleted later, a side-pool flag set after folding (D4: +250 to +4,318 trades per 12 h on 10-03..10-09, none since 10-10), or a re-dated row stays in the candles until a repair runs | A8, D4 | Wrong bars until repaired | Wrong | none | Depends on repair lanes | Medium | Confirmed (design) | Every late flag change or delete must queue a repair for its (mint, day); long term L-1 | Parity SQL per day |
| K8 | 3,228 failed repairs outside 10-10 keep wrong candles | `phantom_finalized` 2,866, `fork_reinclusion` 234, formula 128 at 5 attempts | A4; F-followup.txt (09-22..09-30 failed rows still have candles, so they show the pre-repair values) | Wrong bars on those mint-days | Wrong | none | 1,799 rows on 09-22..09-30 | Medium | Confirmed | Re-drive after the K1 fix; alert on failed | Recompute a sample of failed (mint, day) vs trades |
| K9 | Decimals fallback still applied | Views use width 6 or 9 by venue when `token_decimals = 0` | A10: 0.86 % of in-scope rows (raydium_launchpad, stonkfun, bonk) | Wrong price and volume if the real width differs | Wrong | none | 0.86 % of rows | Medium | Confirmed (use); harm Unverified | Resolve decimals from the mint account before write; check the venues' real widths | Count `venue_model` rows; compare to on-chain decimals for a sample |
| K10 | 1s and 1m disagree before 09-29 | 1m was rebuilt with the current formula, 1s was not | D6: open/close differ in 55-62 % of minutes on 09-20/09-25 | Values change when switching 1s and 1m on old days | Wrong (old data) | none | Ages out with the 1s TTL ~10-29 | Low | Confirmed | Let it age out | D6 parity = 0 after 10-29 |
| K11 | Open/close order inside a slot uses a hash for old rows | Rows before 08-25 or with unknown `tx_index` | A9, D check 2 (0 such rows in live scope today) | Wrong open/close on old multi-trade slots | Wrong (old data) | none | Old data only | Low | Confirmed | None needed for new data | — |

### 3.2 Freshness and live/history sync

| ID | Problem | Root cause | Evidence | User impact | Correctness risk | Perf impact | Frequency | Severity | Confidence | Proposed fix | Validation |
|---|---|---|---|---|---|---|---|---|---|---|---|
| F1 | `complete_to` lags 40-48 s (was 3-6 s) | Since `aa8b3df36` (shipped in `d40111e62`, 10-08 ~10:30Z), `committed_through` is clamped by every non-trade table's unflushed floor. Holder state is written every few seconds with ~60 s old slots and flushes durably every 30 s (A1). The gate's awaiting-finality set adds smaller holds (A2). | F-followup.txt: hourly p50 2-6 s on `f123c8b45` until 10-08 10:00Z, 33 s at 11Z, 45-48 s after; E2: p50 41 s, p99 536 s now | Bars provisional ~40 s; FE re-settles and re-reads 40 s of chart; slower first seed coverage | Stale (not wrong) | Drives seed re-reads (F3) and FE settle reads | Constant since 10-08 | High | Confirmed (timing) / Strongly suspected (holder_state as the dominant floor) | Give candles their own frontier: the trades table's committed floor plus the gate floor for trades only. Keep the all-table frontier for consumers that need it. | Lag p50 back to <= 7 s; `st_indexer_room_seed_reads_total` per window drops; ft-1 run first |
| F2 | `complete_to` freezes for 6-19 min | Boot holds (`BOOT_HOLD_MAX_SECS=600`) after deploys; upstream stalls; one freeze with healthy ingest (10-19 11:07-11:19Z, climbing 60 s a minute) | E2 §4: 6 freezes in 48 h, peaks 320-1,159 s | Whole terminal shows provisional bars; rooms stop heartbeating while unproven (B2: ~3 min in 48 h) | Stale | Seeds poll at 10 s throughout | ~3 per day | High | Confirmed (events); 10-19 11:07 cause Unverified | Fix F1 first; then shorten the boot proof; investigate 11:07 with indexer logs | Lag max < 60 s outside deploys; alert added (O1) |
| F3 | Room seeds re-read the same window 26-232 times (H5) | Seed reads `[split, hi)` whole every 1 s then 10 s until `complete_to >= hi`; with F1 that is ~40 s of polling | E1 A4 (median 26, p90 51, max 232 per window; longest poll 30,988 s on 10-19); B6; 124 K seed reads/day | ClickHouse load | none | S2 0.58 TB/day, 89 % of it repeated seed windows | Constant | Medium | Confirmed | After F1, re-read only the unsettled tail; cap the poll; stop when the room is unviewed | Seed reads per window p50 <= 3 |
| F4 | Ingest stall 10-18 17:12-17:20Z | Helius stream silent, 13 resubscribes (E2); zero trade inserts for 9 min (E1) | E1 insert gaps; E2 alerts `HeliusStreamSilent`, `ClickHouseWriterStalled`, `WsColdOpenSlow` until 18:24 | Charts frozen ~9 min, then a catch-up burst (7,170 candle reads a minute) and K3 | Stale, then K3 | Burst on ClickHouse | 1 in 48 h | Medium | Confirmed (event); upstream cause Unverified | Upstream failover (see `laserstream-region-failover.md`); the catch-up must carry trade-time rates (K3) | Stall drill on ft-1 shows USD bars priced after catch-up |
| F5 | Provisional bars are not re-settled after a hidden or parked tab returns | The settle lane stops while hidden; `onVisible` calls `resync()`, which does nothing in server mode | C L1 | A missing late fill stays on screen | Stale or wrong | none | Every tab hidden in the first 95 s of a bar | Medium | Confirmed | One settle read on visible | Hide within 2 s, return after 120 s: expect 1 settle read |
| F6 | A late network answer can overwrite a newer `bar_patch` in the FE cache | No request-time guard on merge | C L2 | Rebuild paints pre-patch values | Wrong (brief) or flicker | none | Unverified | Medium | Strongly suspected | Stamp patches with `bar_seq`; reject cache merges older than the newest patch | Throttled-network test: patch during a read, then toggle |
| F7 | Reconnect recovery only in server mode | `awaitSeqProof` runs only in server mode | C L3 | Fold-mode outage buckets stay missing | Missing | none | Fold mode only (prod share UNKNOWN) | Medium | Confirmed | Probe in every mode | 3 min offline in fold preview |
| F8 | Live bar can differ from stored bar | Room folds at PROCESSED in arrival order; the bridge rewrites opens with a gap over 0.1 % (F-199, first bar of a response never bridged); room bars are sealed final with no check against ClickHouse | A11, B3, B8; E2: bridged opens api 495 k, room 304 k per day | Opens and wicks change between reloads | Wrong (small) | none | Hundreds of thousands of bridged opens a day | Medium | Confirmed (mechanism); visible size Unverified | Sampler comparing sealed room bars to `candles_1s` (O3); decide bridge rule from its numbers | Sampler mismatch rate |
| F9 | Hidden-tab suppression gives a hole, then a full swap | Server sends hidden tabs nothing; FE probes from screen start on return | B (manager.rs:4209), C L5 | Hole plus flash on return | Missing (brief) | One wide read per return | Depends on `VITE_WS_VISIBILITY` in prod (UNKNOWN) | Low | Confirmed | Re-enter catch-up from the last bar on visible | Hide 60 s with the flag on |
| F10 | Deploy gap: ~20-30 s with no rooms, then every client refetches | Rooms, ring and proof live in one process; re-register after Ready | B11, measured 10-19 10:16-10:19Z | Frozen live chart, then a reload burst | Stale | Burst on cold ring | Every indexer deploy | Low | Confirmed | Accept for now; long term a standby or a shared ring | Deploy drill timing |
| F11 | Some chart loads fail with code 396 | 1S USD scroll-back windows of 2,408-13,536 s and `chart_1m` over 240,000 s exceed the 2,000-row result cap | E1 (11 on 10-18 09:55Z, 9 on 10-18 00:35Z) | Failed scroll-back | Missing | none | Tens a day | Low | Confirmed | FE pages windows to <= 2,000 buckets per call (the backend clamps bars but the result cap counts rows) | 0 code 396 per day |
| F12 | `/open` returns 500 for the whole bundle on any candle error | http_server.rs `terminal open: candle window failed` | B13 | Terminal open fails | none | none | UNKNOWN (log grep) | Low | Confirmed | Return the bundle with candles marked failed | log count |

### 3.3 Latency and read cost

| ID | Problem | Root cause | Evidence | User impact | Perf impact | Frequency | Severity | Confidence | Proposed fix | Validation |
|---|---|---|---|---|---|---|---|---|---|---|
| P1 | Every 1S cache hit re-asks the full USD window and blocks up to 1.5 s (H6) | `usdAskedFor` matches only `e.to >= to` (pc:740); covered hit awaits USD (pc:3085) | C C1; S1 0.35 TB on 10-18 (1.48 on 10-16) | Slow warmed opens, toggles, interval switch-backs | ~1 extra USD read per hit | Every hit | Medium | Confirmed | Ask USD only for settled buckets that lack legs; never block when legs are present | usd/sol request ratio <= 1 |
| P2 | USD is fetched in SOL mode | No call passes the display unit (pc:2146, :3085, :2533, :874; cp:391) | C C2 | SOL users wait on USD | All USD reads for SOL users | Every SOL-mode open | Medium | Confirmed | Pass currency down | SOL-mode session sends 0 `unit=usd` |
| P3 | Three more USD reads per 1S open | Floor probe res=60 from=0 (hf:387); count top-up pages SOL + USD, uncached (cp:388-414); catch-up read is a non-lane fetch (pc:3201) and repeats every 1 s for 15 s on empty rooms | C C3, C4, C5 | Slower open; 35+ requests in 30 s on a new token | 3-15 extra reads per open | Every open | Medium | Confirmed | SOL-only probe; cache pages into the segment; no companion on catch-up and stop on a quiet room | Requests per open in a HAR: <= 4 |
| P4 | USD route has no ring, coalescer or live tail | `serve_usd_candles` goes straight to ClickHouse | B9; E1 A5: 23 % of S1 calls repeat a (mint, window) in the same second | none directly | S1 0.35 TB/day | Constant | Low | Confirmed | Phase 1 of issue 8 (USD in the ring, keyed by unit; serve only buckets >= coverage start) | ring source share for usd |
| P5 | Ring and coalescer do little | Ring 35 % hit (136 entries, 5.4 MB of 64 MB); coalescer 65 joins of 163.5 k flights | E2 §2 | none | Small | Constant | Low | Confirmed | Re-measure after F1 (a 90 s settle floor caps hits) | hit rate by resolution |
| P6 | Board warm re-asks USD each republish | No cached skip; USD URL has no `warm=1` | C W1 | none | Largest USD source (INFERRED) | Board open | Medium | Confirmed (rate INFERRED) | No companion on warm; label `warm` on USD | usd requests by caller (O4) |
| P7 | 1m charts at 1H and up read empty partitions | SOL 1H uses a 32-day window from now; USD 1H/15m start at the fixed 10-06 floor | E1 A3 (979 K rows, 136 parts for 26 rows) | none | ~0.3 TB/day (ESTIMATE) | Constant | Low | Confirmed | Clamp `from` to the mint's first bar | rows per call |
| P8 | Whole chart re-renders on every trade frame | `price_usd` per animation frame into a non-memo 2,623-line chart and 9 controllers | C P1 | Main-thread contention on busy tokens | up to 60 renders/s | Busy tokens | Medium | Strongly suspected (INFERRED) | Price via ref or store; memo the chart | React Profiler before/after |
| P9 | Correcting any closed bar triggers a full `resetData` | datafeed :7373 (max 12/min) | C P2; E2 resets: revision 8.4 k/day, retraction 1.3 k/day (F-followup) | Flash; each rebuild re-triggers P1 and P3 | Re-reads | Thousands a day | Medium | Confirmed | Apply corrections with `update` for the touched bars | swaps per session |
| P10 | ATH lanes dominate candle-table bytes | Data-quality lane rescans each mint's lifetime every minute (5.5 TB); clean-peak reads 5.45 TB | E1 A1, A2 | Contention: `chart_1m` p99 CPU wait 0.5 s (INFERRED) | 10.95 TB/day | Constant | Medium | Confirmed | Belongs to issue 7 (TRE-7079); cross-reference only | — |
| P11 | Repairs still run lightweight DELETEs (F-167) | 16 per table per day | A3, E1 A6 (10.6 K MutatePart a day on `candles_1m`) | none | Part churn, ~17 GB/day rewritten | Daily | Low | Confirmed | Same fix as K1(b) | MutatePart count |

### 3.4 Smaller items (Low, Confirmed unless marked)
- C6: the instant preview always draws USD market cap, so SOL users switching tokens see a value jump.
- C8: seed rate 150 when no SOL/USD rate is known after 500 ms; rare first paint about 25 % off.
- L4: hidden tabs still call `onTick` per frame (CPU, battery).
- L6: a swap or global refresh drops every resolution of the mint from the FE cache.
- L10: fold-mode resync has no in-flight guard (Strongly suspected).
- B7: the 600 s interest TTL keeps closed tabs' rooms viewed (seeds and heartbeats continue).
- B14: no room resume after a reconnect; every reconnect costs a full refetch.
- WS-012: the `pulse:events` receiver lags at deploys (381 k drops at 10-19 10:00Z), then a global force-refresh. Room frames are unaffected (0 room-bar drops, MEASURED).
- F-185: the 20260825 `candles_1s` partition outlives its TTL.
- `ingest_breaks` is a stale ledger: 141,760 `slot_missing_rows` still `open` (newest 09-29); the 10-19 `restart_gap` is `open` though healed.
- `wt_api` lacks SELECT on `pulse.candles_1m` (60 ACCESS_DENIED, last 10-19 01:50Z).
- `complete_to.rs` `ANCHOR_CAP = 8_192` slots is ~30 min at the measured 4.6 slots/s, not the 55 min its comment says (INFERRED).

### 3.5 Checked and clean (MEASURED or CODE)
- Recompute 1s SOL and USD vs stored on 10-17 and 10-19: 0 mismatches in 35,409 buckets.
- `candles_1m` vs 1s rolled up, all mints, six whole days from 09-29: 0 mismatches.
- Raw trades vs `candles_1m` per minute: exact on 10-11..10-15, 10-17, 10-19.
- No unknown `tx_index` and no order collisions in 810,195 live rows; unmerged duplicates 1 in 10.1 M.
- Trade `sol_usd` vs `quote_price_log`: p99 deviation 0.33 %, no zeros in the sample (the 10-18 zeros are K3).
- F-176 fixed (0 early slots). F-196 signature: 0 hits in 476 k PumpSwap rows; 0 dips over 50 % in 1.32 M bars.
- Ring fence covers live flush, old-partition lane, candle repair and the write-log replay. Phantom repair queues candle repairs before and after.
- FE: stale token-switch callbacks dropped, old-mint history gated, duplicate frames ignored, caches bounded.
- Delivery: 0 room-bar drops at every hop in 48 h; ws seq gaps 0; Redis subscriber reconnects 0.

---

## 4. Root-cause analysis

### 4.1 Missing data
Three mechanisms remove candles that trades support. All three are silent, and none is caught by an alert.
1. **Repair deletes, re-insert fails (K1).** The repair is two statements. When the second fails, the first has already removed the candles. The queue stops at 5 attempts. 10-10 is the one day where this happened (09-22..09-30 failed rows kept their candles, so their failures came before the DELETE). The trigger was the per-query memory limit on a large batch.
2. **View push fails, trades insert survives (K2).** On 10-16, ClickHouse ran out of memory. Trades rows exist; candle rows for the same inserts do not. A retried INSERT with the same dedup token is skipped by `trades` and does not run the views again (INFERRED). The fold proof did not repair these cells; why is the open question (logs for those four minutes).
3. **No trade-time rate during catch-up (K3).** The USD view excludes rows with `sol_usd = 0`. After the 10-18 stall, the catch-up wrote 14,042 such rows. SOL bars exist; USD bars, the default view, are empty.

Also: USD history before 10-04 does not exist (K5), and 1s/1m disagree before 09-29 (K10, old data).

### 4.2 Wrong values
- **Synthetic USD (K4).** Wherever no USD leg exists the FE multiplies SOL by one rate. That covers all pre-10-04 history and the live edge (rooms fold SOL only). This is the remaining part of F-198.
- **Views only add (K6, K7).** Any later delete, flag change or duplicate insert leaves the candles wrong until a repair runs, and repairs can fail (K1, K8).
- **Live vs stored (F8).** Different fold time (PROCESSED, arrival order) and the bridge produce different opens; nothing measures how often a user sees a bar that later changes.

### 4.3 Staleness and lag
- **One regression explains most of it (F1).** The in-cluster path is fast (ingest p50 0.83 s, live commit p50 3.9 s, publish to ws-server 7 ms). `complete_to` adds ~35 s because, since 10-08, it waits for every table's buffer. Before that deploy it was 3-6 s. Everything keyed to `complete_to` slowed with it: provisional flags, seed polling (F3), the FE settle lane, ring settle.
- **Freezes (F2)** come from deploy boot holds and upstream stalls (F4), plus one unexplained freeze with healthy ingest.
- **Browser tail.** Publish-to-browser p99 is 22-24 s against 23 ms in cluster. Hidden tabs and mobile networks are the INFERRED cause; there is no per-tab data to prove it (O7).

### 4.4 Latency of chart open
- The backend answers fast (p50 27 ms). The FE adds waits: up to 700 ms for the `/open` seed, up to 1.5 s for USD on a cache hit (P1), up to 1.5 s for count pages, 500 ms for a rate. Open time is bound by these waits and by request count (7-10 per cold 1S open, 35+ on a new token), not by ClickHouse (CODE; no off-box measurement exists, O7).

### 4.5 Read amplification
| Source | 10-18 | Cause |
|---|---:|---|
| ATH lanes | 10.95 TB | issue 7 |
| S2 SOL 1s | 0.58 TB | 89 % repeated seed windows (F3, driven by F1) |
| S1 USD 1s | 0.35 TB | P1, P2, P3, P4, P6 |
| `candles_1m` ladders | ~0.5 TB | P7 |
| `chart_trades_exist` probe | 0.20 TB | after empty MV reads |
All MEASURED (E1). Chart traffic itself fell 53 % from 10-16 to 10-18 because user traffic fell (issue 8 §13), not because of a fix.

---

## 5. Performance baseline (MEASURED, 24-48 h to 2026-10-19 16:30Z)

| Stage | p50 | p90 | p99 / tail | Source |
|---|---|---|---|---|
| Helius wire lag | 0.26 ms | 0.47 ms | 35 ms | E2 |
| Block meta delivery | 0.91 s | 1.39 s | 1.55 s | E2 |
| Ingest lag | 0.83 s | 2.0 s | 0.007 % > 2.5 s | E2 |
| block_time to ClickHouse commit (live) | 3.9 s | 8.3 s | 0.02 % > 10 s | E2 |
| Trades insert duration | 528 ms | | 900 ms, max 6.5 s | E1 |
| `complete_to` lag | 41 s | 44 s | 536 s, max 1,159 s | E2 |
| `complete_to` lag before 10-08 10:30Z | 2-6 s (hourly p50) | | | F-followup |
| HTTP candles | 27 ms | 82 ms | 233 ms | E2 |
| S1 USD ClickHouse read | 15 ms | | 76 ms | E1 |
| S2 SOL ClickHouse read | 14 ms | | 95 ms | E1 |
| Publish to ws-server | 7.2 ms | 9.9 ms | 23 ms | E2 |
| Publish to browser (room_bar) | 43 ms | 0.67 s | 22.6 s | E2 |
| Browser render (room_bar) | 19 ms | 81 ms | 239 ms | E2 |
| Subscribe to first bar (client) | 0.25 s | 0.86 s | 2.8 s | E2 |
| Subscribe to first trades (client) | 0.31 s | 3.1 s | 26 s | E2 |

| Volume (24 h) | Value | Source |
|---|---|---|
| HTTP candle requests | 101.6 k (usd 70.8 k, sol 30.8 k; 79 % 1S) | E2 |
| chart_1s ClickHouse reads | 212 k (~2.1 per request) plus 124 k seed reads | E2 |
| Ring hit rate | 35 % | E2 |
| Coalescer joins | 0.04 % | E2 |
| Room resets | revision 8.4 k, retraction 1.3 k, late_trade 87 | F-followup |
| Rooms active / cap | 2,101 / 2,000, 15 viewed; LRU evictions ~46/min | E2 |
| Client sockets | 1,699 opens, 1,976 closes (1006), dead time 5.3 % of open time | E2 |
| Candle-table bytes | 12.57 TB (ATH 10.95, charts 1.44) | E1 |

**Known measurement gaps:** FE chart-open time, FE request count by caller/unit/cache hit, bars a user saw that later changed, live-vs-stored mismatch rate, per-mint freshness, prod values of `VITE_WS_VISIBILITY`, `VITE_RT_TELEMETRY`, `VITE_WS_CANDLES_LANE`.

---

## 6. Remediation roadmap

Order follows the requested priority: correctness and loss, then missing data and sync, then staleness, latency, read cost, rendering, monitoring. Each needs Anand's go; one fix = one PR to dev. Data repairs are production writes and need a separate go.

### 6.1 Immediate (small, provable)
| Step | Fixes | Change | Expected outcome | Risk | Validation |
|---|---|---|---|---|---|
| I1 | K1 data | Re-drive the 1,429 failed 10-10 repairs in small batches under the memory limit | 10-10 candles restored | Prod write; memory | D1 SQL = 0 |
| I2 | K1, K8, P11 code | Repair writes new rows before removing old ones (per mint-day build-then-swap, or a version column read with `argMax`); a failed write leaves the old candles; `failed` raises an alert | No repair can leave a hole | Must keep the F3 fence armed around the swap | Fault-injection test fails the insert: old rows remain |
| I3 | F1 (and F3 as a consequence) | Candle `complete_to` uses the trades table's committed floor plus the gate floor for trades only; other consumers keep the all-table frontier | Lag p50 from 41 s to ~5-7 s (based on the pre-10-08 baseline); seed polls per window fall several times (INFERRED) | Must not pass a trade row still buffered or held by the gate; prove on ft-1 | Lag p50 <= 7 s; seed reads per window p50 <= 5; no new fold-parity alerts |
| I4 | K2, K3 data | Repair 10-16 (4 minutes) and the 10-18 `sol_usd = 0` rows (re-price from `quote_price_log`, re-fold) | Bars restored | Prod write | D2/D5 SQL = 0 |
| I5 | P1, P2, P3 (FE) | `usdAskedFor` asks only for settled buckets without legs and never blocks when legs exist; pass currency; SOL-only floor probe; no USD on catch-up | usd/sol ratio <= 1; fewer waits on open | Must re-ask after a correction drops legs (bar_patch path) | HAR count per open; S1 calls/day |
| I6 | F5, F6 (FE) | One settle read on visible; reject cache merges older than the newest patch | No stale provisional bars after hide; no overwrite | Low | Deterministic tests in §7 |

### 6.2 Medium (architectural, scoped)
| Step | Fixes | Change | Risk | Validation |
|---|---|---|---|---|
| M1 | K3 | Writer holds a trade until its trade-time rate is known, or looks it up by block time; never writes `sol_usd = 0` for a priceable row | Hold adds latency during rate outages | Stall drill on ft-1 |
| M2 | K2 | Find why the fold proof missed 10-16; make view failures fail the INSERT or queue `fold_unproven` every time | Retries under OOM | OOM drill on ft-1; parity SQL |
| M3 | K4 | Room folds USD per trade and sends it on `live_bars`/`bar_patch`; FE draws USD only from trade-time legs, SOL-only (or marked) where none exist | Payload size | Unit test: no USD bar without a leg |
| M4 | F3 | Seeds re-read only the unsettled tail, stop on unviewed rooms, cap polls | Must keep the seed/fold no-gap rule | seed reads per window |
| M5 | P4, P6 | USD in the ring keyed by unit (issue 8 phase 1); `warm=1` on USD; no companion on warm | Coverage start rule | ring source share |
| M6 | F11, P7 | FE pages windows to <= 2,000 buckets; backend clamps `from` to the first bar | Low | 0 code 396 |
| M7 | K6 | Heals skip keys already stored; duplicates queue a repair | Probe cost | restart-heal test |
| M8 | P9, P8 | Corrections update touched bars instead of `resetData`; chart memoized, price via ref | Chart library limits | Profiler; swaps per session |

### 6.3 Longer term (redesign)
- **L-1: candles that can be corrected without DELETE.** Candle rows carry a version and are read with `argMax` (or a ReplacingMergeTree keyed by bucket with full-bucket rewrites), so a repair is one insert and views never need to un-fold. Removes K1, K6, K7, K8 and P11 at the root.
- **L-2: USD history.** Backfill USD for the retained window (K5) or decide the product rule for pre-coverage history.
- **L-3: room resume.** Honour `Resume` from `bar_seq` with a short server-side replay buffer so reconnects do not refetch (B14, F9).
- **L-4: indexer availability.** Rooms, ring and `complete_to` proof survive a deploy (standby or shared state), removing F10 and the boot part of F2.
- **L-5: upstream failover** for Helius stalls (F4).

Savings, only where measured: S1 0.35 TB/day and S2 0.58 TB/day on 10-18 are the ceiling for chart fixes; I3 + M4 target most of the 89 % repeated seed share of S2 (~0.5 TB/day, ESTIMATE); I5 + M5 target most of S1 (~0.2-0.3 TB/day, ESTIMATE at 10-18 traffic; 0.7-1.0 at 10-16 traffic, issue 8 §13).

---

## 7. Testing and verification plan

**Deterministic tests (code, CI via task-ci.sh; no local cargo):**
| Test | Covers | Shape |
|---|---|---|
| Repair failure leaves old candles | K1, I2 | Fail the re-insert step; assert candle rows unchanged and an alert counter moves |
| Fold parity after INSERT failure | K2, M2 | ft-1: force a view push error; assert the cell is re-driven or queued |
| No `sol_usd = 0` for priceable rows | K3, M1 | Feed a catch-up batch with the rate source down; assert rows held or priced |
| Duplicate and late trades | K6 | Insert the same key twice (heal replay); assert counts once |
| Out-of-order trades in one second / one slot | ordering | Shuffle arrival order; assert open/close by `ord` |
| Empty and incomplete history | B1, F11 | MV empty, raw arm shed: assert a marked degraded response, never a bare empty 200 |
| `complete_to` scope | F1, I3 | Holder buffer holds an old slot; assert candle `complete_to` still advances with trades and never passes a buffered trade |
| `complete_to` lag behaviour | F3 | Lag 40 s vs 5 s: count seed reads per window |
| History racing live | F6 | Patch arrives during an in-flight read; assert the newer patch wins |
| Reconnect after missed events | F7, F9 | Drop 3 min of frames in each FE mode; assert the gap is refetched |
| Hidden-tab return | F5 | Hide within 2 s of a bar, return after 120 s; assert one settle read |
| Rapid token / timeframe / unit switching | FE races | Scripted switch storm; assert the final chart equals a fresh load |
| USD vs SOL consistency | K4 | Assert every USD bar uses a stored trade-time leg |
| Cache invalidation after a stored change | ring | Write a history fix; assert the ring and FE cache drop the bucket |
| Multiple subscriptions | FE | Two charts on one mint, different resolutions; assert both converge |
| Load | read cost | ft-1 harness: N viewers on a busy mint; record ClickHouse reads per viewer before and after |

**Prod regression SQL (read-only, daily):** D1 failed-repair coverage; `D-reg-trades-vs-candles-1m.sql` (trades vs `candles_1m` per minute, expect 0 short and 0 over); D5 `sol_usd = 0`; USD-vs-SOL bucket parity; 1m vs 1s parity. All in `evidence/D-correctness.md`.

**Before/after numbers to record for each fix:** `complete_to` lag p50/p99; seed reads per window; S1 and S2 calls and TB per day; usd/sol request ratio; requests per open (HAR); code 396 count; parity SQL counts.

---

## 8. Observability plan

| ID | Add | Alert | Why |
|---|---|---|---|
| O1 | Alert on `st_indexer_candle_complete_to_lag_seconds` | p50 over 15 min > 15 s, or > 120 s for 5 min | F1/F2 went unnoticed for 11 days |
| O2 | `candle_repair_queue` failed count gauge | any `failed` | K1 went unnoticed 9 days |
| O3 | Sampler: sealed room bars vs `candles_1s`, and served HTTP bars vs recompute from trades, per minute for a few busy mints | mismatch rate > 0.1 % | F8, K2, K3 |
| O4 | Labels on `st_http_candles_total`: `caller` (open, catch-up, floor, page, warm, settle), `cache` (hit/miss) | none | P1-P6 attribution |
| O5 | Daily parity job running the §7 SQL, results as a metric | any non-zero | K1-K3, K6 |
| O6 | Seed reads histogram per window with a reason label | p50 > 5 | F3 |
| O7 | FE: chart-ready time, first-bar time, request count per open, bars changed after paint, sent off-box (RT report or PostHog) | p90 chart-ready > 2 s | No FE data since September |
| O8 | Per-mint freshness: last bar time vs last trade time for viewed rooms | gap > 30 s | User-visible staleness |
| O9 | Ring hit rate by resolution and unit | none | P5 |
| O10 | Fix the always-firing alerts (`RealtimeRoomFramesUndeliverable`, `RealtimeRoomFramesUnsequenced`, `IndexerGapQueueRangeStale`, `RealtimeRoomsEvictedUnderWatch` at 99-100 % of minutes) | — | Noise hides real pages |

Existing candle alerts (E2): `CandleFoldParityFailed` (fired 10-17 16:28Z to 10-18 09:12Z, 1,005 min), `StIndexerdCandleRawScans`, `StIndexerdCandleMvServingNothing`, `StIndexerdCandleReadLatency`, `StIndexerdCandleTrustBehindReadEdge`, `PulseLossForceRefreshStorm`, `ClickHouseAthSeedErroring`. None reads `complete_to`, seeds, the ring, the coalescer or `st_http_candles`.

---

## 9. Open unknowns and the read that settles each

| Unknown | Settled by |
|---|---|
| Holder state as the dominant `complete_to` floor (vs transfers or the gate set) | ft-1 run with the holder durable flush at 5 s or off; `st_indexer_confirmed_gate_held_age_ms` vs lag |
| The 10-19 11:07-11:19Z freeze with healthy ingest | st-indexerd logs for that window |
| Why the fold proof missed the 10-16 cells | writer logs and `system.query_log` for inserts at 17:56, 17:57, 19:03, 20:00:32 |
| Upstream cause of the 10-18 17:12Z stall | Helius status and the resubscribe logs |
| Size of the K4 error users see | sample USD 1D charts vs `?unit=usd` for 30-day mints |
| Prod FE flags (`VITE_WS_VISIBILITY`, `VITE_RT_TELEMETRY`, `VITE_WS_CANDLES_LANE`) | Vercel production env (read-only) |
| Why ATH clean-peak calls rose 60-150 % | issue 7 owner |
| Which FE path asks 1S USD windows over 2,000 s | O4 labels, or a HAR on scroll-back |
