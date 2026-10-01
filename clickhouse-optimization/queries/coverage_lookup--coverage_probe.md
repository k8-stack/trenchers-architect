# Q · `coverage_probe` (future shape id `coverage_lookup`)

**Opened:** 2026-10-01 · **Done:** — · **Verdict:** OPEN (catalogue verdict **ROLLUP**: serve from a rollup) · **Catalogue rank:** 5 of 49 by bytes
**Evidence:** `queries/CATALOGUE.md` (SQL S1-S10, run 2026-10-01 11:44-12:30 UTC); numbers below are the UTC day 2026-09-30 unless dated otherwise.

## 1. What it is

- **Question:** Coverage bounds of a mint (`min(slot)`, `max(slot)`, `count()`) for the trade backfill's coverage decision. Two hashes: a floored variant (slot ≥ the mint's floor, 35.6 k calls at 207 rows/call) and an unfloored variant (2.3 k calls at 16.6 M rows/call) taken when no floor is known.
- **Hashes:** 6421796252461947740 (unbounded, 2,344 calls, 16.6 M rows/call), 15163968441040966627 (floored, 35,571 calls, 207 rows/call)
- **Caller:** st-indexer `trade_backfill.rs:2311-2324` `coverage_probe_sql_floored` (floor empty → unbounded) (`solana-terminal` `origin/main` `d159c9f12`).
- **Trigger:** trade_backfill coverage sweep, 30 s, ≤ 128 probes/sweep (`trade_backfill.rs:180, :192`).
- **Lane / user:** background (priority 10) / `trenchers`.
- **First decision:** Answer from `mint_daily` (the same three numbers per day, already read by `mint_daily_coverage` 92.6 k times/day); keep the floored raw read only where `mint_daily` does not cover (pre-08-07).

## 2. Current state (production, 2026-09-30)

Representative normalised SQL (first ~600 characters; `…` = elided settings or expressions):

```sql
SELECT toUInt64(min(slot)) AS min_slot, toUInt64(max(slot)) AS max_slot, count() AS cnt FROM pulse.trades WHERE mint = ? [AND slot >= ? AND block_time >= toDateTime64(?..)] SETTINGS …
```

| measure | value |
|---|---|
| tables | pulse.trades |
| calls/day | 37,915 |
| rows read / call | 1,023,836 |
| rows read / day | 38.82 G |
| bytes read / day | 2,053.4 GB (3.40 % of all SELECT bytes) |
| bytes read / call | 54.2 MB |
| result rows / call | 1 |
| rows read per row returned | 1,023,917 |
| calls returning no row | 0.0 % |
| p50 / p95 / p99 | 4 / 848 / 1150 ms |
| kills / exceptions | 3 Code 159 |
| hashes active on 09-30 | 2 |

**EXPLAIN indexes = 1** (run 2026-10-01 11:50-12:25 UTC on the current part layout):

- Instance: query_id aad4201f…, read 16,559,949 rows; unfloored `min(slot), max(slot), count() … WHERE mint = '4AKM…n2fh'`.
- Plan: MinMax/Partition/PrimaryKey: condition true, 1,676/1,676 parts, 226,133 granules → idx_mint **234/1,676 parts, 2,131 granules** (17.5 M rows).

## 3. Best possible

- **Verdict: ROLLUP.** `min(slot), max(slot), count()` per mint is exactly `mint_daily` `min(min_slot), max(max_slot), sum(trades)` (the family hash 16343612425245415784 already asks it). The floored variant already reads 207 rows/call; the 2,344 unfloored calls are 99.98 % of the family bytes. After ≤ 6,144 rows.
- **Expected rows/call after:** 6.0 k (today 1.02 M); expected bytes/day after ≈ 12.0 GB (rows/call × 37,915 calls × today's 53 B/row) vs 2,053.4 GB today.
- **Blocking unit:** Q-R1a (same question as `mint_daily_coverage`).
- **Alternatives considered:** Floor the remaining 6 % of calls (BOUND): needs a floor the caller does not have; `mint_daily` has the exact answer.

## 4. The change

_To be written by the unit that implements the verdict (code/DDL, parity check, flag, rollback)._

## 5. Measured after (production, dated)

| Measure | Before (2026-09-30) | After | Source |
|---|---|---|---|
| calls/day | 37,915 | | S6 |
| rows/call | 1,023,836 | | S6 |
| GB/day | 2,053.4 | | S6 |
| p95 ms | 848 | | S6 |
| Code 159/day | 3 | | S6 |

## 6. Verdict

_OPEN._

## 7. Final document update

_None yet (the catalogue line in the changelog covers Stage Q)._
