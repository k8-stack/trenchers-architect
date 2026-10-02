# T-trades · `pulse.trades`

**Opened:** 2026-10-01 · **Done:** — · **Verdict:** OPEN (Stage I inventoried; schema review in Stage S, change in Stage T)
**Evidence:** `tables/INVENTORY.md` (method, exact SQL, window). Numbers below are from those queries, run 2026-10-01 09:54-10:12 UTC as `ops_mcp_ro`.

## 1. What it is

**Purpose.** The raw fact table: one row per decoded swap event (Pump.fun and the AMM venues), the source of every candle, rollup and the raw-fallback counters/ATH/tape reads.

**Writer.** st-indexer writer `flush_rows` → `insert::<TradeRow>("trades")` persistence/clickhouse.rs:17446 (live lane 5,000 rows or 5 s; old-partition lane; heal/backfill lanes). Cadence measured: 19,081 INSERT/day, 19,082 new parts/day.

**Readers (code, `solana-terminal` origin/main `d159c9f12`, outside `#[cfg(test)]` modules; max 5 files):**
  - `st-api/src/portfolio_snapshot.rs`:367
  - `st-api/src/consistency_parity.rs`:445,615
  - `st-api/src/routes/internal_ai.rs`:1435,1634,2003,2027
  - `st-api/src/routes/admin_user_volume.rs`:102,239
  - `st-api/src/providers/kol_leaderboard.rs`:237,238,315
  - … 37 more files (grep `FROM pulse.trades` outside test modules, `116` sites)

**Readers (production).** 176,294 SELECT/day touch it (first table in 176,204), 226 normalized families, 3,207,307 rows read per call for 281.27 result rows.

**First decision: REDESIGN.** #5/#6/#4: 98.8 % of read bytes filter by mint (10-01 verification) on a (slot, signature, event_index) key: 61.9 TB/day, 3.2 M rows/call, 2,805 kills/day; `signature` 50.4 % of column bytes at 1.02x, no codec on 44 of 45 columns; 293 parts in one Blob day-partition

## 2. Current state (production, 2026-10-01)

DDL (`system.tables.create_table_query` on prod, 2026-10-01 ~09:55 UTC):

```sql
CREATE TABLE pulse.trades
(
    `block_time` DateTime64(3, 'UTC') CODEC(DoubleDelta, ZSTD(1)),
    `slot` UInt64,
    `signature` String,
    `event_index` Int32,
    `mint` String,
    `trader` String,
    `creator` String,
    `side` LowCardinality(String),
    `ix_name` LowCardinality(String),
    `sol_amount_lamports` UInt64,
    `token_amount_raw` UInt64,
    `token_decimals` UInt8 DEFAULT 0,
    `token_decimals_known` UInt8 DEFAULT 0,
    `token_decimals_authority` UInt8 DEFAULT 0,
    `token_decimals_source` LowCardinality(String) DEFAULT 'unknown',
    `fee_lamports` UInt64,
    `creator_fee_lamports` UInt64,
    `buyback_fee_lamports` UInt64,
    `is_mayhem` UInt8,
    `virtual_sol_reserves` UInt64,
    `virtual_token_reserves` UInt64,
    `real_sol_reserves` UInt64,
    `real_token_reserves` UInt64,
    `ingest_time` DateTime64(3, 'UTC') MATERIALIZED now64(3),
    `venue` LowCardinality(String) DEFAULT 'pump.fun',
    `writer_epoch` UInt64 DEFAULT 0,
    `network_fee_lamports` UInt64 DEFAULT 0,
    `counted_tip_lamports` UInt64 DEFAULT 0,
    `router_fee_gross_lamports` UInt64 DEFAULT 0,
    `pool` String DEFAULT '',
    `quote_mint` String DEFAULT '',
    `quote_amount_raw` UInt64 DEFAULT 0,
    `quote_decimals` UInt8 DEFAULT 0,
    `quote_virtual_reserve_raw` UInt128 DEFAULT 0,
    `quote_real_reserve_raw` UInt128 DEFAULT 0,
    `quote_usd` Float64 DEFAULT 0,
    `sol_usd` Float64 DEFAULT 0,
    `quote_path` String DEFAULT '',
    `quote_trust` LowCardinality(String) DEFAULT '',
    `pre_price_sol` Float64 DEFAULT 0,
    `post_price_sol` Float64 DEFAULT 0,
    `ohlc_side_pool` UInt8 DEFAULT 0,
    `tx_index` UInt32 DEFAULT 4294967295,
    `ohlc_main` UInt8 DEFAULT 2,
    INDEX idx_mint mint TYPE bloom_filter(0.01) GRANULARITY 4,
    INDEX idx_trader trader TYPE bloom_filter(0.01) GRANULARITY 4
)
ENGINE = ReplacingMergeTree(block_time)
PARTITION BY toYYYYMMDD(block_time)
ORDER BY (slot, signature, event_index)
TTL toDateTime(block_time) + toIntervalDay(60) TO VOLUME 'cold'
SETTINGS index_granularity = 8192, storage_policy = 'hot_cold', max_suspicious_broken_parts = 1000, non_replicated_deduplication_window = 1000, ttl_only_drop_parts = 1
```

Storage:

| measure | value |
|---|---|
| rows | 1,775,796,584 |
| bytes on disk | 293,684.6 MiB |
| compression (uncompressed / compressed, data) | 1.79x |
| active / inactive parts | 1675 / 130 |
| partitions | 497 (max 293 active parts in one partition) |
| growth (ops.ch_storage_snapshot 09-24 09:00 → 10-01 09:00, per day) | 18,429,500 rows, 3509.4 MiB |
| disks | `default` (P20) + `blob` (cold tier via `hot_cold` TTL move) |

Writes (trailing 24 h to 2026-10-01 ~09:55 UTC):

| measure | value |
|---|---|
| INSERT statements (query_log, target = this table) | 19,081 |
| NewPart (part_log) / rows / MB | 19,082 / 20,390,453 / 4,703.6 MB |
| MergeParts bytes written | 26,249.5 MB |
| merge write amplification (merged / inserted bytes) | 5.6x |
| MutatePart (part_log) | 0 |
| ALTER / DELETE / DROP statements | 19 schema ALTER (boot) |

Reads (SELECT, trailing 24 h; attributed when this table is `tables[1]`; "any" counts every SELECT that touches it):

| measure | value |
|---|---|
| calls (first table) / calls (any position) | 176,204 / 176,294 |
| killed (Code 159) | 2805 |
| bytes read | 61,915.3 GB |
| rows read per call (mean) | 3,207,307 |
| result rows per call (mean) | 281.27 |
| p95 duration | 1,380 ms |
| distinct normalized query families | 226 |

p50/p99, per-family rows, and `EXPLAIN indexes = 1` for the dominant shape: **Stage Q** (`queries/CATALOGUE.md`); not run in Stage I.

Columns:

| column | type | codec | compressed | uncompressed | ratio | % of table |
|---|---|---|---|---|---|---|
| `block_time` | `DateTime64(3, 'UTC')` | CODEC(DoubleDelta, ZSTD(1)) | 287.1 MiB | 13,531.6 MiB | 47.12x | 0.1 % |
| `slot` | `UInt64` | none (LZ4 default) | 275.9 MiB | 13,531.6 MiB | 49.04x | 0.1 % |
| `signature` | `String` | none (LZ4 default) | 147,662.7 MiB | 150,209.2 MiB | 1.02x | 50.4 % |
| `event_index` | `Int32` | none (LZ4 default) | 1,661.2 MiB | 6,468.6 MiB | 3.89x | 0.6 % |
| `mint` | `String` | none (LZ4 default) | 12,557.3 MiB | 75,935.2 MiB | 6.05x | 4.3 % |
| `trader` | `String` | none (LZ4 default) | 56,307.7 MiB | 75,666.0 MiB | 1.34x | 19.2 % |
| `creator` | `String` | none (LZ4 default) | 2,435.1 MiB | 15,854.7 MiB | 6.51x | 0.8 % |
| `side` | `LowCardinality(String)` | none (LZ4 default) | 833.3 MiB | 1,697.3 MiB | 2.04x | 0.3 % |
| `ix_name` | `LowCardinality(String)` | none (LZ4 default) | 1,053.4 MiB | 1,697.4 MiB | 1.61x | 0.4 % |
| `sol_amount_lamports` | `UInt64` | none (LZ4 default) | 10,006.3 MiB | 13,531.6 MiB | 1.35x | 3.4 % |
| `token_amount_raw` | `UInt64` | none (LZ4 default) | 12,457.4 MiB | 13,531.6 MiB | 1.09x | 4.3 % |
| `token_decimals` | `UInt8` | none (LZ4 default) | 229.0 MiB | 1,116.1 MiB | 4.87x | 0.1 % |
| `token_decimals_known` | `UInt8` | none (LZ4 default) | 9.7 MiB | 111.4 MiB | 11.47x | 0.0 % |
| `token_decimals_authority` | `UInt8` | none (LZ4 default) | 45.2 MiB | 111.4 MiB | 2.47x | 0.0 % |
| `token_decimals_source` | `LowCardinality(String)` | none (LZ4 default) | 48.7 MiB | 860.2 MiB | 17.65x | 0.0 % |
| `fee_lamports` | `UInt64` | none (LZ4 default) | 4,240.7 MiB | 13,528.8 MiB | 3.19x | 1.4 % |
| `creator_fee_lamports` | `UInt64` | none (LZ4 default) | 1,446.4 MiB | 9,188.7 MiB | 6.35x | 0.5 % |
| `buyback_fee_lamports` | `UInt64` | none (LZ4 default) | 1,578.9 MiB | 12,961.6 MiB | 8.21x | 0.5 % |
| `is_mayhem` | `UInt8` | none (LZ4 default) | 128.4 MiB | 358.3 MiB | 2.79x | 0.0 % |
| `virtual_sol_reserves` | `UInt64` | none (LZ4 default) | 6,177.3 MiB | 13,531.6 MiB | 2.19x | 2.1 % |
| `virtual_token_reserves` | `UInt64` | none (LZ4 default) | 5,172.3 MiB | 13,523.0 MiB | 2.61x | 1.8 % |
| `real_sol_reserves` | `UInt64` | none (LZ4 default) | 12,214.1 MiB | 13,531.6 MiB | 1.11x | 4.2 % |
| `real_token_reserves` | `UInt64` | none (LZ4 default) | 11,314.8 MiB | 13,530.8 MiB | 1.20x | 3.9 % |
| `ingest_time` | `DateTime64(3, 'UTC')` | none (LZ4 default) | 992.2 MiB | 13,531.6 MiB | 13.64x | 0.3 % |
| `venue` | `LowCardinality(String)` | none (LZ4 default) | 574.4 MiB | 1,697.4 MiB | 2.96x | 0.2 % |
| `writer_epoch` | `UInt64` | none (LZ4 default) | 62.4 MiB | 12,520.4 MiB | 200.57x | 0.0 % |
| `network_fee_lamports` | `UInt64` | none (LZ4 default) | 698.8 MiB | 3,343.9 MiB | 4.79x | 0.2 % |
| `counted_tip_lamports` | `UInt64` | none (LZ4 default) | 201.3 MiB | 3,272.4 MiB | 16.25x | 0.1 % |
| `router_fee_gross_lamports` | `UInt64` | none (LZ4 default) | 138.6 MiB | 2,846.1 MiB | 20.54x | 0.0 % |
| `pool` | `String` | none (LZ4 default) | 1,203.8 MiB | 7,176.3 MiB | 5.96x | 0.4 % |
| `quote_mint` | `String` | none (LZ4 default) | 22.9 MiB | 265.8 MiB | 11.58x | 0.0 % |
| `quote_amount_raw` | `UInt64` | none (LZ4 default) | 32.8 MiB | 669.7 MiB | 20.42x | 0.0 % |
| `quote_decimals` | `UInt8` | none (LZ4 default) | 8.7 MiB | 86.0 MiB | 9.90x | 0.0 % |
| `quote_virtual_reserve_raw` | `UInt128` | none (LZ4 default) | 24.7 MiB | 1,037.1 MiB | 41.91x | 0.0 % |
| `quote_real_reserve_raw` | `UInt128` | none (LZ4 default) | 34.6 MiB | 1,256.0 MiB | 36.32x | 0.0 % |
| `quote_usd` | `Float64` | none (LZ4 default) | 30.7 MiB | 669.7 MiB | 21.79x | 0.0 % |
| `sol_usd` | `Float64` | none (LZ4 default) | 14.2 MiB | 669.7 MiB | 47.28x | 0.0 % |
| `quote_path` | `String` | none (LZ4 default) | 23.0 MiB | 266.2 MiB | 11.58x | 0.0 % |
| `quote_trust` | `LowCardinality(String)` | none (LZ4 default) | 14.2 MiB | 153.6 MiB | 10.83x | 0.0 % |
| `pre_price_sol` | `Float64` | none (LZ4 default) | 227.3 MiB | 411.1 MiB | 1.81x | 0.1 % |
| `post_price_sol` | `Float64` | none (LZ4 default) | 216.8 MiB | 411.1 MiB | 1.90x | 0.1 % |
| `ohlc_side_pool` | `UInt8` | none (LZ4 default) | 0.3 MiB | 17.2 MiB | 67.54x | 0.0 % |
| `tx_index` | `UInt32` | none (LZ4 default) | 86.3 MiB | 205.5 MiB | 2.38x | 0.0 % |
| `ohlc_main` | `UInt8` | none (LZ4 default) | 2.9 MiB | 51.4 MiB | 17.49x | 0.0 % |
| **total (columns)** | | | **292,753.8 MiB** | **524,566.5 MiB** | **1.79x** | 100 % |

Source: `system.columns` (compressed/uncompressed over active parts); % = share of the summed column bytes (marks, primary index and skip indexes are outside this sum).

## 3. Best possible

_Stage S, 2026-10-02 · source of the cross-table rules (X1-X9) and every [P#]/[L#] measurement: `tables/SCHEMA.md`._

**Current.** RMT(block_time), PARTITION BY toYYYYMMDD (497 partitions, 1,675 parts, 293 in one Blob day), ORDER BY (slot, signature, event_index), G 8192, codec only on block_time, idx_mint/idx_trader blooms (547 MiB), Blob tier via TTL; 1.776 B rows, 286.7 GiB = 173.4 B/row; 176 k reads/day at 3.2 M rows/call, 2,805 kills/day

**Target.** RMT(ingest_version, is_deleted), PARTITION BY toYYYYMM, ORDER BY (mint, slot, signature, event_index), PRIMARY KEY (mint, slot), G 4096, X4 codecs, no skip indexes, single local tier, 13-month TTL

**Expected gain.** B/row 173.4 → ~110 (lab: 190.3 current → 168.5 mint-first sort only → 120.2 target, ratio 0.632) = 286.7 → ~181 GiB at today's rows; single-mint lifetime read 8.86 M → ≤ 135 k rows; parts/day unchanged (one per flush, W#9/W#11); merge amp UNKNOWN for month partitions

### Schema checklist (12 questions)

| # | question | answer (with the number that decides it) |
|---|---|---|
| 1 | need | 45 columns: all written by the decoder and read by at least one of 116 FROM sites (INVENTORY); no column has zero readers in code. `writer_epoch` (200x, 0.02 B/row) feeds `ingest_version`. `ingest_time` stays MATERIALIZED (0.48 B/row) for lag measurement. |
| 2 | types | measured [P2]: `slot` max 452.4 M (UInt32 would fit until ~2048) — kept UInt64: joins/compares with 20 tables and the ordinal; compressed cost equal (Delta). `event_index` max 28,003 (UInt16 would fit) — kept Int32: it is the second element of every `Tuple(UInt64, Int32)` ordinal state (X1); T64/ZSTD crop it to 0.07 B/row. `tx_index` UInt32 (max 4,844; sentinel 4294967295 for pre-09-28 rows). `quote_*_reserve_raw` UInt128: max 2.39e16 on 10-01 but the writer binds u128 (`quote_virtual_reserve_raw: u128`, clickhouse.rs:14225): keep; 0.14 B/row. `side` stays LowCardinality(String) (not §G's Enum8): Enum8 forces an i8 in the RowBinary writer and gains < 0.1 B/row over LC+ZSTD (side 0.17 B/row [L1]). |
| 3 | Nullable | none; 0 / '' / 4294967295 sentinels are what every reader tests. |
| 4 | codecs | X4, measured on 1.05 M rows [L1]: ZSTD(1) strings (signature 64.75 B/row, trader 9.46, mint 0.20), T64 on dense amounts/reserves, ZSTD on sparse fees, Delta on block_time/slot/ingest_time, Gorilla on prices, LC+ZSTD on enumerations (`quote_mint`, `quote_path` become LowCardinality: 435 / 488 distinct per day [P2]). ZSTD(3) on strings: no gain (120.1 vs 120.2). |
| 5 | sort / PK | `ORDER BY (mint, slot, signature, event_index)`, `PRIMARY KEY (mint, slot)`: 98.8 % of read bytes filter `mint` (10-01 verification); `slot` serves bounds and the tape order; `signature, event_index` complete the identity. No `sig_hash` (X2: +8.0 B/row). |
| 6 | partition | month (X5, ft-1 T1). Repair unit = month (REPLACE PARTITION from a corrected copy); TTL unit = month. |
| 7 | version / tombstone | X2: `RMT(ingest_version, is_deleted)`; forked rows get a tombstone insert (same key, higher version, is_deleted = 1); `FINAL` and `argMax(…, ingest_version)` readers honour it. Today `RMT(block_time)` keeps an arbitrary copy. |
| 8 | TTL | `TTL toDateTime(block_time) + INTERVAL 13 MONTH DELETE` with `ttl_only_drop_parts = 1` (drops whole months); Parquet export before drop (O#21). Product retention is UNKNOWN (final doc); 13 months at 18.4 M rows/day × 110 B ≈ 0.8 TB: needs the P30 disk. |
| 9 | indexes / projections / MVs | DROP `idx_mint` (58 MiB, redundant with the mint-first key) and `idx_trader` (489 MiB [P9]; the KOL read it served keeps 2,627 of 2,632 granules, api_kol_frontier card). No projection. Four MVs (candles_1s, mint_daily, trader_pnl_daily; trades_recent) re-pointed with `WHERE is_deleted = 0`. |
| 10 | granularity | **4096 (overturns §G.1 8192).** Lifetime single-mint read = (13 closed month parts + p open-month parts) × G (T1). p is UNKNOWN (10-30, never measured under 17 k flushes/day); at p = 20 the scoreboard target < 150 k rows needs G ≤ 4,545 → 4096 gives 135 k (8192 gives 270 k). Cost: 1.78 B / 4096 = 434 k marks; primary index (mint ~45 B + slot 8 B) ≈ 23 MB in RAM. |
| 11 | settings | `non_replicated_deduplication_window = 10000` (X3), `ttl_only_drop_parts = 1`, `max_bytes_to_merge_at_max_space_in_pool = 64424509440` (60 GiB, a closed month can reach one part), storage policy `default` (no Blob), no age-forced merge (T5) — compaction job for closed months with > 8 parts (§G.1). |
| 12 | bytes / parts | lab [L1] on 1,053,559 rows (all 1 part after OPTIMIZE): current 190.3, mint-first only 168.5, target 120.2, +sig_hash 128.2, ZSTD-only 124.8 B/row. Prod 173.4 × 0.632 ≈ 110 B/row (month locality should do better; ft-1 runbook ~105). |

### Target DDL

```sql
CREATE TABLE pulse.trades_v3
(
    block_time                DateTime64(3, 'UTC') CODEC(Delta, ZSTD(1)),
    slot                      UInt64  CODEC(Delta, ZSTD(1)),
    signature                 String  CODEC(ZSTD(1)),
    event_index               Int32   CODEC(ZSTD(1)),
    mint                      String  CODEC(ZSTD(1)),
    trader                    String  CODEC(ZSTD(1)),
    creator                   String  CODEC(ZSTD(1)),
    side                      LowCardinality(String) CODEC(ZSTD(1)),
    ix_name                   LowCardinality(String) CODEC(ZSTD(1)),
    sol_amount_lamports       UInt64  CODEC(T64, ZSTD(1)),
    token_amount_raw          UInt64  CODEC(T64, ZSTD(1)),
    token_decimals            UInt8   DEFAULT 0 CODEC(ZSTD(1)),
    token_decimals_known      UInt8   DEFAULT 0 CODEC(ZSTD(1)),
    token_decimals_authority  UInt8   DEFAULT 0 CODEC(ZSTD(1)),
    token_decimals_source     LowCardinality(String) DEFAULT 'unknown' CODEC(ZSTD(1)),
    fee_lamports              UInt64  CODEC(T64, ZSTD(1)),
    creator_fee_lamports      UInt64  CODEC(T64, ZSTD(1)),
    buyback_fee_lamports      UInt64  CODEC(T64, ZSTD(1)),
    is_mayhem                 UInt8   CODEC(ZSTD(1)),
    virtual_sol_reserves      UInt64  CODEC(T64, ZSTD(1)),
    virtual_token_reserves    UInt64  CODEC(T64, ZSTD(1)),
    real_sol_reserves         UInt64  CODEC(T64, ZSTD(1)),
    real_token_reserves       UInt64  CODEC(T64, ZSTD(1)),
    ingest_time               DateTime64(3, 'UTC') MATERIALIZED now64(3) CODEC(Delta, ZSTD(1)),
    venue                     LowCardinality(String) DEFAULT 'pump.fun' CODEC(ZSTD(1)),
    writer_epoch              UInt64  DEFAULT 0 CODEC(ZSTD(1)),
    network_fee_lamports      UInt64  DEFAULT 0 CODEC(ZSTD(1)),
    counted_tip_lamports      UInt64  DEFAULT 0 CODEC(ZSTD(1)),
    router_fee_gross_lamports UInt64  DEFAULT 0 CODEC(ZSTD(1)),
    pool                      String  DEFAULT '' CODEC(ZSTD(1)),
    quote_mint                LowCardinality(String) DEFAULT '' CODEC(ZSTD(1)),
    quote_amount_raw          UInt64  DEFAULT 0 CODEC(ZSTD(1)),
    quote_decimals            UInt8   DEFAULT 0 CODEC(ZSTD(1)),
    quote_virtual_reserve_raw UInt128 DEFAULT 0 CODEC(ZSTD(1)),
    quote_real_reserve_raw    UInt128 DEFAULT 0 CODEC(ZSTD(1)),
    quote_usd                 Float64 DEFAULT 0 CODEC(Gorilla, ZSTD(1)),
    sol_usd                   Float64 DEFAULT 0 CODEC(Gorilla, ZSTD(1)),
    quote_path                LowCardinality(String) DEFAULT '' CODEC(ZSTD(1)),
    quote_trust               LowCardinality(String) DEFAULT '' CODEC(ZSTD(1)),
    pre_price_sol             Float64 DEFAULT 0 CODEC(Gorilla, ZSTD(1)),
    post_price_sol            Float64 DEFAULT 0 CODEC(Gorilla, ZSTD(1)),
    ohlc_side_pool            UInt8   DEFAULT 0 CODEC(ZSTD(1)),
    tx_index                  UInt32  DEFAULT 4294967295 CODEC(T64, ZSTD(1)),
    ohlc_main                 UInt8   DEFAULT 2 CODEC(ZSTD(1)),
    lane                      LowCardinality(String) DEFAULT 'live' CODEC(ZSTD(1)),
    ingest_version            UInt64  CODEC(ZSTD(1)),
    is_deleted                UInt8   DEFAULT 0 CODEC(ZSTD(1))
)
ENGINE = ReplacingMergeTree(ingest_version, is_deleted)
PARTITION BY toYYYYMM(block_time)
ORDER BY (mint, slot, signature, event_index)
PRIMARY KEY (mint, slot)
TTL toDateTime(block_time) + INTERVAL 13 MONTH DELETE
SETTINGS index_granularity = 4096,
         non_replicated_deduplication_window = 10000,
         ttl_only_drop_parts = 1,
         max_bytes_to_merge_at_max_space_in_pool = 64424509440,
         storage_policy = 'default';
```

### Bytes per row and rows per read (arithmetic)

- **Counters / coverage / ATH raw single-mint read** (until Q-R1b retires it): today 8.86 M rows/call. Target (13 + p) × 4,096: p = 10 → 94 k, p = 20 → 135 k, p = 30 → 176 k.
- **Tape** (last N trades of a mint, `ORDER BY slot DESC LIMIT`): open-month parts × 4,096 ≈ 41-123 k worst case (today 35.5 M rows/call on 09-30).
- **Bytes:** 1.776 B rows × 110 B ≈ 182 GiB (today 286.7 GiB); at 13 months of steady state (18.4 M rows/day × 395 d = 7.3 B rows) ≈ 0.8 TB — the P30 disk is a precondition, not an option.
- **Primary index RAM:** 434 k marks × ~53 B ≈ 23 MB (8192 would be 11.5 MB).

### Dependencies and risk

- **Depends on:** writer: new columns `lane`, `ingest_version`, `is_deleted` (TradeRow struct + chunk_seq, W#11); confirmed-slot gate (W#12) before the copy; readers: tape/marks/counters keep their SQL (mint-first serves them), slot-window readers move to `trades_recent` (G.2); migration: build-beside `trades_v3`, month-by-month `INSERT SELECT`, re-attach 4 MVs (EXCHANGE proven on 25.3, T6; `pulse` is Atomic [P0]); P1 backup + P30 disk
- **Risk:** High: the largest rebuild (a month-by-month copy of ~1.8 B rows, 4 MVs re-attached, writer struct change). Mitigations: P1 backup, P30 disk, build-beside + parity per month, EXCHANGE re-proven on 24.8 (T6), rollback = EXCHANGE back while the old table is kept 7 days.
- **Applied by:** T#16 pulse.trades re-sort (after P1, W#11, W#12, P30 disk)

### UNKNOWN (and the experiment that settles it)

- Open-month part count p under 17-19 k flushes/day and the month-partition merge amplification (never measured; T1 caveat 3): run the ft-1 harness with a live-cadence replay for 7 days on `trades_v3`, read `system.parts` per partition hourly and `part_log` MergeParts bytes.
- G 4096 vs 2048 vs 8192 on real shapes: replay the catalogue literals (counters, tape, ATH, coverage) on ft-1 `trades_v3` at each granularity; decide by rows read and mark-cache misses.
- Product raw-retention requirement (13 months is the disk model's ceiling; final doc UNKNOWN).

## 4. The change
Stage T.

## 5. Measured after (production, dated)
Stage T.

## 6. Verdict
Stage T.

## 7. Final document update
Stage T.
