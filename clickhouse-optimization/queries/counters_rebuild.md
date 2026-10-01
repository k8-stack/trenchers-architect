# Q · `counters_rebuild` (future shape id `counters_rebuild`)

**Opened:** 2026-10-01 · **Done:** — · **Verdict:** OPEN (catalogue verdict **ROLLUP**: serve from a rollup) · **Catalogue rank:** 1 of 49 by bytes
**Evidence:** `queries/CATALOGUE.md` (SQL S1-S10, run 2026-10-01 11:44-12:30 UTC); numbers below are the UTC day 2026-09-30 unless dated otherwise.

## 1. What it is

- **Question:** Lifetime per-mint counters (trades, buys, sells, SOL volume, fees under the current clamp model) recomputed from raw `pulse.trades` with a `LIMIT 1 BY (signature, event_index)` dedup. It is the fallback the indexer takes whenever the `mint_daily` rollup is not allowed to answer (gate closed, zero-flag off) and the post-write verify of mints written in the last hour.
- **Hashes:** 1980060604353290175 (bounded, 09-27 16:50→), 9906199482245854305 (same text ≤09-27 16:50), 9599371870107165099 (unbounded `slot <= ?` only, 09-28 01:14→09-29 18:00), 16918429976160281253, 4401459804659144601
- **Caller:** st-indexer `trade_backfill.rs:4263-4288` `raw_rebuild_counters` (SQL via `bound` + `LIMIT 1 BY signature, event_index`) (`solana-terminal` `origin/main` `d159c9f12`).
- **Trigger:** every per-mint counter rebuild the rollup refuses (`gate_closed`/`zero_flag_off`, 44.5 % of rollup answers on 09-30) and every post-write verify (`CH_SHADOW_VERIFY_POST_WRITE=1`, mints written in the last 3,600 s); driven by gap_heal and the coverage lane (30 s sweeps).
- **Lane / user:** background (priority 10) / `trenchers`.
- **First decision:** Keep the question, move the answer: the rollup already folds every leg exactly (09-29: 18,209,161 = raw; final doc B.4). The raw path should exist only as a parity job, not per rebuild.

## 2. Current state (production, 2026-09-30)

Representative normalised SQL (first ~600 characters; `…` = elided settings or expressions):

```sql
SELECT toUInt64(count()) AS tx_count, toUInt64(countIf(side=?)) AS buy_count, toUInt64(countIf(side=?)) AS sell_count, toUInt64(sum(sol_amount_lamports)) AS vol_lamports, toUInt64(sum( multiIf( fee_lamports > toUInt64(sol_amount_lamports * if(venue = ?..)), toUInt64(sol_amount_lamports * ?), fee_lamports ) + multiIf( creator_fee_lamports > toUInt64(sol_amount_lamports * if(venue = ?..)), toUInt64(sol_amount_lamports * ?), creator_fee_lamports ) )) AS fees_lamports FROM (SELECT side, sol_amount_lamports, fee_lamports, creator_fee_lamports, venue FROM pulse.trades WHERE mint = ? AND slot >= ? AND block_time >= toDateTime64(?..) AND slot <= ? ORDER BY slot, signature, event_index LIMIT ? BY signature, event_index) SETTINGS max_threads = ?, …, priority = ?, max_execution_time = ?, optimize_aggregation_in_order = ?, optimize_read_in_order = ?
```

| measure | value |
|---|---|
| tables | pulse.trades |
| calls/day | 19,892 |
| rows read / call | 8,768,447 |
| rows read / day | 174.42 G |
| bytes read / day | 22,460.7 GB (37.18 % of all SELECT bytes) |
| bytes read / call | 1.13 GB |
| result rows / call | 0.87 |
| rows read per row returned | 10,106,144 |
| calls returning no row | 0.0 % |
| p50 / p95 / p99 | 20 / 15004 / 60002 ms |
| kills / exceptions | 2,633 Code 159 |
| hashes active on 09-30 | 3 |

**EXPLAIN indexes = 1** (run 2026-10-01 11:50-12:25 UTC on the current part layout):

- Instance: 2026-09-30 11:40:30, query_id 89e75752…, read 3,699,405 rows; mint 8eoTM…moon (972 lifetime trades in mint_daily), `slot BETWEEN 451883734 AND 451953902 AND block_time >= toDateTime64(1790749092)` (a 7.8 h window).
- Plan: MinMax(block_time) 23/1,675 parts, 3,739/226,132 granules → Partition 23/23 → PrimaryKey(slot) 1/23 parts, 469/3,739 granules → Skip idx_mint 1/1 parts, **469/469 granules** (3.84 M rows; the bloom keeps every granule of the window).

## 3. Best possible

- **Verdict: ROLLUP.** `mint_daily` already holds trades/buys/sells/vol/fees per (mint, day); missing = `fees_lamports` under the current clamp model (fee tier `fee_model_current = 0`, so the rollup is refused). Read after: ≤ 2 month partitions × ≤ 3 parts × 1 granule × 1,024 = ≤ 6,144 rows (today 160 k at 8,192 granularity).
- **Expected rows/call after:** 6.0 k (today 8.77 M); expected bytes/day after ≈ 15.4 GB (rows/call × 19,892 calls × today's 129 B/row) vs 22,460.7 GB today.
- **Blocking unit:** Q-R1b mint_daily fee tier re-cut + gate retirement (then T#6 mint_daily granularity).
- **Alternatives considered:** KEY alone (T#16) would bring the raw read to ~200-330 k rows (final doc §F) and still run 20 k times/day; BOUND alone is already applied (09-29 18:00) and leaves 8.8 M rows/call because a slot window on a slot-first key reads every mint's rows in the window. The rollup wins by ~1,000x on rows and removes the 2,633 kills.

## 4. The change

_To be written by the unit that implements the verdict (code/DDL, parity check, flag, rollback)._

## 5. Measured after (production, dated)

| Measure | Before (2026-09-30) | After | Source |
|---|---|---|---|
| calls/day | 19,892 | | S6 |
| rows/call | 8,768,447 | | S6 |
| GB/day | 22,460.7 | | S6 |
| p95 ms | 15004 | | S6 |
| Code 159/day | 2,633 | | S6 |

## 6. Verdict

_OPEN._

## 7. Final document update

_None yet (the catalogue line in the changelog covers Stage Q)._
