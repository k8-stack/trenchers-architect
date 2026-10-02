# T-token_identity · `wt.token_identity`

**Opened:** 2026-10-01 · **Done:** — · **Verdict:** OPEN (Stage I inventoried; schema review in Stage S, change in Stage T)
**Evidence:** `tables/INVENTORY.md` (method, exact SQL, window). Numbers below are from those queries, run 2026-10-01 09:54-10:12 UTC as `ops_mcp_ro`.

## 1. What it is

**Purpose.** Token identity (symbol, name, image, decimals, supply) from DAS for the long tail, keyed (mint, chain).

**Writer.** st-api wallet_ledger/ch.rs:752; st-indexer identity_ch.rs:378. Cadence measured: 4,929 INSERT/day, 4,962 new parts/day.

**Readers (code, `solana-terminal` origin/main `d159c9f12`, outside `#[cfg(test)]` modules; max 5 files):**
  - `st-api/src/wallet_ledger/ch.rs`:685
  - `st-indexer/src/identity_ch.rs`:151
  - `st-indexer/src/token_card_backfill.rs`:686
  - `st-indexer/src/search_ch.rs`:1918

**Readers (production).** 12,295 SELECT/day touch it (first table in 12,296), 4 normalized families, 24,085 rows read per call for 14.01 result rows.

**First decision: REDESIGN.** #10/#11: 12.3 k reads/day at 24 k rows/call (39 GB/day); 4.9 k inserts/day → 1.6 GB/day merged (126x)

## 2. Current state (production, 2026-10-01)

DDL (migration DDL in `solana-terminal` origin/main (`migrations/clickhouse/0026_wallet_tracking.sql:214` for wt.fills, `0041_wallet_coverage.sql:314` for wt.token_identity, both re-keyed by 0050); prod DDL not visible to `ops_mcp_ro`):

```sql
CREATE TABLE IF NOT EXISTS wt.token_identity
(
    mint              String CODEC(ZSTD(1)),
    chain             LowCardinality(String) DEFAULT 'solana',
    ver               UInt64,
    symbol            String DEFAULT '' CODEC(ZSTD(1)),
    name              String DEFAULT '' CODEC(ZSTD(1)),
    image_uri         String DEFAULT '' CODEC(ZSTD(1)),
    json_uri          String DEFAULT '' CODEC(ZSTD(1)),
    decimals          UInt8  DEFAULT 0,
    decimals_known    UInt8  DEFAULT 0,
    supply_raw        UInt128 DEFAULT 0,
    supply_known      UInt8  DEFAULT 0,
    token_program     LowCardinality(String) DEFAULT '',
    src               LowCardinality(String) DEFAULT 'das',
    fetched_at        DateTime64(3,'UTC'),
    ingest_time       DateTime64(3,'UTC') MATERIALIZED now64(3) CODEC(DoubleDelta, ZSTD(1))
)
ENGINE = ReplacingMergeTree(ver)
ORDER BY (mint, chain)
SETTINGS index_granularity = 1024;
```

Storage:

| measure | value |
|---|---|
| rows | 560,906 |
| bytes on disk | 74.0 MiB |
| compression (uncompressed / compressed, data) | UNKNOWN |
| active / inactive parts | 7 / UNKNOWN |
| partitions | 1 (max UNKNOWN active parts in one partition) |
| growth (ops.ch_storage_snapshot 09-24 09:00 → 10-01 09:00, per day) | 11,701 rows, 1.5 MiB |

Writes (trailing 24 h to 2026-10-01 ~09:55 UTC):

| measure | value |
|---|---|
| INSERT statements (query_log, target = this table) | 4,929 |
| NewPart (part_log) / rows / MB | 4,962 / 34,247 / 12.6 MB |
| MergeParts bytes written | 1,593.4 MB |
| merge write amplification (merged / inserted bytes) | 126.5x |
| MutatePart (part_log) | 0 |
| ALTER / DELETE / DROP statements | 0 |

Reads (SELECT, trailing 24 h; attributed when this table is `tables[1]`; "any" counts every SELECT that touches it):

| measure | value |
|---|---|
| calls (first table) / calls (any position) | 12,296 / 12,295 |
| killed (Code 159) | 0 |
| bytes read | 38.8 GB |
| rows read per call (mean) | 24,085 |
| result rows per call (mean) | 14.01 |
| p95 duration | 141 ms |
| distinct normalized query families | 4 |

p50/p99, per-family rows, and `EXPLAIN indexes = 1` for the dominant shape: **Stage Q** (`queries/CATALOGUE.md`); not run in Stage I.

Columns:

UNKNOWN: the `ops_mcp_ro` user cannot see the `wt` database in `system.tables` / `system.columns` (0 rows returned). Needs a read by a user with access (Anand, or a `GRANT SHOW, SELECT ON wt.*` to `ops_mcp_ro`). Table size above is from `ops.ch_storage_snapshot` (written hourly by the CronJob as user `trenchers`, covers `pulse` and `wt`).

## 3. Best possible

_Stage S, 2026-10-02 · source of the cross-table rules (X1-X9) and every [P#]/[L#] measurement: `tables/SCHEMA.md`._

**Current.** RMT(ver) ORDER BY mint, G 1024, ZSTD(1) strings; 564 k rows, 74.4 MiB = 138 B/row; 76 parts (68 inactive); 12.3 k reads/day at 24 k rows/call

**Target.** same engine/key, G 256, ZSTD(3) on URIs

**Expected gain.** B/row 138 → ~131 (lab 147.3 → 139.9, −5 %); point read 4-24 k → ~2 k rows

### Schema checklist (12 questions)

| # | question | answer (with the number that decides it) |
|---|---|---|
| 1 | need | mint, name, symbol, image_uri, json_uri, decimals(_known), supply_raw/known, token_program, src, fetched_at read (`identity_ch.rs`, `wallet_ledger/ch.rs`, `token_card_backfill.rs`, `search_ch.rs`). |
| 2 | types | prod `supply_raw` is already UInt64. |
| 3 | Nullable | none. |
| 4 | codecs | URIs (56 % of bytes) ZSTD(3): 147.3 → 139.9 B/row [L10]; `ver`/`fetched_at` ZSTD. |
| 5 | sort / PK | `ORDER BY mint` (prod; the migration's `(mint, chain)` was re-keyed). |
| 6 | partition | `tuple()`. |
| 7 | version | `RMT(ver)`; 1.0 rows/mint after merge. |
| 8 | TTL | none. |
| 9 | indexes | none. |
| 10 | granularity | 256: ~8 active parts × 256 = 2 k. |
| 11 | settings | dedup 10,000 (none today). |
| 12 | bytes / parts | 138 → ~131 B/row; inactive parts are cadence (4.9 k inserts/day: W#9). |

### Target DDL

```sql
CREATE TABLE wt.token_identity_v2
(
    mint            String CODEC(ZSTD(1)),
    ver             UInt64 CODEC(ZSTD(1)),
    symbol          String DEFAULT '' CODEC(ZSTD(1)),
    name            String DEFAULT '' CODEC(ZSTD(1)),
    image_uri       String DEFAULT '' CODEC(ZSTD(3)),
    json_uri        String DEFAULT '' CODEC(ZSTD(3)),
    decimals        UInt8  DEFAULT 0 CODEC(ZSTD(1)),
    decimals_known  UInt8  DEFAULT 0 CODEC(ZSTD(1)),
    supply_raw      UInt64 DEFAULT 0 CODEC(ZSTD(1)),
    supply_known    UInt8  DEFAULT 0 CODEC(ZSTD(1)),
    token_program   LowCardinality(String) DEFAULT '' CODEC(ZSTD(1)),
    src             LowCardinality(String) DEFAULT 'das' CODEC(ZSTD(1)),
    fetched_at      DateTime64(3, 'UTC') CODEC(ZSTD(1)),
    ingest_time     DateTime64(3, 'UTC') MATERIALIZED now64(3) CODEC(ZSTD(1)),
    chain           LowCardinality(String) DEFAULT 'solana' CODEC(ZSTD(1))
)
ENGINE = ReplacingMergeTree(ver)
PARTITION BY tuple()
ORDER BY mint
SETTINGS index_granularity = 256, non_replicated_deduplication_window = 10000;
```

### Bytes per row and rows per read (arithmetic)

- `wt_token_identity` 10.7 k calls × 4.1 k rows (already OK) and the 975/day list variant at 255 k rows → ≈ list size × 8 × 256.
- Bytes 564 k × 131 ≈ 70 MiB.

### Dependencies and risk

- **Depends on:** none; build-beside + EXCHANGE
- **Risk:** Low: small table, build-beside + `INSERT SELECT` + `EXCHANGE TABLES` (pulse is Atomic), old table kept 7 days as the rollback.
- **Applied by:** T#6 point tables + W#9

## 4. The change
Stage T.

## 5. Measured after (production, dated)
Stage T.

## 6. Verdict
Stage T.

## 7. Final document update
Stage T.
