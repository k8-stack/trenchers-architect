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

_Stage S, 2026-10-02 · source of the cross-table rules (X1-X9) and every [P#]/[L#] measurement: `tables/SCHEMA.md`._

**Current.** RMT(ver) ORDER BY mint, G 8192; 2.17 M rows, 127.4 MiB = 61.7 B/row; 10 active / 190 inactive parts; 162 k reads/day at 69.6 k rows/call

**Target.** same engine/key, G 256, ZSTD/T64

**Expected gain.** B/row 61.7 → ~47 (lab 62.3 → 47.7, −23 %); reconciler read 45.6 k → 2.6 k rows; sticky read (32 k/day) → RAM (Q-C1)

### Schema checklist (12 questions)

| # | question | answer (with the number that decides it) |
|---|---|---|
| 1 | need | all read by `holder_state_reader.rs` (meta lookup) and `holder_meta_sticky.rs` (supply); `writer_epoch` (11.9x, 0 bytes) is the fork/epoch audit stamp: keep; `ingest_time` 9.5 % of bytes, no reader → keep only as MATERIALIZED (no writer cost) but codec it. |
| 2 | types | `supply_raw` UInt128 → **UInt64 is correct** (SPL supply is u64 by protocol; sample max 1.0e18 [L6]) but the writer binds u128; narrowing saves ~1.6 B/row compressed: do it only when the writer struct changes (Stage W). `holders_est` UInt32 (max 3,060 in sample), `boot_epoch` UInt32 (max 56): T64 crops. |
| 3 | Nullable | none. |
| 4 | codecs | mint 1.06x → ZSTD(1); as_of / ver / ingest_time ZSTD(1); holders_est T64. 62.3 → 47.7 B/row [L6]. |
| 5 | sort / PK | `ORDER BY mint`; readers `mint IN (…) ORDER BY mint, ver DESC LIMIT 1 BY mint`. |
| 6 | partition | `tuple()`. |
| 7 | version | `RMT(ver)`; readers already resolve with `LIMIT 1 BY` / `argMax(…, ver)`. No deletes. |
| 8 | TTL | none (one row per mint after merge; 1.0 rows/mint in the sample). |
| 9 | indexes | none. |
| 10 | granularity | 256: EXPLAIN 10/10 parts × 1 granule = 45.6 k → 10 × 256 = 2.6 k. |
| 11 | settings | dedup window 10,000 (none today); no age-forced merge; 190 inactive parts are merge churn of 17.9 k inserts/day (W#9). |
| 12 | bytes / parts | 61.7 → ~47 B/row; 10 parts. |

### Target DDL

```sql
CREATE TABLE pulse.holder_book_meta_v2
(
    mint             String  CODEC(ZSTD(1)),
    complete         UInt8   CODEC(ZSTD(1)),
    boot_epoch       UInt32  CODEC(ZSTD(1)),
    holders_est      UInt32  CODEC(T64, ZSTD(1)),
    as_of            DateTime64(3, 'UTC') CODEC(ZSTD(1)),
    last_walk_slot   UInt64  CODEC(ZSTD(1)),
    armed_slot       UInt64  CODEC(ZSTD(1)),
    supply_raw       UInt128 DEFAULT 0 CODEC(ZSTD(1)),   -- UInt64 by protocol; narrow with the next writer-struct change
    supply_resolved  UInt8   DEFAULT 0 CODEC(ZSTD(1)),
    ver              UInt64  CODEC(ZSTD(1)),
    writer_epoch     UInt64  DEFAULT 0 CODEC(ZSTD(1)),
    ingest_time      DateTime64(3, 'UTC') MATERIALIZED now64(3) CODEC(ZSTD(1))
)
ENGINE = ReplacingMergeTree(ver)
PARTITION BY tuple()
ORDER BY mint
SETTINGS index_granularity = 256, non_replicated_deduplication_window = 10000;
```

### Bytes per row and rows per read (arithmetic)

- `holder_book_meta_lookup` 128.4 k calls × 45.6 k rows = 5.85 G rows/day → 128.4 k × 2.6 k = 0.33 G (−94 %). The multi-mint variant (2.9 k calls, `mint IN (…32)`) reads ≤ 32 × 10 × 256 = 82 k (today 903 k).
- Bytes 2.17 M × 47 ≈ 97 MiB.

### Dependencies and risk

- **Depends on:** none (writer/reader unchanged); build-beside + EXCHANGE
- **Risk:** Low: small table, build-beside + `INSERT SELECT` + `EXCHANGE TABLES` (pulse is Atomic), old table kept 7 days as the rollback.
- **Applied by:** T#6 point tables (holder_book_meta 256); Q-C1 for the sticky read

## 4. The change
Stage T.

## 5. Measured after (production, dated)
Stage T.

## 6. Verdict
Stage T.

## 7. Final document update
Stage T.
