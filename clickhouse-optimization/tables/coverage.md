# T-coverage · `pulse.coverage`

**Opened:** 2026-10-01 · **Done:** — · **Verdict:** OPEN (Stage I inventoried; schema review in Stage S, change in Stage T)
**Evidence:** `tables/INVENTORY.md` (method, exact SQL, window). Numbers below are from those queries, run 2026-10-01 09:54-10:12 UTC as `ops_mcp_ro`.

## 1. What it is

**Purpose.** Per-mint history coverage bounds (have_from/have_to, reached_birth) used by backfill, recount and completeness.

**Writer.** st-indexer writer, `WriterEvent::Coverage` / `CoverageDurable` → inserter persistence/clickhouse.rs:18724 / :18753 (5 s). Cadence measured: 7,171 INSERT/day, 7,171 new parts/day.

**Readers (code, `solana-terminal` origin/main `d159c9f12`, outside `#[cfg(test)]` modules; max 5 files):**
  - `st-indexer/src/recount.rs`:564
  - `st-indexer/src/cohort_backfill.rs`:1637,5529,5560
  - `st-indexer/src/trade_backfill.rs`:7627
  - `st-indexer/src/terminal/completeness.rs`:114

**Readers (production).** 225,955 SELECT/day touch it (first table in 225,939), 4 normalized families, 48,321 rows read per call for 0.22 result rows.

**First decision: REDESIGN.** #10 + move the indexer's lookups to its cache: 226 k reads/day at 48 k rows/call for 0.22 rows (0.6 TB/day); 517x merge amplification

## 2. Current state (production, 2026-10-01)

DDL (`system.tables.create_table_query` on prod, 2026-10-01 ~09:55 UTC):

```sql
CREATE TABLE pulse.coverage
(
    `mint` String,
    `birth_slot` UInt64,
    `have_from` UInt64,
    `have_to` UInt64,
    `reached_birth` UInt8,
    `updated_at` DateTime64(3, 'UTC'),
    `venue` LowCardinality(String) DEFAULT 'pump.fun'
)
ENGINE = ReplacingMergeTree(updated_at)
ORDER BY mint
SETTINGS index_granularity = 8192, max_suspicious_broken_parts = 1000
```

Storage:

| measure | value |
|---|---|
| rows | 2,475,802 |
| bytes on disk | 150.2 MiB |
| compression (uncompressed / compressed, data) | 1.24x |
| active / inactive parts | 8 / 34 |
| partitions | 1 (max 8 active parts in one partition) |
| growth (ops.ch_storage_snapshot 09-24 09:00 → 10-01 09:00, per day) | 33,639 rows, 2.1 MiB |

Writes (trailing 24 h to 2026-10-01 ~09:55 UTC):

| measure | value |
|---|---|
| INSERT statements (query_log, target = this table) | 7,171 |
| NewPart (part_log) / rows / MB | 7,171 / 46,526 / 9.2 MB |
| MergeParts bytes written | 4,753.6 MB |
| merge write amplification (merged / inserted bytes) | 516.7x |
| MutatePart (part_log) | 0 |
| ALTER / DELETE / DROP statements | 0 |

Reads (SELECT, trailing 24 h; attributed when this table is `tables[1]`; "any" counts every SELECT that touches it):

| measure | value |
|---|---|
| calls (first table) / calls (any position) | 225,939 / 225,955 |
| killed (Code 159) | 0 |
| bytes read | 601.4 GB |
| rows read per call (mean) | 48,321 |
| result rows per call (mean) | 0.22 |
| p95 duration | 9 ms |
| distinct normalized query families | 4 |

p50/p99, per-family rows, and `EXPLAIN indexes = 1` for the dominant shape: **Stage Q** (`queries/CATALOGUE.md`); not run in Stage I.

Columns:

| column | type | codec | compressed | uncompressed | ratio | % of table |
|---|---|---|---|---|---|---|
| `mint` | `String` | none (LZ4 default) | 98.8 MiB | 105.4 MiB | 1.07x | 66.2 % |
| `birth_slot` | `UInt64` | none (LZ4 default) | 11.4 MiB | 18.8 MiB | 1.65x | 7.6 % |
| `have_from` | `UInt64` | none (LZ4 default) | 11.7 MiB | 18.8 MiB | 1.60x | 7.8 % |
| `have_to` | `UInt64` | none (LZ4 default) | 11.6 MiB | 18.8 MiB | 1.62x | 7.8 % |
| `reached_birth` | `UInt8` | none (LZ4 default) | 0.7 MiB | 2.3 MiB | 3.41x | 0.5 % |
| `updated_at` | `DateTime64(3, 'UTC')` | none (LZ4 default) | 14.2 MiB | 18.8 MiB | 1.33x | 9.5 % |
| `venue` | `LowCardinality(String)` | none (LZ4 default) | 0.9 MiB | 2.4 MiB | 2.60x | 0.6 % |
| **total (columns)** | | | **149.2 MiB** | **185.2 MiB** | **1.24x** | 100 % |

Source: `system.columns` (compressed/uncompressed over active parts); % = share of the summed column bytes (marks, primary index and skip indexes are outside this sum).

## 3. Best possible

_Stage S, 2026-10-02 · source of the cross-table rules (X1-X9) and every [P#]/[L#] measurement: `tables/SCHEMA.md`._

**Current.** RMT(updated_at) ORDER BY mint, G 8192, no codecs; 2.48 M rows, 150.2 MiB = 63.6 B/row; 8 parts; 226 k reads/day at 48 k rows/call

**Target.** same key/engine, G 256, T64 on slots, ZSTD

**Expected gain.** B/row 63.6 → ~46 (lab 64.0 → 46.5, −27 %); point read 55 k → ≤ 2 k rows (8 × 256); calls 226 k → ~0 after Q-C1 (residual: `cohort_coverage_have_from`, `prior_coverage` fallbacks)

### Schema checklist (12 questions)

| # | question | answer (with the number that decides it) |
|---|---|---|
| 1 | need | all 7 read (`terminal/completeness.rs`, `cohort_backfill.rs`, `trade_backfill.rs`, `recount.rs`); `venue` read by the backfill lanes. |
| 2 | types | slots UInt64 (max 452.6 M [L5]; UInt32 would fit until ~2048 but they join `trades.slot`: keep); `reached_birth` UInt8. |
| 3 | Nullable | none (0 = unknown is the established sentinel; 3,375 of 138 k rows have `have_from = 0` [L5]). |
| 4 | codecs | mint 1.07x LZ4 → ZSTD(1); slots non-monotone under `ORDER BY mint` → T64+ZSTD; `updated_at` ZSTD. Table 64.0 → 46.5 B/row [L5]. |
| 5 | sort / PK | `ORDER BY mint`; readers `WHERE mint = ? ORDER BY updated_at DESC LIMIT 1`. |
| 6 | partition | `tuple()` (no TTL, unbounded reads). |
| 7 | version | `RMT(updated_at)` correct (the writer stamps the newest observation); readers do not use FINAL and take `ORDER BY updated_at DESC LIMIT 1`, correct before merges. No deletes. |
| 8 | TTL | none (1 row per mint after merge; [L5] 1.0 rows/mint in the sample). |
| 9 | indexes | none; Q-C1 removes the 229 k/day status-lane reads (84 % return no row), so no index has a reason. |
| 10 | granularity | 256 (X7): EXPLAIN 7/8 parts × 8,192 = 57 k → 8 × 256 = 2 k. |
| 11 | settings | dedup window 10,000; no age-forced merge (merge amp today 517x is the 5 s cadence: W#9). |
| 12 | bytes / parts | 63.6 → ~46 B/row; 8 parts. |

### Target DDL

```sql
CREATE TABLE pulse.coverage_v2
(
    mint           String  CODEC(ZSTD(1)),
    birth_slot     UInt64  CODEC(T64, ZSTD(1)),
    have_from      UInt64  CODEC(T64, ZSTD(1)),
    have_to        UInt64  CODEC(T64, ZSTD(1)),
    reached_birth  UInt8   CODEC(ZSTD(1)),
    updated_at     DateTime64(3, 'UTC') CODEC(ZSTD(1)),
    venue          LowCardinality(String) DEFAULT 'pump.fun' CODEC(ZSTD(1))
)
ENGINE = ReplacingMergeTree(updated_at)
PARTITION BY tuple()
ORDER BY mint
SETTINGS index_granularity = 256, non_replicated_deduplication_window = 10000;
```

### Bytes per row and rows per read (arithmetic)

- Today 225.9 k calls × 48.3 k rows = 10.9 G rows/day (0.6 TB). After Q-C1 the status lane reads RAM; the two residual families (`cohort_coverage_have_from` 10.8 k/day, `prior_coverage` 7.1 k/day) read 8 × 256 = 2,048 rows each: 37 M rows/day.
- Bytes: 2.48 M × 46 B ≈ 109 MiB (today 150.2 MiB).

### Dependencies and risk

- **Depends on:** writer none; reader none (Q-C1 changes callers); build-beside + EXCHANGE (2.5 M rows, seconds)
- **Risk:** Low: small table, build-beside + `INSERT SELECT` + `EXCHANGE TABLES` (pulse is Atomic), old table kept 7 days as the rollback.
- **Applied by:** Q-C1 (cache) then T#6

## 4. The change
Stage T.

## 5. Measured after (production, dated)
Stage T.

## 6. Verdict
Stage T.

## 7. Final document update
Stage T.
