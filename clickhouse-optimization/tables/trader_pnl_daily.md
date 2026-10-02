# T-trader_pnl_daily · `pulse.trader_pnl_daily`

**Opened:** 2026-10-01 · **Done:** — · **Verdict:** OPEN (Stage I inventoried; schema review in Stage S, change in Stage T)
**Evidence:** `tables/INVENTORY.md` (method, exact SQL, window). Numbers below are from those queries, run 2026-10-01 09:54-10:12 UTC as `ops_mcp_ro`.

## 1. What it is

**Purpose.** Per (mint, trader, day) buy/sell sums for trader PnL and pro-trader views, fed by an MV from trades; 90-day TTL.

**Writer.** MV `trader_pnl_daily_mv` FROM pulse.trades (every trades insert). Cadence measured: 0 INSERT/day, 19,082 new parts/day.

**Readers (code, `solana-terminal` origin/main `d159c9f12`, outside `#[cfg(test)]` modules; max 5 files):**
  - `st-indexer/src/pro_trader_reconciler.rs`:597,720,2391
  - `st-indexer/src/trader_pnl_backfill.rs`:448
  - `st-indexer/src/terminal/traders.rs`:325,2886,3154

**Readers (production).** 8 SELECT/day touch it (first table in 8), 4 normalized families, 58,135,826 rows read per call for 25236.25 result rows.

**First decision: REDESIGN.** #5: 8 reads/day each scanning 58 M rows (p95 133 s) because readers group by trader on a (mint, trader, day) key; `trader` 57 % of column bytes at 1.06x; 19 k parts/day for 8 reads

## 2. Current state (production, 2026-10-01)

DDL (`system.tables.create_table_query` on prod, 2026-10-01 ~09:55 UTC):

```sql
CREATE TABLE pulse.trader_pnl_daily
(
    `mint` String,
    `trader` String,
    `day` Date,
    `buy_lamports` SimpleAggregateFunction(sum, UInt64),
    `sell_lamports` SimpleAggregateFunction(sum, UInt64),
    `buy_tokens_raw` SimpleAggregateFunction(sum, UInt64),
    `sell_tokens_raw` SimpleAggregateFunction(sum, UInt64),
    `buys` SimpleAggregateFunction(sum, UInt64),
    `sells` SimpleAggregateFunction(sum, UInt64),
    `first_trade` SimpleAggregateFunction(min, DateTime),
    `last_trade` SimpleAggregateFunction(max, DateTime)
)
ENGINE = AggregatingMergeTree
PARTITION BY toYYYYMM(day)
ORDER BY (mint, trader, day)
TTL day + toIntervalDay(90)
SETTINGS index_granularity = 8192, non_replicated_deduplication_window = 1000
```

Storage:

| measure | value |
|---|---|
| rows | 150,951,622 |
| bytes on disk | 10,798.7 MiB |
| compression (uncompressed / compressed, data) | 1.97x |
| active / inactive parts | 30 / 125 |
| partitions | 3 (max 12 active parts in one partition) |
| growth (ops.ch_storage_snapshot 09-24 09:00 → 10-01 09:00, per day) | 3,786,114 rows, 272.5 MiB |

Writes (trailing 24 h to 2026-10-01 ~09:55 UTC):

| measure | value |
|---|---|
| INSERT statements (query_log, target = this table) | 0 |
| NewPart (part_log) / rows / MB | 19,082 / 17,504,940 / 1,363.3 MB |
| MergeParts bytes written | 6,367.4 MB |
| merge write amplification (merged / inserted bytes) | 4.7x |
| MutatePart (part_log) | 0 |
| ALTER / DELETE / DROP statements | 0 |

Reads (SELECT, trailing 24 h; attributed when this table is `tables[1]`; "any" counts every SELECT that touches it):

| measure | value |
|---|---|
| calls (first table) / calls (any position) | 8 / 8 |
| killed (Code 159) | 0 |
| bytes read | 65.9 GB |
| rows read per call (mean) | 58,135,826 |
| result rows per call (mean) | 25236.25 |
| p95 duration | 132,902 ms |
| distinct normalized query families | 4 |

p50/p99, per-family rows, and `EXPLAIN indexes = 1` for the dominant shape: **Stage Q** (`queries/CATALOGUE.md`); not run in Stage I.

Columns:

| column | type | codec | compressed | uncompressed | ratio | % of table |
|---|---|---|---|---|---|---|
| `mint` | `String` | none (LZ4 default) | 160.7 MiB | 6,458.8 MiB | 40.18x | 1.5 % |
| `trader` | `String` | none (LZ4 default) | 6,105.6 MiB | 6,466.4 MiB | 1.06x | 56.6 % |
| `day` | `Date` | none (LZ4 default) | 47.2 MiB | 287.8 MiB | 6.09x | 0.4 % |
| `buy_lamports` | `SimpleAggregateFunction(sum, UInt64)` | none (LZ4 default) | 657.8 MiB | 1,151.2 MiB | 1.75x | 6.1 % |
| `sell_lamports` | `SimpleAggregateFunction(sum, UInt64)` | none (LZ4 default) | 715.8 MiB | 1,151.2 MiB | 1.61x | 6.6 % |
| `buy_tokens_raw` | `SimpleAggregateFunction(sum, UInt64)` | none (LZ4 default) | 899.9 MiB | 1,151.2 MiB | 1.28x | 8.3 % |
| `sell_tokens_raw` | `SimpleAggregateFunction(sum, UInt64)` | none (LZ4 default) | 837.9 MiB | 1,151.2 MiB | 1.37x | 7.8 % |
| `buys` | `SimpleAggregateFunction(sum, UInt64)` | none (LZ4 default) | 231.1 MiB | 1,151.2 MiB | 4.98x | 2.1 % |
| `sells` | `SimpleAggregateFunction(sum, UInt64)` | none (LZ4 default) | 228.1 MiB | 1,151.2 MiB | 5.05x | 2.1 % |
| `first_trade` | `SimpleAggregateFunction(min, DateTime)` | none (LZ4 default) | 452.5 MiB | 575.6 MiB | 1.27x | 4.2 % |
| `last_trade` | `SimpleAggregateFunction(max, DateTime)` | none (LZ4 default) | 456.0 MiB | 575.6 MiB | 1.26x | 4.2 % |
| **total (columns)** | | | **10,792.6 MiB** | **21,271.3 MiB** | **1.97x** | 100 % |

Source: `system.columns` (compressed/uncompressed over active parts); % = share of the summed column bytes (marks, primary index and skip indexes are outside this sum).

## 3. Best possible

_Stage S, 2026-10-02 · source of the cross-table rules (X1-X9) and every [P#]/[L#] measurement: `tables/SCHEMA.md`._

**Current.** AMT, month partitions, ORDER BY (mint, trader, day), G 8192, no codecs, TTL 90 d; 151 M rows, 10.5 GiB = 75.0 B/row; 8 reads/day at 58 M rows/call

**Target.** same engine/key/partition/TTL, G 2048, X4 codecs; **no `p_by_trader` projection** in this cut

**Expected gain.** B/row 75.0 → ~53 (lab 75.5 → 53.3, −29 %) → 10.5 → ~7.5 GiB; top-traders (Q-R2) rollup reads ~25-60 k rows

### Schema checklist (12 questions)

| # | question | answer (with the number that decides it) |
|---|---|---|
| 1 | need | all 11 columns are the per-(mint, trader, day) PnL components read by `terminal/traders.rs`, `pro_trader_reconciler.rs`, `trader_pnl_backfill.rs`. |
| 2 | types | sums cannot be narrowed (24.8 rejects `SimpleAggregateFunction(sum, UInt32)` [L8]); note `max(buy_lamports)` = 2^64 − 1 in the sample [L8]: wrapped sums from decode artefacts (see Open observations). |
| 3 | Nullable | none. |
| 4 | codecs | [L8] 8.53 M merged rows: trader 42.1 → 30.3 B/row (ZSTD), amounts T64, counts T64 (1.65 → 0.38), first/last_trade Delta. 75.5 → 53.3 B/row. |
| 5 | sort / PK | `(mint, trader, day)` (top traders per mint, Q-R2). |
| 6 | partition | month (90-day TTL, X5). |
| 7 | version | AMT + dedup token (X3). |
| 8 | TTL | **90 days kept (overturns §G.5 13 months)**: 13 months = 3.79 M rows/day × 395 d × 53 B ≈ 79 GB vs ≈ 18 GB at 90 d; lifetime top-traders for mints older than 90 d read `trades_v3` (mint-first) instead. Product decision if longer is wanted. |
| 9 | projections | **`p_by_trader` not adopted (overturns §G.5).** [L8]: the projection adds **82.8 B/row (+155 %; 53.3 → 136.1 B/row)** = +12.5 GB, and 24.8 requires `deduplicate_merge_projection_mode = 'rebuild'` on AMT (Code 344), i.e. every merge re-sorts the projection. Its only measured reader is the KOL day chunk (151 calls/day, ~109 wallets, one UTC day, sealed days cached in Redis). Decide by experiment (UNKNOWN below). |
| 10 | granularity | 2048: mint reads cost (≤ 4 partitions × ~10 parts) × G; 8192 → ≤ 330 k floor, 2048 → ≤ 82 k. |
| 11 | settings | dedup 10,000. |
| 12 | bytes / parts | 75.0 → ~53 B/row; parts unchanged (MV, one per trades flush). |

### Target DDL

```sql
CREATE TABLE pulse.trader_pnl_daily_v2
(
    mint             String CODEC(ZSTD(1)),
    trader           String CODEC(ZSTD(1)),
    day              Date   CODEC(Delta, ZSTD(1)),
    buy_lamports     SimpleAggregateFunction(sum, UInt64) CODEC(T64, ZSTD(1)),
    sell_lamports    SimpleAggregateFunction(sum, UInt64) CODEC(T64, ZSTD(1)),
    buy_tokens_raw   SimpleAggregateFunction(sum, UInt64) CODEC(T64, ZSTD(1)),
    sell_tokens_raw  SimpleAggregateFunction(sum, UInt64) CODEC(T64, ZSTD(1)),
    buys             SimpleAggregateFunction(sum, UInt64) CODEC(T64, ZSTD(1)),
    sells            SimpleAggregateFunction(sum, UInt64) CODEC(T64, ZSTD(1)),
    first_trade      SimpleAggregateFunction(min, DateTime) CODEC(Delta, ZSTD(1)),
    last_trade       SimpleAggregateFunction(max, DateTime) CODEC(Delta, ZSTD(1))
)
ENGINE = AggregatingMergeTree
PARTITION BY toYYYYMM(day)
ORDER BY (mint, trader, day)
TTL day + INTERVAL 90 DAY
SETTINGS index_granularity = 2048, non_replicated_deduplication_window = 10000;
```

### Bytes per row and rows per read (arithmetic)

- Top traders 7 d (Q-R2): a mint's rows over 7 days ≈ result rows (2,033 traders) → 1-3 granules per part × ≤ 2 partitions × ~10 parts × 2,048 ≈ 25-60 k (today 4.03 M on trades).
- KOL (151 calls/day): with the projection ~10-50 k rows; without it, a one-day `trader IN (…)` read scans the month partition (≈ 85 M rows): stays on `trades` until decided.
- Bytes 151 M × 53 ≈ 7.5 GiB.

### Dependencies and risk

- **Depends on:** Q-R2 (enable the rollup read path); KOL path experiment (UNKNOWN); build-beside + INSERT SELECT + EXCHANGE of the MV target
- **Risk:** Low for codecs/granularity (copy of an MV target); the KOL path is the open decision.
- **Applied by:** T#17 trader_pnl_daily (codecs, granularity); KOL path decided by experiment

### UNKNOWN (and the experiment that settles it)

- KOL path: compare on ft-1 (a) `p_by_trader` projection (+155 % bytes, rebuild merges), (b) a dictionary-filtered MV `kol_pnl_daily` (`WHERE dictHas('kol_wallets', trader)`, tiny but one more part per flush), (c) leaving KOL on `trades_v3` with Redis-sealed day chunks; decide by bytes, parts/day and the 151 calls' rows read.

## 4. The change
Stage T.

## 5. Measured after (production, dated)
Stage T.

## 6. Verdict
Stage T.

## 7. Final document update
Stage T.
