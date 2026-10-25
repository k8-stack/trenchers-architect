# TRE-7113 phase 3 · Room seeds stop re-reading the 1s rows every second (H5)

**Answer.** Room seeds are still the driver of the 1s SOL chart reads: 86 % of calls and 81 % of bytes of hash `12749628551328552072` on 10-24, 95 % / 89 % on 10-25 to 09:50Z (MEASURED). The cause is structural, not only `complete_to` lag: the 1m-and-coarser lanes folded from the NEXT minute, so the seed had to supply the rest of the room's first minute and was re-read every second until `complete_to` passed that minute. Fix (st#3960): an inexact seed is re-read every 5 s instead of every second (the exactness and confirm rules are unchanged). ESTIMATE: seed reads per room from a median ~31 to ~6-8, S2 0.39 → ~0.14 TB/day at 10-24 traffic. It does not depend on st#3708; st#3708 (lower `complete_to` lag) shortens a seed's life and cuts reads further.

- Branch `perf/tre-7113-p3-room-seeds` (clone `/home/anand/TrenchersAI/st-wt-i8-seeds`), draft PR st#3960 to `dev`.
- Code: `crates/st-indexer/src/terminal/{room_bars.rs, room_seed.rs, pool_rooms.rs, room_bars_tests.rs}`, docs `docs/architecture/terminal.md`, `st-indexerd.md`.

## 1. Measure (MEASURED, prod `system.query_log`, read-only, 2026-10-25 ~09:50Z)

No caller label exists: every call has `log_comment = 'shape=chart_1s lane=interactive'` (phase 0 adds labels). Seeds were told apart by window shape as in §13.2: a window read more than once whose `lo` is a minute boundary (`room_seed::plan`).

| Day | Kind | Windows | Calls | TB | Reads per window p50 / p90 / p99 | Window life p50 / p90 |
|---|---|---:|---:|---:|---|---|
| 10-24 | one-off (HTTP tails, reloads) | 25,091 | 26,664 | 0.075 | 1 / 1 / 2 | 0 s |
| 10-24 | **seed** | 5,105 | **159,369** | **0.314** | **29 / 57 / 82** | 35 / 70 s |
| 10-25 to 09:50Z | one-off | 11,121 | 12,236 | 0.031 | 1 / 1 / 3 | 0 s |
| 10-25 to 09:50Z | **seed** | 7,337 | **227,173** | **0.253** | **32 / 52 / 74** | 45 / 84 s |

Bytes per call do not follow the span (10-25, all S2 calls): span ≤ 60 s 1.15 MB (172,530 calls), 61-120 s 0.92 MB, ≤ 10 s 1.08 MB. A narrower re-read (only `[complete_to_seen, hi)`) would save almost nothing: the cost is granules per part (§13.6). **Only fewer reads help.** So the "keep the settled prefix, read only the tail" option was rejected.

`complete_to` lag (max over the one pod, 24 h to 09:50Z, 15 s steps): p10 8 s, p50 26 s, p90 42 s (MEASURED). The 3 s sample of 10-24 was not typical.

### Why ~31 reads (CODE, dev `b3eef62e2`)
- `lane_fold_from` rounded `fold_from` up to `min(res, 60)`: the 60 s and coarser lanes folded from `ceil60(created + 5)`, so seed `hi` was that minute boundary (5-65 s after creation).
- `SeedPlan::exact` needs `complete_to >= hi`; until then `poll_after` re-read every 1 s (to `hi + 120`, then 10 s).
- So a room read its seed `(hi - created) + lag` times: ~30 + 26 at today's median. Measured median 29-32 reads over 35-45 s.

### The 10-25 07:20-07:35Z burst (MEASURED)
- 125,558 seed-shaped calls in 15 minutes over 1,053-1,409 mints per 5 min, 60-120 s windows, ~20 reads per window. Prior hour: 10 K.
- `rt_interest_mints` jumped from 16 to 2,231 at 07:30 while `rt_room_viewers` stayed at 11. `rt_interest_mark_total{source="candles"}` went from ~7 to 1,167 and 1,220 per 5 min (07:25, 07:30), and `st_http_candles_total{unit="sol"}` 1,164 / 1,219: a client issued non-warm SOL `/candles` reads for ~2,400 mints in 10 minutes. Each marked interest, so each room seeded and polled ~20-30 times. Pod `st-indexerd` did not restart (its replacement started 07:54Z).
- `room_seed_reads{outcome}` at 07:30: ok 13,490/min, timeout 43/min, error 20/min.
- WHO sent those reads is UNKNOWN (no request label; settled by phase 0 `caller`/`warm` labels, or indexer access logs for 07:25-07:35Z). The fix caps the cost per such mark at ~4-8 seed reads instead of ~30, so the same burst would cost ~4-6x less.

## 2. Fix (CODE), as built

1. `room_seed::poll_after`: an inexact seed is re-read every `SEED_POLL_SECS = 5` (was 1 s); every 10 s from 2 minutes past `hi` (unchanged). Nothing else about when a seed is exact or when a bar is confirmed changes: bars from an inexact read stay PROVISIONAL, FINAL only from a read made after `complete_to >= hi`.
2. Greptile finding (local review): an exact seed that found a straddle bucket's prefix span EMPTY left `prefix = None`, and `through_prefix` withheld that bucket for good (a quiet token's first 3m/1h/1D bar; pre-existing). The lane now records `prefix_read` (`SeedRows::answers`): an answered empty prefix joins nothing, an unread span still withholds.

### What was tried and dropped (so nobody repeats it)
- Folding the 60 s lane (then also sub-minute lanes) from creation + 5 s so the seed ends sooner and the first-minute 1m bar comes live from the fold. Task CI showed the busy-token simulation confirming a straddle bucket FINAL twice without a reset (first the 5 s lane, then the 60 s lane `ts 99960`, `created = 100_000`), which breaks the client-side contract of the simulation. Root cause of the double final NOT found (UNKNOWN); it is in the straddle path (`apply_seed` re-offer, `finalize_lane`, reload), which only the 3-minute and coarser lanes exercised before and the sim never finalizes within its 60 s. Reverted in `ff4333fe1`. Worth an owner for: a simulation that runs a 3m lane straddle through finalization with late fills. Gain from that change would have been the shorter seed life (<= 34 s instead of <= 65 s) and a live first-minute 1m bar; the cadence change alone gets most of the read saving.
- Reading only `[complete_to_seen, hi)` per poll and keeping the settled prefix: bytes per call are part-bound (1.15 MB at 60 s, 0.92 MB at 120 s), so a narrower window saves nothing.

### Visible effect (INFERRED)
For the first minute or so of a viewed room (until the seed is exact), the 60 s-and-coarser lanes' bars that depend on the seed prefix refresh at most every 5 s instead of every second. The 1s-to-30s lanes' forming bars and every bar after `fold_from` come from the room's own fold and are unchanged.

## 3. Invariants kept

| Invariant | How |
|---|---|
| A shown bucket is the stored bucket | Same reader, SQL and join; only the poll interval and the empty-prefix publish rule change. |
| Cached rows invalidated on revision / retraction / history write / late fill | Unchanged: `revise_as` sets the seed inexact, clears `seed_minute_final`, marks an in-flight read revised; history writes reach rooms as candle revisions. Test: the revision step of `should_read_an_inexact_seed_every_five_seconds_and_confirm_only_from_the_exact_one` (re-read at once, minute rows not reused); the existing `should_reread_the_seed_after_a_correction_instead_of_confirming_old_rows` (now polls at 5 s). |
| A bucket after `complete_to` is never confirmed from a stale read | Test above: `complete_to` passes the 1s bar at 10_001 while the read is inexact: not final; final only from the exact read; an exact seed is never read again. |
| USD, birth-floor | Not touched. |

## 4. Before / after and how to prove it

| Metric | Before (MEASURED) | After (ESTIMATE) | Query |
|---|---:|---:|---|
| Seed reads per window, p50 | 29 (10-24), 32 (10-25) | ~6-8 (same room life, one read per 5 s; 10 s tail unchanged) | Q1, `quantiles(0.5)(n)` where `seed_like` |
| Seed-shaped S2 calls/day | 159,369 (10-24) | ~35 K at 10-24 traffic | Q1 `sum(n)` |
| Seed-shaped S2 TB/day | 0.314 (10-24) | ~0.07 | Q1 `sum(b)` |
| S2 hash total TB/day | 0.389 (10-24) | ~0.14 | `system.query_log`, hash `12749628551328552072`, per day |
| `st_indexer_room_seed_reads_total{outcome="ok"}` per day | ~159 K | ~35 K | Prometheus `increase(...[1d])` |

Q1 (prod `--readonly 1`, one day):
```sql
WITH w AS (SELECT extract(query, 'mint = \'([^\']+)\'') m, extractAll(query, 'fromUnixTimestamp\\((\\d+)\\)') nums,
  count() n, sum(read_bytes) b FROM system.query_log
  WHERE event_date = '<day>' AND type='QueryFinish' AND is_initial_query AND normalized_query_hash = 12749628551328552072
  GROUP BY m, nums)
SELECT (n > 1 AND toInt64(nums[1]) % 60 = 0) seed_like, count() windows, sum(n) calls, round(sum(b)/1e12,3) TB,
  quantiles(0.5,0.9)(n) qn FROM w GROUP BY seed_like
```
Window shapes do not change, so Q1 still finds the seeds. ESTIMATES scale with traffic and lag; a burst like 10-25 07:25Z scales per mint marked.

## 6. CI / Greptile
- Local `greptile review -b dev`: first pass 4/5 (P1 empty prefix, P2 simulation ignored minute-row reuse), both fixed; passes on `cabd60c73` and on the final `ff4333fe1`: 5/5, no comments.
- Task CI `ci/i8-seeds` and PR CI: see the PR (report back gives the state at hand-off).

## 7. Follow-ups
- Phase 0 labels (`caller`, `warm` on `st_http_candles_total` and `log_comment`) to name the 10-25 07:25Z mass `/candles` client (H4/U2).
- st#3708 (`complete_to` lag, P3) multiplies this: at lag ≤ 6 s a seed is ~4 reads.
- Interest marking from plain `/candles` reads lets one client seed thousands of rooms (each now ~4-8 reads, was ~30). Whether `/candles` should mark interest at all is outside this phase (realtime design); flagged, not changed.
