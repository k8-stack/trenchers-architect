# 04 - Chart lifecycle and full-series-rebuild audit

Date 2026-10-31. Read-only audit, no code run. Tree: `/home/anand/TrenchersAI/fe-wt-chart-lag`, branch
`anand/chart-reliability`. HEAD is 197615482; production ran 55c958880. `git diff 55c958880 HEAD` over
`src/lib/tradingview/` and `src/components/terminal/tradingview-chart.tsx` is empty, so every line number below
is valid for what production ran. `D` = `src/lib/tradingview/trenchers-datafeed.ts`, `C` =
`src/components/terminal/tradingview-chart.tsx`, `P` = `pulse-candles.ts`, `F` = `terminal-history-floor.ts`.
Labels: CODE (read in source), INFERRED (follows from code plus the measured facts), UNKNOWN (needs evidence).

## 0. Verdict in six lines

1. Every cycle is a full-series rebuild (`resetData`) of a ~1500-bar window to correct a handful of buckets from
   the last ~100 s. Nothing in the code can edit an older bar in place; the only tool is `resetData`.
2. The `older_bucket` verdict compares the room's final against the drawn bar on the drawn bar's own basis
   (A.3). I found NO systematic basis or rounding artefact on the live-drawn path (CODE). A true basis
   artefact exists only for bars drawn by history, and only if the stored USD leg differs from the room's USD
   leg beyond 1e-9 (UNKNOWN, A.5). The default explanation is therefore TRUE late revisions of buckets that
   have already been superseded (INFERRED, A.6), which the design answers with an immediate full rebuild
   (TRE-7524 on-screen path) instead of the 5-minute batch it uses for `bar_patch`.
3. The floor re-walk (1 d / 6 d / page / res=60) happens on EVERY rebuild for a "nothing older" token, for two
   independent reasons, both CODE: the swap commit bumps the candle generation (P:4245 -> P:2157), and the
   floor memo is keyed to an instant that moves forward every second (F:236, `beforeSec > facts.to`). Fixing only
   the generation bump would not stop it.
4. The counters Anand read do not close the loop: `unchanged 0` means no ask in this tab was ever settled as
   "screen already right"; but the measured server sequence has no 1500 s canonical read, which a swap must
   issue (P:4208-4260). Either swaps are served some other way or the rebuilds are not swaps. UNKNOWN, see F.
5. The ~100 s read is ambiguous: the older_bucket probe reads from the old bucket to now (D:8786-8806) AND the
   live poll's reconcile "wide read" reads 92-122 buckets at 1S every 30 s (candle-window-hit.ts:84-94). Both
   give ~100 s. The two "clocks" are probably ONE 30 s clock plus an 8 s tail (C.2), not two subscriptions.
6. 45 older_bucket asks cannot account for ~14 cycles per 3.5 min if the tab ran for any length of time. Other,
   uncounted rebuild sources (painted-bar repair, rate repaint, refresh coalescer, bar-patch flush) must be
   excluded with evidence (F).

## A. The older_bucket path end to end

### A.1 What reaches `onOlderRoomBar` and how often (CODE)

`onOlderRoomBar` is defined at D:9684. Callers:

| Caller | Line | When |
| --- | --- | --- |
| `applyRoomFinal` | D:9658-9667 (called at D:10927 for every entry of `frame.finals`) | a bar the room confirmed FINAL that is older than one already sent; bucket < `formingBar.time` |
| `drawServerBar` | D:9773-9780 | any `live_bars` entry whose `placeServerBar` is "older" than the forming bar |
| catch-up buffer | D:10951-10956 | while `catchingUp`, any `bars` entry older than the buffer or the screen |
| fold-leads contract path | D:10987-10990 | `!serverMode`, frame has `complete_to`, entry older than the forming bar |

Frame rate: the room sends a frame at least every second (heartbeat, terminal-room.ts:391-410). The contract
(terminal-room.ts:372-376, backend room_bars.rs:106-110) re-sends a provisional bucket as FINAL "even
unchanged" once it settles. Settle = `CANDLE_SETTLE_SEC` 90 s (candle-window-hit.ts:48) plus ingest grace 5 s
(painted-bar-repair.ts:112). So at 1S a token with ~1.7 trades/s gets about one final per second, each
for a bucket ~95-100 s old (INFERRED from the constants; consistent with the measured probe span of 100-112 s,
because the probe reads from the older bucket to now, D:8786-8806). Plus any provisional re-send of a bucket that
gained a late fill after a newer bucket was opened (the room's `bars` never goes back in time, so these arrive as
older entries). Each call bumps `noteOlderBucket(same)` (first-paint-truth.ts:390), exposed as
`window.__chartFirstPaint()` `confirmed` / `replaced`.

### A.2 What `drawn` is (CODE)

D:9709: `drawn = drawnBars.get(bucketMs) ?? screenBars.get(seriesId)?.get(bucketMs)`.
- `drawnBars` (D:8231 region, cap 600 = `MAX_DRAWN_BARS_TRACKED`, D:2347) is per subscription: seeded from
  `provisionalPainted` (first paint's provisional bars) and then every `drawLive` call (D:9625-9629).
- `screenBars` (ledger, D:3180) is per series id, replaced on every first data request (D:5027, D:5491) and
  appended by `drawLive` (`noteScreenBars`, D:9636). Cap 3000.
So after a rebuild the buckets of the last ~100 s are in `screenBars` as HISTORY-drawn bars (no WeakMap entry),
not in `drawnBars`. Buckets drawn afterwards by the live edge are LIVE-drawn.

### A.3 What `servedOnScreenBasis` converts, per case (CODE, D:3630-3668)

The room final `rb` becomes `c = liveBarToCandle(rb)` (server-live-bar.ts:195-216): SOL OHLC, `volume_sol`, and
`usd = {open,high,low,close}` only. The room's `UsdBar` has NO volume (rooms.rs:629-634, backend
`st-wt-chart-reliability/crates/st-indexer/src/terminal/rooms.rs`). `terminalCandleToTvBar` (P:463-505) then does,
in USD / MarketCap: price = `usd.leg * supply` (applyDisplayMode, `unit * supply`, P:~446), volume =
`usd.volume ?? volume_sol * solUsd`. Because the room leg has no volume, room-sourced USD volume is ALWAYS
`volume_sol * rate`; the rate is the only basis question. Branches:

1. `liveDrawnRate.get(drawn)` set (D:3600; set in `drawLive` when NOT drawn from legs, D:9633): convert at that
   rate. Only reachable in SOL-priced fallbacks; under `USD_LEGS_ONLY` (default on, env.ts:565-568,
   pulse-candles.ts:686-689) a live USD bar is drawn only from legs, so this does not apply in USD mode.
2. `liveDrawnLegs.get(drawn)` set (D:3612; set at D:9634 for fromUsdLegs draws): if the final has usable `usd`,
   convert at `drawnFrom.rate` (the live rate AT THE LAST DRAW of that bucket, `servedRate`, D:9767). Prices come
   from the final's legs; volume = `volume_sol * drawnFrom.rate`, exactly how the draw computed it. If the final
   lacks legs but the SOL bar equals the drawn candle, the drawn legs are borrowed. This branch is basis-exact.
3. Otherwise, drawn exists, USD mode, final has no `usd`: borrow cached legs when SOL bars are equal, else pin.
4. Fallthrough (includes: final HAS `usd` but the drawn bar is history-drawn): `terminalCandleToTvBar(c, pin)`.
   Prices come from the room's legs; volume = `volume_sol * pin`.

Where the rate in the drawn bar and the rate used in the compare can diverge:
- Live-drawn: they cannot, by construction (the rate stored with the draw is the one used).
- History-drawn (branch 4): drawn volume = `volume_sol * pin_at_draw`, or `usd.volume` if the history answer
  carried `volume_usd`. Compare uses `seriesRate(seriesId)` = the pin now. The pin is set at each first request
  (`pinSeries`, D:3552-3566) and moves later only by the drift repaint (> 1% after 5 min, > 3% anytime,
  pulse-candles.ts:1383-1397, D:3721-3735). So within one series instance the pin is stable and branch 4
  compares equal on volume unless the pin moved (rare, minutes apart). The backend `unit=usd` response keeps SOL
  volume semantics and does not serve `volume_usd` (http_server.rs:953-958), so `usd.volume` is absent in
  practice (CODE for backend; the FE parser P:567 reads `volume_usd` if it ever appears).

`alignFormingBar` (D:8172-8196) rescales the forming bar when `!formingNative`; a legs-drawn bar is native
(D:9617-9619), so no rescale and no lost WeakMap entry. `redrawOnRate` (D:10568-10586) returns early for native
bars. CODE.

### A.4 `sameValue` / `CANDLE_VALUE_EPSILON` (CODE)

`sameValue(a,b) = |a-b| <= 1e-9 * max(|a|,|b|)` (D:2354-2356), epsilon from painted-bar-repair.ts:109. Relative,
1e-9: float64 noise passes; a rate move of even 1e-6 relative does not. The compared expression in the "drawn
exists" branch (D:9733-9737) is:

```
sameValue(drawn.close,  served.close)
&& sameValue(drawn.volume ?? 0, served.volume ?? 0)
&& sameValue(drawn.high, Math.max(served.high, drawn.open))
&& sameValue(drawn.low,  Math.min(served.low,  drawn.open))
```
`drawn.open` is the stitched open (previous close on screen) so open is not compared; high/low may only have
widened to hold it. The "drawn undefined" branch (D:9738-9748) compares the cache's SOL copy to the final and
returns `same=false` when the cache has no copy (`cached !== undefined &&` ...), i.e. "known nowhere = changed".

### A.5 Can a bar the live edge drew from a frame's USD legs compare equal to a served bar? (CODE)

Yes, exactly, when nothing about the bucket changed: both sides use the same legs, same supply
(`identity.supply`), same rate (branch 2). Market cap does not break it: both sides multiply the same USD leg by
the same supply. The live-edge vs served comparison does NOT mix `market_cap_usd` from trade frames: in USD mode
trade folds are not drawn at all under legs-only (`drawLive` D:9597-9602 refuses a non-legs bar), so the live
edge in this tab is room-bar-only. So there is no "frame market_cap_usd vs SOL x rate" mismatch on this path.

Remaining basis exposure (UNKNOWN): a bucket drawn by HISTORY (after every rebuild, the last ~100 s) is judged
against the room's final using the room's USD legs against the stored `candles_usd_1s` legs. The backend calls the
room leg the stored bar's "twin" (room_bars.rs:117-120). If they differ by more than 1e-9 relative (formula,
rounding of the per-fill rate, a fill only one side saw) the verdict is "differs" and it is an ARTEFACT. This is
the only place a real basis artefact could still hide, and it would be self-perpetuating (every rebuild redraws
the tail from history, whose finals arrive over the next 100 s). Evidence that settles it: A.7.

### A.6 Decision on "true difference vs artefact" (INFERRED)

- No code path I can find makes an unchanged live-drawn bucket compare unequal. So the live-drawn "differs" must
  be a TRUE difference between what the room told the chart at draw time and its final.
- A true difference at 1S is expected and frequent: the fold orders fills by arrival, a fill for bucket T can
  arrive after the room has opened T+1 (the room `bars` never goes back, so it arrives as an older entry), and the
  final carries the settled set. With ~1.7 trades/s, any arrival jitter of a fraction of a second puts a material
  share of fills into an already-superseded bucket.
- The response to each is a full-series rebuild on the on-screen path (D:9750-9753, `scheduleServerReset
  ("older_bucket")`), 1 s coalesce (`SERVER_BAR_RESET_DELAY_MS`, server-live-bar.ts:253) and 5 s governor gap
  (series-reset-governor.ts:`SERIES_RESET_MIN_GAP_MS`). The 5-minute batch (TRE-7524) is applied to `bar_patch`
  and `bar_reset` only (D:10632-10699), not to older_bucket. That is the inconsistency to fix.
- Counter to settle it: `window.__chartFirstPaint()` `confirmed` vs `replaced` after a few minutes, then the
  A.7 probe.

### A.7 The exact discriminator to ask for (UNKNOWN until read)

One console snippet on the live tab: wrap `onOlderRoomBar`'s compare to log, for each `replaced`, which of the
four terms failed and by how much, plus whether `drawn` came from `drawnBars` (live) or the ledger (history) and
whether `liveDrawnLegs.has(drawn)`. Without code change: `__chartFirstPaint()` and `__chartServerBars()` after 2
min in both USD/MarketCap and SOL/Price. If `replaced` is ~0 in SOL/Price and large in USD/MarketCap, it is a
USD-leg basis problem (artefact); if equal in both, it is late revisions (true).

## B. After `scheduleServerReset("older_bucket")`

### B.1 Pipeline (CODE)

1. `scheduleServerReset` (D:9457-9488): counts the reason, `resetAsks += 1`, folds `fromTs` aligned to the
   bucket (`align`, D:8719). Several asks inside the window are ONE read from the earliest `from_ts`.
2. `createQuoteLateRepair` (D:8964-8975): `delayMs` 1 s, `retryMs` 250 ms, `minGapMs` 5 s;
   `canRepaint` requires not parked, tab visible, same series, and (if a read is ready) governor window open and
   pointer quiet (D:8967-8979).
3. `repaint()` first call: `startRead("probe", fromMs, 0)` (D:8987-9015). Probe windows: D:8786-8806. For a
   bounded ask starting within `SERVER_BAR_PROBE_MAX_WINDOWS` (3) x 1999 buckets, the single window is
   `[align(fromMs), now+res)`. For older_bucket with a ~100 s old bucket that is the measured ~100-112 s read
   (INFERRED: it fits, and the wide reconcile read fits equally, see C.1).
4. When the read is ready: apply `usdPatches` overlays (D:9084-9158), `needsFreshUsd` re-reads up to
   `MAX_RELOAD_REREADS` = 2 (P:3979; D:9191), else `oweUnread` (D:9034-9046: 2 s doubling to 30 s backoff,
   `SERVER_BAR_RESET_UNREAD_BASE_MS` / `_MAX_MS`).
5. Probe judgement (D:9185-9370): `differsOnScreen` (D:8827-8878) uses the SAME `servedOnScreenBasis` and the same
   epsilon; `bucketsThatDiffer` (server-live-bar.ts:335-390) compares close, volume, high, low per bucket over
   `[max(fromMs, read.from, ledger floor), min(forming, provenTo))`. Empty differs -> `judgeUnchanged` (D:8924):
   `screenHoldsUnread` (D:8900), forming-bar defer/swap rules -> `settleUnchanged` (D:9051-9130) = counted
   `unchanged` or `in_place`, NO rebuild, cache patched, no generation bump.
6. Non-empty differs: if all differing buckets are off screen -> parked (`off_screen`; `entry.commit()` or
   `patchCachedTerminalCandles`, D:9300-9360). Note `entry.commit()` here calls `invalidateTerminalCandleCache`
   (P:4245), i.e. a generation bump even though nothing is redrawn. Else the swap: `startRead("swap")` which runs
   `prepareTerminalCandleReload` (P:4208-4271), the canonical window (`CANON_HISTORY_BARS` 1500 buckets = 1500 s
   at 1S, P:1483, P:1525).
7. Swap judged too (D:9372-9385): if the canonical read now equals the screen, `settleUnchanged`.
8. Commit (D:9418-9437): inside `announceTerminalBarsCorrected` -> `rebuildSeriesForCorrection`
   (terminal-refresh-signal.ts:281-300): `commit()` (= `invalidateTerminalCandleCache` + re-seed cache from the read)
   or plain `invalidateTerminalCandleCache` when the read failed; `dropLiveEdgeFrom`; `resetCallback()` (TradingView
   `onResetCacheNeededCallback`, unsubscribes and purges the series); then `resetChartData(chart, {keepMarks:true})`
   (apply-bubble-selection.ts:316-350) -> `chart.resetData()`. Governor: `resetGovernor.run` records the rebuild
   (series-reset-governor.ts:`run`). Outcome counters: `swap` if the read was after every ask (`proven`), else
   `visible_reload` (a counted CLIENT BUG, server-live-bar.ts `outcome`).
9. `owedOnStop` / `carryOwedReset` (D:9532-9553) hand any ask still owed at unsubscribe to the next subscription
   as `carried_over` (D:9520-9528). The measured counters show zero `carried_over`, so this is not the loop.

### B.2 Mapping the measured server sequence

| Measured read | Code that issues it | Status |
| --- | --- | --- |
| 1S span ~100-112 s, 70-83 rows | EITHER the probe (D:8987, from the ~100 s old bucket) OR the 30 s wide reconcile read of the live poll (`reconcileUnsettled: repair !== null`, D:10221; gated by `wideReadAt` 30 s, P:3682-3693, P:3816-3832; "92-122 buckets at 1S", candle-window-hit.ts:84-94) | INFERRED, ambiguous |
| 1S span 86400 s, 0 rows; 1S span 518400 s, 0 rows; "candle page limit=301 deep=true steps=2" with before = first candle | One count-mode continuation page (`collectCandlesBefore`, candle-page.ts:~908-1010, first-paint top-up `prefetchFirstPaintTopUpPage`, D:5990-6005) with the backend walking 1 d then 6 d (steps=2). It is issued because a rebuilt window holds fewer than `countBack` (300) bars and the memo cannot say "nothing older" (`historyKnownOlderThan(...)?.kind !== "none"` gate, D:5998) | INFERRED |
| res=60 from=0 spanning 32 d, 0 rows | `probeTerminalHistoryFloor` (F:325-375) called at every first data request (D:5978-5982) | CODE |
| trailing 1S read of 1-6 s, 1 row | the live poll / resync after the new subscription starts: `resync()` reads `[now-2*res, now]` (D:10140-10200) and `promoteToServer` -> `resync(true)` (D:10323-10357) | CODE |
| small 12-33 s read (8-21 rows) before the second clock | a SETTLE read: `settleTimer` every `SERVER_BAR_SETTLE_READ_MS` 20 s, from `settleReadFromSec` (the oldest unproven painted bucket) until `complete_to` proves the window (D:10333-10356) | INFERRED |
| (missing) 1500 s canonical window | a swap MUST issue it (P:4208-4260) | UNKNOWN: absent from the list; confirms either the rebuilds are not swaps or the list is partial |

### B.3 Why the floor re-walk happens every cycle (CODE, two causes)

1. Generation bump. `PreparedTerminalCandleReload.commit()` calls `invalidateTerminalCandleCache` (P:4245). That
   assigns a new session-unique generation (P:2157), and clears `settledThrough`, `provenThrough`, `wideReadAt`,
   `usdAsked`, `historyAskedFrom` for the mint (P:2159-2181). `interpret` rejects facts from another generation
   (F:233), `knownOlderHistoryBefore` too (F:308), `probeTerminalHistoryFloor`'s negative memo too (F:335-357),
   and a probe in flight when the bump lands records nothing (F:487). The plain-drop branch (D:9426) and the
   parked-commit branch (D:9300) also bump.
2. Instant-keyed memo, independent of the bump. `interpret` returns `null` when `beforeSec > facts.to`
   (F:236). The caller's `beforeSec` is the canonical window start (`fetchFrom = canon.from`, D:5125-5131),
   re-derived from `now` on every first request, so at 1S it is later than the previous probe's `to` by the
   elapsed seconds. A proven "none" is therefore never reusable across rebuilds at 1S. The module comment
   F:296-314 documents the same asymmetry for the positive `found` witness only
   (`knownOlderHistoryBefore`); there is no equivalent for `none`.
So the memo dies after one second at 1S even with no swap, and always with a swap.

The cost per rebuild is: the page walk (up to 2 backend steps) + the res=60 28-day floor read + (for a swap) the
canonical read, for a token whose history provably starts inside the window.

## C. Where the two ~30 s clocks come from

### C.1 Candidate clocks present in the code (CODE)

- Wide reconcile read: once per `(mint,res)` per `RECONCILE_WIDE_READ_INTERVAL_MS` = 30 s (candle-window-hit.ts:94;
  `wideReadAt`, P:1640, gated P:3682-3693 and P:3816-3832). `invalidateTerminalCandleCache` deletes `wideReadAt`
  (P:2177), so the first poll after any swap does a wide read at once, restarting the clock.
- Painted-bar repair: reacts to the merge of that wide read (`onMerge`, painted-bar-repair.ts:~690-730);
  CHANGED rule applies to history-drawn buckets (painted-bar-repair.ts:395-415), skipped for live-drawn ones
  (`series.live.has`, :388); budget 10 s doubling to 60 s (:120-123, 506-530); debounce 300 ms.
- Settle read: 20 s interval (server-live-bar.ts:280) for ~95 s after each (re)subscribe (D:10333).
- `SERVER_BAR_RESET_UNREAD_MAX_MS` 30 s: backoff of a FAILED probe only (D:9034-9046, D:8473); not a steady clock.
- `FLOOR_UNPROVEN_COOLDOWN_MS` 15 s and `FLOOR_MEMO_TTL_MS` 5 min (F:137, F:170): gates on the floor probe.

### C.2 Most likely shape (INFERRED)

One 30 s wide-read clock plus an ~8 s tail: wide read at :21 -> merge finds history-drawn tail buckets changed
(late rows inside the 90 s settle window) -> repaint/probe/swap ~8 s later (1 s coalesce + read + 5 s governor)
-> rebuild kills `wideReadAt` and the floor memo -> a second wide read and floor re-walk at ~:29 -> next wide read
30 s later at :51 and :59. That reproduces ":21/:51 and :29/:59" as two phases of one clock. The alternative
(two live subscriptions of one series) needs both to pass the same `seriesId`, which would double the read volume
per phase; the measured reads do not show duplicates per phase. UNKNOWN until C.3 is checked.

### C.3 Teardown audit (CODE)

`unsubscribeBars` (D:11228-11264) clears `pollTimers`, `visibilityHandlers`, `wsUnsubs` and calls `stopRepair`
(D:3361) which runs `serverBarStops` (D:11079-11110 for server-bar series, D:11139-11149 for fold/quote): clears
`rateTimer`, `offRoom`, `offStatus`, `offResume`, `offRefresh`, `offView`, `settleTimer` (`stopSettleReads`),
`catchUpTimer`, `serverReset.dispose()`, `stopPatchTimer()`, deletes `screenBars/Floor/EvictedFrom`, and
`carryOwedReset` (cancels `owedRetry`, D:9532-9548). A re-key guard clears a stale guid's state on subscribe
(D:8048-8069). Teardown looks complete for timers and listeners. Residual risks:
- No liveness flag exists in the subscription closure (grep over D:8030-11230 finds none). An in-flight resync or
  catch-up fetch of an unsubscribed instance can still run its `.then` and call `drawLive`, which writes the
  per-SERIES shared maps (`writeLastSeriesBar`, `noteScreenBars`, `liveDrawnLegs`) because the guard is
  `seriesIdFor(getMeta(), resolution) !== seriesId` (D:10232), and the new subscription has the same series id.
  The in-fold guard `if (serverMode) return` (D:10231) protects only server mode. INFERRED, low-to-medium
  severity; contaminates the ledger the next compare reads.
- The `pendingRead` of the dead subscription finishes into an orphaned entry; harmless.
- Whether TradingView calls `subscribeBars(new)` before `unsubscribeBars(old)` on `resetData` is not established
  by the code. If it does, two room handlers coexist briefly; both draw identical frames.

## D. Table of every rebuild path

`reset` = `resetData`-class (series purged and re-requested). `keepMarks` = `resetChartData(..., {keepMarks:true})`
(apply-bubble-selection.ts:316). Governor = `resetGovernor` (5 s shared gap per series).

| # | Path (file:line) | Trigger | Necessary? | Idempotent / repeats? | Rate limit | keepMarks | Invalidates candle cache | Races another reset | After symbol switch | Bubble consequence |
| - | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | serverReset swap D:9418-9440 -> `announceTerminalBarsCorrected` -> C:`rebuildSeriesForCorrection` | `older_bucket`, `on_screen`, `bar_reset`, `refresh`, `reconnect`, `seq_gap`, `carried_over`, `invalid_bar` | Only if probe finds an on-screen difference | Repeats freely: each rebuild redraws the tail from history, re-arming judgement | 1 s coalesce, governor 5 s, `unreadRounds` backoff only on failed reads | yes (`rebuildSeriesForCorrection`, terminal-refresh-signal.ts:281) | YES: commit() or plain drop (P:4245) | Shares governor with 2,4,5; `pendingRead` serialises asks of one series; not shared with 6-9 | `canRepaint` requires `seriesIdFor(getMeta())===seriesId` (D:8967); rebuild uses `activeChart()` so a mid-swap throw returns false and stays owed | marks kept for `KEPT_MARKS_TTL_MS` 10 s; a re-ask later than 10 s refetches (apply-bubble-selection.ts:354-360) |
| 2 | painted-bar repair D:8279-8292 | cache merge flags a history-drawn bucket CHANGED / LACKING / OWED | Only for a bucket on screen (`onScreen`, D:8277) | Repeats; budget 10 s doubling to 60 s (painted-bar-repair.ts:120-123) | 300 ms debounce, budget, governor, pointer hold | yes | NO ("the cache is the fix") | held while `pendingRead !== null` (D:8267) | `canRepaint` includes series check (D:8260-8266) | kept as #1 |
| 3 | quoteReset D:8388-8398 | quote-series late-frame repair | Only quote series (not this tab) | repeats | governor | yes | NO | governor | series check | kept |
| 4 | bar-patch flush D:10632-10699 | owed `bar_patch` visible patches, 5-min batch | Only if owed bucket on screen | no repeat until new patches | `BAR_PATCH_FLUSH_MIN_GAP_MS` (5 min), governor, pointer | yes | NO (FETCH-FREE) | skips if `pendingRead`/`resetFromMs`/`owedRetry` (D:10675) | series check D:10653 | kept |
| 5 | rate repaint `maybeRepaintSeriesRate` D:3680-3752 -> `announceTerminalHistoryUnsealed` | pin drift > 3% or > 1% after 5 min, only if legless USD bars drawn on screen (D:3736-3747) | rare | latches `repaintAsked` only on confirmed ask (D:3750) | pin-age rules | yes via C:1505-1512 unseal listener | NO | NOT through governor (UNGOVERNED) | series id from pin map | kept |
| 6 | pool `requestRebuild` D:4501-4520 | pool series first history missing | pool charts only | `rebuildWaitSec` doubling | own backoff | yes (unseal) | NO | ungoverned | owner guid | kept |
| 7 | sparse-seal unseal `correctSparseSealIfProbeDisagrees` D:1050-1064 | floor probe says `found` after a sparse paint declared end | yes (clears `_endOfData`) | once per mint per candle generation (`claimSparseSealCorrection`); the generation bump of #1 re-arms it | one-shot | yes | NO | ungoverned | `stillCurrent` guard (D:1058) | kept |
| 8 | `refresh` coalescer C:1398-1451 + `createTerminalChartFallbackRefresh`; fed by `reloadCandles` (global-refresh.ts:84-93, which INVALIDATES first) | `refresh` / gap-heal / global rollover | offered to the live series first (D:11070-11078 `offerTerminalRefreshToSeries`); coalescer resets only if nobody took it | can repeat on each refresh frame | sender `RefreshThrottle` | yes | YES | ungoverned | identity check in `readTarget` (C:1419-1432) | kept |
| 9 | first-history-failure revive C:1521-1531 and in-session revival C:1536-1552 | terminal first-history failure | yes | one-shot per mint per session | one-shot | NO (plain `resetChartData`) | NO | ungoverned | mint effect deps | marks forgotten (`forgetPaintedMarks`) |
| 10 | denom / mint `setSymbol` C:1578-2029 (deps `mint,currencyMode,valueMode,supply,quoteMint,pool,swapRetry,resolveFailedSymbolId`, C:2000-2010) | user toggle, mint change, or `supply` change (supply is part of `encodeSymbolId`) | yes for user actions; a `supply` metadata flip is an unintended trigger (UNKNOWN whether the prop changes during a session) | skipped when applied symbol id equals (C:1604-1610) | retry budget 3 (C:231) | NO (`forgetMarksHeldBeforeSymbolSwap`, C:1847) | mint change drops via expected-mint gate | n/a (it IS the switch) | `currentSwapGeneration()` guards the callback (C:1861) | marks wiped, refetched |
| 11 | mint-change pre-clear `resetChartData` C:1678 | mint swap | yes | per swap | per swap | NO | NO | precedes #10 | n/a | marks wiped |
| 12 | corrective `setResolution` C:1807-1815, 1882 | interval did not land | yes | per swap | per swap | NO | NO | within #10 | `plan` captured | marks wiped |

Notes: (a) path 1's `repaint` itself is only reachable through `announceTerminalBarsCorrected`, so keepMarks holds;
(b) paths 5, 6, 7, 8, 9 do not go through `resetGovernor`: two of them can fire inside the 5 s window of another
(the `markRebuildNotOpen` tag at `terminal-rebuild.ts` tells the datafeed the next first request is a rebuild but does
not rate-limit); (c) none of 1-9 checks that the series it rebuilds is still the current symbol at the instant
`resetData()` runs beyond `seriesIdFor(getMeta(), resolution)===seriesId` evaluated earlier, plus `activeChart()`
availability; the C: effects subscribe per `[chartWidget, mint]` and so are removed on mint change (C:1398-1451,
1504-1514).

## E. TradingView contract check

- `getBars` (D:7947): first request uses the canonical window (D:5125-5131); continuations use
  `max(0, from - 200*res)` (D:5136-5141) and slice to the requested range; `countBack` drives the sparse concession
  (`firstPaintDeclaresEndOfHistory`, D:~1752-1757, 2942-2960). Ordering/dup handling in `deliverBars` (D:5027,
  5491) is guarded by `paintEpoch === firstPaintEpoch` and `superseded` (D:4902-5026). CODE; not re-derived bar by bar.
- Stale callbacks after a switch: `setExpectedTerminalChartMint` gate returns an empty answer for the outgoing
  token's `resetData` re-request (D:2580-2620, C:1584-1590); setSymbol callbacks check `currentSwapGeneration`
  (C:1861); live-edge ticks check `seriesIdFor(getMeta(), resolution)` (D:9779, 10232). Gap: those series-id checks
  cannot distinguish a dead instance from its replacement (C.3).
- `subscribeBars`/`unsubscribeBars`: paired by guid; re-key guard present (D:8048). Teardown complete for timers
  and listeners (C.3).
- `resetData` usage: the vendored library requires `resetData()` for any non-newest bar change and for clearing
  `_endOfData`; every rebuild path uses it through `resetChartData` (apply-bubble-selection.ts:340). `resetCache`
  alone unsubscribes and purges, so `rebuildSeriesForCorrection` resolves `activeChart()` first
  (terminal-refresh-signal.ts:281-300). Consistent with the library. The library offers no
  per-bar edit for an older bar; therefore the only way to avoid `resetData` for an older-bucket correction is not
  to need it (hold the bar open, or batch).
- onRealtimeCallback with an older time is a "time violation": `placeServerBar` returns "older" and routes to
  `onOlderRoomBar` (D:9773-9780). Correct.

## F. Root-cause conclusions and fix direction

Confirmed defects (each is an invariant violated):

F1. Two paths, one rule broken: "a correction to an already-closed bucket is owed to a batched, quiet-moment
    rebuild" (TRE-7524). `bar_patch` / `bar_reset` obey it (D:10632-10699, 5 min batch); `older_bucket` does not
    (D:9750-9753 asks a probe within 1 s and a swap within ~6 s). At 1S, late fills into superseded buckets are
    normal, so the unbatched path runs continuously. Direction: route older-bucket differences through the same
    `patchQueue` the `bar_patch` path uses (`patchQueue.note`, D:10757-10801) and flush on the batch clock; keep
    an immediate path only for a difference that changes the visible candle by more than one price tick AND is
    inside the viewport AND is not the newest two buckets. Do not add a debounce; change the destination of the ask.
    (CODE for the inconsistency, INFERRED for its impact.)

F2. Rebuild kills the facts that make the next rebuild cheap. Invariant: a proven "nothing older than T" for
    generation g stays true for every later instant while g is unchanged. Violated twice: (a) the swap commit bumps
    the generation although a swap changes only closed buckets in a window and not backfill coverage (P:4245 ->
    P:2157); (b) the memo is keyed to the instant (F:236). Direction: (a) split `invalidateTerminalCandleCache`
    into "coverage moved" (bump generation, used by `refresh`/backfill/`global-refresh.ts:90`) and "closed buckets
    replaced" (patch cache, do not bump; the swap already holds the verified read and re-seeds with it, P:4252-4264);
    (b) store the floor fact as `noneBelow: T0` (monotone, like the `found` witness at F:296-314) and let
    `historyKnownOlderThan` and the first-paint top-up gate combine it with the window the caller holds. Expected
    effect: removes the page walk and the res=60 read from every cycle (3 of the 5 reads).

F3. A swap should not be required for an unchanged-in-substance tail. Direction for the newest N buckets (N ~ the
    room's reorder window): keep the previous bucket "open" by deferring the first draw of bucket T+1 until the
    room has sent the settled T for the reorder window, or have the room send the previous bucket's revision as a
    same-time replacement. That is a product trade (latency of a new 1S bar) and a backend contract change; the FE
    alone can only batch (F1). Listed so it is not rediscovered as a "debounce".

F4. Verdict basis on history-drawn buckets (conditional). If A.7 shows `replaced` high with legs-only differences
    in USD but not in SOL, the compare must be moved to the same basis the draw used: carry the legs the history
    answer drew with each ledger entry (the ledger already holds the TvBar; add the source candle, as
    `liveDrawnLegs` does for live bars, D:3612) so branch 4 of `servedOnScreenBasis` compares like with like and
    needs neither pin nor cache.

F5. Dead-instance writes (C.3). Invariant: a subscription that was unsubscribed never writes shared per-series
    state. Direction: an `alive` flag set false in `serverBarStops`, checked at the top of `drawLive`, the resync
    and catch-up `.then`, and `startRead` completions.

F6. Observability gap. `__chartServerBars()` counts only `serverReset` reasons. Painted-bar repairs, rate
    repaints, unseal, refresh coalescer and bar-patch flush have no per-reason counter, so "which source rebuilt"
    cannot be answered from the browser today. Direction: one counter at `resetChartData` keyed by caller (a
    one-line tag), exposed in the same global.

Not defects (checked): teardown of timers/listeners (C.3); keepMarks on all same-series rebuilds (D table);
`sameValue` epsilon (relative 1e-9 is correct for float64 and is not the cause); stitching (the compare already
allows the stitched open); market-cap multiplication (same supply both sides).

### UNKNOWN and the evidence that settles each

1. Swaps vs other rebuild source. Need `__chartServerBars()` full object (`swaps`, `visibleReloads`, `offScreen`,
   `unread`) plus tab uptime. If `swaps` is about 45, the server log must contain a 1500 s canonical 1S read per
   cycle (it does not appear in the list given); if it does not, the rebuilds are painted-bar repairs or
   bar-patch flushes and the 45 asks are a side effect. Server side: filter 1S reads for this mint with span
   1450-1510 s.
2. 45 asks vs ~14 cycles/3.5 min. If the tab ran 50 min, cycles outnumber asks 3x. Need the tab's open time
   and the cycle count over a fixed minute.
3. Late revision vs artefact (A.7): `__chartFirstPaint()` `confirmed`/`replaced` in USD/MarketCap vs SOL/Price,
   and a logging wrapper of the four terms.
4. The room's `usd` leg vs stored `candles_usd_1s` leg for the same closed bucket: compare 20 buckets
   (`/candles?unit=usd` vs the live_bars final) for relative difference > 1e-9. Settles A.5/F4.
5. Whether `supply` (C:2000-2010 deps) changes during a session: log `encodeSymbolId` per effect run.
6. Whether TradingView calls `subscribeBars(new)` before `unsubscribeBars(old)` (C.3): log the order in one
   rebuild.
7. Which of probe vs wide read is the ~100 s read: the wide read uses the WS lane (`lane: true`, D:10217) and the
   probe uses `readTerminalCandleWindows`; the server log transport tag or the browser network panel separates them.
