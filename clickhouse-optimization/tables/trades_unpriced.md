# T-trades_unpriced · `pulse.trades_unpriced`

**Opened:** 2026-10-01 · **Done:** — · **Verdict:** OPEN (Stage I inventoried; schema review in Stage S, change in Stage T)
**Evidence:** `tables/INVENTORY.md` (method, exact SQL, window). Numbers below are from those queries, run 2026-10-01 09:54-10:12 UTC as `ops_mcp_ro`.

## 1. What it is

**Purpose.** Quarantine of trades that could not be priced (reason-tagged), for reprice/replay; 30-day TTL.

**Writer.** st-indexer writer quarantine `insert::<UnpricedTradeRow>` persistence/clickhouse.rs:17541 and inserter :19577 (5 s). Cadence measured: 17,772 INSERT/day, 17,849 new parts/day.

**Readers (code, `solana-terminal` origin/main `d159c9f12`, outside `#[cfg(test)]` modules; max 5 files):**
  - `st-indexer/src/cohort_backfill.rs`:1038,6309,6314
  - `st-indexer/src/unpriced_reprice.rs`:1386,1528
  - `st-indexer/src/quarantine_replay.rs`:493
  - `st-indexer/src/quote_scale_repair.rs`:506
  - `st-indexer/src/unpriced.rs`:907
  - … 1 more files (grep `FROM pulse.trades_unpriced` outside test modules, `9` sites)

**Readers (production).** 19,558 SELECT/day touch it (first table in 721), 14 normalized families, 208,054 rows read per call for 391.51 result rows.

**First decision: REDESIGN.** #5: ORDER BY (reason, mint, …) while readers filter mint: 208 k rows/call; 48x merge amplification (10.2 GB merged for 213 MB inserted)

## 2. Current state (production, 2026-10-01)

DDL (`system.tables.create_table_query` on prod, 2026-10-01 ~09:55 UTC):

```sql
CREATE TABLE pulse.trades_unpriced
(
    `chain` LowCardinality(String) DEFAULT 'solana',
    `reason` LowCardinality(String),
    `mint` String CODEC(ZSTD(1)),
    `quote_mint` String DEFAULT '' CODEC(ZSTD(1)),
    `venue` LowCardinality(String) DEFAULT '',
    `slot` UInt64,
    `signature` String CODEC(ZSTD(1)),
    `event_index` Int32,
    `block_time` DateTime64(3, 'UTC'),
    `trader` String CODEC(ZSTD(1)),
    `side` LowCardinality(String),
    `sol_amount_lamports` UInt64 DEFAULT 0,
    `token_amount_raw` UInt64 DEFAULT 0,
    `token_decimals` UInt8 DEFAULT 0,
    `quote_amount_raw` UInt64 DEFAULT 0,
    `detail` String DEFAULT '' CODEC(ZSTD(1)),
    `ingest_time` DateTime64(3, 'UTC') MATERIALIZED now64(3) CODEC(DoubleDelta, ZSTD(1)),
    `pool` String DEFAULT '' CODEC(ZSTD(1)),
    `quote_decimals` UInt8 DEFAULT 0,
    `token_decimals_known` UInt8 DEFAULT 0,
    `virtual_quote_reserve_raw` UInt128 DEFAULT 0,
    `real_quote_reserve_raw` UInt128 DEFAULT 0,
    `virtual_token_reserve_raw` UInt128 DEFAULT 0,
    `real_token_reserve_raw` UInt128 DEFAULT 0,
    `fee_quote_raw` UInt64 DEFAULT 0,
    `creator` String DEFAULT '' CODEC(ZSTD(1))
)
ENGINE = ReplacingMergeTree
PARTITION BY toYYYYMMDD(block_time)
ORDER BY (reason, mint, slot, signature, event_index)
TTL toDateTime(block_time) + toIntervalDay(30)
SETTINGS index_granularity = 8192, ttl_only_drop_parts = 1
```

Storage:

| measure | value |
|---|---|
| rows | 30,785,351 |
| bytes on disk | 2,990.0 MiB |
| compression (uncompressed / compressed, data) | 2.47x |
| active / inactive parts | 114 / 135 |
| partitions | 29 (max 10 active parts in one partition) |
| growth (ops.ch_storage_snapshot 09-24 09:00 → 10-01 09:00, per day) | 1,480,286 rows, 144.2 MiB |

Writes (trailing 24 h to 2026-10-01 ~09:55 UTC):

| measure | value |
|---|---|
| INSERT statements (query_log, target = this table) | 17,772 |
| NewPart (part_log) / rows / MB | 17,849 / 1,199,695 / 212.6 MB |
| MergeParts bytes written | 10,200.8 MB |
| merge write amplification (merged / inserted bytes) | 48.0x |
| MutatePart (part_log) | 0 |
| ALTER / DELETE / DROP statements | 0 |

Reads (SELECT, trailing 24 h; attributed when this table is `tables[1]`; "any" counts every SELECT that touches it):

| measure | value |
|---|---|
| calls (first table) / calls (any position) | 721 / 19,558 |
| killed (Code 159) | 0 |
| bytes read | 8.4 GB |
| rows read per call (mean) | 208,054 |
| result rows per call (mean) | 391.51 |
| p95 duration | 86 ms |
| distinct normalized query families | 14 |

p50/p99, per-family rows, and `EXPLAIN indexes = 1` for the dominant shape: **Stage Q** (`queries/CATALOGUE.md`); not run in Stage I.

Columns:

| column | type | codec | compressed | uncompressed | ratio | % of table |
|---|---|---|---|---|---|---|
| `chain` | `LowCardinality(String)` | none (LZ4 default) | 0.2 MiB | 29.2 MiB | 145.46x | 0.0 % |
| `reason` | `LowCardinality(String)` | none (LZ4 default) | 0.2 MiB | 29.2 MiB | 183.50x | 0.0 % |
| `mint` | `String` | CODEC(ZSTD(1)) | 31.5 MiB | 1,307.7 MiB | 41.55x | 1.1 % |
| `quote_mint` | `String` | CODEC(ZSTD(1)) | 3.4 MiB | 256.9 MiB | 76.22x | 0.1 % |
| `venue` | `LowCardinality(String)` | none (LZ4 default) | 1.7 MiB | 29.2 MiB | 17.10x | 0.1 % |
| `slot` | `UInt64` | none (LZ4 default) | 87.6 MiB | 233.0 MiB | 2.66x | 3.0 % |
| `signature` | `String` | CODEC(ZSTD(1)) | 1,890.6 MiB | 2,586.5 MiB | 1.37x | 63.8 % |
| `event_index` | `Int32` | none (LZ4 default) | 3.1 MiB | 116.5 MiB | 37.41x | 0.1 % |
| `block_time` | `DateTime64(3, 'UTC')` | none (LZ4 default) | 82.2 MiB | 233.0 MiB | 2.83x | 2.8 % |
| `trader` | `String` | CODEC(ZSTD(1)) | 500.7 MiB | 1,255.2 MiB | 2.51x | 16.9 % |
| `side` | `LowCardinality(String)` | none (LZ4 default) | 8.1 MiB | 29.2 MiB | 3.62x | 0.3 % |
| `sol_amount_lamports` | `UInt64` | none (LZ4 default) | 93.3 MiB | 233.0 MiB | 2.50x | 3.1 % |
| `token_amount_raw` | `UInt64` | none (LZ4 default) | 172.7 MiB | 233.0 MiB | 1.35x | 5.8 % |
| `token_decimals` | `UInt8` | none (LZ4 default) | 0.6 MiB | 29.1 MiB | 51.60x | 0.0 % |
| `quote_amount_raw` | `UInt64` | none (LZ4 default) | 31.0 MiB | 180.2 MiB | 5.82x | 1.0 % |
| `detail` | `String` | CODEC(ZSTD(1)) | 0.4 MiB | 73.5 MiB | 183.17x | 0.0 % |
| `ingest_time` | `DateTime64(3, 'UTC')` | CODEC(DoubleDelta, ZSTD(1)) | 48.7 MiB | 233.0 MiB | 4.78x | 1.6 % |
| `pool` | `String` | CODEC(ZSTD(1)) | 1.4 MiB | 16.1 MiB | 11.32x | 0.0 % |
| `quote_decimals` | `UInt8` | none (LZ4 default) | 0.1 MiB | 3.7 MiB | 34.60x | 0.0 % |
| `token_decimals_known` | `UInt8` | none (LZ4 default) | 0.1 MiB | 3.7 MiB | 64.74x | 0.0 % |
| `virtual_quote_reserve_raw` | `UInt128` | none (LZ4 default) | 1.1 MiB | 42.5 MiB | 38.98x | 0.0 % |
| `real_quote_reserve_raw` | `UInt128` | none (LZ4 default) | 2.0 MiB | 54.9 MiB | 27.20x | 0.1 % |
| `virtual_token_reserve_raw` | `UInt128` | none (LZ4 default) | 1.4 MiB | 42.4 MiB | 30.40x | 0.0 % |
| `real_token_reserve_raw` | `UInt128` | none (LZ4 default) | 2.3 MiB | 54.8 MiB | 23.93x | 0.1 % |
| `fee_quote_raw` | `UInt64` | none (LZ4 default) | 0.5 MiB | 18.0 MiB | 33.64x | 0.0 % |
| `creator` | `String` | CODEC(ZSTD(1)) | 0.1 MiB | 3.3 MiB | 27.76x | 0.0 % |
| **total (columns)** | | | **2,965.0 MiB** | **7,327.1 MiB** | **2.47x** | 100 % |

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
