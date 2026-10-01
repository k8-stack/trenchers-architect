# T-programs_undecoded · `pulse.programs_undecoded`

**Opened:** 2026-10-01 · **Done:** — · **Verdict:** OPEN (Stage I inventoried; schema review in Stage S, change in Stage T)
**Evidence:** `tables/INVENTORY.md` (method, exact SQL, window). Numbers below are from those queries, run 2026-10-01 09:54-10:12 UTC as `ops_mcp_ro`.

## 1. What it is

**Purpose.** Windowed census of programs the decoder did not decode (parser-drift detection), with a sample of signatures; 14-day TTL.

**Writer.** st-indexer writer, `WriterEvent::UndecodedPrograms` → inserter persistence/clickhouse.rs:19447 (table const undecoded.rs:958). Cadence measured: 1,432 INSERT/day, 1,433 new parts/day.

**Readers (code, `solana-terminal` origin/main `d159c9f12`, outside `#[cfg(test)]` modules; max 5 files):**
  - `st-indexer/src/undecoded.rs`:413,1947
  - `st-indexer/src/persistence/clickhouse.rs`:18093
  - `st-indexer/src/bin/st-indexerd.rs`:25789

**Readers (production).** 0 SELECT/day touch it (first table in 0), 0 normalized families, 0 rows read per call for 0 result rows.

**First decision: REDESIGN.** #1/#4: no code reader (2 human reads in 6.4 d); `signatures` Array(String) sample = 89 % of column bytes at 1.04x; 1.4 k parts/day

## 2. Current state (production, 2026-10-01)

DDL (`system.tables.create_table_query` on prod, 2026-10-01 ~09:55 UTC):

```sql
CREATE TABLE pulse.programs_undecoded
(
    `chain` LowCardinality(String) DEFAULT 'solana',
    `window_start` DateTime64(3, 'UTC'),
    `program` String,
    `tx_count` UInt64,
    `undecoded_tx_count` UInt64,
    `known_mint_tx_count` UInt64,
    `ix_count` UInt64,
    `first_slot` UInt64,
    `last_slot` UInt64,
    `signatures` Array(String),
    `sampled` UInt8,
    `truncated` UInt8
)
ENGINE = ReplacingMergeTree
PARTITION BY toYYYYMMDD(window_start)
ORDER BY (program, window_start)
TTL toDateTime(window_start) + toIntervalDay(14)
SETTINGS index_granularity = 8192, ttl_only_drop_parts = 1
```

Storage:

| measure | value |
|---|---|
| rows | 2,140,373 |
| bytes on disk | 382.1 MiB |
| compression (uncompressed / compressed, data) | 1.49x |
| active / inactive parts | 31 / 12 |
| partitions | 7 (max 6 active parts in one partition) |
| growth (ops.ch_storage_snapshot 09-24 09:00 → 10-01 09:00, per day) | 304,605 rows, 54.4 MiB |

Writes (trailing 24 h to 2026-10-01 ~09:55 UTC):

| measure | value |
|---|---|
| INSERT statements (query_log, target = this table) | 1,432 |
| NewPart (part_log) / rows / MB | 1,433 / 362,466 / 81.4 MB |
| MergeParts bytes written | 445.9 MB |
| merge write amplification (merged / inserted bytes) | 5.5x |
| MutatePart (part_log) | 0 |
| ALTER / DELETE / DROP statements | 0 |

Reads (SELECT, trailing 24 h; attributed when this table is `tables[1]`; "any" counts every SELECT that touches it):

| measure | value |
|---|---|
| calls (first table) / calls (any position) | 0 / 0 |
| killed (Code 159) | 0 |
| bytes read | 0.0 GB |
| rows read per call (mean) | 0 |
| result rows per call (mean) | 0 |
| p95 duration | 0 ms |
| distinct normalized query families | 0 |

p50/p99, per-family rows, and `EXPLAIN indexes = 1` for the dominant shape: **Stage Q** (`queries/CATALOGUE.md`); not run in Stage I.

Columns:

| column | type | codec | compressed | uncompressed | ratio | % of table |
|---|---|---|---|---|---|---|
| `chain` | `LowCardinality(String)` | none (LZ4 default) | 0.0 MiB | 1.9 MiB | 186.75x | 0.0 % |
| `window_start` | `DateTime64(3, 'UTC')` | none (LZ4 default) | 2.6 MiB | 15.5 MiB | 5.96x | 0.7 % |
| `program` | `String` | none (LZ4 default) | 1.1 MiB | 86.4 MiB | 75.96x | 0.3 % |
| `tx_count` | `UInt64` | none (LZ4 default) | 5.2 MiB | 15.5 MiB | 2.96x | 1.4 % |
| `undecoded_tx_count` | `UInt64` | none (LZ4 default) | 3.1 MiB | 15.5 MiB | 4.96x | 0.9 % |
| `known_mint_tx_count` | `UInt64` | none (LZ4 default) | 5.0 MiB | 15.5 MiB | 3.09x | 1.4 % |
| `ix_count` | `UInt64` | none (LZ4 default) | 5.3 MiB | 15.5 MiB | 2.92x | 1.5 % |
| `first_slot` | `UInt64` | none (LZ4 default) | 7.6 MiB | 15.5 MiB | 2.03x | 2.1 % |
| `last_slot` | `UInt64` | none (LZ4 default) | 7.6 MiB | 15.5 MiB | 2.03x | 2.1 % |
| `signatures` | `Array(String)` | none (LZ4 default) | 323.7 MiB | 337.4 MiB | 1.04x | 89.4 % |
| `sampled` | `UInt8` | none (LZ4 default) | 0.5 MiB | 1.9 MiB | 3.78x | 0.1 % |
| `truncated` | `UInt8` | none (LZ4 default) | 0.3 MiB | 1.9 MiB | 7.47x | 0.1 % |
| **total (columns)** | | | **362.1 MiB** | **538.0 MiB** | **1.49x** | 100 % |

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
