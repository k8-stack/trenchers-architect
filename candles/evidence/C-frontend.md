# Lane C: frontend candle path (trenchers_fe eb0431013, Vercel prod)

Read-only. Code read with `git show eb0431013:<path>` only. No prod queries.
Labels: CONFIRMED-CODE (CC), INFERRED (INF), ESTIMATE (EST), UNKNOWN (UNK).

Path short names:

| Short | Path |
|---|---|
| pc | src/lib/tradingview/pulse-candles.ts (3,576 lines) |
| df | src/lib/tradingview/trenchers-datafeed.ts (8,923 lines; `subscribeBars` is df:6186-8893) |
| cwh | src/lib/tradingview/candle-window-hit.ts |
| cp | src/lib/tradingview/candle-page.ts |
| hf | src/lib/tradingview/terminal-history-floor.ts |
| op | src/lib/terminal-open-prefetch.ts |
| tvc | src/components/terminal/tradingview-chart.tsx |
| ip | src/components/terminal/terminal-chart-instant-preview.tsx |
| wsch | src/lib/tradingview/terminal-chart-warm-scheduler.ts |
| wq | src/lib/tradingview/terminal-chart-warm-queue.ts |
| ptc | src/lib/tradingview/preload-terminal-chart.ts |
| slb | src/lib/tradingview/server-live-bar.ts |
| tr | src/lib/terminal-room.ts |
| rt / rtl / rtr | src/lib/realtime-telemetry.ts / -labels.ts / -reporter.ts |

Line numbers from 32-phase2-frontend-code.md (written at f9308dd92) were re-checked. The pc numbers moved by about +4: `usdAskedFor` pc:732-749 (match at pc:740), `enrichCachedUsd` pc:791-829, `awaitCachedUsd` pc:832-852, `startCandleFetch` pc:2083-2291, `refetchFrom` pc:3061, the covered-hit USD wait pc:3085-3087.

---

## 0. Answer first

1. **H6 is still live in prod (CC).** Every covered cache hit at 1S re-asks the whole 1,500-bucket USD window. It also **waits up to 1.5 s for that answer before getBars returns** (pc:3085-3086, pc:848). So a warmed 1S open, a unit toggle, an interval switch back and every rebuild pay up to 1.5 s of redundant latency.
2. **New: the USD companion ignores the display unit (CC).** None of the USD call sites take a currency (pc:2146-2156, pc:3085, pc:2533, pc:874, cp:391-397). A user in SOL mode pays every USD read and every 1.5 s USD wait, and never draws the legs (pc:461).
3. **New: more hidden USD reads on each 1S open (CC).**
   * The floor probe (`res=60&from=0`, about 28 days) goes through `fetchTerminalCandles` and sends its own USD companion (hf:387).
   * The count-mode first-paint top-up (1S/5S/15S/30S) sends SOL + USD for each page (cp:388-397, cp:696-760).
   * The live-edge catch-up tail read (`fetchTerminalCandlesFresh` -> `startCandleFetch`, pc:3201-3205) sends SOL + USD. It repeats every 1 s for up to 15 s on a new or empty room.
4. **A cold 1S open costs about 7-10 candle-route requests, and 3-6 of them are USD (code-derived, §3).** A 1m open costs about 5-6.
5. **F-198 is mostly fixed, not fully (CC).** Bars that carry trade-time legs draw them (pc:461-473). Bars without legs still convert at one series pin rate (df:3250-3281), and so does the live edge (L9). Bars lack legs when they are older than `usd_from`, when they come from a late count page (dropped for good for that paint, cp:409-414), from a late reset probe (`withUsdLegs`, pc:856-864), from a live fold, or from a poll-changed bar (`carryUsd` pc:607-610). There is also a hard-coded seed rate of 150 (df:3141), used only when no real rate exists after a 500 ms wait (df:3323-3340).
6. **Biggest correctness gaps on the live side (from the fork, CC):**
   * L1: provisional bars are never re-settled if the tab was hidden or parked in the first 95 s.
   * L2: a late network answer can overwrite a newer `bar_patch` in the cache.
   * L3: recovery after a reconnect runs only in server mode.
   * L6: every swap or refresh drops the cache of every resolution of the mint.
7. **Telemetry about charts is thin (CC).** There are no PostHog or Mixpanel chart or ws events. The only off-box chart signal is the `/telemetry/realtime` report, and only when `VITE_RT_TELEMETRY` is on (its prod value is UNK). That report holds `candle_lane` and one merged `room_bar` label. There is no first-paint time, no per-request count, and no warm/open/reset or usd/sol split.

---

## 1. Timelines

### 1.1 Open a 1S chart (default USD market cap, cold)

| # | Step | Evidence | Label |
|---|---|---|---|
| 1 | The chart mounts with `currencyChoice = "usd"`. This is React state and is not persisted. | tvc:468 | CC |
| 2 | An effect fires the coalesced `/open` (window + snapshot + trades + status). It is skipped when the canonical window is already cached or in flight. | tvc:651-663, op:192-247, op:312 | CC |
| 3 | The window is registered as a pending seed. | op:236-246, pc:2585 | CC |
| 4 | The instant preview (cover) fetches the canonical window itself. It always draws `DEFAULT_DISPLAY_MODE` (USD market cap). | ip:354-365, ip:377 | CC |
| 5 | TV calls `resolveSymbol`. It answers synchronously when the meta mint matches. Otherwise it waits up to 1.5 s. | df:5998-6001, df:6034, df:2333 | CC |
| 6 | TV calls `getBars(firstDataRequest)`. The supersession gate runs, then `deliverBars`. | df:6109-6184, df:3698 | CC |
| 7 | Marks are primed in a microtask, after the candle request reaches the wire (global marks, wallet marks, agent trades). | df:3658-3696, df:3786-3793 | CC |
| 8 | The canonical window (1,500 buckets, `to` = ceil(now)) is fetched through `fetchCandlesWithFirstPaintRetry`, with retries at 1.2 s, 3 s and 8 s. | df:4253-4258, df:4569-4573, df:3564-3566, pc:1235-1240 | CC |
| 9 | `fetchTerminalCandles` waits up to 700 ms for the pending `/open` seed. | pc:2890-2898, pc:2583 | CC |
| 9a | If the seed lands in time: `seedTerminalCandleWindow` merges it and starts USD read #1 for the /open window. | pc:2507-2535 | CC |
| 9b | The covered hit then calls `awaitCachedUsd(from, to)`. When the getBars `to` is at least 1 s past the seed `to`, the memo misses and USD read #2 goes out. getBars waits up to 1.5 s for it. | pc:3085-3086, pc:740 | CC (the miss is INF) |
| 9c | If `/open` is slower than 700 ms, `startCandleFetch` sends SOL + USD in parallel. The SOL answer then waits up to 1.5 s more for USD, after SOL lands. | pc:2146-2167 | CC |
| 10 | The floor probe runs at the same time: `fetchTerminalCandles(res=60, from=0, to=canonFrom)` = SOL + USD (memo 5 min). | df:4578-4582, hf:387-391, hf:137 | CC |
| 11 | The pin is taken for the series: the freshest real rate (the served `sol_usd` while younger than 30 s, else the polled one). With no real rate at all, it waits 500 ms, then uses the seed rate of 150. | df:4596-4622, df:3208-3218, df:3141, df:3323 | CC |
| 12 | Count top-up (res < 60 s, window under 300 bars): `collectCandlesBefore` page(s), SOL + USD each, within a 1.5 s budget. | df:4643-4663, cp:79-82, cp:696-760, cp:646 | CC |
| 13 | Bars are converted (legs when present, else SOL x pin), checked for continuity, sliced, and given to TV. A sparse first answer is sent with `noData:true` so TV paints it. | df:4850-4880, df:4941-5017, pc:437-481 | CC |
| 14 | `subscribeBars` registers the room listener and starts the catch-up. A tail read (SOL + USD) runs right away, then every 1 s until the room bars meet the read. Room bars are buffered (600 max) and trades held (2,000 max). | df:6186, df:7745, df:8189-8275, df:8638-8683, pc:3201 | CC |
| 15 | The first drawable room bar calls `promoteToServer`. The 2 s poll stops. Settle reads (lane, SOL only) run at t=0 and every 20 s until the newest painted bucket is older than 95 s. | df:8105-8144, slb:276 | CC |
| 16 | Steady state: each `live_bars` frame goes `drawServerBar` -> `onTick`. Older buckets go to compare-then-reset. | df:8737-8746, df:7618-7670 | CC |

### 1.2 Switch 1S -> 1m

| # | Step | Evidence | Label |
|---|---|---|---|
| 1 | `unsubscribeBars(old)`. Owed resets are carried by the old series id. | df:8893-8919, df:7449-7454 | CC |
| 2 | `getBars(60)`. The (mint, 60) segment is cached when it was warmed or opened before. Otherwise there is a cold SOL + USD read. | pc:2907-3092 | CC |
| 3 | The floor probe memo answers (5 min TTL), so no request. | hf:234 | INF |
| 4 | There is no count top-up at 1m. The deep-history prefetch fires after 600 ms: one window below, SOL + USD, `warm=1`. | df:5056-5075, df:766-872 | CC |
| 5 | At 1m the canonical `to` changes only once per minute, so the USD memo hits inside the minute. | pc:891-900, pc:740 | CC |
| 6 | `subscribeBars(new)` starts a new `LiveBarSequence` and a new catch-up (SOL + USD). | df:8539 | CC |
| 7 | In-flight old reads are ignored by the draw paths through series-id and `catchingUp` checks. They still merge into the cache. | df:8014, df:8241, pc:1457 | CC |

### 1.3 Toggle USD <-> SOL

| # | Step | Evidence | Label |
|---|---|---|---|
| 1 | `setCurrencyMode` changes the symbol id, then `setSymbol`. | tvc:2379, tvc:1039, tvc:1756-1760 | CC |
| 2 | The old series goes quiet at once through the series-id guards. | df:7817, df:7873, df:7620 | CC |
| 3 | `getBars` gets a covered hit on the same (mint,res) cache, since the key has no currency. At 1S it still sends a full-window USD read and waits up to 1.5 s, **even when switching TO SOL**. | pc:3085, pc:2879 | CC |
| 4 | At 1S the count top-up runs again: the page memo is keyed on `to` = seam, which moves every second. | cp:340, cp:722 | INF |
| 5 | A new subscription means a new catch-up read (SOL + USD). | df:7745 | CC |

### 1.4 Switch token A -> B

| # | Step | Evidence | Label |
|---|---|---|---|
| 1 | `setExpectedTerminalChartMint(B)`, then `resetData()`. The old mint's re-request is answered `[] noData`. | tvc:1514, tvc:1592-1598, df:6133-6141 | CC |
| 2 | `setSymbol` runs. Stale callbacks are dropped by the swap generation. | tvc:1648-1653, tvc:1755 | CC |
| 3 | Room A is released and room B acquired. | use-terminal-room.ts:92-150 | CC |
| 4 | `/open(B)` runs unless warmed. If the meta has not caught up, `getBars(B)` waits up to 1.5 s, then the gate is checked again. | df:6144-6167 | CC |
| 5 | The cover redraws in USD market cap **even when the mounted chart is in SOL**. TV then paints SOL, so the values and axis jump. | ip:377, tvc:468 | CC (the visual jump is INF) |
| 6 | A new or empty room B (WS-004) makes the catch-up read every 1 s for 15 s, then every 2 s, then with backoff. Each read is SOL + USD. | df:8194-8215 | CC |

### 1.5 Background the tab, return

| # | Step | Evidence | Label |
|---|---|---|---|
| 1 | `VITE_WS_VISIBILITY` defaults OFF. Its prod value is UNK. If it is off, the server keeps sending frames. | env.ts:350 | CC / UNK |
| 2 | Room bars are still drawn while hidden (no hidden gate). | df:7618-7670, df:7480-7522 | CC |
| 3 | Skipped while hidden: the resync and settle reads (df:7950), the catch-up (df:8220-8226), the rate redraw (df:8324), the patch flush (df:8393), the painted repair (df:6396-6399), and reset reads, which stay owed (df:7011-7014). | as listed | CC |
| 4 | Board warm publishes nothing while hidden. | wsch:178, wsch:223-252 | CC |
| 5 | On return, `onVisible` calls `resync()`, which is a no-op in server mode. Owed resets and flushes fire within about 1 s. A socket silent for more than 35 s leads to `notifyResume("wake")` and the seq-proof path. | df:8833-8838, df:7937, ws.ts:3416-3420 | CC |
| 6 | If the server suppressed frames: the next frame shows a seq gap, which triggers a reset probe from screen start. Until the swap lands, the hidden stretch is a hole. | df:8751-8752, df:6832-6860 | INF |

### 1.6 Reconnect

| # | Step | Evidence | Label |
|---|---|---|---|
| 1 | Status `open` after a drop leads to `awaitSeqProof("reconnect")`, **only in server mode**. | df:8557-8560 | CC |
| 2 | The cursor is kept across connections. The next frame decides: ok means no read; gap or epoch means a reset read from screen start (up to 3 x 2,000-bucket windows, SOL + USD); nothing within 5 s means one read. | df:8540-8567, df:6832-6860 | CC |
| 3 | In fold mode or during catch-up there is no reconnect read. Only the last-2-bucket resync runs, widened once per 30 s to the settle mark. | df:7951-8007, pc:3062-3075 | CC |

### 1.7 Page refresh

| # | Step | Evidence | Label |
|---|---|---|---|
| 1 | Up to 400 bars of the last terminal window are restored from localStorage when at most 90 s old, keeping their real fetch time. The seed starts a USD enrich unless every bar already has legs. | terminal-candle-persist.ts:16-24, :134-210; pc:2533 | CC |
| 2 | A busy 1S token restores fewer than 1,500 s of bars. Then `seg.from > canonical from`, so it is not covered and a full read runs anyway. | cwh:209-210 | INF |

---

## 2. Issue list

Severity order is mine: user-visible correctness first, then latency, then load.

| # | Problem | Mechanism | Evidence | User impact | Risk | Conf | Fix shape | Deterministic repro |
|---|---|---|---|---|---|---|---|---|
| C1 | 1S covered hits re-ask the full USD window and **block up to 1.5 s** on it (H6) | memo needs `e.to >= to`; at 1S `to` moves every second; the hit awaits `enrichCachedUsd` with a 1.5 s cap | pc:740, pc:3085-3087, pc:845-850 | warmed opens, toggles, switch-backs and rebuilds are slow; duplicate ClickHouse USD reads | slow | High (CC) | ask USD only for missing settled buckets; never block a hit that already holds legs | Warm a 1S token, wait 2 s, open; DevTools shows a `unit=usd` request, and getBars `onResult` comes after it |
| C2 | USD companion sent in SOL mode | no currency argument on any companion path | pc:2146, pc:3085, pc:2533, pc:874, cp:391 | SOL users pay USD reads and the 1.5 s waits for legs they never draw (pc:461) | slow / cost | High | pass the display currency to the fetch; skip USD unless currency is usd | Toggle SOL, switch interval, count `unit=usd` requests |
| C3 | Floor probe sends a 28-day `res=60` USD read | probe uses `fetchTerminalCandles`, not lane, not warm | hf:387-391, pc:2146 | one wasted wide USD read per mint per 5 min, on every first open and hover prewarm | cost | High | read the floor with a SOL-only, no-companion call | Open a fresh mint; see `res=60&from=0&...&unit=usd` |
| C4 | Count top-up pages send SOL + USD, are not cached, and a late USD answer is dropped for good | page is not cached; memo keyed on a moving `to`; `usdLegsWithin` 1.5 s | cp:388-414, cp:282, cp:340, cp:722 | each 1S first request and each rebuild of a sparse token re-pages; a late page draws SOL x pin with no repair | cost / wrong (small) | High (CC), memo miss INF | cache pages into the segment; key the memo on a bucket-aligned seam | Open a sparse 1S token twice 2 s apart; two identical page pairs |
| C5 | Catch-up tail read sends USD and repeats every 1 s on empty rooms | `fetchTerminalCandlesFresh` -> `startCandleFetch` (non-lane) | pc:3201-3205, df:8189-8239 | new tokens: about 15 SOL + 15 USD reads in the first 15 s per viewer | cost | High | send the catch-up with lane semantics (no companion) or stop when the room is quiet | Open a token with no recent trades; count requests for 20 s |
| C6 | Instant preview always draws USD market cap | hard-coded `DEFAULT_DISPLAY_MODE` | ip:377 | a SOL user switching tokens sees USD values, then a jump to SOL | flicker | High (CC), visual INF | pass the chart's currency and value mode to the cover | Toggle SOL, switch token, record the screen |
| C7 | Legless bars convert at one series pin (F-198 residual) | pin = freshest rate at series start; live edge = live rate; carried live bars are rescaled to the pin | df:3250-3281, pc:461-473, pc:1131-1138, df:3060-3078 | old bars (before `usd_from`) at 1h/1D, late-companion pages, and live-formed buckets are off by the SOL move | wrong | High (CC); size depends on `usd_from` (UNK) | send `usd` on room bars and pages; add a per-bucket `sol_usd` for pre-`usd_from` history | 1D USD chart of a 30-day-old token; compare an early bar against the backend `unit=usd` answer |
| C8 | Seed rate of 150 | used when no served and no polled rate exists after 500 ms | df:3141, df:3323-3340, df:4600-4606 | rare first paint about 25% off at SOL ~$120, repainted later | wrong (brief) | Medium | block on the rate, or draw SOL until the rate lands | Block `/price/sol` and strip `sol_usd`; open |
| L1 | Provisional bars not re-settled after hide or park in the first 95 s | settle ticks return early while hidden; the timer stops by age; `onVisible` is a no-op in server mode | df:8115-8121, df:7937-7950, df:8833-8836 | a bar painted before it settled keeps a missing late fill | stale / wrong | High (CC) | run one settle read on visible; stop the timer only after a read actually ran | Open 1S, hide within 2 s, return after 120 s; no settle reads |
| L2 | A late network answer overwrites newer patched cache buckets | `mergeNetworkAnswer` has no request-time vs patch-time order | pc:1457-1500, df:8486-8497 | the next rebuild paints pre-patch values | wrong / flicker | Medium (INF on screen) | stamp patched buckets; refuse an older `requestedAtMs` | Throttle the network, send a `bar_patch` while a read is in flight, toggle unit |
| L3 | Reconnect recovery only in server mode | `awaitSeqProof` returns unless `serverMode` | df:8557-8558 | fold mode (quiet/new rooms) loses buckets formed during an outage | missing | Medium | one screen-start probe on reconnect in every mode | Force fold mode, drop the network 3 min, reconnect, diff against a fresh load |
| L5 | Hidden suppression -> hole, then full swap | gap then reset from screen start | df:8737-8752, df:6832-6860 | visible hole and a rebuild flash after return | missing / flicker | Medium; flag UNK | enter catch-up on visible | Build with `VITE_WS_VISIBILITY=1`, hide 60 s, return |
| L6 | Every swap or refresh drops all resolutions of the mint | `invalidateTerminalCandleCache(mint)` | pc:3533-3537, global-refresh.ts:88-91 | interval switches after any heal are cold; a global refresh wipes every open terminal at once | slow | High | invalidate only the healed range at that resolution | Trigger a differing `bar_reset`, switch to a warmed 1m; fresh read |
| L7 | Any `bar_patch` during catch-up forces a read | `catchingUp` path schedules a reset | df:8456-8461 | an extra SOL + USD read per busy open | cost | High | buffer patches like live bars | Busy 1S open; reset reasons in `__chartServerBars()` |
| L8 | USD-mode closed-bar patch -> reset read, plus up to 2 rereads | `usdPatches` -> `bar_reset`, `needsFreshUsd` | df:8447-8453, df:8406-8408, df:7099-7149 | about 1 probe per 30 s per series on corrected tokens | cost / slow | High | ship trade-time USD in `bar_patch` | Compare reset counts in USD vs SOL on the same token |
| L10 | 2 s fold resync has no in-flight guard | `setInterval` regardless of outstanding reads | df:8086-8091 | overlapping, out-of-order answers into the cache | stale (cache) | Medium | skip the tick while one is in flight | 3 s RTT throttle in fold mode; concurrent lane reads |
| W1 | Board warm re-asks USD on every republish (prior 32 §3.1, re-verified) | `replaceScope` re-queues every row with no cached skip; a warm covered hit still reaches `awaitCachedUsd`; the USD URL has no `warm=1` | wq:89-134, pc:3085, pc:813 | the largest USD volume source; about one USD read per row per queue pass | cost | High (CC), rate INF | skip the companion on warm | Trenches board open 60 s; count `unit=usd` without `warm` |
| P1 | Chart React tree re-renders per trade frame | `price_usd` is patched per rAF and passed to a non-memoized 2,623-line chart and 9 controllers | use-token-view.ts:423-450, terminal-chart-panel.tsx:145,185,709 | up to 60 renders/s on busy tokens; main-thread contention with TV | perf | INF (count), CC (wiring) | read the price from a ref or store; memo the chart | React Profiler on a busy 1S token |
| P2 | Correcting any closed bar = full series rebuild | TV `onTick` touches only the newest bar; others need `resetData` | df:7373, bar-patch.ts:26, series-reset-governor.ts:30 | flash, up to 12 per min per series; each rebuild re-enters getBars (so C1 and C4 apply again) | flicker | CC; frequency UNK | keep the gating; count rebuilds off-box | `__chartServerBars().swaps` on a reset-heavy mint |
| L4 | Hidden tab still feeds TV every frame | no hidden gate in draw | df:7618-7670 | background CPU and battery | perf | High | buffer while hidden | perf profile with the tab hidden |

Checked and OK (CC): stale token-switch callbacks (tvc:1648); old-mint history (df:6133-6157); overlapping swap order (pc:3506-3532); duplicate frames (df:8590); out-of-order trades inside a bucket (df:7823-7840); teardown (df:8788-8815, df:8893-8919); owed corrections carried across resubscribe (df:7419-7430); bounded caches (MAX_CACHED_SEGMENTS pc:1676, series ledgers 256 df:3013-3021). I found no `setData`-per-frame and no unbounded maps.

---

## 3. Requests per open and per minute (code-derived, candle routes only)

Counts are HTTP requests to `/terminal/{mint}/candles` (and `?unit=usd`, `?limit=` pages) plus `/open`. Marks (1-3) and `/status` are excluded. "Typical" assumes a live token whose 1S window holds fewer than 300 bars (df:4546-4549 says 1-37 bars on most opens), the floor memo cold, and the room live.

### 3.1 Per open

| Case | /open | Canonical SOL | Canonical USD | Floor probe (res=60) | Count top-up page | Catch-up tail | Deep prefetch | Total (USD) | Label |
|---|---|---|---|---|---|---|---|---|---|
| 1S USD, cold, /open < 700 ms | 1 | 0 | 1-2 (seed enrich + hit re-ask) | 1 SOL + 1 USD | 1 SOL + 1 USD (1+ pages) | 1-2 SOL + 1-2 USD | 0 | 7-10 (3-6) | CC paths, counts EST |
| 1S USD, cold, /open > 700 ms | 1 | 1 | 1 (+0-1) | 2 | 2 | 2-4 | 0 | 9-11 (4-6) | EST |
| 1S SOL, cold | same as 1S USD; no unit gate | | | | | | | 7-10 (3-6) | CC |
| 1S, warmed board row | 0 (skipped, op:213-216) | 0 | 1 (hit re-ask) | 0-2 (hover prewarm memo) | 2 | 2-4 | 0 | 5-9 (2-4) | EST |
| 1S, new/empty room | as cold | | | | | about 15 SOL + 15 USD in 15 s, then 1 per 2 s | | 35+ in first 30 s | CC cadence, EST count |
| 1m, cold | 1 | 0-1 | 1 | 2 (or 0 by memo) | 0 | 2-4 | 1 SOL + 1 USD | 5-8 (2-4) | EST |
| Interval switch to a cached rung (1S) | 0 | 0 | 1 | 0 | 2 | 2-4 | 0 | 5-7 | EST |
| Interval switch to a cached rung (1m) | 0 | 0 | 0 (memo hit inside the minute) | 0 | 0 | 2-4 | 0-2 | 2-6 | EST |
| Unit toggle at 1S | 0 | 0 | 1 | 0 | 2 | 2-4 | 0 | 5-7 | EST |
| Unit toggle at 1m | 0 | 0 | 0 | 0 | 0 | 2-4 | 0 | 2-4 | EST |
| Token switch | as a fresh open of B | | | | | | | | CC |

### 3.2 Per minute, one open chart, tab visible

| Phase | 1S | 1m | Legs | Evidence |
|---|---|---|---|---|
| First 95 s, server mode | settle reads at t=0, 20, 40, 60, 80 s = about 3/min | same | SOL lane, no USD | df:8105-8121 |
| Fold mode (no room bars) | 30/min | 30/min | SOL lane (socket when `VITE_WS_CANDLES_LANE` is on), plus the once-per-30 s wide reconcile | df:8086-8091, pc:3062-3075 |
| Steady server mode, no corrections | 0 | 0 | none | INF |
| Each `bar_patch` flush rebuild (at most 2/min) | getBars covered hit: 1 USD + 2 page reads = 3 per rebuild, so up to 6/min | 0-1 | USD + page SOL/USD | bar-patch.ts:26, pc:3085, cp:696 |
| USD-mode closed-bar patch | up to 12 probes/min max, each SOL + USD with 1-3 windows, plus swap reads, plus up to 2 rereads | same | SOL + USD | slb:256, df:7006-7381 |
| Rate drift repaint | at most 1 per 5 min (1% drift) | same | as a rebuild | df:3367-3380, pc:1061-1069 |
| Board warm on the same tab (1S rows) | about 1 USD per row per queue pass (EST every 2-14 s per row); SOL once per 30 s per row | 1m rows: USD memo hits inside the minute | USD without `warm=1` | wq:89-134, wsch:120, wsch:171 |
| Position mini charts | 1 POST batch/min per visible card set | | `/terminal/candles/mini` | position-mini-chart-store.ts:54 |

Tab hidden: 0 history reads (the chart, warm and catch-up all stop). Room frames are still drawn (L4).

---

## 4. FE telemetry about charts and ws

| Channel | Event / field | Trigger | Where | Notes |
|---|---|---|---|---|
| st-api `POST {VITE_API_BASE_URL}/telemetry/realtime` | RtReport each 60 s: `env`, `surface`, `events[hop][label]`, `latency[hop][label]`, `anomalies`, `connection[event][reason]`, `stalls[stream][reason]`, `room_silence`, `clock_offset`, `ingest_to_applied`, `rehydrate[stream][outcome]`, `longtasks`, `network`, `delivery_class`, `worst_tokens{mint,stream,silence_seconds,anomalies}`, `anomaly_details`, `room_lifecycle{subscribe, ack_latency, first_frame{trades,bar,stats}, state_seconds, terminal_open{ok,failed,skipped,none}}` | 60 s, on surface change, beacon on unload | rt:96-161, rtr:31, rtr:272-276 | only when `VITE_RT_TELEMETRY` is on (rt:1648; prod value UNK); at most 2 posts/min/tab (rtr:48) |
| same | label `candle_lane`: hops `client_received` (ws.ts:3150), `client_applied`, render sample | each lane poll answered over the socket | pc:2220-2225 | the only per-candle-read signal, and only for the lane |
| same | label `room_bar`: `bar`, `live_bars`, `bar_reset`, `bar_patch` merged into one label | each room bar frame | rtl:301-311, rtl:600-604 | cannot split patch or reset rates |
| same | `rehydrate.candles` ok / failed / dropped_inflight | chart refresh resetData, global refresh | tvc:1328, tvc:1363, tvc:1369, global-refresh.ts:92 | |
| server Prometheus from these reports | `rt_client_*`, `rt_client_reports_total{outcome}`, `rt_client_ingest_to_applied_seconds_*{env,surface}`, `rt_client_anomaly_details_total{detail}` | | docs/realtime-telemetry.md:175, 219, 369, 463 | INF from docs; the backend lane must confirm. Per the doc, `room_lifecycle` is ignored server-side (doc 583-593) |
| GlitchTip | `candle ohlcv violation` (fingerprint `candle_ohlcv_violation`); tags `error_class=candle_ohlcv`, `ohlcv_reason`, `ohlcv_source` (history/page/live_frame/live_fold/catch_up), `candle_res`; extra mint, res, bar_time | bar breaks OHLCV | ohlcv-guard.ts:150-172 | 1 per 15 s, 20 per session, dedup |
| GlitchTip | `candle continuity mismatch` (`candle_continuity_mismatch`); tags `candle_kind` (gap/legacy_region/bridged), `candle_res`, `candle_source`; extra rel_diff | open off the previous close | candle-continuity.ts:549-575 | 1 per 15 s per kind, 20 per kind per session |
| App Insights RUM | auto fetch dependency tracking (would include `/candles`, `unit=usd`, `/open`) | every fetch | app-insights.ts:56, :71-127 | 20% sampling; only with `VITE_APPINSIGHTS_CONNECTION_STRING` (prod UNK; memory says backend AI is dead since 09-16) |
| PostHog / Mixpanel | **no chart, candle or ws events** (`perf:*`, `ws:feed_*` removed 2026-09-17) | | analytics.ts:475-545 | |
| Local only | `__tvChartPerf()` marks (resolve-sync/wait, superseded-empty, repaint, server-bar-reset, bar-patch-flush, cover-ceiling); `__chartServerBars` (resets by reason, swaps, visibleReloads); `__chartFirstPaint`; `__chartOhlcvGuard`; `__chartContinuity`; `__rt()` | DevTools | chart-perf.ts:28-75, slb:420-466, first-paint-truth.ts:380-422 | never sent |

Gaps: no off-box open-to-first-paint time; no per-request count by caller (warm/open/reset/catch-up), unit or cache hit; patch, reset and swap rates are not separable; the backend logs no `warm` flag on USD reads (pc:813 sends none).

---

## 5. Open questions for other lanes

* `usd_from` coverage per mint (backend): this sets how much of history still converts at the pin (C7).
* Whether empty heartbeats advance `bar_seq` (one lost heartbeat would cost a probe).
* Prod values of `VITE_WS_VISIBILITY`, `VITE_RT_TELEMETRY`, `VITE_APPINSIGHTS_CONNECTION_STRING`, `VITE_WS_CANDLES_LANE` (Vercel env, not read).
* The backend split of `?unit=usd` reads by window shape (1,500 x 1 s vs `res=60&from=0` vs `limit=` pages) would confirm C1, C3 and C4 in the field.
