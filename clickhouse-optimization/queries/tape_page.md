# Q · `tape_page` (future shape id `tape_page`)

**Opened:** 2026-10-01 · **Done:** — · **Verdict:** OPEN (catalogue verdict **KEY**: waits for a Stage T key/partition change) · **Catalogue rank:** 6 of 49 by bytes
**Evidence:** `queries/CATALOGUE.md` (SQL S1-S10, run 2026-10-01 11:44-12:30 UTC); numbers below are the UTC day 2026-09-30 unless dated otherwise.

## 1. What it is

- **Question:** The terminal trade tape: the newest priced trades of one mint (limit 50/200/1,000), first over 1 h, then over `TERMINAL_TRADES_WINDOW_HOURS` (72) when the first stage is short. Live trades come from the room's RAM tape; ClickHouse serves cold opens and pages.
- **Hashes:** 9667143818541094294, 10144202887536180337 (≤ 09-26 10:38, without quote/fill columns)
- **Caller:** st-indexer `terminal/trades.rs:459-525` `build_recent_trades_sql_since`; HTTP `GET /terminal/{mint}/trades` (`http_server.rs`) (`solana-terminal` `origin/main` `d159c9f12`).
- **Trigger:** per tape request that misses the room RAM tape; stage 1 = 1 h, else `TERMINAL_TRADES_WINDOW_HOURS` 72.
- **Lane / user:** interactive (priority 1) / `trenchers`.
- **First decision:** Keep; the cost is the slot-first key (the window's every granule passes the bloom for a hot mint).

## 2. Current state (production, 2026-09-30)

Representative normalised SQL (first ~600 characters; `…` = elided settings or expressions):

```sql
SELECT signature, ts, side_is_buy, trader, sol_amount, token_amount, price_sol, is_dev, slot, event_index, quote_mint, quote_amount_raw, quote_decimals, fill_sol_usd FROM ( SELECT signature, toInt64(toUnixTimestamp(toDateTime(block_time))) AS ts, slot, event_index, toUInt8(side = ?) AS side_is_buy, trader, … AS price_sol, toUInt8(trader = creator) AS is_dev, quote_mint, quote_amount_raw, quote_decimals, sol_usd AS fill_sol_usd FROM pulse.trades WHERE mint = ? AND block_time >= now() - INTERVAL ? HOUR LIMIT ? BY signature, event_index ) WHERE isFinite(price_sol) AND price_sol > ? ORDER BY ts DESC, slot DESC, event_index DESC, signature DESC LIMIT ?
```

| measure | value |
|---|---|
| tables | pulse.trades |
| calls/day | 363 |
| rows read / call | 35,484,662 |
| rows read / day | 12.88 G |
| bytes read / day | 2,033.0 GB (3.37 % of all SELECT bytes) |
| bytes read / call | 5.60 GB |
| result rows / call | 155.32 |
| rows read per row returned | 228,462 |
| calls returning no row | 2.2 % |
| p50 / p95 / p99 | 1983 / 3389 / 5006 ms |
| kills / exceptions | 8 Code 159 |
| hashes active on 09-30 | 1 |

**EXPLAIN indexes = 1** (run 2026-10-01 11:50-12:25 UTC on the current part layout):

- Instance: query_id 8d1da18b…, read 52,951,967 rows; mint 5UUH…hgH2, `block_time >= now() - INTERVAL 72 HOUR` (EXPLAIN run with the literal `block_time >= '2026-09-27 12:00:00'`).
- Plan: MinMax 59/1,675 parts, 10,219 granules → Partition 59/59 → PrimaryKey: condition true, 10,219/10,219 → idx_mint 53/59 parts, **9,541/10,219 granules** (78 M rows on today's layout).

## 3. Best possible

- **Verdict: KEY.** EXPLAIN (72 h, hot mint): 9,541 of 10,219 granules survive the bloom. Mint-first `(mint, slot, …)` + `ORDER BY slot DESC LIMIT 200` reads in key order: ≤ 1-3 granules in each of ~10-30 open-month parts ≈ 25-250 k, < 100 k typical (final doc §F target).
- **Expected rows/call after:** 100.0 k (today 35.48 M); expected bytes/day after ≈ 5.7 GB (rows/call × 363 calls × today's 158 B/row) vs 2,033.0 GB today.
- **Blocking unit:** T#16 pulse.trades mint-first re-sort.
- **Alternatives considered:** CACHE: the room RAM tape (`TAPE_CAP 500`) already serves live views; cold opens of hot mints would still need ClickHouse. BOUND to 1 h first stage already exists.

## 4. The change

_To be written by the unit that implements the verdict (code/DDL, parity check, flag, rollback)._

## 5. Measured after (production, dated)

| Measure | Before (2026-09-30) | After | Source |
|---|---|---|---|
| calls/day | 363 | | S6 |
| rows/call | 35,484,662 | | S6 |
| GB/day | 2,033.0 | | S6 |
| p95 ms | 3389 | | S6 |
| Code 159/day | 8 | | S6 |

## 6. Verdict

_OPEN._

## 7. Final document update

_None yet (the catalogue line in the changelog covers Stage Q)._
