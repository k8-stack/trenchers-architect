# T-mint_daily · `pulse.mint_daily`

**Opened:** 2026-10-01 · **Done:** — · **Verdict:** OPEN (Stage I inventoried; schema review in Stage S, change in Stage T)
**Evidence:** `tables/INVENTORY.md` (method, exact SQL, window). Numbers below are from those queries, run 2026-10-01 09:54-10:12 UTC as `ops_mcp_ro`.

## 1. What it is

**Purpose.** Per (mint, day) rollup of trades (counters, volume, fees, first/last signature, slot bounds); the "rollup answer" behind token counters when the gate is open.

**Writer.** MV `mint_daily_mv` FROM pulse.trades; `mint_daily_backfill_mv` FROM the Null table (mint_daily_backfill.rs:436); rollup_repair.rs:374. Cadence measured: 0 INSERT/day, 19,082 new parts/day.

**Readers (code, `solana-terminal` origin/main `d159c9f12`, outside `#[cfg(test)]` modules; max 5 files):**
  - `st-indexer/src/mint_daily_backfill.rs`:454
  - `st-indexer/src/mint_daily_fold.rs`:456
  - `st-indexer/src/mint_daily.rs`:267,294,309,319
  - `st-indexer/src/rollup_repair.rs`:59,329,338,406
  - `st-indexer/src/transfers_backfill.rs`:353
  - … 1 more files (grep `FROM pulse.mint_daily` outside test modules, `17` sites)

**Readers (production).** 151,466 SELECT/day touch it (first table in 151,465), 15 normalized families, 202,411 rows read per call for 2.19 result rows.

**First decision: REDESIGN.** #10/#4: 151 k point reads/day at 202 k rows/call for 2.2 rows = 1.6 TB/day; first_sig + last_sig 73 % of column bytes at 1.06x

## 2. Current state (production, 2026-10-01)

DDL (`system.tables.create_table_query` on prod, 2026-10-01 ~09:55 UTC):

```sql
CREATE TABLE pulse.mint_daily
(
    `mint` String,
    `day` Date,
    `min_slot` SimpleAggregateFunction(min, UInt64),
    `max_slot` SimpleAggregateFunction(max, UInt64),
    `first_sig` AggregateFunction(argMin, String, Tuple(UInt64, Int32)),
    `first_time` AggregateFunction(argMin, DateTime64(3, 'UTC'), Tuple(UInt64, Int32)),
    `last_sig` AggregateFunction(argMax, String, Tuple(UInt64, Int32)),
    `trades` SimpleAggregateFunction(sum, UInt64),
    `buys` SimpleAggregateFunction(sum, UInt64),
    `sells` SimpleAggregateFunction(sum, UInt64),
    `vol_lamports` SimpleAggregateFunction(sum, UInt64),
    `fees_lamports` SimpleAggregateFunction(sum, UInt64)
)
ENGINE = AggregatingMergeTree
PARTITION BY toYYYYMM(day)
ORDER BY (mint, day)
SETTINGS index_granularity = 8192, non_replicated_deduplication_window = 1000
```

Storage:

| measure | value |
|---|---|
| rows | 6,694,591 |
| bytes on disk | 1,746.2 MiB |
| compression (uncompressed / compressed, data) | 1.23x |
| active / inactive parts | 50 / 126 |
| partitions | 20 (max 10 active parts in one partition) |
| growth (ops.ch_storage_snapshot 09-24 09:00 → 10-01 09:00, per day) | 95,040 rows, 25.6 MiB |

Writes (trailing 24 h to 2026-10-01 ~09:55 UTC):

| measure | value |
|---|---|
| INSERT statements (query_log, target = this table) | 0 |
| NewPart (part_log) / rows / MB | 19,082 / 3,642,998 / 1,025.5 MB |
| MergeParts bytes written | 3,974.8 MB |
| merge write amplification (merged / inserted bytes) | 3.9x |
| MutatePart (part_log) | 0 |
| ALTER / DELETE / DROP statements | 0 |

Reads (SELECT, trailing 24 h; attributed when this table is `tables[1]`; "any" counts every SELECT that touches it):

| measure | value |
|---|---|
| calls (first table) / calls (any position) | 151,465 / 151,466 |
| killed (Code 159) | 9 |
| bytes read | 1,618.1 GB |
| rows read per call (mean) | 202,411 |
| result rows per call (mean) | 2.19 |
| p95 duration | 44 ms |
| distinct normalized query families | 15 |

p50/p99, per-family rows, and `EXPLAIN indexes = 1` for the dominant shape: **Stage Q** (`queries/CATALOGUE.md`); not run in Stage I.

Columns:

| column | type | codec | compressed | uncompressed | ratio | % of table |
|---|---|---|---|---|---|---|
| `mint` | `String` | none (LZ4 default) | 197.1 MiB | 283.3 MiB | 1.44x | 11.4 % |
| `day` | `Date` | none (LZ4 default) | 8.4 MiB | 12.6 MiB | 1.51x | 0.5 % |
| `min_slot` | `SimpleAggregateFunction(min, UInt64)` | none (LZ4 default) | 30.3 MiB | 50.5 MiB | 1.66x | 1.8 % |
| `max_slot` | `SimpleAggregateFunction(max, UInt64)` | none (LZ4 default) | 30.3 MiB | 50.5 MiB | 1.67x | 1.8 % |
| `first_sig` | `AggregateFunction(argMin, String, Tuple(UInt64, Int32))` | none (LZ4 default) | 626.9 MiB | 667.3 MiB | 1.06x | 36.4 % |
| `first_time` | `AggregateFunction(argMin, DateTime64(3, 'UTC'), Tuple(UInt64, Int32))` | none (LZ4 default) | 82.6 MiB | 138.7 MiB | 1.68x | 4.8 % |
| `last_sig` | `AggregateFunction(argMax, String, Tuple(UInt64, Int32))` | none (LZ4 default) | 626.9 MiB | 667.3 MiB | 1.06x | 36.4 % |
| `trades` | `SimpleAggregateFunction(sum, UInt64)` | none (LZ4 default) | 18.1 MiB | 50.5 MiB | 2.78x | 1.1 % |
| `buys` | `SimpleAggregateFunction(sum, UInt64)` | none (LZ4 default) | 16.8 MiB | 50.5 MiB | 3.00x | 1.0 % |
| `sells` | `SimpleAggregateFunction(sum, UInt64)` | none (LZ4 default) | 17.2 MiB | 50.5 MiB | 2.93x | 1.0 % |
| `vol_lamports` | `SimpleAggregateFunction(sum, UInt64)` | none (LZ4 default) | 38.9 MiB | 50.5 MiB | 1.30x | 2.3 % |
| `fees_lamports` | `SimpleAggregateFunction(sum, UInt64)` | none (LZ4 default) | 30.6 MiB | 50.5 MiB | 1.65x | 1.8 % |
| **total (columns)** | | | **1,724.1 MiB** | **2,122.4 MiB** | **1.23x** | 100 % |

Source: `system.columns` (compressed/uncompressed over active parts); % = share of the summed column bytes (marks, primary index and skip indexes are outside this sum).

## 3. Best possible

_Stage S, 2026-10-02 · source of the cross-table rules (X1-X9) and every [P#]/[L#] measurement: `tables/SCHEMA.md`._

**Current.** AMT, PARTITION BY toYYYYMM(day) (20 partitions, 15 of them < 3 k rows), ORDER BY (mint, day), G 8192, no codecs; 6.69 M rows, 1,746 MiB = 273.5 B/row; 151 k reads/day at 160-202 k rows/call

**Target.** AMT, PARTITION BY tuple(), G 256, ZSTD/T64/Delta, + exec_fee_lamports, exec_fee_overflow, high_price, first_price_ts, last_price_ts, fee_model; MV ordinal per X1

**Expected gain.** B/row 273.5 → ~206 (lab 289.1 → 217.4, −25 %) + ~10 B for the new columns; point read 160-186 k → ≤ 2.6 k rows (10 parts × 256); retires mint_price_summary (−19.4 k parts/day, −11.2 GB/day merges) and the raw counters/exec-fee/ATH reads (~27.5 TB/day, Q-R1b)

### Schema checklist (12 questions)

| # | question | answer (with the number that decides it) |
|---|---|---|
| 1 | need | every existing column has a reader (`mint_daily.rs` coverage/counters/walk seeds use min/max_slot, first_sig, first_time, last_sig, trades/buys/sells/vol/fees). New, each with its Q card: `exec_fee_lamports` + `exec_fee_overflow` (exec_fee, 26.3 k calls, 3.5 TB/day), `high_price` (ath_seed 2.1 k calls + ath_summary_peak 38.8 k), `first_price_ts`/`last_price_ts` (the three `mint_price_summary` families, 54 k calls), `fee_model` (gate retirement for counters_rebuild, Q-R1b). **Not adopted from §G.5**: `last_price`, `priced_trades/buys/sells` and `uniq_traders` (no reader in the catalogue; `uniqCombined64(String)` states are up to tens of KiB per busy (mint, day)). |
| 2 | types | sums stay UInt64 (24.8 rejects `SimpleAggregateFunction(sum, UInt32)` [L8]); `exec_fee_lamports` UInt64, not §G's UInt128: per-(mint, day) fees are < 10^15 lamports and the overflow flag records saturation. `first/last_price_ts` DateTime (second, as `mint_price_summary`). |
| 3 | Nullable | none. |
| 4 | codecs | mint 1.44x LZ4 → ZSTD(1); first_sig/last_sig states (73 % of bytes, 1.06x) ZSTD(1); day/min_slot/max_slot Delta,ZSTD (monotone within mint); counts T64. Table 289.1 → 217.4 B/row [L3]. |
| 5 | sort / PK | `ORDER BY (mint, day)`; every reader is `mint = ?` / `mint IN` (+ optional `day >=`). |
| 6 | partition | `tuple()` (overturns §G.5 month): readers carry no day bound, so each partition costs ≥ 1 granule per read; today 15 of 20 partitions (202408-202605) hold 1-2,680 rows each yet add 15 granules × 8,192 = 123 k rows to every point read [P6]. Repair unit stays the (mint, day) cell (rollup_repair) / the day (backfill: `ALTER … DELETE WHERE day` today, Null-table re-fold after C#14-style rework). |
| 7 | version | AMT, no version; duplicates are prevented by the dedup token through the MV (X3), not by the engine. No tombstone: a forked trade must never be folded (W#12 gate); repair re-derives the cell. |
| 8 | TTL | none: lifetime answer, ~95 k rows/day ≈ 20 MiB/day after codecs. |
| 9 | indexes / MVs | no index/projection. MVs `mint_daily_mv` (from trades) and `mint_daily_backfill_mv` (Null table) keep; both bodies get the X1 ordinal and the new columns. |
| 10 | granularity | 256 (X7): EXPLAIN 38-47 granules × 8,192 = 160-186 k today; target ~10 parts × 256 = 2.6 k. |
| 11 | settings | dedup 10,000 (1,000 today). §G.5's `min_age_to_force_merge_seconds = 3600` on a single partition is the X7 hazard: not adopted. |
| 12 | bytes / parts | 273.5 → ~216 B/row incl. new columns; parts/read 38-47 → ≤ 10. |

### Target DDL

```sql
CREATE TABLE pulse.mint_daily_v2
(
    mint               String CODEC(ZSTD(1)),
    day                Date   CODEC(Delta, ZSTD(1)),
    min_slot           SimpleAggregateFunction(min, UInt64) CODEC(Delta, ZSTD(1)),
    max_slot           SimpleAggregateFunction(max, UInt64) CODEC(Delta, ZSTD(1)),
    first_sig          AggregateFunction(argMin, String, Tuple(UInt64, Int32)) CODEC(ZSTD(1)),
    first_time         AggregateFunction(argMin, DateTime64(3, 'UTC'), Tuple(UInt64, Int32)) CODEC(ZSTD(1)),
    last_sig           AggregateFunction(argMax, String, Tuple(UInt64, Int32)) CODEC(ZSTD(1)),
    trades             SimpleAggregateFunction(sum, UInt64) CODEC(T64, ZSTD(1)),
    buys               SimpleAggregateFunction(sum, UInt64) CODEC(T64, ZSTD(1)),
    sells              SimpleAggregateFunction(sum, UInt64) CODEC(T64, ZSTD(1)),
    vol_lamports       SimpleAggregateFunction(sum, UInt64) CODEC(T64, ZSTD(1)),
    fees_lamports      SimpleAggregateFunction(sum, UInt64) CODEC(T64, ZSTD(1)),
    -- new (Q-R1b); each has a reader family in queries/CATALOGUE.md
    exec_fee_lamports  SimpleAggregateFunction(sum, UInt64) CODEC(T64, ZSTD(1)),
    exec_fee_overflow  SimpleAggregateFunction(max, UInt8)  CODEC(ZSTD(1)),
    high_price         SimpleAggregateFunction(max, Float64) CODEC(Gorilla, ZSTD(1)),   -- max(if(ohlc_eligible, greatest(open_price, price_sol), 0)), the candles_1s high
    first_price_ts     SimpleAggregateFunction(min, DateTime) CODEC(ZSTD(1)),           -- min(toStartOfSecond(block_time)) over priced trades = mint_price_summary.first_ts
    last_price_ts      SimpleAggregateFunction(max, DateTime) CODEC(ZSTD(1)),           -- = mint_price_summary.last_ts
    fee_model          SimpleAggregateFunction(min, UInt8)   CODEC(ZSTD(1))             -- fee clamp model the cell was folded with; min = oldest model wins
)
ENGINE = AggregatingMergeTree
PARTITION BY tuple()
ORDER BY (mint, day)
SETTINGS index_granularity = 256, non_replicated_deduplication_window = 10000;
-- mint_daily_mv / mint_daily_backfill_mv: ordinal = X1 expression (SCHEMA.md), price/eligibility = the candles_1s_mv expressions.
```

### Bytes per row and rows per read (arithmetic)

- `mint_daily_coverage` 92.6 k + `mint_daily_counters` 42.9 k + `14004396887008858754` 5.0 k calls × ~170 k rows = 23 G rows/day today → 140.6 k × 2.6 k = 0.37 G (−98 %).
- After Q-R1b the raw families (counters_rebuild 19.9 k × 8.77 M, exec_fee 26.3 k × 1.31 M, ath_seed_raw 2.1 k × 9.7 M) read `mint_daily` instead: +48 k calls × 2.6 k = 0.13 G rows/day replacing ~230 G rows/day.
- Lab 289.1 → 217.4 B/row is on a one-day derived sample (5,842 compact rows); applied to prod: 1,746 MiB × 0.752 ≈ 1.28 GiB + new columns (~10 B/row × 6.69 M ≈ 64 MiB) ≈ 1.35 GiB.

### Dependencies and risk

- **Depends on:** MV body change (`mint_daily_mv`, `mint_daily_backfill_mv`: X1 ordinal + price/fee expressions from `candles_1s_mv`); readers of the new columns (Q-R1b); migration = build-beside `mint_daily_v2`, backfill from `mint_daily` (existing columns, `INSERT SELECT` of states) + re-fold of the new columns from `trades` for the days still on disk, then EXCHANGE and re-point both MVs; P1 backup first
- **Risk:** Medium: MV body change on the hottest insert path (trades → mint_daily); a wrong expression corrupts the lifetime answer. Mitigation: build `mint_daily_v2` beside with its own MV, 7-day parity against the current table, then EXCHANGE.
- **Applied by:** Q-R1b (new columns + MV body) and T#6 (rebuild: partition, granularity, codecs) as one build-beside

### UNKNOWN (and the experiment that settles it)

- `high_price` parity vs `mint_price_summary.ath_high`: build the column in `mint_daily_v2` on ft-1 for 7 days and diff per mint (must be exact; both are max over the same eligible prices).
- `first_price_ts` vs `mint_daily.first_time`: [P10] on 32,839 mints ('A'…'AG') the summary's `first_ts` equals `argMinMerge(first_time)` within 1 s for 89.4 %, `mint_daily` is earlier for 10.5 %, later for 0.07 %: the two are different questions (first priced trade vs first trade), hence the separate column.

## 4. The change
Stage T.

## 5. Measured after (production, dated)
Stage T.

## 6. Verdict
Stage T.

## 7. Final document update
Stage T.
