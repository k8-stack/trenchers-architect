# T-graduations · `pulse.graduations`

**Opened:** 2026-10-01 · **Done:** — · **Verdict:** OPEN (Stage I inventoried; schema review in Stage S, change in Stage T)
**Evidence:** `tables/INVENTORY.md` (method, exact SQL, window). Numbers below are from those queries, run 2026-10-01 09:54-10:12 UTC as `ops_mcp_ro`.

## 1. What it is

**Purpose.** Bonding-curve graduation events (one per mint).

**Writer.** st-indexer writer, `WriterEvent::Graduate` → inserter persistence/clickhouse.rs:18685 (5 s). Cadence measured: 4,746 INSERT/day, 4,749 new parts/day.

**Readers (code, `solana-terminal` origin/main `d159c9f12`, outside `#[cfg(test)]` modules; max 5 files):**
  - `st-api/src/routes/internal_ai.rs`:1194,1451,1621
  - `st-indexer/src/token_card_backfill.rs`:699
  - `st-indexer/src/cohort_backfill.rs`:4266,4280,5519
  - `st-indexer/src/dev_ratio_reconciler.rs`:230,232,565
  - `st-indexer/src/terminal/marks.rs`:1715

**Readers (production).** 171,522 SELECT/day touch it (first table in 171,023), 21 normalized families, 38,369 rows read per call for 1.02 result rows.

**First decision: REDESIGN.** #10/#11: 171 k point reads/day at 38 k rows/call (0.35 TB/day) on a 337 k-row table; 829x merge amplification

## 2. Current state (production, 2026-10-01)

DDL (`system.tables.create_table_query` on prod, 2026-10-01 ~09:55 UTC):

```sql
CREATE TABLE pulse.graduations
(
    `block_time` DateTime64(3, 'UTC') CODEC(DoubleDelta, ZSTD(1)),
    `slot` UInt64,
    `signature` String,
    `mint` String,
    `version` LowCardinality(String),
    `target_dex` LowCardinality(String),
    `ingest_time` DateTime64(3, 'UTC') MATERIALIZED now64(3),
    `venue` LowCardinality(String) DEFAULT 'pump.fun'
)
ENGINE = ReplacingMergeTree(block_time)
PARTITION BY tuple()
ORDER BY mint
SETTINGS index_granularity = 8192, max_suspicious_broken_parts = 1000
```

Storage:

| measure | value |
|---|---|
| rows | 337,155 |
| bytes on disk | 47.6 MiB |
| compression (uncompressed / compressed, data) | 1.09x |
| active / inactive parts | 9 / 52 |
| partitions | 1 (max 9 active parts in one partition) |
| growth (ops.ch_storage_snapshot 09-24 09:00 → 10-01 09:00, per day) | 4,554 rows, 0.7 MiB |

Writes (trailing 24 h to 2026-10-01 ~09:55 UTC):

| measure | value |
|---|---|
| INSERT statements (query_log, target = this table) | 4,746 |
| NewPart (part_log) / rows / MB | 4,749 / 5,547 / 5.1 MB |
| MergeParts bytes written | 4,230.2 MB |
| merge write amplification (merged / inserted bytes) | 829.5x |
| MutatePart (part_log) | 0 |
| ALTER / DELETE / DROP statements | 0 |

Reads (SELECT, trailing 24 h; attributed when this table is `tables[1]`; "any" counts every SELECT that touches it):

| measure | value |
|---|---|
| calls (first table) / calls (any position) | 171,023 / 171,522 |
| killed (Code 159) | 0 |
| bytes read | 345.6 GB |
| rows read per call (mean) | 38,369 |
| result rows per call (mean) | 1.02 |
| p95 duration | 9 ms |
| distinct normalized query families | 21 |

p50/p99, per-family rows, and `EXPLAIN indexes = 1` for the dominant shape: **Stage Q** (`queries/CATALOGUE.md`); not run in Stage I.

Columns:

| column | type | codec | compressed | uncompressed | ratio | % of table |
|---|---|---|---|---|---|---|
| `block_time` | `DateTime64(3, 'UTC')` | CODEC(DoubleDelta, ZSTD(1)) | 1.4 MiB | 2.1 MiB | 1.50x | 3.6 % |
| `slot` | `UInt64` | none (LZ4 default) | 1.3 MiB | 2.1 MiB | 1.60x | 3.4 % |
| `signature` | `String` | none (LZ4 default) | 23.6 MiB | 23.5 MiB | 1.00x | 60.4 % |
| `mint` | `String` | none (LZ4 default) | 11.7 MiB | 11.9 MiB | 1.02x | 29.9 % |
| `version` | `LowCardinality(String)` | none (LZ4 default) | 0.1 MiB | 0.3 MiB | 2.14x | 0.3 % |
| `target_dex` | `LowCardinality(String)` | none (LZ4 default) | 0.1 MiB | 0.3 MiB | 1.97x | 0.3 % |
| `ingest_time` | `DateTime64(3, 'UTC')` | none (LZ4 default) | 0.7 MiB | 2.1 MiB | 3.20x | 1.7 % |
| `venue` | `LowCardinality(String)` | none (LZ4 default) | 0.1 MiB | 0.3 MiB | 2.05x | 0.3 % |
| **total (columns)** | | | **39.0 MiB** | **42.5 MiB** | **1.09x** | 100 % |

Source: `system.columns` (compressed/uncompressed over active parts); % = share of the summed column bytes (marks, primary index and skip indexes are outside this sum).

## 3. Best possible

_Stage S, 2026-10-02 · source of the cross-table rules (X1-X9) and every [P#]/[L#] measurement: `tables/SCHEMA.md`._

**Current.** RMT(block_time) ORDER BY mint, G 8192; 337 k rows, 47.6 MiB = 148 B/row; 9 parts; 171 k reads/day at 38 k rows/call; 829x merge amp

**Target.** RMT(ingest_time), G 256, ZSTD

**Expected gain.** B/row 148 → ~111 (lab 150 → 112.7, −25 %); point 35.9 k → 2.3 k rows; calls → ~0 (Q-C1)

### Schema checklist (12 questions)

| # | question | answer (with the number that decides it) |
|---|---|---|
| 1 | need | block_time, slot, mint, target_dex, version read (`cohort_backfill`, `dev_ratio_reconciler`, `marks.rs`, `internal_ai`); signature (60 % of bytes) read by `internal_ai.rs`/marks for links: keep. |
| 2 | types | version (v1, v2) and target_dex (5 values) [L5] already LowCardinality; nothing to narrow. |
| 3 | Nullable | none. |
| 4 | codecs | signature 1.00x, mint 1.02x → ZSTD(1); table 150 → 112.7 B/row [L5]. |
| 5 | sort / PK | `ORDER BY mint` (all readers `mint = ?`). |
| 6 | partition | `tuple()`. |
| 7 | version | same defect as creates (`RMT(block_time)` ties) → `RMT(ingest_time)`; 1.0 rows/mint in the sample. |
| 8 | TTL | none (4.5 k rows/day). |
| 9 | indexes | none. |
| 10 | granularity | 256: EXPLAIN 4 parts × 8,192 = 35.7 k → 9 × 256 = 2.3 k. |
| 11 | settings | dedup 10,000; 829x merge amp is cadence (4.7 k inserts/day of ~1 row): W#9. |
| 12 | bytes / parts | 148 → ~111 B/row; 9 parts. |

### Target DDL

```sql
CREATE TABLE pulse.graduations_v2
(
    block_time   DateTime64(3, 'UTC') CODEC(ZSTD(1)),
    slot         UInt64 CODEC(ZSTD(1)),
    signature    String CODEC(ZSTD(1)),
    mint         String CODEC(ZSTD(1)),
    version      LowCardinality(String) CODEC(ZSTD(1)),
    target_dex   LowCardinality(String) CODEC(ZSTD(1)),
    ingest_time  DateTime64(3, 'UTC') MATERIALIZED now64(3) CODEC(ZSTD(1)),
    venue        LowCardinality(String) DEFAULT 'pump.fun' CODEC(ZSTD(1))
)
ENGINE = ReplacingMergeTree(ingest_time)
PARTITION BY tuple()
ORDER BY mint
SETTINGS index_granularity = 256, non_replicated_deduplication_window = 10000;
```

### Bytes per row and rows per read (arithmetic)

- 168 k calls × 35.9 k = 6.0 G rows/day → after Q-C1 ~0; any residual call 2.3 k rows.
- Bytes 337 k × 111 ≈ 36 MiB.

### Dependencies and risk

- **Depends on:** none; build-beside + EXCHANGE
- **Risk:** Low: small table, build-beside + `INSERT SELECT` + `EXCHANGE TABLES` (pulse is Atomic), old table kept 7 days as the rollback.
- **Applied by:** Q-C1 (registry `graduated_at`) then T#6

## 4. The change
Stage T.

## 5. Measured after (production, dated)
Stage T.

## 6. Verdict
Stage T.

## 7. Final document update
Stage T.
