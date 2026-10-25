# pulse.transfers rebuild plan (issue 9 phase 1)

_2026-10-21; BUILT 2026-10-25 (branch `feat/transfers-month-layout`, tool `scripts/transfers-month-rebuild.sh`, runbook `docs/runbooks/transfers-month-rebuild.md`). As built, the table differs from §3 in: no force-merge settings (bloom index makes extra parts cheap), `ingest_time` stays MATERIALIZED and is copied with `insert_allow_materialized_columns = 1`, a `minmax` index on `block_time`, chunks of about 4 M rows by mint range for every month above that. Nothing applied to production yet. Production reads were `--readonly 1` on system tables and `system.query_log`._

Sources:
- `solving/evidence/09-holders/47-ch-features-prod.txt` (production facts)
- `48-cohort-rederive-live.txt` (the live sweep)
- `49-transfers-code-map.md` (every reader and writer at 98d9c5dac)
- `50-ch-features-storage.md` and `51-ch-features-query.md` (the full ClickHouse feature catalogue, with a version, a verdict and a doc URL for every feature)

## 1. The problem in one table (MEASURED 10-20 / 10-21)

| Fact | Value |
|---|---|
| ClickHouse | 24.8.14.39 LTS, one node, Atomic database `pulse` |
| Table | 497 M rows, 48.4 GiB, **3,130 parts** (2,985 the day before), 912 day partitions |
| Parts under 100 K rows | 2,877 |
| Parts on cold blob | 3,124. Cold has `prefer_not_to_merge = 1`, so they never merge |
| 2023-08 to 2026-05 (34 months) | about 270 K rows (0.06 % of the table) in about 900 parts, one per day |
| 2026-08 (the backfill month) | 328 M rows, 33 GiB, 1,342 parts |
| One lookup by mint | picks **one granule in every part** (SelectedMarks ≈ SelectedParts, 1,400-2,000) to return 1-6 rows |
| Rows read per lookup | 9.5 M, even for a token with no transfers |
| Readers, 10-21 to 14:40Z | `cohort_rederive` **25.1 TiB**, holder flows + fanout 0.59 TiB; all readers 25.7 TiB, about half of everything ClickHouse read (48.6 TiB) |
| Readers, 10-19 (no sweep) | 2.09 TiB, almost all holder flows |
| New parts per day | 17,356, average 224 rows. Old-day writes add about 8 small parts per day to each of about 13 August/September days. They merge on hot, then freeze on cold |
| Columns without a codec | LZ4 (the server default) |
| `signature` | 29 of 48 GiB. Base58 text is already at its information floor (ratio 1.4) |

**Why (MEASURED + docs):** ClickHouse finds `mint = X` by a binary search inside each part. If X sorts between a part's first and last mint, one granule must be read even when X is not there. So the cost is parts × granule size. Day partitions never merge with each other, and cold parts never merge at all, so the part count only grows.

## 2. What the full feature review decided

Every ClickHouse feature was checked against this table, these queries and version 24.8 (catalogue files 50 and 51). The ones that matter:

### USE (available on 24.8)

| Feature | What it fixes here |
|---|---|
| **Month partitions** `toYYYYMM(block_time)` | 912 partitions become 35. Copies of the same row on two sides of UTC midnight now share a partition, so ReplacingMergeTree can finally collapse them |
| **Bloom filter skip index on `mint`** (GRANULARITY 1) | **The biggest single lever.** A part that does not contain the mint is rejected from a tiny index file, so its granule is never read. The false positive rate is about 2.5 % |
| **`PRIMARY KEY (mint, slot)`**, ORDER BY unchanged | Same sort and same dedup key. Signatures leave the in-memory key |
| **`index_granularity` 2048** (lab compares 1024 / 2048 / 4096) | A small token reads 2,048 rows instead of 8,192 per touched part |
| **Explicit codecs**: ZSTD on owners, signature and mint; Delta on slot and time; T64 on amount | 32 % fewer bytes per row in an earlier lab (104 to 71 B/row, `tables/transfers.md` §3) |
| **Cold move only after merge**: move TTL keyed on `ingest_time`, plus `min_age_to_force_merge_seconds` with `min_age_to_force_merge_on_partition_only` | A month merges on hot first. Late writes to an old month wait on hot together and move as one part, not one part per flush |
| **Copy old months as disjoint mint ranges** (`INSERT ... SELECT ... WHERE month AND mint range`) | Each August part covers its own mint range, so the primary key alone skips every August part but one |
| **`EXCHANGE TABLES`** (Atomic database) | Instant, atomic swap. Readers and writers keep the same name |
| **ProfileEvents in `query_log`** (SelectedParts, SelectedMarks) and `EXPLAIN indexes = 1` | Proof before and after, per query shape |

### MAYBE (the lab decides)

| Feature | Why only maybe |
|---|---|
| Bloom filter index on `from_owner` / `to_owner` | Owners are not in sort order, so pruning is weak. On 24.8 it is unclear whether one index serves the OR in holder flows. Check with `EXPLAIN indexes = 1` |
| `minmax` index on `block_time` | Helps the per-day writer checks after days merge into months |
| New storage policy with the cached cold disk (`blob_cached`) | This table uses the uncached `blob` disk. Measured Azure bytes per lookup are about 0.1 MB, so there may be nothing to gain |
| Query result cache for holder flows | The app already caches for 20 s |
| `ORDER BY ... LIMIT` read-in-order for `cohort_rederive` | Small gain |
| Leg table (one row per (mint, owner, side, kind, counterparty, signature, event_index), ReplacingMergeTree, fed by an MV) | Only if huge tokens are still slow after the rebuild (Step B) |

### NO (and why)

| Feature | Reason |
|---|---|
| Summing / Aggregating MV for flows | Writers re-insert the same rows, so an MV would double count. Insert dedup only drops identical retried blocks |
| FixedString / binary signature and owners | No disk gain (base58 is at its floor). It breaks WAL replay (`st-chlog/src/rowbinary.rs:292`), RowBinary writers, base58 IN-lists and the `mint >= 'A'` sample check |
| Owner projection on 24.8 | Copies most of the 48 GiB, and ReplacingMergeTree needs `deduplicate_merge_projection_mode = rebuild`. The light `_part_offset` version needs 25.11+ |
| TTL DELETE (90 days) | Holder flows read a token's whole life. History is never deleted |
| Lightweight DELETE / UPDATE, `is_deleted`, statistics, text index, vector index, parallel replicas, Buffer, KeeperMap, zero-copy | Experimental or missing on 24.8, single node, or not useful for these queries |
| Bigger mark cache | Misses are 1.3 % (3.3 M misses / 255 M hits), so it is not the bottleneck |

### Needs an upgrade (separate program, later)

24.8 is out of upstream support. The LTS releases since are 25.3, 25.8, 26.3 and 26.8 (catalogue 51 §6). The wins ranked for these queries:

| Win | Version |
|---|---|
| Query condition cache (repeat lookups skip granules with no match) | 25.3+ |
| Skip indexes evaluated across an OR | 25.12+ |
| `_part_offset` projections as owner indexes, without copying the table | 25.11+, so target 26.3 or 26.8 |
| SQL workload scheduling (background lookups cannot slow interactive ones) | 25.4 to 25.6 |
| Primary key cache and mark cache prewarm | 24.11 / 24.12 |

Traps:
- 26.2 turns `async_insert` and insert dedup on by default.
- 25.8 and later write parts that 24.8 cannot read, so there is no rollback.
- 25.8 has a new Azure client, and 25.10 has a new metadata key format.

The rebuild below needs none of this.

## 3. Target table

```sql
CREATE TABLE pulse.transfers_v2
(
    block_time   DateTime64(3, 'UTC') CODEC(Delta, ZSTD(1)),
    slot         UInt64  CODEC(Delta, ZSTD(1)),
    signature    String  CODEC(ZSTD(1)),
    event_index  Int32   CODEC(ZSTD(1)),
    mint         String  CODEC(ZSTD(1)),
    from_owner   String  CODEC(ZSTD(3)),
    to_owner     String  CODEC(ZSTD(3)),
    amount_raw   UInt64  CODEC(T64, ZSTD(1)),
    kind         LowCardinality(String),
    ingest_time  DateTime64(3, 'UTC') DEFAULT now64(3) CODEC(Delta, ZSTD(1)),  -- MATERIALIZED again before the swap (step 6)
    venue        LowCardinality(String) DEFAULT 'pump.fun',
    source       LowCardinality(String) DEFAULT '',
    INDEX mint_bf mint TYPE bloom_filter(0.025) GRANULARITY 1
)
ENGINE = ReplacingMergeTree(block_time)          -- same version column as today, so results match
PARTITION BY toYYYYMM(block_time)
ORDER BY (mint, slot, signature, event_index)    -- same dedup key
PRIMARY KEY (mint, slot)
TTL toDateTime(ingest_time) + INTERVAL 45 DAY TO VOLUME 'cold'
SETTINGS index_granularity = 2048, storage_policy = 'hot_cold',
         ttl_only_drop_parts = 1, non_replicated_deduplication_window = 1000,
         min_age_to_force_merge_seconds = 604800, min_age_to_force_merge_on_partition_only = 1;
```

Choices that keep results identical:
- Same columns, names, types, defaults, version column and sort key.
- Same `ReplacingMergeTree(block_time)`.
- No reader query changes.
- History is kept forever.

Two INFERRED points the lab must prove:
- **Move TTL timing.** A part should move only when its newest row passes the TTL, so a merged month stays hot until 45 days after its last write.
- **`ingest_time` DEFAULT to MATERIALIZED.** This should be a metadata-only change. It is needed because the copy must keep each row's original `ingest_time`, and ClickHouse refuses inserts into a MATERIALIZED column.

## 4. Expected effect (ESTIMATE, the lab measures it)

| Reader | Today rows per call | After | Today per day | After per day |
|---|---:|---:|---:|---:|
| `cohort_rederive` (99 K lookups so far, 91 % empty) | 9.5 M | about 2-10 K | 20-25 TiB while the sweep runs | under 0.05 TiB |
| `terminal_holder_flows` + `fanout` | 9.65 M | the token's own rows rounded to 2,048, plus about 2 false-positive granules | 0.6-2.3 TiB | about 0.01-0.05 TiB |
| `cohort_backfill`, `persist_probe` | 0.6-0.7 M | about 10-50 K | 47 GiB | about 2 GiB |
| `consistency_jobs` J9 per-day check (`toYYYYMMDD = day AND mint >= 'A' AND mint < 'AM'`) | 0.07 M | **goes up**: a merged month part holds every day, so it reads that mint slice for the whole month (0.1-0.5 M) | 12.6 GiB | 30-100 GiB. A `minmax` index on `block_time` brings it back (lab) |
| Disk | 48.4 GiB | about 33 GiB (−32 % codecs) | | |
| Parts | 3,130 | about 80 (34 tiny months × 1, August about 16, the rest a few each) | | |

## 5. Code that must change before the swap (one PR to dev)

From the code map (`49-transfers-code-map.md` §4). These assume day partitions:

| # | Site | Change |
|---|---|---|
| C1 | Old-lane parts guard `persistence/clickhouse.rs:1835` (`system.parts ... partition = 'YYYYMMDD'`) | Use the month id. Otherwise the guard silently counts 0 and never sheds |
| C2 | J9 `history_integrity.rs:157`, `:542` (parses partition ids as days) | Accept `YYYYMM` ids and list days from `block_time` |
| C3 | Tests pinning `PARTITION BY` / TTL text (`clickhouse.rs:35941-36000`) and a new migration file holding the v2 DDL for fresh environments (staging) | Update |
| C4 | Scripts and ops: `scripts/data-integrity-dedup-repair.sh` (MOVE/OPTIMIZE PARTITION by day id), `scripts/transfers-backfill-arm.sh` (`partition >= '20260825'`), the rollup regex `pulse\.(trades\|transfers)\.\d{8}` (`k8s/frankfurt/data/clickhouse-workload-rollup.yaml:505`) | Accept month ids |
| C5 | `old_row_exists_sql` `clickhouse.rs:2999` (no mint, no time filter) | Add `mint` and a block_time window (independent fix) |

Unaffected:
- **Queries that filter `toYYYYMMDD(block_time) = day`** (pre-existence probe, WAL replay). This is a row filter, not a partition name, and the `(mint, slot)` key still narrows them.
- **The shed ledger.** It is our own day column.
- **Live exact `block_time`.** Still correct.

## 6. How the rebuild runs (Anand's go; ClickHouse writes, admin user)

1. **Create** `pulse.transfers_v2` (§3). Hot free space is now 60.6 GB of 540 GB.
2. **Copy the closed months, oldest first:**
   - Use `INSERT INTO transfers_v2 (all 12 columns incl. ingest_time) SELECT ... FROM transfers WHERE toYYYYMM(block_time) = M AND ingest_time < T1`.
   - Copy August in about 16 disjoint mint ranges. Insert settings: `max_insert_threads = 1`, `min_insert_block_size_rows = 0`, `min_insert_block_size_bytes` about 1 GiB, a memory limit fitted to that.
   - After each big month, `ALTER TABLE transfers_v2 MOVE PARTITION M TO VOLUME 'cold'`, so peak hot use stays near one month (about 23 GiB for August).
3. **Copy September and October** the same way. They stay hot and merge.
4. **Check each month** on both tables, deduplicated so today's physical duplicates do not count:
   - row count of distinct keys (`uniqExact(mint, slot, signature, event_index)`);
   - an XOR fingerprint over distinct (key, from_owner, to_owner, amount_raw, kind).
   - Then run the real holder-flow, fanout and rederive statements for about 200 tokens (young, 2 years old, empty, huge) on both tables and compare result hashes.
5. **Delta:** copy `ingest_time >= T1 AND < T2` from the old table.
6. **Swap:**
   - `ALTER TABLE transfers_v2 MODIFY COLUMN ingest_time ... MATERIALIZED now64(3)`.
   - `EXCHANGE TABLES pulse.transfers AND pulse.transfers_v2`.
   - Copy the last rows from the old table (now named v2) with `ingest_time >= T2`.
   - These are exact row sets with no overlap, because `ingest_time` is stamped at insert on one server.
7. **Keep the old table 14 days** as rollback (an `EXCHANGE` back plus the same delta trick), then drop it.

The copy reads the whole old table once. That is a planned write job run by Anand, not one of our read-only checks.

**Order constraint:** prakhar's transfers backfill job (`TRANSFERS_BACKFILL_FROM 2026-08-25` to `09-27`) still writes old August/September days until about 10-30. The `ingest_time` delta covers its writes exactly, so the rebuild does not have to wait for it. Waiting still makes the delta smaller.

## 7. Before the rebuild: the live sweep (issue 5's lane, flagged, not ours to change)

> **2026-10-25 re-check (MEASURED, `solving/evidence/09-holders/52-recheck-1025.txt`):** issue 5 fixed it. On 10-23 the sweep ran 267,533 lookups at 1.47 M rows each (was 9.5 M); 10-24 only 861 calls; none on 10-25. Meanwhile parts grew 3,130 -> **3,676** (917 partitions, 510 M rows, 49.7 GiB), holder flows now read **10.3-10.6 M rows per call** (0.9-1.2 TiB/day), and `cohort_backfill` jumped from 0.3 M to **11.6 M rows per call** on 10-25 (188 GiB by mid-day; cause UNKNOWN, issue 5's lane). Hot disk free is now **170 GiB** of 504, so the rebuild fits with room.

`cohort_rederive` is a one-time sweep, not a loop:
- One lookup per token per creation day, now at 2026-08-03 (MEASURED).
- Its lookup (`cohort_rederive.rs:1115`) knows the exact slot range but bounds time only from below (`block_time >= day - 1 day`). So it opens every day partition from that date to now, about 1,440 parts.
- **An upper time bound from the same slot range** (day + 2, as `cohort_backfill` already does) cuts it to about 3 parts per lookup. That is about 25 TiB/day down to a few GiB.
- This is not a birth floor: it is the time of the slots the query already names, so results stay exact.
- The same fix applies to `transfer_era_sql` (`:898`).
- August holds 328 M rows, so without the fix the sweep gets heavier from here.

## 8. Order of work

| Step | What | Who | Saves (ESTIMATE) |
|---|---|---|---|
| 0 | Upper time bound in `cohort_rederive` (§7) | issue 5 owner, one small PR | about 20-25 TiB/day while the sweep runs |
| 1 | Phases 2+3: `HOLDER_DURABLE_TRUST: "off"`, `HOLDER_HYDRATE: "0"` (`solving/09-holder-reads.md` §13.6) | Anand, manifest | about 1.2 TB/day |
| 2 | Lab on ft-1 (§9) | us | |
| 3 | Code PR C1-C5 (§5) | us, one PR to dev | |
| 4 | Production rebuild (§6) | Anand runs; we prepare the exact statements | holder + cohort + probe reads, about 2-25 TiB/day down to about 0.1 |
| 5 | Phase 4 snapshot memo (`09-holder-reads.md`) | us | about 0.05 TB/day |
| 6 | Step B leg table, only if huge tokens are still slow | us | |
| 7 | Upgrade 24.8 to 26.3/26.8 LTS (separate program) | | condition cache, owner indexes |
| 8 | The same recipe for `pulse.trades` (1,434 parts, 932 small, 1,077 on blob), `wt.fills` (2,071 parts, all small, 1,335 partitions for 871 MiB) and `pulse.candles_1m` (714 parts) | later, one table at a time | |

## 9. Lab (ft-1, full ClickHouse access there)

What it must show, each as a number:

| # | Check | Pass |
|---|---|---|
| L1 | Rows and SelectedMarks per call for holder flows, fanout and rederive on old vs v2 layout, for young, 2-year-old, empty and huge tokens | v2 at least 100x fewer rows for typical tokens |
| L2 | Result hash equality for the same statements | 100 % equal |
| L3 | Bloom index on `mint`: false-positive granules per lookup, index size | under 5 granules, index under 1 % of the table |
| L4 | Granularity 1024 / 2048 / 4096: rows per call vs mark count | pick the lowest total |
| L5 | Move TTL on `ingest_time`: a merged part stays hot until its newest row passes 45 days; late writes to an old month merge on hot before moving | as described |
| L6 | `MODIFY COLUMN ingest_time ... MATERIALIZED` on a filled table is metadata-only | no mutation in `system.mutations` |
| L7 | J9 per-day check cost with and without a `minmax(block_time)` index | under 0.2 M rows per call |
| L8 | Owner bloom index: does `EXPLAIN indexes = 1` show it used for the holder-flow OR on 24.8 | yes or no, decides MAYBE |
| L9 | Peak memory and hot disk during a 33 GiB-month copy in mint ranges | fits 4-8 GB and one month of hot space |

**Open question (UNKNOWN):** which data the lab copies. Options:
- an export of three real months (one tiny, July, part of August) through the existing `cold_export` path to a bucket;
- or whatever `pulse.transfers` ft-1 already has.

The first gives true compression numbers.
