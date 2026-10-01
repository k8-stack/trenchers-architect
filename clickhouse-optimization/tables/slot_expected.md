# T-slot_expected · `pulse.slot_expected`

**Opened:** 2026-10-01 · **Done:** — · **Verdict:** OPEN (Stage I inventoried; schema review in Stage S, change in Stage T)
**Evidence:** `tables/INVENTORY.md` (method, exact SQL, window). Numbers below are from those queries, run 2026-10-01 09:54-10:12 UTC as `ops_mcp_ro`.

## 1. What it is

**Purpose.** Per-slot expected vs committed row counts from the writer (the slot ledger's input for J3/J7 consistency jobs); 90-day TTL.

**Writer.** st-indexer writer, `WriterEvent::SlotExpected` → inserter persistence/clickhouse.rs:19616 (5 s). Cadence measured: 17,153 INSERT/day, 17,154 new parts/day.

**Readers (code, `solana-terminal` origin/main `d159c9f12`, outside `#[cfg(test)]` modules; max 5 files):**
  - `st-indexer/src/slot_ledger.rs`:2533,2594,2628,2629

**Readers (production).** 875 SELECT/day touch it (first table in 874), 5 normalized families, 71,093 rows read per call for 1699.9 result rows.

**First decision: REDESIGN.** #6/#11: day partition on `flushed_at` + 17 k inserts/day → 14.6 GB/day merged for 21 MB inserted (693x)

## 2. Current state (production, 2026-10-01)

DDL (`system.tables.create_table_query` on prod, 2026-10-01 ~09:55 UTC):

```sql
CREATE TABLE pulse.slot_expected
(
    `slot` UInt64,
    `writer_epoch` UInt64,
    `expected_txs` UInt32,
    `expected_rows` UInt32,
    `committed_rows` UInt32,
    `chain` LowCardinality(String) DEFAULT 'solana',
    `flushed_at` DateTime DEFAULT now()
)
ENGINE = ReplacingMergeTree(flushed_at)
PARTITION BY toYYYYMMDD(flushed_at)
ORDER BY (slot, writer_epoch)
TTL flushed_at + toIntervalDay(90)
SETTINGS ttl_only_drop_parts = 1, index_granularity = 8192
```

Storage:

| measure | value |
|---|---|
| rows | 6,608,375 |
| bytes on disk | 82.7 MiB |
| compression (uncompressed / compressed, data) | 2.52x |
| active / inactive parts | 54 / 190 |
| partitions | 23 (max 6 active parts in one partition) |
| growth (ops.ch_storage_snapshot 09-24 09:00 → 10-01 09:00, per day) | 321,716 rows, 4.0 MiB |

Writes (trailing 24 h to 2026-10-01 ~09:55 UTC):

| measure | value |
|---|---|
| INSERT statements (query_log, target = this table) | 17,153 |
| NewPart (part_log) / rows / MB | 17,154 / 320,259 / 21.0 MB |
| MergeParts bytes written | 14,555.0 MB |
| merge write amplification (merged / inserted bytes) | 693.1x |
| MutatePart (part_log) | 0 |
| ALTER / DELETE / DROP statements | 0 |

Reads (SELECT, trailing 24 h; attributed when this table is `tables[1]`; "any" counts every SELECT that touches it):

| measure | value |
|---|---|
| calls (first table) / calls (any position) | 874 / 875 |
| killed (Code 159) | 0 |
| bytes read | 0.9 GB |
| rows read per call (mean) | 71,093 |
| result rows per call (mean) | 1699.9 |
| p95 duration | 9 ms |
| distinct normalized query families | 5 |

p50/p99, per-family rows, and `EXPLAIN indexes = 1` for the dominant shape: **Stage Q** (`queries/CATALOGUE.md`); not run in Stage I.

Columns:

| column | type | codec | compressed | uncompressed | ratio | % of table |
|---|---|---|---|---|---|---|
| `slot` | `UInt64` | none (LZ4 default) | 11.1 MiB | 22.2 MiB | 2.00x | 30.5 % |
| `writer_epoch` | `UInt64` | none (LZ4 default) | 0.1 MiB | 22.2 MiB | 219.27x | 0.3 % |
| `expected_txs` | `UInt32` | none (LZ4 default) | 8.1 MiB | 11.1 MiB | 1.36x | 22.4 % |
| `expected_rows` | `UInt32` | none (LZ4 default) | 8.1 MiB | 11.1 MiB | 1.37x | 22.3 % |
| `committed_rows` | `UInt32` | none (LZ4 default) | 8.1 MiB | 11.1 MiB | 1.37x | 22.3 % |
| `chain` | `LowCardinality(String)` | none (LZ4 default) | 0.0 MiB | 2.8 MiB | 205.98x | 0.0 % |
| `flushed_at` | `DateTime` | none (LZ4 default) | 0.8 MiB | 11.1 MiB | 14.30x | 2.1 % |
| **total (columns)** | | | **36.3 MiB** | **91.4 MiB** | **2.52x** | 100 % |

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
