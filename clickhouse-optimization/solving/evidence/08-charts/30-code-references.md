# 08-charts / 30: code references for the `chart_1s` reads (S1 USD, S2 SOL)

Read-only research. Backend = `solana-terminal` at **ebd949373** (prod st-indexerd / st-api / st-ws-server), baseline **af9b3b44b**.
Frontend = `trenchers_fe` local ref `origin/main` = **f9308dd92** (2026-10-17 00:15 IST). I did not check which FE build Vercel is serving; FE line refs are to that ref.

## 0. Answer first

* **Neither S1 nor S2 comes from chart rooms.** Both are the browser's **canonical 1,500-bucket history window** (`CANON_HISTORY_BARS = 1500`, FE `src/lib/tradingview/pulse-candles.ts:1198`). At `res=1S` that is 1,500 s. The FE requests it as `GET /terminal/{mint}/candles?res=1S&from=now-1500&to=now`, and for **every non-live-poll SOL read it also sends a twin `&unit=usd` read** (the "trade-time USD companion", FE `pulse-candles.ts:2134-2147`). That is why S1 and S2 have nearly the same call count (276 K vs 279 K).
* **S1 (USD)** is only `serve_usd_candles` → `fetch_usd_candles`. It has no ring, no coalescer and no edge cache, so every companion request is one ClickHouse read.
* **S2 (SOL)** is the same window through `serve_candles_via_ring`, or through `/terminal/{mint}/open`, which skips the ring. Hover and board **warm** prefetches (`warm=1`) cannot fill the ring because the mint is not "hot". So a board warm, or a re-warm every 30 s TTL, reaches ClickHouse on both legs.
* **Room seeds and reloads exist.** They read SOL only, their 1 s part is roughly 60-180 s (at most 3,600 s), and they stop once `complete_to` passes the seed. They do not produce 1,500 s windows, and they never touch `candles_usd_1s`.

---

## 1. Builders, SQL templates, window, settings

### Shape tagging
* `crates/st-common/src/ch_shapes.rs:242` `CHART_1S = "chart_1s"`, `:244` `CHART_1M = "chart_1m"`.
* The shape is derived from the SQL text, `crates/st-indexer/src/terminal/candles.rs:3586` `candle_shape_for_sql`. Any SQL containing `candles_1s` / `candles_q_1s` / `candles_usd_1s` is tagged `CHART_1S`, any containing `candles_1m` / `candles_usd_1m` is tagged `CHART_1M`, always on `Lane::Interactive` (`bind_candles_query`, `candles.rs:3609-3627`). Every interactive candle read gets the same tag, whichever caller made it (HTTP window, page, room seed, reload, mini). The tag cannot tell callers apart.
* The client default shape is also `CHART_1M` (`candle_read_client_from_env`, `candles.rs:2062-2066`).

### S1: `build_usd_candles_sql` (`candles.rs:594-623`)
```sql
SELECT toInt64(toUnixTimestamp(bucket)) AS ts, argMinMerge(open) AS open, max(high) AS high,
       min(low) AS low, argMaxMerge(close) AS close, sum(vol_sol) AS volume_sol,
       sum(vol_token) AS volume_token, sum(trades) AS trades, sum(buys) AS buys, sum(sells) AS sells
FROM ( SELECT toStartOfInterval(ts, {interval}) AS bucket, open, high, low, close, vol_sol, vol_token, trades, buys, sells
       FROM {table} WHERE mint = ? AND ts >= fromUnixTimestamp(?) AND ts < fromUnixTimestamp(?) )
GROUP BY bucket ORDER BY bucket ASC {guard}
```
* `{table}` comes from `usd_rung_table` (`candles.rs:570`): `pulse.candles_usd_1s` below 60 s, `pulse.candles_usd_1m` from 60 s up (the latter is a `chart_1m` read).
* Executed by `fetch_usd_candles` (`candles.rs:684-697`), which calls `bind_candles_query(...).fetch_all()` directly. That means **no coalescer, no ring, no pressure ladder**. Unpriced bars are dropped afterwards (`keep_priced_usd_bars`).

### S2: `build_candles_from_mv_sql` → `build_candles_from_mv_sql_with` (`candles.rs:804-847`)
The same outer shape over `pulse.candles_1s`. The volume columns are `candle_main_volume_projection_sql()` (`crates/st-indexer/src/terminal/mod.rs:1793`), so each is `if(<split known>, greatest(sum(vol_sol) - sum(vol_sol_off), 0.), sum(vol_sol))`, and the inner select projects `CANDLE_MAIN_VOLUME_INPUT_SQL` (`mod.rs:1784`: `vol_sol, vol_token, trades AS n_trades, ... vol_sol_off, ..., split_trades`). The read runs through `fetch_candles_with_client` → `fetch_candles_shaped_with_trust` (`candles.rs:2440/2597`), which includes the route planner, trust, the MV-empty probe and the single-flight coalescer (`run_candles_query`, `candles.rs:3442-3500`, `TERMINAL_CANDLE_COALESCE`, which joins only *in-flight identical* SQL and binds and keeps no result cache).

### Settings (`{guard}`)
`candle_query_guard()` (`candles.rs:1765`) → `candle_query_guard_for` (`candles.rs:1913-1927`): the lane's memory and deadline guard (`max_execution_time` = `TERMINAL_CANDLE_MAX_SECS`, default 5, ceiling 30), plus `max_rows_to_read = 20,000,000` (`TERMINAL_CANDLE_MAX_ROWS_TO_READ`), `max_bytes_to_read = 1 GiB` (`TERMINAL_CANDLE_MAX_BYTES_TO_READ`), `read_overflow_mode='throw'`, `max_result_rows = 2000` (`MAX_CANDLE_BARS`, `candles.rs:78`), `result_overflow_mode='throw'`.

### Why 1,500 s
* The backend does not choose it. `resolve_candle_window` (`http_server.rs:1119-1155`) takes `from`/`to` from the request, caps `to` at now, clamps the span to `MAX_CANDLE_BARS` = 2000 buckets and aligns `from` down. Without `from`, the default is 1,000 bars (`DEFAULT_CANDLE_BARS`, `http_server.rs:775`).
* **The FE chooses it.** `canonicalHistoryWindow(res, now)` = `alignedCandleWindow(now - 1500*resSec, now, resSec)` (FE `pulse-candles.ts:1235-1241`). It is "the last 1,500 buckets up to now (rounded up)", and every caller shares it: the instant preview, the hover/board warm and TradingView `firstDataRequest` (doc comment `pulse-candles.ts:1228-1234`). The backend ring comment names it as the dominant read: "the dominant 1500-bar 1-second read (4257 KiB, p50 16 ms / p99 123 ms)" (`http_server.rs:1893-1896`).
* The USD count mode (`limit`) reads `limit * USD_PAGE_SPAN (8)` buckets (`candles.rs:675-682`). It is not the 1,500 s shape.

## 2. Who calls it inside st-indexerd, and what triggers each call

All of the calls below run in the st-indexerd process, so they all appear as `pod=st-indexerd` on the Interactive lane.

| # | Path | Statement | Trigger | Cache / dedup |
|---|---|---|---|---|
| A | `GET /terminal/{mint}/candles?unit=usd` → `handle_candles` (`http_server.rs:1194`), branch `:1280` → `serve_usd_candles` (`:1709`) → `fetch_usd_candles` (`:1744`) | **S1** | FE USD companion. One per non-lane SOL history read (see FE below), including `warm=1` prefetches. The live 2 s poll never asks for it. | **None.** Doc `http_server.rs:1704-1705`: "Not edge-cached and not ring-cached: both are keyed on the SOL series." Not coalesced. Also does a coverage lookup (`candle_quote_backfill::coverage`) first. |
| B | `GET /terminal/{mint}/candles` (SOL window) → `serve_candles_via_ring` (`http_server.rs:1920`) | **S2** | FE history/warm/preview read, TradingView `getBars`, and the live 2 s resync poll | Ring (`terminal/candle_ring.rs`): full hit = 0 reads; partial hit = tail `[split,to)` only; miss = full read + fill. **Fill is gated on `ctx.hot`** (`candle_ring.rs:913`), which means `interest.is_viewing(mint)`. A `warm=1` request does not mark interest (`http_server.rs:1212-1217`), so a warm of an unopened mint never fills and stays a full read on every repeat. Reads are not gated on hot. Edge cache: never for a window past `complete_to` (`http_server.rs:1418-1424`), and the 1,500 s window always reaches now, so in practice it is never shared. |
| C | `GET /terminal/{mint}/open` → `handle_terminal_open` (`http_server.rs:5171`), `fetch_candles_with_client` at `:5208` | **S2** | FE terminal open bundle (one per open). The FE then sends a USD companion for the `/open`-seeded window (`enrichCachedUsd`, FE `pulse-candles.ts:791-829`, call at `:2533`) → **S1** | Skips the ring entirely. Coalescer only. |
| D | st-ws-server resync lane → in-cluster `GET http://st-indexerd/terminal/{mint}/candles` (`crates/st-ws-server/src/resync.rs:270`) | S2 (path B) | FE 2 s live poll over the socket (`lane: true`) | Sends only `res/from/to`, **no `unit`, no `warm`** (`resync.rs:256-298`). It can therefore never produce S1. Its window starts at the FE cache's settle mark, so it is short (the ring "partial hit" case, `http_server.rs:2027-2040`). |
| E | Room seed: room actor tick (`terminal/rooms.rs:4941-4957`) → `LiveBarBook::seed_request` (`terminal/room_bars.rs:1468`) → `room_seed::read` (`room_seed.rs:336`) → `read_rows_scoped_with_client` (`room_seed.rs:391-440`): `fetch_candles_with_client(M1, lo, split)` + `(S1, split, hi)` | S2 shape, `chart_1m` + `chart_1s` | Viewed room (`ctx.viewing`) with a lane whose non-final bucket starts before its `fold_from` | One in flight per room (`seed_in_flight`). Re-poll every **1 s** while `now < hi+120`, then every **10 s** (`poll_after`, `room_seed.rs:136-145`), **until `plan.exact`** (`complete_to >= hi`), then never again. On a failure it retries after 5 s (`room_bars.rs:1520-1525`). The minute rows are reused across polls. |
| F | Room reload: same tick (`rooms.rs:4959-4970`) → `reload_request` (`room_bars.rs:996-1053`) → `room_seed::read_rows` | S2 shape | A bucket the fold could not confirm (a late fill, a revision), once it is FINAL | At least `RELOAD_MIN_INTERVAL` = 1 s apart, one in flight, ranges merged, at most 900 buckets and at most 3,600 s of 1 s rows (`room_bars.rs:442-450`). Viewed rooms only. |
| G | Pool room seed/reload (`rooms.rs:4925-4935`, `pool_rooms.rs:408`) | pool-scoped raw SQL (`chart_from_trades`) | A chart selected `?pool=` | Separate shape. Not S1/S2. |
| H | `POST /terminal/candles/mini` (`terminal/candles/mini.rs`) | `chart_1s`/`chart_1m` | Position cards | 30-240 bars (`mini.rs:87-92`), never 1,500. |
| I | Boot ring hydration (`terminal/ring_hydrate`) | Background lane (`candle_hydrate_query_guard`) | Pod boot, board mints, expires 1 h after boot | Not the Interactive lane, so not S1/S2. |

### What the FE does (the actual driver)
* `startCandleFetch` (FE `pulse-candles.ts:2083-2296`): the SOL request (HTTP, or the WS lane when `lane: true`) **plus**, when `opts.lane !== true`, a parallel `unit=usd` request for the **same `from/to`** and the same `warm` flag (`:2134-2147`). The code comment there reads: "TRADE-TIME USD COMPANION, history reads only... Skipped for the 2s live poll (`lane`)".
* Covered cache hits and `/open` seeds also send the companion once per window (`usdAsked` memo, at most 16 windows per (mint,res), `pulse-candles.ts:701-829`). A failed or corrected companion forgets its entry, so it is asked again.
* Warms: the board warm queue (`terminal-chart-warm-scheduler.ts`, 8 workers, "a Trenches page's ~66-72 warm jobs") plus hover/focus/pointer intent (`chart-button.tsx`, `discover-panel-row.tsx`) → `warmTerminalChartForMint` (`preload-terminal-chart.ts:145`) → canonical 1,500-bucket window with `warm: true`.
* Warm refresh rule (`pulse-candles.ts:2985-2998`): a warm refetches when it is not covered, **or `stale && unsettled`** (`CANDLE_CACHE_TTL_MS = 30_000`, `candle-window-hit.ts:30`), and `covered || stale` refetches the **full** window (`refetchFrom = covered || stale ? from : ...`). So a row visible on an open board re-reads its 1,500 s SOL window **plus its USD twin about every 30 s**, for as long as the board keeps republishing (and the code says it republishes "constantly").
* `CANON_HISTORY_BARS` is the same at every resolution, so the 1S rung gives 1,500 s.

**Is the same mint's window re-read on every subscriber join or every tick?** Not on every tick. It is re-read **once per FE client per (mint,res) per 30 s TTL while the row or chart is mounted**, plus once per open and per cold cache. The backend keeps no shared cache across clients for the USD leg, and none for the SOL leg on unopened (warm-only) mints. N tabs showing the same row produce N times the reads.

## 3. Why both a USD and a SOL read for the same mint
There is one chart and two legs. The SOL bars are the cache's truth. The USD legs (OHLC in USD at trade time, from `pulse.candles_usd_1s`) are attached per bucket so that USD mode draws each bar at its own trade-time SOL/USD (FE `fetchUsdCandleCompanion`, `pulse-candles.ts:589`; feature commit FE `7955b51b8` "feat(chart): draw USD candles from trade-time USD (unit=usd)"). There is no second room and no second subscription. The companion is sent whatever display mode the user is in (it is gated only by `usdCandleCompanion`, which is on in prod, `pulse-candles.ts:571`).

## 4. Where the result goes
* S1/S2 from paths A-C: the HTTP JSON body (`CandlesResponse` / `UsdCandlesResponse`, `http_server.rs:1380-1456`, `:1781-1803`) goes to the browser's range-aware candle cache (`candleCache`) and then to TradingView. For SOL, the ring may store it (hot mints only). The USD legs are merged onto cached SOL bars (`applyUsdLegsToCache`). Nothing goes to Redis.
* Path D: the same body spliced verbatim into a WS `Response` frame by st-ws-server (`resync.rs`, `answer_metered`).
* Paths E/F: room state (`LiveBarBook.seed`, `reload_ready`) → `live_bars` / `finals` WS frames through the Redis room bridge (`rooms.rs:4977-4996`, egress) → st-ws-server → clients.

## 5. Env flags and defaults

| Flag | Where | Default | Effect |
|---|---|---|---|
| `TERMINAL_ROOM_SEED` | `room_seed.rs:61-66` | ON | `0/false/off/no` stops all seed reads (E) |
| `TERMINAL_ROOM_LIVE_BARS` | `room_bars.rs:401` | on (see parser) | live-bar publishing |
| `TERMINAL_CANDLE_RING_MB` | `candle_ring.rs:311` | 256 MiB (`:259`), `0` disables | ring for path B |
| `TERMINAL_CANDLE_RING_SETTLE_SECS` | `candle_ring.rs:323` | 90 s (`:265`) | what the ring treats as settled |
| `TERMINAL_CANDLE_RING_HYDRATE` | ring docs `candle_ring.rs:182-189` | ON | boot hydration (background lane) |
| `TERMINAL_CANDLE_COALESCE` | `candles.rs:3442-3450` | ON | in-flight single-flight (SOL paths only) |
| `TERMINAL_CANDLE_EDGE_CACHE` / `_EDGE_TTL_SECS` | `http_server.rs:2131/2148` | ON / default TTL | edge `s-maxage` (never for windows reaching past `complete_to`) |
| `TERMINAL_CANDLE_MV`, `_MV_TRUSTED_AFTER_UNIX`, `TERMINAL_CANDLE_1M_READ`, `_QT_ON_EMPTY`, `_PROBE_NEG_TTL_SECS` | `candles.rs:1235/1252/1060/1698/1963` | see code | SOL route planner |
| `TERMINAL_CANDLE_MAX_SECS` / `_MAX_ROWS_TO_READ` / `_MAX_BYTES_TO_READ` | `candles.rs:1785/1824/1837` | 5 s / 20 M / 1 GiB | query guard |
| `WS_RESYNC_LANE`, `WS_RESYNC_MAX_INFLIGHT`, `WS_RESYNC_INDEXER_URL` | `resync.rs:197-215` | ON, 64, `http://st-indexerd` | path D |
| FE `usdCandleCompanion` | FE `pulse-candles.ts:571` | ON outside vitest, **no runtime flag** | turns S1 on or off; only an FE deploy can change it |

There is **no backend flag that turns off `?unit=usd`**. The route is always served.

## 6. What changed (af9b3b44b..ebd949373) and the timing

`git log --no-merges af9b3b44b..ebd949373` over candles.rs, room_seed.rs, room_bars.rs, candle_ring.rs, http_server.rs, resync.rs, complete_to.rs, interest.rs, ch_shapes.rs, candle_coalesce.rs gives 117 commits, most of them pools, holders, counters and attribution. These are the ones that matter for chart reads:

| Commit | Date | What | Reached main |
|---|---|---|---|
| `386be8fa0` | 10-11 | **feat(st-indexer): serve USD-at-trade-time candles via /candles?unit=usd** (new S1 statement) | `ea807f723` 2026-10-12 12:22 IST (06:52 UTC) |
| `a3e04eee1` | 10-11 | pass mint to the USD candle bridge | same |
| `ea41648fd`, `032ef17bf`, `5379ce3ea`, `d52073d37` | 10-09/10 | pool-room seeds only for selected pools (reduces reads) | 10-10 |
| `f87f7a0cb`, `99e4c1f1b`, `847e50781`, `df19ac81a` | 10-14/15 | `bar_patch` / `marks_patch` room frames behind subscribe caps | `5f3c5049a` 2026-10-16 00:14 IST (**10-15 18:44 UTC**) |

There is no backend change to the seed cadence, ring TTL, room types or per-subscriber seeds in the window.

Backend main merges near the 10-15 05:00 UTC jump: `b8248813f` 10-14 18:11 UTC (Cargo.lock only), **`c59c2feb4` 10-15 04:07 UTC** (Meteora DBC shapes, wallet-tracker tests, PnL shares; **nothing on the candle path**, although its deploy restarts st-indexerd, which empties the in-memory interest set and ring), then `5f3c5049a` 10-15 18:44 UTC.

FE main merges (`git log --first-parent origin/main`):
* `ff2f7b8a4` **10-12 15:10 IST (09:40 UTC)**: first main build with the **USD companion** (`7955b51b8` and follow-ups `ad6b735b6` "attach trade-time USD on every history path", `2a2ed5b08` "bound the optional USD companion"). **This is the step change that created S1 and doubled 1,500 s reads per FE history read.**
* `257172410` 10-15 09:14 IST (03:44 UTC): landing page "live terminal under the hero" (`ed200dd94`; the demo chart is synthetic, generated in the browser per `terminal-demo-data.ts:3`, so it makes **no backend reads**) and the multi-wallet card.
* `2d282af40` 10-15 12:05 IST (06:35 UTC): chart bar/marks patch handling (`9a83c311f`, `4c2a142ac`, `a9805995f`). `patchCachedTerminalCandles` now returns `false` on a sparse or gapped patch, "the caller takes one read from the patch's first bucket". This needs backend `bar_patch`, which was live only from 18:44 UTC.

**Neither repo has a candle-path deploy at 10-15 05:00 UTC.** The nearest are `c59c2feb4` (backend, ~04:07 UTC merge plus build time, an indexer restart with no candle code change) and FE `257172410` (03:44 UTC, nothing that reads candles). The code is consistent with the jump being **traffic**: more FE tabs with boards or charts open, because each visible 1S row costs one SOL+USD pair per 30 s. 20-50 K calls per hour over a few hundred mints is about 100-170 calls per mint-hour, roughly one pair every 45-70 s per mint, which matches one or two open tabs re-warming each visible row on the TTL. Since 10-12 every such read has cost 2 statements instead of 1. To settle it, line the hourly `chart_1s` counts up against `st_http_candles_total{unit}` and the FE session counts (PostHog) for 10-15 04:00-07:00 UTC.

## 7. Metrics to measure the rates

All are on st-indexerd unless noted.
* `st_http_candles_total{unit="sol"|"usd"|"quote"}` (`metrics.rs:21982`, inc at `http_server.rs:1281` and `:1299`). `unit="usd"` is **S1 one-to-one**.
* `st_indexer_candles_request_duration_seconds{resolution,source}` (`ch_metrics.rs:533`). `source` is one of `ring`, `mixed`, `mv`, `raw`, `none`, `usd`, `page`, `quote`, `error`; `_count{resolution="1S",source="usd"}` gives USD calls at 1S.
* `st_indexer_candle_reads_total{path,outcome,kind}` / `st_indexer_candle_read_seconds{path}` (`metrics.rs:16047/16062`). Covers the MV/raw reads plus `ring_full` / `ring_partial`. The USD path does **not** record here.
* `st_indexer_ch_query_duration_seconds{shape="chart_1s",lane="interactive",outcome}` plus `_ch_query_rows_returned{shape}` and `_ch_query_failures_total` (`ch_metrics.rs:236-256`). This counts all interactive 1 s candle statements.
* Scoreboard `st_indexer_ch_scoreboard{family="chart_1s",measure="calls"|"read_rows"}` (`ch_scoreboard.rs:84`).
* Ring: `st_indexer_candle_ring_hits_total`, `_misses_total`, `_cold_total` (fills refused because the mint is not hot), `_refused_total`, `_entries`, `_bytes` (`daemon_metrics.rs:1244-1300`).
* Rooms: `st_indexer_room_seed_reads_total{outcome}` (`metrics.rs:22137`) and `st_indexer_room_bar_reload_reads_total{outcome}` (`metrics.rs:22151`). Each seed increment covers up to 2 statements (M1 + S1); each reload increment covers up to 2.
* st-ws-server: `st_ws_rpc_requests_total{kind="candles",outcome}`, `st_ws_rpc_seconds{kind}` (`metrics.rs:18656/18679`). This is path D, the live poll.
* **Gap:** no metric or `log_comment` separates `warm=1` from real opens, or the USD companion from a user's own `unit=usd` request. `warm` is not forwarded into the SQL comment. Adding `warm` and `caller` labels (or a `log_comment` suffix) is the cheapest way to make the split measurable.

## 8. The workload-map claim (lines 457-458 and RC23 at 707), checked against the code

Workload map: "`chart_1s` room seed and reload ~90,000 calls ~190 GB MOVE TO MEMORY: the indexer's own chart rooms re-reading the last ~2 minutes every 1 to 10 s" and "RC23: Chart rooms fold only trades that arrive after creation and poll ClickHouse for the seconds before".

**Partly right, and it is not what S1/S2 are.**
* Rooms **do** keep candles in memory and fold new trades. Each room has one `OpenBar` per resolution in `LIVE_BAR_RESOLUTIONS` (14 lanes, `room_bars.rs:60`; `OpenBar::fold`, `rooms.rs:892`) and publishes the forming bar every tick. A lane folds only trades stamped at or after `fold_from` = creation + `COVERAGE_MARGIN_SECS` (5 s), rounded up (`room_bars.rs:66-73`).
* The seed polls ClickHouse **only for the buckets before `fold_from`**, and only **until they are final** (`plan.exact`, which needs `complete_to >= hi`, the room's fold start). After that the room never re-reads (`seed_request` returns `None` once `seed_exact()`, `room_bars.rs:1477`). The cadence of 1 s, then 10 s after `hi+120`, is real. It is unbounded only when `complete_to` stays `None` (no writer/anchor) or lags a long way, because the plan is then never exact and keeps polling every 10 s while the room is viewed.
* Seed windows: the 1 s part runs from `floor60(min(bucket_start(complete_to)))` to `fold_from`. That is normally about 1-3 minutes, grows with the `complete_to` lag, and is capped at 3,600 s (`MAX_SECOND_SPAN_SECS`). So the "~2 minutes" in the map is right. **The 1,500 s S1/S2 windows are not room seeds, and seeds never read `candles_usd_1s`.**
* Reloads are per late-fill or revision bucket, once final, at most one per second per room.

### What an exact in-memory path would need
What the indexer already holds in memory: the room's per-resolution **forming bar** (not a history of closed bars), a **500-row trade tape** (`TAPE_CAP`, `rooms.rs:52`), the room's provisional live tail (`live_tail`), `complete_to` (finality proof), and the **closed-candle ring** (`candle_ring`, 256 MiB, keyed (mint,res), extendable by tail reads, with history-write (F3) and arm (F4) fences). The ring is filled **only from ClickHouse reads, and only for hot mints**.

To answer the 1,500 s window, SOL and USD, without ClickHouse:
1. **Seed once:** one SOL plus one USD read of the window when a room or ring entry for the mint first becomes wanted. This could be done by boot hydration for board mints.
2. **Live from the fold:** append every bar the room closes and that `complete_to` has passed to the ring (1 s rung), so `covers_to` advances without a tail read. The room already computes exactly these bars and guards them (`ohlcv_violation`, bridge). The fold must use the same main-pool split and volume rule as `candles_1s` (0141/0142); the code says the room follows it.
3. **USD leg in memory:** a parallel USD rung of closed 1 s bars. This needs each fill's trade-time SOL/USD (the value `candles_usd_1s` is built from) carried on `RoomTrade`, or the ring storing USD OHLC beside SOL. Today the USD path has no RAM tier at all, so this is new.
4. **Corrections:** late fills, revisions and retractions already raise `candle_revision` / `bar_reset`, and the F3 fence already invalidates ring entries on history writes. The fold-fed ring must honour the same fences, or stay exact by re-reading only the corrected buckets (as reloads already do).
5. **Population:** let `warm` reads use entries for mints that have a room (board rooms are pre-warmed and fold trades), not only `is_viewing` mints. Otherwise every board warm stays a ClickHouse read.

Cheaper exact options that need no new state:
* **FE:** do not send the USD companion on `warm=1` reads (or send it only in USD display mode), and do not refetch the full window on `stale` when only the head is unsettled. Top up from the settle mark instead.
* **Backend:** put `serve_usd_candles` behind the same ring and coalescer as SOL. Even the existing single-flight would merge identical concurrent companions from many tabs.
