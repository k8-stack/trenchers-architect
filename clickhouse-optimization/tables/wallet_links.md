# T-wallet_links · `pulse.wallet_links`

**Opened:** 2026-10-01 · **Done:** — · **Verdict:** OPEN (Stage I inventoried; schema review in Stage S, change in Stage T)
**Evidence:** `tables/INVENTORY.md` (method, exact SQL, window). Numbers below are from those queries, run 2026-10-01 09:54-10:12 UTC as `ops_mcp_ro`.

## 1. What it is

**Purpose.** Wallet → funder links (who funded a wallet) for insider/bundler graphs.

**Writer.** st-indexer writer, `WriterEvent::WalletLink` → inserter persistence/clickhouse.rs:19136 (5 s). Cadence measured: 5,942 INSERT/day, 5,943 new parts/day.

**Readers (code, `solana-terminal` origin/main `d159c9f12`, outside `#[cfg(test)]` modules; max 5 files):**
  - `st-indexer/src/insider_graph.rs`:903
  - `st-indexer/src/insider_reconciler.rs`:153
  - `st-indexer/src/terminal/traders.rs`:1456

**Readers (production).** 14,001 SELECT/day touch it (first table in 14,001), 4 normalized families, 189,082 rows read per call for 13.57 result rows.

**First decision: REDESIGN.** #10/#4: 14 k reads/day at 189 k rows/call (180 GB/day); `wallet` 53 % of column bytes at 1.00x; 236x merge amplification

## 2. Current state (production, 2026-10-01)

DDL (`system.tables.create_table_query` on prod, 2026-10-01 ~09:55 UTC):

```sql
CREATE TABLE pulse.wallet_links
(
    `wallet` String,
    `funder` String,
    `source` LowCardinality(String),
    `first_seen` DateTime64(3, 'UTC'),
    `venue` LowCardinality(String) DEFAULT 'pump.fun',
    `funded_lamports` Nullable(UInt64),
    `funded_at` Nullable(DateTime('UTC'))
)
ENGINE = ReplacingMergeTree(first_seen)
ORDER BY wallet
SETTINGS index_granularity = 8192
```

Storage:

| measure | value |
|---|---|
| rows | 3,484,181 |
| bytes on disk | 281.6 MiB |
| compression (uncompressed / compressed, data) | 1.22x |
| active / inactive parts | 7 / 36 |
| partitions | 1 (max 7 active parts in one partition) |
| growth (ops.ch_storage_snapshot 09-24 09:00 → 10-01 09:00, per day) | 34,559 rows, 3.4 MiB |

Writes (trailing 24 h to 2026-10-01 ~09:55 UTC):

| measure | value |
|---|---|
| INSERT statements (query_log, target = this table) | 5,942 |
| NewPart (part_log) / rows / MB | 5,943 / 75,129 / 11.6 MB |
| MergeParts bytes written | 2,743.1 MB |
| merge write amplification (merged / inserted bytes) | 236.5x |
| MutatePart (part_log) | 0 |
| ALTER / DELETE / DROP statements | 0 |

Reads (SELECT, trailing 24 h; attributed when this table is `tables[1]`; "any" counts every SELECT that touches it):

| measure | value |
|---|---|
| calls (first table) / calls (any position) | 14,001 / 14,001 |
| killed (Code 159) | 7 |
| bytes read | 180.5 GB |
| rows read per call (mean) | 189,082 |
| result rows per call (mean) | 13.57 |
| p95 duration | 69 ms |
| distinct normalized query families | 4 |

p50/p99, per-family rows, and `EXPLAIN indexes = 1` for the dominant shape: **Stage Q** (`queries/CATALOGUE.md`); not run in Stage I.

Columns:

| column | type | codec | compressed | uncompressed | ratio | % of table |
|---|---|---|---|---|---|---|
| `wallet` | `String` | none (LZ4 default) | 146.7 MiB | 146.1 MiB | 1.00x | 53.3 % |
| `funder` | `String` | none (LZ4 default) | 104.9 MiB | 146.1 MiB | 1.39x | 38.1 % |
| `source` | `LowCardinality(String)` | none (LZ4 default) | 0.0 MiB | 3.3 MiB | 210.83x | 0.0 % |
| `first_seen` | `DateTime64(3, 'UTC')` | none (LZ4 default) | 19.7 MiB | 26.0 MiB | 1.32x | 7.2 % |
| `venue` | `LowCardinality(String)` | none (LZ4 default) | 0.0 MiB | 3.3 MiB | 211.03x | 0.0 % |
| `funded_lamports` | `Nullable(UInt64)` | none (LZ4 default) | 2.0 MiB | 7.2 MiB | 3.57x | 0.7 % |
| `funded_at` | `Nullable(DateTime('UTC'))` | none (LZ4 default) | 1.7 MiB | 4.0 MiB | 2.30x | 0.6 % |
| **total (columns)** | | | **275.0 MiB** | **335.9 MiB** | **1.22x** | 100 % |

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
