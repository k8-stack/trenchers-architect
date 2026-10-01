# T-cohorts · `pulse.cohorts`

**Opened:** 2026-10-01 · **Done:** — · **Verdict:** OPEN (Stage I inventoried; schema review in Stage S, change in Stage T)
**Evidence:** `tables/INVENTORY.md` (method, exact SQL, window). Numbers below are from those queries, run 2026-10-01 09:54-10:12 UTC as `ops_mcp_ro`.

## 1. What it is

**Purpose.** Per-mint sniper / bundler / insider wallet lists (arrays), re-appended on every update.

**Writer.** st-indexer writer, `WriterEvent::Cohort` → inserter persistence/clickhouse.rs:18704 (5 s). Cadence measured: 12,148 INSERT/day, 12,149 new parts/day.

**Readers (code, `solana-terminal` origin/main `d159c9f12`, outside `#[cfg(test)]` modules; max 5 files):**
  - `st-api/src/routes/internal_ai.rs`:2044
  - `st-indexer/src/cohort_backfill.rs`:1927,2383,7013
  - `st-indexer/src/insider_shape.rs`:11

**Readers (production).** 24,345 SELECT/day touch it (first table in 24,346), 4 normalized families, 41,135 rows read per call for 0.56 result rows.

**First decision: REDESIGN.** #10/#4: point reads 24 k/day at 41 k rows/call for 0.56 rows; `bundlers` Array(String) 60 % of column bytes at 1.04x; 2.0 GB/day written for 167 k rows (12 KB/row re-append)

## 2. Current state (production, 2026-10-01)

DDL (`system.tables.create_table_query` on prod, 2026-10-01 ~09:55 UTC):

```sql
CREATE TABLE pulse.cohorts
(
    `mint` String,
    `creator` String,
    `create_slot` UInt64,
    `anchored` UInt8,
    `snipers` Array(String),
    `bundlers` Array(String),
    `insiders` Array(String),
    `updated_at` DateTime64(3, 'UTC'),
    `venue` LowCardinality(String) DEFAULT 'pump.fun',
    `sniper_window` UInt8 DEFAULT 0
)
ENGINE = ReplacingMergeTree(updated_at)
ORDER BY mint
SETTINGS index_granularity = 8192, max_suspicious_broken_parts = 1000
```

Storage:

| measure | value |
|---|---|
| rows | 4,285,125 |
| bytes on disk | 2,279.6 MiB |
| compression (uncompressed / compressed, data) | 1.12x |
| active / inactive parts | 15 / 85 |
| partitions | 1 (max 16 active parts in one partition) |
| growth (ops.ch_storage_snapshot 09-24 09:00 → 10-01 09:00, per day) | 54,971 rows, 64.4 MiB |

Writes (trailing 24 h to 2026-10-01 ~09:55 UTC):

| measure | value |
|---|---|
| INSERT statements (query_log, target = this table) | 12,148 |
| NewPart (part_log) / rows / MB | 12,149 / 167,342 / 1,708.6 MB |
| MergeParts bytes written | 5,957.5 MB |
| merge write amplification (merged / inserted bytes) | 3.5x |
| MutatePart (part_log) | 0 |
| ALTER / DELETE / DROP statements | 0 |

Reads (SELECT, trailing 24 h; attributed when this table is `tables[1]`; "any" counts every SELECT that touches it):

| measure | value |
|---|---|
| calls (first table) / calls (any position) | 24,346 / 24,345 |
| killed (Code 159) | 0 |
| bytes read | 159.6 GB |
| rows read per call (mean) | 41,135 |
| result rows per call (mean) | 0.56 |
| p95 duration | 92 ms |
| distinct normalized query families | 4 |

p50/p99, per-family rows, and `EXPLAIN indexes = 1` for the dominant shape: **Stage Q** (`queries/CATALOGUE.md`); not run in Stage I.

Columns:

| column | type | codec | compressed | uncompressed | ratio | % of table |
|---|---|---|---|---|---|---|
| `mint` | `String` | none (LZ4 default) | 171.4 MiB | 183.6 MiB | 1.07x | 7.5 % |
| `creator` | `String` | none (LZ4 default) | 162.8 MiB | 182.6 MiB | 1.12x | 7.1 % |
| `create_slot` | `UInt64` | none (LZ4 default) | 20.7 MiB | 32.7 MiB | 1.58x | 0.9 % |
| `anchored` | `UInt8` | none (LZ4 default) | 0.8 MiB | 4.1 MiB | 5.01x | 0.0 % |
| `snipers` | `Array(String)` | none (LZ4 default) | 444.1 MiB | 571.7 MiB | 1.29x | 19.5 % |
| `bundlers` | `Array(String)` | none (LZ4 default) | 1,361.6 MiB | 1,414.2 MiB | 1.04x | 59.8 % |
| `insiders` | `Array(String)` | none (LZ4 default) | 90.2 MiB | 130.3 MiB | 1.45x | 4.0 % |
| `updated_at` | `DateTime64(3, 'UTC')` | none (LZ4 default) | 24.7 MiB | 32.7 MiB | 1.32x | 1.1 % |
| `venue` | `LowCardinality(String)` | none (LZ4 default) | 1.4 MiB | 4.1 MiB | 2.87x | 0.1 % |
| `sniper_window` | `UInt8` | none (LZ4 default) | 0.3 MiB | 1.7 MiB | 6.06x | 0.0 % |
| **total (columns)** | | | **2,277.9 MiB** | **2,557.7 MiB** | **1.12x** | 100 % |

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
