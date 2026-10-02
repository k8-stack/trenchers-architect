# T-token_card · `pulse.token_card`

**Opened:** 2026-10-01 · **Done:** — · **Verdict:** OPEN (Stage I inventoried; schema review in Stage S, change in Stage T)
**Evidence:** `tables/INVENTORY.md` (method, exact SQL, window). Numbers below are from those queries, run 2026-10-01 09:54-10:12 UTC as `ops_mcp_ro`.

## 1. What it is

**Purpose.** Denormalised token card (identity, decimals, supply, socials, graduation, dex-paid) per (chain, mint), versioned.

**Writer.** st-indexer writer, `WriterEvent::TokenCard` → inserter persistence/clickhouse.rs:19655 (5 s; durable variant :19688). Cadence measured: 17,756 INSERT/day, 17,757 new parts/day.

**Readers (code, `solana-terminal` origin/main `d159c9f12`, outside `#[cfg(test)]` modules; max 5 files):**
  - `st-indexer/src/stonkfun_backfill.rs`:406
  - `st-indexer/src/token_card_backfill.rs`:580,876,902
  - `st-indexer/src/search_ch.rs`:574,636,2289
  - `st-indexer/src/creator_repair.rs`:494,513,528
  - `st-indexer/src/persistence/clickhouse.rs`:13071,13283,13359,13448

**Readers (production).** 185,148 SELECT/day touch it (first table in 179,994), 17 normalized families, 42,576 rows read per call for 71.47 result rows.

**First decision: REDESIGN.** #10/#11: 180 k reads/day at 42.6 k rows/call = 0.5 TB/day despite granularity 1,024 (11 parts); 51x merge amplification

## 2. Current state (production, 2026-10-01)

DDL (`system.tables.create_table_query` on prod, 2026-10-01 ~09:55 UTC):

```sql
CREATE TABLE pulse.token_card
(
    `chain` LowCardinality(String) DEFAULT 'solana',
    `mint` String,
    `ver` UInt64,
    `name` String DEFAULT '',
    `symbol` String DEFAULT '',
    `uri` String DEFAULT '',
    `creator` String DEFAULT '',
    `launchpad` LowCardinality(String) DEFAULT '',
    `also_on` Array(LowCardinality(String)),
    `created_at` DateTime64(3) DEFAULT toDateTime64(0, 3),
    `create_slot` UInt64 DEFAULT 0,
    `creation_anchored` UInt8 DEFAULT 0,
    `decimals` UInt8 DEFAULT 0,
    `decimals_known` UInt8 DEFAULT 0,
    `supply_raw` UInt128 DEFAULT 0,
    `supply_resolved` UInt8 DEFAULT 0,
    `token_program` LowCardinality(String) DEFAULT '',
    `image_url` String DEFAULT '',
    `description` String DEFAULT '',
    `twitter` String DEFAULT '',
    `website` String DEFAULT '',
    `telegram` String DEFAULT '',
    `dex_paid` UInt8 DEFAULT 0,
    `dex_paid_at` DateTime DEFAULT toDateTime(0),
    `lp_burned` UInt8 DEFAULT 0,
    `graduated` UInt8 DEFAULT 0,
    `graduated_at` DateTime64(3) DEFAULT toDateTime64(0, 3),
    `identity_src` LowCardinality(String) DEFAULT 'unknown',
    `identity_rank` UInt8 DEFAULT 0,
    `updated_at` DateTime MATERIALIZED now(),
    `lp_burned_known` UInt8 DEFAULT 0,
    INDEX idx_symbol_lc lower(symbol) TYPE bloom_filter(0.01) GRANULARITY 1,
    INDEX idx_name_ngram lower(name) TYPE ngrambf_v1(3, 4096, 2, 0) GRANULARITY 1
)
ENGINE = ReplacingMergeTree(ver)
PARTITION BY tuple()
ORDER BY (chain, mint)
SETTINGS index_granularity = 1024, non_replicated_deduplication_window = 1000
```

Storage:

| measure | value |
|---|---|
| rows | 2,659,931 |
| bytes on disk | 609.9 MiB |
| compression (uncompressed / compressed, data) | 1.49x |
| active / inactive parts | 11 / 125 |
| partitions | 1 (max 13 active parts in one partition) |
| growth (ops.ch_storage_snapshot 09-24 09:00 → 10-01 09:00, per day) | 157,819 rows, 36.7 MiB |

Writes (trailing 24 h to 2026-10-01 ~09:55 UTC):

| measure | value |
|---|---|
| INSERT statements (query_log, target = this table) | 17,756 |
| NewPart (part_log) / rows / MB | 17,757 / 209,910 / 130.4 MB |
| MergeParts bytes written | 6,696.2 MB |
| merge write amplification (merged / inserted bytes) | 51.4x |
| MutatePart (part_log) | 0 |
| ALTER / DELETE / DROP statements | 0 |

Reads (SELECT, trailing 24 h; attributed when this table is `tables[1]`; "any" counts every SELECT that touches it):

| measure | value |
|---|---|
| calls (first table) / calls (any position) | 179,994 / 185,148 |
| killed (Code 159) | 0 |
| bytes read | 506.3 GB |
| rows read per call (mean) | 42,576 |
| result rows per call (mean) | 71.47 |
| p95 duration | 76 ms |
| distinct normalized query families | 17 |

p50/p99, per-family rows, and `EXPLAIN indexes = 1` for the dominant shape: **Stage Q** (`queries/CATALOGUE.md`); not run in Stage I.

Columns:

| column | type | codec | compressed | uncompressed | ratio | % of table |
|---|---|---|---|---|---|---|
| `chain` | `LowCardinality(String)` | none (LZ4 default) | 0.0 MiB | 2.6 MiB | 182.77x | 0.0 % |
| `mint` | `String` | none (LZ4 default) | 108.5 MiB | 113.5 MiB | 1.05x | 18.2 % |
| `ver` | `UInt64` | none (LZ4 default) | 12.5 MiB | 20.2 MiB | 1.61x | 2.1 % |
| `name` | `String` | none (LZ4 default) | 21.8 MiB | 24.6 MiB | 1.13x | 3.7 % |
| `symbol` | `String` | none (LZ4 default) | 12.5 MiB | 13.3 MiB | 1.06x | 2.1 % |
| `uri` | `String` | none (LZ4 default) | 91.7 MiB | 141.0 MiB | 1.54x | 15.4 % |
| `creator` | `String` | none (LZ4 default) | 93.5 MiB | 104.9 MiB | 1.12x | 15.7 % |
| `launchpad` | `LowCardinality(String)` | none (LZ4 default) | 1.3 MiB | 2.6 MiB | 2.02x | 0.2 % |
| `also_on` | `Array(LowCardinality(String))` | none (LZ4 default) | 0.6 MiB | 20.3 MiB | 34.58x | 0.1 % |
| `created_at` | `DateTime64(3)` | none (LZ4 default) | 14.6 MiB | 20.2 MiB | 1.38x | 2.5 % |
| `create_slot` | `UInt64` | none (LZ4 default) | 12.1 MiB | 20.2 MiB | 1.67x | 2.0 % |
| `creation_anchored` | `UInt8` | none (LZ4 default) | 0.8 MiB | 2.5 MiB | 3.10x | 0.1 % |
| `decimals` | `UInt8` | none (LZ4 default) | 0.3 MiB | 2.5 MiB | 9.14x | 0.0 % |
| `decimals_known` | `UInt8` | none (LZ4 default) | 0.2 MiB | 2.5 MiB | 11.09x | 0.0 % |
| `supply_raw` | `UInt128` | none (LZ4 default) | 6.5 MiB | 40.4 MiB | 6.23x | 1.1 % |
| `supply_resolved` | `UInt8` | none (LZ4 default) | 1.4 MiB | 2.5 MiB | 1.86x | 0.2 % |
| `token_program` | `LowCardinality(String)` | none (LZ4 default) | 0.0 MiB | 2.6 MiB | 150.72x | 0.0 % |
| `image_url` | `String` | none (LZ4 default) | 103.3 MiB | 154.7 MiB | 1.50x | 17.4 % |
| `description` | `String` | none (LZ4 default) | 48.4 MiB | 71.0 MiB | 1.47x | 8.1 % |
| `twitter` | `String` | none (LZ4 default) | 26.0 MiB | 47.5 MiB | 1.82x | 4.4 % |
| `website` | `String` | none (LZ4 default) | 22.2 MiB | 34.9 MiB | 1.57x | 3.7 % |
| `telegram` | `String` | none (LZ4 default) | 1.1 MiB | 2.2 MiB | 2.01x | 0.2 % |
| `dex_paid` | `UInt8` | none (LZ4 default) | 0.0 MiB | 0.0 MiB | 2.38x | 0.0 % |
| `dex_paid_at` | `DateTime` | none (LZ4 default) | 0.0 MiB | 0.0 MiB | 1.71x | 0.0 % |
| `lp_burned` | `UInt8` | none (LZ4 default) | 0.4 MiB | 2.5 MiB | 5.75x | 0.1 % |
| `graduated` | `UInt8` | none (LZ4 default) | 1.0 MiB | 2.5 MiB | 2.47x | 0.2 % |
| `graduated_at` | `DateTime64(3)` | none (LZ4 default) | 2.9 MiB | 20.2 MiB | 6.90x | 0.5 % |
| `identity_src` | `LowCardinality(String)` | none (LZ4 default) | 1.1 MiB | 2.6 MiB | 2.25x | 0.2 % |
| `identity_rank` | `UInt8` | none (LZ4 default) | 1.2 MiB | 2.5 MiB | 2.06x | 0.2 % |
| `updated_at` | `DateTime` | none (LZ4 default) | 8.5 MiB | 10.1 MiB | 1.19x | 1.4 % |
| `lp_burned_known` | `UInt8` | none (LZ4 default) | 0.5 MiB | 1.3 MiB | 2.53x | 0.1 % |
| **total (columns)** | | | **595.1 MiB** | **888.6 MiB** | **1.49x** | 100 % |

Source: `system.columns` (compressed/uncompressed over active parts); % = share of the summed column bytes (marks, primary index and skip indexes are outside this sum).

## 3. Best possible

_Stage S, 2026-10-02 · source of the cross-table rules (X1-X9) and every [P#]/[L#] measurement: `tables/SCHEMA.md`._

**Current.** RMT(ver) ORDER BY (chain, mint), G 1024, 2 search idx; 2.66 M rows, 609.9 MiB = 240 B/row; 11 parts; 180 k reads/day at 42.6 k rows/call

**Target.** same key, G 256, ZSTD / ZSTD(3) text, search indexes dropped

**Expected gain.** B/row 240 → ~171 (lab 257.9 → 183.6, −29 %); single-mint read 11 k → 2.8 k rows; −12.4 MiB of unused index

### Schema checklist (12 questions)

| # | question | answer (with the number that decides it) |
|---|---|---|
| 1 | need | all 31 columns are in `latest_token_cards_sql` (`persistence/clickhouse.rs:13341`) and the registry hydration; `updated_at` (MATERIALIZED) is not selected by app code: keep as MATERIALIZED audit (1.4 %). |
| 2 | types | `supply_raw` UInt128 → UInt64 correct by protocol (sample max 9.99e18 < 2^64 [L7]) but writer-bound: defer to Stage W. `created_at`/`graduated_at` DateTime64(3): ms precision is used by the card (`toUnixTimestamp64Milli`). `dex_paid_at` DateTime fine. |
| 3 | Nullable | none; zero-epoch defaults are the established "unknown" sentinel. |
| 4 | codecs | mint 1.05x, creator 1.12x → ZSTD(1); uri/image_url/description/socials 1.5-1.8x → ZSTD(3). 257.9 → 183.6 B/row [L7]. |
| 5 | sort / PK | `ORDER BY (chain, mint)`; readers `chain = ? AND mint IN (…)` + `LIMIT 1 BY`. |
| 6 | partition | `tuple()`. |
| 7 | version | `RMT(ver)` correct (ver from the card builder). No deletes. |
| 8 | TTL | none. |
| 9 | indexes | `idx_symbol_lc` + `idx_name_ngram` DROP: [P9] 17 calls/day use them and read 2.71 M rows/call = 100 % of the table (the `lower(symbol) = ? OR lower(name) LIKE ?` shape never prunes); 12.4 MiB [P9]. Search moves to the registry (Q-C1 `search_metrics`). |
| 10 | granularity | 256: today 11 parts × 1,024; single-mint read 11 × 256 = 2.8 k. |
| 11 | settings | dedup 10,000 (1,000 today). |
| 12 | bytes / parts | 240 → ~171 B/row; 11 parts. |

### Target DDL

```sql
CREATE TABLE pulse.token_card_v2
(
    chain              LowCardinality(String) DEFAULT 'solana' CODEC(ZSTD(1)),
    mint               String CODEC(ZSTD(1)),
    ver                UInt64 CODEC(ZSTD(1)),
    name               String DEFAULT '' CODEC(ZSTD(1)),
    symbol             String DEFAULT '' CODEC(ZSTD(1)),
    uri                String DEFAULT '' CODEC(ZSTD(3)),
    creator            String DEFAULT '' CODEC(ZSTD(1)),
    launchpad          LowCardinality(String) DEFAULT '' CODEC(ZSTD(1)),
    also_on            Array(LowCardinality(String)) CODEC(ZSTD(1)),
    created_at         DateTime64(3) DEFAULT toDateTime64(0, 3) CODEC(ZSTD(1)),
    create_slot        UInt64 DEFAULT 0 CODEC(ZSTD(1)),
    creation_anchored  UInt8 DEFAULT 0 CODEC(ZSTD(1)),
    decimals           UInt8 DEFAULT 0 CODEC(ZSTD(1)),
    decimals_known     UInt8 DEFAULT 0 CODEC(ZSTD(1)),
    supply_raw         UInt128 DEFAULT 0 CODEC(ZSTD(1)),
    supply_resolved    UInt8 DEFAULT 0 CODEC(ZSTD(1)),
    token_program      LowCardinality(String) DEFAULT '' CODEC(ZSTD(1)),
    image_url          String DEFAULT '' CODEC(ZSTD(3)),
    description        String DEFAULT '' CODEC(ZSTD(3)),
    twitter            String DEFAULT '' CODEC(ZSTD(3)),
    website            String DEFAULT '' CODEC(ZSTD(3)),
    telegram           String DEFAULT '' CODEC(ZSTD(3)),
    dex_paid           UInt8 DEFAULT 0 CODEC(ZSTD(1)),
    dex_paid_at        DateTime DEFAULT toDateTime(0) CODEC(ZSTD(1)),
    lp_burned          UInt8 DEFAULT 0 CODEC(ZSTD(1)),
    graduated          UInt8 DEFAULT 0 CODEC(ZSTD(1)),
    graduated_at       DateTime64(3) DEFAULT toDateTime64(0, 3) CODEC(ZSTD(1)),
    identity_src       LowCardinality(String) DEFAULT 'unknown' CODEC(ZSTD(1)),
    identity_rank      UInt8 DEFAULT 0 CODEC(ZSTD(1)),
    updated_at         DateTime MATERIALIZED now() CODEC(ZSTD(1)),
    lp_burned_known    UInt8 DEFAULT 0 CODEC(ZSTD(1))
)
ENGINE = ReplacingMergeTree(ver)
PARTITION BY tuple()
ORDER BY (chain, mint)
SETTINGS index_granularity = 256, non_replicated_deduplication_window = 10000;
```

### Bytes per row and rows per read (arithmetic)

- `token_card_lookup` 160 k calls × 12.3 k rows = 1.97 G/day → 160 k × ~2.8 k = 0.45 G (single mint); list variant (22 k calls, ~4 mints) ≈ 4 × 2.8 k = 11 k (today 47 k).
- The `creator_repair` DISTINCT walk (10 k calls × 1.16 M rows) is a caller defect (Q-F1), not schema.
- Bytes 2.66 M × 171 ≈ 434 MiB (today 609.9 MiB).

### Dependencies and risk

- **Depends on:** none; build-beside + EXCHANGE; Q-F1 removes the DISTINCT walk (1.16 M rows/call)
- **Risk:** Low: small table, build-beside + `INSERT SELECT` + `EXCHANGE TABLES` (pulse is Atomic), old table kept 7 days as the rollback.
- **Applied by:** T#6 point tables (token_card)

### UNKNOWN (and the experiment that settles it)

- Whether the registry fully replaces ClickHouse search (Q-C1 `search_metrics`): if a ClickHouse search path stays, re-measure with a `tokenbf_v1` on `lower(symbol)` alone (the OR-with-LIKE shape is what defeats pruning).

## 4. The change
Stage T.

## 5. Measured after (production, dated)
Stage T.

## 6. Verdict
Stage T.

## 7. Final document update
Stage T.
