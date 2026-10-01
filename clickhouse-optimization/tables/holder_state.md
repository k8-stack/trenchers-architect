# T-holder_state · `pulse.holder_state`

**Opened:** 2026-10-01 · **Done:** — · **Verdict:** OPEN (Stage I inventoried; schema review in Stage S, change in Stage T)
**Evidence:** `tables/INVENTORY.md` (method, exact SQL, window). Numbers below are from those queries, run 2026-10-01 09:54-10:12 UTC as `ops_mcp_ro`.

## 1. What it is

**Purpose.** Latest token balance per (mint, owner) as a versioned ReplacingMergeTree; the holders tab / holder counts / completeness signal.

**Writer.** st-indexer writer, `WriterEvent::HolderState` → inserter persistence/clickhouse.rs:19082 (5 s). Cadence measured: 17,429 INSERT/day, 17,430 new parts/day.

**Readers (code, `solana-terminal` origin/main `d159c9f12`, outside `#[cfg(test)]` modules; max 5 files):**
  - `st-indexer/src/holder_state_reader.rs`:857,873
  - `st-indexer/src/holder_hydrate.rs`:589
  - `st-indexer/src/persistence/schema_fingerprint.rs`:11

**Readers (production).** 5,711 SELECT/day touch it (first table in 5,710), 41 normalized families, 2,199,930 rows read per call for 45.46 result rows.

**First decision: REDESIGN.** #8/#7/#4: no TTL, +8.3 M rows/day (+459 MiB/day), 2.2 M rows/call for 45 result rows; `owner` 77 % of column bytes at 1.00x

## 2. Current state (production, 2026-10-01)

DDL (`system.tables.create_table_query` on prod, 2026-10-01 ~09:55 UTC):

```sql
CREATE TABLE pulse.holder_state
(
    `mint` String,
    `owner` String,
    `balance_raw` UInt64,
    `slot` UInt64,
    `boot_epoch` UInt32,
    `ver` UInt64,
    `source` LowCardinality(String),
    `writer_epoch` UInt64 DEFAULT 0,
    `ingest_time` DateTime64(3, 'UTC') MATERIALIZED now64(3)
)
ENGINE = ReplacingMergeTree(ver)
ORDER BY (mint, owner)
SETTINGS index_granularity = 8192, non_replicated_deduplication_window = 1000
```

Storage:

| measure | value |
|---|---|
| rows | 169,107,332 |
| bytes on disk | 9,349.5 MiB |
| compression (uncompressed / compressed, data) | 2.19x |
| active / inactive parts | 20 / 125 |
| partitions | 1 (max 19 active parts in one partition) |
| growth (ops.ch_storage_snapshot 09-24 09:00 → 10-01 09:00, per day) | 8,331,658 rows, 458.6 MiB |

Writes (trailing 24 h to 2026-10-01 ~09:55 UTC):

| measure | value |
|---|---|
| INSERT statements (query_log, target = this table) | 17,429 |
| NewPart (part_log) / rows / MB | 17,430 / 33,979,131 / 1,948.1 MB |
| MergeParts bytes written | 9,999.7 MB |
| merge write amplification (merged / inserted bytes) | 5.1x |
| MutatePart (part_log) | 0 |
| ALTER / DELETE / DROP statements | 0 |

Reads (SELECT, trailing 24 h; attributed when this table is `tables[1]`; "any" counts every SELECT that touches it):

| measure | value |
|---|---|
| calls (first table) / calls (any position) | 5,710 / 5,711 |
| killed (Code 159) | 1 |
| bytes read | 1,004.4 GB |
| rows read per call (mean) | 2,199,930 |
| result rows per call (mean) | 45.46 |
| p95 duration | 873 ms |
| distinct normalized query families | 41 |

p50/p99, per-family rows, and `EXPLAIN indexes = 1` for the dominant shape: **Stage Q** (`queries/CATALOGUE.md`); not run in Stage I.

Columns:

| column | type | codec | compressed | uncompressed | ratio | % of table |
|---|---|---|---|---|---|---|
| `mint` | `String` | none (LZ4 default) | 76.9 MiB | 7,233.3 MiB | 94.09x | 0.8 % |
| `owner` | `String` | none (LZ4 default) | 7,236.7 MiB | 7,247.8 MiB | 1.00x | 77.4 % |
| `balance_raw` | `UInt64` | none (LZ4 default) | 617.6 MiB | 1,290.1 MiB | 2.09x | 6.6 % |
| `slot` | `UInt64` | none (LZ4 default) | 382.2 MiB | 1,290.1 MiB | 3.38x | 4.1 % |
| `boot_epoch` | `UInt32` | none (LZ4 default) | 52.6 MiB | 645.1 MiB | 12.27x | 0.6 % |
| `ver` | `UInt64` | none (LZ4 default) | 671.4 MiB | 1,290.1 MiB | 1.92x | 7.2 % |
| `source` | `LowCardinality(String)` | none (LZ4 default) | 23.6 MiB | 161.6 MiB | 6.84x | 0.3 % |
| `writer_epoch` | `UInt64` | none (LZ4 default) | 0.0 MiB | 0.2 MiB | 131.81x | 0.0 % |
| `ingest_time` | `DateTime64(3, 'UTC')` | none (LZ4 default) | 286.5 MiB | 1,290.1 MiB | 4.50x | 3.1 % |
| **total (columns)** | | | **9,347.6 MiB** | **20,448.5 MiB** | **2.19x** | 100 % |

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
