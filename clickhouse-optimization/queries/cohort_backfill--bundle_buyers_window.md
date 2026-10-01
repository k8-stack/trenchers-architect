# Q · `bundle_buyers_window` (future shape id `cohort_backfill`)

**Opened:** 2026-10-01 · **Done:** — · **Verdict:** OPEN (catalogue verdict **BOUND**: add a bound) · **Catalogue rank:** 8 of 49 by bytes
**Evidence:** `queries/CATALOGUE.md` (SQL S1-S10, run 2026-10-01 11:44-12:30 UTC); numbers below are the UTC day 2026-09-30 unless dated otherwise.

## 1. What it is

- **Question:** Bundle detection for a mint's birth window: per slot, the distinct buyers when ≥ N signatures landed in the slot, over priced trades plus the dust/exotic-quote quarantine (`trades_unpriced`).
- **Hashes:** 11105056517820972097
- **Caller:** st-indexer `cohort_backfill.rs:1003-1034` `ch_bundle_blocks_sql` (run by `run_bundle_scan`, stamped `cohort_backfill`; the `buyers_window` id exists but is unused) (`solana-terminal` `origin/main` `d159c9f12`).
- **Trigger:** cohort sweep 30 s, budget 40 mints; one call per mint's birth window (≤ 27,000 slots).
- **Lane / user:** background (priority 10) / `trenchers`.
- **First decision:** Keep; bound the quarantine leg.

## 2. Current state (production, 2026-09-30)

Representative normalised SQL (first ~600 characters; `…` = elided settings or expressions):

```sql
SELECT groupUniqArrayIf(trader, side = ? AND trader != ?) AS buyers FROM (SELECT slot, signature, trader, side FROM pulse.trades WHERE mint = ? AND slot >= ? AND slot <= ? UNION ALL SELECT slot, signature, trader, side FROM pulse.trades_unpriced WHERE reason IN (?..) AND mint = ? AND slot >= ? AND slot <= ? AND venue NOT IN (?..)) GROUP BY slot HAVING uniqExact(signature) >= ? AND notEmpty(buyers) SETTINGS …
```

| measure | value |
|---|---|
| tables | pulse.trades, pulse.trades_unpriced |
| calls/day | 16,683 |
| rows read / call | 1,275,163 |
| rows read / day | 21.27 G |
| bytes read / day | 1,463.3 GB (2.42 % of all SELECT bytes) |
| bytes read / call | 87.7 MB |
| result rows / call | 18.32 |
| rows read per row returned | 69,603 |
| calls returning no row | 60.8 % |
| p50 / p95 / p99 | 176 / 708 / 1528 ms |
| kills / exceptions | 0 |
| hashes active on 09-30 | 1 |

**EXPLAIN indexes = 1** (run 2026-10-01 11:50-12:25 UTC on the current part layout):

- Instance: query_id 50e15a8d…, read 1,275,153 rows; mint 4Stp…TFwy, `slot BETWEEN 438515144 AND 438542144` on both legs.
- Plan: trades: PrimaryKey(slot) 3/1,678 parts, 425 granules → idx_mint 2/3 parts, **26 granules**; trades_unpriced: PrimaryKey(reason, mint, slot) **104/113 parts, 176/3,980 granules** (no partition pruning: no block_time predicate).

## 3. Best possible

- **Verdict: BOUND.** EXPLAIN: trades leg 26 granules (213 k, slot-first key bounded by the slot window), trades_unpriced leg 176 granules (1.44 M) in 104 of 113 parts because its key is (reason, mint, slot) with day partitions and no time bound. Adding `block_time` between the window ends prunes the unpriced leg to 1-2 day partitions (~5 granules, ~41 k) → ~250 k/call (5x); after T#16 + unpriced re-key ~20-50 k.
- **Expected rows/call after:** 250.0 k (today 1.28 M); expected bytes/day after ≈ 286.9 GB (rows/call × 16,683 calls × today's 69 B/row) vs 1,463.3 GB today.
- **Blocking unit:** Q-B1 (block_time bound on the trades_unpriced leg) → T#16 / trades_unpriced key.
- **Alternatives considered:** KEY on `trades_unpriced` (mint-first instead of reason-first, inventory #7) gives the same pruning without the bound; the bound needs no DDL.

## 4. The change

_To be written by the unit that implements the verdict (code/DDL, parity check, flag, rollback)._

## 5. Measured after (production, dated)

| Measure | Before (2026-09-30) | After | Source |
|---|---|---|---|
| calls/day | 16,683 | | S6 |
| rows/call | 1,275,163 | | S6 |
| GB/day | 1,463.3 | | S6 |
| p95 ms | 708 | | S6 |
| Code 159/day | 0 | | S6 |

## 6. Verdict

_OPEN._

## 7. Final document update

_None yet (the catalogue line in the changelog covers Stage Q)._
