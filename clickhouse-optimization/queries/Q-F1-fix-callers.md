# Q-F1 · FIX-CALLER: four wasteful query callers (st-indexer)

**Opened:** 2026-10-02 · **Done:** — · **Verdict:** DEPLOYED-UNMEASURED (PR #3014 merged 2026-10-05 08:10 UTC, live in main `af9b3b44b` from ~08:21 UTC; follow-up PR #3134 open for the late-creates fix that missed the merge; §5 to be filled from 2026-10-06)
**Evidence folder:** this card (prod reads run read-only 2026-10-02 11:55-12:40 UTC, `clickhouse-client --readonly 1`, query ids `qf1-*` in `system.query_log`)
**Families:** `candle_repair_raw_counts` (shape `candle_repair`), `transfers_backfill_worklist` (`transfers_backfill`), `creator_repair_walk` (`creator_repair`), the descending-deadline ladder of `counters_rebuild` (`counters_rebuild`)
**Code:** solana-terminal PR https://github.com/TrenchersAI/solana-terminal/pull/3014, branch `fix/ch-qf1-wasteful-callers` (5 commits on `origin/dev` `d8e645ea3`, head `09b83db6f`). Task CI green: https://github.com/TrenchersAI/solana-terminal/actions/runs/37010002488 (code head `48cdf4208`; the last commit is docs only). Greptile 5/5.

## 1. What it is

Four callers in st-indexer that read far more than the question needs. None changes a table; each changes only what the caller sends or when.

| Family | Question | Caller | Trigger | Decision |
|---|---|---|---|---|
| `candle_repair_raw_counts` | per-mint deduplicated priced trade counts of one UTC day, the raw side of a candle-repair verification (and the same source feeds the rebuild INSERT) | `candle_repair.rs` `raw_counts_sql` over `dedup_source_sql` | candle repair worker, one statement per 32-mint batch per queued day | keep; bound the neighbour days |
| `transfers_backfill_worklist` | launchpad creates in the backfill window, `(slot, mint)` order, keyset paged | `transfers_backfill.rs` `worklist_sql`, `Lane::refill` | 10 s tick, ≤ 5 refills/tick | keep until the window is done; read ahead |
| `creator_repair_walk` | the next window of distinct `token_card` mints after a cursor | `creator_repair.rs` `window_mints_sql`, `run_pass` | sentinel sweep at boot, one window every ~5 s | keep; replace DISTINCT |
| counters ladder | heal-touched mint counter rebuild under the gap-heal sweep's wall budget | `gap_heal.rs` `run_rebuild_batch` + call site in the sweep | every 30 s sweep, ≤ 10 rebuilds | keep (Q-R1b moves the answer to the rollup); fix the deadline policy |

## 2. Current state (production)

### candle_repair_raw_counts
- SQL: `... FROM pulse.trades FINAL WHERE mint IN (<32>) AND toYYYYMMDD(block_time) IN (<d-1>, <d>, <d+1>) ORDER BY slot ASC LIMIT 1 BY signature, event_index) WHERE toYYYYMMDD(block_time) = <d>`. `pulse.trades` is `ReplacingMergeTree(block_time) PARTITION BY toYYYYMMDD(block_time) ORDER BY (slot, signature, event_index)`.
- Workload (catalogue, 2026-09-30): 874 calls, 52.9 M rows/call, 10,621 GB/day, p95 36 s, 0 kills. 2026-10-01..02 (hash 18440340281463554643): 856 calls, 54.3 M rows/call.
- EXPLAIN indexes=1, literal instance (newest call, 10 mints `wWnS..`..`zsBi..`, verifying 20261001): MinMax 29/1,672 parts, 6,516/228,904 granules → Partition 29/29 → PrimaryKey condition `true`, **6,516/6,516 granules**. Executed: 50,769,088 rows, 10.91 GiB, 15.6 s, 358 MiB.
- Why three days: a fork re-inclusion (same `(signature, event_index)` at two slots) can straddle midnight; the dedup must see the twin to drop the later copy. The twin is at most ~150 slots away (blockhash validity). Prod `pulse.trade_key_breaks`, 11,118 `fork_reinclusion` pairs 2026-09-26..10-02: **max slot distance 116**, 0 pairs > 150.

### transfers_backfill_worklist
- SQL: `SELECT mint, slot, venue FROM pulse.creates FINAL WHERE block_time in window AND (slot, mint) > (?, ?) ORDER BY slot, mint LIMIT 200`. `pulse.creates` is `ReplacingMergeTree(block_time) ORDER BY mint`, one partition, no `p_by_slot` projection on prod (only `p_by_creator`).
- Workload: 5,448 calls/day, 4.17 M rows/call, 1,581.5 GB/day (catalogue 09-30); 1,227 calls in the 36 h to 2026-10-02 12:20, 4.22 M rows/call. 1,119,770 window rows still ahead of the cursor on 10-02.
- EXPLAIN (literal instance, cursor `(443187296, 'VaRU…')`): PrimaryKey `true`, **524/524 granules, 11/11 parts** per 200-row page.

### creator_repair_walk
- SQL: `SELECT DISTINCT mint FROM pulse.token_card WHERE chain = 'solana' AND mint > '<cursor>' ORDER BY mint ASC LIMIT 2000 SETTINGS <guard>` (`token_card`: `ReplacingMergeTree(ver) ORDER BY (chain, mint)`, granularity 1,024, 16 parts, 2.82 M rows / 1.73 M mints).
- Workload (09-30): 4,812 calls, 585.9 k rows/call (1.77 M at the start of a walk), 153.4 GB/day.
- EXPLAIN (cursor `2HE1`): 16/16 parts, **2,710/2,773 granules**; executed: 2,015,592 rows, 104 MiB read, 413 MiB memory, 197 ms. DISTINCT cannot stop early.

### counters ladder
- Each rebuild ran under `timeout(remaining)` and `max_execution_time = ceil(remaining)` of a 15 s section budget; started while ≥ 2 s was left.
- `system.query_log`, hash 1980060604353290175, by `Settings['max_execution_time']`: 2026-09-30, 3,105 statements at 3-14 s, **914 killed** (Code 159); 2026-10-01, 1,140 at 3-14 s, **506 killed** (44 %). Tier 15 (first rebuild of a sweep) 2,858 calls / 1,452 killed; tier 60 (other callers) 11,668 / 311.

## 3. Best possible

- **candle_repair**: the day itself must be read whole (32 adjacent mints hit every granule; with the slot-first key no mint pruning exists until T#16). The neighbours are only needed within the fork-pair distance of the day's slot range. Bounding by **slot** (the sorting key), not by block_time, lets the primary key prune: ≈ 1 day + ~2 × 10 min of granules. Alternatives: bounding by `block_time ± 10 min` alone does not prune granules (block_time is not in the key); dropping `FINAL` changes which copy of a re-written key survives (not provably exact, rejected); one statement per day for all mints needs a ~19 M-key hash set (unmeasured, deferred to Stage C).
- **transfers_backfill**: any `(slot, mint)`-ordered read scans the table. Minimum without DDL: one scan per pass (4.2 M rows). Read ahead 50,000 rows per scan (1.12 M remaining ⇒ ~23 scans vs ~5,600). `LIMIT 1 BY mint` instead of `FINAL` was measured and **rejected**: same 50,000 rows, 2.3 s / 621 MiB vs FINAL 0.28 s / 123 MiB (FINAL is a streaming merge in key order on this table; the waste was the repetition, not FINAL). A `p_by_slot` projection (≤ 2 granules/page) is DDL, left to Stage T.
- **creator_repair**: a plain in-order key read stops at its LIMIT; ask for 2 × window key rows (≈ 1.6 versions per mint) and collapse in RAM. `GROUP BY ... optimize_aggregation_in_order` was not measurable under `readonly=1` and was not chosen.
- **ladder**: a statement should start only with its full deadline. Fixed deadline 15 s (today's first-rebuild deadline, so no rebuild gets less than before), start floor = deadline, section 20 s (one 5 s start window; still a hard bound, inside the 30 s cadence).

## 4. The change

PR https://github.com/TrenchersAI/solana-terminal/pull/3014 to `dev` (not merged). Task CI: `scripts/ci/task-ci.sh status ch-qf1` (st-common + st-indexer: fmt, clippy -D warnings, tests).

| Family | Change | Kill switch / rollback | Tests |
|---|---|---|---|
| candle_repair | `dedup_source_sql` adds `AND slot >= (SELECT toUInt64(greatest(min(slot),1500)-1500) FROM pulse.trades WHERE toYYYYMMDD(block_time)=<d>) AND slot <= (SELECT toUInt64(max(slot)+1500) ...)` inside the dedup (before `LIMIT 1 BY`), partition filter kept. Rebuild INSERT and raw counts share it. | `CANDLE_REPAIR_SLOT_BOUND=0` (default on) | `should_bound_the_neighbour_days_by_slot_around_the_day`, `should_dedup_a_fork_pair_across_midnight` (both forms), proven-statement pin updated |
| transfers_backfill | `WorklistBuffer`: read `TRANSFERS_BACKFILL_WORKLIST_FETCH` rows (default 50,000) per query, hand out 200-row batches from RAM, next read after the last buffered row, cleared on rewind, short read = end, topped up below 200 rows so every refill is exactly 200; a batch whose trade filter read fails is put back in front (Greptile). `worklist_read` event counter. | `TRANSFERS_BACKFILL_WORKLIST_FETCH=200` | `should_hand_the_walk_the_same_batches_with_one_read_per_fetch` (batches identical to the old per-refill read for fetch 200/500/1000/50000), `should_restart_the_worklist_read_at_the_cursor_after_a_rewind`, `should_retry_the_same_batch_after_a_failed_refill`, knob parse |
| creator_repair | `SELECT mint ... ORDER BY mint ASC LIMIT 2*window` (no DISTINCT), guard as URL options; `window_from_rows` dedups, cuts to `window`, end = short read and nothing cut | revert (`CREATOR_SENTINEL_REPAIR=0` stands the lane down) | `should_read_the_window_in_key_order_without_distinct_or_settings`, `should_collapse_the_key_rows_to_the_distinct_window` (equals the DISTINCT window at every cursor) |
| ladder | `RebuildPolicy::FIXED` (deadline 15 s, start floor 15 s, section 20 s) default; `LADDER` = old. Deferred mints requeued and counted by new `st_indexer_gap_heal_rebuild_deferred_total`; the round-robin cursor advances only past ISSUED mints (`cursor_after_section`), so deferred mints are next (Greptile: otherwise a stable backlog starves positions 2-10 of every batch) | `GAP_HEAL_REBUILD_FIXED_DEADLINE=0` | `should_give_every_started_rebuild_the_fixed_deadline`, `should_start_the_next_batch_at_the_first_deferred_mint`, `should_slice_the_rebuild_budget_per_policy`, `should_bound_the_fixed_policy_section_by_its_wall_budget`, config parse; old ladder tests kept on `LADDER` |

Parity (candle_repair, prod read-only): the literal instance before and after returned **identical** per-mint `(trades, buys, sells)` for all 10 mints. Docs: `docs/architecture/candle-data-model-and-repair.md`, `docs/architecture/st-common.md` (deferral counter), `docs/architecture/st-indexerd.md` (candle repair, transfers backfill, creator-sentinel repair, gap-heal control loop + metric).

### Before / after (EXPLAIN on prod, literal instances)

| Family | calls/day | rows/call | GB/day before | EXPLAIN granules before → after | measured after (executed) | expected after |
|---|---|---|---|---|---|---|
| candle_repair_raw_counts | 874 | 52.9 M | 10,621 | 6,516 → **2,676** (12/29 parts) | 50.8 M → 20.8 M rows, 10.9 → 4.5 GiB, 15.6 → 6.3 s | ~20 M rows/call, ~4,000 GB/day (also cuts the rebuild INSERT's read the same way) |
| transfers_backfill_worklist | 5,448 | 4.17 M | 1,581.5 | 524/524 per 200 rows → 524/524 per **50,000** rows | 50,000-row read: 4.37 M rows, 292 MiB, 277 ms | ~22 calls/day, ~16 k rows amortised per 200 rows, ~6 GB/day |
| creator_repair_walk | 4,812 | 585.9 k | 153.4 | plan 2,710/2,773 both (early stop is in execution) | 2.02 M → **284 k** rows, 413 → 20 MiB memory, same window | ~3-7x fewer rows, ~20x less memory per window |
| counters ladder | 1,140-3,105 residual starts | — | (part of counters_rebuild) | n/a | — | residual-deadline starts → 0; ~500-900 Code 159/day removed (deferred mints get 15 s next sweep) |

## 5. Measured after (production, dated)

To fill within 24 h of the prod deploy (P2 `log_comment` must be live on prod; until then use the normalized hashes).

| Measure | Before | After | Source |
|---|---|---|---|
| candle_repair rows/call, GB/day | 52.9 M, 10,621 | | Q1 |
| transfers_backfill worklist calls/day, rows/call | 5,448, 4.17 M | | Q1 |
| creator_repair walk rows/call, memory | 585.9 k, ~410 MiB | | Q1 |
| counters_rebuild statements with `max_execution_time` < 15, kills | 1,140 / 506 (10-01) | expect 0 / 0 | Q2 |
| `st_indexer_gap_heal_rebuild_deferred_total` rate, `st_indexer_gap_heal_touched_mints` | — | | Prometheus |
| `st_indexer_transfers_backfill_events_total{event="worklist_read"}` | — | | Prometheus |

```sql
-- Q1 per family (rows/call, bytes, kills), 24 h
SELECT extract(log_comment, 'shape=([a-z_]+)') AS shape, count() AS calls,
  round(avg(read_rows)) AS rows_per_call, round(sum(read_bytes)/1e9,1) AS gb,
  countIf(exception_code=159) AS kills, quantile(0.95)(query_duration_ms) AS p95_ms
FROM system.query_log
WHERE event_date >= today()-1 AND event_time > now() - INTERVAL 1 DAY
  AND type IN ('QueryFinish','ExceptionWhileProcessing') AND query_kind='Select'
  AND (log_comment LIKE 'shape=candle_repair%' OR log_comment LIKE 'shape=transfers_backfill%'
       OR log_comment LIKE 'shape=creator_repair%' OR log_comment LIKE 'shape=counters_rebuild%')
GROUP BY shape, normalized_query_hash ORDER BY gb DESC LIMIT 20;

-- Q2 the ladder is gone
SELECT Settings['max_execution_time'] AS met, count(), countIf(exception_code=159)
FROM system.query_log
WHERE event_date = today()-1 AND type IN ('QueryFinish','ExceptionWhileProcessing')
  AND log_comment LIKE 'shape=counters_rebuild%'
GROUP BY met ORDER BY toUInt32OrZero(met) LIMIT 30;
```

## 6. Verdict

APPLIED-UNMEASURED: code and tests in the PR; prod after-numbers pending deploy.

## 7. Final document update

None by this unit (the parent updates `final-production-clickhouse.md` and LEDGER).
