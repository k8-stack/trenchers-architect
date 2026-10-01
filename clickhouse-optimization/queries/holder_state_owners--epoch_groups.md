# Q · `holder_epoch_groups` (future shape id `holder_state_owners`)

**Opened:** 2026-10-01 · **Done:** — · **Verdict:** OPEN (catalogue verdict **KEY**: waits for a Stage T key/partition change) · **Catalogue rank:** 22 of 49 by bytes
**Evidence:** `queries/CATALOGUE.md` (SQL S1-S10, run 2026-10-01 11:44-12:30 UTC); numbers below are the UTC day 2026-09-30 unless dated otherwise.

## 1. What it is

- **Question:** Per (mint, boot epoch) count of non-zero holders over `argMax` of each owner's latest state, for the holder trust reconciler's batch.
- **Hashes:** 5490166259359471156
- **Caller:** st-indexer `holder_state_reader.rs:852-872` `build_epoch_groups_sql` (`solana-terminal` `origin/main` `d159c9f12`).
- **Trigger:** holder trust reconciler 30 s, batches of ≤ 21-32 mints.
- **Lane / user:** background (priority 10) / `trenchers`.
- **First decision:** Keep; the cost is `holder_state` hygiene (duplicates, zero balances).

## 2. Current state (production, 2026-09-30)

Representative normalised SQL (first ~600 characters; `…` = elided settings or expressions):

```sql
SELECT mint, tupleElement(w, ?) AS boot_epoch, toUInt32(countIf(tupleElement(w, ?) > ?)) AS owners FROM ( SELECT mint, owner, argMax(tuple(boot_epoch, balance_raw), ver) AS w FROM pulse.holder_state WHERE mint IN (?..) GROUP BY mint, owner ) GROUP BY mint, tupleElement(w, ?) FORMAT RowBinary
```

| measure | value |
|---|---|
| tables | pulse.holder_state |
| calls/day | 2,857 |
| rows read / call | 1,762,325 |
| rows read / day | 5.03 G |
| bytes read / day | 303.8 GB (0.50 % of all SELECT bytes) |
| bytes read / call | 106.3 MB |
| result rows / call | 70.84 |
| rows read per row returned | 24,879 |
| calls returning no row | 0.0 % |
| p50 / p95 / p99 | 137 / 304 / 438 ms |
| kills / exceptions | 1 Code 394 |
| hashes active on 09-30 | 1 |

**EXPLAIN indexes = 1** (run 2026-10-01 11:50-12:25 UTC on the current part layout):

- Instance: query_id a543e310…, read 1,762,865 rows, 71 result rows; 21 mints in `IN`.
- Plan: PrimaryKey(mint) **13/13 parts, 171/20,096 granules** (1.4 M rows: the owner rows of 21 mints incl. duplicates and zero balances).

## 3. Best possible

- **Verdict: KEY.** Must read every owner row of the sampled mints (EXPLAIN 171 granules for 21 mints, 1.76 M rows, 71 result rows). 22 % unmerged duplicates and 36 % zero-balance rows are removable: 1.76 M × 0.78 × 0.64 ≈ 0.88 M. Further gain needs a per-mint owner-count rollup (UNKNOWN value).
- **Expected rows/call after:** 880.0 k (today 1.76 M); expected bytes/day after ≈ 151.8 GB (rows/call × 2,857 calls × today's 60 B/row) vs 303.8 GB today.
- **Blocking unit:** T#19 holder_state (tombstones, zero-balance TTL, weekly OPTIMIZE).
- **Alternatives considered:** A per-(mint, epoch) owner-count rollup: UNKNOWN value; not justified before T#19 is measured.

## 4. The change

_To be written by the unit that implements the verdict (code/DDL, parity check, flag, rollback)._

## 5. Measured after (production, dated)

| Measure | Before (2026-09-30) | After | Source |
|---|---|---|---|
| calls/day | 2,857 | | S6 |
| rows/call | 1,762,325 | | S6 |
| GB/day | 303.8 | | S6 |
| p95 ms | 304 | | S6 |
| Code 159/day | 0 | | S6 |

## 6. Verdict

_OPEN._

## 7. Final document update

_None yet (the catalogue line in the changelog covers Stage Q)._
