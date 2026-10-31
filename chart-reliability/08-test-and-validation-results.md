# Test and validation results

Status: 2026-10-31 ~10:30Z. Wave 1 PRs open, none merged, nothing deployed.
Every "PASS" below is a local vitest run or a GitHub CI job; nothing has been
observed in a browser or in production since the fixes were written.

## Baseline (before any change)

See `BASELINE.md`. Per tab on a 1s busy token: ~2 rebuild cycles/min, 6 server
candle reads per cycle (24/min), `/marks` + `/marks/wallets` 9/min each, bubbles
wiped every cycle, Trades tab frozen 48 min. Fleet: candle reads ~30/min mean,
peak 296/min during that session.

## Wave 1 PRs

| PR | Regression tests (fail before / pass after) | Local suites | CI |
| --- | --- | --- | --- |
| PR-A fe#10713 reset proof | `chart-reset-proof-datafeed.test.ts`: 9 tests; 8 fail on pre-change source (T1 batch + storm, T2 floor memo survives swap, T3 dead subscription, T4 caller tags + call-site scan); 1 is a guard that passes both ways by design | `src/lib/tradingview/` 138 files / 2459 tests PASS; 6 dependent files PASS | pending (bundle/lint/test); Greptile pre-push 5/5 |
| PR-B fe#10712 bubbles keep | `chart-bubbles-keep.test.ts`: 11 tests, all fail on origin/dev (some on missing API, most on behaviour) | `src/lib/tradingview/` 138 files / 2462 tests PASS + agent-marks controller test | pending; Greptile pre-push 5/5 |
| PR-C fe#10711 tape liveness | 5 new files, 9 cases; 6 fail on origin/dev source (watchdog, layout-unmount clear, 2 hydrate-merge, empty signature, 5 s age hold); the age-hold pre-fix failure was on a missing helper (being made behavioural) | hooks + lib + components/terminal + layouts: 220 files / 2423 tests PASS; eslint clean except a pre-existing purity warning | lint PASS, test PASS, bundle FAIL (2 tsc errors: TS2554 in the age-hold test, TS1294 erasableSyntaxOnly in tape-watchdog.ts) -> fix in progress |
| PR-D st#4150 backend finals | `room_bars_tests.rs`: usd leg attached / missing+counter, final-changed naming + counting, follow_new_close restate-once | none local (no cargo) | task-CI: fmt, clippy -D warnings, test build, default workspace tests PASS; ignored tests + doctests were still running; PR CI pending |

Existing tests changed (each encoded the contract the PR replaces; rewritten, not
deleted): PR-A `first-paint-truth-datafeed.test.ts` "heals that never stop" (old:
past the re-reads it reloads blind; new: reset only after the 15 s chase deadline,
`visibleReloads` 0, >= 1 proven swap, every heal on screen afterwards). PR-B
`marks-unsettled-retry.test.ts` (3 budget tests -> owed state),
`agent-marks.test.ts` (budget -> owed), `bubble-in-place.test.ts` (TTL expiry ->
answered from memory; in-window delivery), `trade-marks.test.ts` (kept set expired
-> answered from memory).

## Integration

The three FE branches merge onto `origin/dev` without textual conflicts
(`git merge-tree`, 10-31). A scratch worktree `fe-wt-chart-int` holds the
three-way merge (51a3cad46); the combined suite run is recorded below when it
finishes.

Combined suite (tradingview + hooks + terminal components + layouts + tape/trade
libs) on the three-way merge at 51a3cad46 (PR-B head a92f9c6d9): **355 files /
4829 tests PASS** (10-31 ~10:00Z, 145 s). Re-run with PR-B head b354d9fc0 (merge ad5ed93fb), tradingview + terminal components: **207 files / 3333 tests PASS**.

## What is NOT validated yet (and how it will be)

| Gap | How to close |
| --- | --- |
| Behaviour in a real browser on a 1s busy token (rebuild rate, bubble stability, tape liveness) | Anand or a logged-in e2e run on dev after merge: `__chartServerBars()` (`visibleReloads` 0, `resetsByCaller`), `__chartMarks()` kept-served vs misses, `__tapeWatchdog()`, 10 min idle |
| Server-side read volume per tab | indexerd "terminal candle read" lines for one mint: no 86400/518400/page/res=60 reads after first paint |
| Path A vs Path B (unchanged finals vs real changes) | `st_indexer_room_bar_final_changed_total{reason}` on dev after PR-D deploys |
| USD-basis artefact on history-drawn buckets (CR-30) | `__chartFirstPaint()` `replaced`/`confirmed` in USD vs SOL on the same token |
| Trades-tab freeze root cause | DevTools checklist 06 §9.A on a frozen tab; the watchdog masks it meanwhile and counts recoveries |
| Type-check of PR-A/PR-B | CI `bundle` job (pnpm build) |
| Long-session memory growth | heap snapshots at 0 / 30 / 120 min (06 §9.B) |
| Stress / fault injection (reconnect storms, ws restarts, bursts) | not built; the datafeed replay tests cover single-series storms only |
