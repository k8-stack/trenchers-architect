# L3: Frontend and network latency trace (TrenchersAI web app)

- **Date:** 2026-09-15
- **Source:** `[fe:origin/main]` @ `857c3c9a` (Merge PR #5154). This is a static code trace; nothing was run. The ms figures come from constants and from measurements the authors wrote into code comments. Estimates are marked "est."
- **Cite form:** `path:line` below means `[fe:origin/main] src/<path>:line` unless a full path is given.
- **Method:** three parallel traces, board/WS (Part A), terminal (Part B) and trade path (Part C), plus a global timer inventory (§0). The parts are appended verbatim below as appendices.

**Correction to `FRONTEND-WEIGHT-AUDIT.md` (2026-08-07):**
- `VITE_WS_PULSE_VIEWPORT` and `VITE_WS_DISCOVER_SCOPE` now default to on (`lib/env.ts:328,362`). `VITE_WS_DEFLATE` still defaults to off (`env.ts:310`).
- `query-client` now has a 60 s sweep with 5 min / 30 min TTLs (`lib/query-client.ts:54-56`).
- The client-side 200 ms re-sort and the `hotkeyRowIndex` memo break are gone.
- The query layer is a custom `lib/query-client.ts`, not react-query or SWR. `refetchInterval` is a plain `setInterval` (`query-client.ts:801`).

---

## Top 10 FE-side contributors (ranked by user-visible impact)

| # | Contributor | Delay users see | Cite | Fix |
|---|---|---|---|---|
| 1 | **Board/Discover/navbar quick-buy has no warm prepare.** Every click pays a live `/trade/swap/prepare` to Frankfurt. On the terminal the same Buy is ~5-20 ms. | ~388 ms at 199 ms RTT; 600-1,800 ms on a miss | `lib/trenches-quick-buy.ts:215`; `useWarmIntent` only at `components/terminal/terminal-trading-form.tsx:1065` | Arm the warm intent on hovered and top-N rows at the preset amount. Call `useWarmIntent` inside `useTerminalMarketSwap`. |
| 2 | **Every cold terminal open waits on the Frankfurt round trip**, plus serial fallbacks: 700 ms `/open` patience before `/snapshot`, a 700 ms candle seed wait and a ≤1,500 ms history-floor probe. | header 450-600 ms p50 (≥1.2 s when `/open` is slow); chart 0.5-2.2 s | `lib/terminal-open-prefetch.ts:277`; `hooks/use-terminal-snapshot.ts:21`; `lib/tradingview/pulse-candles.ts:1346`; `lib/tradingview/trenchers-datafeed.ts:2133` | Fire `/snapshot` in parallel at T0. Put `history_floor` in `/open`. Warm on pointerdown. Edge-cache the snapshot for 1-2 s. |
| 3 | **Privy signing whenever the session key is not enrolled.** Enrolment mounts only in the terminal trading form, so board-first and new users always hit Privy. | 229-1,009 ms per trade (12 s timeout, then blocking `/trade/swap` ~1,062 ms p50) | `lib/client-signed-swap.ts:700-730`; `terminal-trading-form.tsx:3232` | Mount `SessionWalletEnrolment` in the app shell after login. |
| 4 | **Row identity churn defeats `memo(TokenListRow)`.** Any MC/vol/tx change makes a new row object, and the ~220-node row fully re-renders. Worker→main also clones all 180 cards per flush. | est. 5-30 ms main-thread per tick, up to 10 Hz; causes click/scroll jank | `lib/row-equality.ts:27-29`; `store/trenches-store.ts:718-726`; `lib/pulse-plane-client.ts:720-734` | Treat live fields as volatile in equality (cells already come from live-mints). Post only diffs from the Worker. |
| 5 | **Pause-on-hover is on by default.** No inserts or reorders while the pointer rests on a column. This is the most direct "Axiom shows it, we don't" symptom. | unbounded while hovered | `stores/trenches-hotkeys-store.ts:33`; `hooks/use-column-feed-paused.ts:12-33` | Default off, or pause only over the buy button, or show an "N new" pill. |
| 6 | **First TradingView boot of a session:** 2.5 MB main bundle (22.6 MB library), 0.5-1 s eval, 250 ms cover-retire poll. | 482-3,884 ms (measured covers) | `components/terminal/terminal-chart-instant-preview.tsx:122`; `lib/tradingview/terminal-chart-surface.ts:470-499` | Keep the pre-boot. Use lightweight-charts (already a dependency) for first view, then swap to TV. `modulepreload`. |
| 7 | **Dead-socket detection is very slow:** `/pulse` 60 s silence watchdog despite a 1 s relay keepalive; `/ws` 45 s threshold checked every 10 s; first retry waits 1.05-1.95 s. A reconnect >3 s then blanks columns to a skeleton and a 2.5 s HTTP poll. | up to ~60 s frozen, plus 3 s grace, 1 blank RTT, 2.5 s cadence | `lib/pulse-plane-client.ts:106-115`; `lib/ws.ts:979,1006-1008`; `hooks/use-trenches-feed.ts:53`; `hooks/use-launchpad-filtered-feed.ts:10,125-136` | 3-5 s silence threshold, immediate first retry, keep last WS rows until HTTP rows land. |
| 8 | **Extra requests per terminal open:** duplicate `/pulse/token` (same card as `/open`); snapshot seeded then invalidated, so `/holders` and `/top-traders` refetch; both mount whatever tab is showing. This pushes toward the CF 600/10 s rule, and one 429 gates all pulse HTTP. | +1 RTT (~759 ms) wasted; +600-1,500 ms enrichment; a 429 blocks 10-60 s | `hooks/use-token-view.ts:160-169`; `hooks/use-terminal-fast-paint.ts:200`; `components/terminal/trades-table.tsx:1366`; `lib/pulse-backoff.ts:20-22` | Await in-flight `/open`. Refetch only when unenriched. Lazy-mount tabs. Use a per-endpoint 429 gate that puts click-time opens ahead of warms. |
| 9 | **Coalescing ceilings stacked on the server's 100 ms window:** live cells 200 ms; Worker 20 ms plus trenches plane 100 ms; tape 150 ms trailing; Discover 250 ms fixed trailing with whole-list re-render; viewport push 250 ms debounce. | 0-250 ms per hop (cells mean ~50-100 ms; Discover a fixed 250 ms) | `store/live-mints-store.ts:100`; `pulse-plane-client.ts:163`; `trenches-store.ts:124`; `hooks/use-trades.ts:39`; `hooks/use-discover-feed.ts:141`; `lib/pulse-viewport.ts:28` | One rAF-aligned main-thread coalescer. Leading-edge flush for the tape and viewport. Move Discover onto `RateCoalescer`. |
| 10 | **Poll-based secondary freshness on the terminal:** own fills missing from chart marks for up to 15 s; header card invalidated every 4 s plus a 30 s poll; holders and top traders every 20 s; forming bar `/candles` resync every 2 s (room `bar` frames are unused). After a fill, PnL/USD reconciles 6 s later, and a lost confirmation frame leaves "landing" for 90-105 s. | 2-15 s staleness; 6 s PnL lag; 90 s worst case | `components/terminal/tradingview-chart.tsx:143`; `use-token-view.ts:31,36`; `hooks/use-holders.ts:22`; `trenchers-datafeed.ts:1423`; `lib/portfolio-refetch.ts:1450`; `lib/staged-fill.ts:57` | Optimistic own-fill mark from `order_filled`. Push header stats and cohorts in room frames. Datafeed consumes `bar` frames. Poll signature status 3-5 s after submit. |

Honourable mentions:
- Nameless new mints are hidden until metadata arrives: 300-3,000+ ms (`trenches-store.ts:454`).
- Preconnect is injected from JS only after the eager graph evaluates; there are no static hints in `index.html` (`main.tsx:130`).
- `/ws` dial awaits the dynamic msgpack/fflate import (`ws.ts:1782-1790`).
- The board is not started until the Trenches route mounts.
- Signed-out Discover has no WS, only a 30 s poll (`ws.ts:1209-1227`, `use-discover-feed.ts:30,91`).
- Any deselected launchpad pill turns the board into a 2.5 s HTTP poll (`lib/trenches-protocol.ts:312-324`).
- The age label is shifted −1.7 s, masking ~1.2 s of pipeline delay (`hooks/use-live-age.ts:163-175`).

**No artificial "make it look loaded" delays** on the board or terminal: no skeleton minimums and no price-flash animations.
- The route-transition gate holds feed flushes ≤1,000 ms during navigation, by design (`lib/route-transition-gate.ts:49`).
- `components/common/delayed-route-fallback.tsx:16` waits 150 ms before *showing* a fallback. That helps.
- The only min-loading constant is `components/ai-agent/bot-allocate-dialog.tsx:113` (450 ms, bots UI).

---

## §0 Global timer inventory (polling / debounce / rAF)

**Pollers that affect trading surfaces**

| Surface | Interval | Cite | Notes |
|---|---|---|---|
| Trenches board safety reconcile | 2,000 (skipped while WS `seq` chain intact) | `lib/env.ts:470-473` | `VITE_FEED_POLL_MS` |
| Board HTTP feed (pill filter / WS unhealthy) | 2,500 | `hooks/use-launchpad-filtered-feed.ts:10,200` | mounted in new/about-to-migrate/migrated sections |
| Backfill status panel | 4,000 | `components/trenches/backfill-status-panel.tsx:13` | |
| Terminal chart forming bar `/candles` | 2,000 | `lib/tradingview/trenchers-datafeed.ts:1423,3519` | non-pulse fallback 30,000 (`:1418,3577`) |
| Terminal header card (`/pulse/token`) | 30,000 poll + 4,000 WS-paced rehydrate | `hooks/use-token-view.ts:31,36` | |
| Holders / top traders | 30,000 / 60,000 poll (holders off when pulse candles on); 20,000 WS throttle | `hooks/use-holders.ts:17,22,109`; `hooks/use-top-traders.ts:11,16` | holders unenriched retry 2,000 (`use-holders.ts:29`) |
| OHLCV | 30,000 | `hooks/use-ohlcv.ts:33` | |
| Dev tokens | 60,000 | `hooks/use-dev-tokens.ts:6`; `hooks/use-terminal-dev-tokens.ts:6` | |
| Chart marks | 15,000 throttle; unsettled retry 6,000 | `components/terminal/tradingview-chart.tsx:143`; `lib/tradingview/marks-unsettled-retry.ts:46` | |
| Chart order lines | 15,000 | `components/terminal/terminal-chart-order-lines-controller.tsx:46` | |
| Chart host reconcile / label overlay / cover poll | 500 / 33 / 250 | `tradingview-chart.tsx:864`; `lib/tradingview/chart-line-overlay.ts:13`; `terminal-chart-surface.ts:499` | CPU, not data latency |
| Chart warm freshness / trade-density drift | 60,000 / 30,000 | `lib/tradingview/terminal-chart-warm-scheduler.ts:171`; `lib/tradingview/terminal-trade-density.ts:438` | |
| Trade prewarm / send keep-alive | 15,000 / 30,000 | `lib/trade-prewarm.ts:84`; `lib/trade-send-keepalive.ts:51` | keeps terminal Buy fast |
| Navbar trending strip | 10,000 (staleTime 5,000) | `hooks/use-navbar-trending.ts:10` | only while strip open |
| Navbar watchlist strip | 10,000; **up to 60 parallel `/pulse/token` fetches per tick** | `hooks/use-watchlist.ts:28,38,77` | competes with terminal opens for pulse connections and the CF 429 budget; should ride WS price frames |
| Discover safety poll | 30,000 (250 ms fixed flush) | `hooks/use-discover-feed.ts:30,91,141` | |
| Portfolio / holdings / embedded balance | 30,000 | `hooks/use-wallets.ts:229,288`; `hooks/use-embedded-wallet-balance.ts:147` | `useWalletList` fetches N wallets outside the cache |
| Bot wallets list | 60,000 | `hooks/use-bot-wallets-list.ts:70` | |
| Bot engine status | 2,500 fast (20 s window) / 15,000 stalled | `lib/bot-engine-status.ts:49-53` | |
| Bot watch store | prune 1,000; reconcile 15,000 only when WS is quiet | `store/bot-watch-store.ts:90,374,504` | |
| First-trade gate | 15,000 | `hooks/use-first-trade-gate.ts:22` | |
| Staged-fill sweep | 15,000 | `components/staged-fill-host.tsx:59` | |
| Gamification | 60,000-120,000 | `hooks/use-gamification.ts:100-429` | |
| WS staleness badges | 5,000 check | `hooks/use-ws-feed-staleness.ts:29` | |
| `/ws` stale watchdog | 10,000 check / 45,000 threshold | `lib/ws.ts:1006-1008,2130` | |
| Pulse diag telemetry | 60,000 | `lib/pulse-diag-main.ts:185` | |
| Query cache sweep | 60,000 | `lib/query-client.ts:54` | |
| 1 Hz tickers | 1,000 (visibility-gated, skipped during route transitions) | `hooks/use-live-age.ts:28`; `components/notification-center.tsx:334`; `components/trenches/token-hot-countdown-badge.tsx:48` | re-renders every row that shows an age |

**Debounce / throttle / coalesce constants**

| Value (ms) | What | Cite |
|---|---|---|
| 20 | pulse Worker flush | `lib/pulse-plane-client.ts:163` |
| 100 | trenches plane flush | `store/trenches-store.ts:124` |
| 120 | token search debounce | `hooks/use-token-search.ts:7` |
| 150 | tape flush | `hooks/use-trades.ts:39` |
| 200 | live-mints cells | `store/live-mints-store.ts:100` |
| 250 | Discover flush | `hooks/use-discover-feed.ts:141` |
| 250 | pulse viewport push | `lib/pulse-viewport.ts:28` |
| 250 | discover viewport push | `lib/discover-viewport.ts:28` |
| 250 | warm-intent arm | `lib/warm-intent-runtime.ts:604` |
| 250 | search warm | `components/search-overlay.tsx:46` |
| 250 | wallet prewarm | `hooks/use-wallet-prewarm.ts:33` |
| 1,000 | trades room rehydrate | `hooks/use-trades.ts:22` |
| 1,000 | resume min interval | `lib/pulse-plane-client.ts:115` |
| 1,200 | bot metrics / dashboard feed / overview stats | `hooks/use-bot-metrics.ts:32`; `hooks/use-dashboard-trade-feed.ts:54`; `hooks/use-live-bot-overview-stats.ts:22` |
| 1,500 | bot position cards / global bot trades / open positions / wallet scan live refetch | `components/bot-position-cards.tsx:127`; `hooks/use-global-bot-trades.ts:69`; `hooks/use-open-position-rows.ts:32`; `hooks/use-wallet-scan.ts:49` |
| 2,000 | room refresh min interval | `lib/room-refresh.ts:35` |
| 3,500 | portfolio WS refetch throttle | `hooks/use-portfolio-live-refresh.ts:18` |
| 4,000 | token view rehydrate | `hooks/use-token-view.ts:36` |
| 15,000 | marks | `tradingview-chart.tsx:143` |
| 20,000 | holders / top traders WS refetch | `use-holders.ts:22`; `use-top-traders.ts:16` |

**Reconnect timing:** `/ws` and `/pulse` both use base 1,500 ms ×2^n with a 15,000 ms cap and ×[0.7, 1.3] jitter (`ws.ts:979-980`; `pulse-plane-client.ts:106-107`). Worker boot fallback is 10,000 ms (`lib/pulse-plane.ts:46`).

**rAF usage:** rAF batching is used for header price, bot-watch feed and chart overlays (`pages/terminal-page.tsx` ×7, `lib/tradingview/chart-line-overlay.ts` ×3, `store/bot-watch-store.ts`, `hooks/use-token-view.ts`). Board stores use `RateCoalescer` ceilings rather than rAF (`lib/rate-coalescer.ts`).

---

## Consolidated latency table

The per-surface rows are in the appendices: §A.5 (board/WS, 21 rows), §B.6 (terminal, 16 rows) and §C.5 (trade path, 16 rows). All use the columns `user action / view | mechanism | delay (ms) | file:line | fix idea`. The most material rows are pulled into the Top 10 above.

---

# Appendix A

# Part A: Pulse/Trenches board and the /pulse + /ws WebSocket clients

Scope: items 3 (WS client), 5 (re-renders) and 6 (artificial delays), board side. The ref is `origin/main` @ 857c3c9a. Every cite is `[fe:origin/main]`.

> **Correction to FRONTEND-WEIGHT-AUDIT.md (2026-08-07):**
> - `VITE_WS_PULSE_VIEWPORT` and `VITE_WS_DISCOVER_SCOPE` now default to **"1"** (`src/lib/env.ts:328,362`). `VITE_WS_DEFLATE` still defaults to "0" (`env.ts:310`).
> - The legacy client-sorted board, the 200 ms re-sort and the `hotkeyRowIndex` memo-buster are **gone**:
>   - Phase 5 was deleted 2026-09-06 (`src/store/trenches-store.ts:139-155`).
>   - `hotkeyRowIndex` was removed (`src/components/trenches/token-list-row.tsx:306-318`).
>   - The 1 Hz age tick now re-renders only the leaf `TokenAgeCell` (`token-list-row.tsx:684-690`, `src/components/trenches/token-age-cell.tsx:27-41`).
> - The trenches-store header comment (`trenches-store.ts:1-56`) still describes the dead REST reconcile loop. It is stale.

---

## A.1 Board data path (what actually runs today)

```
indexer board publisher (server-side window ST_BOARD_WINDOW_MS = 100 ms)
  └─ st-ws-server /pulse relay ── JSON text frames (deflate OFF by default)
       └─ Pulse Worker (src/workers/pulse-worker.ts) → PulseClient
            parse JSON → PulseBoard.applyTick → RateCoalescer 20 ms ceiling
            → flush(): map EVERY card of every dirty table via pulseStateToRow
            → postMessage (structured clone of up to 3×60 rows)
       └─ main: trenchesStore.startPulsePlaneMode onMessage
            applyRowToLiveStore(changed mints)   → live-mints RateCoalescer 200 ms ceiling
            applyBoardColumn (shallow-equal 60 rows) → trenches RateCoalescer 100 ms ceiling
            both gated by runWhenRouteSettled (hold ≤ 1000 ms during navigation)
       └─ React: useSyncExternalStore → NewTokensSection display memo → VirtualTokenRows → memo(TokenListRow)
```

**Worker and socket setup**
- The Worker is created lazily from `new URL("../workers/pulse-worker.ts")` (`src/lib/pulse-plane.ts:62-69`). It is a separate chunk fetch.
- If the Worker never boots, the inline fallback only starts after `WORKER_BOOT_TIMEOUT_MS = 10_000` (`pulse-plane.ts:46,156-159`).
- The board socket is **unauthenticated**. It dials `{url}?epoch&tick` when a board is held and a bare URL otherwise (`src/lib/pulse-plane-client.ts:14-16,402-410`).

**Coalescers**
- All coalescers are now `RateCoalescer`, a rate ceiling rather than a trailing delay (`src/lib/rate-coalescer.ts:131-151`).
- In the old trailing form they measured 168 ms p50 (Worker) and 175 ms p50 (store), which is 343 of a 375 ms e2e p50 (`rate-coalescer.ts:22-30`).
- Remaining ceilings:
  - Worker: 20 ms (`pulse-plane-client.ts:163,357-360`)
  - Store: 100 ms (`trenches-store.ts:124,266-270`)
  - Live cells: 200 ms (`src/store/live-mints-store.ts:100,108-112`)

**Decode cost**
- The board is **JSON text**, not msgpack.
- `parseBoardFrame` runs `JSON.parse` in the Worker (`src/lib/pulse-board.ts:78-95`). A non-board text frame is `JSON.parse`d a second time (`pulse-plane-client.ts:619,676-677`).
- Deflate is opt-in (`VITE_PULSE_ENC_DEFLATE` default "0", `env.ts:164`). When on, it uses an async `DecompressionStream`, serialized per frame in the Worker (`pulse-plane-client.ts:219-290,485-511`).

**First paint: no HTTP call is sequential before rows**
- On mount, `useTrenchesFeed` calls `ensureStarted()` (`src/hooks/use-trenches-feed.ts:34-38`), which boots the Worker and the /pulse socket.
- Rows appear when the relay's `board_snapshot` lands (`pulse-plane-client.ts:622-633`).
- At the same moment, each column's `useLaunchpadFilteredFeed` is **enabled**, because `wsPrimary` needs `liveRowCount > 0` (`src/lib/pulse-feed-health.ts:75-86`, `src/components/trenches/new-tokens-section.tsx:96-110`).
- So 3 parallel `GET {PULSE_HTTP_URL}/pulse/{new|final_stretch|migrated}?limit=60` fire (`src/lib/pulse.ts:383-407`, `src/hooks/use-launchpad-filtered-feed.ts:154-200`), and they race the socket.
- Whichever lands first paints.
- The HTTP path costs one extra React commit: `setRawRows` runs, then an effect calls `setRows` (`use-launchpad-filtered-feed.ts:184,246-308`). A `useTokenMeta` fetch runs for nameless rows (`:220-224`).
- Hosts: the static bundle and the Worker chunk come from Vercel. `/pulse` (WS) and `/pulse/{col}` (HTTP) go to the pulse origin, CF → Frankfurt. st-api is not involved.
- The board is not prefetched before the Trenches route mounts. It keeps running after you leave (`removeConsumer` only clears the viewport, `trenches-store.ts:240-243`), so a return visit is instant.

**Reconnect and resume**
- Backoff is 1500 ms × 2^n, capped at 15 s, jitter ×0.7-1.3. **The first retry already waits 1.05-1.95 s** (`pulse-plane-client.ts:106-110,574-586`).
- A dead socket is detected only by `SILENCE_RECONNECT_MS = 60_000`, even though the relay keepalives **every 1 s** (`pulse-plane-client.ts:111-114,589-595`).
- Gap handling sends `resume{epoch,tick}` at most once per second (`:115,695-711`).
- The UI keeps showing the held board while reconnecting. It does **not** wait for a full snapshot. Ticks resume from the cursor, or the relay sends a snapshot.
- **But:** after `PULSE_FEED_CAVEAT_GRACE_MS = 3000` in `reconnecting`/`stale` (`use-trenches-feed.ts:53,65-83`), `wsPrimary` flips false. The columns then switch to the HTTP feed, whose `rows` are `[]` until its first fetch returns (disable path `use-launchpad-filtered-feed.ts:125-136`). **The column blanks to `TokenListSkeleton` for one HTTP RTT** (`new-tokens-section.tsx:197-215`), then polls every 2500 ms (`use-launchpad-filtered-feed.ts:10,200`). The same flip happens in reverse when the socket recovers, with a full row-identity swap and a re-render of every mounted row.

## A.2 /ws client (st-ws-server /ws): board-adjacent behaviour

**Handshake**
- The JWT goes in the URL (`buildWsUrl`, `src/lib/ws.ts:967`). There is no post-open auth round trip. The first text frame is the `connected` encoding echo (`ws.ts:1970-1972,2042-2064`).
- `openSocket` **awaits the dynamic import of `@msgpack/msgpack`** (and `fflate` if deflate is on) **before constructing the socket** (`ws.ts:1782-1790,946-957`). On a cold cache that adds a chunk fetch before the dial.
- The token comes from the stored auth blob, not Privy init (`src/components/ws-auth-bridge.tsx:8-13`), so there is no Privy wait.
- Signed-out users get **no /ws at all** except on the terminal (`mayDial`, `ws.ts:1209-1227`; `src/hooks/use-guest-terminal-socket.ts:28`). Signed-out Discover is therefore REST-only, with a 30 s safety poll (`src/hooks/use-discover-feed.ts:30,82-94`).

**Subscribe ordering on open** (`ws.ts:1851-1911`)
1. `subscribe_price` ×N, then `subscribe_wallet` ×N (authed only)
2. `subscribe_token_data`, then `subscribe_room`
3. `set_pulse_viewport`, then `set_discover_boards`
4. `resume{last_epoch,last_seq}`

These go out as one frame per item, fire-and-forget, with no batching.

**Decode on the main thread**
- `onmessage` → `extractRoomEnvelope` → msgpack `decode`, or `parseServerFrame` (`ws.ts:1914-2004`).
- If `WS_DEFLATE=1`, `fflate.inflateSync` also runs **synchronously on the main thread** (`ws.ts:2089-2105`).
- There is no Worker for /ws. Today's defaults are msgpack on, deflate off.

**Other timers**
- Dead-socket detection is a 45 s threshold checked every 10 s, so a half-open socket can go **up to ~55 s** without data before a redial (`ws.ts:1006-1008,2128-2152`).
- Backoff is 1.5 s × 2^n, capped at 15 s (`ws.ts:979-980,2254-2269`).
- The viewport push is debounced by a 250 ms trailing timer (`src/lib/pulse-viewport.ts:28,103-109`). Live `/ws` ticks for a newly shown board row start ≥ 250 ms + RTT later. Board cells come from /pulse, so this mostly affects Discover and terminal consumers.
- The Discover live board uses a **fixed 250 ms trailing** `setTimeout` (not a RateCoalescer). Each flush does a whole-list `qc.setQueryData`, so every `pulse_event` update is delayed a full 250 ms (`use-discover-feed.ts:141-174`).

## A.3 Re-render and memo analysis (item 5)

- **Virtualization is present**: TanStack virtualizer (`src/components/trenches/virtual-token-rows.tsx:97-119`).
  - `overscan: 10` (`:115`) with `DISPLAY_ROWS = 30` / `MAX_TRENCHES_COLUMN_ROWS = 30` (`trenches-store.ts:127`; `src/components/trenches/trenches-filters-constants.ts:78`).
  - In practice **nearly all 30 rows per column are mounted** (~10-15 visible + 10 above + 10 below), so virtualization buys little at a 30-row cap.
- **Main memo gap: row identity changes on every cell tick.**
  - `shallowEqualRowExceptVolatile` ignores only `age_secs` (`src/lib/row-equality.ts:27-29`).
  - The Worker re-emits **all** cards of a dirty table as fresh `pulseStateToRow` objects (`pulse-plane-client.ts:720-734`; `pulse-board.ts:221-226`).
  - Any `market_cap` / `tx_count` / volume change therefore gives the row a new reference in `applyBoardColumn` (`trenches-store.ts:718-726`).
  - That new reference flows on: `flushColumn` publishes a new snapshot (`:456-467`), `cachedRowFromApi` misses because its WeakMap is keyed on row identity (`src/lib/format.ts:900-916`), `rowFromApi` rebuilds nested props (`priceChanges`, `riskBadges`, `socials`), and **`memo(TokenListRow)` fails** (`token-list-row.tsx:1901`). The whole ~217-266-node row re-renders.
  - This defeats the cell-level `live-mints-store` design (`live-mints-store.ts:1-39`), whose `McCell` / `TxCell` / `VolCell` already subscribe per field (`src/components/trenches/live-cells.tsx:44-98`).
  - At 10 board ticks/s with trades on most visible New/FS rows, expect several full row renders per tick per column. **Estimate: ~5-30 ms of main-thread script per 100 ms tick on a busy board.** Not measured. Validate with the React profiler and the `__trench()` pulseDiag counters.
- **Per-tick whole-column work** runs even when only one cell moved:
  1. A structured clone of up to 180 rows Worker→main.
  2. A deep-2 shallow-equal over 60 rows × all keys per column (`row-equality.ts`, `trenches-store.ts:718-726`).
  3. `display` memo re-maps and re-filters (`new-tokens-section.tsx:133-164`).
  4. `VirtualTokenRows` re-renders, and `warmBands` recomputes because `virtualItems` is a new array each render (`virtual-token-rows.tsx:121-150`).
- When a stage age filter is active, `useNowSeconds` re-runs the whole column `display` memo and VirtualTokenRows **every second** (`new-tokens-section.tsx:130,163`; `src/hooks/use-live-age.ts:70-86`).
- The live-mints cell notify rate is capped at 5/s per cell. With 100 ms input, every other value is superseded and **cell numbers lag by 0-200 ms (mean ~50-100 ms)** (`live-mints-store.ts:86-112`).

## A.4 Artificial delays and holds (item 6)

- **Nameless tokens are hidden.** `flushColumn` filters `hasDisplayName` (`trenches-store.ts:213-215,454`). A brand-new mint whose metadata has not resolved is not shown at all until `metadata_update` arrives (IPFS/URI fetch server-side, typically hundreds of ms to seconds). Axiom shows the row immediately with a placeholder.
- **Pause-on-hover defaults to ON** (`src/stores/trenches-hotkeys-store.ts:33`; `src/hooks/use-column-feed-paused.ts:12-33`; `src/hooks/use-frozen-feed-rows.ts:36-66`). While the pointer is anywhere over a column, structural updates freeze: no new rows, no reordering. Cells keep ticking. For a user whose mouse rests on the board, "new token appeared" is delayed indefinitely. This is intended UX, but it shows up as latency.
- **Route-transition gate:** during any navigation, board, cell and Discover flushes are held until commit, up to `MAX_HOLD_MS = 1000` (`src/lib/route-transition-gate.ts:49,107-116`). The 1 Hz age tick is skipped while pending (`use-live-age.ts:35`).
- **Age display is shifted by −1.7 s** (`use-live-age.ts:163-175`). This is cosmetic: it makes new mints read "0s". It is not a delay, but it masks roughly 1.2 s of pipeline latency in the UI.
- **Feed-health caveat grace is 3000 ms** (`use-trenches-feed.ts:53`). The "stale/reconnecting" caveat is suppressed for 3 s, and the HTTP fallback is also held back for those 3 s (see A.1).
- No skeleton minimum duration and no price-flash or row-insert animation exist on board rows. The only transitions are a 150 ms opacity transition and a 100 ms avatar fade (`token-list-row.tsx:1130,1309`), plus an 80 ms avatar-preview hover delay (`src/components/trenches/token-avatar-image-preview.tsx:21`).

---

## A.5 Latency table rows

| User action / view | Mechanism | Delay (ms) | file:line | Fix idea |
|---|---|---|---|---|
| Board cell values (MC/vol/tx) | live-mints RateCoalescer ceiling vs 100 ms input | 0-200 (mean ~50-100) | src/store/live-mints-store.ts:100,108-112 | Drop to 100 ms to match the board window, or apply cells in the same flush as the column |
| Board structural update (insert/reorder) | server 100 ms window + Worker 20 ms + store 100 ms ceilings | ~100 server + 0-120 client | pulse-plane-client.ts:163; trenches-store.ts:124 | Single main-thread coalescer (rAF while visible); remove the Worker 20 ms ceiling in steady state |
| Busy board, main thread | row identity churn: any cell change → full TokenListRow re-render | est. 5-30 per tick | row-equality.ts:27-29; trenches-store.ts:718-726; format.ts:900-916; token-list-row.tsx:1901 | Treat all LiveField keys as volatile in equality (cells already come from live-mints) and emit cells separately from structural rows |
| Busy board, Worker→main | Worker re-maps and clones ALL cards of every dirty table per flush | est. 1-3 per tick | pulse-plane-client.ts:720-734; pulse-board.ts:221-226 | Post only changed cards plus the order array; main keeps the map |
| Brand-new token appears | rows without name/symbol filtered out | 300-3000+ (metadata-dependent) | trenches-store.ts:213-215,454 | Render with mint-prefix placeholder, fill name on metadata_update |
| Mouse over column | pause-on-hover default ON freezes inserts/reorders | unbounded while hovered | stores/trenches-hotkeys-store.ts:33; hooks/use-column-feed-paused.ts:12-33 | Default off, or pause only while hovering the quick-buy button, or show an "N new" pill |
| /pulse half-open socket (Wi-Fi switch, NAT) | 60 s silence watchdog despite 1 s relay keepalive | up to 60,000 + 1,050-1,950 backoff | pulse-plane-client.ts:111-114,589-595,574-586 | Silence threshold 3-5 s; first retry immediate (0 ms), backoff from the 2nd attempt |
| /ws half-open socket (bots, discover, terminal) | 45 s threshold checked every 10 s | up to ~55,000 + 1,050-1,950 | ws.ts:1006-1008,2128-2152,2254-2269 | App-level ping every 5 s with a 10 s threshold; immediate first retry |
| Board during reconnect > 3 s | caveat grace, then switch to HTTP feed with empty rows → skeleton flash, then 2.5 s poll | 3,000 hold + 1 RTT blank + 2,500 poll cadence | use-trenches-feed.ts:53,65-83; pulse-feed-health.ts:75-86; use-launchpad-filtered-feed.ts:10,125-136,200 | Keep last WS rows until HTTP rows land (don't clear `rawRows`); keep the HTTP poll warm-seeded from the store |
| Board with any launchpad pill deselected | server-filtered HTTP poll replaces WS | 2,500 cadence | lib/trenches-protocol.ts:312-324; use-launchpad-filtered-feed.ts:10,200 | Filter the WS board client-side (or a per-source relay table); keep HTTP only for sparse venues |
| Cold board first paint | Worker chunk fetch → /pulse dial → relay snapshot; parallel 3× GET /pulse/{col} | ~1 RTT chunk + TLS/WS + snapshot (est. 300-900 from India) | pulse-plane.ts:62-69; use-trenches-feed.ts:34-38; pulse.ts:383-407 | Inline the worker chunk / `modulepreload` it; start the board at app boot; enable `PULSE_ENC_DEFLATE`; embed a top-30 SSR/edge-cached snapshot |
| HTTP-first paint path | setRawRows → effect → setRows (2 commits) | +1 frame (~16) | use-launchpad-filtered-feed.ts:184,246-308 | Derive rows with useMemo instead of an effect |
| Worker fails to boot | inline fallback only after timeout | 10,000 | pulse-plane.ts:46,156-159 | 1-2 s timeout |
| Any click-through navigation | board/cell/Discover flushes held until route commit | ≤1,000 | route-transition-gate.ts:49,107-116 | Fine as is; ensure terminal commit is fast |
| Discover live updates | fixed 250 ms trailing setTimeout + whole-list setQueryData | 250 fixed | hooks/use-discover-feed.ts:141-174 | Use RateCoalescer (ceiling, not delay) and cell-level store like trenches |
| Signed-out Discover | no /ws for guests → 30 s REST safety poll only | 30,000 cadence | ws.ts:1209-1227; use-discover-feed.ts:30,91 | Allow guest socket on Discover (public data) |
| /ws cold connect | await dynamic import of msgpack (+fflate) before `new WebSocket` | 1 chunk RTT on cold cache (est. 50-300) | ws.ts:1782-1790,946-957 | Dial immediately with JSON, or statically bundle the 30 KB decoder; `modulepreload` |
| Viewport scope for new board rows (/ws) | 250 ms trailing debounce on set_pulse_viewport | 250 + RTT | lib/pulse-viewport.ts:28,103-109 | Leading-edge send, then trailing |
| Column with age filter | 1 Hz full-column display memo + VirtualTokenRows render | est. 2-8 /s per column | new-tokens-section.tsx:130,163 | Compute the age predicate per row leaf, or only at bound crossings |
| Mounted DOM per column | overscan 10 with 30-row cap → ~all 30 rows mounted | memory/render cost (n/a) | virtual-token-rows.tsx:115 | overscan 3 |
| Age label | −1.7 s cosmetic offset | masks ~1,200 | hooks/use-live-age.ts:163-175 | Measure real e2e (detect→paint) rather than hiding it |

## A.6 Top board/WS contributors ranked by user-visible impact

1. **Row identity churn defeats `memo(TokenListRow)` on every cell tick.** Full row re-renders at up to 10 Hz on a busy board. This is the main-thread jank that makes clicks and scrolling feel laggy (`row-equality.ts:27-29`, `trenches-store.ts:718-726`).
2. **Pause-on-hover defaults to ON.** New tokens don't appear while the pointer rests on a column. This is the most direct "Axiom shows it, we don't" symptom (`trenches-hotkeys-store.ts:33`).
3. **Nameless new mints are filtered out** until metadata resolves (`trenches-store.ts:454`).
4. **Dead-socket detection is 60 s (/pulse) and ~55 s (/ws), plus a ≥1 s first-retry wait.** A network blip freezes the board for up to a minute (`pulse-plane-client.ts:114`, `ws.ts:1006-1008`).
5. **Live cell values are capped at 5 Hz** with a 200 ms ceiling, on top of the 100 ms server window (`live-mints-store.ts:100`).
6. **Reconnect >3 s blanks columns to a skeleton**, then falls back to a 2.5 s poll (`use-launchpad-filtered-feed.ts:125-136`; `use-trenches-feed.ts:53`).
7. **Any launchpad pill filter** turns the board into a 2.5 s HTTP poll (`trenches-protocol.ts:312-324`).
8. **Discover uses a fixed 250 ms trailing delay with whole-list re-render**, and signed-out Discover has no WS at all (30 s poll) (`use-discover-feed.ts:141-174`; `ws.ts:1225`).
9. **The Worker re-maps and structured-clones the full 180-row board** per flush, and board frames are uncompressed JSON (`pulse-plane-client.ts:720-734`; `env.ts:164`).
10. **Cold start costs:** the Worker chunk fetch and the msgpack import are awaited before the dial, and the board is not started until the Trenches route mounts (`pulse-plane.ts:62-69`; `ws.ts:1782-1790`).

# Appendix B

# B. Terminal / token page (`/terminal/:mint`) latency trace

All cites are `[fe:origin/main]` at 857c3c9a unless noted. Millisecond figures marked **(code-comment measurement)** are numbers the authors measured and wrote into the source. They were not re-measured here.

## B.1 Route, chunks, assets, preconnect

- **The route is static, not lazy.** `import TerminalPage from "./pages/terminal-page"` (`src/main.tsx:112`, rationale at :104-111). Clicking a row renders synchronously and never waits on a network chunk. Only the TradingView React wrapper is lazy: `lazy(() => import("./tradingview-chart"))` (`src/components/terminal/terminal-chart-panel.tsx:47`). Its Suspense fallback is an empty div (:633).
- **Chunking.** Rolldown groups: `vendor-solana`, `vendor-charts`, `vendor-tanstack`, `vendor-radix`, `vendor-posthog`, and `terminal-chart` = `/src/lib/tradingview/` only (`vite.config.ts` build section, `return "terminal-chart"`). The Aug weight audit measured 5.47 MB of eager JS, including ~924 KB of EVM wallet code dragged in via Privy and 633 KB of analytics (`FRONTEND-WEIGHT-AUDIT.md` §1). I did not re-measure this. It is the parse/compile cost paid before the first terminal paint on a cold direct link.
- **TradingView library.** `public/charting_library` is 22.57 MB across 1,931 files (`git ls-tree`). The main `bundles/library.*.js` is 2.52 MB; the rest is 1.1 MB of `.d.ts` plus locale bundles, which are fetched lazily. It loads via a `<script>` tag (`src/lib/tradingview/load-charting-library.ts:27,121`).
  - A content-fingerprinted service worker caches it across deploys (`vite.config.ts` `chartCacheServiceWorkerPlugin`; registered at boot, `src/main.tsx:135`).
  - Warm-up on arrival: `preloadTerminalChartAssetsWhenIdle()` from AppLayout (`src/layouts/app-layout.tsx:123`). The component chunk goes out immediately; the library plus `sameorigin.html` go out after `requestIdleCallback` with a timeout of **1,500 ms** (4,000 ms on low-end), or a setTimeout of 600 / 1,500 ms (`src/lib/tradingview/preload-terminal-chart.ts:86-91`).
  - **Persistent chart pre-boot:** the widget is constructed speculatively in a hidden host after a **250 ms** idle ceiling (2,500 ms on low-end) (`src/lib/tradingview/preboot-persistent-chart.ts:60,68`). `PERSISTENT_CHART` defaults ON (`src/lib/env.ts:689`). Later token switches reuse the parked widget via `setSymbol`.
  - Widget boot costs **~0.5-1 s of CPU** (library eval, iframe, `onChartReady`) (code-comment measurement, `terminal-chart-instant-preview.tsx:122`). Readiness watchdog: checks every 2,500 ms, 10 s user budget, 60 s hard cap (`chart-widget-config.ts:19,26,33`).
- **Preconnect.** Runtime `<link rel=preconnect>` goes to the st-api, pulse and ws origins, injected at module-eval time (`src/lib/preconnect-backend.ts`, called at `src/main.tsx:130`). This happens only after the entry JS has downloaded and parsed, so hundreds of ms are lost versus a static hint in `index.html`. `index.html` preconnects only fonts.googleapis/gstatic and auth.privy.io (`index.html:32-41`) and deliberately does not preload TradingView (:72-78). There is no `dns-prefetch` and no `modulepreload` for the chart chunk.
- **Boot gate.** A top-level `await Promise.all(bootBlocking...)` blocks the first render on the i18n catalogs (`src/main.tsx:426`). A terminal boot also awaits `settings` (:408-419). English is a static import, so the cost is ~0. Any other locale pays one same-origin fetch of about 5 KB, serialized before React renders.

## B.2 First-paint waterfall (click a Trenches row, cold / unwarmed mint)

T0 is the click. Commit is synchronous (static route). The route-transition gate holds all feed flushes until commit, up to **MAX_HOLD_MS = 1,000 ms** (`src/lib/route-transition-gate.ts:21`).

Two-phase mount:
- **Phase 1** commits the header, the chart pane and skeletons.
- **Phase 2** mounts the real trades table, trading panel, holders and so on one rAF later, **≈16 ms** (`src/pages/terminal-page.tsx:223`).

Requests fired at mount. Every host is pulse (st-indexerd, Frankfurt, via CF) unless noted:

| # | Request | Trigger | Parallel? | Size / notes |
|---|---|---|---|---|
| 1 | `GET /terminal/{mint}/open?res&from&to&limit=100&trades_limit=100` | `useTerminalFastPaint` → `useTerminalSnapshot` → `snapshotViaTerminalOpen` (`use-terminal-snapshot.ts:57-72`, `terminal-open-prefetch.ts:277`), and the chart's status handshake (`tradingview-chart.tsx:529`). Deduped in `openRuns`, reused 10 s (:95) | yes | One coalesced response: snapshot card, 100 holders, 100 trades, a 1,500-bar candle window (`CANON_HISTORY_BARS`, `pulse-candles.ts:415`), status and cold card. Wire p50 **~450-600 ms** (code-comment measurement, `pulse-candles.ts:1344`). The whole body is parsed on the main thread with `response.json()` (:289). The snapshot part alone is ~45-80 KB (`terminal-snapshot.ts:116`). |
| 2 | `GET /terminal/{mint}/snapshot?limit=100` | **Only if /open has not answered within `OPEN_SNAPSHOT_PATIENCE_MS = 700`** (`use-terminal-snapshot.ts:21,65`), then raced | serial after a 700 ms wait | The header/holders can show nothing for up to 700 ms + one RTT when /open is slow. |
| 3 | `GET /pulse/token/{mint}` (104-key TokenState) | `useTokenView` queryFn (`use-token-view.ts:160-169`). It reuses the snapshot only if that is already cached, which on a cold open it is not | yes, but **duplicates #1's card** | p50 **~759 ms** (code-comment measurement, `use-token-view.ts:151`). Mounted ~10× across the page (all deduped by key). |
| 4 | `GET /terminal/{mint}/candles` (canonical) plus a **floor probe** | TradingView `getBars`. It waits up to `PENDING_OPEN_SEED_PATIENCE_MS = 700` for /open to seed (`pulse-candles.ts:1346`). The floor probe runs alongside; a short first answer waits up to `FIRST_PAINT_FLOOR_WAIT_MS = 1,500` (`trenchers-datafeed.ts:2133`) | partly serial | Floor probe p50 689 / p90 772 ms (code-comment measurement, :2124). A finer-rung probe grace of 1,200 ms, then an empty-handed wait of 8,000 ms (:683,708). Pre-paint continuation budget is 1,200 ms (:781). Retry ladder on failure: 1,200 / 3,000 / 8,000 ms (:2097). |
| 4b | Same candle window, fetched by the instant preview canvas | `terminal-chart-instant-preview.tsx:357` | shares the in-flight entry (deduped) | Draws bars in a few ms once #1 or #4 lands. |
| 5 | `GET /terminal/{mint}/holders` and `/top-traders` | Phase-2 `TradesTable` always mounts `useHolders` + `useTopTraders` regardless of the active tab (`trades-table.tsx:1366-1367`). Fast-paint **seeds the cache from the snapshot and then immediately invalidates it** (`use-terminal-fast-paint.ts:193-200,206,214`), so both refetch right after /open lands | serial after #1 | ClickHouse-backed. Gives PnL enrichment. An unenriched page re-asks once after **2,000 ms** (`use-holders.ts:29`). |
| 6 | `GET /terminal/{mint}/marks` (global lane + wallet lane) | TradingView `getMarks` after the first bars | serial after #4 | Wallet lane grace **1,500 ms** (`terminal-marks.ts:500`). |
| 7 | `GET /terminal/{mint}/status` poll | `watchTerminalCandleCoverage` while history is incomplete: 1s, 2s, 4s, 8s, then every 15 s, up to 24 polls (`terminal-candle-coverage.ts:9-18`). The /open status replaces the first poll | background | |
| 8 | Deeper-history prefetch | 600 ms after first paint (`trenchers-datafeed.ts:449`) | background | |
| 9 | WS `subscribe_room {mint}` on `/ws` | `useTerminalRoom` (`use-terminal-room.ts:96`) | yes | Carries the live tape, stats, cohorts, status and refresh frames. |
| 10 | st-api: wallets, balance, fee recommendation, trade prewarm prepare | Trading panel (fork C scope) | yes | Different host (st-api). |

**What paints, and when (cold, typical RTT 400-600 ms per `trenchers-datafeed.ts:676,933`):**
- **Chrome:** at commit (~16-50 ms).
- **Header price/MC:** when #1 or #3 lands, ~450-760 ms. On a slow /open: 700 ms patience + /snapshot RTT, so **≥1.1-1.3 s**.
- **Tape:** from /open's 100 trades, ~450-600 ms.
- **Chart bars (instant preview):** when the seed lands, ~500-700 ms. If the probe is slow, up to the 1.5 s floor wait.
- **Real TradingView widget:** another ~0.5-1 s of CPU on the first open of the session, unless pre-booted. The cover retires on `onDataLoaded` or evidence, polled every **250 ms** (`terminal-chart-surface.ts:499`), with a 6,000 ms ceiling (:483). Measured cover durations: 482, 687, 697, 763, 772, 797, 829, 1121, 1131, 1400, 1961, 2738, 3884 ms (code-comment measurement, :470).
- **Holders/top-traders with PnL:** second round trip, **~1.0-1.5 s**.

**Warm (hovered or visible-band) open:**
- The hover or visible-band warm has already fetched the snapshot (~8 KB RAM read) and the candle window at the per-token rung (`terminal-chart-warm-scheduler.ts`, concurrency 8 at :49; board scope publishes every 200 ms at :120; 24 full warms and 24 snapshot warms per band, `pulse-candles.ts:563,599`).
- The header, tape and preview paint from memory in the mount frame. With the persistent chart parked, the widget swaps with `setSymbol` (retry 120 ms, `tradingview-chart.tsx:152`).
- /open is skipped when the candle window is cached (`terminal-open-prefetch.ts:124-129`). But `useTerminalSnapshot` has `refetchOnMount: true` / `staleTime 5 s` (`use-terminal-snapshot.ts:84,90`), so a hover more than 5 s before the click still refetches. That refetch runs in the background and does not block paint.

## B.3 Live-update cadence on the terminal (item 1)

| View | Mechanism | Cadence / delay | Cite |
|---|---|---|---|
| Trades tape | WS room `trades` frames buffered, then one cache write per window; flushes held during navigation | **150 ms** trailing (the first trade of a burst waits up to 150 ms); up to 1,000 ms route hold | `use-trades.ts:39,147,185`; `route-transition-gate.ts:21` |
| Tape gap heal | seq gap or reconnect → debounced refetch of the 100-row window | 1,000 ms | `use-trades.ts:22,160` |
| Header price/MC | `terminal_trade` pulse_event → rAF-coalesced patch; also room `stats` frames → setQueryData directly | ≤16 ms (one frame) | `use-token-view.ts:196-230`; `use-terminal-fast-paint.ts:92-110` |
| Header full card | invalidate `/pulse/token` on a trade at most every 4 s, plus a 30 s poll | **4,000 ms** throttle, 30,000 ms poll; ~759 ms RTT each | `use-token-view.ts:31,36,178` |
| Chart forming bar | each `terminal_trade` pulse_event folded into the bar → `onTick` (per trade, no batching) | 0 ms in FE, bounded by WS delivery (fork A) | `trenchers-datafeed.ts:3408-3450` |
| Chart resync backstop | `/candles` last 2 buckets, WS lane first then HTTP; skipped when the tab is hidden | **2,000 ms** | `trenchers-datafeed.ts:1423,3519`; lane `pulse-candles.ts:993` |
| Chart trade bubbles (marks) | `refreshMarks` throttled off the WS trade stream | **15,000 ms** (own trade bubbles appear up to 15 s late) | `tradingview-chart.tsx:143,1648` |
| Chart host position | `setInterval(positionHost, 500)`, plus rAF on scroll and a 120 ms settle | 500 ms (layout read every 500 ms forever while mounted) | `tradingview-chart.tsx:827,864` |
| Resolution drift | density poll | 30,000 ms | `terminal-trade-density.ts:438` |
| Holders | WS trade → invalidate, at most every 20 s; staleTime 15 s; no poll on pulse | **20,000 ms** | `use-holders.ts:22,109-112,160` |
| Top traders | same pattern | 20,000 ms, staleTime 30 s | `use-top-traders.ts:16,82` |
| Coverage status | backoff poll, or room push | 1s → 15s | `terminal-candle-coverage.ts:9` |
| Candle persist | stringify + localStorage write (main thread), visible-only | 10,000 ms | `terminal-candle-persist.ts:46`; `terminal-page.tsx:240` |
| Warm freshness | re-warm visible band | 60,000 ms | `terminal-chart-warm-scheduler.ts:171` |
| Query-client polling | the shim's `refetchInterval` skips hidden tabs; default staleTime 5 s; order-critical keys 0 | n/a | `query-client.ts:428,664,801` |
| 429 gate | any pulse 429 blocks **all** pulse HTTP (terminal included) | 10 s (Retry-After up to 60 s) | `pulse-backoff.ts` DEFAULT_BACKOFF_MS/MAX_BACKOFF_MS |

## B.4 Re-renders and virtualization (item 5)

- **Tape:** virtualized (`useVirtualTableRows`, rows 42 / 34 px, `trades-table.tsx:16,544`), `TradeRow` memoized (:843), capped at 200 rows (`terminal-trade.ts:285`). Fine.
- **Header:** `useTokenView` is consumed ~10× in the terminal tree. Every live patch creates a new `TrenchesTokenView` object (`use-token-view.ts:214`, `use-terminal-fast-paint.ts:95`), which re-renders all consumers once per frame during bursts. Labels depend on primitives (`trades-table.tsx:183`), but the header, trading form and mobile strip take the object.
- **Fast-paint** tracks no room frames as React state (`use-terminal-fast-paint.ts:34`), so the page root does not re-render per frame. Good.
- **terminal-page.tsx** is 57 KB and holds many layout `useState`s at the root. Resize and split changes re-render the whole page; this is interaction-only, not per tick.

## B.5 Artificial delays (item 6)

| Delay | ms | Cite | Verdict |
|---|---|---|---|
| /open patience before a standalone snapshot | 700 | `use-terminal-snapshot.ts:21` | real first-paint cost when /open is slow |
| Candle fetch waits on the pending /open seed | 700 | `pulse-candles.ts:1346` | same |
| First-paint floor-proof wait | ≤1,500 | `trenchers-datafeed.ts:2133` | measured net win (669 vs 1,380 ms), keep |
| Finer-probe grace / empty-handed wait | 1,200 / 8,000 | `trenchers-datafeed.ts:683,708` | tail only |
| Meta-match poll on token switch | 25 ms polls, ≤1,500 | `trenchers-datafeed.ts:1568-1569` | tail only |
| Instant-preview cover evidence poll | 250 (ceiling 6,000) | `terminal-chart-surface.ts:483,499` | adds up to 250 ms before the real chart becomes interactive |
| Slow-boot hint | 2,500 | `terminal-chart-instant-preview.tsx:102` | cosmetic |
| Phase-2 panel mount | 1 rAF (≈16) | `terminal-page.tsx:223` | fine |
| Chart resize unblock | 400-500 | `terminal-page.tsx:491,646` | interaction-only |
| `scrollToRealtime` / `chartReset` | 50 | `tradingview-chart.tsx:206,240` | fine |
| Copy feedback | 1,200 | several | cosmetic |
| No price-flash or tick animations on the terminal (grep for flash/keyframes finds only the copy feedback, dialogs and a stepper pulse) | 0 | `src/styles/index.css` | none |
| Sidebar reveal delay | 0 | `terminal-page.tokens.ts:868` | none |

## B.6 Latency table rows (terminal)

| User action / view | Mechanism | Delay (ms) | file:line | Fix idea |
|---|---|---|---|---|
| Click row → header/tape (cold) | /open coalesced RTT, Frankfurt via CF | 450-600 p50; tail multi-second | `terminal-open-prefetch.ts:277` | Warm on pointerdown (already on hover); edge-cache the `/snapshot` card 1-2 s at CF; regional read replica |
| Click row → header (slow /open) | wait 700 ms, then a serial `/snapshot` | 700 + RTT ≈ 1,100-1,300 | `use-terminal-snapshot.ts:21,65` | Fire `/snapshot` in parallel at T0 (the RAM read is cheap), or cut patience to ~300 ms |
| Click row → header | duplicate `/pulse/token` fetch alongside /open (same 104-key card) | +1 RTT (~759) wasted, competes for connections | `use-token-view.ts:160-169` | Make `useTokenView` await the in-flight /open or snapshot promise before fetching |
| Holders/top traders with PnL | snapshot seed + immediate invalidate → 2 more ClickHouse RTTs | +600-1,500 after first paint; 2 requests per open | `use-terminal-fast-paint.ts:200`; `trades-table.tsx:1366` | Have /open return enriched rows (or `enriched` flag); only refetch if unenriched; lazy-mount on tab activation |
| Chart bars (cold) | seed wait 700, floor probe ≤1,500, then getBars | 500-2,200 | `pulse-candles.ts:1346`; `trenchers-datafeed.ts:2133` | Server returns `history_floor` inside /open so the probe is unnecessary |
| Chart interactive (first open of session) | TV library load (2.5 MB main bundle) + 0.5-1 s eval/iframe; cover retire poll | 500-3,900 (measured covers) | `terminal-chart-instant-preview.tsx:122`; `terminal-chart-surface.ts:470-499` | Keep the pre-boot; move to lightweight-charts for the first view; `modulepreload` the chart chunk |
| Cold direct link boot | 5.47 MB eager JS parse; preconnect injected only after JS eval | several hundred ms to s (audit) | `src/main.tsx:130`; weight audit §1 | Static `<link rel=preconnect>` for `api-production`, `pulse-production` and `ws-production` in `index.html` (build-time env substitution like `{{OG_ORIGIN}}`); split Privy EVM and analytics off the eager graph |
| Non-English boot | top-level await on the i18n fetch | +1 same-origin RTT (~50-150) | `src/main.tsx:426` | Inline the active locale into the HTML or preload it |
| Live trade → tape row | 150 ms trailing flush | 0-150 | `use-trades.ts:39` | Leading-edge flush (paint the first row immediately, then coalesce) |
| Live trade → tape during navigation | route gate hold | ≤1,000 | `route-transition-gate.ts:21` | fine |
| Own trade → chart bubble | marks refresh throttle | ≤15,000 | `tradingview-chart.tsx:143` | Draw own fills locally (optimistic mark) from the `order_filled` user fact; keep 15 s for others |
| Header liquidity/volumes | invalidate `/pulse/token` every 4 s + 30 s poll | 4,000-30,000 staleness; 1 RTT / 4 s per open token | `use-token-view.ts:31,36` | Push these fields in room `stats`/`cohorts` frames; drop the refetch |
| Holders/top-traders freshness | WS-paced refetch | ≤20,000 | `use-holders.ts:22`; `use-top-traders.ts:16` | Room `cohorts` delta rows |
| Chart forming-bar honesty | `/candles` resync | 2,000 | `trenchers-datafeed.ts:1423` | Use room `bar` frames (already sent, unused by the datafeed) and stop the poll |
| Any pulse 429 | global gate blocks every pulse fetch | 10,000-60,000 | `pulse-backoff.ts` | Per-endpoint gate; prioritize click-time opens over warms; lower warm concurrency when near the CF 600/10 s rule |
| Chart host reconcile | 500 ms `getBoundingClientRect` interval | 500 (CPU, not latency) | `tradingview-chart.tsx:864` | Drop the interval; rely on ResizeObserver + scroll rAF |

## B.7 Top terminal contributors, ranked by user-visible impact

1. **Frankfurt round trip on every cold open** (450-760 ms p50 per request; comments cite 400-600 ms of CF + TLS + geography, `trenchers-datafeed.ts:933`). Every paint that is not pre-warmed pays at least one. Warming (hover and visible band) is the only mitigation, and a hover more than 5 s before the click re-fetches the snapshot anyway.
2. **The first TradingView boot of a session** costs 0.5-1 s of CPU, plus the fetch of the 2.5 MB library when the SW cache is cold. The measured cover tail reaches 2.7-3.9 s, and the cover retire poll adds up to 250 ms.
3. **Serial fallbacks that wait before asking.** The 700 ms /open patience before `/snapshot`, the 700 ms candle wait on the /open seed, and the 1,500 ms floor-proof wait all turn a slow /open into a ≥1.2 s header and a ~2 s chart.
4. **A duplicate `/pulse/token` fetch on cold opens**, plus snapshot seed → invalidate → refetch of `/holders` and `/top-traders`. That is 3 extra requests per open competing on the same pulse origin, and it pushes toward the CF 429 gate, which freezes all pulse HTTP for 10 s.
5. **Late preconnect and heavy eager JS** on a direct `/terminal/<mint>` link. Preconnect only starts after 5.47 MB of eager JS has parsed.
6. **Slow secondary freshness.** The 15 s marks throttle (the user's own fills are missing from the chart), 20 s holders and 4 s header card polls. This reads as "lagging" next to Axiom-style push.
7. **The 150 ms tape trailing flush** and the per-frame object churn on `useTokenView` (~10 consumers). Small, but it is on every trade.

Out of scope, noted for fork A: the chart's live bar and the header ride global `pulse_event`/`terminal_trade` WS frames, not room `bar` frames. Their delivery latency (ws.ts decode and coalescing) decides chart liveness.

# Appendix C

# C. Trading UX path + portfolio / positions / bot-notification cadence

Source: `[fe:origin/main]` @ 857c3c9a. Read-only trace. All flags quoted are code defaults (`src/lib/env.ts`). Vercel prod env can override them, and I did not check what prod actually sets.

## C.1 Flags that shape the path (code defaults)

| Flag | Default | Cite | Effect |
|---|---|---|---|
| `VITE_CLIENT_SIGNING` | true | env.ts:786-788 | prepare → sign in the browser → send → complete. When off, the blocking `POST /trade/swap` path is used, with no client timeout |
| `VITE_WARM_INTENT` | true | env.ts:807 | speculative `/trade/swap/prepare` before the click. **Only the terminal trading form arms it** |
| `VITE_BROWSER_RAILS` | true | env.ts:851 | the browser fans the signed tx out to Helius Sender, Jito and `/solana/submit` itself |
| `VITE_TRADE_PREWARM` | true | env.ts:759 | on hover or focus, warms holdings, blockhash, the relay Connection, signer chunks and a Jito preconnect |
| `VITE_SESSION_WALLET` | true | env.ts:816 | silent session-key co-sign (~3 ms) instead of Privy (229-1009 ms) |

No quote/preview request exists. The click never calls a separate quote endpoint. The quote, route and fee are built server-side inside `/trade/swap/prepare`. Affordability preflight is local, using cached holdings and the fee cache (use-terminal-market-swap.ts:199-263, 334-360; trenches-quick-buy.ts:184-203).

Auth adds no Privy round trip per trade. `apiSend` → `ensureFreshAuth` reads the local JWT and refreshes only near expiry (60 s skew). One shared `/auth/refresh` is used (api-auth.ts:510-533, 680-705, 748-756). A 401 costs one refresh plus one retry.

## C.2 Buy on the terminal: sequence (client-signed, the default path)

| # | Step | Host | Awaited by UI? | Typical / timeout ms | Cite |
|---|---|---|---|---|---|
| 0a | *Pre-click:* terminal mount opens the trade surface. It prewarms holdings, blockhash, relay Connection, signer chunks and Jito preconnect, then repeats every 15 s | st-api | no | cadence 15 000; hover cooldown 5 000 | use-trade-surface.ts:43; trade-prewarm.ts:84,99,167-260,445-448 |
| 0b | *Pre-click:* keep-alive `HEAD` to the API origin | st-api | no | every 30 000 | trade-send-keepalive.ts:51,104-108; use-trade-surface.ts:46 |
| 0c | *Pre-click:* **warm intent** fires `/trade/swap/prepare` 250 ms after the amount changes. A 4 s tick re-checks. The slot expires after 70 blocks (~28 s), a 42-block refresh, a stale price (12 s) or adverse drift (half the slippage, clamped to 1-5 %). Budget is 16 per minute; cooldowns are 60 s after a 429 and 15 s after other failures | st-api | no | debounce 250; tick 4 000 | terminal-trading-form.tsx:1065; warm-intent-runtime.ts:170-178,604-608,624-735; warm-intent.ts:57-131 |
| 0d | *Pre-click:* silent session-wallet enrolment (mounted only by the trading form). The active bit persists in localStorage | st-api | no | once | terminal-trading-form.tsx:3232; session-wallet-store.ts:17-33 |
| 1 | Click. Local validation, then `stagedFills().begin()`. The **toast "Submitting Transaction" paints in a layout effect, before the browser paints** | none | sync | ~0-16 | use-terminal-market-swap.ts:372-379 / terminal-trading-form.tsx:2151-2158; staged-fill-host.tsx:98-106 |
| 2 | `decideSessionCosign`: dynamic import of `session-wallet` plus an IndexedDB read (cold 10-80 ms chunk, 2-20 ms IDB, per the prewarm comments) | none | **yes** | ~0-5 warm, 10-100 cold | client-signed-swap.ts:262; cosign-payload.ts:69-92; trade-prewarm.ts:229-243 |
| 3 | `takeWarmForSubmit`: a hit adds 0 ms. If a warm prepare is still in flight, the click **joins it, waiting up to `INFLIGHT_WAIT_MS`** | none | **yes** | 0 on hit; up to 1 500 when joined | warm-intent-runtime.ts:457-491; warm-intent.ts:131 |
| 4 | On a miss, `POST /trade/swap/prepare` (quote + route + build, plus server co-sign). The source measured ~388 ms at ~199 ms RTT to Frankfurt (199 wire + ~125 build); staging misses cost 600-1800 ms. A co-sign refusal **re-prepares** (a second trip) | st-api (FRA) | **yes** | ~388 p50 at 199 ms RTT; timeout 30 000 | client-signed-swap.ts:289-323; api.ts:1908-1914; api-auth.ts:301-309; warm-intent.ts:8-10,73-76 |
| 5 | Sign. Session key: `signPreparedSwap` with WebCrypto, ~3 ms. **Privy fallback** (not enrolled, unsupported browser, board-only user who never opened a terminal): waits for the Privy island, then a REST hop to auth.privy.io, headless (`showWalletUIs:false`). Timeout 12 s, then fallback to the blocking `/trade/swap` | none, or auth.privy.io | **yes** | session ~3; **Privy 229-1009**; timeout 12 000 | client-signed-swap.ts:140,647-730,739-763; client-swap-signer.ts:137-145; trade-latency.ts:158-161 |
| 6 | `onDispatched(signature)` sets the staged row to `submitted`, so the **toast reads "Transaction done"** before any rail has accepted the transaction | none | sync | ~0 | client-signed-swap.ts:403-411; staged-fill.ts:14-18 |
| 7 | Send fan-out to Helius Sender (not in `secure` mode), the 2-3 nearest Jito regions and `/solana/submit`. **Fire-and-forget: the UI does not await it** | helius, jito, st-api | no | per-rail timeout 6 000 | client-signed-swap.ts:418-428,538-567; browser-rails.ts:119,376-398 |
| 8 | `POST /trade/swap/complete`, run in parallel with step 7. It returns `status:"submitted"` (it does not wait for confirmation). **The Buy button stays disabled (`submitting`) until this returns.** On error, the result resolves `unknown` and never retries | st-api | **yes (button)** | ~1 RTT + server; timeout 30 000 | client-signed-swap.ts:438-470; api.ts:2057-2065; use-terminal-market-swap.ts:308,568-570 |
| 9 | Confirmation arrives over the WS as a `trade_executed` frame and moves the row to `confirmed`. The toast auto-dismisses after 2 500 ms. There is no confirmation toast. Holdings settle **only at confirmed** | st-ws `/ws` | no (row) | ~500-700 after send (source comment) | staged-fill-host.tsx:155-166; staged-fill.ts:5-24,693-719; staged-fill-store.ts:140-200 |
| 10 | **Lost-frame watchdog:** a `submitted` row with no terminal frame is swept to `unknown` and quietly dismissed | none | no | watchdog 90 000; sweep every 15 000, so **90-105 s** | staged-fill.ts:57,554-557; staged-fill-host.tsx:59,171-174 |
| 11 | Post-confirm portfolio: an own `terminal_trade` or `user_holding_update` frame patches the cache instantly. `reconcileAfterSwap` refetches realized, activity and trades now, and **holdings and positions after 6 000 ms**. That reconcile is throttled to 3 500 ms | st-api | no | 6 000 deferred refetch | use-portfolio-live-refresh.ts:18,113-146; portfolio-refetch.ts:1439-1451 |
| 12 | The warm slot is consumed, so an immediate re-warm fires via `setTimeout 0`. The settle calls `nudgeRewarm` because the balances moved | st-api | no | 0 | warm-intent-runtime.ts:492-515,566 |

Fallback paths:
- `CLIENT_SIGNING` off, a latched refusal (`clientSigningUnsupportedThisSession`), a sign failure or timeout, or a wallet or cosign mismatch → `executeSwap` → `POST /trade/swap`, which is **held open until settle and has no client timeout**. That is ~1062 ms p50 with 672 ms of confirm (client-signed-swap.ts:238-243,355-399,802-824; api.ts:1781-1802; staged-fill.ts:7-9).
- A sign failure after a real prepare costs the whole prepare **plus** the full blocking swap.

Click → "Transaction done" (visible) ≈ step 2 + step 3/4 + step 5:

| Case | Estimate |
|---|---|
| Best case (warm hit, session key) | **~5-20 ms** |
| Warm miss, session key | **~400 ms + RTT** |
| Warm miss, Privy | **~600-1400 ms** |
| Button re-enabled | above + /complete RTT (~200-400 ms from India/US) |

## C.3 Quick-buy (board rows, Discover, navbar strips, watch feed, trackers)

Everything funnels through `executeTrenchesQuickBuy` → `submitSwap` (trenches-quick-buy.ts:123-243).
- **No warm intent.** `useWarmIntent` is only used at terminal-trading-form.tsx:1065. So **every quick buy pays a live `/trade/swap/prepare`**: ~388 ms at 199 ms RTT, 600-1800 ms observed on thin pools.
- The instant-trade panel and the position-sell dialog (`useTerminalMarketSwap`, terminal-instant-trade-panel.tsx:161, terminal-position-sell-dialog.tsx:80) also skip warm intent.
- The trade prewarm on hover (`noteTradePrewarmIntent`, called from terminal-chart-warm-scheduler.ts:639) warms only the global state: holdings, blockhash, signer chunks and the relay. That saves chunk and TLS cost, not the prepare RTT. It is capped at one generation every 5 s (trade-prewarm.ts:99,409-416).
- Session co-sign on the board only works if `trenchers.sessionWallet.active` was set by an **earlier terminal visit**, because `SessionWalletEnrolment` mounts only in the trading form. A fresh or board-only user signs through **Privy, 229-1009 ms**.
- Optimistic UI is the same: the staged row is painted at the click (trenches-quick-buy.ts:206-213).

## C.4 Portfolio / positions / balances / bot cadence

| Surface | Mechanism | Cadence ms | Cite |
|---|---|---|---|
| Holdings (shared query) | refetchInterval / staleTime | 30 000 / 20 000 | use-portfolio-holdings-query.ts:50-62 |
| `/portfolio` (PnL, total) | refetchInterval / staleTime | 30 000 / 20 000 | use-portfolio.ts:221-222 |
| `/portfolio/realized` | refetchInterval / staleTime | 60 000 / 45 000 | use-portfolio.ts:232-233 |
| Persisted positions ledger | refetchInterval, always revalidate | 30 000 | use-persisted-positions.ts:172-178 |
| Terminal token position (sell sizing) | refetchInterval, always revalidate | 30 000 and 60 000 | use-token-position.ts:103-139 |
| Own mint fills | refetchInterval / staleTime | 30 000 / 10 000 | use-own-mint-fills.ts:180-183 |
| Wallet list balances | `setInterval` tick → **raw `fetchPortfolioHoldings` × N wallets, bypassing the query cache and dedupe** | 30 000 | use-wallets.ts:229,285-300 |
| Wallets address list | refetchInterval | 60 000 | use-wallets.ts:127 |
| Embedded wallet balance chip | refetchInterval (default) | 30 000 | use-embedded-wallet-balance.ts:147,156-159 |
| Live PnL ticker overlay | WS `UserPnlTicker`; the poll is the backstop | live | use-portfolio.ts:258-263 |
| Own fills and balance changes | WS patch now; holdings reconcile deferred | 3 500 throttle; 6 000 defer | use-portfolio-live-refresh.ts:18; portfolio-refetch.ts:1450 |
| Reconnect refetch | retry; pin grace | 3 000; 30 000 | portfolio-refetch.ts:678,745 |
| Fee recommendation | one REST fetch, then WS `fee_recommendation` push (server mirror ticks 3 s); no poll | staleTime 10 000 | use-fee-recommendation.ts:66-99 |
| Open orders | WS `order_filled` / `order_failed` invalidation; backstop | 60 000 | use-order-fact-invalidation.ts:31-47 |
| Bot watch feed | WS `bot_watch_update` (server-throttled 250 ms/mint), rAF-coalesced; prune sweep; REST reconcile only when WS silent | prune 1 000; row TTL 90 000; silent reconcile 15 000; buy beats 1 000 / 4 000 | bot-watch-store.ts:88-105,374,492-504,763 |
| Bot notifications (bell) | WS stream; `resyncSince` on reconnect or `user_resync`; retry backoff | 500, 1 500 | bot-notification-store.ts:103-114,219 |
| Bot overview stats | tick; refresh debounce | 2 800; 1 200 | use-live-bot-overview-stats.ts:21-22,509,535 |
| Global bot trades | live refetch debounce | 1 500 | use-global-bot-trades.ts:69,388 |
| Bot "live positions" | **synthetic demo ticker** (DEMO_MINTS), not network data | 3 200 (+0-1 000 jitter) | use-live-bot-positions.ts:7-15,131-134 |
| First-trade gate | WS `bot_trade_opened/closed` plus a `getBotStats` poll | 15 000 | use-first-trade-gate.ts:22,55-67 |
| Bot trade pending (Sell button, toast) | timeout before release | 75 000 | bot-trade-pending.ts:134 |

## C.5 Latency table rows

| User action / view | Mechanism | Delay (ms) | file:line | Fix idea |
|---|---|---|---|---|
| Quick-buy from a board, Discover or navbar row | no warm intent, so a live `/trade/swap/prepare` at every click | ~388 at 199 ms RTT; 600-1800 on a miss | trenches-quick-buy.ts:215; warm-intent-runtime.ts:624 (terminal-only use) | Arm the warm intent for the hovered or top-N rows at the preset amount (hover intent is already debounced). Or move prepare to an edge or regional build |
| Instant-trade panel / position-sell dialog | same: `useTerminalMarketSwap` never calls `useWarmIntent` | ~388+ | use-terminal-market-swap.ts:380; terminal-instant-trade-panel.tsx:161 | Call `useWarmIntent` from `useTerminalMarketSwap` |
| Any trade, user not enrolled in session key (board-only or first visit) | Privy headless `signTransaction` (island wait + auth.privy.io REST) | 229-1009; timeout 12 000 | client-signed-swap.ts:700-730; trade-latency.ts:160 | Mount `SessionWalletEnrolment` at app shell (post-login), not only in the trading form |
| Terminal Buy, warm slot in flight | click joins the in-flight prepare | up to 1 500 | warm-intent.ts:131; warm-intent-runtime.ts:477-480 | Fine as designed; surface the reason metric |
| Terminal Buy, warm slot stale (`price_stale` / `price_drift` / `balance_moved`) | fences refuse, so a live prepare runs | +388 to +1 800 | warm-intent.ts:57-118 | The drift re-warm is gated on 60 s interaction; consider re-warming on price frames for the focused mint |
| Co-sign refused or rejected | re-prepare without co-sign (2nd RTT) | +~388 | client-signed-swap.ts:306-319 | Latch earlier (already `noteCosignUnsupported`) |
| Sign failure or timeout after prepare | blocking `/trade/swap`, no client timeout, holds until confirm | +~1062 p50 on top of the prepare already spent | client-signed-swap.ts:384-399; api.ts:1794 | Keep; alert on fallback rate |
| Buy button re-enable / second click | `submitting` held until `/complete` returns | prepare + sign + 1 RTT (~400-800 from India) | use-terminal-market-swap.ts:308,569; terminal-trading-form.tsx:1368 | Release the button at `onDispatched` (signature exists; idempotency key per click already) |
| Toast "Transaction done" | painted at signature, before any rail ack | 0 after sign | client-signed-swap.ts:408 | OK (optimistic); the copy is arguably ahead of truth |
| Lost `trade_executed` frame | watchdog + sweep | 90 000-105 000 | staged-fill.ts:57; staged-fill-host.tsx:59 | Poll a signature-status endpoint at ~3-5 s after `submitted` instead of waiting 90 s |
| Holdings/positions after confirm | deferred reconcile | 6 000 (+3 500 throttle) | portfolio-refetch.ts:1450; use-portfolio-live-refresh.ts:18 | Instant patch already covers the amount; USD/PnL columns lag 6 s |
| Wallet list / balances popover | raw holdings fetch × N wallets, 30 s tick, off query cache | 30 000 staleness; N parallel reqs | use-wallets.ts:229,288-300 | Route through `usePortfolioHoldingsQuery` (dedupe + WS patches) |
| Balances chip vs holdings | 30 s polls | up to 30 000 stale without WS frame | use-embedded-wallet-balance.ts:147 | Relies on `user_balance_update` WS; poll is backstop only |
| First bot trade detection | 15 s poll + WS | ≤15 000 if WS misses | use-first-trade-gate.ts:22 | OK |
| Bot pending Sell release | timeout | 75 000 | bot-trade-pending.ts:134 | OK (safety) |
| Pre-click idle cost on terminal | prewarm every 15 s + keep-alive every 30 s + warm-tick every 4 s | background | trade-prewarm.ts:84; trade-send-keepalive.ts:51; warm-intent-runtime.ts:608 | Fine; this is what makes terminal Buy fast |

## C.6 Ranked FE-side trade contributors (user-visible)

1. **Board, Discover and navbar quick-buy never use warm intent.** Every click pays a live prepare: ~388 ms at 199 ms RTT, 600-1800 ms on a thin pool. On the terminal the same click can be ~5-20 ms. This is the largest gap against Axiom's "instant" feel on the Pulse board.
2. **Privy signing whenever there is no session key**, at 229-1009 ms. Enrolment only mounts in the terminal trading form, so board-first and new users hit Privy.
3. **Warm-slot misses on the terminal** (stale price, adverse drift, balance moved, debounce, a click within 250 ms of typing): +388 to 1800 ms. The in-flight join can wait up to 1.5 s.
4. **Sign or co-sign failure fallbacks** double the round trips: prepare plus the blocking `/trade/swap` at ~1062 ms p50, or a second prepare.
5. **The button stays disabled until `/complete` returns**, which blocks rapid follow-up clicks by roughly one extra RTT.
6. **A lost confirmation frame** leaves the row "landing" for 90-105 s, with no status poll.
7. **Post-fill PnL and USD columns** reconcile 6 s later (the amount itself patches instantly).
8. **`useWalletList`** shows 30 s stale balances and issues N un-deduped holdings requests.

The app already does the following well, so these need no fix: optimistic staged row at click (layout effect), no quote round trip, local JWT with no per-trade Privy token fetch, fire-and-forget multi-rail send, WS-pushed fees, orders and confirmation, and the preconnect/keep-alive on the send origin.
