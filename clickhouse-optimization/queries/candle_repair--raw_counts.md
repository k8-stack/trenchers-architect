# Q · `candle_repair_raw_counts` (future shape id `candle_repair`)

**Opened:** 2026-10-01 · **Done:** — · **Verdict:** OPEN (catalogue verdict **FIX-CALLER**: a caller bug) · **Catalogue rank:** 2 of 49 by bytes
**Evidence:** `queries/CATALOGUE.md` (SQL S1-S10, run 2026-10-01 11:44-12:30 UTC); numbers below are the UTC day 2026-09-30 unless dated otherwise.

## 1. What it is

- **Question:** The raw side of a candle-repair verification: per mint, the deduplicated priced trade count/buys/sells of one UTC day, to compare with what the 1 s / 1 m rungs hold after a rebuild. Each call covers a 32-mint batch; the source is `pulse.trades FINAL` over the day and both neighbour days (cross-midnight fork pairs) with `LIMIT 1 BY (signature, event_index)`.
- **Hashes:** 11844536446804647096 (09-30 14:41 → 10-01 05:07), 6915726780342715240 (09-27 → 09-29 18:00), 18440340281463554643 (10-01 05:16 →)
- **Caller:** st-indexer `candle_repair.rs:572` `raw_counts_sql` over `dedup_source_sql` `:455` (`solana-terminal` `origin/main` `d159c9f12`).
- **Trigger:** candle repair worker, BUSY_TICK 10 s / IDLE_TICK 60 s (`candle_repair.rs:282-283`); one statement per 32-mint batch per queued day.
- **Lane / user:** background (priority 10) / `trenchers`.
- **First decision:** Redesign the verification: one day is read three times per batch and the batch is tiny, so a day of verification costs ~1,000 full 3-day FINAL scans (S10: day 20260927 = 984 batches, 53.7 G rows). Stage C (#14 partition-swap repair) may retire the whole path.

## 2. Current state (production, 2026-09-30)

Representative normalised SQL (first ~600 characters; `…` = elided settings or expressions):

```sql
SELECT mint, toUInt64(count()) AS trades, toUInt64(countIf(side = ?)) AS buys, toUInt64(countIf(side != ?)) AS sells FROM (SELECT mint, side, multiIf(post_price_sol > ?, post_price_sol, …) AS price_sol FROM (SELECT <CANDLE_HISTORY_INPUT_COLUMNS> FROM ( SELECT <cols> FROM pulse.trades FINAL WHERE mint IN (?..) AND toYYYYMMDD(block_time) IN (?..) ORDER BY slot ASC LIMIT ? BY signature, event_index) WHERE toYYYYMMDD(block_time) = ?)) WHERE isFinite(price_sol) AND price_sol > ? GROUP BY mint
```

| measure | value |
|---|---|
| tables | pulse.trades FINAL |
| calls/day | 874 |
| rows read / call | 52,913,666 |
| rows read / day | 46.25 G |
| bytes read / day | 10,621.1 GB (17.58 % of all SELECT bytes) |
| bytes read / call | 12.15 GB |
| result rows / call | 32 |
| rows read per row returned | 1,653,552 |
| calls returning no row | 0.0 % |
| p50 / p95 / p99 | 26581 / 36048 / 42331 ms |
| kills / exceptions | 0 |
| hashes active on 09-30 | 1 |

**EXPLAIN indexes = 1** (run 2026-10-01 11:50-12:25 UTC on the current part layout):

- Instance: query_id e847991b…, read 52,790,707 rows; 32 alphabetically adjacent mints `2HE1…`..`2hYQ…`, `toYYYYMMDD(block_time) IN (20260928, 20260929, 20260930)` FINAL, verifying day 20260929.
- Plan: MinMax/Partition 40/1,675 parts, 7,539/226,134 granules → PrimaryKey: condition true, **7,539/7,539 granules** (61.8 M rows); FINAL disables skip indexes. Re-run with `use_skip_indexes_if_final = 1`: idx_mint 37/40 parts, **7,529/7,539 granules** (32 mints touch every granule).

## 3. Best possible

- **Verdict: FIX-CALLER.** Reads 3 whole day partitions FINAL (EXPLAIN 7,539/7,539 granules; with `use_skip_indexes_if_final=1` still 7,529: 32 mints hit every granule) to verify ONE day. Bound the neighbour days to ±10 min around midnight: 3 × ~18 M → ~19.1 M rows/call (2.8x). After T#16 mint-first: the batch is 32 alphabetically adjacent mints = one key range per part → ~1-3 granules × ~40 parts ≈ 0.3-1.0 M.
- **Expected rows/call after:** 19.10 M (today 52.91 M); expected bytes/day after ≈ 3,833.6 GB (rows/call × 874 calls × today's 230 B/row) vs 10,621.1 GB today.
- **Blocking unit:** Q-F1 candle-repair verification (then T#16 trades; superseded by C#14 partition-swap repair).
- **Alternatives considered:** Skip-index with FINAL (`use_skip_indexes_if_final = 1`): measured 7,529 of 7,539 granules, no gain for 32-mint batches. One statement per day for all queued mints (GROUP BY mint over the day): reads the day once (~19 M) instead of ~1,000 times, but its `LIMIT 1 BY` hash set over ~19 M keys needs ~2 GB (UNKNOWN on prod, measure on ft-1). Dropping `FINAL` is probably safe (`LIMIT 1 BY (signature, event_index)` after `ORDER BY slot` already collapses the `(slot, signature, event_index)` duplicates FINAL would, except which copy of an exact-key duplicate survives); prove it with a parity run on ft-1 before relying on it.

## 4. The change

_To be written by the unit that implements the verdict (code/DDL, parity check, flag, rollback)._

## 5. Measured after (production, dated)

| Measure | Before (2026-09-30) | After | Source |
|---|---|---|---|
| calls/day | 874 | | S6 |
| rows/call | 52,913,666 | | S6 |
| GB/day | 10,621.1 | | S6 |
| p95 ms | 36048 | | S6 |
| Code 159/day | 0 | | S6 |

## 6. Verdict

_OPEN._

## 7. Final document update

_None yet (the catalogue line in the changelog covers Stage Q)._
