# Q · `top_traders_7d` (future shape id `top_traders`)

**Opened:** 2026-10-01 · **Done:** — · **Verdict:** OPEN (catalogue verdict **ROLLUP**: serve from a rollup) · **Catalogue rank:** 16 of 49 by bytes
**Evidence:** `queries/CATALOGUE.md` (SQL S1-S10, run 2026-10-01 11:44-12:30 UTC); numbers below are the UTC day 2026-09-30 unless dated otherwise.

## 1. What it is

- **Question:** Top traders of a mint over 7 days for `/top-traders` and the holders tab (phase 1), aggregated from raw trades.
- **Hashes:** 12387632361329935540
- **Caller:** st-indexer `terminal/traders.rs:545-583` `build_trader_agg_sql_inner` (7 d arm) (`solana-terminal` `origin/main` `d159c9f12`).
- **Trigger:** HTTP `/terminal/{mint}/top-traders` and `/holders` on an in-process cache miss (20 s, 512 mints).
- **Lane / user:** interactive (priority 1) / `trenchers`.
- **First decision:** Move to `trader_pnl_daily` (the rollup arm exists and is disabled).

## 2. Current state (production, 2026-09-30)

Representative normalised SQL (first ~600 characters; `…` = elided settings or expressions):

```sql
SELECT trader, sumIf(sol_amount_lamports, side = ?) / ? AS bought_sol, sumIf(sol_amount_lamports, side = ?) / ? AS sold_sol, sumIf(token_ui, side = ?) AS bought_tokens, sumIf(token_ui, side = ?) AS sold_tokens, countIf(side = ?) AS buy_count, countIf(side = ?) AS sell_count, toInt64(toUnixTimestamp(toDateTime(min(block_time)))) AS first_ts, toInt64(toUnixTimestamp(toDateTime(max(block_time)))) AS last_ts, if(…) AS realized_pnl_sol FROM ( SELECT trader, side, sol_amount_lamports, token_amount_raw / pow(?, if(token_decimals = ?, …, token_decimals)) AS token_ui, block_time FROM pulse.trades WHERE mint = ? AND trader != ? AND block_time >= now() - INTERVAL ? DAY LIMIT ? BY signature, event_index ) GROUP BY trader SETTINGS …
```

| measure | value |
|---|---|
| tables | pulse.trades |
| calls/day | 1,022 |
| rows read / call | 4,032,240 |
| rows read / day | 4.12 G |
| bytes read / day | 617.6 GB (1.02 % of all SELECT bytes) |
| bytes read / call | 604.3 MB |
| result rows / call | 2033.35 |
| rows read per row returned | 1,983 |
| calls returning no row | 1.2 % |
| p50 / p95 / p99 | 100 / 1067 / 8005 ms |
| kills / exceptions | 18 Code 159, 2 Code 210 |
| hashes active on 09-30 | 1 |

**EXPLAIN indexes = 1** (run 2026-10-01 11:50-12:25 UTC on the current part layout):

- Instance: query_id 223e24fc…, read 3,357,340 rows; mint 3b5f…pump, `trader != '' AND block_time >= now() - INTERVAL 7 DAY` (EXPLAIN with the literal 2026-09-23 12:00).
- Plan: MinMax 95/1,680 parts, 19,419 granules → Partition 95/95 → PrimaryKey: condition true → idx_mint 39/95 parts, **2,356 granules** → idx_trader 2,356/2,356 (19 M rows on today's layout).

## 3. Best possible

- **Verdict: ROLLUP.** `trader_pnl_daily` (mint, trader, day) holds buy/sell lamports, raw tokens, counts, first/last trade: every output column; token UI = raw / 10^decimals of the mint (constant). No column missing; the blocker is the admissibility rule. EXPLAIN: 2,356 granules (19 M rows) today; rollup: ≤ 2 partitions × ≤ 3 parts × 1-3 granules × 8,192 ≈ 25-150 k (2,033 result rows ≈ 14 k rollup rows).
- **Expected rows/call after:** 50.0 k (today 4.03 M); expected bytes/day after ≈ 7.7 GB (rows/call × 1,022 calls × today's 150 B/row) vs 617.6 GB today.
- **Blocking unit:** Q-R2 trader_pnl_daily read path (rollup arm `traders.rs:290-331` is dead: `has_token_decimal_provenance=false`).
- **Alternatives considered:** KEY: 2,356 granules → ~10-30 granules on a mint-first key, still per request; the rollup already holds the per-trader-day sums.

## 4. The change

_To be written by the unit that implements the verdict (code/DDL, parity check, flag, rollback)._

## 5. Measured after (production, dated)

| Measure | Before (2026-09-30) | After | Source |
|---|---|---|---|
| calls/day | 1,022 | | S6 |
| rows/call | 4,032,240 | | S6 |
| GB/day | 617.6 | | S6 |
| p95 ms | 1067 | | S6 |
| Code 159/day | 18 | | S6 |

## 6. Verdict

_OPEN._

## 7. Final document update

_None yet (the catalogue line in the changelog covers Stage Q)._
