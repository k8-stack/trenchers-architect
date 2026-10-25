# TRE-7113 phase 3 · Room seeds stop re-reading the 1s rows every second (H5)

**Answer.** Room seeds are still the driver of the 1s SOL chart reads: 86 % of calls and 81 % of bytes of hash `12749628551328552072` on 10-24, 95 % / 89 % on 10-25 to 09:50Z (MEASURED). The cause is structural, not only `complete_to` lag: the 1m-and-coarser lanes folded from the NEXT minute, so the seed had to supply the rest of the room's first minute and was re-read every second until `complete_to` passed that minute. Fix (st PR, below): every lane folds from creation + 5 s, so the seed covers only the past, the forming bars come from the room's own fold, and the seed is re-read every 5 s (was 1 s) until exact. ESTIMATE: seed reads per room from a median 31 to ~4-8, S2 0.39 → ~0.12-0.15 TB/day at 10-24 traffic. It does not depend on st#3708; st#3708 (lower `complete_to` lag) makes it better (~4 reads per room).

- Branch `perf/tre-7113-p3-room-seeds` (clone `/home/anand/TrenchersAI/st-wt-i8-seeds`), PR to `dev`: see "CI / Greptile" below.
- Code: `crates/st-indexer/src/terminal/{room_bars.rs, room_seed.rs, pool_rooms.rs, room_bars_tests.rs}`, docs `docs/architecture/terminal.md`, `st-indexerd.md`.

## 1. Measure (MEASURED, prod `system.query_log`, read-only, 2026-10-25 ~09:50Z)

No caller label exists: every call has `log_comment = 'shape=chart_1s lane=interactive'` (phase 0 adds labels). Seeds were told apart by window shape as in §13.2: a window read more than once whose `lo` is a minute boundary (`room_seed::plan`).

| Day | Kind | Windows | Calls | TB | Reads per window p50 / p90 / p99 | Window life p50 / p90 |
|---|---|---:|---:|---:|---|---|
| 10-24 | one-off (HTTP tails, reloads) | 25,091 | 26,664 | 0.075 | 1 / 1 / 2 | 0 s |
| 10-24 | **seed** | 5,105 | **159,369** | **0.314** | **29 / 57 / 82** | 35 / 70 s |
| 10-25 to 09:50Z | one-off | 11,121 | 12,236 | 0.031 | 1 / 1 / 3 | 0 s |
| 10-25 to 09:50Z | **seed** | 7,337 | **227,173** | **0.253** | **32 / 52 / 74** | 45 / 84 s |

Bytes per call do not follow the span (10-25, all S2 calls): span ≤ 60 s 1.15 MB (172,530 calls), 61-120 s 0.92 MB, ≤ 10 s 1.08 MB. A narrower re-read (only `[complete_to_seen, hi)`) would save almost nothing: the cost is granules per part (§13.6). **Only fewer reads help.** So the "keep the settled prefix, read only the tail" option was rejected in favour of folding live.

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

## 2. Fix (CODE)

1. `room_bars::room_fold_from(created) = created + COVERAGE_MARGIN_SECS` for EVERY lane (replaces `lane_fold_from`; mint rooms and selected-pool rooms). Every lane but 1s now has a bucket that straddles `fold_from`; it is served as the seed's prefix joined to the fold's part (`room_seed::join`), the path the 1h/4h/1D lanes already ran in production. Seed `hi` becomes creation + 5 s.
2. `room_seed::plan`: a lane of 60 s or more whose `fold_from` is off the minute pulls `fine_from` down to it, so `split <= floor60(fold_from)` and the prefix's last partial minute is answered from second rows (without this an exact plan could split at an unaligned `hi`, leaving the prefix unanswerable).
3. `room_seed::poll_after`: an inexact seed is re-read every `SEED_POLL_SECS = 5` (was 1), every 10 s from 2 minutes past `hi` (unchanged). Never more often than before at any moment.
4. Greptile finding (local review): an exact seed that found the prefix span EMPTY left `prefix = None`, and `through_prefix` withheld the straddle bucket for good (a quiet token's first 1m bar; this already affected the coarse lanes before the change). The lane now records `prefix_read` (`SeedRows::answers`): an answered empty prefix joins nothing, an unread span still withholds.

## 3. Invariants kept

| Invariant | How |
|---|---|
| A shown bucket is the stored bucket | Seed bars are ClickHouse rows (same reader, same SQL). A straddle bucket = seed prefix ⊕ fold, the same join and the same finalisation the coarse lanes used; FINAL bars still go through `final_now` / reload. The busy-token simulation (`should_not_reset_a_new_room_on_a_busy_token`) now runs both fold rules and checks every FINAL bar against history (close bits, trades, volume). |
| Cached rows invalidated on revision / retraction / history write / late fill | Unchanged mechanism: `revise_as` (revision, retraction, mailbox drop) sets the seed inexact, clears `seed_minute_final` and marks an in-flight read revised; history-writing lanes reach rooms as candle revisions (`candle_revision::note_committed`). Late fills after `fold_from` go through `taint` / reload. Test: the revision step of `should_fold_a_new_rooms_forming_bars_live_and_read_the_seed_until_exact_only` (re-read at once, minute rows not reused). |
| A bucket after `complete_to` is never served stale as final | Seed bars stay PROVISIONAL until a read that started after `complete_to >= hi` (`SeedPlan::exact`). Test: the 1s bar at 10_005 stays provisional with `complete_to` past it until the exact read. Forming bars now come from the fold (live). |
| USD | Not touched (seeds never read `candles_usd_1s`). |
| No birth-floor bound | None added. |

## 4. Before / after and how to prove it

| Metric | Before (MEASURED) | After (ESTIMATE) | Query |
|---|---:|---:|---|
| Seed reads per window, p50 | 29 (10-24), 32 (10-25) | ~8 at lag p50 26 s; ~4 at ≤ 6 s lag | Q1 below, `quantiles(0.5)(n)` where `seed_like` |
| Seed-shaped S2 calls/day | 159,369 (10-24) | ~40 K at 10-24 traffic | Q1 `sum(n)` |
| Seed-shaped S2 TB/day | 0.314 (10-24) | ~0.08 | Q1 `sum(b)` |
| S2 hash total TB/day | 0.389 (10-24) | ~0.12-0.15 | `system.query_log`, hash `12749628551328552072`, per day |
| `st_indexer_room_seed_reads_total{outcome="ok"}` per day | ~159 K (10-24, = seed-shaped calls) | ~40 K | Prometheus `increase(...[1d])`; per room use Q1 (no room-created counter) |

Q1 (prod `--readonly 1`, one day):
```sql
WITH w AS (SELECT extract(query, 'mint = \'([^\']+)\'') m, extractAll(query, 'fromUnixTimestamp\\((\\d+)\\)') nums,
  count() n, sum(read_bytes) b FROM system.query_log
  WHERE event_date = '<day>' AND type='QueryFinish' AND is_initial_query AND normalized_query_hash = 12749628551328552072
  GROUP BY m, nums)
SELECT (n > 1 AND toInt64(nums[1]) % 60 = 0) seed_like, count() windows, sum(n) calls, round(sum(b)/1e12,3) TB,
  quantiles(0.5,0.9)(n) qn FROM w GROUP BY seed_like
```
Caveat: after the change `hi` is creation + 5 s, so a seed window's end is no longer minute-aligned, but `lo` still is (day/hour/minute or the 1s lane's first bucket rounded to the split), so Q1 still finds them. ESTIMATES scale with traffic and lag; a burst like 10-25 07:25Z scales per mint marked.

## 5. What users see (INFERRED, no product decision needed)
- The forming 1m (and 5/15/30 s) bar of a new room now updates live from the fold every tick, where before it came from 1 Hz ClickHouse reads for up to a minute.
- The seed's own bars (the seconds before creation + 5 s that ClickHouse is still writing) fill in every 5 s instead of every second. They are provisional either way, and are confirmed only from the exact read.

## 6. CI / Greptile
- Local `greptile review -b dev`: first pass 4/5 (P1 empty prefix, P2 simulation ignored minute-row reuse), both fixed in `cabd60c73`; second pass 5/5, no comments.
- Task CI `ci/i8-seeds` and PR CI: see the PR (report back gives the state at hand-off).

## 7. Follow-ups
- Phase 0 labels (`caller`, `warm` on `st_http_candles_total` and `log_comment`) to name the 10-25 07:25Z mass `/candles` client (H4/U2).
- st#3708 (`complete_to` lag, P3) multiplies this: at lag ≤ 6 s a seed is ~4 reads.
- Interest marking from plain `/candles` reads lets one client seed thousands of rooms (each now ~4-8 reads, was ~30). Whether `/candles` should mark interest at all is outside this phase (realtime design); flagged, not changed.
