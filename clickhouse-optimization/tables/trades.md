# T-trades · `pulse.trades`

**Opened:** 2026-10-01 · **Done:** — · **Verdict:** OPEN (Stage I inventoried; schema review in Stage S, change in Stage T)
**Evidence:** `tables/INVENTORY.md` (method, exact SQL, window). Numbers below are from those queries, run 2026-10-01 09:54-10:12 UTC as `ops_mcp_ro`.

## 1. What it is

**Purpose.** The raw fact table: one row per decoded swap event (Pump.fun and the AMM venues), the source of every candle, rollup and the raw-fallback counters/ATH/tape reads.

**Writer.** st-indexer writer `flush_rows` → `insert::<TradeRow>("trades")` persistence/clickhouse.rs:17446 (live lane 5,000 rows or 5 s; old-partition lane; heal/backfill lanes). Cadence measured: 19,081 INSERT/day, 19,082 new parts/day.

**Readers (code, `solana-terminal` origin/main `d159c9f12`, outside `#[cfg(test)]` modules; max 5 files):**
  - `st-api/src/portfolio_snapshot.rs`:367
  - `st-api/src/consistency_parity.rs`:445,615
  - `st-api/src/routes/internal_ai.rs`:1435,1634,2003,2027
  - `st-api/src/routes/admin_user_volume.rs`:102,239
  - `st-api/src/providers/kol_leaderboard.rs`:237,238,315
  - … 37 more files (grep `FROM pulse.trades` outside test modules, `116` sites)

**Readers (production).** 176,294 SELECT/day touch it (first table in 176,204), 226 normalized families, 3,207,307 rows read per call for 281.27 result rows.

**First decision: REDESIGN.** #5/#6/#4: 98.8 % of read bytes filter by mint (10-01 verification) on a (slot, signature, event_index) key: 61.9 TB/day, 3.2 M rows/call, 2,805 kills/day; `signature` 50.4 % of column bytes at 1.02x, no codec on 44 of 45 columns; 293 parts in one Blob day-partition

## 2. Current state (production, 2026-10-01)

DDL (`system.tables.create_table_query` on prod, 2026-10-01 ~09:55 UTC):

```sql
CREATE TABLE pulse.trades
(
    `block_time` DateTime64(3, 'UTC') CODEC(DoubleDelta, ZSTD(1)),
    `slot` UInt64,
    `signature` String,
    `event_index` Int32,
    `mint` String,
    `trader` String,
    `creator` String,
    `side` LowCardinality(String),
    `ix_name` LowCardinality(String),
    `sol_amount_lamports` UInt64,
    `token_amount_raw` UInt64,
    `token_decimals` UInt8 DEFAULT 0,
    `token_decimals_known` UInt8 DEFAULT 0,
    `token_decimals_authority` UInt8 DEFAULT 0,
    `token_decimals_source` LowCardinality(String) DEFAULT 'unknown',
    `fee_lamports` UInt64,
    `creator_fee_lamports` UInt64,
    `buyback_fee_lamports` UInt64,
    `is_mayhem` UInt8,
    `virtual_sol_reserves` UInt64,
    `virtual_token_reserves` UInt64,
    `real_sol_reserves` UInt64,
    `real_token_reserves` UInt64,
    `ingest_time` DateTime64(3, 'UTC') MATERIALIZED now64(3),
    `venue` LowCardinality(String) DEFAULT 'pump.fun',
    `writer_epoch` UInt64 DEFAULT 0,
    `network_fee_lamports` UInt64 DEFAULT 0,
    `counted_tip_lamports` UInt64 DEFAULT 0,
    `router_fee_gross_lamports` UInt64 DEFAULT 0,
    `pool` String DEFAULT '',
    `quote_mint` String DEFAULT '',
    `quote_amount_raw` UInt64 DEFAULT 0,
    `quote_decimals` UInt8 DEFAULT 0,
    `quote_virtual_reserve_raw` UInt128 DEFAULT 0,
    `quote_real_reserve_raw` UInt128 DEFAULT 0,
    `quote_usd` Float64 DEFAULT 0,
    `sol_usd` Float64 DEFAULT 0,
    `quote_path` String DEFAULT '',
    `quote_trust` LowCardinality(String) DEFAULT '',
    `pre_price_sol` Float64 DEFAULT 0,
    `post_price_sol` Float64 DEFAULT 0,
    `ohlc_side_pool` UInt8 DEFAULT 0,
    `tx_index` UInt32 DEFAULT 4294967295,
    `ohlc_main` UInt8 DEFAULT 2,
    INDEX idx_mint mint TYPE bloom_filter(0.01) GRANULARITY 4,
    INDEX idx_trader trader TYPE bloom_filter(0.01) GRANULARITY 4
)
ENGINE = ReplacingMergeTree(block_time)
PARTITION BY toYYYYMMDD(block_time)
ORDER BY (slot, signature, event_index)
TTL toDateTime(block_time) + toIntervalDay(60) TO VOLUME 'cold'
SETTINGS index_granularity = 8192, storage_policy = 'hot_cold', max_suspicious_broken_parts = 1000, non_replicated_deduplication_window = 1000, ttl_only_drop_parts = 1
```

Storage:

| measure | value |
|---|---|
| rows | 1,775,796,584 |
| bytes on disk | 293,684.6 MiB |
| compression (uncompressed / compressed, data) | 1.79x |
| active / inactive parts | 1675 / 130 |
| partitions | 497 (max 293 active parts in one partition) |
| growth (ops.ch_storage_snapshot 09-24 09:00 → 10-01 09:00, per day) | 18,429,500 rows, 3509.4 MiB |
| disks | `default` (P20) + `blob` (cold tier via `hot_cold` TTL move) |

Writes (trailing 24 h to 2026-10-01 ~09:55 UTC):

| measure | value |
|---|---|
| INSERT statements (query_log, target = this table) | 19,081 |
| NewPart (part_log) / rows / MB | 19,082 / 20,390,453 / 4,703.6 MB |
| MergeParts bytes written | 26,249.5 MB |
| merge write amplification (merged / inserted bytes) | 5.6x |
| MutatePart (part_log) | 0 |
| ALTER / DELETE / DROP statements | 19 schema ALTER (boot) |

Reads (SELECT, trailing 24 h; attributed when this table is `tables[1]`; "any" counts every SELECT that touches it):

| measure | value |
|---|---|
| calls (first table) / calls (any position) | 176,204 / 176,294 |
| killed (Code 159) | 2805 |
| bytes read | 61,915.3 GB |
| rows read per call (mean) | 3,207,307 |
| result rows per call (mean) | 281.27 |
| p95 duration | 1,380 ms |
| distinct normalized query families | 226 |

p50/p99, per-family rows, and `EXPLAIN indexes = 1` for the dominant shape: **Stage Q** (`queries/CATALOGUE.md`); not run in Stage I.

Columns:

| column | type | codec | compressed | uncompressed | ratio | % of table |
|---|---|---|---|---|---|---|
| `block_time` | `DateTime64(3, 'UTC')` | CODEC(DoubleDelta, ZSTD(1)) | 287.1 MiB | 13,531.6 MiB | 47.12x | 0.1 % |
| `slot` | `UInt64` | none (LZ4 default) | 275.9 MiB | 13,531.6 MiB | 49.04x | 0.1 % |
| `signature` | `String` | none (LZ4 default) | 147,662.7 MiB | 150,209.2 MiB | 1.02x | 50.4 % |
| `event_index` | `Int32` | none (LZ4 default) | 1,661.2 MiB | 6,468.6 MiB | 3.89x | 0.6 % |
| `mint` | `String` | none (LZ4 default) | 12,557.3 MiB | 75,935.2 MiB | 6.05x | 4.3 % |
| `trader` | `String` | none (LZ4 default) | 56,307.7 MiB | 75,666.0 MiB | 1.34x | 19.2 % |
| `creator` | `String` | none (LZ4 default) | 2,435.1 MiB | 15,854.7 MiB | 6.51x | 0.8 % |
| `side` | `LowCardinality(String)` | none (LZ4 default) | 833.3 MiB | 1,697.3 MiB | 2.04x | 0.3 % |
| `ix_name` | `LowCardinality(String)` | none (LZ4 default) | 1,053.4 MiB | 1,697.4 MiB | 1.61x | 0.4 % |
| `sol_amount_lamports` | `UInt64` | none (LZ4 default) | 10,006.3 MiB | 13,531.6 MiB | 1.35x | 3.4 % |
| `token_amount_raw` | `UInt64` | none (LZ4 default) | 12,457.4 MiB | 13,531.6 MiB | 1.09x | 4.3 % |
| `token_decimals` | `UInt8` | none (LZ4 default) | 229.0 MiB | 1,116.1 MiB | 4.87x | 0.1 % |
| `token_decimals_known` | `UInt8` | none (LZ4 default) | 9.7 MiB | 111.4 MiB | 11.47x | 0.0 % |
| `token_decimals_authority` | `UInt8` | none (LZ4 default) | 45.2 MiB | 111.4 MiB | 2.47x | 0.0 % |
| `token_decimals_source` | `LowCardinality(String)` | none (LZ4 default) | 48.7 MiB | 860.2 MiB | 17.65x | 0.0 % |
| `fee_lamports` | `UInt64` | none (LZ4 default) | 4,240.7 MiB | 13,528.8 MiB | 3.19x | 1.4 % |
| `creator_fee_lamports` | `UInt64` | none (LZ4 default) | 1,446.4 MiB | 9,188.7 MiB | 6.35x | 0.5 % |
| `buyback_fee_lamports` | `UInt64` | none (LZ4 default) | 1,578.9 MiB | 12,961.6 MiB | 8.21x | 0.5 % |
| `is_mayhem` | `UInt8` | none (LZ4 default) | 128.4 MiB | 358.3 MiB | 2.79x | 0.0 % |
| `virtual_sol_reserves` | `UInt64` | none (LZ4 default) | 6,177.3 MiB | 13,531.6 MiB | 2.19x | 2.1 % |
| `virtual_token_reserves` | `UInt64` | none (LZ4 default) | 5,172.3 MiB | 13,523.0 MiB | 2.61x | 1.8 % |
| `real_sol_reserves` | `UInt64` | none (LZ4 default) | 12,214.1 MiB | 13,531.6 MiB | 1.11x | 4.2 % |
| `real_token_reserves` | `UInt64` | none (LZ4 default) | 11,314.8 MiB | 13,530.8 MiB | 1.20x | 3.9 % |
| `ingest_time` | `DateTime64(3, 'UTC')` | none (LZ4 default) | 992.2 MiB | 13,531.6 MiB | 13.64x | 0.3 % |
| `venue` | `LowCardinality(String)` | none (LZ4 default) | 574.4 MiB | 1,697.4 MiB | 2.96x | 0.2 % |
| `writer_epoch` | `UInt64` | none (LZ4 default) | 62.4 MiB | 12,520.4 MiB | 200.57x | 0.0 % |
| `network_fee_lamports` | `UInt64` | none (LZ4 default) | 698.8 MiB | 3,343.9 MiB | 4.79x | 0.2 % |
| `counted_tip_lamports` | `UInt64` | none (LZ4 default) | 201.3 MiB | 3,272.4 MiB | 16.25x | 0.1 % |
| `router_fee_gross_lamports` | `UInt64` | none (LZ4 default) | 138.6 MiB | 2,846.1 MiB | 20.54x | 0.0 % |
| `pool` | `String` | none (LZ4 default) | 1,203.8 MiB | 7,176.3 MiB | 5.96x | 0.4 % |
| `quote_mint` | `String` | none (LZ4 default) | 22.9 MiB | 265.8 MiB | 11.58x | 0.0 % |
| `quote_amount_raw` | `UInt64` | none (LZ4 default) | 32.8 MiB | 669.7 MiB | 20.42x | 0.0 % |
| `quote_decimals` | `UInt8` | none (LZ4 default) | 8.7 MiB | 86.0 MiB | 9.90x | 0.0 % |
| `quote_virtual_reserve_raw` | `UInt128` | none (LZ4 default) | 24.7 MiB | 1,037.1 MiB | 41.91x | 0.0 % |
| `quote_real_reserve_raw` | `UInt128` | none (LZ4 default) | 34.6 MiB | 1,256.0 MiB | 36.32x | 0.0 % |
| `quote_usd` | `Float64` | none (LZ4 default) | 30.7 MiB | 669.7 MiB | 21.79x | 0.0 % |
| `sol_usd` | `Float64` | none (LZ4 default) | 14.2 MiB | 669.7 MiB | 47.28x | 0.0 % |
| `quote_path` | `String` | none (LZ4 default) | 23.0 MiB | 266.2 MiB | 11.58x | 0.0 % |
| `quote_trust` | `LowCardinality(String)` | none (LZ4 default) | 14.2 MiB | 153.6 MiB | 10.83x | 0.0 % |
| `pre_price_sol` | `Float64` | none (LZ4 default) | 227.3 MiB | 411.1 MiB | 1.81x | 0.1 % |
| `post_price_sol` | `Float64` | none (LZ4 default) | 216.8 MiB | 411.1 MiB | 1.90x | 0.1 % |
| `ohlc_side_pool` | `UInt8` | none (LZ4 default) | 0.3 MiB | 17.2 MiB | 67.54x | 0.0 % |
| `tx_index` | `UInt32` | none (LZ4 default) | 86.3 MiB | 205.5 MiB | 2.38x | 0.0 % |
| `ohlc_main` | `UInt8` | none (LZ4 default) | 2.9 MiB | 51.4 MiB | 17.49x | 0.0 % |
| **total (columns)** | | | **292,753.8 MiB** | **524,566.5 MiB** | **1.79x** | 100 % |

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
