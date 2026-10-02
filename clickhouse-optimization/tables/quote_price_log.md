# T-quote_price_log · `pulse.quote_price_log`

**Opened:** 2026-10-01 · **Done:** — · **Verdict:** OPEN (Stage I inventoried; schema review in Stage S, change in Stage T)
**Evidence:** `tables/INVENTORY.md` (method, exact SQL, window). Numbers below are from those queries, run 2026-10-01 09:54-10:12 UTC as `ops_mcp_ro`.

## 1. What it is

**Purpose.** Log of quote-asset USD prices used to price non-SOL trades (repricing/history); 400-day TTL.

**Writer.** st-indexer writer, `WriterEvent::QuotePriceLog` → inserter persistence/clickhouse.rs:19503 (5 s). Cadence measured: 17,830 INSERT/day, 17,846 new parts/day.

**Readers (code, `solana-terminal` origin/main `d159c9f12`, outside `#[cfg(test)]` modules; max 5 files):**
  - `st-indexer/src/unpriced_reprice.rs`:1658
  - `st-indexer/src/sol_usd_history.rs`:248

**Readers (production).** 1,245 SELECT/day touch it (first table in 1,245), 7 normalized families, 78,715 rows read per call for 34.41 result rows.

**First decision: REDESIGN.** #11: 17.8 k inserts/day → 15.1 GB/day merged for 66 MB inserted (228x), the largest small-table merge load; 1.2 k reads/day

## 2. Current state (production, 2026-10-01)

DDL (`system.tables.create_table_query` on prod, 2026-10-01 ~09:55 UTC):

```sql
CREATE TABLE pulse.quote_price_log
(
    `chain` LowCardinality(String) DEFAULT 'solana',
    `ts` DateTime64(3, 'UTC'),
    `mint` String CODEC(ZSTD(1)),
    `usd_per_raw` Float64,
    `decimals` UInt8,
    `trust` LowCardinality(String),
    `writer` LowCardinality(String),
    `path` String CODEC(ZSTD(1)),
    `sol_usd` Float64,
    `observed_at` DateTime64(3, 'UTC'),
    `valid_until` DateTime64(3, 'UTC'),
    `ingest_time` DateTime64(3, 'UTC') MATERIALIZED now64(3) CODEC(DoubleDelta, ZSTD(1))
)
ENGINE = MergeTree
PARTITION BY toYYYYMM(ts)
ORDER BY (mint, ts)
TTL toDateTime(ts) + toIntervalDay(400)
SETTINGS index_granularity = 8192
```

Storage:

| measure | value |
|---|---|
| rows | 2,961,335 |
| bytes on disk | 74.0 MiB |
| compression (uncompressed / compressed, data) | 4.12x |
| active / inactive parts | 14 / 198 |
| partitions | 2 (max 7 active parts in one partition) |
| growth (ops.ch_storage_snapshot 09-24 09:00 → 10-01 09:00, per day) | 420,998 rows, 10.5 MiB |

Writes (trailing 24 h to 2026-10-01 ~09:55 UTC):

| measure | value |
|---|---|
| INSERT statements (query_log, target = this table) | 17,830 |
| NewPart (part_log) / rows / MB | 17,846 / 700,131 / 66.4 MB |
| MergeParts bytes written | 15,128.9 MB |
| merge write amplification (merged / inserted bytes) | 227.8x |
| MutatePart (part_log) | 0 |
| ALTER / DELETE / DROP statements | 0 |

Reads (SELECT, trailing 24 h; attributed when this table is `tables[1]`; "any" counts every SELECT that touches it):

| measure | value |
|---|---|
| calls (first table) / calls (any position) | 1,245 / 1,245 |
| killed (Code 159) | 0 |
| bytes read | 1.9 GB |
| rows read per call (mean) | 78,715 |
| result rows per call (mean) | 34.41 |
| p95 duration | 25 ms |
| distinct normalized query families | 7 |

p50/p99, per-family rows, and `EXPLAIN indexes = 1` for the dominant shape: **Stage Q** (`queries/CATALOGUE.md`); not run in Stage I.

Columns:

| column | type | codec | compressed | uncompressed | ratio | % of table |
|---|---|---|---|---|---|---|
| `chain` | `LowCardinality(String)` | none (LZ4 default) | 0.0 MiB | 2.7 MiB | 207.16x | 0.0 % |
| `ts` | `DateTime64(3, 'UTC')` | none (LZ4 default) | 13.7 MiB | 21.5 MiB | 1.56x | 19.4 % |
| `mint` | `String` | CODEC(ZSTD(1)) | 0.4 MiB | 120.3 MiB | 273.63x | 0.6 % |
| `usd_per_raw` | `Float64` | none (LZ4 default) | 13.2 MiB | 21.5 MiB | 1.63x | 18.6 % |
| `decimals` | `UInt8` | none (LZ4 default) | 0.2 MiB | 2.7 MiB | 14.63x | 0.3 % |
| `trust` | `LowCardinality(String)` | none (LZ4 default) | 0.5 MiB | 2.7 MiB | 4.92x | 0.8 % |
| `writer` | `LowCardinality(String)` | none (LZ4 default) | 0.5 MiB | 2.7 MiB | 5.16x | 0.7 % |
| `path` | `String` | CODEC(ZSTD(1)) | 0.3 MiB | 29.8 MiB | 99.53x | 0.4 % |
| `sol_usd` | `Float64` | none (LZ4 default) | 7.9 MiB | 21.5 MiB | 2.74x | 11.1 % |
| `observed_at` | `DateTime64(3, 'UTC')` | none (LZ4 default) | 13.0 MiB | 21.5 MiB | 1.65x | 18.4 % |
| `valid_until` | `DateTime64(3, 'UTC')` | none (LZ4 default) | 13.0 MiB | 21.5 MiB | 1.65x | 18.4 % |
| `ingest_time` | `DateTime64(3, 'UTC')` | CODEC(DoubleDelta, ZSTD(1)) | 8.0 MiB | 21.5 MiB | 2.69x | 11.3 % |
| **total (columns)** | | | **70.8 MiB** | **289.9 MiB** | **4.09x** | 100 % |

Source: `system.columns` (compressed/uncompressed over active parts); % = share of the summed column bytes (marks, primary index and skip indexes are outside this sum).

## 3. Best possible

_Stage S, 2026-10-02 · source of the cross-table rules (X1-X9) and every [P#]/[L#] measurement: `tables/SCHEMA.md`._

**Current.** MergeTree, month partitions, ORDER BY (mint, ts), G 8192, TTL 400 d; 2.96 M rows, 74 MiB = 26.2 B/row; 17.8 k inserts/day → 15.1 GB/day merges (228x); 1.2 k reads/day at 79 k rows/call

**Target.** MergeTree ORDER BY (ts, mint), month partitions, codecs, `mint`/`path` LowCardinality

**Expected gain.** B/row 26.2 → ~16 (lab 26.6 → 16.0, −40 %); `sol_usd_history` window read 93 k → ~window rows (≈ 26 k/h); merges: closed months frozen, open month still needs W#9

### Schema checklist (12 questions)

| # | question | answer (with the number that decides it) |
|---|---|---|
| 1 | need | ts, mint, usd_per_raw, decimals, sol_usd, trust, path, observed_at, valid_until read by `unpriced_reprice.rs:1658` and `sol_usd_history.rs:248`; `writer` (4.9x) audit. |
| 2 | types | `mint` 2,523 distinct and `path` 332 distinct per day [L10] → LowCardinality. |
| 3 | Nullable | none. |
| 4 | codecs | ts/observed_at/valid_until Delta under a time sort; prices Gorilla. 26.6 → 16.0 B/row [L10]. |
| 5 | sort / PK | **`(ts, mint)`**: the top family (`1517430160007738568`, 1.5 k/day) is `ts BETWEEN … AND sol_usd > 0` with no mint filter, so `(mint, ts)` scans every mint's rows in the partition (93 k rows/call); the reprice reader also bounds `ts`. |
| 6 | partition | month (400-day TTL). |
| 7 | version | append-only log, MergeTree correct. |
| 8 | TTL | 400 days (unchanged). |
| 9 | indexes | none. |
| 10 | granularity | 8192 (time-range reads). |
| 11 | settings | `ttl_only_drop_parts = 1` (month drops). |
| 12 | bytes / parts | 26.2 → ~16 B/row. |

### Target DDL

```sql
CREATE TABLE pulse.quote_price_log_v2
(
    chain        LowCardinality(String) DEFAULT 'solana' CODEC(ZSTD(1)),
    ts           DateTime64(3, 'UTC') CODEC(Delta, ZSTD(1)),
    mint         LowCardinality(String) CODEC(ZSTD(1)),
    usd_per_raw  Float64 CODEC(Gorilla, ZSTD(1)),
    decimals     UInt8 CODEC(ZSTD(1)),
    trust        LowCardinality(String) CODEC(ZSTD(1)),
    writer       LowCardinality(String) CODEC(ZSTD(1)),
    path         LowCardinality(String) CODEC(ZSTD(1)),
    sol_usd      Float64 CODEC(Gorilla, ZSTD(1)),
    observed_at  DateTime64(3, 'UTC') CODEC(Delta, ZSTD(1)),
    valid_until  DateTime64(3, 'UTC') CODEC(Delta, ZSTD(1)),
    ingest_time  DateTime64(3, 'UTC') MATERIALIZED now64(3) CODEC(Delta, ZSTD(1))
)
ENGINE = MergeTree
PARTITION BY toYYYYMM(ts)
ORDER BY (ts, mint)
TTL toDateTime(ts) + INTERVAL 400 DAY
SETTINGS index_granularity = 8192, ttl_only_drop_parts = 1;
```

### Bytes per row and rows per read (arithmetic)

- 625 k rows/day in the 1-day sample ≈ 26 k rows/hour; a 1-hour window reads ~26-34 k (granule rounding) instead of 93 k.
- Bytes 2.96 M × 16 ≈ 45 MiB.

### Dependencies and risk

- **Depends on:** none in code (both readers are time-bounded); build-beside + EXCHANGE
- **Risk:** Low: small table, build-beside + `INSERT SELECT` + `EXCHANGE TABLES` (pulse is Atomic), old table kept 7 days as the rollback.
- **Applied by:** T (re-key) + W#9

## 4. The change
Stage T.

## 5. Measured after (production, dated)
Stage T.

## 6. Verdict
Stage T.

## 7. Final document update
Stage T.
