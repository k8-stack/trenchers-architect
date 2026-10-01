# T-candles_1s · `pulse.candles_1s`

**Opened:** 2026-10-01 · **Done:** — · **Verdict:** OPEN (Stage I inventoried; schema review in Stage S, change in Stage T)
**Evidence:** `tables/INVENTORY.md` (method, exact SQL, window). Numbers below are from those queries, run 2026-10-01 09:54-10:12 UTC as `ops_mcp_ro`.

## 1. What it is

**Purpose.** 1-second OHLCV candles (AggregatingMergeTree states), fed by an MV from every trades insert; serves 1 s - 15 s chart resolutions and feeds candles_1m and mint_price_summary.

**Writer.** MV `candles_1s_mv` FROM pulse.trades (every trades insert); repair re-fold `INSERT INTO … SELECT` candle_repair.rs:526 after the DELETE at :558. Cadence measured: 287 INSERT/day, 19,369 new parts/day.

**Readers (code, `solana-terminal` origin/main `d159c9f12`, outside `#[cfg(test)]` modules; max 5 files):**
  - `st-indexer/src/consistency_jobs.rs`:601
  - `st-indexer/src/mint_price_summary_backfill.rs`:115,151
  - `st-indexer/src/persistence/clickhouse.rs`:6588,7165,26079,26137
  - `st-indexer/src/terminal/candles.rs`:642

**Readers (production).** 57,123 SELECT/day touch it (first table in 57,017), 9 normalized families, 21,931 rows read per call for 35.03 result rows.

**First decision: REDESIGN.** #7/#4: 287 lightweight DELETEs/day → 48,233 MutatePart/day and 822 inactive vs 173 active parts; agg-state columns uncompressed (open/close 1.30x, high/low/vol ~1.00x)

## 2. Current state (production, 2026-10-01)

DDL (`system.tables.create_table_query` on prod, 2026-10-01 ~09:55 UTC):

```sql
CREATE TABLE pulse.candles_1s
(
    `mint` String,
    `ts` DateTime CODEC(DoubleDelta, ZSTD(1)),
    `open` AggregateFunction(argMin, Float64, Tuple(UInt64, Int32)),
    `high` SimpleAggregateFunction(max, Float64),
    `low` SimpleAggregateFunction(min, Float64),
    `close` AggregateFunction(argMax, Float64, Tuple(UInt64, Int32)),
    `vol_sol` SimpleAggregateFunction(sum, Float64),
    `vol_token` SimpleAggregateFunction(sum, Float64),
    `trades` SimpleAggregateFunction(sum, UInt64),
    `buys` SimpleAggregateFunction(sum, UInt64),
    `sells` SimpleAggregateFunction(sum, UInt64)
)
ENGINE = AggregatingMergeTree
PARTITION BY toYYYYMMDD(ts)
ORDER BY (mint, ts)
TTL ts + toIntervalDay(30)
SETTINGS index_granularity = 8192, ttl_only_drop_parts = 1, non_replicated_deduplication_window = 1000
```

Storage:

| measure | value |
|---|---|
| rows | 207,116,317 |
| bytes on disk | 14,133.1 MiB |
| compression (uncompressed / compressed, data) | 2.08x |
| active / inactive parts | 173 / 822 |
| partitions | 32 (max 11 active parts in one partition) |
| growth (ops.ch_storage_snapshot 09-24 09:00 → 10-01 09:00, per day) | 1,645,881 rows, 109.5 MiB |

Writes (trailing 24 h to 2026-10-01 ~09:55 UTC):

| measure | value |
|---|---|
| INSERT statements (query_log, target = this table) | 287 |
| NewPart (part_log) / rows / MB | 19,369 / 35,745,594 / 2,665.4 MB |
| MergeParts bytes written | 7,091.5 MB |
| merge write amplification (merged / inserted bytes) | 2.7x |
| MutatePart (part_log) | 48,233 |
| ALTER / DELETE / DROP statements | 287 DELETE |

Reads (SELECT, trailing 24 h; attributed when this table is `tables[1]`; "any" counts every SELECT that touches it):

| measure | value |
|---|---|
| calls (first table) / calls (any position) | 57,017 / 57,123 |
| killed (Code 159) | 0 |
| bytes read | 155.3 GB |
| rows read per call (mean) | 21,931 |
| result rows per call (mean) | 35.03 |
| p95 duration | 35 ms |
| distinct normalized query families | 9 |

p50/p99, per-family rows, and `EXPLAIN indexes = 1` for the dominant shape: **Stage Q** (`queries/CATALOGUE.md`); not run in Stage I.

Columns:

| column | type | codec | compressed | uncompressed | ratio | % of table |
|---|---|---|---|---|---|---|
| `mint` | `String` | none (LZ4 default) | 146.5 MiB | 8,836.8 MiB | 60.33x | 1.0 % |
| `ts` | `DateTime` | CODEC(DoubleDelta, ZSTD(1)) | 113.6 MiB | 788.8 MiB | 6.94x | 0.8 % |
| `open` | `AggregateFunction(argMin, Float64, Tuple(UInt64, Int32))` | none (LZ4 default) | 3,325.0 MiB | 4,326.5 MiB | 1.30x | 23.6 % |
| `high` | `SimpleAggregateFunction(max, Float64)` | none (LZ4 default) | 1,571.4 MiB | 1,577.7 MiB | 1.00x | 11.1 % |
| `low` | `SimpleAggregateFunction(min, Float64)` | none (LZ4 default) | 1,569.5 MiB | 1,577.7 MiB | 1.01x | 11.1 % |
| `close` | `AggregateFunction(argMax, Float64, Tuple(UInt64, Int32))` | none (LZ4 default) | 3,327.4 MiB | 4,326.5 MiB | 1.30x | 23.6 % |
| `vol_sol` | `SimpleAggregateFunction(sum, Float64)` | none (LZ4 default) | 1,533.0 MiB | 1,577.7 MiB | 1.03x | 10.9 % |
| `vol_token` | `SimpleAggregateFunction(sum, Float64)` | none (LZ4 default) | 1,563.5 MiB | 1,577.7 MiB | 1.01x | 11.1 % |
| `trades` | `SimpleAggregateFunction(sum, UInt64)` | none (LZ4 default) | 298.2 MiB | 1,577.7 MiB | 5.29x | 2.1 % |
| `buys` | `SimpleAggregateFunction(sum, UInt64)` | none (LZ4 default) | 347.8 MiB | 1,577.7 MiB | 4.54x | 2.5 % |
| `sells` | `SimpleAggregateFunction(sum, UInt64)` | none (LZ4 default) | 312.0 MiB | 1,577.7 MiB | 5.06x | 2.2 % |
| **total (columns)** | | | **14,107.9 MiB** | **29,322.3 MiB** | **2.08x** | 100 % |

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
