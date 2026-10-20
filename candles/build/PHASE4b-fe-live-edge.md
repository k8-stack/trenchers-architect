# Phase 4b: frontend live edge

**2026-10-20 update:** rebased on current dev and opened as PR fe#9327 (TRE-7113, stacked on #9326). Not merged or deployed.

Status 2026-10-20: **code and tests are committed locally; no test has been run.** The laptop had 1 GB available, under the 2 GB bar, and the clone has no `node_modules`. Nothing is pushed.

- Clone: `/home/anand/TrenchersAI/fe-wt-chart-live`
- Branch: `fix/chart-live-edge`, cut from **origin/dev `86f9f813d`**. The repo's CLAUDE.md requires feature branches off `dev`; the brief's "origin/main" was overridden by the repo docs.
- Commit: `899ffa3da`

## Findings re-verified on dev (CODE)

| # | Claim from L3 | On dev | Label |
| --- | --- | --- | --- |
| 1 | The catch-up waits on USD before the live edge moves | `readCatchUp` calls `fetchTerminalCandlesFresh`, then `startCandleFetch`, then `usdLegsWithin(usdCompanion)`: up to `USD_COMPANION_WAIT_MS` = 1,500 per read (`pulse-candles.ts:2083-2165`, `:633`). | CODE |
| 1b | The catch-up recovers only the gap | Already true: reads start at the bar on screen and walk one served window at a time (`trenchers-datafeed.ts` readCatchUp, `catchUpCursorSec`). | CODE |
| 1c | Buffered room bars are not drawn during catch-up | True and correct. TradingView's realtime callback can only update the newest bar or append a newer one, so drawing a room bar ahead of an unproven gap leaves the gap drawn by nothing. Not changed; the faster read shortens the hold instead. | CODE |
| 2 | An older answer can overwrite a newer correction | The cache merge is generation-guarded (`currentCandleGeneration`). But the catch-up `.then` and the poll `.then` draw the answer straight onto the forming bar with no generation or order check. | CODE |
| 3 | Provisional bars are not re-settled on tab return | Server-mode settle reads run every 20 s, but `resync` skips a hidden tab while the fixed age (`CANDLE_SETTLE_SEC` 90 + grace) keeps counting. Then `onVisible` calls `resync()`, which is a no-op in server mode. A tab hidden past the age never re-settles. | CODE |
| 4 | A half-open socket freezes the live edge 45-55 s | `STALE_THRESHOLD_MS` 45,000, checked every 10,000 (`ws.ts:1410-1412`). | CODE |
| 4b | Server heartbeat | **30 s**, not 1 s: st-ws `manager.rs:7444` `interval(30s)` ping sweep. The server has no reply to a client ping (`ClientMessage` has only `Pong`). The L3 note "heartbeat is 1 s" is wrong. | CODE (backend origin/dev, read-only) |

## Changes

| Item | Change | Files |
| --- | --- | --- |
| 1 | Catch-up passes `usdWaitMs: 0` in SOL mode, so no USD wait before the live edge moves. A late USD companion still lands in the cache. USD mode is unchanged, so a USD chart never shows SOL x rate for a bar whose trade-time legs are seconds away (standing rule). | `pulse-candles.ts` (`usdWaitMs` option), `trenchers-datafeed.ts` |
| 2 | `createReadOrder`: an answer is drawn only if `terminalCandleGeneration(mint)` is unchanged since the read was sent and no newer read of the subscription was drawn. Applied to the catch-up and the 2 s poll. | `live-edge-guards.ts`, `trenchers-datafeed.ts` |
| 3 | `settleReadsDone` stops settle reads when the backend proves the painted window final (`terminalCandleProvenThrough * 1000 >= paintedAt`). Otherwise it reads up to `SETTLE_UNPROVEN_MAX_MS` (10 min; prod `complete_to` p99 395 s). A backend stating no proof keeps the old fixed age. A hidden tab's settle tick reads nothing, spends nothing, and owes one read, made by `onVisible` in server mode. | `live-edge-guards.ts`, `trenchers-datafeed.ts` |
| 4 | Adaptive staleness for a busy, visible socket: dead after 4x its own largest message gap over 120 s, clamped 12-45 s, needing 30 messages in the window. The watchdog checks every 2 s. Quiet sockets, hidden tabs, and the visibility and bfcache returns keep 45 s. Flag `VITE_WS_ADAPTIVE_STALE` is on by default; `=0` restores the fixed rule and the 10 s check. No backend change needed. | `ws-stale.ts`, `ws.ts`, `env.ts` |
| docs | Catch-up, read-order and settle rules; staleness watchdog | `docs/terminal-chart.md`, `docs/websocket-bus.md` |

Expected effect (ESTIMATE, not measured):

- SOL-mode catch-up is up to 1.5 s faster per read.
- A half-open busy socket is detected in about 12-14 s instead of 45-55 s.
- Settle reads stop earlier when finality is fast, and continue correctly when it is slow.

## Tests

| Test | Status |
| --- | --- |
| `src/lib/ws-stale.test.ts`: threshold rules, the 45 s ceiling, quiet/hidden/flag-off fallbacks, window bounds | written, NOT run |
| `src/lib/tradingview/live-edge-guards.test.ts`: order, generation, single admit, settle by proof / unproven cap / legacy age | written, NOT run |
| `tsc --strict --noUnusedLocals` on the two new modules (main checkout's tsc, deps not needed) | **pass** (MEASURED) |
| Scope check of the new datafeed variables (brace-depth scan) | all uses in scope (MEASURED) |
| Full `tsc -b`, lint, existing suites | NOT run: needs `pnpm install`, too heavy at 1 GB free |

## Risks

- **Existing datafeed tests may assert the old settle cadence or read counts.** Examples: `first-paint-truth-datafeed.test.ts`, and settle reads now continuing past 95 s when the backend states an older `complete_to`. They may also assert catch-up timing that included the 1.5 s USD wait.
- **`ws.test.ts` and friends:** a test that sends 30+ messages and then sits silent 12-44 s while expecting the socket to stay open would now see a close. None was found in a quick grep, but this is not exhaustive.
- **A false close on a real server pause** of 12 s or more on a busy socket costs one reconnect and re-hydrate. Opt-out flag exists.
- **Settle reads can run longer** (up to 10 min, one per 20 s per open chart) while `complete_to` lags. That is more reads than today in the slow-finality case, and fewer when finality is fast.
- **Joined requests:** a joiner of a catch-up's inflight request gets the SOL answer without waiting for USD. Its legs arrive via the cache later.

## Overlap with P4a (fe-wt-chart-open)

- I touched `startCandleFetch` and `fetchTerminalCandlesFresh` only by adding an optional `usdWaitMs`, defaulting to the old behaviour. P4a's USD hit re-ask (`pc:740`, `:3085`, `USD_HIT_WAIT_MS`) and count top-up are untouched.
- If P4a also changes `usdLegsWithin` call sites in `startCandleFetch`, expect a small merge conflict at that one line.
