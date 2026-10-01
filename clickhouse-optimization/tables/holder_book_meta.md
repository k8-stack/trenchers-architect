# T-holder_book_meta · `pulse.holder_book_meta`

**Opened:** 2026-10-01 · **Done:** — · **Verdict:** OPEN (Stage I inventoried; schema review in Stage S, change in Stage T)
**Evidence:** `tables/INVENTORY.md` (method, exact SQL, window). Numbers below are from those queries, run 2026-10-01 09:54-10:12 UTC as `ops_mcp_ro`.

## 1. What it is

**Purpose.** Per-mint holder-book metadata (completeness, holders estimate, supply, walk slots), versioned.

**Writer.** st-indexer writer, `WriterEvent::HolderBookMeta` → inserter persistence/clickhouse.rs:19041 (5 s). Cadence measured: 17,878 INSERT/day, 17,879 new parts/day.

**Readers (code, `solana-terminal` origin/main `d159c9f12`, outside `#[cfg(test)]` modules; max 5 files):**
  - `st-indexer/src/holder_state_reader.rs`:836
  - `st-indexer/src/holder_meta_sticky.rs`:237

**Readers (production).** 162,282 SELECT/day touch it (first table in 162,280), 9 normalized families, 69,611 rows read per call for 1.03 result rows.

**First decision: REDESIGN.** #10/#11: 162 k reads/day at 69.6 k rows/call for 1 row (0.6 TB/day); 17.9 k inserts/day, 125x merge amplification, 190 inactive parts

## 2. Current state (production, 2026-10-01)

DDL (`system.tables.create_table_query` on prod, 2026-10-01 ~09:55 UTC):

```sql
CREATE TABLE pulse.holder_book_meta
(
    `mint` String,
    `complete` UInt8,
    `boot_epoch` UInt32,
    `holders_est` UInt32,
    `as_of` DateTime64(3, 'UTC'),
    `last_walk_slot` UInt64,
    `armed_slot` UInt64,
    `supply_raw` UInt128 DEFAULT 0,
    `supply_resolved` UInt8 DEFAULT 0,
    `ver` UInt64,
    `writer_epoch` UInt64 DEFAULT 0,
    `ingest_time` DateTime64(3, 'UTC') MATERIALIZED now64(3)
)
ENGINE = ReplacingMergeTree(ver)
ORDER BY mint
SETTINGS index_granularity = 8192
```

Storage:

| measure | value |
|---|---|
| rows | 2,166,263 |
| bytes on disk | 127.4 MiB |
| compression (uncompressed / compressed, data) | 1.40x |
| active / inactive parts | 10 / 190 |
| partitions | 1 (max 10 active parts in one partition) |
| growth (ops.ch_storage_snapshot 09-24 09:00 → 10-01 09:00, per day) | 57,682 rows, 3.4 MiB |

Writes (trailing 24 h to 2026-10-01 ~09:55 UTC):

| measure | value |
|---|---|
| INSERT statements (query_log, target = this table) | 17,878 |
| NewPart (part_log) / rows / MB | 17,879 / 479,256 / 56.8 MB |
| MergeParts bytes written | 7,117.2 MB |
| merge write amplification (merged / inserted bytes) | 125.3x |
| MutatePart (part_log) | 0 |
| ALTER / DELETE / DROP statements | 0 |

Reads (SELECT, trailing 24 h; attributed when this table is `tables[1]`; "any" counts every SELECT that touches it):

| measure | value |
|---|---|
| calls (first table) / calls (any position) | 162,280 / 162,282 |
| killed (Code 159) | 6 |
| bytes read | 624.1 GB |
| rows read per call (mean) | 69,611 |
| result rows per call (mean) | 1.03 |
| p95 duration | 23 ms |
| distinct normalized query families | 9 |

p50/p99, per-family rows, and `EXPLAIN indexes = 1` for the dominant shape: **Stage Q** (`queries/CATALOGUE.md`); not run in Stage I.

Columns:

| column | type | codec | compressed | uncompressed | ratio | % of table |
|---|---|---|---|---|---|---|
| `mint` | `String` | none (LZ4 default) | 82.7 MiB | 87.9 MiB | 1.06x | 68.6 % |
| `complete` | `UInt8` | none (LZ4 default) | 0.0 MiB | 0.0 MiB | 1.73x | 0.0 % |
| `boot_epoch` | `UInt32` | none (LZ4 default) | 0.0 MiB | 0.1 MiB | 1.84x | 0.0 % |
| `holders_est` | `UInt32` | none (LZ4 default) | 0.0 MiB | 0.0 MiB | 1.36x | 0.0 % |
| `as_of` | `DateTime64(3, 'UTC')` | none (LZ4 default) | 11.5 MiB | 15.6 MiB | 1.36x | 9.5 % |
| `last_walk_slot` | `UInt64` | none (LZ4 default) | 0.1 MiB | 0.1 MiB | 1.74x | 0.1 % |
| `armed_slot` | `UInt64` | none (LZ4 default) | 0.1 MiB | 0.1 MiB | 1.76x | 0.1 % |
| `supply_raw` | `UInt128` | none (LZ4 default) | 3.3 MiB | 31.3 MiB | 9.50x | 2.7 % |
| `supply_resolved` | `UInt8` | none (LZ4 default) | 1.1 MiB | 2.0 MiB | 1.75x | 0.9 % |
| `ver` | `UInt64` | none (LZ4 default) | 10.3 MiB | 15.6 MiB | 1.52x | 8.5 % |
| `writer_epoch` | `UInt64` | none (LZ4 default) | 0.0 MiB | 0.0 MiB | 11.92x | 0.0 % |
| `ingest_time` | `DateTime64(3, 'UTC')` | none (LZ4 default) | 11.4 MiB | 15.6 MiB | 1.37x | 9.5 % |
| **total (columns)** | | | **120.6 MiB** | **168.4 MiB** | **1.40x** | 100 % |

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
