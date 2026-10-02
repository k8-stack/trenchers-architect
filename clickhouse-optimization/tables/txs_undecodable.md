# T-txs_undecodable · `pulse.txs_undecodable`

**Opened:** 2026-10-02 (card created by Stage S; Stage I listed the table without a card) · **Done:** — · **Verdict:** OPEN
**Evidence:** `tables/INVENTORY.md` row 26 (2026-10-01) and `tables/SCHEMA.md` [P8] (2026-10-02, admin kubectl, `--readonly 1`).

## 1. What it is

**Purpose.** Windowed census of transactions a venue decoder could not decode, with sample signatures and discriminators; the redrive loop claims each window and records its outcome. 14-day TTL.

**Writer.** st-indexer `WriterEvent::UndecodableWindow` → inserter (INVENTORY); the redrive loop records outcomes with `ALTER TABLE … UPDATE redriven_at, redrive_outcome` (5,747 statements/day).

**Readers.** The redrive loop (`FINAL` reads by `venue, window_start`, by `redrive_outcome`, and `redriven_at IS NULL` pages; 4,024 reads/day, 4,332 rows/call) [P7].

**First decision: REDESIGN** (#7): mutations used as a claim queue.

## 2. Current state (production)

```sql
CREATE TABLE pulse.txs_undecodable (`chain` LowCardinality(String) DEFAULT 'solana', `venue` LowCardinality(String), `window_start` DateTime64(3, 'UTC'), `program` String, `tx_count` UInt64, `first_slot` UInt64, `last_slot` UInt64, `signatures` Array(String), `sampled` UInt8, `discriminators` Array(String), `redriven_at` Nullable(DateTime64(3, 'UTC')), `redrive_outcome` LowCardinality(String) DEFAULT '')
ENGINE = ReplacingMergeTree PARTITION BY toYYYYMMDD(window_start) ORDER BY (venue, window_start)
TTL toDateTime(window_start) + toIntervalDay(14) SETTINGS index_granularity = 8192, ttl_only_drop_parts = 1
```

| measure | value |
|---|---|
| rows / bytes (2026-10-02) | 18,161 / 11.57 MiB (35 parts, all Compact, 11 partitions) [P8] |
| ALTER UPDATE / MutatePart per day | 5,747 / 146,056 (INVENTORY) |
| inactive parts | 1,163 (INVENTORY) |
| outcomes | 16,913 `still_undecodable`, 1,244 `range_replay_required`, 4 never redriven [P8] |

## 3. Best possible

_Stage S, 2026-10-02 · source of the cross-table rules (X1-X9) and every [P#]/[L#] measurement: `tables/SCHEMA.md`._

**Current.** RMT (no version), day partitions (11), ORDER BY (venue, window_start), claims as `ALTER UPDATE` of redriven_at/redrive_outcome; 18 k rows, 11.6 MiB, 35 compact parts; 5,747 ALTER UPDATE/day → 146 k MutatePart/day

**Target.** append-only facts table (weekly partitions, no mutable columns) + `txs_undecodable_claims` ledger (§G.8)

**Expected gain.** MutatePart 146 k/day → 0; B/row 667 → ~492 (lab, −26 %); partitions 11 → 3

### Schema checklist (12 questions)

| # | question | answer (with the number that decides it) |
|---|---|---|
| 1 | need | venue, window_start, tx_count, first/last_slot, signatures, sampled, discriminators read by the redrive; `redriven_at` / `redrive_outcome` move to the claims ledger. |
| 2 | types | `program` 1 value per venue → LowCardinality. |
| 3 | Nullable | `redriven_at Nullable` disappears with the ledger (absence of a claim row = not redriven). |
| 4 | codecs | arrays ZSTD(1): 667 → 492 B/row [L9]. |
| 5 | sort / PK | `(venue, window_start)`. |
| 6 | partition | `toMonday(window_start)` (X5: 14-day TTL → 3 partitions). |
| 7 | version / tombstone | facts immutable; claims are rows in a `ReplacingMergeTree(claimed_at)` ledger — never `ALTER UPDATE`. |
| 8 | TTL | 14 days on both tables. |
| 9 | indexes | none. |
| 10 | granularity | 1024 (18 k rows). |
| 11 | settings | `ttl_only_drop_parts = 1`. |
| 12 | bytes / parts | 667 → ~492 B/row; 35 compact parts → ~3-6. |

### Target DDL

```sql
CREATE TABLE pulse.txs_undecodable_v2
(
    chain           LowCardinality(String) DEFAULT 'solana' CODEC(ZSTD(1)),
    venue           LowCardinality(String) CODEC(ZSTD(1)),
    window_start    DateTime64(3, 'UTC') CODEC(Delta, ZSTD(1)),
    program         LowCardinality(String) CODEC(ZSTD(1)),
    tx_count        UInt64 CODEC(T64, ZSTD(1)),
    first_slot      UInt64 CODEC(Delta, ZSTD(1)),
    last_slot       UInt64 CODEC(Delta, ZSTD(1)),
    signatures      Array(String) CODEC(ZSTD(1)),
    sampled         UInt8 CODEC(ZSTD(1)),
    discriminators  Array(String) CODEC(ZSTD(1))
)
ENGINE = ReplacingMergeTree
PARTITION BY toMonday(window_start)
ORDER BY (venue, window_start)
TTL toDateTime(window_start) + INTERVAL 14 DAY
SETTINGS index_granularity = 1024, ttl_only_drop_parts = 1;

CREATE TABLE pulse.txs_undecodable_claims
(
    venue         LowCardinality(String),
    window_start  DateTime64(3, 'UTC'),
    claimed_by    String CODEC(ZSTD(1)),
    claimed_at    DateTime64(3, 'UTC') CODEC(ZSTD(1)),
    outcome       LowCardinality(String)            -- '', range_replay_required, still_undecodable, …
)
ENGINE = ReplacingMergeTree(claimed_at)
PARTITION BY toMonday(window_start)
ORDER BY (venue, window_start)
TTL toDateTime(window_start) + INTERVAL 14 DAY
SETTINGS ttl_only_drop_parts = 1;
```

### Bytes per row and rows per read (arithmetic)

- [P8] 18,161 rows: 16,913 `still_undecodable`, 1,244 `range_replay_required`, 4 never redriven. Each redrive outcome is today an `ALTER UPDATE` (5,747/day) rewriting every part it touches (146 k MutatePart/day for 18 k rows); as INSERTs: 5,747 one-row parts/day into the ledger (W#9 batches them).

### Dependencies and risk

- **Depends on:** writer + reader change in `undecodable redrive` (claim = INSERT into the ledger; read = latest claim per (venue, window_start) via `LIMIT 1 BY`); build-beside, no data migration needed beyond the 14-day window
- **Risk:** Low: 18 k rows; needs a code change in the redrive loop.
- **Applied by:** O#15 claim ledger (txs_undecodable)

## 4. The change
Stage T.

## 5. Measured after (production, dated)
Stage T.

## 6. Verdict
Stage T.

## 7. Final document update
Stage T.
