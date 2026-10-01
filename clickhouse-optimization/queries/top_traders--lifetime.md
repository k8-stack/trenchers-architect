# Q · `top_traders_lifetime` (future shape id `top_traders`)

**Opened:** 2026-10-01 · **Done:** — · **Verdict:** OPEN (catalogue verdict **ROLLUP**: serve from a rollup) · **Catalogue rank:** 18 of 49 by bytes
**Evidence:** `queries/CATALOGUE.md` (SQL S1-S10, run 2026-10-01 11:44-12:30 UTC); numbers below are the UTC day 2026-09-30 unless dated otherwise.

## 1. What it is

- **Question:** Top traders over the mint's lifetime (phase 2 refresh) from raw trades since the create slot.
- **Hashes:** 11641764741932642024 (floored), 10649137807794576389 (unfloored, 25 calls on 09-30)
- **Caller:** st-indexer `terminal/traders.rs:1049-1140` lifetime refresh (`run_full_refresh`) (`solana-terminal` `origin/main` `d159c9f12`).
- **Trigger:** spawned on every cache-expired serve; concurrency 2, fail cooldown 300 → 21,600 s.
- **Lane / user:** interactive (priority 1) / `trenchers`.
- **First decision:** Move to `trader_pnl_daily` for mints ≤ 90 days old (its TTL); older mints keep the raw read until T#16.

## 2. Current state (production, 2026-09-30)

Representative normalised SQL (first ~600 characters; `…` = elided settings or expressions):

```sql
same select list as top_traders_7d; inner WHERE mint = ? AND trader != ? AND slot >= ? AND block_time >= toDateTime64(?..) LIMIT ? BY signature, event_index (10649137807794576389: WHERE mint = ? AND trader != ? only)
```

| measure | value |
|---|---|
| tables | pulse.trades |
| calls/day | 998 |
| rows read / call | 2,607,154 |
| rows read / day | 2.6 G |
| bytes read / day | 439.6 GB (0.73 % of all SELECT bytes) |
| bytes read / call | 440.5 MB |
| result rows / call | 2069.2 |
| rows read per row returned | 1,260 |
| calls returning no row | 0.7 % |
| p50 / p95 / p99 | 59 / 433 / 903 ms |
| kills / exceptions | 2 Code 159 |
| hashes active on 09-30 | 2 |

**EXPLAIN indexes = 1** (run 2026-10-01 11:50-12:25 UTC on the current part layout):

- Instance: query_id 7719f4d4…, read 1,945,625 rows; mint 3b5f…pump floored at `slot >= 451840057 AND block_time >= 2026-09-30 00:00`.
- Plan: MinMax 25/1,677 parts, 3,749 granules → PrimaryKey(slot) 25/25, 3,420 → idx_mint **16/25 parts, 2,199 granules** → idx_trader 2,199/2,199 (18 M rows on today's layout).

## 3. Best possible

- **Verdict: ROLLUP.** Same rollup as the 7 d arm over all days of the mint; `trader_pnl_daily` TTL is 90 d, so mints older than 90 d keep the raw read (KEY). EXPLAIN floored instance: 2,199 granules (18 M rows) for one day of a hot mint.
- **Expected rows/call after:** 50.0 k (today 2.61 M); expected bytes/day after ≈ 8.4 GB (rows/call × 998 calls × today's 169 B/row) vs 439.6 GB today.
- **Blocking unit:** Q-R2 (≤ 90 d mints; older mints wait for T#16).
- **Alternatives considered:** See top_traders_7d.

## 4. The change

_To be written by the unit that implements the verdict (code/DDL, parity check, flag, rollback)._

## 5. Measured after (production, dated)

| Measure | Before (2026-09-30) | After | Source |
|---|---|---|---|
| calls/day | 998 | | S6 |
| rows/call | 2,607,154 | | S6 |
| GB/day | 439.6 | | S6 |
| p95 ms | 433 | | S6 |
| Code 159/day | 2 | | S6 |

## 6. Verdict

_OPEN._

## 7. Final document update

_None yet (the catalogue line in the changelog covers Stage Q)._
