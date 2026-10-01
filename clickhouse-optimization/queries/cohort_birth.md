# Q · `cohort_birth_min_slot` (future shape id `cohort_birth`)

**Opened:** 2026-10-01 · **Done:** — · **Verdict:** OPEN (catalogue verdict **ROLLUP**: serve from a rollup) · **Catalogue rank:** 4 of 49 by bytes
**Evidence:** `queries/CATALOGUE.md` (SQL S1-S10, run 2026-10-01 11:44-12:30 UTC); numbers below are the UTC day 2026-09-30 unless dated otherwise.

## 1. What it is

- **Question:** The first trade slot of a mint (cohort birth), asked by the cohort sweep when coverage and `creates` cannot anchor it. The unbounded arm reads every part whose bloom admits the mint.
- **Hashes:** 2047730818414740887
- **Caller:** st-indexer `cohort_backfill.rs:1787` (`earliest_trade_slot`, unbounded arm) (`solana-terminal` `origin/main` `d159c9f12`).
- **Trigger:** cohort sweep every 30 s, ≤ 40 mints per sweep (`cohort_backfill.rs:60, :99`), on a coverage/creates miss.
- **Lane / user:** background (priority 10) / `trenchers`.
- **First decision:** Answer from `mint_daily.min_slot` (exists) and `creates.slot`; drop the raw read.

## 2. Current state (production, 2026-09-30)

Representative normalised SQL (first ~600 characters; `…` = elided settings or expressions):

```sql
SELECT min(slot) AS slot FROM pulse.trades WHERE mint = ? SETTINGS max_threads = ?, …, priority = ?, max_execution_time = ?
```

| measure | value |
|---|---|
| tables | pulse.trades |
| calls/day | 2,361 |
| rows read / call | 16,546,266 |
| rows read / day | 39.07 G |
| bytes read / day | 2,066.3 GB (3.42 % of all SELECT bytes) |
| bytes read / call | 875.2 MB |
| result rows / call | 1 |
| rows read per row returned | 16,546,266 |
| calls returning no row | 0.0 % |
| p50 / p95 / p99 | 1011 / 2124 / 3643 ms |
| kills / exceptions | 0 |
| hashes active on 09-30 | 1 |

**EXPLAIN indexes = 1** (run 2026-10-01 11:50-12:25 UTC on the current part layout):

- Instance: query_id ba1af369…, read 16,546,093 rows; `SELECT min(slot) FROM pulse.trades WHERE mint = '4UQe…pump'` (1 lifetime trade).
- Plan: MinMax/Partition/PrimaryKey: condition true, 1,678/1,678 parts, 226,135 granules → idx_mint **230/1,678 parts, 2,164 granules** (17.7 M rows; hot and Blob parts included).

## 3. Best possible

- **Verdict: ROLLUP.** `min(slot)` for one mint = `min(min_slot)` from `mint_daily` (exact since the MV start 2026-08-07; older mints answer from `creates.slot`). Unbounded today: EXPLAIN 2,164 granules in 230 of 1,678 parts (17.7 M rows) for a mint with 1 lifetime trade. After ≤ 6,144 rows.
- **Expected rows/call after:** 6.0 k (today 16.55 M); expected bytes/day after ≈ 0.7 GB (rows/call × 2,361 calls × today's 53 B/row) vs 2,066.3 GB today.
- **Blocking unit:** Q-R1a (read `mint_daily` min(min_slot); `creates.slot` for pre-08-07 mints).
- **Alternatives considered:** BOUND with a create-slot floor (already the floored arm): the floored arm reads far less, but the unbounded arm exists precisely when no floor is known; `mint_daily` always knows.

## 4. The change

_To be written by the unit that implements the verdict (code/DDL, parity check, flag, rollback)._

## 5. Measured after (production, dated)

| Measure | Before (2026-09-30) | After | Source |
|---|---|---|---|
| calls/day | 2,361 | | S6 |
| rows/call | 16,546,266 | | S6 |
| GB/day | 2,066.3 | | S6 |
| p95 ms | 2124 | | S6 |
| Code 159/day | 0 | | S6 |

## 6. Verdict

_OPEN._

## 7. Final document update

_None yet (the catalogue line in the changelog covers Stage Q)._
