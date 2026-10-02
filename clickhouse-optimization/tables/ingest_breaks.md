# T-ingest_breaks · `pulse.ingest_breaks`

**Opened:** 2026-10-02 (card created by Stage S; Stage I listed the table without a card) · **Done:** — · **Verdict:** OPEN
**Evidence:** `tables/INVENTORY.md` row 27 (2026-10-01) and `tables/SCHEMA.md` [P7]/[P8] (2026-10-02, admin kubectl, `--readonly 1`).

## 1. What it is

**Purpose.** Ledger of ingest gaps and consistency breaks (slot_missing_rows, gap_queue, phantom_finalized, recount_delta, …) with a status (open / resolved / written_off), versioned by `updated_at`.

**Writers.** st-indexer `slot_ledger.rs`, `consistency_jobs.rs`, `recount.rs`, `restart_gap.rs`, gap queue (934 inserts/day).

**Readers.** 5.5 k reads/day at 98 k rows/call for ~7 result rows (INVENTORY); top families [P7]: open-break scan `status = ? AND kind IN (…) AND detected_at > ?` (1,442/day, 231.5 k rows = the whole table), `count() … kind = ? AND status = ? AND detected_at < now() - …` (1,442/day), `min(slot_from) … slot_from BETWEEN` (578/day), page by slot range (316/day). All with `FINAL`.

**First decision: REDESIGN** (#5): key `(kind, slot_from, slot_to)` while the hot read filters `detected_at`.

## 2. Current state (production)

```sql
CREATE TABLE pulse.ingest_breaks (`kind` LowCardinality(String), `slot_from` UInt64, `slot_to` UInt64, `expected` UInt64, `landed` UInt64, `detail` String DEFAULT '', `status` LowCardinality(String) DEFAULT 'open', `detected_at` DateTime DEFAULT now(), `updated_at` DateTime64(3) DEFAULT now64(3), `chain` LowCardinality(String) DEFAULT 'solana')
ENGINE = ReplacingMergeTree(updated_at) PARTITION BY tuple() ORDER BY (kind, slot_from, slot_to) SETTINGS index_granularity = 8192
```

| measure | value |
|---|---|
| rows / bytes | 240,188 / 6.55 MiB (6 parts) |
| columns (compressed / uncompressed MiB, ratio) | detail 3.11 / 23.57 (7.6x), slot_from 0.94 / 1.82, slot_to 0.94 / 1.82, expected 0.64 / 1.82, landed 0.66 / 1.82, others < 0.2 |
| keys / keys with > 1 version | 170,083 / 70,105 (each version carries a new `detected_at`) [P8] |
| largest group | `slot_missing_rows` `open` 211,300 rows, detected 09-10 → 09-30 13:35, none since [P8] |

## 3. Best possible

_Stage S, 2026-10-02 · source of the cross-table rules (X1-X9) and every [P#]/[L#] measurement: `tables/SCHEMA.md`._

**Current.** RMT(updated_at), tuple(), ORDER BY (kind, slot_from, slot_to), G 8192, no codecs/TTL; 240 k rows, 6.5 MiB; 5.5 k reads/day at 98 k rows/call (40 % of the table) for 7 rows

**Target.** same engine/key, G 1024, minmax skip index on `detected_at`, codecs, TTL 90 days on detected_at

**Expected gain.** B/row 28.6 → ~13 (lab 29.8 → 13.7, −54 %); the open-break scan (`status = ? AND kind IN AND detected_at > ?`, 1.4 k/day at 232 k rows) → recent granules only

### Schema checklist (12 questions)

| # | question | answer (with the number that decides it) |
|---|---|---|
| 1 | need | all read by `slot_ledger.rs`, `consistency_jobs.rs`, `recount.rs`, `gap_queue.rs`. |
| 2 | types | `expected`/`landed` UInt64 (max 216,776 [P8]) — T64 crops. |
| 3 | Nullable | none. |
| 4 | codecs | detail ZSTD(3) (7.6x LZ4 today), slots Delta: 29.8 → 13.7 B/row [L10]. |
| 5 | sort / PK | `(kind, slot_from, slot_to)` = the identity (versions are status changes, so `status` cannot enter the key). |
| 6 | partition | `tuple()` (6.5 MiB). |
| 7 | version | `RMT(updated_at)`; [P8] 70,105 of 170,083 keys have > 1 version and **each version has a new `detected_at`**, so a TTL on `detected_at` expires older versions first (never resurrects an older status). |
| 8 | TTL | `detected_at + INTERVAL 90 DAY` (row-level). |
| 9 | indexes | `INDEX idx_detected detected_at TYPE minmax GRANULARITY 1`: measured reason = family `12891481887955589995` (1,442/day) filters `detected_at > ?` and reads 231.5 k rows = the whole table; `detected_at` grows with `slot_from` inside each `kind`, so the minmax prunes all but the recent granules. |
| 10 | granularity | 1024 (minmax pruning resolution). |
| 11 | settings | dedup 10,000. |
| 12 | bytes / parts | 28.6 → ~13 B/row. |

### Target DDL

```sql
CREATE TABLE pulse.ingest_breaks_v2
(
    kind         LowCardinality(String) CODEC(ZSTD(1)),
    slot_from    UInt64 CODEC(Delta, ZSTD(1)),
    slot_to      UInt64 CODEC(Delta, ZSTD(1)),
    expected     UInt64 CODEC(T64, ZSTD(1)),
    landed       UInt64 CODEC(T64, ZSTD(1)),
    detail       String DEFAULT '' CODEC(ZSTD(3)),
    status       LowCardinality(String) DEFAULT 'open' CODEC(ZSTD(1)),
    detected_at  DateTime DEFAULT now() CODEC(ZSTD(1)),
    updated_at   DateTime64(3) DEFAULT now64(3) CODEC(ZSTD(1)),
    chain        LowCardinality(String) DEFAULT 'solana' CODEC(ZSTD(1)),
    INDEX idx_detected detected_at TYPE minmax GRANULARITY 1
)
ENGINE = ReplacingMergeTree(updated_at)
PARTITION BY tuple()
ORDER BY (kind, slot_from, slot_to)
TTL detected_at + INTERVAL 90 DAY
SETTINGS index_granularity = 1024, non_replicated_deduplication_window = 10000;
```

### Bytes per row and rows per read (arithmetic)

- Open-break scan: today 232 k rows/call (table) → with the minmax ≈ (kinds in the IN list) × (granules newer than the bound) × 1,024; for a 1-day bound ≈ 5 kinds × 1-2 granules ≈ 5-10 k.
- `gap_queue_breaks` FINAL (651/day, 26 k) and the slot_from BETWEEN families already prune by key.

### Dependencies and risk

- **Depends on:** none in code; TTL needs the gap-queue owner's consent for open breaks older than 90 days (211 k `slot_missing_rows` rows are `open` since 09-10 and never closed [P8])
- **Risk:** Low: small table, build-beside + `INSERT SELECT` + `EXCHANGE TABLES` (pulse is Atomic), old table kept 7 days as the rollback.
- **Applied by:** T (small) after W#9

### UNKNOWN (and the experiment that settles it)

- The 211,300 `slot_missing_rows` breaks still `open` from 09-10..09-30 [P8]: are they live work or abandoned? (owner: gap queue / J3). Decides whether the 90-day TTL is safe.

## 4. The change
Stage T.

## 5. Measured after (production, dated)
Stage T.

## 6. Verdict
Stage T.

## 7. Final document update
Stage T.
