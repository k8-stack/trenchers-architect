# Q · `exec_fee` (future shape id `exec_fee`)

**Opened:** 2026-10-01 · **Done:** — · **Verdict:** OPEN (catalogue verdict **ROLLUP**: serve from a rollup) · **Catalogue rank:** 3 of 49 by bytes
**Evidence:** `queries/CATALOGUE.md` (SQL S1-S10, run 2026-10-01 11:44-12:30 UTC); numbers below are the UTC day 2026-09-30 unless dated otherwise.

## 1. What it is

- **Question:** Per-mint execution fee (network fee + counted tip + router fee clamped at 50 %/10 M lamports) summed over raw trades with a per-(signature, event_index) dedup that keeps the largest fee row. Run inside the counter rebuild for every corrected card; there is no rollup door for it (`trade_backfill.rs:3939-3942`).
- **Hashes:** 11405674566686903450 (bounded), 4173943633693313223 (unbounded, 09-28 01:14 → 09-29 17:59)
- **Caller:** st-indexer `trade_backfill.rs:3996-4041` `rebuild_exec_fees_sql_bounded`, run from `rebuild_counters_inner` (`:4836` on the shape branch) (`solana-terminal` `origin/main` `d159c9f12`).
- **Trigger:** once per corrected card with complete coverage, inside the counter rebuild (same drivers as counters_rebuild); no rollup door.
- **Lane / user:** background (priority 10) / `trenchers`.
- **First decision:** Move to the rollup (a new `mint_daily` column).

## 2. Current state (production, 2026-09-30)

Representative normalised SQL (first ~600 characters; `…` = elided settings or expressions):

```sql
SELECT toUInt64(sum( toUInt128(network_fee_lamports) + toUInt128(counted_tip_lamports) + intDiv(toUInt128(if(toUInt128(router_fee_gross_lamports) * ? > toUInt128(sol_amount_lamports) * ? AND sol_amount_lamports > ?.., router_fee_gross_lamports)) * ? + ?..) )) AS exec_fee_lamports, toUInt8(sum(…) > toUInt128(?)) AS overflowed FROM (SELECT slot, signature, event_index, sol_amount_lamports, network_fee_lamports, counted_tip_lamports, router_fee_gross_lamports FROM pulse.trades WHERE mint = ? AND slot >= ? AND block_time >= toDateTime64(?..) ORDER BY signature, event_index, (toUInt128(network_fee_lamports) + toUInt128(counted_tip_lamports) + toUInt128(router_fee_gross_lamports)) DESC, slot LIMIT ? BY signature, event_index) SETTINGS …
```

| measure | value |
|---|---|
| tables | pulse.trades |
| calls/day | 26,290 |
| rows read / call | 1,310,044 |
| rows read / day | 34.44 G |
| bytes read / day | 3,536.5 GB (5.85 % of all SELECT bytes) |
| bytes read / call | 134.5 MB |
| result rows / call | 1 |
| rows read per row returned | 1,314,143 |
| calls returning no row | 0.0 % |
| p50 / p95 / p99 | 9 / 309 / 7639 ms |
| kills / exceptions | 82 Code 159 |
| hashes active on 09-30 | 1 |

**EXPLAIN indexes = 1** (run 2026-10-01 11:50-12:25 UTC on the current part layout):

- Instance: query_id 1d2b9bb4…, read 1,073,718 rows; mint ARyG…ccR7 (652 lifetime trades), `slot >= 448792479 AND block_time >= toDateTime64(1789922927)` (since 09-20).
- Plan: MinMax 116/1,677 parts, 25,850 granules → Partition 116/116 → PrimaryKey(slot) 116/116 parts, 25,329 granules → idx_mint 23/116 parts, **184/25,329 granules** (1.5 M rows).

## 3. Best possible

- **Verdict: ROLLUP.** Missing column: per-(mint, day) `exec_fee_lamports` = Σ network_fee + counted_tip + clamped router fee, de-duplicated per (signature, event_index) by max, plus an overflow flag. Read after ≤ 6,144 rows as counters. 7-day history proves the BOUND lever already used: 27.6 TB/day (unbounded, 09-28/29) → 3.5 TB/day (bounded, 09-30).
- **Expected rows/call after:** 6.0 k (today 1.31 M); expected bytes/day after ≈ 16.2 GB (rows/call × 26,290 calls × today's 103 B/row) vs 3,536.5 GB today.
- **Blocking unit:** Q-R1b mint_daily `exec_fee_lamports` column.
- **Alternatives considered:** KEY: ~25-250 k rows/call on a mint-first key (window-dependent) at 26 k calls/day; the rollup reads ≤ 6 k and needs no raw path.

## 4. The change

_To be written by the unit that implements the verdict (code/DDL, parity check, flag, rollback)._

## 5. Measured after (production, dated)

| Measure | Before (2026-09-30) | After | Source |
|---|---|---|---|
| calls/day | 26,290 | | S6 |
| rows/call | 1,310,044 | | S6 |
| GB/day | 3,536.5 | | S6 |
| p95 ms | 309 | | S6 |
| Code 159/day | 82 | | S6 |

## 6. Verdict

_OPEN._

## 7. Final document update

_None yet (the catalogue line in the changelog covers Stage Q)._
