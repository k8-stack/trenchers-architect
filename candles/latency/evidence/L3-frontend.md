# L3: browser latency of the candle chart (trenchers_fe eb0431013, Vercel prod)

Read-only. Code read with `git show eb0431013:<path>` only (the working tree is at 456f26383, not used). No pnpm, no prod queries, no measurements taken.

Labels:
* **CODE**: read in code at eb0431013, file:line given.
* **CODE-COMMENT**: a number written in a code comment by an earlier engineer (a past measurement). Not measured by this lane, not today.
* **INFERRED**: follows from code, not checked in a browser.
* **ESTIMATE**: arithmetic on code constants or on CODE-COMMENT numbers.
* **UNKNOWN**: not settled from code.

All ms values below are code constants or caps, not measurements. A cap is the longest a step can wait; the real wait is usually shorter.

Short names (as in C-frontend.md): df = `src/lib/tradingview/trenchers-datafeed.ts`, pc = `pulse-candles.ts`, cp = `candle-page.ts`, hf = `terminal-history-floor.ts`, op = `src/lib/terminal-open-prefetch.ts`, tvc = `src/components/terminal/tradingview-chart.tsx`, panel = `terminal-chart-panel.tsx`, ip = `terminal-chart-instant-preview.tsx`, surf = `terminal-chart-surface.tsx` (component) and `src/lib/tradingview/terminal-chart-surface.ts` (constants), pch = `persistent-chart-host.ts`, fps = `terminal-first-paint-span.ts`, fpt = `first-paint-truth.ts`, slb = `server-live-bar.ts`, wsch = `terminal-chart-warm-scheduler.ts`, utv = `src/hooks/use-token-view.ts`, rt = `src/lib/realtime-telemetry.ts`.

**R** below means one HTTPS round trip from the browser to the candle API. The code comments give R as "400-600 ms on this deployment" (df:1022-1024), `/open` "~0.45-0.6 s wire p50" (pc:2580-2582), and the floor probe "p50 689 ms, p90 772 ms" from a real user's link (df:3590-3593). All CODE-COMMENT, from August. Backend server time is p50 27 ms (REPORT.md, MEASURED by lane E2), so R is mostly network and edge (INFERRED).

---

## 0. Answer first

1. **The chart mode in prod is the persistent widget (default ON, prod env value UNKNOWN).** One TradingView widget lives for the whole session. A token open is a `setSymbol`, not an iframe boot. env.ts:762-818 (CODE). The comment says warm `setSymbol` opens were measured at 51-79 ms (CODE-COMMENT, 2026-08-12).
2. **On a warm 1S open the real chart waits on two serial network trips the code could avoid.** First the covered cache hit re-asks USD for the whole window and waits up to 1.5 s (pc:3085, pc:832-852). Then the count top-up pages older bars, SOL + USD, up to 1.5 s (df:4643-4663, cp:646-700). Typical cost about 2R, so 0.8-1.2 s (ESTIMATE). At 1m and above both are skipped and the real chart paints from memory.
3. **A cold 1S open is about 3R serial (1.2-1.8 s, ESTIMATE), and about 5R when the supply arrives late.** `/open` (seed wait cap 700 ms), then the USD wait, then the top-up. If the token's supply was not known at first render, a second `setSymbol` re-runs getBars and pays the USD wait and the top-up again (surf:220-260, tvc:1755).
4. **The user sees candles before that.** The instant preview canvas paints from the cache in the same commit when the row was warmed (ip:386-420). Cold, it waits for the same `fetchTerminalCandles` path (seed wait and USD wait included). It always draws USD market cap (ip:377).
5. **The live edge is frozen after first paint until a catch-up read lands** (R plus up to 1.5 s USD wait, df:8189-8239, pc:3201). Room bars are buffered, not drawn, during catch-up (df:8640-8675).
6. **Live frames are cheap and unbatched; React is the expensive part.** A `live_bars` frame goes socket, msgpack decode, room listener, `drawServerBar`, `onTick`, all in one task with no rAF and no setState (ws.ts:2870-3040, df:8579-8746, df:7618-7650, df:7518). The React cost comes from the trade frames: each price change re-renders, once per animation frame at most, every `useTokenView` consumer (14 call sites) and the whole chart subtree (panel, the 2,623-line chart, 10 controllers, none memoized) (utv:405-452, panel:145, panel:709).
7. **No chart-open time reaches the server.** The realtime report has frame hops (`client_received`, `client_applied`, `client_rendered`) and long tasks, only when `VITE_RT_TELEMETRY` is on (prod UNKNOWN). Every chart-open mark (`tvchart:*`, `__chartFirstPaint`, catch-up time) stays in the browser.

---

## 1. Chart-open critical path

### 1.1 Steps, in order (persistent widget already booted)

| # | Step | file:line | ms (code constant or cap) | Serial or parallel | Avoidable? | Label |
|---|---|---|---|---|---|---|
| 1 | Click, route render. `TerminalPage` is statically imported, so no route chunk wait. | main.tsx (static import), preload-terminal-chart.ts:30-33 | 1 React commit | serial | no | CODE |
| 2 | Chart component is `lazy()`. Its chunk was prefetched at arrival (component now, library within the idle ceiling). | panel:54, preload-terminal-chart.ts:80-90 | arrival idle ceiling 1,500 (4,000 low-end); if not yet loaded, one chunk fetch | serial only on a very fast first click | mostly done already | CODE |
| 3 | Commit 1 effects: `/open` starts (window + snapshot + trades + status) unless the window is cached or in flight. Pending seed registered synchronously. | tvc:651-663, op:178-247 | R_open; deadline 10,000 (op:113) | starts the network | the request is needed; starting it at click instead of after commit would save one commit (tens of ms, ESTIMATE) | CODE |
| 4 | Commit 1 effects: claim the persistent widget, `setChartWidget`. Claim retry if another view holds it. | tvc:843-880 | 250 per retry, max 8 (2,000) | serial, rare | yes (rare path) | CODE |
| 5 | Commit 2: surface portal mounts; preview paints from cache synchronously when warmed. **First meaningful render on a warm open.** | ip:386-420, tvc:2566-2582 | 1-2 frames (ESTIMATE 16-50) | serial | no | CODE / ESTIMATE |
| 6 | Commit 2: swap effect: `resetData` then `setSymbol(symbolId, interval, cb)`. | tvc:1594, tvc:1755 | 0 | serial | no | CODE |
| 7 | TV calls `resolveSymbol`. Sync when the meta mint matches (normal). Else polls every 25 ms up to 1,500. | df:5998-6034, df:2333-2334, df:2415-2445 | 0 normal; cap 1,500 | serial | the 1.5 s wait is a correctness guard, rarely hit | CODE |
| 8 | TV calls `getBars(firstDataRequest)`. Mint gate, then `deliverBars`. If meta lags, another wait up to 1,500. | df:6109-6184 | 0 normal; cap 1,500 | serial | rare | CODE |
| 9 | Marks for the window primed in a microtask, after the candle request is on the wire. | df:3658-3696 | 1 microtask | parallel | n/a | CODE |
| 10 | Canonical window (1,500 buckets) via `fetchCandlesWithFirstPaintRetry`. On error: retries after 1,200, 3,000, 8,000 (each at least the 429 backoff + 250, capped 12,000). | df:4569-4573, df:3564-3567, df:3602-3631 | 0 normal; +12,200 worst before the last attempt; each attempt can run to 20,000 (pc:2059) | serial | error path only | CODE |
| 11 | Floor probe `res=60 from=0` starts at the same time (SOL + USD). | df:4574-4578, hf:387-391 | R | parallel | the USD half is waste (C3) | CODE |
| 12 | `fetchTerminalCandles` waits for the pending `/open` seed when it covers the window. | pc:2890-2898, pc:2583 | cap 700 | serial | no (it is the dedupe) | CODE |
| 13a | Covered hit (warm, or seed landed): `awaitCachedUsd`. At 1S the memo misses because `to` moved a second (H6), so a new full-window USD read goes out and getBars waits for it. | pc:3085-3087, pc:740, pc:832-852 | full R_usd, cap 1,500 | serial | **yes**: never block a hit; in SOL mode never ask | CODE (memo miss INFERRED, see C-frontend C1) |
| 13b | Miss (seed slower than 700 ms, or no seed): `startCandleFetch` sends SOL and USD in parallel; the SOL answer then waits for USD. | pc:2146-2167 | R_sol + max(0, R_usd − R_sol), extra capped at 1,500 | serial after SOL | yes in SOL mode; in USD mode could paint SOL×rate first | CODE |
| 14 | `r.json()` parse, then map, sort, continuity check on the bars. | pc:2112, df:4747-4757 | small (most opens hold 1-37 bars per df:4546) | serial | no | CODE / ESTIMATE |
| 15 | Rate pin. Only if USD mode and no served and no polled rate: poll every 25 ms up to 500, then seed rate 150. | df:4598-4610, df:3323-3340 | 0 normal; cap 500 | serial | rare | CODE |
| 16 | Count top-up at 1S/5S/15S/30S when the window holds fewer than max(countBack, 300) bars (almost every sub-minute open). `collectCandlesBefore`: page SOL + USD; the page waits for USD; may await the floor proof. | df:4640-4663, cp:646-700, cp:449, cp:612 | R_page + USD wait, whole step capped 1,500 | **serial after step 13** | **yes**: the seam is known at click (canonical `from`), so it could run in parallel with step 10, or be served inside `/open` | CODE |
| 17 | Floor wait: only when 200 ≤ bars < countBack (not sparse, not full). | df:4955-4966, fps:410, df:3600 | cap 1,500 | serial | rarely bites | CODE |
| 18 | `onResult(bars, {noData})`. TV paints. | df:5090 | TV internal UNKNOWN | serial | no | CODE / UNKNOWN |
| 19 | Cover retires on `onDataLoaded` + mint attribution, also gated by `layoutSettled` (rAF watch, cap 400) and `fitSettled` (fit retry 125 ms doubling to 4,000). Evidence poll every 250. Ceiling 6,000. | surf:271-487, surf:490-500, surf:566-575, pch:574-599, fps:32-35 | 0-250 normally; ceiling 6,000 | serial | the 250 ms poll only matters when the event is missed | CODE |
| 20 | **Supply re-swap** (only when supply was unknown at first render): second same-mint `setSymbol` (`s0` to `s1v`). TV re-runs `getBars`: covered hit, so steps 13a and 16 run again. Cover is held until this paint. | surf:220-260, panel:158-169, panel:711-717 | another R_usd (cap 1,500) + R_page (cap 1,500) | serial | **yes**: rescale in the client (bars are cached) or know supply at first render | CODE (frequency UNKNOWN) |
| 21 | Deep-history prefetch, 1m and up only, after 600. Warm, not blocking. | df:766-805, df:5056-5075 | 600 + R | parallel | n/a | CODE |
| 22 | `subscribeBars`: catch-up tail read now, then every 1,000 until it meets the buffered room bars; 2,000 after 15 s; quiet back-off to 16,000. Each read is SOL + USD with the 1,500 USD wait. Room bars buffered (600 max), trades held (2,000 max), **not drawn**. | df:8189-8239, fpt:45-74, pc:3201-3205, df:8640-8675 | R + USD wait (cap 1,500) per read | serial for "live" | **yes**: lane read without USD; draw room bars while waiting | CODE |
| 23 | First drawable room bar: `promoteToServer`, settle reads every 20,000 until the bar is older than ~95 s. | df:8105-8121, slb:276 | 0 | parallel | n/a | CODE |

Serial chain for a 1S open (no errors): 3 (if cold) → 12 → 13 → 16 → (17) → 18 → 19 → (20) → 22.
Parallel: 9, 11, 21, the preview fetch, marks, snapshot.

### 1.2 Open time from code

All ESTIMATE. R = 450-600 ms (CODE-COMMENT range). "Real chart" = TradingView painted this token. "Preview" = the cover canvas.

| Case | Preview on screen | Real chart painted | Live edge moving | Worst, no errors | Notes |
|---|---|---|---|---|---|
| **Best**: persistent, same mint re-opened | instant | instant (no `setSymbol`, pch:165) | already live | same | CODE |
| **Best**: persistent, hovered row, 1m or higher | 1-2 frames | ~1-2 frames + TV (the USD memo hits inside the minute; no top-up) | + R + USD delta | + 1,500 floor wait | CODE path, ms ESTIMATE |
| **Typical**: persistent, hovered row, 1S | 1-2 frames (cache) | step 13a R_usd + step 16 R_page ≈ 2R = **0.9-1.2 s** | + R ≈ 1.4-1.8 s | 1,500 + 1,500 + 1,500 = 4.5 s, then the 6 s cover ceiling | CODE path, ms ESTIMATE |
| **Typical**: persistent, cold token, 1S | after `/open` + USD (preview goes through the same seed and USD waits) ≈ 2R | R_open + R_usd + R_page ≈ 3R = **1.35-1.8 s** | + R ≈ 1.8-2.4 s | 700 + R + 1,500 + 1,500 + 1,500 ≈ 5.8 s | ESTIMATE |
| Same, supply unknown at first render | as above | + 2R ≈ **2.3-3.0 s** | + R | + 3,000 more; cover ceiling 6 s retires the cover first | ESTIMATE |
| First open of the session, widget not booted | black pane, then preview | library + iframe + TV init, overlapping the data path. Comment: iframe boot "~0.5-1 s" warm (env.ts:765-766); first paints measured 482-3,884 ms over 12 opens (surf.ts:470-475) | as above | watchdog: 10 s user budget, 60 s hard (chart-widget-config.ts:21-35); library deadline 30 s (pch:1018) | CODE-COMMENT |
| Error path | as above | + 1.2 s, + 3 s, + 8 s retries; each try up to 20 s | | > 30 s | CODE |

"Complete history available": for the visible window it is the same moment as the real paint (the top-up fills at least 300 bars or proves the end). Older history arrives per scroll step (§4.3). There is no separate "complete history" event.

### 1.3 Which waits are avoidable without hurting correctness

| Wait | Avoidable how | Why correctness holds | Saves (ESTIMATE) |
|---|---|---|---|
| 13a USD re-ask on a covered 1S hit | Ask USD only for settled buckets that lack legs; never await it on a hit; skip it in SOL mode | Late legs already land through `applyUsdLegsToCache` and repaint (pc:656-670) | R (up to 1.5 s) per warm open, toggle, rebuild |
| 13b / 16 / 22 USD wait in SOL mode | Pass the display currency down (C2) | SOL mode never draws legs (pc:461) | up to 1.5 s each |
| 16 count top-up after the window | Start it with the window read (seam = canonical `from`), or let `/open` return the newest 300 bars by count | Same reads, only reordered | R |
| 20 supply re-swap getBars | Rescale cached bars in the client, or carry supply on the board row / snapshot warm so the first render has it | The bars are this token's; only the scale changes | 2R |
| 22 catch-up with USD | Use the lane (SOL only) for the catch-up tail; draw buffered room bars at once | The catch-up proves continuity in SOL; USD legs come later anyway | up to 1.5 s on every open and token switch |
| 3 `/open` issued after commit | Fire it from the click or pointerdown | Same request | one commit |
| 12 seed wait 700 | Keep | It prevents a duplicate window read | n/a |
| 7, 8, 15, 17, 10 | Keep | Guards; rarely or never on the normal path | n/a |

---

## 2. Bundle and JS cost on the open path

| Item | Fact | Label |
|---|---|---|
| TradingView loading | Not in the app bundle. `/charting_library/charting_library.standalone.js` is injected as a `<script async>` (load-charting-library.ts). TV then boots a same-origin iframe (`sameorigin.html`) that loads its own bundles. | CODE |
| No static preload in `index.html` | Deliberate; warmed by `preloadTerminalChartAssetsWhenIdle` behind Data Saver and low-end gates (index.html:81-88, preload-terminal-chart.ts:63-90). | CODE |
| Arrival warm | Component chunk at once; library + `sameorigin.html` within idle ceiling 1,500 (4,000 low-end); then a sequential walk of the boot bundles at idle (timeout 2,500, fallback 1,200) (prefetch-chart-bundles.ts:86-89). | CODE |
| Preboot | Persistent widget is constructed at idle (250 ms, 2,500 low-end) on chart-adjacent routes, before any click (preboot-persistent-chart.ts:60-70, :170-180). On a direct `/terminal` URL the library starts at 0 ms. | CODE |
| Boot asset sizes (raw, from `git ls-tree -l`) | `bundles/library.*.js` 2,518,071 B; `en.500.*.js` 138,755 B; `runtime.*.js` 27,021 B; `charting_library.standalone.js` 60,327 B; `sameorigin.html` 544 B. About 2.75 MB raw for the boot set. Whole vendored folder 22.6 MB (1,931 files), loaded on demand. | CODE |
| Compressed size | About 0.7-0.9 MB over the wire with brotli or gzip (ratio guess for minified JS). | ESTIMATE |
| Caching | `/charting_library/bundles/*` immutable for 1 year; entry files `must-revalidate` (public/_headers). A chart service worker caches all chart assets cache-first, keyed on a content fingerprint, so routine deploys do not evict them (vite.config.ts:23-25). | CODE |
| Parse and compile | 2.5 MB of minified JS on the main thread: ESTIMATE 100-400 ms desktop, 2-4x on mid phones, first load. Paid once per session in persistent mode (at preboot), so usually off the click path. Per-mount mode pays the iframe boot on every open. | ESTIMATE |
| App chart code | `src/lib/tradingview/**` is one manual chunk (`terminal-chart`) on the boot path, guarded at ≤ 200,000 raw bytes and ≤ 40 static importers (terminal-chart-chunk-guard.mjs:82-89). The chart component (`tradingview-chart.tsx` + controllers) is its own lazy chunk (vite.config.ts:286-300). Source: 88 lib files 1.59 MB, 12 component files 293 KB (mostly comments). | CODE |
| msgpack decoder | `@msgpack/msgpack` dynamic import before the socket opens (ws.ts:1339-1349, :2592-2619). Not on the chart click path. | CODE |
| Local `dist/` | Only an old copy of `public/` (Sep 1), no `assets/` or `index.html`, so no real chunk sizes. | CODE |
| First load vs warm | First load: download + compile + iframe + TV init, comment says first paints 482-3,884 ms. Warm (persistent): `setSymbol` 51-79 ms per comment, then the data path. | CODE-COMMENT |

---

## 3. Live frame path

### 3.1 Hops for one `live_bars` frame (server mode)

| Hop | Work | file:line | Batching | Label |
|---|---|---|---|---|
| 1 | `ws.onmessage`: stamp `Date.now()` and `performance.now()`, `rt.frameArrived` | ws.ts:2870-2876 | none | CODE |
| 2 | `splitBatch`; per frame `handleFrameData` (try/catch) | ws.ts:2876-2890, :2926-2935 | none | CODE |
| 3 | `binaryFrameBytes` (raw inflate when `msgpack+deflate` was negotiated) | ws.ts:2938-2945 | none | CODE |
| 4 | `extractRoomEnvelope`, then msgpack `decode`, then `parseRoomFrame` validation. Main thread (no worker for rooms). | ws.ts:3027-3035, :2504-2510 | none | CODE |
| 5 | `deliverRoomFrame`: `rtEvent` + corrected latency (`client_received`), feed liveness maps, `subs.data`, `rtRoomFrame` | ws.ts:2519-2566 | none | CODE |
| 6 | Loop over **every** room listener (all mints; each filters by mint). 6 `onRoomFrame` call sites in src. | ws.ts:2574-2577 | none | CODE |
| 7 | Datafeed listener: mint/kind filter, `sequence.observe`, `liveBarsForRes`, finals, `heldTrades.filter` (≤ 2,000), `Math.max(...map)` | df:8579-8746, df:8728-8737 | none | CODE |
| 8 | `drawServerBar` per bar: `getMeta`, `edgeRate`, `terminalCandleToTvBar`, `placeServerBar`, `ohlcvViolation`, `reconcileBarContinuity([prev, served])` | df:7618-7650 | none | CODE |
| 9 | `drawLive`: Map writes (`drawnBars`, `lastSeriesBar`, `liveDrawnRate`), **`onTick(bar)`**, `noteScreenBars`, repair note | df:7480-7522 | none; one `onTick` per bar in the frame | CODE |
| 10 | TradingView (same-origin iframe, same main thread) updates its model and repaints on its own frame | vendored | TV's own | UNKNOWN |
| 11 | `recordApplied`: `client_applied` latency, then `sampleRender` schedules at most one rAF per label | ws.ts:2008-2012, rt:724-735 | 1 rAF per label | CODE |

Per frame: about 8 short function hops, a few small object and array allocations per bar, no sort, no array merge, no setState, no React render, no localStorage write, no console logging (CODE: `console.debug` in chart-perf.ts is DEV-only; localStorage candle persist runs on `pagehide` only, terminal-candle-persist.ts:77-123). ESTIMATE well under 1 ms of app JS per frame on desktop. TV's repaint is the larger part and is UNKNOWN.

During catch-up (first R to R+1.5 s after paint) a frame instead updates the buffer and runs `planCatchUp` with `[...catchUpRoom.values()]` (≤ 600 entries) per frame (df:8640-8675, df:8157-8170). CODE.

### 3.2 Trade frames and React (the P1 question)

| Fact | file:line | Label |
|---|---|---|
| `useTokenView` installs its own `pulse_event` listener and its own rAF per hook instance. | utv:405-452 | CODE |
| 14 `useTokenView(` call sites in src (13 terminal ones + 1 bot modal). Mounted count depends on layout. | grep | CODE (mounted count UNKNOWN) |
| Per trade frame for the mint: every instance parses (`asTerminalTrade`) and schedules its rAF. At the frame, the first updater changes the cached view; the rest return `prev`, so React Query notifies once. | utv:434-445 | CODE / INFERRED |
| One notify re-renders every subscribed component and its non-memo children, at most once per animation frame (≤ 60/s), and only when price or MC changed. | utv:425-433 | INFERRED |
| Chart subtree on each notify: `TerminalChartPanel` (789 lines, not memo) → `TradingViewChart` (2,623 lines, ~45 hook calls, not memo, receives `priceUsd`) → toolbar portal, surface, preview, lines layer, `WalletScanDialog`, and 10 controllers (`AgentLines`, `AgentMarks`, `AthLine`, `AvatarRegistry`, `Limit`, `MigrationLine`, `OrderLines` (also calls `useTokenView` itself), `TradeLines`, `WalletMarks`, `LinesLayer`). 0 of the 10 controller files use `memo(`. | panel:145, panel:705-723, tvc:351, tvc:2440-2560 | CODE |
| Effects re-run per render: mostly the cheap `ctx.current = …` ref updates; `Limit` re-runs `setBasePrice` on `priceUsd` (tvc passes it; limit-controller:104-108). No TV shape calls per frame unless the limit tool is active. | controllers | CODE |
| Count per price change: about 16-20 components in the chart subtree, plus 8-12 other subscribed roots (header, trading panel, trading form, orders panel, trades table x2, holders hook host, title, info drawer, mobile strip, dev tokens panel) and their children. | | INFERRED (count), cost per wave UNKNOWN (needs React Profiler) |
| Room `bar` frames cause no React render. | df:7618-7650 | CODE |
| Tape (`trades` room frames) render cost not traced in this lane. | | UNKNOWN |

### 3.3 Main-thread blocking candidates

| Candidate | When | Size | Label |
|---|---|---|---|
| TV library parse/compile (2.5 MB) | First boot per session (preboot) or every open in per-mount mode | 100-400 ms desktop | ESTIMATE |
| TV iframe init + first chart layout | Boot | comment: 0.5-1 s total boot | CODE-COMMENT |
| React wave per price change | Busy tokens, up to 60/s | UNKNOWN per wave | INFERRED |
| TV repaint per `onTick` | Every live frame, also while hidden (L4) | UNKNOWN | INFERRED |
| Layout-settle watch: `getBoundingClientRect` across the iframe per frame | Up to 400 ms per open | forced reflow per frame | CODE (pch:566-599) |
| Fit retries | 125 ms doubling while not ready | small | CODE |
| `performance.mark` per `chartPerfMark` | open/swap events only, never cleared (ring of 200 in JS; the UA timeline keeps all) | tiny | CODE (chart-perf.ts) |
| JSON parse of candle answers | each read | small (few bars) | ESTIMATE |

---

## 4. Interaction latency (time to the correct chart, from code)

ESTIMATE unless marked. Same R.

| Interaction | Path | Time to correct | Avoidable part |
|---|---|---|---|
| Token switch A→B (terminal to terminal) | `setExpectedTerminalChartMint`, `resetData`, `setSymbol`; room A released, B acquired; `/open(B)` unless warmed; getBars as §1 | warm 1S ≈ 2R (0.9-1.2 s); cold ≈ 3R; +2R if supply late; cover shows USD market cap even in SOL mode (C6) | 13a, 16, 20, 22 |
| Re-open the same token (persistent) | no `setSymbol` | instant | none |
| Timeframe switch to a cached rung, 1S | covered hit: USD re-ask (cap 1,500) + top-up (cap 1,500) | ≈ 2R | both |
| Timeframe switch to a cached rung, 1m+ | covered hit; USD memo hits inside the minute; no top-up | ~1 frame + TV | none |
| Timeframe switch to an uncached rung | SOL + USD read (USD wait cap 1,500) | R + delta | USD in SOL mode |
| Unit toggle USD↔SOL, 1S | new symbol id → `setSymbol` → covered hit (cache key has no currency) → USD re-ask + top-up, **even when switching to SOL** | ≈ 2R | all of it: the bars are in memory; only conversion changes |
| Unit toggle, 1m+ | covered hit, memo hit | ~1 frame + TV | none |
| Scroll-back, 1S-30S | count page via `collectCandlesBefore` (≤ 5 pages per continuation, cp:446), each page SOL + USD with the 1.5 s USD wait | R + delta per step | USD wait in SOL mode |
| Scroll-back, 1m+ | window path: TV `from` minus 200 buckets overfetch, no client clamp to 2,000 buckets (df:4258-4268, pc:350-373) | R + delta | clamp windows to 2,000 buckets: the USD route answers code 396 when it is wider (REPORT F11, MEASURED by E1); SOL is silently clamped |
| Correction (`bar_reset`, differing older bucket) | reset delay 1,000, min gap 5,000, probe up to 3 windows (SOL + USD), then `resetData` → getBars covered hit (again 13a + 16 at 1S) | 1 s + R + (≤1.5 s) + 2R ≈ 2.4-2.8 s, with a visible rebuild | 13a, 16 on the rebuild |
| Hidden tab return | `onVisible` → `resync()` (no-op in server mode); owed resets fire after ~1,000; catch-up/settle timers resume; if the server suppressed frames, the next seq gap triggers a probe from screen start | ~1 s + reset path above | rebuild on return (F9) |
| Reconnect after a clean close | backoff 1,500 × [0.7, 1.3] = 1.05-1.95 s (then doubling to 15 s) (ws-reconnect-policy.ts:67-74); connect; `subscribe_room`; first frame decides within 5,000 (slb:284): ok = no read, gap = reset path | ok: ≈ 1-2 s + connect + 1 frame; gap: + 2.4-2.8 s | none on the ok path |
| Reconnect, server restart close (4009/1012) | uniform 0-5,000 jitter (ws-reconnect-policy.ts:60) | 0-5 s + as above | by design |
| Half-open socket (no `onclose`) | stale watchdog 45,000 checked every 10,000 (ws.ts:1410-1412). Room bars stop; trade frames stop too, so the 5 s bar-silence fold fallback (slb:220) does not help | **45-55 s frozen live edge** | a shorter silence check for viewed rooms (heartbeat is 1 s) |
| Multiple charts | One TV widget (persistent). Bot position mini charts use lightweight-charts with 1 POST per minute (position-mini-chart-store.ts:54). Board warm queue runs up to 8 candle warms at once, each SOL + USD (wsch:49), sharing the link and the 429 backoff gate with the terminal (df:3622-3625) | contention only | warm USD (W1) |
| Hover then click | intent warm (queue), floor prewarm after 120 rest (wsch:505), offscreen prerender ladder 280/750/1,600 (wsch:554). The warm fills the cache only after SOL + min(USD, 1.5 s). A click **during** the warm joins it (no extra USD read, pc:3093-3110); a click **after** it hits H6 and pays a new USD read | hover lead ≥ R + delta gives an instant preview | H6 makes a finished warm slower than a joined one |

---

## 5. Telemetry that reaches the server, and gaps

### 5.1 What exists

| Signal | Content | Gate | Label |
|---|---|---|---|
| `POST /telemetry/realtime` (RtReport, every 60 s, ≤ 2/min/tab) | `events` and `latency` per hop `client_received` / `client_applied` / `client_rendered` per label (`room_bar` merges `bar`, `live_bars`, `bar_reset`, `bar_patch`; `candle_lane` for socket candle reads); `longtasks` histograms by closed attribution bucket; `ingest_to_applied` (trades rows only); `network`; `connection`; `stalls`; `room_silence`; `rehydrate.candles`; `room_lifecycle` (ack latency, first frame per kind, terminal_open outcome; st-api ignores it per docs) | `VITE_RT_TELEMETRY` "1"/"true" (prod UNKNOWN) | CODE (rt:96-161, rt:1640-1656, realtime-telemetry-labels.ts:532-535) |
| `client_rendered` | socket receive to the **parent window's** next rAF, one pending sample per label. It does not prove TradingView painted (TV draws in its iframe) | same | CODE / INFERRED |
| `client_applied` for `room_bar` | receive to all listeners returned; includes the synchronous `onTick` call | same | CODE |
| Long tasks | LoAF (else `longtask`) observer, terminal surface only, attributed to `charting-library` / `terminal-chart` / `render` / … | RT reporter on, or `VITE_PULSE_DIAG` | CODE (realtime-telemetry-reporter.ts:192-230, pulse-diag.ts:161-175). Whether LoAF entries carry iframe script attribution: UNKNOWN |
| App Insights RUM fetch tracking | `/candles`, `/open`, `unit=usd` durations at 20% sampling | `VITE_APPINSIGHTS_CONNECTION_STRING` (prod UNKNOWN) | CODE (C-frontend §4) |
| GlitchTip | OHLCV and continuity violations, rate-limited | always | CODE |

### 5.2 Local only (never sent)

`__tvChartPerf()` (`tvchart:*` marks: `view:swap-start`, `view:swap-done`, `datafeed:resolve-*`, `host:construct-*`), `__chartFirstPaint` (catch-up count and `catchUpMsMax`, fpt:384-387), `__chartServerBars` (resets, swaps), `perf-span` `pulse:*` measures (only with pulse diag), `__rt()`.

### 5.3 Missing to measure chart open and render latency off-box

1. Click (or route enter) to preview paint, and click to TV `onDataLoaded` for this mint. Two timestamps per open.
2. Per-open stage durations: seed wait, USD wait (hit and miss), top-up, floor wait, rate wait, supply re-swap yes/no, retries.
3. Open class: persistent vs per-mount, preboot hit, warmed vs joined vs cold, resolution, currency.
4. Catch-up duration (paint to live edge moving). Exists locally only.
5. Cover ceiling hits (6 s) and watchdog verdicts.
6. TV paint time after `onTick` (needs a probe inside the iframe; the parent rAF is a proxy).
7. React render waves per second on the terminal and their duration (no Profiler hook in prod).
8. Interaction latency (INP or event timing) for unit toggle, timeframe switch, token switch. No `web-vitals` and no event-timing observer in src.
9. Browser-side RTT to the candle API per request kind (only `network` from the browser API, not per route).
10. Server side: the backend reads `room_lifecycle` nowhere (docs), so even the existing cold-open numbers are dropped.

---

## 6. Ranked list

### 6.1 Avoidable browser delays (largest first, ESTIMATE)

| Rank | Delay | Where | Size per occurrence | Occurs on |
|---|---|---|---|---|
| 1 | USD re-ask awaited on a covered 1S hit (H6) | pc:3085 | R, cap 1.5 s | warm 1S open, token switch, unit toggle, 1S interval switch, every rebuild, supply re-swap |
| 2 | Count top-up serial after the window | df:4643-4663 | R + USD delta, cap 1.5 s | every sub-minute open and rebuild |
| 3 | Supply re-swap second getBars | surf:220-260 | 2R | opens where supply was unknown at first render |
| 4 | USD wait in SOL mode (all paths) | pc:2146-2167, cp:388-414, pc:3201 | up to 1.5 s each | every SOL-mode read |
| 5 | Catch-up read with USD before the live edge moves | df:8189-8239 | R + up to 1.5 s | every open and token switch |
| 6 | Half-open socket detection | ws.ts:1410-1412 | 45-55 s | rare network faults |
| 7 | Unit toggle rebuild through the network | tvc:1756, pc:3085 | ≈ 2R at 1S | every toggle at sub-minute |
| 8 | `/open` started after the chart commits | tvc:651-663 | one commit | every cold open |
| 9 | Scroll-back windows wider than 2,000 buckets | df:4258-4268 | failed USD read (396) | tens a day (E1) |

### 6.2 Main-thread costs (largest first)

| Rank | Cost | Label |
|---|---|---|
| 1 | TV library parse/compile and iframe boot (once per session in persistent mode) | ESTIMATE |
| 2 | React wave per price change across the non-memo chart subtree and every `useTokenView` consumer, up to 60/s | INFERRED |
| 3 | TV repaint per `onTick`, unbatched, also while the tab is hidden (L4) | INFERRED |
| 4 | Up to 14 duplicate `pulse_event` listeners and rAFs per trade frame (one per `useTokenView` instance) | CODE |
| 5 | Layout-settle watch reads layout across the iframe every frame, up to 400 ms per open | CODE |
| 6 | Per-frame small allocations (`heldTrades.filter`, catch-up buffer spread) | CODE, small |

No localStorage writes and no console logging on the live hot path (CODE).

---

## 7. Open questions

* Prod values of `VITE_PERSISTENT_CHART`, `VITE_RT_TELEMETRY`, `VITE_WS_CANDLES_LANE`, `VITE_WS_VISIBILITY`, `VITE_APPINSIGHTS_CONNECTION_STRING` (Vercel env, not read).
* How often the supply re-swap fires on board clicks (depends on whether the token view or snapshot cache holds `total_supply` at first render).
* TV's internal time from `onResult` to paint, and from `onTick` to paint.
* Real R from users' browsers today; the 400-600 ms figures are August code comments.
