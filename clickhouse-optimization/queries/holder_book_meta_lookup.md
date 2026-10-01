# Q · `holder_book_meta_lookup` (future shape id `holder_book_meta_lookup`)

**Opened:** 2026-10-01 · **Done:** — · **Verdict:** OPEN (catalogue verdict **GRANULARITY**: point-lookup table rebuild) · **Catalogue rank:** 20 of 49 by bytes
**Evidence:** `queries/CATALOGUE.md` (SQL S1-S10, run 2026-10-01 11:44-12:30 UTC); numbers below are the UTC day 2026-09-30 unless dated otherwise.

## 1. What it is

- **Question:** The newest durable holder-book meta row of a mint, read by the holder trust reconciler to compare with the in-memory book.
- **Hashes:** 13144923561936856657
- **Caller:** st-indexer `holder_state_reader.rs:831-836` `build_meta_sql` (`solana-terminal` `origin/main` `d159c9f12`).
- **Trigger:** holder trust reconciler every 30 s, sample 32 + spenders (one statement per mint).
- **Lane / user:** background (priority 10) / `trenchers`.
- **First decision:** Keep (the read is the reconciler's purpose); fix the granularity.

## 2. Current state (production, 2026-09-30)

Representative normalised SQL (first ~600 characters; `…` = elided settings or expressions):

```sql
SELECT mint, complete, boot_epoch, toUnixTimestamp64Milli(as_of) AS as_of_ms, holders_est, last_walk_slot, armed_slot, supply_raw, supply_resolved FROM pulse.holder_book_meta WHERE mint IN (?) ORDER BY mint ASC, ver DESC LIMIT ? BY mint FORMAT RowBinary
```

| measure | value |
|---|---|
| tables | pulse.holder_book_meta |
| calls/day | 128,390 |
| rows read / call | 45,598 |
| rows read / day | 5.85 G |
| bytes read / day | 330.8 GB (0.55 % of all SELECT bytes) |
| bytes read / call | 2.6 MB |
| result rows / call | 0.58 |
| rows read per row returned | 78,802 |
| calls returning no row | 42.1 % |
| p50 / p95 / p99 | 6 / 17 / 49 ms |
| kills / exceptions | 1 Code 159 |
| hashes active on 09-30 | 1 |

**EXPLAIN indexes = 1** (run 2026-10-01 11:50-12:25 UTC on the current part layout):

- Instance: query_id 28c0ac6f…, read 45,597 rows; `WHERE mint IN ('Gojn…uVLQ') ORDER BY mint, ver DESC LIMIT 1 BY mint`.
- Plan: PrimaryKey(mint) **10/10 parts, 10/273 granules**.

## 3. Best possible

- **Verdict: GRANULARITY.** EXPLAIN 10/10 parts × 1 granule (45.6 k rows) for ≤ 1 row; the reconciler exists to compare RAM with the durable row, so it must read ClickHouse. At 512 and ≤ 3 parts: ≤ 1.5 k.
- **Expected rows/call after:** 1.5 k (today 45.6 k); expected bytes/day after ≈ 10.9 GB (rows/call × 128,390 calls × today's 57 B/row) vs 330.8 GB today.
- **Blocking unit:** T#6 point tables (holder_book_meta 512).
- **Alternatives considered:** CACHE: defeats the reconciler's purpose (it compares RAM with ClickHouse).

## 4. The change

_To be written by the unit that implements the verdict (code/DDL, parity check, flag, rollback)._

## 5. Measured after (production, dated)

| Measure | Before (2026-09-30) | After | Source |
|---|---|---|---|
| calls/day | 128,390 | | S6 |
| rows/call | 45,598 | | S6 |
| GB/day | 330.8 | | S6 |
| p95 ms | 17 | | S6 |
| Code 159/day | 1 | | S6 |

## 6. Verdict

_OPEN._

## 7. Final document update

_None yet (the catalogue line in the changelog covers Stage Q)._
