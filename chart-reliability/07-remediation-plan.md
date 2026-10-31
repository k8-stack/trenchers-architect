# Remediation plan

Status: 2026-10-31, v1 (after audits; before any code change). Ordered by the
brief's priority: 1 data correctness, 2 races/stale state, 3 unnecessary resets and
refetches, 4 recovery, 5 flicker, 6 cost, 7 observability/maintainability.
Each item names the invariant it restores. No debounces, no new timers, no caps
unless the omission is observable.

Branch/PR rules: FE PRs to `dev` first; one coherent change per PR; every PR carries
a regression test that fails on `origin/dev` and passes with the fix; no local
`pnpm build` (CI); no Co-Authored-By trailer; PR body ends with the
"Generated with Claude Code" line. Backend PRs the same, no local cargo.

## Wave 1 (this session): frontend, three PRs

### PR-A `fix/chart-reset-proof` — the rebuild loop (CR-10, CR-11, CR-12, CR-22, CR-21)

Invariants:
- I-A1 **No blind reload for a bounded ask.** A reset ask that names a bucket is
  answered only by a read that covers every ask made before the reset runs. When asks
  keep arriving, the read is re-issued from the earliest asked bucket; it is never
  dropped and never replaced by a reload-without-proof. (`visible_reload` must be
  unreachable from `older_bucket` / `bar_reset` / `on_screen`; it remains only for
  whole-window asks whose read failed.)
- I-A2 **A closed-bucket correction is owed to the batch, like a patch.** An
  `older_bucket` difference is written into the candle cache and the patch queue and
  flushed on the TRE-7524 batch clock (quiet pointer, 5-minute gap) unless it changes
  a VISIBLE candle's close by more than the chart's price tick and the bucket is not
  one of the newest two (then the governed swap path runs, with proof as in I-A1).
- I-A3 **A proven floor survives a rebuild.** "No candles older than T0 at
  generation g" is a monotone fact; it stays valid for every later instant while g
  is unchanged. The swap commit and the plain drop replace closed buckets and must
  NOT bump the generation (`refresh`/backfill/global-refresh keep bumping).
- I-A4 **A dead subscription writes nothing.** `alive=false` at `serverBarStops`,
  checked in `drawLive`, the resync/catch-up continuations and `startRead`
  completions.
- I-A5 **Every `resetData` is counted by caller.** One counter at `resetChartData`
  keyed by a caller tag, exposed in `window.__chartServerBars()` (or a sibling), and
  included in the sampled client telemetry.

Files: D (server-reset pipeline ~8560-9560, `onOlderRoomBar` 9684-9755, bar-patch
10632-10801), P (`invalidateTerminalCandleCache` ~2150, `PreparedTerminalCandleReload`
4208-4271), F (`interpret` 220-260, `knownOlderHistoryBefore` 300-316), ABS:316-350,
server-live-bar.ts outcome counters, series-reset-governor.ts.

Regression tests (vitest, deterministic room-frame replay like
`first-paint-truth-datafeed.test.ts`):
1. 1S server mode, finals arrive once per second for 60 s, every third final differs
   from the drawn bar, reads take 1.5 s: assert zero `visible_reload`, at most one
   governed swap per batch window, and that every differing bucket is corrected on
   screen after the batch flush.
2. Rebuild then first request: the floor probe is answered from memory (no
   `res=60` request, no page walk) when the generation did not move.
3. Unsubscribe during an in-flight read: no ledger write after `serverBarStops`.
4. Counter test: each reset path increments its own tag.

### PR-B `fix/chart-marks-keep` — bubbles survive candle rebuilds (CR-13, CR-14, CR-15, CR-16, CR-17 part)

Invariants:
- I-B1 **A candle-only rebuild never refetches or refolds bubbles.** `keepMarks`
  answers from the painted ledger for any ask inside the union of covered spans; a
  span that reached the live edge WHEN PAINTED covers every later `ask.to` (the tail
  belongs to the pending lane and the diff swap). No wall-clock TTL; the kept entry is
  cleared only by an interval/symbol change or a clear.
- I-B2 **Pending fills never replace the durable answer.** Paint pending at once, but
  keep the ask open and deliver the durable lanes as a diff when they land; no
  per-mount budget.
- I-B3 **Staleness means the selection or interval changed, not that the viewport
  moved.** Reconcile swaps for an older window still deliver the ids inside it.
- I-B4 **An unsettled or shed answer never removes a bubble or records coverage.**
  `cohorts_settled:false` for cohort-dependent kinds = lane missing for removals and
  coverage (adds allowed).
- I-B5 **A complete answer is the truth for its window.** Full reads emit tombstones
  for painted in-window ids they no longer contain (like the optimistic path).

Files: ABS (`keptCoveredWindow` 383-402, `takeKeptMarksAnswer` 429, swap/stale
874-885, periodic 1023-1040), D (`getMarks` 6798-7760, `paintPendingImmediately`
7101, `marksPrefetchLaneMissing` 2795-2823), marks-unsettled-retry.ts,
visible-range-marks-refresh.ts, tradingview-chart.tsx:2137/2170.

Regression tests: (1) `resetChartData({keepMarks:true})` 15 s after the last answer
with the window at the live edge -> zero `/marks` requests and the same ids
re-delivered; (2) pending fill then durable answer -> both delivered, no budget
exhaustion after 4 cycles; (3) a swap for an older window on a moving viewport is
applied, not dropped; (4) `cohorts_settled:false` answer -> no removals, no coverage.

### PR-C `fix/tape-liveness` — the frozen Trades tab (CR-04, CR-18, CR-19)

Invariants:
- I-C1 **A tape under a live token never stays silent.** If room liveness reports
  silence on the `trades` kind for longer than the room heartbeat window while another
  live feed for the same mint advanced (header price / live bar), the tape refetches
  once and re-acquires the room lease; a rAF flush that did not fire within one frame
  budget is flushed by a timeout fallback.
- I-C2 **The age ticker is never held for longer than a route transition can take.**
  Bound the skip by `MAX_HOLD_MS`; reset `committedPathname` when AppLayout unmounts.
- I-C3 **Duplicate rows are impossible by key.** Verify with the DevTools checklist
  (06 §9.A) and add an invariant test that `mergeTapeBatch` never yields two rows
  with one signature; if the duplicate is a second mounted `TradesView`, fix the
  mount.

Files: hooks/use-trades.ts, hooks/use-live-age.ts, lib/route-transition-gate.ts,
layouts/app-layout.tsx, hooks/use-terminal-room-liveness.ts, lib/terminal-trade.ts.

Regression tests: (1) room frames stop while a pulse price tick advances -> one
refetch + re-acquire; (2) gate pending for 5 s -> ages advance after `MAX_HOLD_MS`;
(3) layout unmount clears the committed pathname; (4) merge invariant.

## Wave 2: backend (after Wave 1 evidence)

- PR-D (st-indexer rooms) **Finals carry what the client needs.** Reload-built finals
  keep the `usd` leg (CR-20); `follow_new_close` must not restate an open the client
  drew (01a D4); document the FINAL-confirmation contract (01a D1, docs contradict
  code); emit `st_indexer_room_bar_final_changed_total` (final differed from its
  provisional) so Path A vs Path B is measurable.
- PR-E (st-indexer marks) `as_of` on marks answers (CR-26); aggregate legs per
  signature so top-K ranks transactions (CR-17); cache + single-flight the wallet lane.
- PR-F (st-ws-server) `bar_seq`/`epoch` continuity at the relay; fix `kicked` and
  `lagged` labels (CR-24); client-telemetry sampling rule documented.
- PR-G (st-ws client) `stale_close` rule: gather CR-35 evidence first, then make the
  rule visibility- and long-task-aware (CR-05).

## Wave 3: cost and hygiene

- `useTokenView` slices + memo boundary around the chart tree; one shared pulse
  listener per mint (CR-23). `positionHost` write-if-changed + visibility gate.
  Compact tape windowing.
- Ledger/tombstone pruning (05 D13); marks gate keyed by widget (05 D14).

## Verification (what "done" means per wave)

Wave 1 on dev, then prod, same token class (1s, ~100 trades/min, USD/MarketCap,
bubbles on), 10 minutes idle:
- `__chartServerBars()`: `visibleReloads` 0; `swaps` <= 2 per 10 min; `older_bucket`
  asks may still count.
- indexerd logs for the mint: no 86400/518400/page/res=60 reads after the first
  paint; <= 3 candle reads per minute per tab.
- `/marks` requests: 0 triggered by rebuilds (only viewport/selection changes and
  the 300 s periodic).
- Trades tab: ages advance every second for 10 min; no duplicate signature in the DOM.
- BASELINE queries re-read 24 h after prod deploy: `st_indexer_candle_reads_total`
  `mv_1m` and page-cache misses down by the per-rebuild share; marks reads/day down.
