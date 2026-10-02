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

_Stage S, 2026-10-02 · source of the cross-table rules (X1-X9) and every [P#]/[L#] measurement: `tables/SCHEMA.md`._

**Current.** AMT, day partitions, ORDER BY (mint, ts), G 8192, codec only on ts; 207 M rows, 13.8 GiB = 71.6 B/row; 57 k reads/day at 21.9 k rows/call; 287 DELETE/day → 48 k MutatePart/day

**Target.** same engine/key/partition/TTL, G 1024, X4 codecs; repair by REPLACE PARTITION (C#14), no lightweight DELETE

**Expected gain.** B/row 71.6 → ~58 (lab 69.7 → 56.1, −19.5 %); chart_1s 19.2 k → ~2.4 k rows; MutatePart 48 k/day → 0 (C#14)

### Schema checklist (12 questions)

| # | question | answer (with the number that decides it) |
|---|---|---|
| 1 | need | all 11 columns are the OHLCV contract read by `terminal/candles.rs`, `consistency_jobs.rs`, the 1 m chain. §G.4 `formula_version` is NOT added here: its reader is the C#18 rebuild logic; add it with C#18, not before. |
| 2 | types | sums must stay UInt64 (`SimpleAggregateFunction(sum, UInt32)` rejected, [L8]); Float64 prices/volumes required (price range 1e-12 … 1e3). |
| 3 | Nullable | none. |
| 4 | codecs | [L3] on 362,494 re-derived 1 s rows: open/close states 16.2 → 12.8 B/row (ZSTD), high/low Gorilla 6.4 (vs 6.8 ZSTD-only), vol ZSTD 7.5-7.6, counts T64 0.3, ts Delta 0.75, mint ZSTD 0.61. 69.7 → 56.1 B/row. |
| 5 | sort / PK | `(mint, ts)`. |
| 6 | partition | day (X5: TTL 30 d; charts read hours; repair unit = day for the partition swap). |
| 7 | version | AMT; idempotence by the dedup token through the MV (X3), forks excluded upstream (W#12 / `is_deleted = 0`). |
| 8 | TTL | 30 days (unchanged). |
| 9 | indexes / MVs | none on the table; it feeds `candles_1m_mv` (keep) and `mint_price_summary_mv` (retire). |
| 10 | granularity | 1024: chart_1s window = 1-2 day partitions × ≤ 11 parts × 1 granule; 19.2 k → ~2.4 k (catalogue). |
| 11 | settings | dedup 10,000 (1,000 today); `ttl_only_drop_parts = 1`. §G.4's `min_age_to_force_merge_seconds = 21600` on day partitions: closed days receive late rows from heal lanes; not adopted until the T5 big-part experiment (X7) is run. |
| 12 | bytes / parts | 71.6 → ~58 B/row; inactive parts 822 → ~0 once DELETEs stop. |

### Target DDL

```sql
CREATE TABLE pulse.candles_1s_v2
(
    mint       String   CODEC(ZSTD(1)),
    ts         DateTime CODEC(Delta, ZSTD(1)),
    open       AggregateFunction(argMin, Float64, Tuple(UInt64, Int32)) CODEC(ZSTD(1)),
    high       SimpleAggregateFunction(max, Float64) CODEC(Gorilla, ZSTD(1)),
    low        SimpleAggregateFunction(min, Float64) CODEC(Gorilla, ZSTD(1)),
    close      AggregateFunction(argMax, Float64, Tuple(UInt64, Int32)) CODEC(ZSTD(1)),
    vol_sol    SimpleAggregateFunction(sum, Float64) CODEC(ZSTD(1)),
    vol_token  SimpleAggregateFunction(sum, Float64) CODEC(ZSTD(1)),
    trades     SimpleAggregateFunction(sum, UInt64)  CODEC(T64, ZSTD(1)),
    buys       SimpleAggregateFunction(sum, UInt64)  CODEC(T64, ZSTD(1)),
    sells      SimpleAggregateFunction(sum, UInt64)  CODEC(T64, ZSTD(1))
)
ENGINE = AggregatingMergeTree
PARTITION BY toYYYYMMDD(ts)
ORDER BY (mint, ts)
TTL ts + INTERVAL 30 DAY
SETTINGS index_granularity = 1024, ttl_only_drop_parts = 1, non_replicated_deduplication_window = 10000;
```

### Bytes per row and rows per read (arithmetic)

- chart_1s 37.8 k calls × 19.2 k = 0.73 G rows/day → × 2.4 k = 0.09 G.
- Bytes 207 M × 58 ≈ 11.2 GiB (today 13.8 GiB).

### Dependencies and risk

- **Depends on:** Stage C repair rework (C#14) for the DELETE removal; MV body unchanged except X1 (already the candles expression) and `WHERE is_deleted = 0` after T#16; build-beside: rebuild 30 days from `trades` through the MV body (Null-table pattern) and EXCHANGE
- **Risk:** Low-medium (rebuild 30 days through the MV body); the DELETE removal depends on Stage C.
- **Applied by:** C (Stage C: repair by partition swap C#14) + T granularity

### UNKNOWN (and the experiment that settles it)

- Age-forced merge on closed 1 s days (§G.4 6 h rule): measure late-row frequency into closed days (part_log NewPart by partition age) before adopting.

## 4. The change
Stage T.

## 5. Measured after (production, dated)
Stage T.

## 6. Verdict
Stage T.

## 7. Final document update
Stage T.
