# Q · `kol_day_chunk` (future shape id `api_kol_frontier`)

**Opened:** 2026-10-01 · **Done:** — · **Verdict:** OPEN (catalogue verdict **ROLLUP**: serve from a rollup) · **Catalogue rank:** 25 of 49 by bytes
**Evidence:** `queries/CATALOGUE.md` (SQL S1-S10, run 2026-10-01 11:44-12:30 UTC); numbers below are the UTC day 2026-09-30 unless dated otherwise.

## 1. What it is

- **Question:** KOL leaderboard ingest (st-api): per KOL wallet and mint, buy/sell SOL and tokens for one UTC day, sealed into Redis day chunks.
- **Hashes:** 2664981656471057576
- **Caller:** st-api `providers/kol_leaderboard.rs:302-322` `build_day_chunk_sql` (raw HTTP) (`solana-terminal` `origin/main` `d159c9f12`).
- **Trigger:** leader every 600 s (`KOL_LEADERBOARD_REFRESH_SECS`, `:88`); steady state 1-2 day chunks per run, 30 on a registry change.
- **Lane / user:** unlaned / `trenchers`.
- **First decision:** Move to `trader_pnl_daily` with a trader-first projection.

## 2. Current state (production, 2026-09-30)

Representative normalised SQL (first ~600 characters; `…` = elided settings or expressions):

```sql
SELECT trader, mint, sumIf(sol_amount_lamports, side = ?) AS buy_sol, sumIf(sol_amount_lamports, side = ?) AS sell_sol, sumIf(token_amount_raw, side = ?) AS buy_tok, sumIf(token_amount_raw, side = ?) AS sell_tok FROM pulse.trades PREWHERE trader IN (?..) WHERE block_time >= toDateTime(?..) AND block_time < toDateTime(?..) GROUP BY trader, mint SETTINGS max_threads = 1, spill 250 MB, max_memory_usage = 500 MB, max_execution_time = 120
```

| measure | value |
|---|---|
| tables | pulse.trades |
| calls/day | 151 |
| rows read / call | 9,884,149 |
| rows read / day | 1.49 G |
| bytes read / day | 172.1 GB (0.28 % of all SELECT bytes) |
| bytes read / call | 1.14 GB |
| result rows / call | 1634.99 |
| rows read per row returned | 6,045 |
| calls returning no row | 0.0 % |
| p50 / p95 / p99 | 1572 / 5009 / 7045 ms |
| kills / exceptions | 0 |
| hashes active on 09-30 | 1 |

**EXPLAIN indexes = 1** (run 2026-10-01 11:50-12:25 UTC on the current part layout):

- Instance: query_id b4f97644…, read 9,823,884 rows, 1,635 result rows; `PREWHERE trader IN (109 KOL wallets) WHERE block_time` in [2026-09-30, 2026-10-01).
- Plan: MinMax/Partition 14/1,679 parts, 2,632 granules → PrimaryKey: condition true → idx_trader **14/14 parts, 2,627/2,632 granules** (109 wallets hit every granule of the day).

## 3. Best possible

- **Verdict: ROLLUP.** `trader IN (~109 KOLs)` over one day partition: EXPLAIN idx_trader keeps 2,627 of 2,632 granules (the whole day). `trader_pnl_daily` has every summed column (buy/sell lamports and raw tokens); with a trader-first projection: ~109 traders × their (mint, day) rows (1,635 result rows) ≈ 1-3 granules per part ≈ 10-50 k.
- **Expected rows/call after:** 50.0 k (today 9.88 M); expected bytes/day after ≈ 0.9 GB (rows/call × 151 calls × today's 116 B/row) vs 172.1 GB today.
- **Blocking unit:** T#17 trader_pnl_daily `p_by_trader` projection (+ Q-R2).
- **Alternatives considered:** Bloom on `trader`: measured useless at 109 wallets (2,627/2,632 granules).

## 4. The change

_To be written by the unit that implements the verdict (code/DDL, parity check, flag, rollback)._

## 5. Measured after (production, dated)

| Measure | Before (2026-09-30) | After | Source |
|---|---|---|---|
| calls/day | 151 | | S6 |
| rows/call | 9,884,149 | | S6 |
| GB/day | 172.1 | | S6 |
| p95 ms | 5009 | | S6 |
| Code 159/day | 0 | | S6 |

## 6. Verdict

_OPEN._

## 7. Final document update

_None yet (the catalogue line in the changelog covers Stage Q)._
