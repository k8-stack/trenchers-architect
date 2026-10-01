# T-candles_1m · `pulse.candles_1m`

**Opened:** 2026-10-01 · **Done:** — · **Verdict:** OPEN (Stage I inventoried; schema review in Stage S, change in Stage T)
**Evidence:** `tables/INVENTORY.md` (method, exact SQL, window). Numbers below are from those queries, run 2026-10-01 09:54-10:12 UTC as `ops_mcp_ro`.

## 1. What it is

**Purpose.** 1-minute candles chained from candles_1s by MV; serves 1 m - 1 d chart resolutions by folding at read; 365-day TTL.

**Writer.** MV `candles_1m_mv` FROM pulse.candles_1s; re-seed via `candles_1m_backfill_null` candle_backfill.rs:485 (+ DROP PARTITION); repair candle_repair.rs:526/558. Cadence measured: 81 INSERT/day, 19,571 new parts/day.

**Readers (code, `solana-terminal` origin/main `d159c9f12`, outside `#[cfg(test)]` modules; max 5 files):**
  - `st-indexer/src/terminal/candles.rs`:689
  - `st-indexer/src/quote_scale_repair/graduate.rs`:932

**Readers (production).** 10,338 SELECT/day touch it (first table in 10,334), 24 normalized families, 394,862 rows read per call for 496.39 result rows.

**First decision: REDESIGN.** #6/#7: 366 day partitions → 395 k rows/call (1 h/1 d charts ~690 k); 287 DELETEs/day → 181,976 MutatePart/day, 2,714 inactive parts

## 2. Current state (production, 2026-10-01)

DDL (`system.tables.create_table_query` on prod, 2026-10-01 ~09:55 UTC):

```sql
CREATE TABLE pulse.candles_1m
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
TTL ts + toIntervalDay(365)
SETTINGS index_granularity = 8192, ttl_only_drop_parts = 1, non_replicated_deduplication_window = 1000
```

Storage:

| measure | value |
|---|---|
| rows | 70,395,420 |
| bytes on disk | 4,910.2 MiB |
| compression (uncompressed / compressed, data) | 2.03x |
| active / inactive parts | 645 / 2714 |
| partitions | 366 (max 10 active parts in one partition) |
| growth (ops.ch_storage_snapshot 09-24 09:00 → 10-01 09:00, per day) | 476,480 rows, 29.7 MiB |

Writes (trailing 24 h to 2026-10-01 ~09:55 UTC):

| measure | value |
|---|---|
| INSERT statements (query_log, target = this table) | 81 |
| NewPart (part_log) / rows / MB | 19,571 / 8,278,399 / 784.7 MB |
| MergeParts bytes written | 5,323.2 MB |
| merge write amplification (merged / inserted bytes) | 6.8x |
| MutatePart (part_log) | 181,976 |
| ALTER / DELETE / DROP statements | 287 DELETE + 81 DROP PARTITION |

Reads (SELECT, trailing 24 h; attributed when this table is `tables[1]`; "any" counts every SELECT that touches it):

| measure | value |
|---|---|
| calls (first table) / calls (any position) | 10,334 / 10,338 |
| killed (Code 159) | 0 |
| bytes read | 289.2 GB |
| rows read per call (mean) | 394,862 |
| result rows per call (mean) | 496.39 |
| p95 duration | 117 ms |
| distinct normalized query families | 24 |

p50/p99, per-family rows, and `EXPLAIN indexes = 1` for the dominant shape: **Stage Q** (`queries/CATALOGUE.md`); not run in Stage I.

Columns:

| column | type | codec | compressed | uncompressed | ratio | % of table |
|---|---|---|---|---|---|---|
| `mint` | `String` | none (LZ4 default) | 296.9 MiB | 2,947.3 MiB | 9.93x | 6.2 % |
| `ts` | `DateTime` | CODEC(DoubleDelta, ZSTD(1)) | 78.0 MiB | 262.9 MiB | 3.37x | 1.6 % |
| `open` | `AggregateFunction(argMin, Float64, Tuple(UInt64, Int32))` | none (LZ4 default) | 982.3 MiB | 1,435.2 MiB | 1.46x | 20.5 % |
| `high` | `SimpleAggregateFunction(max, Float64)` | none (LZ4 default) | 514.8 MiB | 525.7 MiB | 1.02x | 10.7 % |
| `low` | `SimpleAggregateFunction(min, Float64)` | none (LZ4 default) | 500.8 MiB | 525.7 MiB | 1.05x | 10.4 % |
| `close` | `AggregateFunction(argMax, Float64, Tuple(UInt64, Int32))` | none (LZ4 default) | 986.6 MiB | 1,435.2 MiB | 1.45x | 20.6 % |
| `vol_sol` | `SimpleAggregateFunction(sum, Float64)` | none (LZ4 default) | 517.4 MiB | 525.7 MiB | 1.02x | 10.8 % |
| `vol_token` | `SimpleAggregateFunction(sum, Float64)` | none (LZ4 default) | 518.9 MiB | 525.7 MiB | 1.01x | 10.8 % |
| `trades` | `SimpleAggregateFunction(sum, UInt64)` | none (LZ4 default) | 135.5 MiB | 525.7 MiB | 3.88x | 2.8 % |
| `buys` | `SimpleAggregateFunction(sum, UInt64)` | none (LZ4 default) | 133.1 MiB | 525.7 MiB | 3.95x | 2.8 % |
| `sells` | `SimpleAggregateFunction(sum, UInt64)` | none (LZ4 default) | 134.6 MiB | 525.7 MiB | 3.91x | 2.8 % |
| **total (columns)** | | | **4,799.0 MiB** | **9,760.7 MiB** | **2.03x** | 100 % |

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
