# T-transfers · `pulse.transfers`

**Opened:** 2026-10-01 · **Done:** — · **Verdict:** OPEN (Stage I inventoried; schema review in Stage S, change in Stage T)
**Evidence:** `tables/INVENTORY.md` (method, exact SQL, window). Numbers below are from those queries, run 2026-10-01 09:54-10:12 UTC as `ops_mcp_ro`.

## 1. What it is

**Purpose.** Raw SPL token transfers per mint (holder movement, cohort/backfill inputs).

**Writer.** st-indexer writer, `WriterEvent::Transfer` → inserter persistence/clickhouse.rs:18821 (5 s). Cadence measured: 17,837 INSERT/day, 17,920 new parts/day.

**Readers (code, `solana-terminal` origin/main `d159c9f12`, outside `#[cfg(test)]` modules; max 5 files):**
  - `st-indexer/src/cohort_backfill.rs`:1214
  - `st-indexer/src/transfers_backfill.rs`:452

**Readers (production).** 1,623 SELECT/day touch it (first table in 1,621), 9 normalized families, 26,557,509 rows read per call for 562.1 result rows.

**First decision: REDESIGN.** #6/#4: 890 day partitions / 2,072 parts (331 in one) so a mint-first read still opens ~900 parts: 26.6 M rows/call, p95 11.9 s; `signature` 65.4 % of column bytes at 1.27x, no codecs

## 2. Current state (production, 2026-10-01)

DDL (`system.tables.create_table_query` on prod, 2026-10-01 ~09:55 UTC):

```sql
CREATE TABLE pulse.transfers
(
    `block_time` DateTime64(3, 'UTC') CODEC(DoubleDelta, ZSTD(1)),
    `slot` UInt64,
    `signature` String,
    `event_index` Int32,
    `mint` String,
    `from_owner` String,
    `to_owner` String,
    `amount_raw` UInt64,
    `kind` LowCardinality(String),
    `ingest_time` DateTime64(3, 'UTC') MATERIALIZED now64(3),
    `venue` LowCardinality(String) DEFAULT 'pump.fun',
    `source` LowCardinality(String) DEFAULT ''
)
ENGINE = ReplacingMergeTree(block_time)
PARTITION BY toYYYYMMDD(block_time)
ORDER BY (mint, slot, signature, event_index)
TTL toDateTime(block_time) + toIntervalDay(30) TO VOLUME 'cold'
SETTINGS index_granularity = 8192, storage_policy = 'hot_cold', ttl_only_drop_parts = 1, non_replicated_deduplication_window = 1000
```

Storage:

| measure | value |
|---|---|
| rows | 393,218,614 |
| bytes on disk | 40,096.4 MiB |
| compression (uncompressed / compressed, data) | 2.43x |
| active / inactive parts | 2072 / 123 |
| partitions | 890 (max 331 active parts in one partition) |
| growth (ops.ch_storage_snapshot 09-24 09:00 → 10-01 09:00, per day) | 5,702,558 rows, 540.1 MiB |
| disks | `default` (P20) + `blob` (cold tier via `hot_cold` TTL move) |

Writes (trailing 24 h to 2026-10-01 ~09:55 UTC):

| measure | value |
|---|---|
| INSERT statements (query_log, target = this table) | 17,837 |
| NewPart (part_log) / rows / MB | 17,920 / 6,241,497 / 541.5 MB |
| MergeParts bytes written | 5,507.8 MB |
| merge write amplification (merged / inserted bytes) | 10.2x |
| MutatePart (part_log) | 0 |
| ALTER / DELETE / DROP statements | 0 |

Reads (SELECT, trailing 24 h; attributed when this table is `tables[1]`; "any" counts every SELECT that touches it):

| measure | value |
|---|---|
| calls (first table) / calls (any position) | 1,621 / 1,623 |
| killed (Code 159) | 0 |
| bytes read | 2,294.0 GB |
| rows read per call (mean) | 26,557,509 |
| result rows per call (mean) | 562.1 |
| p95 duration | 11,917 ms |
| distinct normalized query families | 9 |

p50/p99, per-family rows, and `EXPLAIN indexes = 1` for the dominant shape: **Stage Q** (`queries/CATALOGUE.md`); not run in Stage I.

Columns:

| column | type | codec | compressed | uncompressed | ratio | % of table |
|---|---|---|---|---|---|---|
| `block_time` | `DateTime64(3, 'UTC')` | CODEC(DoubleDelta, ZSTD(1)) | 119.5 MiB | 2,873.2 MiB | 24.04x | 0.3 % |
| `slot` | `UInt64` | none (LZ4 default) | 415.4 MiB | 2,873.2 MiB | 6.92x | 1.1 % |
| `signature` | `String` | none (LZ4 default) | 25,085.5 MiB | 31,894.8 MiB | 1.27x | 65.4 % |
| `event_index` | `Int32` | none (LZ4 default) | 250.5 MiB | 1,421.5 MiB | 5.67x | 0.7 % |
| `mint` | `String` | none (LZ4 default) | 107.7 MiB | 16,120.9 MiB | 149.69x | 0.3 % |
| `from_owner` | `String` | none (LZ4 default) | 4,483.6 MiB | 16,114.7 MiB | 3.59x | 11.7 % |
| `to_owner` | `String` | none (LZ4 default) | 6,055.6 MiB | 15,552.0 MiB | 2.57x | 15.8 % |
| `amount_raw` | `UInt64` | none (LZ4 default) | 1,740.3 MiB | 2,873.2 MiB | 1.65x | 4.5 % |
| `kind` | `LowCardinality(String)` | none (LZ4 default) | 5.4 MiB | 359.9 MiB | 66.58x | 0.0 % |
| `ingest_time` | `DateTime64(3, 'UTC')` | none (LZ4 default) | 95.5 MiB | 2,873.2 MiB | 30.10x | 0.2 % |
| `venue` | `LowCardinality(String)` | none (LZ4 default) | 1.7 MiB | 359.8 MiB | 211.75x | 0.0 % |
| `source` | `LowCardinality(String)` | none (LZ4 default) | 0.4 MiB | 18.4 MiB | 46.69x | 0.0 % |
| **total (columns)** | | | **38,361.1 MiB** | **93,335.0 MiB** | **2.43x** | 100 % |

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
