# Q · `transfers_backfill_landed` (future shape id `transfers_backfill`)

**Opened:** 2026-10-01 · **Done:** — · **Verdict:** OPEN (catalogue verdict **BOUND**: add a bound) · **Catalogue rank:** 10 of 49 by bytes
**Evidence:** `queries/CATALOGUE.md` (SQL S1-S10, run 2026-10-01 11:44-12:30 UTC); numbers below are the UTC day 2026-09-30 unless dated otherwise.

## 1. What it is

- **Question:** Which transfer keys of a worklist chunk already landed in `pulse.transfers` (≤ 30 mints, one slot window), so the backfill re-fetches only the missing ones.
- **Hashes:** 5913323443115246823
- **Caller:** st-indexer `transfers_backfill.rs:451-452` `landed_sql` (`solana-terminal` `origin/main` `d159c9f12`).
- **Trigger:** transfers backfill tick 10 s, one call per worklist chunk (≤ 30 mints, one slot window).
- **Lane / user:** background (priority 10) / `trenchers`.
- **First decision:** Keep; add the time bound.

## 2. Current state (production, 2026-09-30)

Representative normalised SQL (first ~600 characters; `…` = elided settings or expressions):

```sql
SELECT mint, slot, signature, event_index FROM pulse.transfers WHERE mint IN [?..] AND slot >= toUInt64(?) AND slot <= toUInt64(?) LIMIT ? FORMAT RowBinary
```

| measure | value |
|---|---|
| tables | pulse.transfers |
| calls/day | 539 |
| rows read / call | 36,897,844 |
| rows read / day | 19.89 G |
| bytes read / day | 1,054.6 GB (1.75 % of all SELECT bytes) |
| bytes read / call | 1.96 GB |
| result rows / call | 221.99 |
| rows read per row returned | 166,212 |
| calls returning no row | 29.7 % |
| p50 / p95 / p99 | 2110 / 5023 / 22665 ms |
| kills / exceptions | 0 |
| hashes active on 09-30 | 1 |

**EXPLAIN indexes = 1** (run 2026-10-01 11:50-12:25 UTC on the current part layout):

- Instance: query_id a2242746…, read 36,881,885 rows; 29 mints, `slot BETWEEN 441802563 AND 441826731` (2026-08-26 05:57 → 08:23 UTC).
- Plan: as sent: MinMax/Partition condition true, 2,078/2,078 parts, 49,265 granules → PrimaryKey(mint, slot) **1,666/2,078 parts, 5,416 granules** (44 M rows). With `block_time` between the window ends ± 10 min added: MinMax/Partition **11/2,082 parts, 26 granules** → PrimaryKey **20/26 granules** (164 k rows).

## 3. Best possible

- **Verdict: BOUND.** EXPLAIN on the 09-30 instance: 1,666 parts / 5,416 granules (44 M rows) because the slot window does not prune day partitions; with `block_time` = the window ± 10 min: 11 parts / 20 granules (164 k) = 271x fewer.
- **Expected rows/call after:** 164.0 k (today 36.90 M); expected bytes/day after ≈ 4.7 GB (rows/call × 539 calls × today's 53 B/row) vs 1,054.6 GB today.
- **Blocking unit:** Q-B1 (derive block_time from the slot window).
- **Alternatives considered:** KEY (transfers month partitions, inventory #2) helps less than the bound: 1,666 parts → still one granule per part in each month partition.

## 4. The change

_To be written by the unit that implements the verdict (code/DDL, parity check, flag, rollback)._

## 5. Measured after (production, dated)

| Measure | Before (2026-09-30) | After | Source |
|---|---|---|---|
| calls/day | 539 | | S6 |
| rows/call | 36,897,844 | | S6 |
| GB/day | 1,054.6 | | S6 |
| p95 ms | 5023 | | S6 |
| Code 159/day | 0 | | S6 |

## 6. Verdict

_OPEN._

## 7. Final document update

_None yet (the catalogue line in the changelog covers Stage Q)._
