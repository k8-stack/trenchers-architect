# Q · `candle_repair_raw_rows` (future shape id `candle_repair`)

**Opened:** 2026-10-01 · **Done:** — · **Verdict:** OPEN (catalogue verdict **KEY**: waits for a Stage T key/partition change) · **Catalogue rank:** 11 of 49 by bytes
**Evidence:** `queries/CATALOGUE.md` (SQL S1-S10, run 2026-10-01 11:44-12:30 UTC); numbers below are the UTC day 2026-09-30 unless dated otherwise.

## 1. What it is

- **Question:** The raw side's physical row count for a repair batch's day (no FINAL, no dedup), to detect replays the dedup hides.
- **Hashes:** 5121043846851595349
- **Caller:** st-indexer `candle_repair.rs:591` `raw_rows_sql` (`solana-terminal` `origin/main` `d159c9f12`).
- **Trigger:** with every raw_counts verification (874/day, same batches).
- **Lane / user:** background (priority 10) / `trenchers`.
- **First decision:** Keep while candle repair exists (Stage C may retire it); cost is the slot-first key.

## 2. Current state (production, 2026-09-30)

Representative normalised SQL (first ~600 characters; `…` = elided settings or expressions):

```sql
SELECT toUInt64(count()) FROM pulse.trades WHERE mint IN (?..) AND toYYYYMMDD(block_time) = ? FORMAT RowBinary
```

| measure | value |
|---|---|
| tables | pulse.trades |
| calls/day | 874 |
| rows read / call | 19,086,450 |
| rows read / day | 16.68 G |
| bytes read / day | 1,014.7 GB (1.68 % of all SELECT bytes) |
| bytes read / call | 1.16 GB |
| result rows / call | 1 |
| rows read per row returned | 19,086,450 |
| calls returning no row | 0.0 % |
| p50 / p95 / p99 | 769 / 962 / 1256 ms |
| kills / exceptions | 0 |
| hashes active on 09-30 | 1 |

**EXPLAIN indexes = 1** (run 2026-10-01 11:50-12:25 UTC on the current part layout):

- Instance: query_id 44a91273…, read 18,209,139 rows; 32 adjacent mints `2hjC…`..`314h…`, `toYYYYMMDD(block_time) = 20260929`.
- Plan: MinMax/Partition 15/1,680 parts, 2,327 granules → PrimaryKey condition true → idx_mint 14/15 parts, **2,326/2,327 granules** (the whole day partition).

## 3. Best possible

- **Verdict: KEY.** `count()` for 32 mints in one day partition: the 32 mints hit every granule of the day (bloom useless, see raw_counts EXPLAIN), so 19.1 M rows = the whole partition. Mint-first: the batch is an alphabetical run of mints → 1 key range per part → ~1-3 granules × ~20 parts ≈ 0.2-0.5 M.
- **Expected rows/call after:** 500.0 k (today 19.09 M); expected bytes/day after ≈ 26.6 GB (rows/call × 874 calls × today's 61 B/row) vs 1,014.7 GB today.
- **Blocking unit:** T#16 pulse.trades (superseded by C#14).
- **Alternatives considered:** FIX-CALLER (count the batch's rows from the same FINAL-free source in one statement with raw_counts) halves the calls; still a full partition per call until the key changes.

## 4. The change

_To be written by the unit that implements the verdict (code/DDL, parity check, flag, rollback)._

## 5. Measured after (production, dated)

| Measure | Before (2026-09-30) | After | Source |
|---|---|---|---|
| calls/day | 874 | | S6 |
| rows/call | 19,086,450 | | S6 |
| GB/day | 1,014.7 | | S6 |
| p95 ms | 962 | | S6 |
| Code 159/day | 0 | | S6 |

## 6. Verdict

_OPEN._

## 7. Final document update

_None yet (the catalogue line in the changelog covers Stage Q)._
