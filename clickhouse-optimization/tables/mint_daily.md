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
Stage S (schema checklist answered column by column → target DDL in `tables/SCHEMA.md`).

## 4. The change
Stage T.

## 5. Measured after (production, dated)
Stage T.

## 6. Verdict
Stage T.

## 7. Final document update
Stage T.
