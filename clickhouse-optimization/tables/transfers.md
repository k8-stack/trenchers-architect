# T-transfers · `pulse.transfers`

**Opened:** 2026-10-01 · **Done:** — · **Verdict:** OPEN (Stage I inventoried; schema review in Stage S, change in Stage T). **2026-10-20: priority raised by issue 9, see §3a** (the layout is the cause of ~2.3 TB/day of holder reads; TTL proposal corrected)
**Evidence:** `tables/INVENTORY.md` (method, exact SQL, window). Numbers below are from those queries, run 2026-10-01 09:54-10:12 UTC as `ops_mcp_ro`.

## 1. What it is

**Purpose.** Raw SPL token transfers per mint (holder movement, cohort/backfill inputs).

**Writer.** st-indexer writer, `WriterEvent::Transfer` → inserter persistence/clickhouse.rs:18821 (5 s). Cadence measured: 17,837 INSERT/day, 17,920 new parts/day.

**Readers (code, `solana-terminal` origin/main `d159c9f12`, outside `#[cfg(test)]` modules; max 5 files):**
  - `st-indexer/src/cohort_backfill.rs`:1214
  - `st-indexer/src/transfers_backfill.rs`:452

**Readers (production).** 1,623 SELECT/day touch it (first table in 1,621), 9 normalized families, 26,557,509 rows read per call for 562.1 result rows.

**First decision: REDESIGN.** #6/#4: 890 day partitions / 2,072 parts (331 in one) so a mint-first read still opens ~900 parts: 26.6 M rows/call, p95 11.9 s; `signature` 65.4 % of column bytes at 1.27x, no codecs

## 2. Current state (production, 2026-10-01)

DDL (`system.tables.create_table_query` on prod, 2026-10-01 ~09:55 UTC):

```sql
CREATE TABLE pulse.transfers
(
    `block_time` DateTime64(3, 'UTC') CODEC(DoubleDelta, ZSTD(1)),
    `slot` UInt64,
    `signature` String,
    `event_index` Int32,
    `mint` String,
    `from_owner` String,
    `to_owner` String,
    `amount_raw` UInt64,
    `kind` LowCardinality(String),
    `ingest_time` DateTime64(3, 'UTC') MATERIALIZED now64(3),
    `venue` LowCardinality(String) DEFAULT 'pump.fun',
    `source` LowCardinality(String) DEFAULT ''
)
ENGINE = ReplacingMergeTree(block_time)
PARTITION BY toYYYYMMDD(block_time)
ORDER BY (mint, slot, signature, event_index)
TTL toDateTime(block_time) + toIntervalDay(30) TO VOLUME 'cold'
SETTINGS index_granularity = 8192, storage_policy = 'hot_cold', ttl_only_drop_parts = 1, non_replicated_deduplication_window = 1000
```

Storage:

| measure | value |
|---|---|
| rows | 393,218,614 |
| bytes on disk | 40,096.4 MiB |
| compression (uncompressed / compressed, data) | 2.43x |
| active / inactive parts | 2072 / 123 |
| partitions | 890 (max 331 active parts in one partition) |
| growth (ops.ch_storage_snapshot 09-24 09:00 → 10-01 09:00, per day) | 5,702,558 rows, 540.1 MiB |
| disks | `default` (P20) + `blob` (cold tier via `hot_cold` TTL move) |

Writes (trailing 24 h to 2026-10-01 ~09:55 UTC):

| measure | value |
|---|---|
| INSERT statements (query_log, target = this table) | 17,837 |
| NewPart (part_log) / rows / MB | 17,920 / 6,241,497 / 541.5 MB |
| MergeParts bytes written | 5,507.8 MB |
| merge write amplification (merged / inserted bytes) | 10.2x |
| MutatePart (part_log) | 0 |
| ALTER / DELETE / DROP statements | 0 |

Reads (SELECT, trailing 24 h; attributed when this table is `tables[1]`; "any" counts every SELECT that touches it):

| measure | value |
|---|---|
| calls (first table) / calls (any position) | 1,621 / 1,623 |
| killed (Code 159) | 0 |
| bytes read | 2,294.0 GB |
| rows read per call (mean) | 26,557,509 |
| result rows per call (mean) | 562.1 |
| p95 duration | 11,917 ms |
| distinct normalized query families | 9 |

p50/p99, per-family rows, and `EXPLAIN indexes = 1` for the dominant shape: **Stage Q** (`queries/CATALOGUE.md`); not run in Stage I.

Columns:

| column | type | codec | compressed | uncompressed | ratio | % of table |
|---|---|---|---|---|---|---|
| `block_time` | `DateTime64(3, 'UTC')` | CODEC(DoubleDelta, ZSTD(1)) | 119.5 MiB | 2,873.2 MiB | 24.04x | 0.3 % |
| `slot` | `UInt64` | none (LZ4 default) | 415.4 MiB | 2,873.2 MiB | 6.92x | 1.1 % |
| `signature` | `String` | none (LZ4 default) | 25,085.5 MiB | 31,894.8 MiB | 1.27x | 65.4 % |
| `event_index` | `Int32` | none (LZ4 default) | 250.5 MiB | 1,421.5 MiB | 5.67x | 0.7 % |
| `mint` | `String` | none (LZ4 default) | 107.7 MiB | 16,120.9 MiB | 149.69x | 0.3 % |
| `from_owner` | `String` | none (LZ4 default) | 4,483.6 MiB | 16,114.7 MiB | 3.59x | 11.7 % |
| `to_owner` | `String` | none (LZ4 default) | 6,055.6 MiB | 15,552.0 MiB | 2.57x | 15.8 % |
| `amount_raw` | `UInt64` | none (LZ4 default) | 1,740.3 MiB | 2,873.2 MiB | 1.65x | 4.5 % |
| `kind` | `LowCardinality(String)` | none (LZ4 default) | 5.4 MiB | 359.9 MiB | 66.58x | 0.0 % |
| `ingest_time` | `DateTime64(3, 'UTC')` | none (LZ4 default) | 95.5 MiB | 2,873.2 MiB | 30.10x | 0.2 % |
| `venue` | `LowCardinality(String)` | none (LZ4 default) | 1.7 MiB | 359.8 MiB | 211.75x | 0.0 % |
| `source` | `LowCardinality(String)` | none (LZ4 default) | 0.4 MiB | 18.4 MiB | 46.69x | 0.0 % |
| **total (columns)** | | | **38,361.1 MiB** | **93,335.0 MiB** | **2.43x** | 100 % |

Source: `system.columns` (compressed/uncompressed over active parts); % = share of the summed column bytes (marks, primary index and skip indexes are outside this sum).

## 3. Best possible

_Stage S, 2026-10-02 · source of the cross-table rules (X1-X9) and every [P#]/[L#] measurement: `tables/SCHEMA.md`._

**Current.** RMT(block_time), PARTITION BY toYYYYMMDD (890 partitions, 2,072 parts), ORDER BY (mint, slot, signature, event_index), G 8192, Blob tier after 30 d (never deleted); 393 M rows, 39.2 GiB = 106.9 B/row; 1.6 k reads/day at 26.6 M rows/call, p95 11.9 s

**Target.** RMT(ingest_version, is_deleted), month partitions, same key + PRIMARY KEY (mint, slot), G 4096, X4 codecs, TTL 90 days (archive first)

**Expected gain.** B/row 106.9 → ~73 (lab 104.3 → 71.3, −32 %); cohort_transfers 7.65 M → ~100 k rows; transfers_backfill_landed 36.9 M → ≤ 3 M; partitions 890 → ≤ 4; disk 39.2 GiB → ~35 GiB steady state at 90 d

### Schema checklist (12 questions)

| # | question | answer (with the number that decides it) |
|---|---|---|
| 1 | need | all 12 columns are read by `cohort_backfill.rs:1214` (from/to owner, kind) and `transfers_backfill.rs:452` (mint, slot, signature, event_index); `source` (lane tag) is the audit of which lane wrote it; keep. |
| 2 | types | `amount_raw` UInt64 (SPL u64; sample max 1.0e18); `event_index` Int32 (max 20 in sample) kept for key compatibility with trades; `kind` 3 values, `source` 4 values [L2] → LowCardinality. |
| 3 | Nullable | none. |
| 4 | codecs | signature 1.27x LZ4 → ZSTD(1) 38.6 B/row (repeats within a tx under the mint sort), from/to owner 2.6-3.6x → ZSTD 15.4 / 11.9 B/row, amount T64, slot/time Delta [L2]. 104.3 → 71.3 B/row. |
| 5 | sort / PK | keep `(mint, slot, signature, event_index)`, PK `(mint, slot)`. |
| 6 | partition | month (X5): today a single-mint read opens ~900 day partitions (INVENTORY) = 26.6 M rows/call. |
| 7 | version / tombstone | X2 (same as trades). |
| 8 | TTL | **90 days DELETE (overturns §G.3 13 months)**: readers only need mint-birth windows (cohort sweep over recently created mints) and the backfill window (2026-08-25 → 09-27); 13 months at the August writer rate (8-17 M rows/day × 73 B) = 220-480 GB, which the P30 model cannot hold beside 0.8 TB of trades. Parquet export before drop. |
| 9 | indexes | none. |
| 10 | granularity | 4096 (as trades: point-ish mint reads, floor = parts × G). |
| 11 | settings | dedup 10,000; `ttl_only_drop_parts = 1`; storage policy default. |
| 12 | bytes / parts | 106.9 → ~73 B/row; parts 2,072 → ~4 months × 10-30. |

### Target DDL

```sql
CREATE TABLE pulse.transfers_v2
(
    block_time      DateTime64(3, 'UTC') CODEC(Delta, ZSTD(1)),
    slot            UInt64  CODEC(Delta, ZSTD(1)),
    signature       String  CODEC(ZSTD(1)),
    event_index     Int32   CODEC(ZSTD(1)),
    mint            String  CODEC(ZSTD(1)),
    from_owner      String  CODEC(ZSTD(1)),
    to_owner        String  CODEC(ZSTD(1)),
    amount_raw      UInt64  CODEC(T64, ZSTD(1)),
    kind            LowCardinality(String) CODEC(ZSTD(1)),
    ingest_time     DateTime64(3, 'UTC') MATERIALIZED now64(3) CODEC(Delta, ZSTD(1)),
    venue           LowCardinality(String) DEFAULT 'pump.fun' CODEC(ZSTD(1)),
    source          LowCardinality(String) DEFAULT '' CODEC(ZSTD(1)),
    lane            LowCardinality(String) DEFAULT 'live' CODEC(ZSTD(1)),
    writer_epoch    UInt64  DEFAULT 0 CODEC(ZSTD(1)),
    ingest_version  UInt64  CODEC(ZSTD(1)),
    is_deleted      UInt8   DEFAULT 0 CODEC(ZSTD(1))
)
ENGINE = ReplacingMergeTree(ingest_version, is_deleted)
PARTITION BY toYYYYMM(block_time)
ORDER BY (mint, slot, signature, event_index)
PRIMARY KEY (mint, slot)
TTL toDateTime(block_time) + INTERVAL 90 DAY DELETE
SETTINGS index_granularity = 4096, non_replicated_deduplication_window = 10000,
         ttl_only_drop_parts = 1, storage_policy = 'default';
```

### Bytes per row and rows per read (arithmetic)

- `cohort_transfers` (`mint = ? AND kind = ?`): today 7.65 M rows/call; target (≤ 4 months × ~10-20 parts) × 4,096 ≈ 80-160 k, ~100 k typical; with the Q-B1 birth bound 1 month → ≤ 80 k.
- `transfers_backfill_landed` (≤ 30 mints, one slot window): today 36.9 M; target 30 mints × (1-2 partitions × ~15 parts) × 4,096 ≈ 1.8-3.7 M upper bound (contiguous mints share granules).
- Bytes: 393 M × 73 B ≈ 26.7 GiB today; steady state 90 d × 5.7 M rows/day × 73 B ≈ 35 GiB (≈ 105 GiB if the writer is repaired to 17 M/day).

### Dependencies and risk

- **Depends on:** writer: `ingest_version`/`is_deleted`/`lane` (X2) and the transfers writer repair (30 % of its August rate, final doc G.3); readers: Q-B1 bounds (`cohort_transfers` birth bound, `transfers_backfill_landed` block_time from the slot window); retention decision (UNKNOWN); build-beside + month `INSERT SELECT` + EXCHANGE
- **Risk:** Medium: writer repair is a precondition; retention change deletes data older than 90 days (archive first).
- **Applied by:** T#20 transfers (writer repair first)

### UNKNOWN (and the experiment that settles it)

- Transfers retention the product needs (holder history older than 90 days?): decide with the cohort/holders owners; measure the oldest `block_time` any transfers reader asks for over 7 days (P2 shape ids make it greppable).

## 3a. Update 2026-10-20 (issue 9; MEASURED, `solving/evidence/09-holders/46-transfers-layout.txt`)

**Priority raised.** Issue 9 (`solving/09-holder-reads.md` §14) found that this table's layout is the cause of the largest holder cost, and Anand rejected the query-side workaround (a per-token "birth day" floor, which only helps young tokens). The target layout above is now the recommended fix.

| | 2026-10-01 | 2026-10-20 |
|---|---:|---:|
| Rows | 393 M | 492 M |
| Disk | 39.2 GiB | 47.96 GiB |
| Partitions (days) | 890 | 911 |
| Parts | 2,072 | 2,985 (2,733 under 100 K rows) |
| Parts on blob (cold, `prefer_not_to_merge = 1`) | | 2,841 |
| Holder-flow reads (`terminal_holder_flows` + `terminal_holder_fanout`) | not yet a reader | 4,536 calls, **2.28 TB/day** (10-19) |

**Why the parts stay small:** a day partition only merges with itself, and after 30 days the TTL moves it to blob, where merging is off. So every day adds ~3 small parts that never merge again, and every read by mint opens all of them (at least one 8,192-row block each). The table is small; the cost is the number of pieces.

**Three corrections to §3 above:**
1. **Readers:** holder flows (`terminal/holder_flows.rs`, F1 and F2) now read this table for a token's **whole life**, on every terminal open. §3's TTL answer ("readers only need mint-birth windows") is no longer true.
2. **TTL:** do NOT apply the 90-day DELETE with the layout change. It would remove holder history users see (where a holder's tokens came from). Keep today's "never delete" until there is a product decision on holder history.
3. **Cold tier:** the move to blob must happen only after a month is merged into a few large parts (month-based move rule instead of a per-day 30-day move), or the target layout freezes small parts on blob just like today.

**Size per month (MEASURED):** 2026-08 = 33.0 GiB / 328 M rows / 1,318 parts (the transfers backfill window); 2026-10 8.3 GiB; 2026-07 2.6 GiB; 2026-09 2.2 GiB; 2026-06 1.8 GiB; the other 30 months under 5 MiB each. Hot disk free: 66 GiB of 504. So the rebuild writes August as a few large parts by slot range (big insert blocks), never as copy-then-merge.

**Layout now, X2 later:** the layout and codecs need no writer change. The X2 columns (`ingest_version`, `is_deleted`, `lane`, `writer_epoch`) do; include them only if that writer work is ready, so the table is copied once.

**How it is proven:** lab run with the real F1/F2 statements (young, 2-year-old, empty and huge tokens; rows read and result hash), then build beside with per-month row count and fingerprint equality, then `EXCHANGE TABLES`. Steps and open questions L1-L7: `solving/09-holder-reads.md` §14.4-§14.8.

## 3b. Update 2026-10-21

The full rebuild plan, after checking every ClickHouse feature against this table, is `tables/transfers-rebuild-plan.md`. It changes §3's target: bloom filter index on `mint` (the biggest lever), granularity 2048, move TTL on `ingest_time` after merge, no TTL DELETE, same version column. Parts were 3,130 on 10-21; 34 months 2023-08 to 2026-05 hold 270 K rows in about 900 parts. Prod TTL is +30 days (migration 0040's 60 days is not applied here).

## 4. The change
Stage T.

## 5. Measured after (production, dated)
Stage T.

## 6. Verdict
Stage T.

## 7. Final document update
Stage T.
