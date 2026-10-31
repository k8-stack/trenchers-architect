# Findings and root causes (ledger)

Status: 2026-10-31, after Phase 0/1 audits (docs 01a, 01b, 04, 05, 06 + BASELINE).
Labels: MEASURED (prod metric/log/screenshot), CODE (read in source, file:line in
the cited doc), INFERRED, UNKNOWN. Classes: CONFIRMED (measured), SUPPORTED
(code-proven mechanism, impact inferred), HYPOTHESIS (mechanism plausible, not
shown), NON-ISSUE (checked and ruled out).

Line references: D = `src/lib/tradingview/trenchers-datafeed.ts`, P =
`pulse-candles.ts`, F = `terminal-history-floor.ts`, ABS =
`apply-bubble-selection.ts`, C = `components/terminal/tradingview-chart.tsx`,
RB = backend `crates/st-indexer/src/terminal/room_bars.rs`, all at FE
55c958880 / BE 25a5fc2605.

## A. Confirmed (MEASURED)

| ID | Finding | Evidence | Sev | Doc |
| --- | --- | --- | --- | --- |
| CR-01 | A 1s chart on a busy token (~100 trades/min, USD/MarketCap, bubbles on) does a full-series rebuild (`resetData`) every 8-30 s, on two interleaved ~30 s clocks. Client reload reason = `older_bucket` (45 asks; `reconnect` 1, `seq_gap` 1). | indexerd logs 08:00:20-08:03:55Z (14 cycles); `__chartServerBars()` 08:50Z | High | 04 §B.2 |
| CR-02 | Every rebuild re-walks the history floor: 1S 1 d, 1S 6 d, page limit 301, res=60 from=0 32 d, all empty, plus a 1-row settle read: 6 server reads per cycle, 24 reads/min for one tab (fleet peak 296 reads/min during that session vs ~30/min daily mean). | logs; BASELINE | High (cost) | 04 §B.3 |
| CR-03 | Each rebuild drops every bubble; they come back ~10 s later from a full `/marks` re-read. Screen alternates "live pending bubbles only" / "every bar covered + fold pills". | 5 screenshots 08:02-08:03Z; `/marks` + `/marks/wallets` 9/min each | High (UX) | 05 §3.3, §6 |
| CR-04 | Trades tab frozen on the same five rows, each shown twice, ages stuck at 2s/3s, from 08:02Z to 08:50Z while header stats and the chart kept moving. | screenshots 08:02, 08:50Z | High | 06 §3 |
| CR-05 | Client `stale_close` killed sockets 579 times / 24 h against 864 opens with ~12 live sessions; each close = resubscribe + a seq-proof or screen read on every open chart. | `rt_client_connection_total` | High (transport) | 01b D1 |
| CR-06 | The ws tier loses nothing: `ws_frames_dropped_total` 0, `ws_room_seq_gap_total` 0, resync 0, relay p99 25 ms. Rebuilds are NOT caused by lost frames. | BASELINE, 01b §1-2 | n/a | 01b |
| CR-07 | Rooms re-send every closed 1s bucket as a FINAL confirmation: 9.88 M `finals` / 24 h vs 4.20 M forming bars; server-initiated `bar_reset` only ~2,400 / 24 h fleet-wide. So >99 % of older-bucket frames reaching the client carry no server value change. | BASELINE; RB:2110-2207 | High (contract) | 01a §2.3, D1 |

## B. Supported by code (mechanism proven, impact inferred)

| ID | Finding | Evidence | Sev | Doc |
| --- | --- | --- | --- | --- |
| CR-10 | **Blind reload when asks never stop.** A server-reset swap whose read is "stale" (a newer ask arrived while it was in flight) re-reads at most `MAX_RELOAD_REREADS` = 2 times, then commits "the plain drop": `invalidateTerminalCandleCache` + `resetData` with NO verified read, counted `visible_reload` ("a counted CLIENT BUG"). On a 1s chart finals arrive every second, so any difference-stream faster than one read round trip ends in a blind reload. Explains the missing 1500 s canonical read per cycle in the logs. | D:9211 (`stale = entry.covers < resetAsks`), D:9384-9437, server-live-bar.ts:395-399 | High | 04 §B.1, this doc |
| CR-11 | `older_bucket` bypasses the 5-minute batch that `bar_patch`/`bar_reset` obey (TRE-7524): it probes within 1 s and swaps within ~6 s, governed only by the 5 s gap. | D:9750-9753 vs D:10632-10699 | High | 04 F1 |
| CR-12 | Rebuild kills the floor memo twice over: the swap commit and the plain drop bump the mint candle generation (P:4245 -> P:2157) although closed-bucket replacement does not move backfill coverage; and the memo is keyed to an instant (`beforeSec > facts.to`, F:236) so a proven "none" dies after 1 s at 1S. | CODE | High (cost) | 04 F2 |
| CR-13 | Kept-marks coverage judges "at the live edge" against `Date.now()` with 2 buckets of slack, so a same-series rebuild more than ~2 s after the last marks answer wipes the painted ledger and triggers a full `/marks` read; plus a 10 s TTL. | ABS:383-402, :117 | High | 05 D1 |
| CR-14 | After a wipe, the first paint delivers ONLY pending live fills (zero grace for the durable lanes whenever any pending fill exists); recovery is a diff swap throttled to 15 s plus late-repull budgets of 3 per mount that never refill. | D:7101, 7390, 7416; marks-unsettled-retry.ts:121-188 | High | 05 D4 |
| CR-15 | Durable and periodic bubble reconcile swaps return `stale` whenever TradingView noted a newer ask with a different window (every second at 1s) and nothing retries them. | ABS:874-885; C:2137 | High | 05 D3 |
| CR-16 | Unsettled-cohort answers (`cohorts_settled:false`) drive removals and are recorded as coverage; a first-answer shed is accepted as a complete empty window. Valid bundler bubbles can vanish until the next settled answer. | D:2795-2823, 2860-2863 | Medium (correctness) | 05 D5 |
| CR-17 | Mark identity: wire rows carry no `event_index`; multi-leg routed swaps fill the top-3 slots and the pending map is keyed by signature only; full-read answers are add-only (displaced rows stay painted). | marks.rs:1117/1477; ltm:599; D:7725 | Medium | 05 D6, D8, D11 |
| CR-18 | Tape has no watchdog or poll (`refetchInterval:false`); its only live source is the room `trades` frames. The room `live_bars` heartbeat counts as room liveness, so a dead tape under a live chart reads healthy. | use-trades.ts:170; 01b §12 | High (recovery) | 06 #1, 01b |
| CR-19 | Age ticker skips every tick while `isRouteTransitionPending()` with no deadline; `committedPathname` is never reset when leaving AppLayout, so the gate is stuck pending on `/arena`, `/login`. | use-live-age.ts:35; route-transition-gate.ts:49-56; app-layout.tsx:107 | Medium | 06 #2, #3 |
| CR-20 | Reload-built FINAL bars (after a late fill / revision / retraction) drop the `usd` leg and may change volume/open; one late fill cascades to every later bucket that finalises before the reload lands (~10 s of 1s bars). | rooms.rs:571-585; RB:1205-1218, 1409-1450 | High for USD charts | 01a D2, D4 |
| CR-21 | Five rebuild paths run outside the series reset governor (rate repaint/unseal, pool rebuild, sparse-seal unseal, refresh coalescer, first-history revival) and no per-caller reset counter exists; `__chartServerBars()` counts only server-reset reasons. | 04 §D table, F6 | Medium (observability) | 04 |
| CR-22 | A subscription has no `alive` flag: a late fetch from an unsubscribed instance can still write the shared per-series ledger. | 04 §C.3 | Medium (race) | 04 F5 |
| CR-23 | 12-15 whole-view `useTokenView` consumers with no `select`/memo re-render on every patched view (price on every trade frame); each registers its own pulse listener. `positionHost` forces layout every 500 ms, not visibility-gated. Compact layout renders all 200 tape rows. | 06 §4, §6 | Medium (cost) | 06 #4-#6 |
| CR-24 | Transport observability: relay checks tape `seq` only, never `bar_seq`/`epoch`; `ws_room_frame_route_total{kicked}` counts capability-gated skips (733 k/24 h, zero real kicks); `room_stats lagged` 866 k counts missed events not frames; client telemetry sampled ~3-4 % with an UNKNOWN rule; nothing traces one frame end to end. | 01b D7, D8, §5 | Medium | 01b |
| CR-25 | Hidden tabs get no room frames (by design, `WS_VISIBILITY_PROTOCOL` on); on return the chart sees a `bar_seq` gap and reloads. Each tab switch = one chart read. | 01b §8 | Low (design) | 01b |
| CR-26 | Server `served_to = now` is stamped on marks slices up to 60 s old; wallet marks lane is uncached and not single-flighted; GET live-tail cache key changes every second at 1s. | marks.rs:119-124, 704, 3549, 1832 | Medium (cost) | 05 D9, D10 |

## C. Hypotheses (not shown; evidence that settles each)

| ID | Hypothesis | Settles it |
| --- | --- | --- |
| CR-30 | After a rebuild the last ~110 s are history-drawn (stored `candles_usd_1s` legs); finals for those buckets compare the room's USD leg against the stored leg, and any > 1e-9 relative difference (ordering tie-break, a fill one side missed) reads "different" and re-arms the loop. Self-perpetuating if true. | `__chartFirstPaint()` `replaced`/`confirmed` in USD vs SOL mode; a 20-bucket room-leg vs `/candles?unit=usd` comparison (needs an authenticated ws client or a browser) |
| CR-31 | The two ~30 s clocks are one clock (the 30 s wide reconcile read, `wideReadAt`, cleared by each generation bump) with an ~8 s tail, not two subscriptions. | `__chartServerBars()` `swaps` vs `visibleReloads`; browser network panel lane tag (ws lane vs `readTerminalCandleWindows`) |
| CR-32 | Tape freeze = lost room subscription (or stuck rAF flush) while the chart stays alive on pulse frames + its own datafeed listener. | DevTools steps in 06 §9.A; `window.__gate` probe |
| CR-33 | Hide All never removes drawn bubbles: tombstones staged `immediate` but the all-kinds-off gate returns `[]` before `takeImmediateMarks`. | `__chartMarks().immediate.taken` during a Hide All |
| CR-34 | `supply` (mc_supply vs total_supply) flips during a session and re-issues a denom `setSymbol`, which wipes bubbles with no rate limit. | log `encodeSymbolId` per effect run |
| CR-35 | `stale_close` fires on visible tabs after main-thread stalls make `lastMessageAt` old while the socket is fine. | correlate `stale_close` with `rt_client_longtask` and visibility |

## D. Non-issues (checked)

- Redis/ws frame loss, reorder, duplicate delivery, cross-mint contamination on token switch, room-cap rejection (01b).
- `sameValue` epsilon (1e-9 relative is right for f64); stitched-open handling; market-cap multiplication (same supply both sides) (04 §A.4-A.5).
- Tape row keys `pulse-${ts}` / `room-ts-seq-i`: room rows carry the real signature; synthetic keys only for empty signatures (06 H2 refuted).
- The 10 s localStorage candle persist (~70 KB, < 1 ms) (06 H5).
- Per-tick cost of the 400 ms toolbar sync, 1 s liveness, ws staleness timers (06 H6).
- The 32-day vs 28-day floor probe span: three deliberate constants (01a §1.3).
- Closed buckets being re-opened by a later trade on the server: impossible (01a).
- The trade-send HEAD keepalive 404s every 30 s: intentional (trade-send-keepalive.ts).

## E. What the five measured facts chain into (the working root-cause model)

1. Rooms confirm every closed 1s bucket as a FINAL (CR-07). The client compares each
   with what it drew; most are equal. Some differ: true late fills at 1s, reload-built
   finals without a USD leg (CR-20), and possibly a basis artefact on history-drawn
   buckets (CR-30).
2. Each difference is an immediate `older_bucket` ask (CR-11). While its probe read is
   in flight more finals arrive; after two re-reads the pipeline gives up proof and
   does a blind reload (CR-10). That is the full `resetData` (CR-01) without the
   canonical read the logs do not show.
3. The reload bumps the candle generation, so the history floor is re-walked (CR-12,
   CR-02) and TradingView re-reads the visible window from the server.
4. The reload drops the painted bubbles; keepMarks cannot answer because coverage is
   judged by wall clock (CR-13); the first paint is pending-only (CR-14); the healing
   swaps are dropped as stale (CR-15). That is the flicker (CR-03).
5. The rebuilt tail is history-drawn; the next finals land on it and, if CR-30 holds,
   differ again. The loop sustains itself at the governor's floor.

Steps 1-4 are CODE-proven; the counters Anand was asked for (`swaps`,
`visibleReloads`, `replaced`/`confirmed`, SOL vs USD) distinguish CR-10 from a
proven swap and CR-30 from true late fills. The fixes in `07-remediation-plan.md`
do not depend on which: both the blind reload and the unbatched older-bucket
path are defects in their own right.

## F. Reported after Wave 1 deploy (Anand, 2026-10-31 ~13:00Z; prod FE 2a2861b45)

| ID | Report | Status |
| --- | --- | --- |
| CR-40 | With the Platform bubble kind ON, the chart lags heavily. | REPORTED; investigating (rendering cost: platform monogram/logo image per mark, every trade carries a platform so per-bar caps fill, canvas re-rasterisation per repaint) |
| CR-41 | Zooming in/out makes the chart blink. | REPORTED; investigating (visible-range marks refresh -> full read -> tombstones/redelivery; history page walk on zoom-out; cover/remount paths) |
| CR-42 | On older history (fix fe#10733: server clamps marks windows to 2,000 buckets; FE now splits wide asks) | SUPPORTED/CODE, pre-existing |
| CR-42-old | On older history ("old chart" in a terminal: scrolled back, or an old token) bubbles are missing or misplaced. | REPORTED; investigating (bucket_secs ladder vs resolution, served_from/served_to clamps, 2000-row cap, trades_marks retention/relayout, coverage memory across pages) |
