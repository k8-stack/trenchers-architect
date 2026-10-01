# Q · `counters_bound_shadow` (future shape id `counters_bound_shadow`)

**Opened:** 2026-10-01 · **Done:** — · **Verdict:** OPEN (catalogue verdict **REMOVE**: remove) · **Catalogue rank:** 24 of 49 by bytes
**Evidence:** `queries/CATALOGUE.md` (SQL S1-S10, run 2026-10-01 11:44-12:30 UTC); numbers below are the UTC day 2026-09-30 unless dated otherwise.

## 1. What it is

- **Question:** A 1 % sampled tripwire: one unbounded raw read that computes the counters both unbounded and restricted to the lifecycle bound, proving the bound drops no rows.
- **Hashes:** 4431972729542195367
- **Caller:** st-indexer `trade_backfill.rs:4332-4359` `bound_shadow_sql` / `maybe_shadow_bound` (`ch_bounds::spawn_shadow`) (`solana-terminal` `origin/main` `d159c9f12`).
- **Trigger:** 1 % sample (`CH_SHADOW_SAMPLE_PERMILLE` 10) of bounded counter rebuilds; unbounded by design.
- **Lane / user:** background (priority 10) / `trenchers`.
- **First decision:** Remove together with the bounded raw counters read it guards.

## 2. Current state (production, 2026-09-30)

Representative normalised SQL (first ~600 characters; `…` = elided settings or expressions):

```sql
SELECT toUInt64(count()) AS tx_count, toUInt64(countIf(side=?)) AS buy_count, toUInt64(countIf(side=?)) AS sell_count, toUInt64(sum(sol_amount_lamports)) AS vol_lamports, toUInt64(countIf(slot >= ? AND block_time >= toDateTime64(?..))) AS tx_count_bounded, … AS vol_lamports_bounded, toUInt64(min(slot)) AS min_slot FROM (SELECT slot, block_time, side, sol_amount_lamports FROM pulse.trades WHERE mint = ? ORDER BY slot, signature, event_index LIMIT ? BY signature, event_index) SETTINGS …, optimize_aggregation_in_order = ?, optimize_read_in_order = ?
```

| measure | value |
|---|---|
| tables | pulse.trades |
| calls/day | 172 |
| rows read / call | 19,751,901 |
| rows read / day | 3.4 G |
| bytes read / day | 219.2 GB (0.36 % of all SELECT bytes) |
| bytes read / call | 1.27 GB |
| result rows / call | 0.99 |
| rows read per row returned | 19,867,410 |
| calls returning no row | 0.0 % |
| p50 / p95 / p99 | 1217 / 3478 / 6676 ms |
| kills / exceptions | 1 Code 159 |
| hashes active on 09-30 | 1 |

**EXPLAIN indexes = 1** (run 2026-10-01 11:50-12:25 UTC on the current part layout):

- Instance: query_id 670cada9…, read 19,161,103 rows; mint QcYC…ao1 (3,875 lifetime trades), unbounded `WHERE mint = ?` with the bound as countIf legs.
- Plan: MinMax/Partition/PrimaryKey condition true, 1,677/1,677 parts, 226,148 granules → idx_mint **260/1,677 parts, 2,870 granules** (23.5 M rows).

## 3. Best possible

- **Verdict: REMOVE.** A tripwire proving that the raw-read bound drops no rows; once counters come from `mint_daily` there is no bounded raw read to prove. Unbounded plan = cohort_birth's (EXPLAIN ~2,100 granules / ~230 parts). 0 rows after.
- **Expected rows/call after:** 0 (today 19.75 M); expected bytes/day after ≈ 0.0 GB (rows/call × 172 calls × today's 64 B/row) vs 219.2 GB today.
- **Blocking unit:** Q-R1b (removed with the raw counters read).
- **Alternatives considered:** Lower the sample to 0.1 %: keeps a 22 GB/day tripwire for a read that will not exist after Q-R1b.

## 4. The change

_To be written by the unit that implements the verdict (code/DDL, parity check, flag, rollback)._

## 5. Measured after (production, dated)

| Measure | Before (2026-09-30) | After | Source |
|---|---|---|---|
| calls/day | 172 | | S6 |
| rows/call | 19,751,901 | | S6 |
| GB/day | 219.2 | | S6 |
| p95 ms | 3478 | | S6 |
| Code 159/day | 1 | | S6 |

## 6. Verdict

_OPEN._

## 7. Final document update

_None yet (the catalogue line in the changelog covers Stage Q)._
