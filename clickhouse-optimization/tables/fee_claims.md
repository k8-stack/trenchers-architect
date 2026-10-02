# T-fee_claims · `pulse.fee_claims`

**Opened:** 2026-10-01 · **Done:** — · **Verdict:** OPEN (Stage I inventoried; schema review in Stage S, change in Stage T)
**Evidence:** `tables/INVENTORY.md` (method, exact SQL, window). Numbers below are from those queries, run 2026-10-01 09:54-10:12 UTC as `ops_mcp_ro`.

## 1. What it is

**Purpose.** Creator fee-claim events per claimer (marks endpoint "fee_claim" kind).

**Writer.** st-indexer writer `flush_fee_claims` persistence/clickhouse.rs:17147. Cadence measured: 9,485 INSERT/day, 9,485 new parts/day.

**Readers (code, `solana-terminal` origin/main `d159c9f12`, outside `#[cfg(test)]` modules; max 5 files):**
  - `st-indexer/src/persistence/clickhouse.rs`:27638
  - `st-indexer/src/terminal/marks.rs`:1798

**Readers (production).** 0 SELECT/day touch it (first table in 0), 0 normalized families, 0 rows read per call for 0 result rows.

**First decision: REDESIGN.** #11/#8: 9.5 k inserts/day (4 rows each) → 6.1 GB/day merged (288x); no TTL; reader wired (marks.rs:1968) but 0 calls in 6.4 d

## 2. Current state (production, 2026-10-01)

DDL (`system.tables.create_table_query` on prod, 2026-10-01 ~09:55 UTC):

```sql
CREATE TABLE pulse.fee_claims
(
    `claimer` String CODEC(ZSTD(1)),
    `venue` LowCardinality(String),
    `block_time` DateTime64(3, 'UTC') CODEC(DoubleDelta, ZSTD(1)),
    `slot` UInt64,
    `signature` String CODEC(ZSTD(1)),
    `event_index` Int32,
    `mint` String CODEC(ZSTD(1)),
    `quote_mint` String CODEC(ZSTD(1)),
    `quote_amount_raw` UInt64,
    `base_amount_raw` UInt64 DEFAULT 0,
    `writer_epoch` UInt64 DEFAULT 0,
    `ingest_time` DateTime64(3, 'UTC') MATERIALIZED now64(3)
)
ENGINE = MergeTree
ORDER BY (claimer, block_time, signature, event_index)
SETTINGS index_granularity = 8192, non_replicated_deduplication_window = 1000
```

Storage:

| measure | value |
|---|---|
| rows | 659,558 |
| bytes on disk | 60.4 MiB |
| compression (uncompressed / compressed, data) | 2.25x |
| active / inactive parts | 8 / 65 |
| partitions | 1 (max 9 active parts in one partition) |
| growth (ops.ch_storage_snapshot 09-24 09:00 → 10-01 09:00, per day) | 41,940 rows, 3.9 MiB |

Writes (trailing 24 h to 2026-10-01 ~09:55 UTC):

| measure | value |
|---|---|
| INSERT statements (query_log, target = this table) | 9,485 |
| NewPart (part_log) / rows / MB | 9,485 / 37,973 / 21.1 MB |
| MergeParts bytes written | 6,081.9 MB |
| merge write amplification (merged / inserted bytes) | 288.2x |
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
| `claimer` | `String` | CODEC(ZSTD(1)) | 7.0 MiB | 27.4 MiB | 3.91x | 12.0 % |
| `venue` | `LowCardinality(String)` | none (LZ4 default) | 0.1 MiB | 0.6 MiB | 4.61x | 0.2 % |
| `block_time` | `DateTime64(3, 'UTC')` | CODEC(DoubleDelta, ZSTD(1)) | 2.5 MiB | 4.9 MiB | 1.96x | 4.3 % |
| `slot` | `UInt64` | none (LZ4 default) | 2.8 MiB | 4.9 MiB | 1.76x | 4.7 % |
| `signature` | `String` | CODEC(ZSTD(1)) | 37.5 MiB | 54.2 MiB | 1.44x | 64.1 % |
| `event_index` | `Int32` | none (LZ4 default) | 0.2 MiB | 1.5 MiB | 9.34x | 0.3 % |
| `mint` | `String` | CODEC(ZSTD(1)) | 0.2 MiB | 0.6 MiB | 2.85x | 0.3 % |
| `quote_mint` | `String` | CODEC(ZSTD(1)) | 0.7 MiB | 23.0 MiB | 34.05x | 1.2 % |
| `quote_amount_raw` | `UInt64` | none (LZ4 default) | 3.3 MiB | 4.9 MiB | 1.46x | 5.7 % |
| `base_amount_raw` | `UInt64` | none (LZ4 default) | 0.0 MiB | 0.0 MiB | 1.17x | 0.0 % |
| `writer_epoch` | `UInt64` | none (LZ4 default) | 0.9 MiB | 4.9 MiB | 5.63x | 1.5 % |
| `ingest_time` | `DateTime64(3, 'UTC')` | none (LZ4 default) | 3.4 MiB | 4.9 MiB | 1.45x | 5.7 % |
| **total (columns)** | | | **58.5 MiB** | **131.8 MiB** | **2.25x** | 100 % |

Source: `system.columns` (compressed/uncompressed over active parts); % = share of the summed column bytes (marks, primary index and skip indexes are outside this sum).

## 3. Best possible

_Stage S, 2026-10-02 · source of the cross-table rules (X1-X9) and every [P#]/[L#] measurement: `tables/SCHEMA.md`._

**Current.** MergeTree ORDER BY (claimer, block_time, signature, event_index), G 8192; 660 k rows, 60.4 MiB = 96 B/row; 9.5 k inserts/day (4 rows each) → 6.1 GB/day merges (288x); 0 reads

**Target.** ReplacingMergeTree on the same key (replay dedup at merge), codecs, G 1024, TTL 13 months

**Expected gain.** B/row 96 → ~89 (lab 95.2 → 88.1, −7 %); merges need W#9

### Schema checklist (12 questions)

| # | question | answer (with the number that decides it) |
|---|---|---|
| 1 | need | claimer, mint, block_time, venue, quote_mint, quote_amount_raw, base_amount_raw read by `build_fee_claims_sql`; signature/event_index = identity. |
| 2 | types | `quote_mint` LowCardinality; `mint` empty on 98.6 % of rows (creator-vault venues) [L10]. |
| 3 | Nullable | none. |
| 4 | codecs | 95.2 → 88.1 B/row (strings were already ZSTD) [L10]. |
| 5 | sort / PK | `(claimer, block_time, signature, event_index)` matches `claimer = ?` + newest-first. |
| 6 | partition | `tuple()` (42 k rows/day; 13-month TTL by row). |
| 7 | version | RMT on the full key: a replayed claim collapses at merge (today MergeTree keeps both; the reader dedups). |
| 8 | TTL | `block_time + 13 MONTH` (matches trades). |
| 9 | indexes | none. |
| 10 | granularity | 1024 (per-claimer newest N). |
| 11 | settings | dedup 10,000 (1,000 today). |
| 12 | bytes / parts | 96 → ~89 B/row. |

### Target DDL

```sql
CREATE TABLE pulse.fee_claims_v2
(
    claimer           String CODEC(ZSTD(1)),
    venue             LowCardinality(String) CODEC(ZSTD(1)),
    block_time        DateTime64(3, 'UTC') CODEC(Delta, ZSTD(1)),
    slot              UInt64 CODEC(Delta, ZSTD(1)),
    signature         String CODEC(ZSTD(1)),
    event_index       Int32  CODEC(ZSTD(1)),
    mint              String CODEC(ZSTD(1)),
    quote_mint        LowCardinality(String) CODEC(ZSTD(1)),
    quote_amount_raw  UInt64 CODEC(T64, ZSTD(1)),
    base_amount_raw   UInt64 DEFAULT 0 CODEC(ZSTD(1)),
    writer_epoch      UInt64 DEFAULT 0 CODEC(ZSTD(1)),
    ingest_time       DateTime64(3, 'UTC') MATERIALIZED now64(3) CODEC(Delta, ZSTD(1))
)
ENGINE = ReplacingMergeTree
PARTITION BY tuple()
ORDER BY (claimer, block_time, signature, event_index)
TTL toDateTime(block_time) + INTERVAL 13 MONTH
SETTINGS index_granularity = 1024, non_replicated_deduplication_window = 10000;
```

### Bytes per row and rows per read (arithmetic)

- No reads today (the FE does not request fee-claim marks). Bytes 660 k × 89 ≈ 56 MiB; growth 42 k rows/day.

### Dependencies and risk

- **Depends on:** none in code (reader `marks.rs:1791` already `LIMIT 1 BY signature, event_index`); build-beside + EXCHANGE
- **Risk:** Low: small table, build-beside + `INSERT SELECT` + `EXCHANGE TABLES` (pulse is Atomic), old table kept 7 days as the rollback.
- **Applied by:** W#9 (cadence) + T (codecs, TTL)

## 4. The change
Stage T.

## 5. Measured after (production, dated)
Stage T.

## 6. Verdict
Stage T.

## 7. Final document update
Stage T.
