# T-creates · `pulse.creates`

**Opened:** 2026-10-01 · **Done:** — · **Verdict:** OPEN (Stage I inventoried; schema review in Stage S, change in Stage T)
**Evidence:** `tables/INVENTORY.md` (method, exact SQL, window). Numbers below are from those queries, run 2026-10-01 09:54-10:12 UTC as `ops_mcp_ro`.

## 1. What it is

**Purpose.** Token creation events (one per mint): name, symbol, uri, creator, slot; point lookups by mint, creator projection, search indexes.

**Writer.** st-indexer writer, `WriterEvent::Create` → inserter persistence/clickhouse.rs:18664 (5 s). Cadence measured: 16,823 INSERT/day, 16,824 new parts/day.

**Readers (code, `solana-terminal` origin/main `d159c9f12`, outside `#[cfg(test)]` modules; max 5 files):**
  - `st-api/src/clickhouse_trades.rs`:347
  - `st-api/src/routes/internal_ai.rs`:1450,1610
  - `st-indexer/src/stonkfun_backfill.rs`:404,423
  - `st-indexer/src/identity_ch.rs`:259
  - `st-indexer/src/ch_bounds.rs`:797
  - … 12 more files (grep `FROM pulse.creates` outside test modules, `38` sites)

**Readers (production).** 179,021 SELECT/day touch it (first table in 179,024), 73 normalized families, 169,145 rows read per call for 83.8 result rows.

**First decision: REDESIGN.** #10/#11: 179 k reads/day at 169 k rows/call (point LIMIT 1 ~80 k) = 1.9 TB/day; 14 parts x 8,192 granularity; 179x merge amplification

## 2. Current state (production, 2026-10-01)

DDL (`system.tables.create_table_query` on prod, 2026-10-01 ~09:55 UTC):

```sql
CREATE TABLE pulse.creates
(
    `block_time` DateTime64(3, 'UTC') CODEC(DoubleDelta, ZSTD(1)),
    `slot` UInt64,
    `signature` String,
    `mint` String,
    `creator` String,
    `name` String,
    `symbol` String,
    `uri` String,
    `ingest_time` DateTime64(3, 'UTC') MATERIALIZED now64(3),
    `venue` LowCardinality(String) DEFAULT 'pump.fun',
    INDEX idx_symbol_lc lower(symbol) TYPE bloom_filter(0.01) GRANULARITY 4,
    INDEX idx_name_ngram lower(name) TYPE ngrambf_v1(3, 4096, 2, 0) GRANULARITY 4,
    PROJECTION p_by_creator (SELECT creator, mint, block_time ORDER BY creator, mint)
)
ENGINE = ReplacingMergeTree(block_time)
PARTITION BY tuple()
ORDER BY mint
SETTINGS index_granularity = 8192, max_suspicious_broken_parts = 1000, deduplicate_merge_projection_mode = 'rebuild'
```

Storage:

| measure | value |
|---|---|
| rows | 4,235,957 |
| bytes on disk | 1,214.8 MiB |
| compression (uncompressed / compressed, data) | 1.20x |
| active / inactive parts | 14 / 184 |
| partitions | 1 (max 14 active parts in one partition) |
| growth (ops.ch_storage_snapshot 09-24 09:00 → 10-01 09:00, per day) | 57,004 rows, 16.3 MiB |

Writes (trailing 24 h to 2026-10-01 ~09:55 UTC):

| measure | value |
|---|---|
| INSERT statements (query_log, target = this table) | 16,823 |
| NewPart (part_log) / rows / MB | 16,824 / 59,593 / 58.2 MB |
| MergeParts bytes written | 10,446.4 MB |
| merge write amplification (merged / inserted bytes) | 179.5x |
| MutatePart (part_log) | 0 |
| ALTER / DELETE / DROP statements | 0 |

Reads (SELECT, trailing 24 h; attributed when this table is `tables[1]`; "any" counts every SELECT that touches it):

| measure | value |
|---|---|
| calls (first table) / calls (any position) | 179,024 / 179,021 |
| killed (Code 159) | 1 |
| bytes read | 1,938.1 GB |
| rows read per call (mean) | 169,145 |
| result rows per call (mean) | 83.8 |
| p95 duration | 23 ms |
| distinct normalized query families | 73 |

p50/p99, per-family rows, and `EXPLAIN indexes = 1` for the dominant shape: **Stage Q** (`queries/CATALOGUE.md`); not run in Stage I.

Columns:

| column | type | codec | compressed | uncompressed | ratio | % of table |
|---|---|---|---|---|---|---|
| `block_time` | `DateTime64(3, 'UTC')` | CODEC(DoubleDelta, ZSTD(1)) | 20.1 MiB | 32.0 MiB | 1.59x | 2.1 % |
| `slot` | `UInt64` | none (LZ4 default) | 18.9 MiB | 30.5 MiB | 1.61x | 2.0 % |
| `signature` | `String` | none (LZ4 default) | 347.6 MiB | 349.2 MiB | 1.00x | 36.6 % |
| `mint` | `String` | none (LZ4 default) | 168.4 MiB | 179.5 MiB | 1.07x | 17.7 % |
| `creator` | `String` | none (LZ4 default) | 159.0 MiB | 179.4 MiB | 1.13x | 16.7 % |
| `name` | `String` | none (LZ4 default) | 44.5 MiB | 50.6 MiB | 1.14x | 4.7 % |
| `symbol` | `String` | none (LZ4 default) | 23.1 MiB | 24.4 MiB | 1.06x | 2.4 % |
| `uri` | `String` | none (LZ4 default) | 156.8 MiB | 258.3 MiB | 1.65x | 16.5 % |
| `ingest_time` | `DateTime64(3, 'UTC')` | none (LZ4 default) | 10.8 MiB | 32.0 MiB | 2.96x | 1.1 % |
| `venue` | `LowCardinality(String)` | none (LZ4 default) | 1.3 MiB | 4.0 MiB | 3.00x | 0.1 % |
| **total (columns)** | | | **950.5 MiB** | **1,139.8 MiB** | **1.20x** | 100 % |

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
