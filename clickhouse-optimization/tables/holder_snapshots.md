# T-holder_snapshots · `pulse.holder_snapshots`

**Opened:** 2026-10-01 · **Done:** — · **Verdict:** OPEN (Stage I inventoried; schema review in Stage S, change in Stage T)
**Evidence:** `tables/INVENTORY.md` (method, exact SQL, window). Numbers below are from those queries, run 2026-10-01 09:54-10:12 UTC as `ops_mcp_ro`.

## 1. What it is

**Purpose.** Periodic holder-count / top-10 / dev % snapshots per mint with the top owners array.

**Writer.** st-indexer writer, `WriterEvent::HolderSnapshot` → inserter persistence/clickhouse.rs:19113 (5 s). Cadence measured: 2,137 INSERT/day, 2,138 new parts/day.

**Readers (code, `solana-terminal` origin/main `d159c9f12`, outside `#[cfg(test)]` modules; max 5 files):**
  - `st-indexer/src/cohort_backfill.rs`:5509
  - `st-indexer/src/holder_snapshot_read.rs`:227,266

**Readers (production).** 42,550 SELECT/day touch it (first table in 42,550), 4 normalized families, 33,955 rows read per call for 0.25 result rows.

**First decision: REDESIGN.** #10/#8: 42.5 k reads/day at 34 k rows/call for 0.25 rows; no TTL; `top_owners` Array(String) 75 % of column bytes

## 2. Current state (production, 2026-10-01)

DDL (`system.tables.create_table_query` on prod, 2026-10-01 ~09:55 UTC):

```sql
CREATE TABLE pulse.holder_snapshots
(
    `mint` String,
    `ts` DateTime64(3, 'UTC'),
    `holders` UInt32,
    `top10_pct` Float64,
    `dev_pct` Float64,
    `top_owners` Array(String),
    `top_balances` Array(UInt64),
    `source` LowCardinality(String),
    `venue` LowCardinality(String) DEFAULT 'pump.fun'
)
ENGINE = ReplacingMergeTree(ts)
ORDER BY (mint, ts)
SETTINGS index_granularity = 8192, max_suspicious_broken_parts = 1000
```

Storage:

| measure | value |
|---|---|
| rows | 1,590,605 |
| bytes on disk | 455.8 MiB |
| compression (uncompressed / compressed, data) | 2.74x |
| active / inactive parts | 10 / 18 |
| partitions | 1 (max 10 active parts in one partition) |
| growth (ops.ch_storage_snapshot 09-24 09:00 → 10-01 09:00, per day) | 4,902 rows, 1.3 MiB |

Writes (trailing 24 h to 2026-10-01 ~09:55 UTC):

| measure | value |
|---|---|
| INSERT statements (query_log, target = this table) | 2,137 |
| NewPart (part_log) / rows / MB | 2,138 / 4,546 / 5.3 MB |
| MergeParts bytes written | 819.2 MB |
| merge write amplification (merged / inserted bytes) | 154.6x |
| MutatePart (part_log) | 0 |
| ALTER / DELETE / DROP statements | 0 |

Reads (SELECT, trailing 24 h; attributed when this table is `tables[1]`; "any" counts every SELECT that touches it):

| measure | value |
|---|---|
| calls (first table) / calls (any position) | 42,550 / 42,550 |
| killed (Code 159) | 0 |
| bytes read | 77.9 GB |
| rows read per call (mean) | 33,955 |
| result rows per call (mean) | 0.25 |
| p95 duration | 12 ms |
| distinct normalized query families | 4 |

p50/p99, per-family rows, and `EXPLAIN indexes = 1` for the dominant shape: **Stage Q** (`queries/CATALOGUE.md`); not run in Stage I.

Columns:

| column | type | codec | compressed | uncompressed | ratio | % of table |
|---|---|---|---|---|---|---|
| `mint` | `String` | none (LZ4 default) | 22.7 MiB | 67.9 MiB | 2.99x | 5.0 % |
| `ts` | `DateTime64(3, 'UTC')` | none (LZ4 default) | 8.8 MiB | 12.1 MiB | 1.38x | 1.9 % |
| `holders` | `UInt32` | none (LZ4 default) | 3.0 MiB | 6.0 MiB | 2.01x | 0.7 % |
| `top10_pct` | `Float64` | none (LZ4 default) | 7.2 MiB | 12.1 MiB | 1.69x | 1.6 % |
| `dev_pct` | `Float64` | none (LZ4 default) | 1.0 MiB | 12.1 MiB | 12.44x | 0.2 % |
| `top_owners` | `Array(String)` | none (LZ4 default) | 337.1 MiB | 952.2 MiB | 2.82x | 74.5 % |
| `top_balances` | `Array(UInt64)` | none (LZ4 default) | 72.0 MiB | 179.4 MiB | 2.49x | 15.9 % |
| `source` | `LowCardinality(String)` | none (LZ4 default) | 0.6 MiB | 1.5 MiB | 2.57x | 0.1 % |
| `venue` | `LowCardinality(String)` | none (LZ4 default) | 0.5 MiB | 1.5 MiB | 3.27x | 0.1 % |
| **total (columns)** | | | **452.8 MiB** | **1,245.0 MiB** | **2.75x** | 100 % |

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
