# T-trader_pnl_daily · `pulse.trader_pnl_daily`

**Opened:** 2026-10-01 · **Done:** — · **Verdict:** OPEN (Stage I inventoried; schema review in Stage S, change in Stage T)
**Evidence:** `tables/INVENTORY.md` (method, exact SQL, window). Numbers below are from those queries, run 2026-10-01 09:54-10:12 UTC as `ops_mcp_ro`.

## 1. What it is

**Purpose.** Per (mint, trader, day) buy/sell sums for trader PnL and pro-trader views, fed by an MV from trades; 90-day TTL.

**Writer.** MV `trader_pnl_daily_mv` FROM pulse.trades (every trades insert). Cadence measured: 0 INSERT/day, 19,082 new parts/day.

**Readers (code, `solana-terminal` origin/main `d159c9f12`, outside `#[cfg(test)]` modules; max 5 files):**
  - `st-indexer/src/pro_trader_reconciler.rs`:597,720,2391
  - `st-indexer/src/trader_pnl_backfill.rs`:448
  - `st-indexer/src/terminal/traders.rs`:325,2886,3154

**Readers (production).** 8 SELECT/day touch it (first table in 8), 4 normalized families, 58,135,826 rows read per call for 25236.25 result rows.

**First decision: REDESIGN.** #5: 8 reads/day each scanning 58 M rows (p95 133 s) because readers group by trader on a (mint, trader, day) key; `trader` 57 % of column bytes at 1.06x; 19 k parts/day for 8 reads

## 2. Current state (production, 2026-10-01)

DDL (`system.tables.create_table_query` on prod, 2026-10-01 ~09:55 UTC):

```sql
CREATE TABLE pulse.trader_pnl_daily
(
    `mint` String,
    `trader` String,
    `day` Date,
    `buy_lamports` SimpleAggregateFunction(sum, UInt64),
    `sell_lamports` SimpleAggregateFunction(sum, UInt64),
    `buy_tokens_raw` SimpleAggregateFunction(sum, UInt64),
    `sell_tokens_raw` SimpleAggregateFunction(sum, UInt64),
    `buys` SimpleAggregateFunction(sum, UInt64),
    `sells` SimpleAggregateFunction(sum, UInt64),
    `first_trade` SimpleAggregateFunction(min, DateTime),
    `last_trade` SimpleAggregateFunction(max, DateTime)
)
ENGINE = AggregatingMergeTree
PARTITION BY toYYYYMM(day)
ORDER BY (mint, trader, day)
TTL day + toIntervalDay(90)
SETTINGS index_granularity = 8192, non_replicated_deduplication_window = 1000
```

Storage:

| measure | value |
|---|---|
| rows | 150,951,622 |
| bytes on disk | 10,798.7 MiB |
| compression (uncompressed / compressed, data) | 1.97x |
| active / inactive parts | 30 / 125 |
| partitions | 3 (max 12 active parts in one partition) |
| growth (ops.ch_storage_snapshot 09-24 09:00 → 10-01 09:00, per day) | 3,786,114 rows, 272.5 MiB |

Writes (trailing 24 h to 2026-10-01 ~09:55 UTC):

| measure | value |
|---|---|
| INSERT statements (query_log, target = this table) | 0 |
| NewPart (part_log) / rows / MB | 19,082 / 17,504,940 / 1,363.3 MB |
| MergeParts bytes written | 6,367.4 MB |
| merge write amplification (merged / inserted bytes) | 4.7x |
| MutatePart (part_log) | 0 |
| ALTER / DELETE / DROP statements | 0 |

Reads (SELECT, trailing 24 h; attributed when this table is `tables[1]`; "any" counts every SELECT that touches it):

| measure | value |
|---|---|
| calls (first table) / calls (any position) | 8 / 8 |
| killed (Code 159) | 0 |
| bytes read | 65.9 GB |
| rows read per call (mean) | 58,135,826 |
| result rows per call (mean) | 25236.25 |
| p95 duration | 132,902 ms |
| distinct normalized query families | 4 |

p50/p99, per-family rows, and `EXPLAIN indexes = 1` for the dominant shape: **Stage Q** (`queries/CATALOGUE.md`); not run in Stage I.

Columns:

| column | type | codec | compressed | uncompressed | ratio | % of table |
|---|---|---|---|---|---|---|
| `mint` | `String` | none (LZ4 default) | 160.7 MiB | 6,458.8 MiB | 40.18x | 1.5 % |
| `trader` | `String` | none (LZ4 default) | 6,105.6 MiB | 6,466.4 MiB | 1.06x | 56.6 % |
| `day` | `Date` | none (LZ4 default) | 47.2 MiB | 287.8 MiB | 6.09x | 0.4 % |
| `buy_lamports` | `SimpleAggregateFunction(sum, UInt64)` | none (LZ4 default) | 657.8 MiB | 1,151.2 MiB | 1.75x | 6.1 % |
| `sell_lamports` | `SimpleAggregateFunction(sum, UInt64)` | none (LZ4 default) | 715.8 MiB | 1,151.2 MiB | 1.61x | 6.6 % |
| `buy_tokens_raw` | `SimpleAggregateFunction(sum, UInt64)` | none (LZ4 default) | 899.9 MiB | 1,151.2 MiB | 1.28x | 8.3 % |
| `sell_tokens_raw` | `SimpleAggregateFunction(sum, UInt64)` | none (LZ4 default) | 837.9 MiB | 1,151.2 MiB | 1.37x | 7.8 % |
| `buys` | `SimpleAggregateFunction(sum, UInt64)` | none (LZ4 default) | 231.1 MiB | 1,151.2 MiB | 4.98x | 2.1 % |
| `sells` | `SimpleAggregateFunction(sum, UInt64)` | none (LZ4 default) | 228.1 MiB | 1,151.2 MiB | 5.05x | 2.1 % |
| `first_trade` | `SimpleAggregateFunction(min, DateTime)` | none (LZ4 default) | 452.5 MiB | 575.6 MiB | 1.27x | 4.2 % |
| `last_trade` | `SimpleAggregateFunction(max, DateTime)` | none (LZ4 default) | 456.0 MiB | 575.6 MiB | 1.26x | 4.2 % |
| **total (columns)** | | | **10,792.6 MiB** | **21,271.3 MiB** | **1.97x** | 100 % |

Source: `system.columns` (compressed/uncompressed over active parts); % = share of the summed column bytes (marks, primary index and skip indexes are outside this sum).

## 3. Best possible
Stage S (schema checklist answered column by column → target DDL in `tables/SCHEMA.md`).

## 4. The change
Stage T.

## 5. Measured after (production, dated)
Stage T.

## 6. Verdict
Stage T.

## 7. Final document update
Stage T.
