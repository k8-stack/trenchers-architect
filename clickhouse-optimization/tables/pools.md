# T-pools · `pulse.pools`

**Opened:** 2026-10-01 · **Done:** — · **Verdict:** OPEN (Stage I inventoried; schema review in Stage S, change in Stage T)
**Evidence:** `tables/INVENTORY.md` (method, exact SQL, window). Numbers below are from those queries, run 2026-10-01 09:54-10:12 UTC as `ops_mcp_ro`.

## 1. What it is

**Purpose.** Pool topology per (mint, venue, pool): quote mint, reserves, decimals, kind; versioned.

**Writer.** st-indexer pool_topology.rs:401 `INSERT INTO pulse.pools … VALUES` (5 s cadence by count). Cadence measured: 17,335 INSERT/day, 17,336 new parts/day.

**Readers (code, `solana-terminal` origin/main `d159c9f12`, outside `#[cfg(test)]` modules; max 5 files):**
  - `st-indexer/src/pool_topology.rs`:6,902,1335,1401
  - `st-indexer/src/unpriced_reprice.rs`:1718,1720
  - `st-indexer/src/quote_price_pool.rs`:513,520
  - `st-indexer/src/persistence/clickhouse.rs`:13539,13603,32395,32444
  - `st-indexer/src/terminal/pools.rs`:243,1278,1449,1577
  - … 1 more files (grep `FROM pulse.pools` outside test modules, `19` sites)

**Readers (production).** 2,005 SELECT/day touch it (first table in 2,000), 21 normalized families, 349,746 rows read per call for 9.33 result rows.

**First decision: REDESIGN.** #11/#5: 4.9 M rows/day re-appended into a 372 k-row table (13x its size/day); reads scan ~the whole table (350 k rows/call)

## 2. Current state (production, 2026-10-01)

DDL (`system.tables.create_table_query` on prod, 2026-10-01 ~09:55 UTC):

```sql
CREATE TABLE pulse.pools
(
    `mint` String,
    `venue` LowCardinality(String),
    `pool` String,
    `base_vault` String,
    `quote_vault` String,
    `quote_mint` String,
    `discovered_slot` UInt64,
    `retired` UInt8 DEFAULT 0,
    `ver` UInt64,
    `writer_epoch` UInt64 DEFAULT 0,
    `ingest_time` DateTime64(3, 'UTC') MATERIALIZED now64(3),
    `sol_reserve_lamports` UInt64 DEFAULT 0,
    `quote_decimals` UInt8 DEFAULT 0,
    `base_decimals` UInt8 DEFAULT 0,
    `pool_kind` LowCardinality(String) DEFAULT 'amm'
)
ENGINE = ReplacingMergeTree(ver)
ORDER BY (mint, venue, pool)
SETTINGS index_granularity = 8192
```

Storage:

| measure | value |
|---|---|
| rows | 372,344 |
| bytes on disk | 35.9 MiB |
| compression (uncompressed / compressed, data) | 1.60x |
| active / inactive parts | 3 / 176 |
| partitions | 1 (max 4 active parts in one partition) |
| growth (ops.ch_storage_snapshot 09-24 09:00 → 10-01 09:00, per day) | 30,778 rows, 3.0 MiB |

Writes (trailing 24 h to 2026-10-01 ~09:55 UTC):

| measure | value |
|---|---|
| INSERT statements (query_log, target = this table) | 17,335 |
| NewPart (part_log) / rows / MB | 17,336 / 4,909,672 / 504.5 MB |
| MergeParts bytes written | 4,576.1 MB |
| merge write amplification (merged / inserted bytes) | 9.1x |
| MutatePart (part_log) | 0 |
| ALTER / DELETE / DROP statements | 0 |

Reads (SELECT, trailing 24 h; attributed when this table is `tables[1]`; "any" counts every SELECT that touches it):

| measure | value |
|---|---|
| calls (first table) / calls (any position) | 2,000 / 2,005 |
| killed (Code 159) | 0 |
| bytes read | 64.4 GB |
| rows read per call (mean) | 349,746 |
| result rows per call (mean) | 9.33 |
| p95 duration | 225 ms |
| distinct normalized query families | 21 |

p50/p99, per-family rows, and `EXPLAIN indexes = 1` for the dominant shape: **Stage Q** (`queries/CATALOGUE.md`); not run in Stage I.

Columns:

| column | type | codec | compressed | uncompressed | ratio | % of table |
|---|---|---|---|---|---|---|
| `mint` | `String` | none (LZ4 default) | 10.1 MiB | 13.2 MiB | 1.31x | 33.6 % |
| `venue` | `LowCardinality(String)` | none (LZ4 default) | 0.2 MiB | 0.3 MiB | 1.48x | 0.7 % |
| `pool` | `String` | none (LZ4 default) | 13.3 MiB | 13.2 MiB | 1.00x | 44.4 % |
| `base_vault` | `String` | none (LZ4 default) | 0.0 MiB | 0.0 MiB | 1.90x | 0.0 % |
| `quote_vault` | `String` | none (LZ4 default) | 0.0 MiB | 0.0 MiB | 1.90x | 0.0 % |
| `quote_mint` | `String` | none (LZ4 default) | 1.5 MiB | 13.0 MiB | 8.89x | 4.9 % |
| `discovered_slot` | `UInt64` | none (LZ4 default) | 0.0 MiB | 0.0 MiB | 1.90x | 0.0 % |
| `retired` | `UInt8` | none (LZ4 default) | 0.0 MiB | 0.0 MiB | 1.90x | 0.0 % |
| `ver` | `UInt64` | none (LZ4 default) | 1.4 MiB | 2.4 MiB | 1.73x | 4.5 % |
| `writer_epoch` | `UInt64` | none (LZ4 default) | 0.0 MiB | 0.0 MiB | 1.90x | 0.0 % |
| `ingest_time` | `DateTime64(3, 'UTC')` | none (LZ4 default) | 1.6 MiB | 2.4 MiB | 1.49x | 5.3 % |
| `sol_reserve_lamports` | `UInt64` | none (LZ4 default) | 1.5 MiB | 2.4 MiB | 1.52x | 5.2 % |
| `quote_decimals` | `UInt8` | none (LZ4 default) | 0.1 MiB | 0.3 MiB | 2.00x | 0.5 % |
| `base_decimals` | `UInt8` | none (LZ4 default) | 0.1 MiB | 0.3 MiB | 2.09x | 0.5 % |
| `pool_kind` | `LowCardinality(String)` | none (LZ4 default) | 0.1 MiB | 0.3 MiB | 2.25x | 0.4 % |
| **total (columns)** | | | **29.9 MiB** | **47.7 MiB** | **1.59x** | 100 % |

Source: `system.columns` (compressed/uncompressed over active parts); % = share of the summed column bytes (marks, primary index and skip indexes are outside this sum).

## 3. Best possible

_Stage S, 2026-10-02 · source of the cross-table rules (X1-X9) and every [P#]/[L#] measurement: `tables/SCHEMA.md`._

**Current.** RMT(ver) ORDER BY (mint, venue, pool), G 8192; 372 k rows, 35.9 MiB = 101 B/row; 4.9 M rows/day re-appended (13x the table/day); 2 k reads/day at 350 k rows/call

**Target.** same engine/key, G 1024, ZSTD, `quote_mint` LowCardinality, dead `base_vault`/`quote_vault` dropped

**Expected gain.** B/row 101 → ~74 (lab 102.7 → 75.6, −26 %); reads ~350-860 k → ~20-40 k once the writer stops re-appending unchanged rows (unmerged versions are the read cost)

### Schema checklist (12 questions)

| # | question | answer (with the number that decides it) |
|---|---|---|
| 1 | need | all read by `pool_topology.rs`, `unpriced_reprice.rs`, `quote_price_pool.rs`, `terminal/pools.rs`; `base_vault`/`quote_vault`: empty on 100 % of sample rows [L10] and deliberately neither written nor read by `pool_topology.rs` (doc comment at :364, tests at :2199/:2206) → **DROP**. |
| 2 | types | `quote_mint` 521 distinct in 19 k keys [L10] → LowCardinality. |
| 3 | Nullable | none. |
| 4 | codecs | 102.7 → 75.6 B/row [L10]. |
| 5 | sort / PK | `(mint, venue, pool)` (readers `mint IN`, `venue = ? AND quote_mint IN AND mint IN`). |
| 6 | partition | `tuple()`. |
| 7 | version | `RMT(ver)` (ver = last fill slot) correct. |
| 8 | TTL | none (372 k keys). |
| 9 | indexes | none. |
| 10 | granularity | 1024 (multi-mint reads; 19 parts after write-on-change ≪ today's unmerged versions). |
| 11 | settings | dedup 10,000. |
| 12 | bytes / parts | 101 → ~74 B/row. |

### Target DDL

```sql
CREATE TABLE pulse.pools_v2
(
    mint                  String CODEC(ZSTD(1)),
    venue                 LowCardinality(String) CODEC(ZSTD(1)),
    pool                  String CODEC(ZSTD(1)),
    quote_mint            LowCardinality(String) CODEC(ZSTD(1)),
    discovered_slot       UInt64 CODEC(ZSTD(1)),
    retired               UInt8  DEFAULT 0 CODEC(ZSTD(1)),
    ver                   UInt64 CODEC(ZSTD(1)),
    writer_epoch          UInt64 DEFAULT 0 CODEC(ZSTD(1)),
    ingest_time           DateTime64(3, 'UTC') MATERIALIZED now64(3) CODEC(ZSTD(1)),
    sol_reserve_lamports  UInt64 DEFAULT 0 CODEC(T64, ZSTD(1)),
    quote_decimals        UInt8  DEFAULT 0 CODEC(ZSTD(1)),
    base_decimals         UInt8  DEFAULT 0 CODEC(ZSTD(1)),
    pool_kind             LowCardinality(String) DEFAULT 'amm' CODEC(ZSTD(1))
)
ENGINE = ReplacingMergeTree(ver)
PARTITION BY tuple()
ORDER BY (mint, venue, pool)
SETTINGS index_granularity = 1024, non_replicated_deduplication_window = 10000;
```

### Bytes per row and rows per read (arithmetic)

- The dominant family (`5886935911243011500`, 721/day) reads 863 k rows for 12 rows: more than the table's 372 k merged keys because unmerged versions are scanned. Write-on-change cuts versions ~13x/day; with G 1024 a `mint IN (k mints)` read costs ≈ k × parts × 1,024.
- Bytes 372 k × 74 ≈ 26 MiB.

### Dependencies and risk

- **Depends on:** writer (Stage W): append only when (quote_mint, reserves bucket, retired, kind) changes — today 4.9 M rows/day for 30.8 k new keys/day; schema alone cannot fix it
- **Risk:** Low: small table, build-beside + `INSERT SELECT` + `EXCHANGE TABLES` (pulse is Atomic), old table kept 7 days as the rollback.
- **Applied by:** W (write-on-change) + T (codecs)

## 4. The change
Stage T.

## 5. Measured after (production, dated)
Stage T.

## 6. Verdict
Stage T.

## 7. Final document update
Stage T.
