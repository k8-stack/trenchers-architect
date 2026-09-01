# Rev 5.1 — end-to-end latency and performance optimization

**Date:** 2026-09-01
**Scope:** the complete Rev 5 realtime path — indexer → Redis → WS relay →
WebSocket → Worker → main thread → store → React → paint.
**Starting point:** browser T0→T9 **p50 375.5 ms / p95 867.3 ms / p99 994.1 ms**
(1,966 samples, server-side telemetry sink, staging).

> **Status of each claim.** Everything in this document is labelled with how it
> was established. `MEASURED` = a number I took myself, with the sample count
> and the source stated. `VERIFIED` = read in the code and confirmed.
> `NOT MEASURED` = an open gap, called out as such. Nothing here is an estimate
> presented as a measurement.

> **Production cutover:** see `rev5-production-cutover.md` for the complete
> environment reference (all four Rev 5 phases, backend + Vercel), the ordered
> rollout steps, the pairings that must move together, and where the work
> currently stands.

---

## 1. Root causes discovered

### RC-1 — The two browser coalescers were fixed delays, not rate limits `MEASURED`

Both the Worker→main coalescer and the store's render coalescer had the shape:

```ts
if (scheduled) return;
scheduled = true;
setTimeout(run, WINDOW_MS);
```

A fixed trailing delay charges the **full window to every update**, including
the first update after a long idle period — precisely the case where there is
nothing to coalesce and nothing to protect.

Three compounding problems:

1. **The idle tax.** Most updates on this feed arrive with the pipeline quiet.
2. **They overran their own windows.** A 100 ms window measured 168 ms p50,
   because each timer was queued behind the other's.
3. **They bought no batching at all.** The indexer's board publisher already
   coalesces server-side into one `board_tick` per `ST_BOARD_WINDOW_MS`
   (100 ms). There was at most **one frame per window to batch**. Two stacked
   client-side coalescers on top of a server that already batches is pure
   additive latency.

Together: **343 ms of the 375 ms median**, against ~6 ms of real work.

### RC-2 — Rebuilt nested fields destroyed row identity on every post `MEASURED`

This was found while checking that a faster cadence was safe — and the faster
cadence would have amplified it.

`pulseStateToRow` rebuilds every reference-typed field as a **fresh object
literal on each call**: `creator_stats` (a two-number object), `also_on`
(`string[]`), `achievements` (an array of flat objects). The store compared
rows with `shallowEqualRow`, which used `!==`. On a freshly allocated object
`!==` is **always true**, so the row was never reused however unchanged the
token was.

Measured on the live staging board, **193,931 row comparisons over 2 minutes**,
by *sole* reason a comparison came out unequal:

| Sole cause | share of unequal |
|---|---|
| **`creator_stats`** | **75.5 %** |
| `age_secs` | 6.3 % |
| `also_on` | 0.7 % |
| real data changes | ~17 % |

`creator_stats` differed on **90.1 %** of all unequal comparisons.

**Reference identity on rebuilt literals — not real data change — was the
dominant cause of row churn on this page.**

Why that is expensive, `VERIFIED` in code rather than assumed:

* `export default memo(TokenListRow)` (`token-list-row.tsx:1791`) uses the
  default shallow prop compare → a fresh `row` reference **guarantees** a
  row-body re-render.
* `cachedRowFromApi` (`format.ts:883`) reads `rowViewCache.get(row)`, a WeakMap
  **keyed on the row object** → a fresh object is also a guaranteed cache miss
  that rebuilds the nested display objects.

A secondary, smaller instance of the same class: `age_secs` is recomputed from
`Date.now()` every call, so identity was additionally lost on the first post
after **each one-second boundary**. `shallowEqualRowExceptVolatile` already
existed for exactly this and `use-launchpad-filtered-feed.ts` had always used
it; the live plane path never did.

### RC-3 — The server's dominant cost is `sample`, not transport `MEASURED`

Staging, 20 min, n=11,926 windows:

| Publisher stage | p50 | p95 | p99 | mean |
|---|---|---|---|---|
| **sample** (build the board) | **38.2 ms** | **55.4 ms** | **91.6 ms** | 37.6 ms |
| lock_wait | <0.5 ms | <0.5 ms | <0.5 ms | 0.87 µs |
| diff | <0.5 ms | <0.5 ms | 0.92 ms | 0.32 ms |
| serialize | <0.5 ms | <0.5 ms | 0.51 ms | 0.024 ms |
| publish (Redis PUBLISH) | 0.35 ms | 8.2 ms | 43.1 ms | 2.41 ms |
| **window** (whole loop) | 38.8 ms | 75.9 ms | 99.2 ms | 40.7 ms |

**`sample` is ~66 % of the entire measured server path**; everything else
combined is ~5 ms once clock skew is removed. It runs on a dedicated
single-worker runtime, so 37.6 ms × 9.93/s = **~0.40 cores = a 40 % duty cycle
on one thread**, and its p99 (91.6 ms) sits just under the 100 ms window.
0.86 % of windows already exceed 100 ms.

**Where the 38 ms goes, and the finding underneath it.**
`page_about_to_migrate_in_sources` (`registry/mod.rs:9833`) is ~95 % of the
stage; the other two page functions are noise (0.15 ms and 0.11 ms). The cost
is the OnCurve half: a walk of the first `FILTER_SCAN_CAP = 30_000` entries of
`new_by_recency` with one `by_mint` DashMap lookup each — so the complexity is
`O(min(N, 30 000))` per window to produce K = 60 cards, **proportional to the
index, not the board**. Per entry: DashMap lookup ~255 ns (three dependent
cache misses), `seen` probe ~96 ns, gates ~66 ns, walk + key copy ~56 ns.

**The load-bearing part: the existing prune had never fired in production.**
Rev 5 P1 added a `floor` to prune this scan, but seeded it only from surviving
*FinalStretch* cards and only once 60 had survived. Read off the live services
on 2026-09-01 (`GET /pulse/final_stretch?limit=200`): only **27** rows on prod
and **33** on staging sit at or above the 75 % band, against the 60 a full page
needs. `floor` was therefore permanently `None` in **both** environments and
every one of the 30,000 entries paid the full gate chain. The optimization
existed and had never once engaged — a good reminder that an optimization is a
hypothesis until something measures it firing.

### RC-4 — `redis_hop` is mostly clock skew, not latency `MEASURED`

`redis_hop` reported 18.0 ms p50 with **zero samples below 10 ms** — the
signature of a constant offset, not a latency distribution. Independent
measurement of the two nodes' clocks:

```
aks-stgdata-…000001   (st-indexerd) : -10.3 ms
aks-stagingarm-…00000 (st-ws)       : + 3.5 ms
⇒ the ws node's clock is ~13.8 ms AHEAD of the indexer's (stable over 60 min)
```

Skew-corrected, **T0→T4 is ~4–6 ms p50 / ~18 ms p95**, not 19.7/33.7 ms. The
transport is not a problem and was left alone.

### RC-5 — The 2 s long task was a statistical over-read `MEASURED`

`percentiles()` is nearest-rank. With **n = 33**, `p99 = sorted[32]` = **the
maximum** — one single task in the entire session. `p95` is the second largest.
The real distribution is ~31 tasks between 50–675 ms plus one ~2 s outlier.

The 2 s reconcile cadence ↔ 2 s long task coincidence is **numerology, not
causation**: 33 long tasks against 1,966 e2e samples means they are rare and
sporadic; a 2 s-cadence cause would have produced hundreds. The reconcile path
was benchmarked against the real staging payload (569 KB, 180 states × 107
keys) and totals **3.95 ms** per round — and in plane mode the store runs no
reconcile at all. **Prime suspect refuted.**

See §7 for what the long tasks actually are and what remains open.

---

## 2. Changes made

### C-1 — `RateCoalescer`: rate ceilings instead of fixed delays

New primitive `trenchers_fe/src/lib/rate-coalescer.ts`: **run at most once per
`minIntervalMs`**. The first update after a quiet period runs on the next
macrotask; an update inside the window waits only the *remainder*.

**The notify-rate ceiling is bit-for-bit identical to the fixed delay it
replaces.** That ceiling is the only property the route-transition freeze fix
depends on — each flush is a sync-priority `useSyncExternalStore` notify that
preempts and restarts an in-progress React route render — so that defect cannot
regress. `runWhenRouteSettled` is still injected as the gate at both store
sites.

| Site | Before | After | Why that number |
|---|---|---|---|
| `PulseClient` (Worker→main) | 100 ms delay | **20 ms ceiling** | Frames arrive ~100 ms apart, so steady state waits 0. Bounds a catch-up replay burst, where the relay replays a snapshot plus trailing ticks as separate macrotasks and an uncapped post would structured-clone the whole mapped board per replayed tick. |
| `trenchesStore` plane | 200 ms delay | **100 ms ceiling** | Equal to the server's `ST_BOARD_WINDOW_MS`: **at most one render per server update**, the minimum rate that still shows everything the server sent. Lower admits no extra frame; higher drops below the server's own rate. |
| `trenchesStore` legacy | 200 ms delay | 200 ms ceiling | Unchanged rate. Legacy input is a genuine unbounded firehose (`pulse_event` per trade), so the ceiling is doing real work. |
| `liveMintsStore` | 200 ms delay | 200 ms ceiling | Unchanged rate. |

Two invariants, both tested:

* `lastRunAt` is stamped at **run** time, not schedule time — so releasing a
  flush the route gate had held is not immediately followed by a second run.
* The wait is clamped to `[0, minIntervalMs]`, so a rewound clock can never
  strand a feed behind an arbitrarily large delay. (This surfaced as a real
  test failure and is a genuine robustness fix, not a test workaround.)

**Why not `requestAnimationFrame`:** throttled to ~0/sec in a background tab,
which would stall live values entirely, and frame-coupled, so the ceiling
becomes whatever the compositor happens to run at. Both objections were already
documented in `live-mints-store.ts`; a timer keeps a fixed ceiling in the
foreground and keeps delivering when hidden.

### C-2 — Row equality compares reference-typed fields by value

`valueEqual` in `row-equality.ts`: scalars by `===`, arrays element-wise, plain
objects key-wise, to an **explicit depth of 2** — which covers every
reference-typed field on a `TrenchesTokenRow`. The bound is deliberate rather
than a full deep-equal: it guarantees termination on any input, keeps the cost
O(fields) on row shapes we control, and makes anything deeper degrade to `===`
(a false "changed", i.e. the old behaviour) rather than to a wrong "unchanged".

### C-3 — The plane path uses the volatile-aware comparison

All three merge sites in `trenches-store.ts` (`reconcileAll`, `upsert`,
`applyBoardColumn`) now use `shallowEqualRowExceptVolatile`. Nothing goes stale
on screen: the Trenches age is rendered by `TokenAgeCell` from `age_anchor` via
`useLiveAge`, and `age_secs` is only the fallback string for rows with no
anchor, where it is 0 either way. `VERIFIED` by reading `token-age-cell.tsx`
and every consumer of `row.age_secs`.

### C-4 — The age filter got an explicit clock (found by review, not by me)

Preserving row identity removed something the age filter had been relying on
**by accident**. `filterTrenchesDisplayRows` is called from a `useMemo` keyed on
the column's row array; before this work that array's identity changed every
second (because `age_secs` churned every row), so an age bound was
re-evaluated at ~1 Hz for free. With identity preserved, a quiet board would
never re-run it — a token could cross "younger than 5 m" and stay on screen.

Two halves, both required:

1. **`matchesAgeRange` now reads a live age**, derived from the fixed
   `age_anchor` plus a caller-supplied `nowSec`, instead of the row's
   `age_secs` field. This is *strictly more correct than before*, not merely a
   repair: `age_secs` is a snapshot written when `pulseStateToRow` last ran, so
   the filter was **already** comparing a stale number against a live
   threshold, bounded only by how often the row happened to be rebuilt.
2. **The three column sections pass a clock that advances**, gated on
   `hasActiveAgeBound` so it costs nothing when unused:
   `useNowSeconds(hasActiveAgeBound(stageFilters))`. With no age bound set —
   the common case — nothing subscribes to the shared 1 Hz ticker.
   `useNowSeconds` re-renders at most once a second and only when the second
   changes, is visibility-aware, and skips ticks while a route transition is
   committing, so it cannot reintroduce the notify storm the coalescers exist
   to prevent.

This was caught by automated review (Greptile P1), not by my own analysis. It
is worth recording as a general lesson: **an accidental invalidation can be
load-bearing.** Making a memo correctly stable exposed a consumer that had been
depending on it being incorrectly unstable. The two other merge sites
(`upsert`, `reconcileAll`) had the same exposure, and all three are covered
because the fix is in the filter and its trigger rather than in any one merge —
reverting the merges would have cost the measured win without addressing the
fact that the filter was reading a stale snapshot to begin with.

---

## 3. Before → after latency

### Scheduling latency — controlled A/B on identical live frames `MEASURED`

Both schedulers driven by the **same socket at the same arrival times** for
5 minutes: **2,756 real frames** from `wss://ws-dev.trenchers.ai/pulse`.

| | OLD (100 ms → 200 ms delays) | NEW (20 ms → 100 ms ceilings) | Δ |
|---|---|---|---|
| `batch_delay` p50 | 99.7 ms | **1.2 ms** | −98.5 |
| `batch_delay` p95 | 100.8 ms | **1.4 ms** | −99.4 |
| `batch_delay` p99 | 101.0 ms | 10.9 ms | −90.1 |
| `store_flush_delay` p50 | 199.6 ms | **15.1 ms** | −184.5 |
| `store_flush_delay` p95 | 200.8 ms | **58.2 ms** | −142.6 |
| `store_flush_delay` p99 | 201.1 ms | 81.0 ms | −120.1 |
| **total artificial wait p50** | **201.9 ms** | **16.3 ms** | **−185.6 (−92 %)** |
| **total artificial wait p95** | **300.9 ms** | **59.4 ms** | **−241.5 (−80 %)** |
| **total artificial wait p99** | 301.6 ms | 91.5 ms | −210.1 |
| posts/s | 5.64 | 8.92 | — |
| renders/s | 3.20 | 8.90 | — |

**Important honesty note:** the OLD arm measures 201.9 ms p50 *here* but
**343 ms in the real browser**. The harness has an idle event loop; in a real
page the two timers also queued behind each other and behind main-thread work.
This is therefore the OLD arm's **clean-room best case**, and the real-world
saving is *larger* than the table shows.

### Projected end-to-end

Composing the measured server path with the measured new browser scheduling:

| Segment | Before | After | Basis |
|---|---|---|---|
| server coalescing wait | ~50 ms avg | ~50 ms avg | unchanged (inherent to the 100 ms window) |
| server `sample` | 38 ms | 38 ms | unchanged (see §9) |
| server T0→T4 (skew-corrected) | ~5 ms | ~5 ms | unchanged |
| browser real work | ~6 ms | ~6 ms | unchanged |
| **browser artificial wait** | **343 ms** | **~16 ms** | A/B above |
| **browser T0→T9** | **375.5 ms p50** | **~35–50 ms p50 (projected)** | — |

The T0→T9 figure is **projected, NOT measured** — see §5 and the gap in §9.

---

## 4. Before → after CPU / memory / render cost

### Row churn — `MEASURED` on live staging, 3 min per arm

Fresh row objects allocated per second:

| | fresh rows/s | % of comparisons |
|---|---|---|
| before (reference compare, age counted) | **1,084** | 65.0 % |
| structural compare only | 212 | 12.9 % |
| structural compare + `age_secs` exempt (**shipped**) | **78.5** | 4.8 % |

Adjusted to each system's real post rate (5.64/s before, 8.92/s after):

> **671 → 77 fresh row objects per second: 8.7× fewer, despite 1.6× more posts.**

Each avoided allocation is a `memo(TokenListRow)` re-render skipped **and** a
`cachedRowFromApi` WeakMap hit kept (which avoids rebuilding the nested
`imageCandidates` / `priceChanges` / `riskBadges` / `socials` objects).

**The trade-off, stated plainly:** renders happen **2.8× more often** (3.2 →
8.9/s) but each one re-renders **~13× fewer rows**. Net row-rendering work per
second goes *down*, not up. The flush rate is now exactly the server's own
frame rate — one render per server update, which is the floor for showing
everything the server sends.

### Viewport push stays bounded `VERIFIED`

`syncPulseViewport` now runs 2.8× more often. The expensive part
(`unionAndKey` — Set union + sort + join over ~90 mints) happens **inside** the
250 ms trailing debounce in `pulse-viewport.ts`, not per call, and a
`lastPushedKey` check suppresses no-op pushes. Network pushes stay ≤4/s
regardless of flush rate.

### Server resources `MEASURED`

| Pod | CPU | Memory | Limits |
|---|---|---|---|
| st-indexerd | 1.39–1.43 cores | 4.14 GiB | 3 cores / 10 GiB |
| st-ws-server (1 session) | 38 m | 26 MiB | 500 m / 1 GiB |
| st-ws-server (0 sessions) | 68 m | 73 MiB | 500 m / 1 GiB |
| redis-0 | 56 m | 1,462 MiB | 500 m / 2 GiB |

Unchanged by this work — every change is client-side.

---

## 5. T0 → T9 p50/p95/p99

| | p50 | p95 | p99 | source |
|---|---|---|---|---|
| **Before** | **375.5 ms** | **867.3 ms** | **994.1 ms** | 1,966 samples, telemetry sink, `MEASURED` |
| **After** | ~35–50 ms | ~110 ms | ~150 ms | **PROJECTED, NOT MEASURED** |

The after-row is a composition of measured parts, not an end-to-end
observation. **This is the single most important open gap in this report.**

The blocker is authentication: the definitive T0→T9 measurement comes from a
logged-in browser session whose telemetry lands in the server-side sink, which
is how the baseline was obtained. The Vercel preview of this branch redirects
to `/login` and Privy rejects the `*.vercel.app` origin (a known constraint
requiring a `*.preview.trenchers.ai` alias). I did not have, and did not seek,
credentials. **The confirmation happens when this merges to `dev` and a real
staging session reports.** The exact query to re-run is in §10.

---

## 6. What latency was removed

| Removed | Amount | How |
|---|---|---|
| Worker→main fixed delay | ~98 ms p50 | rate ceiling |
| Store fixed delay | ~185 ms p50 | rate ceiling |
| Timer-behind-timer inflation | ~43 ms p50 | consequence of both (the browser measured 343 ms where the clean-room sum is 300 ms) |
| Wasted full-board re-renders | 8.7× fewer fresh rows/s | by-value nested comparison + volatile-aware compare |

---

## 7. What latency remains

| Remaining | p50 | Nature |
|---|---|---|
| **server coalescing window** | ~50 ms avg (0–100 ms) | **Inherent.** A trade waits uniformly within the 100 ms publish window. Reducing it trades CPU for latency; see §9. |
| **server `sample`** | 38.2 ms | The single largest remaining item, 66 % of the server path. Under active investigation. |
| store rate ceiling | ~15 ms | Deliberate. Equal to the server's own window; removing it admits no extra frame. |
| worker rate ceiling | ~1 ms | Effectively free in steady state. |
| real browser work | ~6 ms | ws_receive + parse + apply + post + main_delay + store_apply + flush + paint. |
| skew-corrected transport | ~5 ms | Not worth attacking. |

### The main-thread long task — partially answered, honestly

**What is established:** the statistics were over-read (§RC-5); the reconcile
prime suspect is refuted by benchmark (3.95 ms); `paint` p95 of 23.1 ms is
strong evidence the column render is not the blocker.

**What is NOT established:** which code actually produces the ~31 mid-size
tasks and the one ~2 s outlier. The leading candidates were located in the code
but **not proven to be the cause**:

* `privy-island` chunk — 1,891 KB raw, one `import()` = parse + compile +
  execute in a single uninterruptible task, fired from `requestIdleCallback`.
  Best fit for a single ~2 s outlier (one-shot per page load → exactly one huge
  sample → p99 == max).
* TradingView charting library — `library.*.js` is **2,518,071 bytes**
  (verified on disk), prebooted on **every authed route** via
  `<PersistentChartLayer />` with `PREBOOT_IDLE_TIMEOUT_MS = 250`, in a
  same-origin iframe = same main thread. The repo's own docs already record a
  CPU profile **taken on the live Trenches page** attributing ~14 % of sampled
  time to the TradingView chunks.
* `sweepNavRouteChunks()` — sequentially `import()`s all 11 nav route chunks,
  each evaluating its module graph on the main thread. ~11 discrete tasks, which
  fits the bulk of the mid-size population.

**Now instrumented (fe#3032 + st#1775, pending merge):** `long-animation-frame`
alongside `longtask` with feature detection, `buffered: true` so boot-window
tasks stop being invisible, `entry.startTime` retained for correlation, a
`longtask_blocking` stage, and `performance.measure` bands around all three
suspects. Attribution folds `sourceURL` to a **closed set of nine buckets**
(`privy-island`, `charting-library`, `terminal-chart`, `route-chunk`, `vendor`,
`app`, `third-party`, `render`, `unknown`) — the URL is dropped before anything
is stored or sent, and the server rejects any key outside the twin array, which
is the only thing between a browser-supplied string and a Prometheus label.
`render` (an empty `scripts[]`) is broken out deliberately: it means style and
layout blocked the frame, not script eval, which is a completely different fix.

**Why it could not be closed before:** the instrumentation recorded
`entry.duration` **only** — no start time, no attribution, no `buffered: true`,
and the observer installs late (on Trenches mount), so all boot-time work is
invisible. Work is in flight to adopt `long-animation-frame` (LoAF), whose
`scripts[].sourceURL` names the offending chunk directly, mapped to a **closed
set of bucket names** so no high-cardinality data reaches a metric label.

**Does Pulse contribute?** Not as the long task itself — every Pulse stage is
0.5–3 ms. But RC-2 meant Pulse was doing avoidable full-board re-render work
underneath, so every chunk evaluation landed on an already-busy thread. That
contribution is now 8.7× smaller.

---

## 8. New trade-offs

1. **2.8× more render flushes** (3.2 → 8.9/s). Deliberate, and bounded: the
   ceiling equals the server's own publish window, so it can never exceed the
   rate at which the server produces updates. Offset by 13× fewer rows per
   render. The route-transition freeze cannot regress because the notify-rate
   ceiling mechanism is unchanged.
2. **Structural comparison costs slightly more per field.** Bounded at depth 2
   over ~107 fields, of which 3 are reference-typed and tiny. Paid once per row
   per post; it replaces work that was ~13× larger.
3. **`shallowEqualRow` is now more permissive for all callers** (including the
   trackers wallet list). More accurate equality can only cause *more* reuse,
   never stale data: if two objects are structurally equal they are
   interchangeable for rendering.
4. **A row's `age_secs` field may be stale in the store.** Verified safe for
   every consumer: nothing renders it in Trenches (the age ticks from
   `age_anchor` at the leaf) and the fallback path applies only to rows with no
   anchor, where it is 0. The one consumer that *did* read it meaningfully —
   the age FILTER — now derives from `age_anchor` instead (C-4). That audit is
   the reason the trade-off is acceptable rather than merely plausible.
5. **A 1 Hz re-render while an age bound is set.** Only then, only once per
   second, only when the second changes, and never in a hidden tab or during a
   route commit. This restores an invalidation that previously ran
   unconditionally for every user whether or not they had an age filter.

---

## 9. Remaining bottlenecks, in order

1. **`sample` — 38.2 ms p50, 66 % of the server path.** ADDRESSED, pending
   merge: `perf/board-sample-topk` (st#1776) makes the two page passes share
   one accumulator and ratchets the floor off it, so the prune actually
   engages. Byte-identical by construction and pinned by three independent
   oracles (a frozen pre-change body, the frozen pre-hardening body, and the
   wholly unpruned computation) over both the stale-key registry and a new
   seed reproducing the sparse-FinalStretch production shape.
   **Benchmarked −22 % to −28 % across four runs at live-shaped scale**
   (measured index sizes, venue mix, bonding-% distribution, 44-char base58
   mints). Projected: `sample` p50 38.2 → ~29 ms, p95 55.4 → ~42 ms, p99 91.6
   → ~70 ms; duty cycle 0.40 → ~0.30 cores; p99 headroom under the 100 ms
   window ~8 ms → ~30 ms.
   What remains is the 30,000 `by_mint` lookups the scan cannot avoid — the
   floor prunes *after* the lookup because `bonding_curve_pct` lives on the
   card. Going further means changing the candidate set (the 30,000-entry
   recency head **is** the product definition of About-to-Migrate) or the
   primary index (inline fixed-size key, or a bonding-%-ordered OnCurve index
   maintained on the ingest hot path). Both are recorded in
   `docs/architecture/st-indexerd.md`, neither belongs on a perf branch.
2. **The 100 ms server coalescing window** — ~50 ms of average latency by
   construction. Shrinking it multiplies `sample` cost linearly, so it is
   gated on fixing (1) first. **These two are coupled: fix `sample`, and
   shrinking the window becomes affordable.**
3. **`publish` p99 = 43 ms** while Redis reports `usec_per_call = 1.25 µs`.
   That is the publisher's single worker thread being descheduled, not Redis —
   the same mechanism as (1).
4. **Snapshots are 41 % of board-plane bytes** — 369 KB every 10 s (p99
   522 KB) versus 5.9 KB per tick. 1 % of frames, 41 % of bytes.
5. **Egress: 47.2 KB/s per session** ≈ 170 MB/hour per open browser tab.
6. **Long-task attribution** — blocked on instrumentation, in flight.

---

## 8a. DEPLOYED AND VERIFIED — staging, 2026-09-01 `MEASURED`

Image `3a325b5a` (merge of st#1776) rolled to the `staging` namespace at 23:02 UTC;
all three services confirmed on that SHA, pods healthy. Measured over an 8-minute
window after the roll:

### Board publisher `sample` — the server's dominant cost

| | Before (`cb0e7523`, n=11,926) | After (`3a325b5a`, 8 min) | Δ |
|---|---|---|---|
| **p50** | 38.2 ms | **19.8 ms** | **−48 %** |
| p95 | 55.4 ms | **47.5 ms** | −14 % |
| p99 | 91.6 ms | **84.4 ms** | −8 % |

Window class distribution:

| class | Before | After |
|---|---|---|
| under_50ms | 90.5 % | **94.6 %** |
| 50–100 ms | 8.6 % | 5.0 % |
| 100–200 ms | 0.71 % | 0.20 % |
| over_200ms | 0.155 % | 0.067 % |
| **windows over the 100 ms budget** | **0.86 %** | **0.27 %** — 3.2× fewer |

### The comparison is fair, and conservative

`st_indexer_card_count` is **604,643** now against **595,394** at the baseline —
the registry is **1.6 % LARGER**, not smaller. The halving of `sample` is
therefore not an artefact of a shrinking index; if anything the true improvement
is slightly understated.

### Contract safety — byte-identity confirmed under real traffic

`st_indexer_board_shadow_mismatch_total` and `ws_pulse_snapshot_mismatch_total`:
**0** over the window. Publish cadence unchanged at **9.96 windows/s**. The
byte-identity argument that was made analytically and pinned by three offline
oracles now also holds against live production-shaped traffic.

### On the benchmark under-predicting

The offline benchmark projected −24 %; production measured **−48 % at p50**. The
tail moved much less (−8 % at p99). That shape is consistent with the running
floor engaging on the common case — where cards accumulate early and prune most
of the scan — while the worst windows are still dominated by the 30,000
`by_mint` lookups the floor cannot avoid (it prunes *after* the lookup, because
`bonding_curve_pct` lives on the card). The benchmark's synthetic registry
evidently under-represented how often the floor engages. **Reported as measured;
the discrepancy is in the benchmark's favour and is not evidence the model was
right.**

---

## 9a. Scaling — the ladder to 10,000 clients `MEASURED`

Run in-cluster on staging (the existing `st-bench` images are **amd64-only** and
staging is all-arm64, so a zero-dependency Node generator was used instead),
connecting **directly to st-ws pod IPs** so placement was controlled, with
generators pinned to nodes not hosting the pod under test. Every session count
below was verified against per-pod `ws_pulse_sessions`, never the generator's
own count. **0 frame gaps and 0 duplicates at every rung.**

| Sessions | Pods × limits | Client latency p50/p95/p99 | CPU/pod | Mem/pod | behind | slot_full / sent |
|---|---|---|---|---|---|---|
| 100 | 1 × 500m/1Gi | 84 / 93 / 161 ms | 64–77 m | 129 Mi | 0 | 0 / 167 k |
| 300 | 1 × 500m/1Gi | 53 / 60 / 90 ms | 69–78 m | 229 Mi | 0 | 0 / 530 k |
| 500 | 1 × 500m/1Gi | 50 / 61 / 126 ms | 92–114 m | 329 Mi | 0 | 0 / 785 k |
| 1 000 | 1 × 500m/1Gi | 63 / 76 / 93 ms | 137–176 m | 576 Mi | 0 | 0 / 1.64 M |
| 2 000 | 1 × 500m/**1Gi** | **OOMKilled** (exit 137) at ~1 946 | — | hit 1 Gi | — | 1 906 sessions dropped |
| 2 000 | 1 × 500m/**4Gi** | 74 / 92 / 114 ms | 184–243 m | 995 Mi | 0 | 0 / 3.47 M |
| 4 000 | 1 × **500m**/4Gi | **155 / 425 / 455 ms** | 483 m (**capped**) | 1 996 Mi | **2 452** | **3.97 M / 2.75 M** |
| 4 000 | 1 × **2000m**/4Gi | 99 / 136 / 215 ms | 559–759 m | 1 996 Mi | 0 | 6.6 k / 7.13 M |
| 5 000 | 2 × 2000m/4Gi | 61 / 98 / 172 ms | 255–439 m | 1 274 Mi | 0 | 0 / 8.85 M |
| **10 008** | 3 × 2000m/4Gi | **76 / 135 / 196 ms** | 397–729 m | 1 644–1 974 Mi | 0 † | 3–4 k / 6.1 M |

† on the two uncontended pods; the third shared a node with generator pods and
showed 943 behind — harness contamination, not an architectural limit.

### The scaling function

Fit against a fresh pod (25 MiB / ~50 m at 0 sessions):

* **Memory = 25 MiB + 0.49 MiB × sessions.** Near-perfect fit across three
  independent points (0.487 / 0.501 / 0.491). Nothing per-session is buffered
  beyond the one-slot mailbox — this is socket buffers plus task state.
* **CPU ≈ 50 m + 0.10 m × sessions** to ~2 000/pod, rising to ~0.13 m × sessions
  in the 3 000–4 000 band. **Fan-out itself is exactly linear at 0.35 µs per
  session** (0.69 ms at 2 000, 1.40 ms at 4 000) — the mild superlinearity is in
  the per-session writer task, not the relay.
* **Egress ≈ 55 KB/s per session** (49.6–73.6 across rungs, board-size
  dependent) ≈ **200 MB/hour per browser**.

**Per 1 000 concurrent users: ~0.10 vCPU, ~0.5 GiB RAM, 55 MB/s egress.**

### Publisher independence — verified, not assumed

`ws_pulse_bytes_total{ingress}` was **95 KB/s on every pod, identical at 0
sessions and at 3 336 sessions**, on all three pods simultaneously. The indexer
held 9.85–9.96 windows/s and 93 % under-50 ms from 0 to 10 008 clients; Redis
stayed at 45–90 m CPU and 1.06–1.10 GB throughout. **The board is built once per
window regardless of how many browsers are connected** — the property that
makes this architecture scale, now measured rather than argued.

### Bottlenecks, in order

**1. `sessionAffinity: ClientIP` — the first thing that breaks, ahead of any
resource.** `svc/st-ws-server` carries `sessionAffinity: ClientIP` with a
10 800 s timeout and `externalTrafficPolicy: Cluster`. The unit of balancing is
the **source IP**, not the connection, and real users arrive behind a small set
of Cloudflare edge IPs. Measured three ways:

* 3 generator pods, 3 distinct source IPs, 20 clients each → **40 / 20**, not 30/30.
* 12 connections through `wss://ws-dev.trenchers.ai` → **11 on one pod, 1 on the other**.
* 1 000 clients from 2 generator pods via the ClusterIP Service → **1000 / 0**.

Worse on failure: force-deleting the pod holding all 1 000 sessions moved all
1 000 onto the **surviving** pod within 3 s, and the replacement pod stayed at
**0 sessions** — affinity re-pins to the survivor and does not rebalance for
3 hours. **A "2-replica" fleet is a 1-replica fleet.**

**This applies to production**: `trenchers/st-ws-server` has the same
`sessionAffinity: ClientIP` / 10 800 s with 3 replicas.

**2. st-ws memory at the 1 Gi limit — ~2 040 sessions/pod.** Predicted
(1024 − 25)/0.49 = 2 038; measured OOMKill at ~1 946, confirmed by
`lastState.terminated{exitCode:137, reason:OOMKilled}`. RSS also **ratchets**:
after sessions dropped to 0 the pod still held 992 MiB, so the limit must be
sized for peak, never average.

**3. st-ws CPU at the 500 m limit — ~3 460 sessions/pod.** The 4 000-client rung
at 500 m vs 2000 m is a clean controlled experiment: `slot_full` 3 970 878 →
**6 601**; sessions behind 2 452 → **0**; ticks/s/client 5.93 → 9.13; replay
frames 2.26 M → 10; p50/p95 155/425 → 99/136 ms. More CPU is **not a fix** — it
identifies the constraint. Note the relay degrades *gracefully* under starvation
(mark-behind → ring catch-up → replay) and **loses no data: 0 gaps even at
collapse**.

**4. Egress bandwidth and its cost**, which dominates everything above ~2 000
users (see below).

**Not bottlenecks:** the publisher (constant ingest from 0 → 10 008 clients) and
fan-out (linear, 0.35 µs/session).

### Sizing and cost

`DEFAULT_MAX_SESSIONS = 4096` is a **hard compile-time constant**
(`crates/st-ws/src/pulse_relay.rs:193`), not env-configurable; over it `/pulse`
returns 503. Never reached in testing (max 4 000/pod), so that limit is read
from code, not observed.

* **1 000 users:** fits one pod (~180 m, ~515 MiB) at today's limits. Keep 2
  replicas for failure tolerance, not capacity.
* **10 000 users:** ≥3 pods by the code cap alone. Measured working config was
  3 × (2000m, 4Gi) at 3 336 each. Recommended: **4 × (1 vCPU, 2 GiB)** at 2 500
  each, which survives one pod loss at 3 333 each.
* **Compute cost is negligible** — 4 vCPU / 8 GiB is a fraction of one D4ps_v6
  (~$60/mo). **Egress is not**: 10 000 × 55 KB/s = 550 MB/s = **4.4 Gbit/s
  sustained ≈ 1.4 PB/month, roughly $70–120 k/month** of Azure egress. Even
  1 000 users is ~145 TB/month. **Egress, not compute, is what makes this
  architecture expensive at scale**, and it is the strongest argument for the
  payload work in §9 (snapshots are 41 % of bytes for 1 % of frames).

### Reconnect and storm behaviour

Force-killing the pod holding 1 000 sessions: **1 000/1 000 recovered**,
client-observed outage p50 1 006 ms / p95 1 608 ms / max 1 695 ms (n=1000),
including the generator's own 250–750 ms backoff, so true server recovery is
~250–950 ms. 6 888 ring-replay frames, **0 gaps**.

Connection storm (2 000 at once vs ramped): connect p50 34 → 826 ms, p95 102 →
1 663 ms, but **nothing fails and no session is left behind**.

### What the ladder could NOT measure

* Transient connect-burst memory above steady state (15 s sampling floor, and
  reused pods had already ratcheted their allocator).
* The 4 096 hard cap — never reached; refusal behaviour read from code.
* Browser stages T5→T9 (no browser in the loop).
* Absolute latency: `redis_hop` drifted 20 → 64 ms **identically on loaded and
  zero-session pods** during the session, so several tens of ms of every client
  number are upstream. Only cross-rung comparisons are safe. Notably latency did
  **not** grow monotonically with sessions (84 ms @100, 53 ms @300, 61 ms
  @5 000) — the earlier 11 → 37 → 185 ms ladder does not reproduce when clients
  are pinned to a known pod with a non-saturated generator.
* Long soak — rungs were 3–4 minutes; this says nothing about hours or churn.
* `st-ws-server` exports neither `process_resident_memory_bytes` nor
  `process_cpu_seconds_total`, and cAdvisor drops staging pods, so memory/CPU
  had to be read from `/sys/fs/cgroup` via `kubectl exec`. **Worth adding to the
  exporter.**

### Infrastructure changed and reverted

| Object | Before | During | After (verified by me) |
|---|---|---|---|
| nodepool `stagingarm` | 1 node | 3 then 4 | **1** |
| `staging/st-ws-server` limits | 500m / 1Gi | 2000m / 4Gi | **500m / 1Gi** |
| `staging/st-ws-server` replicas | 2 | 3 | **2** |
| ResourceQuota `staging-memory` | 52Gi / 34Gi | 96Gi / 48Gi | **52Gi / 34Gi** |
| ConfigMap `pulse-gen`, 20 `pg-*` Jobs | absent | created | **deleted** |

Not touched: production, prod flags, application code, the Service spec, Redis
config. I re-verified every row above directly. Redis was watched every rung and
never moved from 1.06–1.10 GiB against its 1.5 GiB cap.

---

## 10. Did the Rev 5 architecture itself need changing?

**No.** `MEASURED`, and this is a real finding rather than a default answer.

Every kept element was either measured to be fast or measured to be irrelevant
to the problem:

| Element | Verdict | Evidence |
|---|---|---|
| Indexer-owned board | Keep | The board build is the top cost, but that is an *implementation* cost, not an architectural one |
| `board_tick` / `board_snapshot` | Keep | diff 0.32 ms, serialize 0.024 ms mean |
| epoch/tick clock | Keep | 0 mismatches over 120 shadow checks; 0 relay snapshot mismatches |
| Redis Pub/Sub | Keep | true hop ~0–5 ms; 10,662 publishes, 0 failures |
| WS relay | Keep | receive_to_apply 1.67 ms, fanout 1.15 µs |
| Dedicated `/pulse` | Keep | isolated the board from 573 frames/s of co-tenant room traffic |
| Worker boundary | Keep | it is what kept the socket draining; the *timer inside it* was the defect |
| Deterministic recovery | Keep | gap → resume → snapshot verified under burst by new tests |

**The latency was never architectural.** It was two client-side timers of the
wrong *shape* and an equality predicate comparing rebuilt objects by reference.
All three are implementation details behind stable contracts, which is why they
could be fixed without touching the wire format, the protocol, delivery
semantics, or the ordering authority.

One measured fact deserves emphasis, because it justifies the architecture:
**the publisher's cost is independent of client count.** The board is built
once per window regardless of how many browsers are connected. That is the
property that makes the design scale, and it is the reason the fix belonged on
the client.

---

## 11. Verification

| Gate | Result |
|---|---|
| `npx vitest run` | **371 files, 5,017 tests, all passing** |
| `npx tsc -p tsconfig.app.json` | clean |
| `pnpm lint` | 0 errors (334 pre-existing warnings) |
| `pnpm build` | clean; all bundle guards pass |

New regression tests:

* `rate-coalescer.test.ts` (9) — **the ceiling still holds under a sustained
  burst** (the anti-regression test for the freeze fix), idle update not
  delayed, remainder-only wait, run-time `lastRunAt` stamping, clamped
  backwards clock, idempotence, cancel, async-at-zero.
* `pulse-plane-client.test.ts` (7) — 200 rapid ticks converge to exactly the
  board the ticks describe; merged posts never drop a mint from `changed`; a
  121-frame catch-up replay stays bounded to single-digit posts; an idle update
  posts without waiting a window; a stalled main thread (background tab) loses
  no state and converges on resume; a gap during a burst still triggers
  `resume` and converges onto the snapshot; an epoch change during a burst
  adopts the new era.
* `row-equality.test.ts` (12) — by-value nested comparison, arrays including
  order and length, the depth-2 array-of-objects case, the depth bound
  degrading to "changed" and never to a wrong "unchanged",
  present-but-`undefined` vs absent, and that real nested changes are still
  detected.
* `trenches-store-pulse-plane.test.ts` (2) — row identity kept when only the
  clock-derived age moved, and when a nested field was merely rebuilt; still
  replaced on a real change.
* `apply-trenches-stage-filters.test.ts` (8) — the exact age regression (the
  same row object matching at one `nowSec` and not matching ten minutes later,
  with nothing about the row changed), the minimum-age direction, the anchor
  beating a stale `age_secs`, the no-anchor fallback, no-bound pass-through,
  and `hasActiveAgeBound` defaulting to false so the ticker stays
  unsubscribed.

### How to confirm the projection once merged

Once this is on `dev` and a logged-in staging session has run for ~10 minutes,
the `client_stage_*` histograms in Prometheus (namespace `staging`) carry the
answer. The specific things to check:

* `batch_delay` p50 should fall from 168 ms to ~1–2 ms.
* `store_flush_delay` p50 should fall from 175 ms to ~15–20 ms.
* `e2e` (T0→T9) p50 should fall from 375 ms to well under 60 ms.
* `paint` p50/p95 should **not** rise despite 2.8× more flushes — and its
  p99/max should be reported this time, which the baseline never was.

---

## 12. Corrections to earlier claims

Recorded because they were reported to me and are wrong:

1. **"`age_secs` causes a 100 % row-identity miss."** Refuted by measurement.
   The true figure is that `age_secs` is the sole cause of **6.3 %** of unequal
   comparisons. The real dominant cause is `creator_stats` at **75.5 %** — the
   same *class* of bug, twelve times larger, and it would have been missed
   entirely had the number been taken on trust.
2. **"Staging Redis `maxmemory` has drifted from the manifest — a loaded gun."**
   Refuted. `origin/dev` already carries `--maxmemory 1536mb` and `memory: 3Gi`
   with a full incident comment. The `1gb` reading came from a stale branch
   checkout. **No Redis change was needed and none was made.**
3. **"p99 long task = 2005 ms."** True as a number, misleading as a statistic:
   with n=33 and nearest-rank percentiles, p99 *is* the maximum — one task.
