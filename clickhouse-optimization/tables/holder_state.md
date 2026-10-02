# T-holder_state · `pulse.holder_state`

**Opened:** 2026-10-01 · **Done:** — · **Verdict:** OPEN (Stage I inventoried; schema review in Stage S, change in Stage T)
**Evidence:** `tables/INVENTORY.md` (method, exact SQL, window). Numbers below are from those queries, run 2026-10-01 09:54-10:12 UTC as `ops_mcp_ro`.

## 1. What it is

**Purpose.** Latest token balance per (mint, owner) as a versioned ReplacingMergeTree; the holders tab / holder counts / completeness signal.

**Writer.** st-indexer writer, `WriterEvent::HolderState` → inserter persistence/clickhouse.rs:19082 (5 s). Cadence measured: 17,429 INSERT/day, 17,430 new parts/day.

**Readers (code, `solana-terminal` origin/main `d159c9f12`, outside `#[cfg(test)]` modules; max 5 files):**
  - `st-indexer/src/holder_state_reader.rs`:857,873
  - `st-indexer/src/holder_hydrate.rs`:589
  - `st-indexer/src/persistence/schema_fingerprint.rs`:11

**Readers (production).** 5,711 SELECT/day touch it (first table in 5,710), 41 normalized families, 2,199,930 rows read per call for 45.46 result rows.

**First decision: REDESIGN.** #8/#7/#4: no TTL, +8.3 M rows/day (+459 MiB/day), 2.2 M rows/call for 45 result rows; `owner` 77 % of column bytes at 1.00x

## 2. Current state (production, 2026-10-01)

DDL (`system.tables.create_table_query` on prod, 2026-10-01 ~09:55 UTC):

```sql
CREATE TABLE pulse.holder_state
(
    `mint` String,
    `owner` String,
    `balance_raw` UInt64,
    `slot` UInt64,
    `boot_epoch` UInt32,
    `ver` UInt64,
    `source` LowCardinality(String),
    `writer_epoch` UInt64 DEFAULT 0,
    `ingest_time` DateTime64(3, 'UTC') MATERIALIZED now64(3)
)
ENGINE = ReplacingMergeTree(ver)
ORDER BY (mint, owner)
SETTINGS index_granularity = 8192, non_replicated_deduplication_window = 1000
```

Storage:

| measure | value |
|---|---|
| rows | 169,107,332 |
| bytes on disk | 9,349.5 MiB |
| compression (uncompressed / compressed, data) | 2.19x |
| active / inactive parts | 20 / 125 |
| partitions | 1 (max 19 active parts in one partition) |
| growth (ops.ch_storage_snapshot 09-24 09:00 → 10-01 09:00, per day) | 8,331,658 rows, 458.6 MiB |

Writes (trailing 24 h to 2026-10-01 ~09:55 UTC):

| measure | value |
|---|---|
| INSERT statements (query_log, target = this table) | 17,429 |
| NewPart (part_log) / rows / MB | 17,430 / 33,979,131 / 1,948.1 MB |
| MergeParts bytes written | 9,999.7 MB |
| merge write amplification (merged / inserted bytes) | 5.1x |
| MutatePart (part_log) | 0 |
| ALTER / DELETE / DROP statements | 0 |

Reads (SELECT, trailing 24 h; attributed when this table is `tables[1]`; "any" counts every SELECT that touches it):

| measure | value |
|---|---|
| calls (first table) / calls (any position) | 5,710 / 5,711 |
| killed (Code 159) | 1 |
| bytes read | 1,004.4 GB |
| rows read per call (mean) | 2,199,930 |
| result rows per call (mean) | 45.46 |
| p95 duration | 873 ms |
| distinct normalized query families | 41 |

p50/p99, per-family rows, and `EXPLAIN indexes = 1` for the dominant shape: **Stage Q** (`queries/CATALOGUE.md`); not run in Stage I.

Columns:

| column | type | codec | compressed | uncompressed | ratio | % of table |
|---|---|---|---|---|---|---|
| `mint` | `String` | none (LZ4 default) | 76.9 MiB | 7,233.3 MiB | 94.09x | 0.8 % |
| `owner` | `String` | none (LZ4 default) | 7,236.7 MiB | 7,247.8 MiB | 1.00x | 77.4 % |
| `balance_raw` | `UInt64` | none (LZ4 default) | 617.6 MiB | 1,290.1 MiB | 2.09x | 6.6 % |
| `slot` | `UInt64` | none (LZ4 default) | 382.2 MiB | 1,290.1 MiB | 3.38x | 4.1 % |
| `boot_epoch` | `UInt32` | none (LZ4 default) | 52.6 MiB | 645.1 MiB | 12.27x | 0.6 % |
| `ver` | `UInt64` | none (LZ4 default) | 671.4 MiB | 1,290.1 MiB | 1.92x | 7.2 % |
| `source` | `LowCardinality(String)` | none (LZ4 default) | 23.6 MiB | 161.6 MiB | 6.84x | 0.3 % |
| `writer_epoch` | `UInt64` | none (LZ4 default) | 0.0 MiB | 0.2 MiB | 131.81x | 0.0 % |
| `ingest_time` | `DateTime64(3, 'UTC')` | none (LZ4 default) | 286.5 MiB | 1,290.1 MiB | 4.50x | 3.1 % |
| **total (columns)** | | | **9,347.6 MiB** | **20,448.5 MiB** | **2.19x** | 100 % |

Source: `system.columns` (compressed/uncompressed over active parts); % = share of the summed column bytes (marks, primary index and skip indexes are outside this sum).

## 3. Best possible

_Stage S, 2026-10-02 · source of the cross-table rules (X1-X9) and every [P#]/[L#] measurement: `tables/SCHEMA.md`._

**Current.** RMT(ver), tuple(), ORDER BY (mint, owner), G 8192, no codecs, no TTL; 169 M rows, 9.1 GiB = 58.0 B/row, +8.3 M rows/day; 5.7 k reads/day at 2.2 M rows/call

**Target.** RMT(ver, is_deleted) with `is_deleted MATERIALIZED balance_raw = 0`, G 2048, X4 codecs, weekly `OPTIMIZE FINAL CLEANUP` (no zero-balance TTL)

**Expected gain.** B/row 58.0 → ~42 (lab 58.3 → 41.8, −28 %); rows 169 M → ~83 M after collapse + cleanup (sample: 11 % duplicate versions, 44.9 % of keys latest-zero) → 9.1 → ~3.3 GiB; epoch groups 1.76 M → ~0.86 M rows; (mint, owner) point lists 1.3 M → ~0.33 M

### Schema checklist (12 questions)

| # | question | answer (with the number that decides it) |
|---|---|---|
| 1 | need | mint, owner, balance_raw, slot, boot_epoch, ver read by `holder_state_reader.rs`/`holder_hydrate.rs`; `source` (bootstrap/stream [L4]) audit; `writer_epoch` (0 bytes, 131x) epoch fence; `ingest_time` MATERIALIZED, no reader → keep (0.55 B/row after codec). |
| 2 | types | `boot_epoch` UInt32 (max 86 [L4]) — T64 crops to 0.05 B/row, narrowing to UInt8 would need the writer struct: no. `ver` UInt64 (range 3.7 M … 1.56e11, not a slot) keep. `balance_raw` UInt64 (SPL u64). |
| 3 | Nullable | none. |
| 4 | codecs | [L4] 8.42 M rows: owner 44.7 → 18.2 B/row with ZSTD (sorted owners within a mint share prefixes), ver/slot T64, balance T64. 58.3 → 41.8 B/row. |
| 5 | sort / PK | `(mint, owner)` (readers: `mint IN (…)` groups; `(mint, owner) IN (…)` point lists). |
| 6 | partition | `tuple()` (ft-1 T4: hash partitioning = 32 parts per flush; rejected). |
| 7 | version / tombstone | `RMT(ver, is_deleted)`, `is_deleted UInt8 MATERIALIZED balance_raw = 0`: a zero balance is a tombstone; `OPTIMIZE … FINAL CLEANUP` removes the key entirely. Verified on 24.8.14.39 [L4]: 7,488,365 merged keys → 4,124,932 after CLEANUP. |
| 8 | TTL | **No `TTL … DELETE WHERE balance_raw = 0` (overturns §G.6).** A TTL delete removes the zero row inside one part while an older non-zero version of the same (mint, owner) can sit in another unmerged part; readers using `argMax(…, ver)` would then resurrect a sold-out holder. Only a merge that sees all versions may drop the key: that is exactly CLEANUP after FINAL. |
| 9 | indexes | none. |
| 10 | granularity | 2048 (point lists of 14-16 (mint, owner) pairs read 1.25-1.42 M rows today [P7]: ~160 granules × 8,192 → ×2,048 ≈ 330 k). |
| 11 | settings | dedup 10,000 (1,000 today); `allow_experimental_replacing_merge_with_cleanup = 1`; weekly CLEANUP off-peak (8.7 GiB today → ~3.3 GiB after the first run). |
| 12 | bytes / parts | 58.0 → ~42 B/row; 20 parts. |

### Target DDL

```sql
CREATE TABLE pulse.holder_state_v2
(
    mint          String  CODEC(ZSTD(1)),
    owner         String  CODEC(ZSTD(1)),
    balance_raw   UInt64  CODEC(T64, ZSTD(1)),
    slot          UInt64  CODEC(T64, ZSTD(1)),
    boot_epoch    UInt32  CODEC(T64, ZSTD(1)),
    ver           UInt64  CODEC(T64, ZSTD(1)),
    source        LowCardinality(String) CODEC(ZSTD(1)),
    writer_epoch  UInt64  DEFAULT 0 CODEC(ZSTD(1)),
    ingest_time   DateTime64(3, 'UTC') MATERIALIZED now64(3) CODEC(ZSTD(1)),
    is_deleted    UInt8   MATERIALIZED balance_raw = 0 CODEC(ZSTD(1))
)
ENGINE = ReplacingMergeTree(ver, is_deleted)
PARTITION BY tuple()
ORDER BY (mint, owner)
SETTINGS index_granularity = 2048, non_replicated_deduplication_window = 10000,
         allow_experimental_replacing_merge_with_cleanup = 1;
-- weekly, off-peak: OPTIMIZE TABLE pulse.holder_state FINAL CLEANUP;
```

### Bytes per row and rows per read (arithmetic)

- Rows: 169.1 M × (7.49 M keys / 8.42 M rows = 0.889) × (1 − 0.449 zero-latest) ≈ 82.9 M rows × 42 B ≈ 3.2 GiB (today 9.1 GiB).
- `holder_epoch_groups` (2.9 k/day): reads every owner row of 21-32 mints: 1.76 M × 0.889 × 0.551 ≈ 0.86 M (matches the catalogue estimate 0.88 M).
- Point lists (`(mint, owner) IN (14-16 pairs)`, ~700/day): 1.3 M → ≤ 160 granules × 2,048 ≈ 0.33 M.

### Dependencies and risk

- **Depends on:** writer: none (`is_deleted` is MATERIALIZED); readers: none (they already use `argMax(…, ver)` and count `balance > 0`; a cleaned key reads as absent = zero); ops: weekly CLEANUP job (`allow_experimental_replacing_merge_with_cleanup = 1`, 24.8); build-beside + EXCHANGE
- **Risk:** Medium: `CLEANUP` is experimental in 24.8; run on a copy first; rollback = EXCHANGE back.
- **Applied by:** T#19 holder_state

### UNKNOWN (and the experiment that settles it)

- CLEANUP duration and peak memory on the 9 GiB table (first run) on 24.8: run once on the ft-1 copy of holder_state; the feature is "experimental" in 24.8 — verify `FINAL` results are identical before/after on 1,000 sampled mints.

## 4. The change
Stage T.

## 5. Measured after (production, dated)
Stage T.

## 6. Verdict
Stage T.

## 7. Final document update
Stage T.
