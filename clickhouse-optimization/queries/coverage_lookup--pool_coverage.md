# Q · `pool_coverage` (future shape id `coverage_lookup`)

**Opened:** 2026-10-01 · **Done:** — · **Verdict:** OPEN (catalogue verdict **KEY**: waits for a Stage T key/partition change) · **Catalogue rank:** 12 of 49 by bytes
**Evidence:** `queries/CATALOGUE.md` (SQL S1-S10, run 2026-10-01 11:44-12:30 UTC); numbers below are the UTC day 2026-09-30 unless dated otherwise.

## 1. What it is

- **Question:** Coverage bounds and last venue of one (mint, pool) since the mint's floor, for pool adoption.
- **Hashes:** 609493496697812899
- **Caller:** st-indexer `trade_backfill.rs:5750-5776` `pool_coverage_sql_bounded` (`pool_coverage_and_venue`) (`solana-terminal` `origin/main` `d159c9f12`).
- **Trigger:** per adopted-card pool probe; background 5 s deadline (60 Code 159 kills on 09-30 = its 5 s cap).
- **Lane / user:** background (priority 10) / `trenchers`.
- **First decision:** Keep; cost is the slot-first key (no (mint, pool) rollup exists, and one is not justified at 498 calls/day).

## 2. Current state (production, 2026-09-30)

Representative normalised SQL (first ~600 characters; `…` = elided settings or expressions):

```sql
SELECT toUInt64(min(slot)) AS min_slot, toUInt64(max(slot)) AS max_slot, count() AS cnt, toString(argMax(venue, slot)) AS venue FROM pulse.trades WHERE mint = ? AND pool = ? AND slot >= ? AND block_time >= toDateTime64(?..) SETTINGS …
```

| measure | value |
|---|---|
| tables | pulse.trades |
| calls/day | 498 |
| rows read / call | 25,534,985 |
| rows read / day | 12.72 G |
| bytes read / day | 810.4 GB (1.34 % of all SELECT bytes) |
| bytes read / call | 1.63 GB |
| result rows / call | 0.88 |
| rows read per row returned | 29,032,928 |
| calls returning no row | 0.0 % |
| p50 / p95 / p99 | 1320 / 5001 / 5005 ms |
| kills / exceptions | 60 Code 159 |
| hashes active on 09-30 | 1 |

**EXPLAIN indexes = 1** (run 2026-10-01 11:50-12:25 UTC on the current part layout):

- Instance: query_id d53b695d…, read 21,916,063 rows; mint BzMW…Com (2,771 lifetime trades) + one pool, `slot >= 451058767 AND block_time >= 2026-09-27`.
- Plan: MinMax 63/1,678 parts, 10,932 granules → Partition 63/63 → PrimaryKey(slot) 60/63, 9,407 → idx_mint **43/60 parts, 3,187 granules** (26 M rows).

## 3. Best possible

- **Verdict: KEY.** Bounded already (slot ≥ floor, block_time ≥ floor); EXPLAIN 3,187 granules over 43 parts for a mint with 2,771 lifetime trades (21.9 M rows). Mint-first: the mint's own rows in ~10-30 parts ≈ 10-30 granules ≈ 80-250 k; (mint, pool) has no rollup.
- **Expected rows/call after:** 150.0 k (today 25.53 M); expected bytes/day after ≈ 4.8 GB (rows/call × 498 calls × today's 64 B/row) vs 810.4 GB today.
- **Blocking unit:** T#16 pulse.trades.
- **Alternatives considered:** ROLLUP per (mint, pool, day): adds a rollup for 498 calls/day; rejected.

## 4. The change

_To be written by the unit that implements the verdict (code/DDL, parity check, flag, rollback)._

## 5. Measured after (production, dated)

| Measure | Before (2026-09-30) | After | Source |
|---|---|---|---|
| calls/day | 498 | | S6 |
| rows/call | 25,534,985 | | S6 |
| GB/day | 810.4 | | S6 |
| p95 ms | 5001 | | S6 |
| Code 159/day | 60 | | S6 |

## 6. Verdict

_OPEN._

## 7. Final document update

_None yet (the catalogue line in the changelog covers Stage Q)._
