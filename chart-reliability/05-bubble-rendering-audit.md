# 05 - Trade-bubble ("marks") pipeline audit, backend to canvas

Scope: GET /terminal/{mint}/marks, POST /terminal/{mint}/marks/wallets -> FE transport/cache -> fold -> getMarks -> TradingView.
Read-only. FE: fe-wt-chart-lag @ 55c958880 (`src/lib/tradingview/*`, `tradingview-chart.tsx`). BE: st-wt-chart-reliability (origin/main), `crates/st-indexer/src/terminal/marks.rs` + `http_server.rs`.
Labels: CODE = read in source and quoted by file:line. INFERRED = follows from code but needs a trace to prove frequency/timing. UNKNOWN = not provable from source.
All FE paths below are under `/home/anand/TrenchersAI/fe-wt-chart-lag/src/` and BE paths under `/home/anand/TrenchersAI/st-wt-chart-reliability/crates/st-indexer/src/`; `datafeed` = `lib/tradingview/trenchers-datafeed.ts`, `abs` = `lib/tradingview/apply-bubble-selection.ts`, `m2t` = `lib/tradingview/marks-to-tv-marks.ts`, `ltm` = `lib/tradingview/live-trade-marks.ts`, `tm` = `lib/tradingview/terminal-marks.ts`, `marks.rs` = `terminal/marks.rs`.

## 0. Executive summary

1. The dominant cause of "reset -> alternating pending-only / full" is not the 10 s TTL. It is the **kept-set coverage test** (`abs:383-402`): `liveEdge = span.to >= now - 2 buckets` is evaluated at ASK time, but `span.to` is only the `served_to` of the last complete answer. On a 1s chart the slack is 2 s, so any reset more than ~2 s after the last recorded full answer is "uncovered" -> `forgetPaintedMarks()` -> full `/marks` read -> first paint is pending-only (zero grace, section 3). The doc comment says "reached the live edge when it was painted"; the code asks "is it at the live edge NOW". (CODE for the predicate, INFERRED for how often.) Severity HIGH.
2. The pending-only first paint is structural: `paintPendingImmediately = pending !== null` (`datafeed:7101`) gives the global and wallet lanes **zero grace** (`:7416`, `:7390`) whenever any WS fill is still pending (up to 60 s, `ltm:56`, and until a durable top-K names its signature). On a 100 trades/min chart pending is almost never empty, so every uncached full read paints pending-only first. Recovery is a throttled patch swap (15 s) behind per-mount budgets of 3 that never refill. HIGH.
3. The healing swaps are silently dropped as `stale` on a live 1s chart: `swapBubbleMarks` returns `stale` if TradingView noted a newer ask with a different window while the read was out (`abs:874-885`), and the durable reconcile calls it fire-and-forget with no retry (`tradingview-chart.tsx:2137`). Only `requestBubbleSwap` and Display switches (`staleOn:"resolution"`) handle stale. HIGH (INFERRED frequency; the code itself documents that a live chart re-asks every viewport report, TRE-7869).
4. Identity: a server row is identified on the wire by `signature` only; the backend dedupes on `(signature, event_index)` and ranks legs separately, then the FE dedupes by `signature`. Routed swaps (measured 200 rows/106 sigs on the tape, `lib/terminal-trade.ts:1418`) therefore spend several of the 3 top-K slots on one transaction. MEDIUM.
5. `marksPrefetchLaneMissing` ignores `cohorts_settled`, and treats a never-before-served kind in `unsupported` as "server does not know it". So (a) an unsettled answer drives diff removals and is recorded as coverage; (b) the FIRST answer of a session that was shed (all kinds in `unsupported`, `marks: []`) is accepted as a complete empty answer. MEDIUM.
6. Hide All: the all-kinds-off gate returns `[]` at `datafeed:~6889` BEFORE `takeImmediateMarks` (`:7080`), and Hide All delivers its tombstones through `immediate`. INFERRED defect (tombstones may never reach TradingView); verify with `window.__chartMarks().immediate.taken` on a Hide All. Severity depends on the lab result.
7. Backend is sound on correctness (deterministic top-K tie-break, counts authoritative, settled-ness in the cache key, no error caching). Its cost shape is the issue at 1s: live-tail cache key moves every second so the 10 s TTL rarely hits; the wallet lane is neither cached nor single-flighted; 2 scan permits.

## 1. Mark identity, end to end

### 1.1 Backend row identity (CODE)
- Source rows: `pulse.trades` / slim copy `pulse.trades_marks`. Dedupe: `LIMIT 1 BY signature, event_index` with no ORDER BY (`marks.rs:1117`), so which physical duplicate survives is arbitrary. Filter `ohlc_side_pool = 0 AND side IN ('buy','sell')` (`:1112-1116`), so pool-side rows and genesis "add" rows are excluded.
- The read unrolls one row per (trade, kind) (`arrayJoin(kinds_expr)`, `:1101`). A trade that is dev+sniper+outlier is a row in each kind's group. Groups are `(bucket_ts, kind)`; per group `count`, `n_buy`, and `groupArraySorted(3)(-sol_amount, -ts, sig, ...)` (`:1385`; K = `MARKS_TOP_K = 3`, `:105`). Tie-break is total and deterministic: SOL desc, ts desc, sig asc.
- **The wire row has NO event_index** (`MarkRow`, `:1477-1506`): `ts, side, trader, sol_amount, usd, signature, execution_*`. The dedupe key (sig, event_index) and the wire key (sig) differ. Several legs of one routed swap are separate counted rows, separate top-K candidates, and indistinguishable on the wire. (CODE)
- `bucket_ts = intDiv(block_time, bucket_secs)*bucket_secs` (`:1097`). `usd` = row's own stored `sol_usd` else request-time rate (`derive_usd`, `:1783`).
- Events (migration, dex_paid, fee_claim, boost, cashback) are not bucketed; keyed on the wire by `(kind, ts, detail)`.

### 1.2 Frontend ids (CODE)
| Source | Id | Where |
|---|---|---|
| Server/global row, wallet row (after split to my/tracked) | `${kind}:${trader}:${signature}` | `m2t:534` |
| Agent bubble | `agent:${botId}:${bar}:${side}` (content-free by design) | `m2t:390` |
| Count pill | `count:${kind}:${bucket_ts}` | `m2t:663` |
| Event overflow pill | `count:events:${bar}` | `m2t:687` |
| Lifecycle event | `event:${kind}:${ts}:${detail}` | `m2t:715` |
| Pending live row | same `${kind}:${trader}:${signature}` (it is folded through the same `rowMark`), stored in `Map<signature, {kind,row}>` | `ltm:599` |
| Tombstone | the id of what it hides, time = 1 | `abs:174` |

- `pulse-${ts}` (`lib/terminal-trade.ts:205`) and `room-${ts}-${seq}-${i}` are **tape row ids** (`tx_hash`), not mark ids. The marks path requires a real `trade.signature` and refuses the frame otherwise (`ltm:568`). They cannot become mark ids. NON-ISSUE (CODE).
- The id is stable across resolutions and `bucket_secs` for rows (no bucket in it), content-free for rows, and bucket-scoped for pills. Time moves (`time: bar`), id does not; TradingView replaces by id. Stable across refetch. (CODE)
- The id carries the kind, so toggling a kind legitimately changes which id represents a trade flagged under two kinds (first-wins signature dedupe, `m2t:843-852`). Intended; the Display switch handles it with tombstones + refold.

### 1.3 Can one on-chain trade get two ids? (CODE / INFERRED)
1. **Pending kind != durable kind** (INFERRED, LOW-MED). The pending kind is chosen once from WS flags by `bubbleKindForTrade` (`tradingview-chart.tsx:~2187`, `lib/tradingview/trade-bubble-kind.ts:110`); the durable fold may place the same signature under a different kind (cohort settled later, global KOL/pro set drift, `platform` attribution arriving with the durable row). `mergePendingLiveMarks` only dedupes within one `(bucket, kind)` group (`ltm:714`); the cross-kind signature dedupe is in the fold, so a SINGLE fold draws one bubble. But the earlier pending paint already put `bundler:T:sig` into TradingView, and the later `sniper:T:sig` is a different id. Removal of the first relies on a diff swap (tombstone) or a clear. Window: until the next durable swap, 15 s throttle, or a reset.
2. **Late wallet lane**: a trade painted as `sniper:...` (wallet lane missed grace) and later as `my:...`. Handled: the late-wallet requester is `durableReconcile`, a diff swap that tombstones the loser (`tradingview-chart.tsx:2129-2139`, `tm` comment). OK.
3. **Multi-leg routed swap, same signature** (CODE): both legs are one id `kind:trader:sig` if same trader and kind, so TradingView sees one mark; the FE keeps the first leg by `seenSignatures` (`m2t:843`). The pending map is `Map<signature>` so the LAST leg's amount/side overwrites earlier legs (`ltm:599`), while the durable top-K carries the LARGEST leg. The bubble's `text` (hover value) can differ between the pending paint and the durable one; `text` is excluded from `markVisualContent` for trade bubbles (`abs:200-215`), so no repaint corrects it. LOW.
4. Two legs with **different `trader`** under one signature (possible if the indexer attributes legs to different wallets; UNKNOWN) would be two ids, collapsed by the signature dedupe to one drawn bubble but with the second's id left stale in a non-cleared ledger. UNKNOWN.
5. Retraction identity is `signature:side` for `marks_patch.remove`, reduced to `signature` (`tradingview-chart.tsx:2243`). A retraction of one leg removes the whole signature. LOW (fork phantoms are whole-tx).

### 1.4 Wire contract gap
There is no per-leg identity on the marks wire, by deliberate decision for the tape (`lib/terminal-trade.ts:1418-1430`: "would need a per-leg identity on the wire (`event_index`), which the endpoint keeps internal"). For the marks lane that decision has a cost (section 8, D6).

## 2. Backend contract

### 2.1 Request/response (CODE)
- `GET /terminal/{mint}/marks?from&to&bucket_secs&kinds&min_sol` (`http_server.rs:3248`). `bucket_secs` must be on the candle ladder, else 400. Window: `resolve_candle_params` (bar clamp, `to` preserved, `from` moves) then `align_marks_window` (floor at 672 h, snap `from` down / `to` up to bucket, re-clamp to `MAX_CANDLE_BARS`) (`marks.rs:660-700`). Response echoes `served_from`, `served_to = min(to, now)` (the claim), `bucket_secs`.
- Per (bucket, kind): `count`, `buys`, `sells`, `top` <= 3 rows by SOL. Cross-kind: <= 10 rows per bucket in render priority (`MARKS_PER_BUCKET_CAP`, `allocate_buckets`, `:1683`), then <= 2,000 rows per response by descending SOL with a deterministic bucket-index tie-break (`MARKS_TOP_ROWS_MAX`, `cap_total_rows`, `:1730`). Buckets that lose rows keep their exact `count`. This is what makes omission observable via the pill. (CODE)
- `cohorts_settled`: `false` when launch cohorts for the mint are not loaded in RAM and sniper/bundler membership comes from the durable `pulse.cohorts` arrays (possibly missing), or the durable lookup failed/shed. The wallet lane returns constant `true`. A degraded exit returns 200, `marks: []`, `cohorts_settled:false`, and every requested kind in `unsupported` (`marks_unavailable`, `http_server.rs:3225`). Never a 500. (CODE)
- `POST /marks/wallets`: body <= 16 KiB, wallets <= 64 default (clamp 1-256), invalid entries dropped, none valid = 400; per-IP in-flight limiter (default 2, `CF-Connecting-IP`) sheds as a 200 with `unsupported:["wallet"]`; same scan permits; `cohorts_settled:true`. (CODE)

### 2.2 What changes an answer for the same window over time (CODE unless noted)
1. **Writer lag.** WS broadcast precedes the ClickHouse write, so the newest seconds are absent from any durable read. The pending lane exists for this.
2. **Cohort settlement.** unsettled -> settled changes sniper/bundler membership for old rows. The cache key carries `|unsettled` for cohort-dependent kinds, so the flip is a guaranteed miss (`marks.rs:1845-1866`).
3. **Global set drift (KOL, pro).** Re-resolved at read time ("a wallet promoted after it traded lights up its OLD rows"). Visible after the server TTL (60 s past / 10 s live) and the FE 5 s cache; the FE ledger only picks it up through a diff swap (<= 300 s periodic).
4. **Retractions.** A fork-block phantom can reach ClickHouse; the FE filters `withdrawnLiveTradeMarkSignatures` at delivery (`datafeed:~7650`).
5. **Source switch.** slim `trades_marks` vs `trades` by `slim_window_covered` and a 60 s coverage cache (`marks.rs:1349`). Same SQL, same columns; parity assumed. UNKNOWN whether a stored `sol_usd`/`execution_*` can differ between sources.
6. **`LIMIT 1 BY` arbitrary survivor** (CODE): if duplicate physical rows differ in `execution_*` attribution, the surviving row can differ between reads and flip the platform logo/`platform` kind. UNKNOWN frequency.

### 2.3 Caching (CODE)
- Per-kind slice cache, key `mint|kind|bucket|from|to|outlier_rung[|unsettled]` (`marks.rs:1832`). TTL: 60 s past, 10 s live tail (`to > now`), 5 s unsettled+cohort-dependent (`:119-124`, `ttl_secs_for`). Byte-capped LRU, entry cap = cap/8. Errors are not cached. Events cached `mint|kind` for 60 s.
- Single-flight per window `mint|bucket|from|to` (`:2740+`). One scan serves every missing trade-lane kind.
- **Live tail at 1s:** `to` is snapped up to the bucket and moves every second, so each second is a new key. The 10 s live TTL only helps requests within the same second (several viewers) - INFERRED hit rate, CODE for the key.
- **The coverage claim is not tied to data age.** `served_to = min(to, request-time now)` is stamped on a slice that can be up to 10 s old (live TTL) or 60 s old for a window that ended before now. The FE records coverage from `served_to` (`datafeed:7690-7700`). For the live tail this is covered by the pending lane; for a missed WS frame there is no way to know. (CODE; the gap is bounded by the 15 s reconcile and the 300 s periodic.)
- **Wallet lane: no server cache and no single-flight** (`tm` comment at `fetchTerminalWalletMarks`; `serve_wallet_marks_inner`, `marks.rs:3549`). Every POST is a ClickHouse scan under a permit. The FE 5 s cache is the only dedupe.

### 2.4 Cost per request (CODE)
- One merged scan: mint-bounded range read of `[from, to)` on `trades_marks` (ORDER BY mint, block_time, slot, signature, event_index), `LIMIT 1 BY signature, event_index` over the slice, `arrayJoin` of the kind arms, `GROUP BY bucket_ts, kind` with `groupArraySorted(3)` (`marks.rs:1381-1394`). Guards: `max_rows_to_read = 20M`, `max_bytes_to_read = 1 GiB`, `read_overflow_mode='throw'`, `max_result_rows = buckets*kinds+16`, per-query `max_execution_time` 5 s default (clamp 1-30), request deadline 2x that.
- Sniper/bundler/KOL/pro are inlined as `trader IN (...)` literal lists (<= 5,000 per kind, total byte budget enforced). The SQL text therefore differs with the sets and is large; parse cost per request, no query-result reuse. (CODE)
- Scan permits: 2 (clamp 1-4), shed wait 2.5 s -> unserved (`MARKS_SCAN_WAIT`, `:169`). Two slow requests make the lane unavailable for everyone for seconds; an unserved answer is `unsupported` and never cached, so every viewer re-asks.
- Per viewer: GET (shared via server cache/single-flight) + POST wallets (unshared). Measured 5-15 s cadence per viewer (given). N viewers of one token produce <= N wallet scans per cadence.
- Rate limits: only the wallet lane has a per-IP in-flight cap (2). The GET lane has no per-IP bound (documented in the handler).

## 3. getMarks decision tree (datafeed:6798-7760)

Inputs read once per pull: `enabled` (kinds), `shownPlatformsKey`, `walletSets`+generation, `agentViewer`+generation+epoch, `marksSnapshotRevision = enabledKinds:walletGen:agentGen:agentEpoch`, `marksCoverageRevision = revision:platforms`, `bucketSecs`, `askKey`. State consulted: painted ledger, `kept`, `coverage` spans, `immediate`, `overlays`, `lastClearGeneration`, saved view (`renderedMarksByMint`), pending lane, withdrawn set.

```
getMarks(from,to,res,prefetch?)
 G0  gate: !mint | !USE_PULSE | !marksEnabled (chart-marks-gate) | no kind enabled
        -> deliver([])  (no coverage; `immediate` NOT consumed)                       [:~6889]
 G1  kinds=[] & wallets=[] & !agent -> deliver([], coverage=rev)                       [:~6933]
 if !prefetch:
   K   keptCovered = keptCoveredWindow(ask)         (before the take)
       keptMarks   = takeKeptMarksAnswer(ask)        [:6966-6967]
         - no `kept` entry               -> null
         - entry older than 10 s         -> forgetPaintedMarks (wipes ledger+coverage) -> null
         - !coveredByPainted(ask)        -> forgetPaintedMarks -> null
         - else base = ledger (non-tombstone) + immediate + overlays, minus hidden kinds
       noteMarksAsk(...)  (lastAsk = this ask)
     K1 keptMarks != null:
          pendingNow = pending lane for window
          covered = keptCovered ?? ask; repull = covered clipped OR (pending and no saved view of this exact window+revision)
          if pendingNow and saved view matches: fold(view + pending) -> `fills`;
              tombstone every kept id in window not in fills (foldedView)
          deliver(kept U fills, coverage = covered)
          if repull: requestMarksRefreshForKeptReAsk (budget 3 per mount)   -> RETURN
     askedAt re-read after the kept drop
     I   immediate = takeImmediateMarks (fresh <=1.5 s, same window) -> deliver(immediate) RETURN   [:7080]
        (stale/other window: demoted into overlays, rides the full answer)
 pending = pendingLiveMarksResponse(window)
 paintPendingImmediately = pending != null                                              [:7101]
 P   prefetch.preferSaved: refold saved view (kind OFF/platform) | read added kinds only (kind ON) | else fall through
 R   retained = consumeRenderedLiveTradeMarksRepaint -> fold(retained + pending - withdrawn) RETURN
 O   optimistic paint flag & pending & chartHoldsNoMarks==false:
        saved view matches -> fold(saved + pending); tombstone painted-in-window not in fold; RETURN
        else pending-only fold (no saved view)                          RETURN  [the "right-most bars only" state]
 F   FULL READ: global GET + wallet POST + agent GET concurrently
        global   = globalMarksWithoutStalling(..., grace = paintPendingImmediately ? 0 : 10 s)
        wallet   = walletMarksWithoutDelaying(global, ..., grace = pending ? 0 : 1.5 s)
        agent    = laneWithoutDelaying(...)  same
        late global -> requestAgentMarksRepaintForLateAnswer (CLEAR + repull) if wallets|agent else requestMarksRefreshForLateGlobalAnswer
        late wallet -> requestMarksRefreshForLateWalletAnswer (diff swap)   (3 per mount)
        late agent  -> requestAgentMarksRepaintForLateAnswer                 (3 per mount)
      then: confirmPending(global,wallet) -> merge(global, wallet, pending, agent) -> minus withdrawn
            -> marksResponseToTvMarks (dedupe by signature, per-bar budget, pills)
            laneMissing? failPull + forgetSavedView : saveView
            deliver(rendered, coverage = served intersection)   [:7725]
            cohorts_settled false & served something -> unsettled retry (6 s x 6)
```
`onDataCallback` (`:6853`): `mergeMarksOverlay` (drops an answer older than the newest clear; puts waiting overlay ahead of the answer so the answer wins per id), `notePaintedMarks`, and coverage only if `coveredAs`, not `pullFailed`, ask not older than the clear, and platform filter unchanged.

### 3.1 Every path that REMOVES a painted mark
| # | Path | Mechanism | Condition |
|---|---|---|---|
| R1 | Display switch OFF | tombstone (`tombstoneSwitchedOffKinds`, `abs:1285`) via `immediate` | kind off |
| R2 | Optimistic local repaint | `paintedBubbleRemovals` tombstones in-window painted ids not in new fold (`abs:783`) | a live fill pushes a row into the pill |
| R3 | Kept re-ask with saved view | tombstone kept ids not in `fills` (`datafeed:~7030`) | pending + saved view |
| R4 | Diff swap (`planBubbleDelta`, `abs:721`) | tombstone any held in-window id absent from the fresh answer | reconcile (15 s, only when pending exists), periodic 300 s, late-lane re-pull, removal swap, Display swap |
| R5 | Retraction / `marks_patch.remove` | `tombstoneBubbleSignatures` by id suffix (`abs:976`) | withdrawn fill |
| R6 | Any clear | `forgetPaintedMarks`, interval change, non-kept `resetData`, symbol swap | TradingView drops all |
| R7 | Late agent answer | CLEAR + repull | wallets|agent on |

### 3.2 Every path that leaves a painted mark STALE
- **S1 Full-read answers never tombstone.** Path F is add-only (`refreshMarks` semantics). A row displaced into a pill by a bigger trade, a pill whose remainder shrank, a kind that changed (pending `bundler` -> durable `sniper`) all stay drawn until R4/R6. Healing needs the diff swap. (CODE)
- **S2 `stale` swap results are discarded** (`abs:874-885`); see D3.
- **S3 Diff on an unsettled answer** removes sniper/bundler bubbles painted from a settled answer (D5).
- **S4 Pending confirmation only on a NAMED signature** (`ltm:735-750`): a pending fill outside the durable top-3 stays pending until `PENDING_MAX_AGE_MS = 60 s`, drawn. Intentional (it may exist below the cutoff). The group `count` is not incremented for it, so the pill under-counts by one until the next durable read. LOW.
- **S5 `mergePendingLiveMarks` evicts a durable row**: merged group is re-sorted and `slice(0, 3)` (`ltm:719`), so a larger pending fill pushes a real durable row out of the visible 3 without incrementing `count`; the pill says 0 hidden for a bar that has one. Transient (to next durable read). LOW.
- **S6 Ledger growth**: the painted ledger, TradingView's own mark store, and tombstones (time=1 entries) accumulate until a clear, because every automatic rebuild keeps marks. Each diff builds `projectedBubbles` as a full copy (`abs:519`) and `JSON.stringify`s each mark (`markVisualContent`). O(session) CPU and memory, bounded only by the next interval/symbol change or non-kept reset. MEDIUM-LOW (INFERRED slope; no measurement).

### 3.3 Every way the "few bubbles" state arises, and how long it persists
State A = only pending bubbles on right-most bars; state B = bars covered with rows + pills.
1. Reset not answered from the kept set (any of: no `kept` entry because ledger empty, TTL > 10 s, coverage test fails) -> wipe -> full read -> paint [A] (zero grace, pending non-empty) -> late global answer. Persists until: the durable reconcile swap runs and is not `stale` (>= 1.25 s after a fill, leading-edge, then 15 s min gap), or one of the 3-per-mount late-repull budgets fires (`marks-unsettled-retry.ts:121-188`, `agent-marks.ts:545`), or the next user pan. Budgets are per chart MOUNT and are only reset on remount (and `consecutive` on a settled answer), so after 3 events the late healing path is permanently off for the session. (CODE for budgets, INFERRED for observed 8-30 s alternation.)
2. Reset when pending is empty: grace is 10 s (stall) so the first paint waits for the full answer; no A state. This is why the problem is specific to busy tokens.
3. Wallet lane slow (> grace after global): wallet bubbles omitted from that paint; late answer -> diff swap (3 per mount).
4. Server shed / ClickHouse error: global lane returns `marks: []` + all kinds `unsupported` (200); see D5(b) for first-answer acceptance. Otherwise treated as lane-missing (no coverage) only if the kind was served earlier in the session.
5. 2,000-row cap or per-bar cap 10: not "few"; disclosed by pills.
6. Gate closed (`areTerminalChartMarksEnabled` false until `onChartReady`): intentional; prime (section 5) starts the bytes early.

### 3.4 Ways a VALID mark is permanently omitted (until the window changes)
- **O1 Duplicate legs consume top-K slots** (D6): bucket with tx A (3 legs) + B + C: top 3 = A,A,A; drawn = A; pill "2+" discloses 2 hidden but B/C are not drawable at this zoom. Disclosed but wrongly lost; zooming in recovers.
- **O2 Cross-kind first-wins dedupe** when the winning kind is later filtered out by a platform allow-list: handled (`dropped` counted); NON-ISSUE.
- **O3 Pending vs durable `slice(0,3)` eviction** (S5): a valid durable row hidden while the pending one is present; recovers on confirmation.
- **O4 Late wallet/agent/global answers after budgets are exhausted**: bubble absent until the next trigger (pan, fill, 300 s). Not permanent but unbounded in time.
- **O5 Viewport memory** (`visible-range-marks-refresh.ts`): a viewport is remembered as pulled when the debounced `refreshMarks()` is ISSUED (`:200-208`), before the pull answers. A pending-only paint or a late lane is not reported as `pullFailed`; the viewport is skipped for up to 300 s unless the ledger is cleared. Combined with a late-lane budget at 0 the window can stay A until the 300 s periodic swap. MEDIUM (CODE).
- **O6 `served_from` clamps**: the 28-day floor and `MAX_CANDLE_BARS` clamp move `from`; coverage is recorded from `served_*`, so scrolling to the clamped region asks again. NON-ISSUE.
- **O7 Multi-trader legs** (UNKNOWN).

## 4. Gate, prime, viewport memory, swap coalescer

### 4.1 Marks gate (`chart-marks-gate.ts`)
A module boolean. `areTerminalChartMarksEnabled()` is checked in `getMarks` before any work. Set false on mount/teardown (`tradingview-chart.tsx:841, 882, 994`) and true at `onChartReady`/`enableMarks` (`:979, :1306`). It is global, not per mint or per widget. On a persistent host (one widget re-used across tokens) a token switch sets false then true; a late `getMarks` for the previous token between the two is answered `[]` with no coverage and no `pullFailed`, so the viewport memory may later treat it as pulled. LOW (INFERRED).

### 4.2 Early prime (`tm:1023`, `datafeed:~4690-4750`)
- `primedCovering` (`tm:~950`): same grid + kinds, `ask.from >= entry.from`, and either `ask.to <= entry.to` or the primed window "reached the live edge when issued" (`entry.to + bucket >= issuedAt`). TTL 10 s.
- `usablePrimed` rejects a prime that names an asked kind in `unsupported` or whose `served_from` is past the ask start. It does NOT check `cohorts_settled`, so an unsettled prime stands in for the first ask (the later unsettled retry corrects it). LOW.
- Partial windows: a prime covers only `[entry.from, entry.to]`; a larger TV first ask falls through to a normal request, which is the right behaviour. Scroll-back pages prime their own range (8 per key). NON-ISSUE.
- The live-edge acceptance ignores how far `ask.to` extends past the prime; the tail is the pending lane's. Consistent with the kept-set rule, and shows what the kept rule should copy (D1).

### 4.3 Visible-range refresh (`visible-range-marks-refresh.ts`)
Debounce 120 ms; memory of 32 viewports keyed by `floor(from/b):floor(to/b)`; forgotten on clear generation, `noteVisibleRangeMarksPullFailed` (>= 30 s apart), 300 s. For the key at the live edge on a 1s chart each appended bar moves `to` by one bucket, so each report is a new key and issues `refreshMarks()`. The header comment documents this only for the scrolled-back case. Whether the right-edge-following case also refreshes per second is UNKNOWN (needs `refreshMarks` count), but it would explain per-viewer request cadence together with the 1 s cache-key quantisation. Memory is recorded at issue time, not at answer time (O5).

### 4.4 Swap coalescer (`abs:1047-1130`)
`BUBBLE_SWAP_COALESCE_MS = 2000`, one in flight, owed scopes unioned, `fresh` OR-ed. `requestBubbleSwap` re-requests on `stale|superseded` (correct). The two most important callers do not use it: durable reconcile (`tradingview-chart.tsx:2137`) and periodic (`abs:1023`) call `swapBubbleMarks` directly and drop `stale`. `swapBubbleMarks` re-runs `lastAsk.rerun` over the LAST ASKED window `from:to` (raw, un-quantised) so a fresh read is a distinct cache key every time (no hit, intentional `fresh:true`). Note `fresh:true` bypasses only the FE cache; there is no server bypass, so a reconcile 1.25 s after a fill can read the same server slice for the same quantised window if the second has not ticked (INFERRED; usually it has).

### 4.5 Coverage across partial windows, scroll-back, resolution change
- Coverage spans are keyed by selection revision (`kinds:walletGen:agentGen:epoch:platforms`); any change drops all spans (`abs:236-260`, `held.revision === revision`). Correct and conservative.
- Span merge on touch; cap 64, earliest dropped (`KEPT_MARKS_COVERAGE_SPANS_MAX`). Dropping the earliest span means a re-ask in deep history reads again; harmless.
- Slack of 2 buckets scales with the resolution: 2 s at 1s, 2 min at 1m, 2 days at 1D. The live-edge test therefore is permissive at coarse resolutions and nearly useless at 1s (D1).
- Resolution change: `forgetPaintedMarksOnIntervalChange` wipes ledger and spans before the 300 ms re-ask. `immediate`/`overlay` entries for another resolution are dropped. Correct.
- A degraded or pending-only paint records no coverage (`pullFailed`). Correct. The kept answer for a window whose span was recorded under `servedWindowOf` (saved-view's `served_to`) carries the age of the last SERVER read, not the last paint; this is the root of D1.

## 5. Cost

### 5.1 Marks per answer, 300-bar 1s window (INFERRED arithmetic from CODE limits)
- Hard ceilings: <= 3 rows per (bucket, kind), <= 10 per bar across kinds, <= 2,000 per response, + pills (<= 1 per truncated group, + events). 300 bars x 10 = 3,000 > 2,000, so the global cap can bind only on a saturated chart.
- At ~100 trades/min (1.7/s): ~500 trades in 300 s. Rows returned = flagged trades capped by top-3. If 20-60 % are flagged under >= 1 enabled kind, expect ~100-300 rows + tens of pills. A trade under k kinds is k server rows, 1 drawn bubble. Row JSON ~400-500 B (44-char trader + 88-char signature + execution_* + usd) -> ~50-150 KB per answer before compression. UNKNOWN: no body-size measurement was taken.
- Wallet lane: same grid, one kind, up to 64 wallets; much smaller body, same scan cost.

### 5.2 Per-delivery work (CODE)
| Step | Cost | Redundant when data unchanged? |
|---|---|---|
| Network: GET + POST | scan or cache | yes: an unchanged window is re-fetched on each full read; no ETag/`version` on the wire |
| `normalizeMarksResponse` | O(rows) | yes |
| `mergePendingLiveMarks`, `mergeMarksResponses`, `walletMarksToBuckets`, `mergeAgentBuckets` | O(rows) + sorts | yes |
| `marksResponseToTvMarks` (dedupe set, per-bar budget search <= 11 steps/bar, avatar/identity lookups, `executionPlatformPresentation`) | O(rows x groups) | yes |
| `mergeMarksOverlay`, `notePaintedMarks` | O(marks) Map writes | yes |
| `planBubbleDelta` (swap path) | O(ledger) copy + `JSON.stringify` per mark | the diff exists to skip unchanged ids (good); but it copies the whole ledger |
| TradingView adapter | re-processes every delivered mark; the adapter `JSON.stringify`s every mark per pull for a debug log (`m2t` TvMark doc, "per pull") | yes: a full answer re-delivers every unchanged mark. Kept delivery re-delivers the ENTIRE ledger incl. other windows |
| Canvas | visible bars only; per mark: circle + ring + (label text up to 2 chars | image draw with fallback). Images are keyed by URL (KOL avatar, ghost, platform logo, emoji data-URL) | per frame, library-owned; cost scales with visible marks, `minSize` 24 px x stack spacing 1.4x |
The delta path (`swapBubbleMarks`) is the only one that avoids redundant TradingView work. Ask-driven full answers (viewport, reset re-ask, optimistic paint) do not.

### 5.3 Where a per-view budget must live to be correct
- It must be applied **after the signature dedupe and before id assignment, in `marksResponseToTvMarks`**, because only the FE knows pixel geometry (bar spacing, pane height, stack spacing 1.4 x 24 px) and the final dedup (cross-lane, agent, platform filter). The server cannot know it.
- The server keeps what it does now: exact `count`, top-K by size. Any FE budget must degrade into the SAME observable form: rows beyond the budget join the bar's existing count pill (`hiddenFor`), never vanish. `hiddenFor` already adds `(g.rows.length - g.rendered)` (`m2t:902-906`), so a per-view budget plugs in as a lower `allowed` per bar chosen from the view, not a new mechanism.
- A per-view total (not just per-bar) must rank across bars by size so a quiet bar with one big trade beats a bar with ten small ones, and every cut must increment a pill. Unobserved omission (the `slice(0,3)` in `ltm:719`, the signature dedupe of legs) must be eliminated first, otherwise the pill under-reports.

## 6. Interaction with resets

### 6.1 What `keepMarks` guarantees (CODE)
- Only for same-series rebuilds (`refresh`, `unseal`, `rebuildSeriesForCorrection`): `tradingview-chart.tsx:1406, 1511`, `terminal-refresh-signal.ts:294`. `kept.set(mint,{at})` iff `keepMarks && ledger non-empty`.
- The re-ask is answered from the ledger + staged deltas with no network, merged with the pending lane through ONE fold when a saved view for that exact window+revision exists.

### 6.2 Where it fails (each CODE)
1. **Ledger empty** (`painted.marks.size == 0`): `keeping=false`, spans wiped. A window legitimately holding no flagged trades is re-read on every reset. LOW.
2. **TTL 10 s** between reset and the re-ask (`abs:363`): a slow `getBars` makes the kept set expire, wipe, full read. MEDIUM when candles are slow (a correction reset is exactly then).
3. **Coverage test** (D1): the dominant failure.
4. **Slack 2 buckets**, scale-dependent (see 4.5).
5. **`forgetPaintedMarks()` on an uncovered ask wipes ALL spans** and the viewport memory (`clearGeneration`), not just the uncovered part. One mis-sized ask costs the whole history re-read.
6. **64 spans cap**: earliest dropped; harmless.
7. **Pending fill + no saved view** forces `repull=true` (budget 3 per mount) rather than folding.
8. **Gates before the take**: G0/G1 return before `takeKeptMarksAnswer`, leaving a `kept` entry in place; it can answer a later unrelated ask within 10 s from a ledger TradingView no longer holds (Hide All then Show within 10 s). LOW.

### 6.3 The invariant it should satisfy
After a candle-only rebuild (same mint, same resolution, same selection revision, no marks-relevant event since): **zero network, zero fold, zero id churn, one re-delivery of the retained TvMark array for exactly the asked window**, and `coverage` unchanged. Changing the window is the only reason to read. The re-delivery itself is unavoidable (TradingView drops marks on `resetData`, lab E4). What breaks the invariant today: the coverage predicate compares with the wall clock instead of recording whether the span reached the live edge; the TTL bounds an event (history arrival) that has no bound; and the delivered set is the whole ledger, not the asked window.

## 7. Hide All / per-kind toggles

- Hide All sets `markersHidden`; `readEnabledBubbleKinds` returns all-false (`stores/chart-settings-store.ts:468`); `toggleAllBubbles` calls `swapBubbleSelection` (`terminal-chart-toolbar.tsx:1046-1049`). That tombstones every painted non-tombstone id (kindless pill only when no kind remains), stages them as `immediate`, and calls `refreshMarks()`.
- **D2 (INFERRED).** TradingView's ask lands in `getMarks`, which hits gate G0 and returns `[]` before reaching `takeImmediateMarks`; `mergeMarksOverlay` consumes only `overlays`, not `immediate`. The follow-up `swapBubbleMarks` re-runs the prefetch (all-off key `...:none`, marks `[]`), plans removals for every held in-window id, and again stages them as `immediate`. Net: the tombstones may never be delivered while all kinds stay off; bubbles stay drawn until a clear. Verify: Hide All with `window.__chartMarks()` open; `immediate.taken` stays 0 and `demotedTtl` rises on the next Show. There is no unit test for the all-off path in `apply-bubble-selection.test.ts`; `trade-marks.test.ts:1316` covers only the "no request" half.
- Re-enable: `swapBubbleSelection` -> saved view -> `plan.add` reads only the enabled-again kinds, merges, folds all kinds together (so a trade shown under a hidden kind reappears under the next). A stale Hide-All `immediate` entry older than 1.5 s is demoted into `overlays` and merged BEFORE the answer, so the answer's ids win; ids absent from the answer remain tombstoned. No corruption found. NON-ISSUE.
- Selection race: `selectionFloors` + `dropHiddenKinds` on asks that predate a switch (`abs:677-703`); a read spanning a switch is `stale` and retried 2x immediately then coalesced. Correct.
- Per-kind OFF while a kept set is pending: `takeKeptMarksAnswer` drops hidden kinds (`dropHiddenKinds`); coverage revision changed so the kept set is refused and the ledger wiped (full read). Costly but correct.
- Tombstones accumulate as ids at time=1 inside TradingView's store (S6).

## 8. Defect candidates and non-issues

Severity: H = visibly wrong or costly on a busy token now; M = wrong in a bounded window / costly at scale; L = cosmetic or latent.

| ID | Sev | Defect | Evidence | Fix direction (no caps/timers; identity and invariants) |
|---|---|---|---|---|
| D1 | H | Kept-set coverage: live-edge decided against `Date.now()` at ask time with a 2-bucket slack; `span.to` is the last answer's `served_to`. At 1s any reset > ~2 s after the last recorded answer is uncovered -> wipe + full read | `abs:383-402`; spans recorded `datafeed:6869`, `served_to` = `marks.rs:704` | Record `reachedLive` on the span when it is painted (`coveredWindow.to >= servedNow - bucket`); in `keptCoveredWindow` treat a `reachedLive` span as covering any `ask.to >= span.to` (the tail belongs to the pending lane and diff swaps by contract). Drop the TTL: the kept entry is valid until the next ask or the next clear; it is cleared by an interval/symbol change, not by time. Deliver only ids inside the ask window |
| D2 | H? | Hide All tombstones staged as `immediate` but consumed after gate G0 | `datafeed:~6889` vs `:7080`, `abs:1285-1310` | Consume `immediate`/`overlays` in the all-off gate (a staged delta IS the answer), or deliver tombstones directly with `refreshMarks` replaced by a one-shot add of the tombstone array. Add the all-off test. Verify first (`__chartMarks`) |
| D3 | H | Reconcile/periodic swaps return `stale` on a live chart and nothing retries | `abs:874-885`, `tradingview-chart.tsx:2137`, `abs:1023-1040` | Route them through `requestBubbleSwap` (retries stale/superseded) or give swaps `staleOn:"resolution"`: a read of an older window is still correct for the ids inside it (removals are already window-confined, `abs:895`). Staleness should mean "interval or selection changed", not "the viewport key moved" |
| D4 | H | Pending-only first paint + late-repull budgets of 3 per mount, never refilled | `datafeed:7101,7416,7390`; `marks-unsettled-retry.ts:121-188`; `agent-marks.ts:545` | Replace zero-grace-on-pending with a rule on the read, not on the fill: paint pending at once but keep the ask open for the durable answer and deliver it as a diff (the swap) without a budget. A re-pull should be owed by state ("a lane was late and not yet delivered"), not counted |
| D5 | M | (a) `marksPrefetchLaneMissing` ignores `cohorts_settled`: unsettled answers drive removals, are saved as the view and recorded as coverage; (b) a never-served kind in `unsupported` is treated as "unknown to the server", so a first-answer shed is accepted as a complete empty window | `datafeed:2795-2823`, `:2860-2863`; server `marks_unavailable` | (a) treat `!cohorts_settled` for cohort-dependent kinds as lane-missing for removals/coverage (adds allowed, removals/coverage not). (b) distinguish "unknown" from "unavailable" on the wire: separate arrays (`unsupported_kinds` vs `unavailable_kinds`) or a `served:false` flag; the FE session set `servedMarksKinds` then goes away |
| D6 | M | Multi-leg signatures: wire has no leg identity; top-3 slots and the pending map are keyed inconsistently (sig vs sig+event_index) | `marks.rs:1117,1385,1477`; `ltm:599`; `lib/terminal-trade.ts:1418` | Pick ONE identity contract: a mark is a transaction (signature) per (kind). Aggregate legs in SQL (`GROUP BY signature` before the bucket group: sum SOL, first leg's trader/side) so top-K ranks transactions and `count` counts transactions; the pending map then matches. Or ship `event_index` and key everything on `(signature, event_index)`. The first is consistent with the tape and the id format |
| D7 | M | Viewport memory records at issue time; pending-only/late paths do not forget it | `visible-range-marks-refresh.ts:200-208` | Record a viewport as pulled when a COMPLETE answer for it is delivered (the same event that calls `noteMarksWindowPainted`); share one coverage store between the kept set and the viewport memory instead of two |
| D8 | M | Full-read answers are add-only (S1): displaced rows, shrunk pills, kind changes stay painted until a diff | `datafeed:7725`, `abs` S1 | Make the full-read path emit tombstones like the optimistic path (`paintedBubbleRemovals`) whenever the answer is COMPLETE (not `laneMissing`, settled) and the ledger is non-empty; this makes the ledger the single truth and removes the need for the 15 s healer in the common case |
| D9 | M | Server `served_to = now` is stamped on a slice up to 10 s (live) or 60 s (past) old | `marks.rs:119-124,704`, handler `:3342` | Return `as_of` (time the slice was computed) and let the FE record coverage to `as_of`. Costs one field; removes the unprovable claim. Then the FE's live-edge rule can be "span reached as_of >= now - live TTL" without guessing |
| D10 | M | Wallet lane uncached and unsingle-flighted; GET live-tail key changes every second at 1s | `marks.rs:3549`; `:1832` | Key the wallet lane by `(mint, bucket, from, to, hash(wallets))` with the same TTLs and flight lock; snap the live `to` to a coarser grid server-side for the cache key only (rows beyond `now` are empty anyway) so concurrent viewers share one scan |
| D11 | L-M | Pending vs durable kind mismatch -> two ids for one trade until a diff | section 1.3(1) | Make the pending id kind-independent for the dedupe step: key the ledger by signature, with the winning kind as an attribute, so a kind change is a content change of one id. That requires the id contract change in D6 (id = `trade:${signature}` per bar, kind in content) - a larger change; alternatively tombstone the superseded pending id inside `confirmPendingLiveTradeMarks` |
| D12 | L | `mergePendingLiveMarks` evicts durable rows by `slice(0,3)` and does not bump `count` | `ltm:714-721` | Merge pending as additions with `count+1` if its signature is absent; do not truncate (the fold's budget already caps per bar) |
| D13 | L | Painted ledger / TradingView store / tombstones grow without bound across keep-resets | `abs:519`, tombstones in `painted` | Prune the ledger to ids inside the union of covered spans on each delivery; replace tombstone entries by deleting the id from the ledger once TradingView acknowledged the tombstone |
| D14 | L | Marks gate is a global boolean | `chart-marks-gate.ts` | Key it by widget/mint; answer a pre-gate ask as "unanswered" (no coverage) - already the effect, so this is hygiene |
| D15 | L | `LIMIT 1 BY` arbitrary survivor can flip attribution | `marks.rs:1117` | Add `ORDER BY` a stable tiebreak (e.g. max `execution_evidence_version`) or `argMax` in the group |

### Non-issues (verified)
- Tape ids `pulse-${ts}` / `room-${ts}-${seq}-${i}` never become mark ids (section 1.2).
- Server determinism: top-K tie-break total, `sort_wire_order` before the global cap (fixes the 128-survivor-set flicker noted in `marks.rs:1709`), `cohorts_settled` in the cache key, errors not cached, `usd` stable (row's own rate).
- Count exactness and the pill budget: `hiddenFor` counts server cuts + budget trims and excludes cross-kind dedupes; the bar search reserves events and disclosure slots (`m2t:924-953`).
- Revision/coverage keying by selection; interval change wipe; stale-answer drop by `lastClearGeneration`; wallet/agent generation guards on in-flight answers.
- Wallet lane degrade: `unsupported:["wallet"]` is never cached (`tm` wallet fetch).
- Kind id switching on Display toggle (first-wins dedupe) is intended and handled by the saved-view refold.
- Grid clamps: `served_from/served_to` honest at the clamp edges.

## 9. Recommended order of work
1. Verify D1/D2/D3 with `window.__chartMarks()` (add counters: kept-covered true/false by reason, swap verdict histogram by caller) on a 1s chart; the three are cheap to confirm and cover the reported alternation.
2. D1 + D3 together remove most resets-that-read and most healing failures; D4 then deletes the budgets.
3. D9 (`as_of`) and D6 (leg identity) are the backend-visible contract changes; ship them as additive fields.
4. D5(b) and D10 are server-side honesty/cost; D8/D13 make the ledger authoritative.

## CR-41/CR-42 zoom and history (2026-10-31, fe-wt-chart-lag @ 1154937f6 + this branch)

Labels as above. FE paths under `fe-wt-chart-lag/src/`, TV bundle = `public/charting_library/bundles/library.f615dbeaa9fac48853ce.js`.

### A. Zoom (CR-41)
1. TradingView `refreshMarks()` (`charting_library.d.ts:10943`) -> `barsMarksSources().forEach(refreshData)` -> `refreshData(){ null!==_lastRange && getData(_lastRange) }`; `getData` calls `ChartApiInstance.getMarks(...)` for `_rangeDifference(range)` and in the callback does `this._marks[e.id]=e` per mark then `updateAllViewsAndRepaint()` (bundle, grep `refreshData(){`). It never clears: the only clears are `clearMarks()` (`_marks={}`), on `onSymbolIntervalChanged` and `symbolResolved`. CODE (vendored library). So a refresh cannot blink the layer by itself; it merges by id. A series `completed` event (every getBars page landing) also calls `getData({first bar, last bar})`: additive too.
2. Our zoom path: `subscribeVisibleRangeMarksRefresh` (`components/terminal/tradingview-chart.tsx:2366`, `lib/tradingview/visible-range-marks-refresh.ts`) -> 120 ms debounce -> `refreshMarks()` -> `getMarks` full read (F). Full read tombstones: `trenchers-datafeed.ts:7870` -> `paintedBubbleRemovals` (`apply-bubble-selection.ts:856`) lists painted in-window ids NOT in `rendered` (`nextIds.has(id)` skip, :865), so an id the same answer draws is never tombstoned: no remove+re-add of one id. CODE; pinned by `zoom-marks-datafeed.test.ts`. Introduced by fe#10712 (165ff92e1, today) but not a blink source. Incomplete (laneMissing/provisional) answers never tombstone (`:7869`).
3. Resets: no zoom code path calls `resetData`. The view-driven rebuilds are the owed-correction ones (`subscribeChartVisibleWindow` handlers, `trenchers-datafeed.ts:4518` pool, `:9694` token -> `scheduleServerReset("on_screen")`, `repair?.noteViewMoved()`), fired when a zoom-out brings an owed off-screen bucket on screen; held under the pointer (10 s, `painted-bar-repair.ts:99`). Pre-existing (TRE-7148, 2026-10-17; TRE-7976 10-24). A resetData wipes TV's bars AND marks (TV 31.2), then the kept set repaints: a real blink, but only when a correction is owed.
4. Cover: `terminal-chart-surface.tsx` covers per mint swap / supply resolve only; zoom does not arm it. CODE.
5. Verdict: the marks layer provably does not blink from a zoom on unchanged data. A zoom blink can come from (3) when a correction was owed, or from TradingView's own repaint; not provable without a browser trace (`window.__chartServerBars().resetsByCaller` before/after a zoom would settle it). UNVERIFIED.

### B. Old history (CR-42)
1. Ladder: `marks-bucket-secs.ts:23` rungs; the terminal's resolutions (1S..1D, `interval-map.ts`) all land exactly on a rung, `snapToLadder` only for exotic ones. Bar alignment: the fold places everything at `bucket.bucket_ts` (`marks-to-tv-marks.ts:858,874`), the server's epoch grid, equal to the candle grid. No misplacement found. CODE.
2. `quantizeMarksRange` (`terminal-marks.ts:321`) mirrors `align_marks_window` snapping. OK.
3. ROOT CAUSE (CODE, backend `marks.rs:660-700`, `candles.rs:91`): the server re-clamps every marks window to 2,000 buckets, moving `from`. Default rung is 1S = 33 min. FE recorded coverage from `served_from` (correct, `trenchers-datafeed.ts:7829`) but no code asked for the cut-off older part; TV believes the whole range loaded (`_loadedRange`), the viewport memory (`visible-range-marks-refresh.ts`) remembers the viewport as pulled. Result: zoom-out beyond 33 min at 1S, or a sparse old token (bars hours apart), shows bubbles only on the newest 2,000 buckets. Pre-existing (not from today's PRs).
4. Scroll-back pages prime their own `[from, to]` (`primeHistoryPageMarks`, `trenchers-datafeed.ts:4783`), `from = min(period.from, to - countBack*res)`; count-mode sub-minute pages cover far more wall time than that when sparse, so the page prime under-asks there too; the split covers TV's own whole-series ask.
5. Coverage claims: `keptCoveredWindow` (`apply-bubble-selection.ts:440`) requires `ask.from >= span.from - slack`, so the reached-live rule never covers a window older than the span. `coveredWindow` = served intersection (`trenchers-datafeed.ts:7829`). No false claim found. CODE.
6. Retention: server floors at 672 h. A 1S candle older than the 28 d MV floor is served at res=60 only for the floor probe (`trenchers-datafeed.ts:~525`), the chart stays at its own resolution; marks older than 672 h do not exist at any bucket (`served_from` = floor). Whether `trades_marks` holds data older than that for the requested rung: UNVERIFIED (no backend access).
7. Fix: `marks-window-split.ts` + `fetchWide` (`terminal-marks.ts:504`). Limit: 6 windows; beyond that, owed. Backend request: make the marks window ceiling time-based (672 h floor) instead of `MAX_CANDLE_BARS` buckets (`marks.rs:690`), so one request serves a sparse day-wide 1S viewport; row output is already bounded by `MARKS_TOP_ROWS_MAX` (2,000) and `max_result_rows`.


## CR-40 platform bubbles (2026-10-31, FE origin/dev 2a2861b45)

Symptom: the TradingView terminal chart lags heavily with the Platform kind on. Labels as above; MEASURED-local = this machine, headless Chromium (software raster) / vitest.

**(a) What the kind adds.** Not every trade: the server's `platform` kind is a confirmed, persisted per-fill proof (`marks.rs:133-162`, `platform_mark_sql`, status `confirmed` and one of 5 providers), and it is ranked like every kind: top `MARKS_TOP_K = 3` by SOL size per (bucket, kind) (`marks.rs:105`, `:1149-1178`). So it adds at most 3 rows/bar and one pill when `count > top.length`. It does not bypass the 10/bar budget: `MAX_MARKS_PER_BAR = 10` (`marks-to-tv-marks.ts:194`), allowance searched downward per bar, `hiddenFor` (`:900-906`) adds trimmed rows to the pill; the pill's `total` is withheld only when a platform filter is active (`:970-975`). At 300 bars that is up to 900 rows + 300 pills = 1,200 marks for the kind alone. Platform kind is DEFAULT OFF (`chart-settings-store.ts:344`), so a user who turned it on has 1-4 extra bubbles per bar. Every row that has `execution_platform` also wears the logo whatever its kind (`:478-493`), so bundler/sniper/KOL bubbles carry logos too.

**(b) Per-mark render cost.** Our code draws nothing: `imageUrl` is passed through (`apply-bubble-selection.ts:224`) to the library, which loads the image and `drawImage`s it per mark per repaint (library-owned, not changeable). Platform logos were `/trade-platforms/*.svg` (`trade-execution-platform.ts:53-63`): an SVG `HTMLImageElement` is re-rasterised on every `drawImage`. MEASURED-local, 1200 draws of one 24 px logo per frame: axiom 44, gmgn 64-70, padre-bubble 22-29, fomo 21-32, cielo 22-24, trojan 426-523 ms/frame (trojan.svg is 20 KB with a gradient) vs 5-7 ms for a 96 px PNG. There was no image cache of ours (nothing in `src/lib/tradingview` creates an `Image`); the browser caches the decode of a URL but not the SVG raster. At 1,200 visible marks the SVG draw cost alone exceeds a 16 ms frame by 1.3-30x. This is the dominant cost driver.

**(c) Refetch/refold on viewport move.** Cache key = `from:to:resolution:revision:platforms` (`datafeed askKey`, `trenchers-datafeed.ts:~7056`), so every viewport move (at 1s every second) is a new key and a new full answer. After the fold every mark of the window was handed to TradingView again (`onDataCallback` delivered `marks` whole), although the ledger already held them unchanged and TradingView keeps marks until a clear. INFERRED cost: the library re-processes each delivered mark and (per the 5.2 table) its debug `JSON.stringify`. Fixed by delivering only the not-yet-held difference.

**(d) Main-thread work per answer.** MEASURED-local `marksResponseToTvMarks`, 300 one-second bars, 900 rows, mean of 30: platform 1.9 ms, bundler 2.5 ms, both 3.5 ms. The fold is NOT the problem. Merge/normalise are O(rows) of the same order (not benchmarked separately; UNKNOWN in the browser, no profile taken). The real-browser frame cost is in (b).

**Changes (PR "perf(chart): platform bubbles render once per logo and deliver only deltas").** PNG bubble logos; `marksNotYetHeld` + `droppedByReset` in `apply-bubble-selection.ts`; `marks-image-cache.ts` priming. No new cap, no timer: nothing is omitted from the chart.

**Not verified:** a full-widget Chromium run with the real TradingView library (CR-40 symptom itself, FPS before/after); that the library's loader reuses the primed image; real-user trojan share.
