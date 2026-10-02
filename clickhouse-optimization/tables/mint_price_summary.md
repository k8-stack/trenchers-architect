# T-mint_price_summary · `pulse.mint_price_summary`

**Opened:** 2026-10-01 · **Done:** — · **Verdict:** OPEN (Stage I inventoried; schema review in Stage S, change in Stage T)
**Evidence:** `tables/INVENTORY.md` (method, exact SQL, window). Numbers below are from those queries, run 2026-10-01 09:54-10:12 UTC as `ops_mcp_ro`.

## 1. What it is

**Purpose.** Per-mint ATH / first / last timestamp folded from candles_1s by MV; read for ATH and search.

**Writer.** MV `mint_price_summary_mv` FROM pulse.candles_1s; backfill mint_price_summary_backfill.rs:113; quote_scale_repair/graduate.rs:976. Cadence measured: 0 INSERT/day, 19,368 new parts/day.

**Readers (code, `solana-terminal` origin/main `d159c9f12`, outside `#[cfg(test)]` modules; max 5 files):**
  - `st-indexer/src/mint_price_summary_backfill.rs`:153,169
  - `st-indexer/src/trade_backfill.rs`:3536
  - `st-indexer/src/search_ch.rs`:1017,2315
  - `st-indexer/src/quote_scale_repair/graduate.rs`:914,972

**Readers (production).** 47,934 SELECT/day touch it (first table in 47,932), 8 normalized families, 45,664 rows read per call for 1.0 result rows.

**First decision: REDESIGN.** #9: retire into mint_daily (final doc G.5): 48 k point reads/day at 45.7 k rows/call; 11.2 GB/day of merges (51x) to keep 136 MiB; ratio 1.06

## 2. Current state (production, 2026-10-01)

DDL (`system.tables.create_table_query` on prod, 2026-10-01 ~09:55 UTC):

```sql
CREATE TABLE pulse.mint_price_summary
(
    `mint` String,
    `ath_high` SimpleAggregateFunction(max, Float64),
    `first_ts` SimpleAggregateFunction(min, DateTime),
    `last_ts` SimpleAggregateFunction(max, DateTime)
)
ENGINE = AggregatingMergeTree
PARTITION BY tuple()
ORDER BY mint
SETTINGS index_granularity = 8192
```

Storage:

| measure | value |
|---|---|
| rows | 2,465,210 |
| bytes on disk | 135.7 MiB |
| compression (uncompressed / compressed, data) | 1.06x |
| active / inactive parts | 10 / 137 |
| partitions | 1 (max 8 active parts in one partition) |
| growth (ops.ch_storage_snapshot 09-24 09:00 → 10-01 09:00, per day) | 53,074 rows, 2.9 MiB |

Writes (trailing 24 h to 2026-10-01 ~09:55 UTC):

| measure | value |
|---|---|
| INSERT statements (query_log, target = this table) | 0 |
| NewPart (part_log) / rows / MB | 19,368 / 3,652,002 / 217.9 MB |
| MergeParts bytes written | 11,216.5 MB |
| merge write amplification (merged / inserted bytes) | 51.5x |
| MutatePart (part_log) | 0 |
| ALTER / DELETE / DROP statements | 0 |

Reads (SELECT, trailing 24 h; attributed when this table is `tables[1]`; "any" counts every SELECT that touches it):

| measure | value |
|---|---|
| calls (first table) / calls (any position) | 47,932 / 47,934 |
| killed (Code 159) | 0 |
| bytes read | 120.0 GB |
| rows read per call (mean) | 45,664 |
| result rows per call (mean) | 1.0 |
| p95 duration | 15 ms |
| distinct normalized query families | 8 |

p50/p99, per-family rows, and `EXPLAIN indexes = 1` for the dominant shape: **Stage Q** (`queries/CATALOGUE.md`); not run in Stage I.

Columns:

| column | type | codec | compressed | uncompressed | ratio | % of table |
|---|---|---|---|---|---|---|
| `mint` | `String` | none (LZ4 default) | 94.9 MiB | 101.1 MiB | 1.07x | 73.1 % |
| `ath_high` | `SimpleAggregateFunction(max, Float64)` | none (LZ4 default) | 16.9 MiB | 18.0 MiB | 1.07x | 13.0 % |
| `first_ts` | `SimpleAggregateFunction(min, DateTime)` | none (LZ4 default) | 9.0 MiB | 9.0 MiB | 1.00x | 7.0 % |
| `last_ts` | `SimpleAggregateFunction(max, DateTime)` | none (LZ4 default) | 9.0 MiB | 9.0 MiB | 1.00x | 7.0 % |
| **total (columns)** | | | **129.9 MiB** | **137.2 MiB** | **1.06x** | 100 % |

Source: `system.columns` (compressed/uncompressed over active parts); % = share of the summed column bytes (marks, primary index and skip indexes are outside this sum).

## 3. Best possible

_Stage S, 2026-10-02 · source of the cross-table rules (X1-X9) and every [P#]/[L#] measurement: `tables/SCHEMA.md`._

**Current.** AMT ORDER BY mint, G 8192, MV from candles_1s, dedup window 0; 2.47 M rows, 135.7 MiB; 19.4 k parts/day, 11.2 GB/day merges (51x); 48 k reads/day at 45.7 k rows/call

**Target.** RETIRE: readers move to `mint_daily_v2` (`max(high_price)`, `min(first_price_ts)`, `max(last_price_ts)`); MV and table dropped after 7 clean days

**Expected gain.** −135.7 MiB, −19.4 k parts/day, −11.2 GB/day merge writes; reads 45.7 k → ≤ 2.6 k rows (mint_daily point read)

### Schema checklist (12 questions)

| # | question | answer (with the number that decides it) |
|---|---|---|
| 1 | need | `ath_high`, `first_ts`, `last_ts` are read (three families [P7]); all three move to `mint_daily_v2`; `mint` is the key. |
| 2 | types | n/a (retired). If it were kept: Float64 + DateTime are already minimal. |
| 3 | Nullable | n/a. |
| 4 | codecs | n/a (would be ZSTD; ratio 1.06x today). |
| 5 | sort / PK | n/a. |
| 6 | partition | n/a. |
| 7 | version | n/a; note today's dedup window is 0, so every replayed candles block double-folds `max/min` harmlessly but still writes a part. |
| 8 | TTL | n/a. |
| 9 | indexes / MVs | `mint_price_summary_mv` (candles_1s → summary) is the cost: one part per candles flush (19.4 k/day) for a 136 MiB table; retire. |
| 10 | granularity | n/a. |
| 11 | settings | n/a. |
| 12 | bytes / parts | today 57.7 B/row, 10 active / 137 inactive parts; target 0. |

### Target DDL

```sql
-- no table: answers come from pulse.mint_daily_v2
SELECT max(high_price) AS ath_high, min(first_price_ts) AS first_ts, max(last_price_ts) AS last_ts
FROM pulse.mint_daily WHERE mint = ?;      -- ≤ 10 parts × 256 rows
-- after 7 clean days: DROP VIEW pulse.mint_price_summary_mv; DROP TABLE pulse.mint_price_summary;
```

### Bytes per row and rows per read (arithmetic)

- 47.9 k calls × 45.7 k rows = 2.19 G rows/day → 47.9 k × 2.6 k = 0.12 G.
- Write side: 19,368 NewPart + 11.2 GB MergeParts/day removed (INVENTORY).

### Dependencies and risk

- **Depends on:** mint_daily_v2 new columns + parity run (UNKNOWN in the mint_daily card); readers: `trade_backfill.rs:3528` (summary_peak), `search_ch.rs:1017/2315`, `quote_scale_repair/graduate.rs:914/972`, `mint_price_summary_backfill.rs`; then drop MV + table
- **Risk:** Low after parity; rollback = keep the MV attached until 7 clean days.
- **Applied by:** Q-R1b (retire after mint_daily_v2 parity)

### UNKNOWN (and the experiment that settles it)

- Parity of `high_price` vs `ath_high` (see mint_daily).

## 4. The change
Stage T.

## 5. Measured after (production, dated)
Stage T.

## 6. Verdict
Stage T.

## 7. Final document update
Stage T.
