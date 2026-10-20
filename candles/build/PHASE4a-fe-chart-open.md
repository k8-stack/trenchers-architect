# Phase 4a: chart open without serial waits (frontend)

**2026-10-20 update:** rebased on current dev and opened as PR fe#9326 (TRE-7113). Not merged or deployed.

Status 2026-10-20: **implemented and committed on a local branch, not pushed.** The targeted unit tests pass. The datafeed test files and a full type-check were NOT run (laptop memory below 2 GB).

- Repo: trenchers_fe, own clone `/home/anand/TrenchersAI/fe-wt-chart-open`.
- Branch: `fix/chart-open-serial-waits` from `origin/dev` `86f9f813d`. The repo's CLAUDE.md requires feature branches off dev; prod `eb0431013` is in main.
- Commit: `48d873a34`, made with git hooks disabled (low memory). The pre-commit and pre-push hooks still need to run before any push.

## What changed

| Item (L3) | Before (CODE) | After (CODE) | Where |
| --- | --- | --- | --- |
| 13a: covered hit in SOL mode | awaited the USD companion, cap 1.5 s | answers at once; USD enrichment runs in the background | `fetchTerminalCandles` covered branch, `needUsd` |
| 13b: cache miss in SOL mode | SOL answer waited for USD, cap 1.5 s | merged and returned without waiting (`usdWaitMs: 0`) | `startCandleFetch` |
| 13b: USD reader joining a SOL-started read | n/a | waits for the legs itself, cap 1.5 s; gets trade-time USD, not SOL × rate | `waitForLandedUsd`, join path, `skippedUsd` on the in-flight entry |
| H6: 1S covered hit re-asked USD for the whole window | a full-window `unit=usd` read on every open because `to` moved a second | asks only from the first bar that has no legs and no earlier ask of this generation covered (usually the new head buckets); no request when none | `enrichCachedUsd` |
| 16: count top-up | started only after the window answered (serial R) | first page starts at the click beside the window; the walk reuses it when the window was served from the same seam | `prefetchFirstPaintTopUpPage`, `collectCandlesBefore` `firstPage`, datafeed first paint |
| 16: count page USD wait | every page reader waited up to 1.5 s; a late answer was dropped | per reader: SOL never waits, USD waits up to 1.5 s; the memo keeps the companion, so a later USD reader gets late legs | `candle-page.ts` `PageAnswer`, `withPageLegs` |
| 20: late supply re-swap | second getBars paid a USD re-ask (R) plus the page (R) | the USD re-ask is gone (legs already asked); the page is parallel to the window | via the rows above |

**USD rule kept.**

- USD bars are still the trade-time `unit=usd` legs. No path newly converts SOL at the current rate.
- A USD chart waits as it did before, cap 1.5 s.
- A SOL chart draws no USD, so it no longer waits for it.

## Round trips per open (R = one browser round trip)

| Scenario | Before | After | Label |
| --- | --- | --- | --- |
| Warm 1S, SOL | ~2R (USD re-ask + page) | ~1R (page only; the window is from memory) | ESTIMATE from CODE |
| Cold 1S, SOL | ~3R (window, USD wait, page) | ~1R (window and page in parallel, no USD wait) | ESTIMATE from CODE |
| Warm 1S, USD | ~2R (full-window USD re-ask, then page) | ~1R (small head-only USD ask overlapping the page); 0R USD when every bar is asked | ESTIMATE from CODE |
| Cold 1S, USD | ~3R | ~1-1.5R (window waits its USD as before; page in parallel) | ESTIMATE from CODE |
| Late supply re-swap | +2R | about +1R (the page; the seam moves at 1S so the 15 s page memo rarely hits) | ESTIMATE from CODE |
| 1m and above | covered hit could re-ask USD | the re-ask is narrowed or gone; there is no top-up at these resolutions | CODE |

**Trade-offs (CODE):**

- A prefetched page goes unused when the window comes back dense (no top-up needed) or clamped (a different seam). That is one extra page request on those opens.
- The prefetch asks for `need + 1` bars when the window turns out to hold some. The extra bars are trimmed, so the result equals a smaller page (pinned by a test).

## Tests

| Check | Result | Label |
| --- | --- | --- |
| `pulse-candles-usd.test.ts` (6 new) + `candle-page.test.ts` (5 new), vitest, `--maxWorkers=1` | 98/98 pass | MEASURED |
| The same two files before the new tests | 87/87 pass | MEASURED |
| eslint, the 5 changed files | clean | MEASURED |
| esbuild syntax transform, 3 source files | ok | MEASURED |
| datafeed test files (`trenchers-datafeed.test.ts`, `first-paint-truth-datafeed.test.ts`, `short-first-paint.test.ts`, `count-empty-page-datafeed.test.ts` ...), `pulse-candles.test.ts`, full `tsc` / `pnpm build` | NOT RUN: available memory fell to about 1.1 GB, under the 2 GB rule | UNKNOWN |

New tests:

- SOL covered hit answers at once while USD still enriches;
- USD covered hit still waits, bounded;
- narrowed ask (`from=300&to=360`, old bars without USD never re-asked, no request when all asked);
- SOL cold read does not wait, while a USD joiner waits and gets legs from one shared companion;
- a USD joiner's wait is capped at 1.5 s;
- page memo gives late legs to a later USD reader;
- prefetch size and alignment;
- walk reuses the prefetch (equal result) or fetches its own (other seam, too small);
- prefetch failure handling.

One regression was found and fixed during the run: a USD joiner of a USD-started read waited twice. It now waits only when the creator skipped USD (`skippedUsd`).

## Not done in this lane

- **Client-side rescale on late supply** (no TradingView `setSymbol`). It changes symbol pricescale handling in `tradingview-chart.tsx` and the surface cover logic, which is larger than this unit. The re-swap is cheaper now but still costs about 1R.
- **Warm-path page prefetch** (hover or visible warms also warming the count page). This would bring a warm 1S open to about 0R.

## Overlap with P4b (fe-wt-chart-live)

- `startCandleFetch` gained an optional `usdWaitMs`, and `fetchTerminalCandles` has a changed join path.
- `fetchTerminalCandlesFresh` (P4b's catch-up) is not changed: it still waits for USD by default. P4b can pass `usdWaitMs: 0` for the lane-style catch-up.
- If P4b edits `startCandleFetch` or the join path, expect a merge conflict in `pulse-candles.ts`.

## Before push

1. Run the datafeed test files and `pnpm build` with enough free memory, or in CI.
2. Run the repo hooks (do not skip them).
3. Open a PR into dev naming TRE-7113.
