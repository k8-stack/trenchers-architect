# T-fills · `wt.fills`

**Opened:** 2026-10-01 · **Done:** — · **Verdict:** OPEN (Stage I inventoried; schema review in Stage S, change in Stage T)
**Evidence:** `tables/INVENTORY.md` (method, exact SQL, window). Numbers below are from those queries, run 2026-10-01 09:54-10:12 UTC as `ops_mcp_ro`.

## 1. What it is

**Purpose.** Per-wallet fills ledger for wallet tracking / portfolio scans (wt lane); written by st-api's wallet ledger.

**Writer.** st-api wallet_ledger/ch.rs:279 (wallet-ledger backfill/stream). Cadence measured: 549 INSERT/day, 2,094 new parts/day.

**Readers (code, `solana-terminal` origin/main `d159c9f12`, outside `#[cfg(test)]` modules; max 5 files):**
  - `st-api/src/wallet_ledger/ch.rs`:504,615
  - `st-wallet-tracking/src/read.rs`:96,137,167,220

**Readers (production).** 41 SELECT/day touch it (first table in 41), 1 normalized families, 1,657,058 rows read per call for 34007.66 result rows.

**First decision: REDESIGN.** #6: PARTITION BY intDiv(slot, 216000) under a wallet-first key → 1,252 partitions / 1,854 parts; 549 inserts → 2,094 parts/day; 1.66 M rows/call

## 2. Current state (production, 2026-10-01)

DDL (migration DDL in `solana-terminal` origin/main (`migrations/clickhouse/0026_wallet_tracking.sql:214` for wt.fills, `0041_wallet_coverage.sql:314` for wt.token_identity, both re-keyed by 0050); prod DDL not visible to `ops_mcp_ro`):

```sql
CREATE TABLE IF NOT EXISTS wt.fills
(
    wallet              String CODEC(ZSTD(1)),
    chain               LowCardinality(String) DEFAULT 'solana',
    slot                UInt64 CODEC(DoubleDelta, ZSTD(1)),
    signature           String CODEC(ZSTD(1)),
    leg_index           UInt16,
    ver                 UInt32 DEFAULT 1,
    source              LowCardinality(String) DEFAULT 'stream',
    block_time          DateTime64(3,'UTC') CODEC(DoubleDelta, ZSTD(1)),
    block_time_src      LowCardinality(String),
    side                LowCardinality(String),
    venue               LowCardinality(String) DEFAULT 'unknown',
    program             String DEFAULT '' CODEC(ZSTD(1)),
    mint                String CODEC(ZSTD(1)),
    token_raw           UInt128,
    token_decimals      UInt8,
    token_decimals_src  LowCardinality(String),
    token_post_observed_raw  UInt128 DEFAULT 0,
    token_accounts_observed  UInt16 DEFAULT 0,
    token_accounts_closed    UInt16 DEFAULT 0,
    activity            LowCardinality(String) DEFAULT 'unknown',
    value_kind          LowCardinality(String),
    value_leg_src       LowCardinality(String) DEFAULT 'none',
    value_lamports      UInt128 DEFAULT 0,
    quote_mint          String DEFAULT '' CODEC(ZSTD(1)),
    quote_raw           UInt128 DEFAULT 0,
    quote_decimals      UInt8  DEFAULT 0,
    value_usd_e6        Int64  DEFAULT 0,
    value_usd_src       LowCardinality(String) DEFAULT 'none',
    sol_usd_e6          UInt64 DEFAULT 0,
    sol_usd_src         LowCardinality(String) DEFAULT 'none',
    sol_usd_at          DateTime64(3,'UTC') DEFAULT toDateTime64(0,3,'UTC') CODEC(DoubleDelta, ZSTD(1)),
    tx_fee_lamports     UInt128 DEFAULT 0,
    is_fee_payer        UInt8  DEFAULT 0,
    venue_fee_lamports  UInt128 DEFAULT 0,
    venue_fee_known     UInt8  DEFAULT 0,
    writer_epoch        UInt64 DEFAULT 0,
    recorded_at         DateTime64(3,'UTC') CODEC(DoubleDelta, ZSTD(1)),
    ingest_time         DateTime64(3,'UTC') MATERIALIZED now64(3) CODEC(DoubleDelta, ZSTD(1))
)
ENGINE = ReplacingMergeTree(ver)
PARTITION BY intDiv(slot, 216000)
ORDER BY (wallet, chain, slot, signature, leg_index)
SETTINGS index_granularity = 2048, non_replicated_deduplication_window = 1000;
```

Storage:

| measure | value |
|---|---|
| rows | 6,575,392 |
| bytes on disk | 617.1 MiB |
| compression (uncompressed / compressed, data) | UNKNOWN |
| active / inactive parts | 1854 / UNKNOWN |
| partitions | 1252 (max UNKNOWN active parts in one partition) |
| growth (ops.ch_storage_snapshot 09-24 09:00 → 10-01 09:00, per day) | 310,972 rows, 28.3 MiB |

Writes (trailing 24 h to 2026-10-01 ~09:55 UTC):

| measure | value |
|---|---|
| INSERT statements (query_log, target = this table) | 549 |
| NewPart (part_log) / rows / MB | 2,094 / 522,856 / 51.8 MB |
| MergeParts bytes written | 628.6 MB |
| merge write amplification (merged / inserted bytes) | 12.1x |
| MutatePart (part_log) | 0 |
| ALTER / DELETE / DROP statements | 0 |

Reads (SELECT, trailing 24 h; attributed when this table is `tables[1]`; "any" counts every SELECT that touches it):

| measure | value |
|---|---|
| calls (first table) / calls (any position) | 41 / 41 |
| killed (Code 159) | 0 |
| bytes read | 6.8 GB |
| rows read per call (mean) | 1,657,058 |
| result rows per call (mean) | 34007.66 |
| p95 duration | 3,118 ms |
| distinct normalized query families | 1 |

p50/p99, per-family rows, and `EXPLAIN indexes = 1` for the dominant shape: **Stage Q** (`queries/CATALOGUE.md`); not run in Stage I.

Columns:

UNKNOWN: the `ops_mcp_ro` user cannot see the `wt` database in `system.tables` / `system.columns` (0 rows returned). Needs a read by a user with access (Anand, or a `GRANT SHOW, SELECT ON wt.*` to `ops_mcp_ro`). Table size above is from `ops.ch_storage_snapshot` (written hourly by the CronJob as user `trenchers`, covers `pulse` and `wt`).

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
