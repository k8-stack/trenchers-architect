# T-trades_unpriced · `pulse.trades_unpriced`

**Opened:** 2026-10-01 · **Done:** — · **Verdict:** OPEN (Stage I inventoried; schema review in Stage S, change in Stage T)
**Evidence:** `tables/INVENTORY.md` (method, exact SQL, window). Numbers below are from those queries, run 2026-10-01 09:54-10:12 UTC as `ops_mcp_ro`.

## 1. What it is

**Purpose.** Quarantine of trades that could not be priced (reason-tagged), for reprice/replay; 30-day TTL.

**Writer.** st-indexer writer quarantine `insert::<UnpricedTradeRow>` persistence/clickhouse.rs:17541 and inserter :19577 (5 s). Cadence measured: 17,772 INSERT/day, 17,849 new parts/day.

**Readers (code, `solana-terminal` origin/main `d159c9f12`, outside `#[cfg(test)]` modules; max 5 files):**
  - `st-indexer/src/cohort_backfill.rs`:1038,6309,6314
  - `st-indexer/src/unpriced_reprice.rs`:1386,1528
  - `st-indexer/src/quarantine_replay.rs`:493
  - `st-indexer/src/quote_scale_repair.rs`:506
  - `st-indexer/src/unpriced.rs`:907
  - … 1 more files (grep `FROM pulse.trades_unpriced` outside test modules, `9` sites)

**Readers (production).** 19,558 SELECT/day touch it (first table in 721), 14 normalized families, 208,054 rows read per call for 391.51 result rows.

**First decision: REDESIGN.** #5: ORDER BY (reason, mint, …) while readers filter mint: 208 k rows/call; 48x merge amplification (10.2 GB merged for 213 MB inserted)

## 2. Current state (production, 2026-10-01)

DDL (`system.tables.create_table_query` on prod, 2026-10-01 ~09:55 UTC):

```sql
CREATE TABLE pulse.trades_unpriced
(
    `chain` LowCardinality(String) DEFAULT 'solana',
    `reason` LowCardinality(String),
    `mint` String CODEC(ZSTD(1)),
    `quote_mint` String DEFAULT '' CODEC(ZSTD(1)),
    `venue` LowCardinality(String) DEFAULT '',
    `slot` UInt64,
    `signature` String CODEC(ZSTD(1)),
    `event_index` Int32,
    `block_time` DateTime64(3, 'UTC'),
    `trader` String CODEC(ZSTD(1)),
    `side` LowCardinality(String),
    `sol_amount_lamports` UInt64 DEFAULT 0,
    `token_amount_raw` UInt64 DEFAULT 0,
    `token_decimals` UInt8 DEFAULT 0,
    `quote_amount_raw` UInt64 DEFAULT 0,
    `detail` String DEFAULT '' CODEC(ZSTD(1)),
    `ingest_time` DateTime64(3, 'UTC') MATERIALIZED now64(3) CODEC(DoubleDelta, ZSTD(1)),
    `pool` String DEFAULT '' CODEC(ZSTD(1)),
    `quote_decimals` UInt8 DEFAULT 0,
    `token_decimals_known` UInt8 DEFAULT 0,
    `virtual_quote_reserve_raw` UInt128 DEFAULT 0,
    `real_quote_reserve_raw` UInt128 DEFAULT 0,
    `virtual_token_reserve_raw` UInt128 DEFAULT 0,
    `real_token_reserve_raw` UInt128 DEFAULT 0,
    `fee_quote_raw` UInt64 DEFAULT 0,
    `creator` String DEFAULT '' CODEC(ZSTD(1))
)
ENGINE = ReplacingMergeTree
PARTITION BY toYYYYMMDD(block_time)
ORDER BY (reason, mint, slot, signature, event_index)
TTL toDateTime(block_time) + toIntervalDay(30)
SETTINGS index_granularity = 8192, ttl_only_drop_parts = 1
```

Storage:

| measure | value |
|---|---|
| rows | 30,785,351 |
| bytes on disk | 2,990.0 MiB |
| compression (uncompressed / compressed, data) | 2.47x |
| active / inactive parts | 114 / 135 |
| partitions | 29 (max 10 active parts in one partition) |
| growth (ops.ch_storage_snapshot 09-24 09:00 → 10-01 09:00, per day) | 1,480,286 rows, 144.2 MiB |

Writes (trailing 24 h to 2026-10-01 ~09:55 UTC):

| measure | value |
|---|---|
| INSERT statements (query_log, target = this table) | 17,772 |
| NewPart (part_log) / rows / MB | 17,849 / 1,199,695 / 212.6 MB |
| MergeParts bytes written | 10,200.8 MB |
| merge write amplification (merged / inserted bytes) | 48.0x |
| MutatePart (part_log) | 0 |
| ALTER / DELETE / DROP statements | 0 |

Reads (SELECT, trailing 24 h; attributed when this table is `tables[1]`; "any" counts every SELECT that touches it):

| measure | value |
|---|---|
| calls (first table) / calls (any position) | 721 / 19,558 |
| killed (Code 159) | 0 |
| bytes read | 8.4 GB |
| rows read per call (mean) | 208,054 |
| result rows per call (mean) | 391.51 |
| p95 duration | 86 ms |
| distinct normalized query families | 14 |

p50/p99, per-family rows, and `EXPLAIN indexes = 1` for the dominant shape: **Stage Q** (`queries/CATALOGUE.md`); not run in Stage I.

Columns:

| column | type | codec | compressed | uncompressed | ratio | % of table |
|---|---|---|---|---|---|---|
| `chain` | `LowCardinality(String)` | none (LZ4 default) | 0.2 MiB | 29.2 MiB | 145.46x | 0.0 % |
| `reason` | `LowCardinality(String)` | none (LZ4 default) | 0.2 MiB | 29.2 MiB | 183.50x | 0.0 % |
| `mint` | `String` | CODEC(ZSTD(1)) | 31.5 MiB | 1,307.7 MiB | 41.55x | 1.1 % |
| `quote_mint` | `String` | CODEC(ZSTD(1)) | 3.4 MiB | 256.9 MiB | 76.22x | 0.1 % |
| `venue` | `LowCardinality(String)` | none (LZ4 default) | 1.7 MiB | 29.2 MiB | 17.10x | 0.1 % |
| `slot` | `UInt64` | none (LZ4 default) | 87.6 MiB | 233.0 MiB | 2.66x | 3.0 % |
| `signature` | `String` | CODEC(ZSTD(1)) | 1,890.6 MiB | 2,586.5 MiB | 1.37x | 63.8 % |
| `event_index` | `Int32` | none (LZ4 default) | 3.1 MiB | 116.5 MiB | 37.41x | 0.1 % |
| `block_time` | `DateTime64(3, 'UTC')` | none (LZ4 default) | 82.2 MiB | 233.0 MiB | 2.83x | 2.8 % |
| `trader` | `String` | CODEC(ZSTD(1)) | 500.7 MiB | 1,255.2 MiB | 2.51x | 16.9 % |
| `side` | `LowCardinality(String)` | none (LZ4 default) | 8.1 MiB | 29.2 MiB | 3.62x | 0.3 % |
| `sol_amount_lamports` | `UInt64` | none (LZ4 default) | 93.3 MiB | 233.0 MiB | 2.50x | 3.1 % |
| `token_amount_raw` | `UInt64` | none (LZ4 default) | 172.7 MiB | 233.0 MiB | 1.35x | 5.8 % |
| `token_decimals` | `UInt8` | none (LZ4 default) | 0.6 MiB | 29.1 MiB | 51.60x | 0.0 % |
| `quote_amount_raw` | `UInt64` | none (LZ4 default) | 31.0 MiB | 180.2 MiB | 5.82x | 1.0 % |
| `detail` | `String` | CODEC(ZSTD(1)) | 0.4 MiB | 73.5 MiB | 183.17x | 0.0 % |
| `ingest_time` | `DateTime64(3, 'UTC')` | CODEC(DoubleDelta, ZSTD(1)) | 48.7 MiB | 233.0 MiB | 4.78x | 1.6 % |
| `pool` | `String` | CODEC(ZSTD(1)) | 1.4 MiB | 16.1 MiB | 11.32x | 0.0 % |
| `quote_decimals` | `UInt8` | none (LZ4 default) | 0.1 MiB | 3.7 MiB | 34.60x | 0.0 % |
| `token_decimals_known` | `UInt8` | none (LZ4 default) | 0.1 MiB | 3.7 MiB | 64.74x | 0.0 % |
| `virtual_quote_reserve_raw` | `UInt128` | none (LZ4 default) | 1.1 MiB | 42.5 MiB | 38.98x | 0.0 % |
| `real_quote_reserve_raw` | `UInt128` | none (LZ4 default) | 2.0 MiB | 54.9 MiB | 27.20x | 0.1 % |
| `virtual_token_reserve_raw` | `UInt128` | none (LZ4 default) | 1.4 MiB | 42.4 MiB | 30.40x | 0.0 % |
| `real_token_reserve_raw` | `UInt128` | none (LZ4 default) | 2.3 MiB | 54.8 MiB | 23.93x | 0.1 % |
| `fee_quote_raw` | `UInt64` | none (LZ4 default) | 0.5 MiB | 18.0 MiB | 33.64x | 0.0 % |
| `creator` | `String` | CODEC(ZSTD(1)) | 0.1 MiB | 3.3 MiB | 27.76x | 0.0 % |
| **total (columns)** | | | **2,965.0 MiB** | **7,327.1 MiB** | **2.47x** | 100 % |

Source: `system.columns` (compressed/uncompressed over active parts); % = share of the summed column bytes (marks, primary index and skip indexes are outside this sum).

## 3. Best possible

_Stage S, 2026-10-02 · source of the cross-table rules (X1-X9) and every [P#]/[L#] measurement: `tables/SCHEMA.md`._

**Current.** RMT (no version), day partitions, ORDER BY (reason, mint, slot, signature, event_index), G 8192, ZSTD on strings; 30.8 M rows, 2.99 GiB = 101.8 B/row; 721 first-table + 19.6 k any-position reads/day at 208 k rows/call; 48x merge amp

**Target.** same engine/partition/TTL, ORDER BY (mint, slot, signature, event_index, reason), PK (mint, slot), G 1024, Delta/T64 codecs

**Expected gain.** B/row 101.8 → ~96 (lab 138.7 → 130.5, −6 %; strings were already ZSTD); bundle-leg read 208 k → ~8 k rows once Q-B1 bounds it to 1-2 days; merge amp needs W#9

### Schema checklist (12 questions)

| # | question | answer (with the number that decides it) |
|---|---|---|
| 1 | need | all read by `unpriced_reprice.rs`, `quarantine_replay.rs`, `quote_scale_repair.rs`, `cohort_backfill.rs` (replay needs every trade field); keep. |
| 2 | types | reserves UInt128 (writer u128); `reason` 2 values in the sample [L9] → LC already. |
| 3 | Nullable | none. |
| 4 | codecs | strings already ZSTD (signature 1.37x); add Delta on slot/block_time, T64 on amounts, ZSTD on UInt128 → 138.7 → 130.5 B/row [L9]. |
| 5 | sort / PK | `(mint, slot, signature, event_index, reason)`, PK `(mint, slot)`: 19.6 k/day of the reads are the bundle leg `mint = ?` + window; the two `reason = ?` families (290/day) read a few hours of one day partition anyway. `reason` stays in the key (a trade can be quarantined for two reasons). |
| 6 | partition | day (X5: 30-day TTL, every reader time-bounded or will be after Q-B1). |
| 7 | version | plain RMT dedup on the full key is right (rows are immutable observations); reprice writes go to trades, not here. |
| 8 | TTL | 30 days, `ttl_only_drop_parts` (unchanged). |
| 9 | indexes | none. |
| 10 | granularity | 1024: bounded mint read = (1-2 days × ~4 parts) × 1,024 ≈ 8 k. |
| 11 | settings | add dedup window 10,000 (none today). |
| 12 | bytes / parts | 101.8 → ~96 B/row; parts unchanged (cadence: W#9). |

### Target DDL

```sql
CREATE TABLE pulse.trades_unpriced_v2
(
    chain                     LowCardinality(String) DEFAULT 'solana' CODEC(ZSTD(1)),
    reason                    LowCardinality(String) CODEC(ZSTD(1)),
    mint                      String  CODEC(ZSTD(1)),
    quote_mint                String  DEFAULT '' CODEC(ZSTD(1)),
    venue                     LowCardinality(String) DEFAULT '' CODEC(ZSTD(1)),
    slot                      UInt64  CODEC(Delta, ZSTD(1)),
    signature                 String  CODEC(ZSTD(1)),
    event_index               Int32   CODEC(ZSTD(1)),
    block_time                DateTime64(3, 'UTC') CODEC(Delta, ZSTD(1)),
    trader                    String  CODEC(ZSTD(1)),
    side                      LowCardinality(String) CODEC(ZSTD(1)),
    sol_amount_lamports       UInt64  DEFAULT 0 CODEC(T64, ZSTD(1)),
    token_amount_raw          UInt64  DEFAULT 0 CODEC(T64, ZSTD(1)),
    token_decimals            UInt8   DEFAULT 0 CODEC(ZSTD(1)),
    quote_amount_raw          UInt64  DEFAULT 0 CODEC(ZSTD(1)),
    detail                    String  DEFAULT '' CODEC(ZSTD(3)),
    ingest_time               DateTime64(3, 'UTC') MATERIALIZED now64(3) CODEC(ZSTD(1)),
    pool                      String  DEFAULT '' CODEC(ZSTD(1)),
    quote_decimals            UInt8   DEFAULT 0 CODEC(ZSTD(1)),
    token_decimals_known      UInt8   DEFAULT 0 CODEC(ZSTD(1)),
    virtual_quote_reserve_raw UInt128 DEFAULT 0 CODEC(ZSTD(1)),
    real_quote_reserve_raw    UInt128 DEFAULT 0 CODEC(ZSTD(1)),
    virtual_token_reserve_raw UInt128 DEFAULT 0 CODEC(ZSTD(1)),
    real_token_reserve_raw    UInt128 DEFAULT 0 CODEC(ZSTD(1)),
    fee_quote_raw             UInt64  DEFAULT 0 CODEC(ZSTD(1)),
    creator                   String  DEFAULT '' CODEC(ZSTD(1))
)
ENGINE = ReplacingMergeTree
PARTITION BY toYYYYMMDD(block_time)
ORDER BY (mint, slot, signature, event_index, reason)
PRIMARY KEY (mint, slot)
TTL toDateTime(block_time) + INTERVAL 30 DAY
SETTINGS index_granularity = 1024, ttl_only_drop_parts = 1, non_replicated_deduplication_window = 10000;
```

### Bytes per row and rows per read (arithmetic)

- Bundle leg (≈ 19.6 k/day): today 208 k rows/call; after Q-B1 (1-2 day partitions) × ~4 parts × 1,024 ≈ 4-8 k. Without Q-B1 the mint-first key alone would read ~30 days × 4 parts × 1,024 ≈ 123 k (still < 208 k).
- Bytes 30.8 M × 96 ≈ 2.75 GiB.

### Dependencies and risk

- **Depends on:** Q-B1 (block_time bound on the `bundle_buyers_window` unpriced leg) — without it a mint-first read opens every day partition (~30 × 4 parts); writer none; build-beside + EXCHANGE (30 days of data)
- **Risk:** Low: small table, build-beside + `INSERT SELECT` + `EXCHANGE TABLES` (pulse is Atomic), old table kept 7 days as the rollback.
- **Applied by:** T (quarantine) after Q-B1 bounds the bundle leg

## 4. The change
Stage T, in progress: st#4012 (`trades_unpriced_relayout.rs`, flag `CH_TRADES_UNPRICED_RELAYOUT`, TRE-8136 step 4). NOTE: the target DDL above is missing `virtual_quote_reserve_signed_raw` (migration 0162); the code uses the live 27-column list and refuses the switch on drift. Ledger: `solving/05-redesign-under-0.5tb.md` §6.

## 5. Measured after (production, dated)
Stage T.

## 6. Verdict
Stage T.

## 7. Final document update
Stage T.
