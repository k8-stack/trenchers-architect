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

_Stage S, 2026-10-02 · source of the cross-table rules (X1-X9) and every [P#]/[L#] measurement: `tables/SCHEMA.md`._

**Current.** RMT(block_time), ORDER BY mint, tuple(), G 8192, 2 search skip idx, p_by_creator (creator, mint, block_time); 4.24 M rows, 1,214.8 MiB = 300.7 B/row; 14 parts; 179 k reads/day at 169 k rows/call

**Target.** RMT(ingest_time) ORDER BY mint, tuple(), G 256, ZSTD codecs, ZSTD(3) uri, p_by_creator widened with name/symbol, search indexes dropped

**Expected gain.** B/row 300.7 → ~260 (lab 324.4 → 280.2, −14 % incl. the wider projection; −19 % without it); point read 67.8 k → ≤ 3.6 k rows (14 parts × 256; ~2 k after W#9); `/dev-tokens` list 4.18 M → ~4 k rows; parts/day 16.8 k → 2.9 k (W#9)

### Schema checklist (12 questions)

| # | question | answer (with the number that decides it) |
|---|---|---|
| 1 | need | All 10 columns are read: block_time/slot (genesis, cohort, identity), signature (creator repair, AI), mint/creator/name/symbol/uri (identity, dev-tokens, search), venue (identity). `ingest_time` is read by nobody in code but costs 0.4 B/row [L6] and is the only honest version (see #7): keep. |
| 2 | types | `slot` UInt64 kept (cross-table join type; compressed size equal under ZSTD [L1]). Strings stay String (X6). No narrowing possible elsewhere. |
| 3 | Nullable | none; empty-string defaults are correct (readers test `!= ''`). |
| 4 | codecs | measured LZ4 ratios today: signature 1.00x, mint 1.07x, creator 1.13x, uri 1.65x → ZSTD(1) on base58, ZSTD(3) on `uri` (29.8 vs 30.3 B/row at ZSTD(1), 42.0 LZ4) [L6]; block_time/slot are not monotone under `ORDER BY mint` → plain ZSTD(1) (DoubleDelta helps only on sorted time). |
| 5 | sort / PK | `ORDER BY mint` (every point reader filters `mint = ?` / `mint IN`); PK = sort key. |
| 6 | partition | `tuple()`: no TTL, no time bound in any reader; parts/read = active parts (13/14 EXPLAIN). |
| 7 | version / tombstone | today `RMT(block_time)`: duplicates of one create carry the same block_time, so the survivor is arbitrary. Target `RMT(ingest_time)` (newest decode wins, no writer change because the column is MATERIALIZED). No deletes exist → no tombstone. |
| 8 | TTL | none: one row per mint forever (57 k rows/day, ~16 MiB/day before codecs); `creates` is the identity of record. |
| 9 | indexes / projections / MVs | `p_by_creator` KEEP and widen to `(creator, mint, block_time, name, symbol)`: measured reason = `dev_tokens_by_creator` 549 calls/day reading 4.18 M rows (the whole table) because the list query selects `name, symbol` that the projection lacks (`terminal/dev_tokens.rs` build_list_sql); widening costs +1.0 MiB per 61.6 k rows (+17 B/row) [L6]. `idx_symbol_lc` / `idx_name_ngram` DROP: 0 calls in 24 h use `lower(symbol)` on `creates` [P9]; search reads `token_card`. |
| 10 | granularity | 256 (X7): EXPLAIN 13 parts × 1 granule = 67.8 k rows today; 14 × 256 = 3.6 k. |
| 11 | settings | `non_replicated_deduplication_window = 10000` (X3), `deduplicate_merge_projection_mode = 'rebuild'` (needed for any projection on RMT [L8]), `max_suspicious_broken_parts` dropped (no reason recorded). No age-forced merge (X7). |
| 12 | bytes / parts | today 300.7 B/row on disk, 14 parts; target ~260 B/row (lab −14 %), ≤ 14 parts (≤ 8 after W#9). |

### Target DDL

```sql
CREATE TABLE pulse.creates_v2
(
    block_time   DateTime64(3, 'UTC') CODEC(ZSTD(1)),
    slot         UInt64               CODEC(ZSTD(1)),
    signature    String               CODEC(ZSTD(1)),
    mint         String               CODEC(ZSTD(1)),
    creator      String               CODEC(ZSTD(1)),
    name         String               CODEC(ZSTD(1)),
    symbol       String               CODEC(ZSTD(1)),
    uri          String               CODEC(ZSTD(3)),
    ingest_time  DateTime64(3, 'UTC') MATERIALIZED now64(3) CODEC(ZSTD(1)),
    venue        LowCardinality(String) DEFAULT 'pump.fun' CODEC(ZSTD(1)),
    PROJECTION p_by_creator (SELECT creator, mint, block_time, name, symbol ORDER BY creator, mint)
)
ENGINE = ReplacingMergeTree(ingest_time)
PARTITION BY tuple()
ORDER BY mint
SETTINGS index_granularity = 256, non_replicated_deduplication_window = 10000,
         deduplicate_merge_projection_mode = 'rebuild';
```

### Bytes per row and rows per read (arithmetic)

- Point read (`creates_genesis`, `creates_slot_creator`, `identity_creates`): today EXPLAIN 13 of 14 parts × 8,192 = 67.8 k rows for 0.08 rows. Target 14 × 256 = 3,584; with W#9 (≤ 8 parts) 2,048. At today's 179 k calls/day that is 12.1 G → 0.64 G rows/day before Q-C1 removes ~160 k of the calls.
- `/dev-tokens` list: today 4.18 M rows (whole table, projection unusable). Target: projection range for one creator ≈ parts × (1 + creator rows/256) ≈ 14 × 1-2 granules × 256 ≈ 3.6-7 k rows.
- Bytes: lab 324.4 → 280.2 B/row on 61,600 rows ('A'…'AG'); prod 1,214.8 MiB × 0.864 ≈ 1.05 GiB.

### Dependencies and risk

- **Depends on:** writer: none for the columns (all exist); RMT version change needs nothing from the writer (`ingest_time` is MATERIALIZED); reader: none; migration: build-beside + `INSERT SELECT` (4.2 M rows) + `EXCHANGE`; Q-C1 removes ~160 k calls/day first; Q-F1 decides whether the worklist still pages `creates` (no `p_by_slot` here)
- **Risk:** Low: small table, build-beside + `INSERT SELECT` + `EXCHANGE TABLES` (pulse is Atomic), old table kept 7 days as the rollback.
- **Applied by:** T#6 point tables (GRANULARITY); Q-C1 first

### UNKNOWN (and the experiment that settles it)

- Projection maintenance cost under 5 s inserts with `rebuild` mode: measure MergeParts bytes on ft-1 for 24 h with and without the widened projection.

## 4. The change
Stage T.

## 5. Measured after (production, dated)
Stage T.

## 6. Verdict
Stage T.

## 7. Final document update
Stage T.
