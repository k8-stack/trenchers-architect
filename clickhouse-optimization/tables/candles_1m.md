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

_Stage S, 2026-10-02 · source of the cross-table rules (X1-X9) and every [P#]/[L#] measurement: `tables/SCHEMA.md`._

**Current.** AMT, day partitions (366), ORDER BY (mint, ts), G 8192, TTL 365 d; 70.4 M rows, 4.8 GiB = 73.1 B/row; 10.3 k reads/day at 395 k rows/call (1 h/1 d ~690 k); 287 DELETE + 81 DROP PARTITION/day → 182 k MutatePart/day

**Target.** AMT, month partitions, G 1024, X4 codecs, TTL 13 months; repair by month REPLACE PARTITION (C#14)

**Expected gain.** B/row 73.1 → ~59 (lab 76.9 → 62.1, −19 %); chart_1h 686 k → ~20 k rows (2 months × ≤ 10 parts × 1,024), < 2 k with the C#18 1 h rung; partitions 366 → 13

### Schema checklist (12 questions)

| # | question | answer (with the number that decides it) |
|---|---|---|
| 1 | need | same OHLCV contract as 1 s; readers `terminal/candles.rs:689`, `quote_scale_repair/graduate.rs:932`. |
| 2 | types | as candles_1s. |
| 3 | Nullable | none. |
| 4 | codecs | [L3] 58,712 1 m rows folded from the 1 s sample: 76.9 → 62.1 B/row; ts Delta 1.01 vs DoubleDelta 1.37 B/row. |
| 5 | sort / PK | `(mint, ts)`. |
| 6 | partition | month (X5): the 1 h/1 d chart reads a 28-day window = 28 day partitions = 102 parts × 1 granule today (EXPLAIN, chart_1h card). |
| 7 | version | AMT + dedup token (X3). |
| 8 | TTL | 13 months (from 365 d) to match trades; +1 month ≈ 0.35 GiB. |
| 9 | indexes / MVs | none; fed by `candles_1m_mv` from candles_1s (keep). |
| 10 | granularity | **1024 (overturns §G.4 4096)**: the floor of a short chart is parts × G; 2 partitions × 10 parts × 4,096 = 82 k vs × 1,024 = 20 k; long hot-mint windows read their real rows either way. |
| 11 | settings | dedup 10,000; compaction job for closed months (no age rule: a late fold would rewrite ~0.4 GiB). |
| 12 | bytes / parts | 73.1 → ~59 B/row; 645 active / 2,714 inactive parts → ~13 months × 1 + open month. |

### Target DDL

```sql
CREATE TABLE pulse.candles_1m_v2 AS pulse.candles_1s_v2
ENGINE = AggregatingMergeTree
PARTITION BY toYYYYMM(ts)
ORDER BY (mint, ts)
TTL ts + INTERVAL 13 MONTH
SETTINGS index_granularity = 1024, ttl_only_drop_parts = 1, non_replicated_deduplication_window = 10000;
```

### Bytes per row and rows per read (arithmetic)

- chart_1h: today 4.8 k calls × 686 k = 3.3 G rows/day → 4.8 k × ~20 k = 0.1 G; C#18 1 h rung → ~700 rows.
- 1 m charts (`9548390536826921640` 4.5 k/day at 72 k): window inside one month → ≤ 10 parts × 1,024 ≈ 10 k.
- Bytes 70.4 M × 59 ≈ 4.0 GiB.

### Dependencies and risk

- **Depends on:** P1 backup; build-beside `candles_1m_v2` filled by `INSERT SELECT` from `candles_1m` (states copy as-is, same types), re-point `candles_1m_mv` (`TO` target swap via EXCHANGE of the target); Stage C for the repair path
- **Risk:** Low-medium: chart-facing; states copy byte-for-byte (same types); parity = per-mint OHLCV equality on 1,000 sampled mints × 30 days.
- **Applied by:** T#13 candles_1m month partitions (then C#14, C#18)

### UNKNOWN (and the experiment that settles it)

- Open-month part count under the MV cadence (one 1 m block per trades flush): measure on ft-1 with the harness before choosing the compaction threshold.

## 4. The change
Stage T.

## 5. Measured after (production, dated)
Stage T.

## 6. Verdict
Stage T.

## 7. Final document update
Stage T.
