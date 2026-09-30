# Verification of the ft-1 ClickHouse engine experiments (benchmarks-ft1.md, 2026-09-30)

Scope: `architect/evidence/clickhouse-2026-09-30-independent/benchmarks-ft1.md` (2,714 lines, read in full) against the review sections that cite it (`clickhouse-production-architecture-independent-review-2026-09-30.md` §12, §13.4, §15, §18, §24 D1/D2/D6, §30.1/30.6, §40 Phase 0, §41, §42, §43). Read-only; nothing was run against any cluster.

## 0. Common setup (applies to every experiment)

| Item | Value (from the evidence file) |
|---|---|
| Cluster / pod | AKS `staging` (rg `trenchers-testing`), ns `ft-1`, StatefulSet `clickhouse`, scaled 0 -> 1 at 14:45:14Z, back to 0 at 15:14:56Z (30-minute session) |
| ClickHouse | **25.3.8.10042.altinitystable** (prod = 24.8.14.39). Every conclusion is "25.3 measured" and the file says so at the top |
| Hardware | container limits **cpu 2 / mem 8Gi** (requests 1 / 7Gi) on node `aks-ft1data-32586430-vmss000004` (4 vCPU / 16 GiB); PVC 128 Gi, one disk, one storage policy (`default`); 19.7 GiB free at start |
| Server profile | `max_threads = 4`, `max_memory_usage = 2e9` (1.86 GiB), `max_execution_time = 60` (changed=1); the T1 fills and bench queries override to `max_threads=2`, `max_memory_usage=5e9`, `max_execution_time=0` |
| Base data | `pulse.trades` on ft-1: mint-first key `(mint, slot, signature, event_index)`, `ReplacingMergeTree(block_time)`, day partitions, 316,630,020 rows / 32.10 GiB, 28 partitions of which 19 (20260907..20260925) carry data |
| Background activity | no indexer/writer pods; `system.merges` empty, no inserts in the last 10 min; T2-T6 ran **while the T1 fill INSERT was in progress** (654-690 MiB, 2 threads) |
| Concurrency | every query single-shot, sequential; no concurrent readers, no live flushes at 5 s cadence at any point |
| Disk type | not stated in the evidence file (the review §43 #10 says "D4ps_v6 + Standard SSD"; not supported by this file) |

General caveats that apply throughout:
1. **Version gap.** All results are 25.3. The MergeTree index/partition mechanics (T1, T4) are design-level and very likely identical on 24.8; the planner (T3 read-in-order through `Merge`), dedup-token plumbing through MV chains (T2), `EXCHANGE` dependency handling (T6) and the age-based merge selector (T5) are code paths that have changed between 24.8 and 25.3 and must be re-run on a 24.8.14.39 image, as the review itself requires in §40 Phase 0.
2. **Scale gap.** The T1 sample is 40.07 M rows / 3.95 GiB per copy (1/8 of mints, 19 days, one calendar month). Both copies (~8 GiB) fit in the node's page cache; durations are page-cache numbers and do not transfer to prod's 1.76 B rows / 283 GiB. Rows/marks/parts do transfer because they are index arithmetic.
3. **No live-insert state.** Every "unmerged" state was produced by one bulk `INSERT SELECT` (2 insert threads), not by 17 k flushes/day, so no part-count under live ingestion was measured anywhere.

---

## T1 - day vs month partitions vs the single-mint read floor

**Hypothesis (reviewer's).** On a mint-first sort key a single-mint read costs one granule per part whose PK range covers the mint, so the number of parts (day partitions -> many) is the lever, not data volume; month partitions should cut the floor ~19x on this 19-day window without a compression penalty.

**Setup.**
- `bench.trades_day AS pulse.trades ... PARTITION BY toYYYYMMDD(block_time)` and `bench.trades_month ... PARTITION BY toYYYYMM(block_time)`, both `ReplacingMergeTree(block_time) ORDER BY (mint, slot, signature, event_index) SETTINGS index_granularity = 8192, non_replicated_deduplication_window = 0`; the TTL was dropped; **all prod codecs and both skip indexes (`idx_trader` bloom, `idx_slot` minmax GRANULARITY 1) were inherited** via `CREATE TABLE AS`.
- Fill: `INSERT ... SELECT * FROM pulse.trades WHERE toYYYYMMDD(block_time) BETWEEN 20260907 AND 20260925 AND cityHash64(mint)%8=0` (max_threads=2, max_insert_threads=2). Day fill 14:51:55 -> 14:57:48Z (353 s); month fill 14:57:50 -> 15:01:41Z (231 s). 40,067,604 rows (day) / 40,066,743 (month) before OPTIMIZE; 40,066,727 both after (the RMT collapsed ~877 duplicate keys present in the source).
- Two passes: **pre** (as left by fill + background merges: day 86 parts = 2..8 per partition, month 11 parts) and **post** (`OPTIMIZE TABLE ... FINAL`: day 19 parts, month 1 part). Each of 5 shapes x 15 mints x 2 tables run twice (p1, p2); 150 combos, rows/marks identical between p1 and p2 (sanity query: 150/150).
- Mints: 5 per tier chosen deterministically by `cityHash64(mint)` among mints with >= 200 trades; A = traded on >= 15 of 19 days (population 333), B = 3-10 days (2,787), C = exactly 1 day (8,610). Tier C mint trade counts 614-1,827; tier A 245-2,386.
- **The SQL text of the five shapes is not recorded anywhere in the file**; only the conclusion table names them: (a) `count() WHERE mint=?`, (b) `mint=? AND slot >= mid`, (c) tape `mint=? ORDER BY slot DESC LIMIT 50` (result_rows = 50 confirms), (d) `slot BETWEEN s AND s+2000` no mint, (e) `mint=? AND block_time >= d1-1d`. The per-mint parameters (mid, s, d1) are not recorded either.

**Exact measurements (median over 15 mints, pass p2; max in brackets).**

| shape | day unmerged (86 parts) rows / marks / parts | day OPTIMIZEd (19) | month unmerged (11) | month OPTIMIZEd (1) |
|---|---|---|---|---|
| (a) | 368,640 (393,216) / 45 (48) / 45 (48); 18.58 MiB; 15 ms | 155,648 (163,840) / 19 (20) / 19; 7.86 MiB; 7 ms | 49,152 (57,344) / 6 (7) / 6; 2.48 MiB; 4 ms | 8,192 (16,384) / 1 (2) / 1; 424 KiB; 3 ms |
| (b) | 221,184 (311,296) / 27 (38) / 27 (38); 17 ms | 81,920 (114,688) / 10 (14) / 10 (14); 7 ms | 49,152 (57,344) / 6 (7) / 6; 5 ms | 8,192 (16,384) / 1 (2) / 1; 3 ms |
| (c) tape | 368,640 (393,216) / 45 (48) / 45 (48); 20.63 MiB; 21 ms | 155,648 / 19 (20) / 19; 9.69 MiB; 10 ms | 49,152 / 6 (7) / 6; 3.30 MiB; 5 ms | 8,192 / 1 (2) / 1; 1.23 MiB; 3 ms |
| (d) slot window | 1,543,481 (2,418,653) / 191 (297) / 2 (8); 11.78 MiB; 20 ms | 1,542,836 (2,875,928) / 191 (353) / 1 (2); 11.77 MiB; 14 ms | 16,351,394 (26,081,528) / 2,003 (3,197) / 1 (5); 124.75 MiB; 71 ms | 25,764,679 (26,182,857) / 3,155 (3,206) / 1; 196.57 MiB; 104 ms |
| (e) today | 57,344 (73,728) / 7 (9) / 7 (9); 6 ms | 16,384 / 2 / 2; 3 ms | 32,768 (40,960) / 4 (5) / 4; 4 ms | 8,192 (16,384) / 1 (2) / 1; 3 ms |

Per tier (post, shape a): A/B/C day all 155,648 / 19; month all 8,192 / 1 -> tier is invisible. Shape (d) per tier on month-optimized: 4.09 M (A), 25.95 M (B), 26.04 M (C) rows median; the tier-A windows happen to fall in a slot range where the minmax index skips more.

Compression after OPTIMIZE: day 3.95 GiB disk / 3.95 GiB data_c / 11.93 GiB data_u, ratio 3.022, 4,988 marks, PK 296.30 KiB; month 3.95 / 3.94 / 12.03 GiB, ratio 3.05, 4,906 marks, PK 291.43 KiB. Per column (compressed, month): `signature` 2.23 GiB of 3.31 GiB uncompressed (1.48x), `trader` 286 MiB / 1.68 GiB (5.9x), `mint` 11.07 MiB / 1.67 GiB (~150x), `real_sol_reserves` 250 MiB, `token_amount_raw` 251 MiB, `real_token_reserves` 233 MiB, `sol_amount_lamports` 210 MiB, `fee_lamports` 100 MiB, `slot` 99 MiB.

Correctness: per-mint `count()` identical on both tables for all 15 mints (JOIN form; the correlated-subquery form failed with UNSUPPORTED_METHOD on 25.3).

Cold vs warm (my extraction from the raw p1/p2 rows): p1 is not cold (the fill / OPTIMIZE had just written the data) but a first-touch effect is visible on the tape shape: pre_day_c p1 mean 48.9 ms (max 124) vs p2 23.9 ms (max 35); post_day_c p1 mean 39.8 (max 153) vs p2 12.1 (max 20); pre_month_d p1 mean 111.9 (max 274) vs p2 73.0 (max 109). Everything else is within 1-3 ms of itself.

OPTIMIZE cost (from timestamps): day 86 -> 19 parts in 66 s; month 11 -> 1 part in 69 s for 3.95 GiB / 40 M rows (~58 MiB/s, ~580 k rows/s at 2 vCPU).

**Reviewer's conclusion.** Read floor per single-mint query = (parts whose PK range covers the mint) x 8,192 rows, independent of the mint's own size or age; month partitions 19x cheaper on every mint-keyed shape (a, b, c), ~2x on (e), no compression benefit (~1 %); the slot-window shape (d) is 17x worse on month because inside a mint-sorted part the `idx_slot` minmax cannot skip; durations do not transfer (page cache), ratios do.

**My assessment.**

Validity:
- The mechanism is sound and the measurement is clean for what it measures: rows are exact multiples of 8,192, marks == parts on every mint-keyed shape, p1/p2 identical, per-mint counts identical, three mint tiers all give the same floor. n = 15 mints is small, but the quantity is deterministic index arithmetic, so sample size does not matter for rows/marks; it only matters for durations, which the reviewer correctly discards.
- The "month" copy is a **single partition** (the window is inside 2026-09). So "month, optimized = 1 part" is the best case of one closed month; nothing about a 13-month table (13 closed parts + an open month) was measured, only inferred.
- The day copy at 1 part/partition is idealised; prod's local days carry 4-8 parts (review §12), so the prod day-floor is worse than 19 parts per 19 days. The direction of the comparison is robust to this.
- The unmerged states (86 / 11 parts) come from a bulk INSERT SELECT and say nothing about live flush part counts.
- Shape (d) is measured with the inherited `idx_slot minmax` present on both tables. The day-side number (1-2 parts) is produced by that index excluding whole other-day parts. The target design (§17, §30.1) has **no** `idx_slot`, so the "17x" is not a property of the target tables; it is a property of "day + minmax" vs "month + minmax". It still motivates `trades_recent`.
- Both copies (~8 GiB) sit in the page cache of a 16 GiB node; ms numbers are meaningless for prod (283 GiB, 49 TiB/day of reads). The reviewer states this.
- Hardware: 2 vCPU container, `max_threads=2` on the bench queries; irrelevant to rows/marks.

Generalisation to prod (1.76 B rows, 4 vCPU):
- The floor formula transfers: with all mints (not 1/8), every part's (min mint, max mint) range spans the base58 space, so every covering part contributes >= 1 granule for every mint, exactly as tier C == tier A shows here.
- What does **not** transfer: the number of parts a real month will have. A closed month collapses to 1 part only if the age-forced merge is allowed to merge ~55 GiB (the review sets `max_bytes_to_merge_at_max_space_in_pool = 60 GiB`) and the disk has ~2x that free during the merge; the open month under 17 k flushes/day was never measured (review guesses 10-30 parts). A lifetime read on prod would therefore be ~13 + (open-month parts) granules, i.e. 200-350 k rows, not 8,192.
- Merge write amplification for a month-partitioned hot table was not measured. With day partitions a row is rewritten through ~log(parts) levels within a day; with month partitions the open month keeps merging into ever-larger parts for 30 days, so amplification per row is higher. §14's 6.7x is a day-partition number; the month figure is unmeasured.
- The OPTIMIZE rate (~58 MiB/s at 2 vCPU, effectively one merge thread) implies ~16 min for a 55 GiB month at ft-1 speed; the review's "~10 min" is an unmeasured 4-vCPU extrapolation.

What it proves: (1) on this schema the per-mint read floor is parts x granularity; (2) day-partitioning a mint-first table multiplies that floor by the number of day-parts covering the mint's lifetime; (3) month vs day has no compression effect; (4) slot-range scans on a mint-sorted month part read most of the part.

What it does not prove: anything about 24.8; part counts under live ingestion; Blob; a multi-month table; TTL-by-part behaviour; the cost of the age-forced whole-month merge on prod's disk; `PRIMARY KEY (mint, slot)` shorter than the sort key (the bench used the full key as PK); the proposed codecs (`sig_hash`, T64/Delta/Gorilla) or `index_granularity` alternatives.

Consequences:
- (a) **Hot tier**: the case for month over day is well supported for mint-keyed reads; the unmeasured price is open-month part count, higher merge amplification, coarser TTL (drop by month) and the periodic 55 GiB force-merge. Worth noting that even the month floor is 13-15 x 8,192 = ~120 k rows for a 200-trade mint; a smaller `index_granularity` (2,048-4,096) on `trades` would cut that proportionally at ~4x mark-cache cost and was not explored.
- (a) **Cold/Blob tier**: T1 ran on one local disk; nothing about Blob was measured. The transferable point is parts-touched: on Blob each part touched is several GETs at ~25 ms, so day partitions on a cold tier are strictly worse than month (PROP already has month on cold). Compression is a non-argument either way.
- **Slot-range readers older than `trades_recent`'s 3 days** (history walks, gap checks, heals, old-lane repairs) will read essentially a whole month partition per query on the target design (25.8 M rows on the 1/8 sample -> ~200 M+ rows per 2,000-slot window on prod). T1 shows the cost; the review routes only the day-window shapes to `trades_recent` and does not address slot-range reads beyond 3 days.

---

## T2 - `insert_deduplication_token` + `deduplicate_blocks_in_dependent_materialized_views` on non-replicated tables

**Hypothesis.** A replayed block carrying the same token is rejected by the source table and, with `deduplicate_blocks_in_dependent_materialized_views=1`, by every MV target down a two-level chain; without the setting the MV chain double-folds; the token, not the content, decides.

**Setup.** `bench.src (k, v) MergeTree ORDER BY k`, `bench.agg` and `bench.agg2 (k, s SimpleAggregateFunction(sum))` AggregatingMergeTree, all with `non_replicated_deduplication_window=100`; `mv_src_agg: src -> agg` and `mv_agg_agg2: agg -> agg2` (chained). All inserts are `INSERT ... SELECT number, 1 FROM numbers(N)` (server-formed blocks, not the writer's client path). Run while the T1 fill was in progress.

**Exact measurements.**

| case | inserts | src rows / sum | agg rows / sum | agg2 rows / sum | DuplicatedInsertedBlocks (query_log) | part_log NewPart |
|---|---|---|---|---|---|---|
| (i) tok1, mv-dedup=1, x2 | 1,000 rows | 1000 / 1000 -> 1000 / 1000 | 1000 / 1000 -> unchanged | unchanged | #1: 0, #2: **3** | #2: nothing |
| (ii) tok2, mv-dedup=0, x2 (keys 1000..1999) | | 2000 / 2000 -> 2000 (dropped) | 2000 -> **3000 / 3000** (doubled) | 3000 / 3000 | #1: 0, #2: **1** | #2: agg 1 part, agg2 1 part, no src |
| (iii) v=2 (different bytes), same tok1 | | still 2000 / 2000 (**dropped on token alone**) | unchanged | unchanged | 3 | nothing |
| (iv) no token, same bytes, x2 (keys 2000..2999) | | 3000 (hash dedup dropped #2) | **5000 / 5000** (doubled) | 5000 | #2: 1 | #2: agg + agg2 parts |
| (v) 3,000,000 rows, `max_insert_block_size=1e6`, tok5, x2 | 3 blocks | 3,003,000 -> unchanged | 3,003,000 / 3,005,000 -> unchanged | unchanged | #1: 0, #2: **9** (3 blocks x 3 tables) | #1: 3 parts each of src/agg/agg2 (1 M rows each); #2: nothing |

Durations: (v)#1 1,783 ms, (v)#2 (fully deduplicated) 1,374 ms. `written_rows` in query_log is 3000 / 9,000,000 even for fully-dropped inserts, i.e. **`written_rows` is not a dedup signal; `DuplicatedInsertedBlocks` and `part_log` are.**

**Reviewer's conclusion.** Token + `deduplicate_blocks_in_dependent_materialized_views=1` dedups the whole chain; the token is suffixed per block so a multi-block insert replays clean "as long as the block split is identical"; token alone decides (content ignored); hash-dedup on the source alone or the setting = 0 leaves the MV targets double-counted.

**My assessment.**

Validity: clean, controlled, the three signals (row counts, `DuplicatedInsertedBlocks`, `part_log`) agree in every case. Tiny data is fine; this is semantics, not performance. Running during the T1 fill is harmless.

What it proves (on 25.3, non-replicated): (1) a replayed block with the same token **is rejected by the MV targets** when the setting is 1 and the targets have a dedup window; (2) with the setting 0 or without a token the source block is dropped but the MVs still fire and the AMT targets double-fold; (3) the token overrides content: same token + different rows = silent drop; (4) per-block token suffixing works across a 3-block insert with identical splitting; (5) dedup is not free: the replay still cost 77 % of the original insert time (the MV SELECTs execute before the target rejects).

What it does not prove:
- **Non-identical chunking was not tested.** By (iii) + (v): if the first attempt committed block `_0` (rows 0-1 M) and crashed, and the replay splits as `_0` (0-1.5 M), `_1` (1.5-3 M), block `_0` is dropped on token match and rows 1.0-1.5 M are **lost silently**. The reviewer's "as long as the block split is identical" is the whole contract; the review's token design (§33.1 `'<writer_epoch>:<lane>:<table>:<chunk_seq>'`) must guarantee one writer chunk == one server block (chunk rows <= `min_insert_block_size_rows` semantics for the client path; no server-side squashing/splitting) or the same seq must never be reused with different content.
- The writer's real path (native/HTTP client blocks from Rust, possible `async_insert`) was not exercised; `INSERT SELECT` forms blocks server-side. Block boundaries on the real path depend on client block size and `min_insert_block_size_*` squashing.
- Targets with `non_replicated_deduplication_window = 0` (prod's `mint_price_summary` and all state tables today) were not tested; the review sets 10 k everywhere, which is the right fix but unmeasured.
- Window eviction: 100 here, 10 k proposed. At 17,280 trades flushes/day one table's window covers ~14 h; a replay older than that is folded again. Not measured, arithmetic only.
- 24.8 behaviour untested (the review lists it as a Phase 0 proof and as risk §42 "low").
- A token that is stable across restarts requires `chunk_seq` to be durable; the platform treats Redis as disposable (memory), so a Redis loss + reused seq would collide inside the window unless `writer_epoch` is guaranteed monotonic from a source other than Redis. The review includes `writer_epoch` in the token; where it comes from is not in the evidence.

Consequence for (b): the mechanism the review relies on (§33.1, §41, §42) is demonstrated on 25.3 for the exact-replay case. The design must add a stated invariant "chunk_seq is never reused with different rows; one chunk is one block" and an alert on `DuplicatedInsertedBlocks` per target, which the review does propose (§37 / L893).

---

## T3 - `Merge` engine over two `ReplacingMergeTree(ver, is_deleted)` members: FINAL, pruning, read-in-order

**Hypothesis.** PROP's `pulse.trades = Merge(hot, cold)` reader view preserves `FINAL`, tombstones and the tape's read-in-order early exit.

**Setup.** `bench.h` and `bench.c` `(m String, k UInt64, d Date, ver, is_deleted, x) ReplacingMergeTree(ver, is_deleted) PARTITION BY toYYYYMM(d) ORDER BY (m, k)`; 6 rows in h (k=1 twice, ver 1 and 3; k=3 ver 2 deleted; k=4 in 202608), 5 rows in c (k=1 ver 2; k=2 ver 2 **deleted**; k=3 ver 1; k=5; k=4 ver 2 **deleted** in 202608); `bench.all AS bench.h ENGINE=Merge('bench','^(h|c)$')`. Ten rows total, 5 parts.

**Exact measurements.**
- (a) `SELECT _table, * FROM bench.all FINAL WHERE m='a'` returns 6 rows: c k=1 ver2 x=11 **and** h k=1 ver3 x=12 (same key twice); h k=2 ver1 x=20 (survives although c holds ver2 is_deleted=1); c k=3 ver1 x=31 (h's ver2 deleted row gone inside h); h k=4 ver1 x=40 (survives although c holds a newer deleted version); c k=5.
- (a') `argMax(x, ver), argMax(is_deleted, ver) ... FROM bench.all FINAL GROUP BY m,k`: k=1 -> 12 / del 0 / ver 3; k=2 -> 20 / **del 0** / ver 1; k=3 -> 31 / 0 / 1; k=4 -> 40 / **del 0** / 1; k=5 -> 51. The tombstones for k=2 and k=4 are invisible because per-member FINAL removed them before argMax ran.
- (b) `EXPLAIN indexes=1 ... WHERE m='a' AND d >= '2026-09-01'`: under `ReadFromMerge`, separate `ReadFromMergeTree (bench.c)` / `(bench.h)` nodes each with MinMax (c: Parts 1/2), Partition (`toYYYYMM(d) in [202609,+Inf)`, c 1/1, h 2/2) and PrimaryKey (`m in ['a','a']`) stages; identical to the member-only plan.
- (c) `EXPLAIN actions=1 ... ORDER BY k LIMIT 10 SETTINGS optimize_read_in_order=1` over Merge: `ReadType: Default` on both members, `Sorting (Sorting for ORDER BY)` with a full `MergeSortingTransform x 5` pipeline; on `bench.h` alone: `ReadType: InOrder`, `Prefix sort description: __table1.k ASC`, `MergeTreeSelect(pool: ReadPoolInOrder, algorithm: InOrder) x 3`. `ORDER BY m, k` (full key) over Merge: same, no in-order. query_log `LIMIT 1`: Merge read 11 rows / 5 parts / 5 marks; member 6 rows / 3 parts / 3 marks.

**Reviewer's conclusion.** FINAL through Merge is accepted but applied per member; no cross-member dedup; tombstones in one member do not delete rows in the other and are stripped before any reader-side argMax; partition/PK pruning push down fine; read-in-order is not used through Merge on 25.3, so the tape loses its early exit and must UNION ALL the members.

**My assessment.**

Validity: semantics are size-independent, so 10 rows is adequate for (a)/(a')/(b). For (c), the EXPLAIN evidence (`ReadType`, pipeline) is the real proof; the `LIMIT 1` row-count comparison (11 vs 6) is **not** evidence of early exit: with 3 tiny parts the in-order member read also touches every part (one granule each), so it read "everything" too. No performance was measured at any realistic size.

What it proves (25.3): PROP's reader view changes `FINAL`/`is_deleted` semantics whenever a key exists in both members, and the planner does not push `optimize_read_in_order` through `StorageMerge`. Pruning is fine.

What it does not prove: (1) 24.8 behaviour (read-in-order through Merge is a planner feature; I would not expect the older version to do better, but it is untested); (2) `LIMIT 1 BY` was not tested at all (the review's §18 mentions `LIMIT 1 BY` for state tables, not through Merge); (3) the correct reader-side workaround (no FINAL; `argMax(is_deleted, ver)` over raw rows, then filter) was not tested; (4) cost of `FINAL` through Merge on large members; (5) whether PROP's design ever has the same key in both members (it does whenever a tombstone or re-decode for a row already moved to cold is written by the live writer into hot, which is exactly the fork/replay case).

Consequence for (c): the `Merge` view is safe only if the invariant "a key lives in exactly one member and is never versioned across members" holds, which forks, late rows and tombstones violate; and the tape must query members separately. The review's rejection of the two-table design (D1) is supported by this experiment; if the hot/cold split is kept for cost reasons, the reader contract must be: no `FINAL` through Merge, `GROUP BY key` + `argMax(..., ver)` + `HAVING argMax(is_deleted, ver) = 0`, tape via UNION ALL of members with per-member `ORDER BY ... LIMIT`.

---

## T4 - hash-partition fan-out (`PARTITION BY cityHash64(mint) % 32`)

**Hypothesis.** One insert block spanning many mints produces one part per partition touched, i.e. up to 32 parts per flush for holder_state.

**Setup.** `bench.hs (mint, owner, v) ReplacingMergeTree(v) PARTITION BY cityHash64(mint)%32 ORDER BY (mint, owner)` and control `bench.hs1 ... % 1`; one `INSERT SELECT` of 2,000 rows over 500 distinct mints (`max_block_size=2000, max_insert_block_size=2000`).

**Exact measurements.** part_log NewPart by query_id: `hs` **32 parts**, 2,000 rows, 32 partitions, min 28 / max 108 rows per part; `hs1` 1 part. `system.parts` active: 32 vs 1; 500 distinct mints.

**Reviewer's conclusion.** Hash partitioning multiplies parts-per-insert by partitions touched, which with real per-flush mint cardinality is all 32 every time.

**My assessment.** Valid, deterministic, and version-independent by construction (MergeTree writes one part per partition per block). It generalises directly. The prod arithmetic (17,566 inserts/day x 32 = ~562 k parts/day; review says "~560 k" / "~500 k") depends on the unmeasured-here claim that each flush spans many mints (review cites 2,228 rows avg per insert over ~55 k mints/day from prod query_log, not from this file); given that, all 32 partitions are hit. What it does not measure: the merge cost of 32 tiny parts per flush, and any read-side benefit of hash partitions (there is none for `mint IN (...)` on a mint-keyed table, which is a correct inference, not a measurement).

Consequence for (d): PROP's `holder_state` hash partitioning is rejected on solid ground. The alternative (`PARTITION BY tuple()` + weekly `OPTIMIZE FINAL` of 8.7 GiB) was not measured either; its cost is a whole-table rewrite per week.

---

## T5 - partition operations: REPLACE PARTITION with an MV, age-forced merges

**T5(a) Hypothesis.** `REPLACE PARTITION FROM` does not fire the MVs attached to the target table.
Setup: `bench.h_cnt` + `mv_h_cnt: count() FROM bench.h`; one normal insert (MV fired: h_cnt 1 row); `ALTER TABLE bench.h REPLACE PARTITION 202609 FROM bench.c`.
Measurements: h 202609 rows 6 -> 4; c keeps 4; h_cnt stays 1; part_log shows NewPart on h (4 rows) and nothing on h_cnt.
Conclusion: MV did not fire; source untouched. Assessment: valid, version-independent (ALTER-level part attach bypasses the insert pipeline). Consequence: partition-swap repair (§20/§34) must re-derive rollups explicitly; MVs will not do it, which the review's Null-table backfill pattern already assumes.

**T5(b)** cross-storage-policy `ATTACH PARTITION FROM`: **skipped** (one policy on ft-1). This is the operation PROP's nightly hot->cold copy depends on; untested.

**T5(c) Hypothesis.** `min_age_to_force_merge_seconds=60, min_age_to_force_merge_on_partition_only=1` collapses a closed partition to one part and leaves the open partition alone.
Setup (c2, after an inconclusive c1): `bench.agemerge` (settings above) and `bench.agemerge_ctl` (defaults), `SYSTEM STOP MERGES`, 20 single-row inserts into p=1 (15:01:51-15:02:24Z), 2 inserts into p=2 at 15:03:13Z, `START MERGES` at 15:03:40Z.
Measurements: at +81 s both tables' p=1 collapsed 20 -> 1 in a single 20-way `RegularMerge` at 15:03:42 (control too); p=2: age table merged its 2 parts at 15:04:17 (exactly when both were > 60 s old), the control still had 2 parts at +166 s (15:06:26). All merges logged `merge_reason = RegularMerge`.
Reviewer's conclusion: the closed-partition case is not a discriminator (the regular selector merges old small parts anyway); the open-partition case is: the setting merges **any** partition whose parts are all older than the threshold, "partition only" means "all parts aged", not "closed partition"; no distinct merge_reason.
Assessment: the discriminating observation is a single 2-part event (n = 1) on 2-row parts. It is consistent with the documented selector behaviour, and the reviewer's reading is correct, but the review then extrapolates (§30.1, §42): "one late row into a closed month re-qualifies the whole month (a ~55 GiB rewrite, ~10 min)". That is **not measured**: T5 never merged a big part with a small late part, never measured a large forced merge, and the age selector's choice is still subject to `max_bytes_to_merge_at_max_space_in_pool` and free-space reservation, which is why the review's DDL raises that setting to 60 GiB. Rewrite duration (~10 min) is an extrapolation from the 40 M-row OPTIMIZE (69 s) to 4 vCPU. Version: the age-forced selector exists on 24.8; parity of behaviour untested.
Consequence: the 7-day threshold in §30.1 is a judgement to bound rewrites, not a measured optimum; the operational risk (a 55 GiB merge per touched month per week needing ~2x free disk) is real and should be measured in Phase 0 on a realistic partition size.

---

## T6 - `EXCHANGE TABLES` with an attached MV (does the MV follow the name or the object?)

**Hypothesis.** After `EXCHANGE TABLES t1 AND t2`, an MV created `FROM t1` keeps feeding from whatever is now named `t1`, so build-then-swap of an MV source table is safe.

**Setup.** `bench.t1`, `bench.t2` MergeTree; `bench.mv1 TO bench.tgt AS SELECT 'via_mv1', k, v FROM bench.t1`; one row inserted before the exchange.

**Exact measurements.** Before: t1 uuid 60033cc9..., `dependencies_table ['mv1']`; t2 uuid 8f03d651..., []. After `EXCHANGE`: name t1 has uuid 8f03d651... (old t2 object) and carries `['mv1']`; t2 has uuid 60033cc9... and []; `SHOW CREATE bench.mv1` still `FROM bench.t1`. `INSERT INTO t1 (2,200)` -> tgt gets k=2; `INSERT INTO t2 (3,300)` (the original object) -> tgt does not get k=3. Members after: t1 {2}, t2 {1, 3}; tgt {1, 2}.

**Reviewer's conclusion.** The MV follows the table **name**; EXCHANGE is safe for a build-then-swap of an MV source.

**My assessment.** Valid and unambiguous for the tested case on 25.3 in an Atomic database. It is consistent with how `DatabaseAtomic` rename/exchange moves view dependencies by name, so I expect 24.8 to match, but it is untested there (review §42 rates the risk low-medium and keeps the RENAME + re-attach variant B). Not covered: (1) whether prod's `pulse` database is `Atomic` (EXCHANGE requires it; not in the evidence); (2) EXCHANGE while inserts and MV fires are in flight (the cutover case); (3) the MVs' SELECTs being re-validated against the new table's schema (`trades_v3` adds `sig_hash`, `ingest_version`, `is_deleted`; the review's MV bodies add `WHERE is_deleted = 0` so the MVs must be re-created, not merely kept); (4) exchanging an MV **target** table (`TO` side); (5) five MVs on one source rather than one. Consequence for (e): the cutover primitive is proven at the semantic level; the Phase 0 proof on 24.8 with all MVs attached is still required, as the review says.

---

## (f) Anything else measured

| Topic | Measured in benchmarks-ft1.md? | Note |
|---|---|---|
| Compression day vs month | yes: 3.022 vs 3.05 | genuine finding: partition grain is not a compression lever on this schema |
| Per-column sizes (ZSTD(1) on `signature`/`trader`, LZ4 default on `mint`) | yes (post-OPTIMIZE table) | `signature` = 56 % of the table at 1.48x; `trader` 5.9x; `mint` ~150x under the mint sort on the 1/8 sample. These differ from the "1.36x / 2.9x / 36x" the review quotes from the earlier runbook (§30 encoding, D8), which came from the full 316 M-row table; the two sources should not be mixed |
| Codecs (T64/Delta/Gorilla), `sig_hash`, `FixedString` | **no** | §30.1's codec choices and D8's "~27 % further on signature/trader" are not from this file |
| `index_granularity` for point lookups (512/1024/2048) | **no** | §13.3 targets for state tables are unmeasured |
| Projections (`p_by_trader`, `p_by_slot`) | **no** | §16 is unmeasured |
| `PRIMARY KEY (mint, slot)` shorter than sort key | **no** | bench tables used the full key |
| Fill / copy rate | indirectly: 40 M rows in 353 s (day) / 231 s (month) while **reading 316 M and discarding 7/8** | not a copy rate; see mismatch #2 |
| OPTIMIZE FINAL rate | 3.95 GiB in 66-69 s at 2 vCPU | usable for the whole-month merge estimate (~16 min for 55 GiB at ft-1 speed) |
| Blob / cross-policy ATTACH | **no** (T5(b) skipped) | |
| Part count under live flushes | **no** | |

---

## Number check: every figure the review quotes from benchmarks-ft1.md

| Review location | Quoted | Evidence | Match |
|---|---|---|---|
| §1 L26 | 155,648 rows / 19 parts (day) vs 8,192 / 1 (month) | post a: 155,648 / 19; 8,192 / 1 | yes |
| §13.4 setup | 19 days 20260907..25; 1/8 mints; 40.07 M rows; 3.95 GiB per copy; 15 mints in 3 tiers (>= 15 d, 3-10 d, 1 d); ClickHouse 25.3.8 | all present | yes |
| §13.4 table (a) | 368,640/45/45; 155,648/19/19 (7.9 MiB); 49,152/6/6; 8,192/1/1 (424 KiB) | 368,640/45/45; 155,648/19/19, 7.86 MiB; 49,152/6/6; 8,192/1/1, 424.00 KiB | yes |
| §13.4 (b) | 81,920/10/10; 8,192/1/1 | same | yes |
| §13.4 (c) | 155,648/19/19; 8,192/1/1 | same | yes |
| §13.4 (d) | 1,542,836 / 191 marks / 1 part, 14 ms; 25,764,679 / 3,155 of 4,906 marks / 1 part, 197 MiB, 104 ms | 1,542,836/191/1, 14 ms; 25,764,679/3,155/1, 196.57 MiB, 104 ms; month total marks 4,906 | yes |
| §13.4 (e) | 16,384/2/2; 8,192/1/1 | same | yes |
| §13.4 findings | 19x; 3.02 vs 3.05; 17x; durations 3-20 ms | 155,648/8,192 = 19.0; 3.022/3.05; 25,764,679/1,542,836 = 16.7; ms_med 3-21 (shape c pre-day 21) | yes (21 ms rounds into "3-20") |
| §24 D1 (T3) | FINAL per member; key returned twice; tombstone not applied cross-member; stripped before argMax; read-in-order not used; pruning pushes down | T3 (a), (a'), (b), (c) | yes |
| §24 D2 | 19 optimized day-parts = 155,648 / 19; month 8,192 / 1; 19x; every tier; tape included; 17x | yes | yes |
| §24 D2 evidence, §30.1 | "ft-1 (one part per day partition) measured **16-19 parts ~ 110 k rows** per single-mint read" | **not in this file**; T1 gives 19 parts = 155,648 rows (19 x 8,192). 110 k rows is not a multiple of 8,192 x 16..19 (131,072-155,648) | **MISMATCH / unsourced** (probably the earlier 0092 runbook on the full table; the review attributes it to "ft-1" without citing the file) |
| §24 D6 (T4) | 2,000-row block, 500 mints, 32 parts, 28-108 rows, `% 1` -> 1 | same | yes |
| §28 L893 | token reused for different bytes silently drops a block | T2 (iii) | yes |
| §30.1 T5 note | rule merges any partition whose parts are all older than threshold | T5 (c2) conclusion | yes (the "~55 GiB rewrite, ~10 min" that follows is an extrapolation, not in the file) |
| §30.1 reader view | EXCHANGE "proven on ft-1 25.3" | T6 | yes (source-side MV only) |
| §12 | "a month of trades = ~550 M rows ~ 50 min at the ft-1 copy rate on 2 vCPU" | file has only filtered fills: 40.07 M rows written in 353 s (113 k rows/s) or 231 s (173 k rows/s) while reading 316.6 M rows; 550 M at those write rates = 53-81 min, but the read side was 8x the write side | **derived, not measured**; and §40 Phase 3 says "1-1.5 h per month at the ft-1 rate scaled to 4 vCPU", which is internally inconsistent with §12's "~50 min at 2 vCPU" (more CPU, longer time) |
| §40 Phase 0 (c) | lists T1, T2, T5, T6 proofs to repeat on 24.8 | present | yes |
| §41 L1476 | T2 i, v; T2 iv; T2 ii; T5 REPLACE; T6; T3; T4; T1 | all as described | yes |
| §42 L1511 | T5: any partition whose parts are all older re-merges | yes | yes |
| §43 #10 | 316.6 M rows, 19 data-bearing days, StatefulSet scaled back to 0 | 316,630,020; 19; scaled 0 at 15:14:56Z | yes; "D4ps_v6 + Standard SSD" is not in the file |
| §30 encoding / D8 | trader 2.9x, mint 36x, signature 1.36x "on ft-1 (runbook §5.5)" | this file: 5.9x / ~150x / 1.48x on the 1/8 sample | not a mismatch (different cited source) but the two ft-1 numbers disagree and only the runbook one is used |

Two real defects: the "16-19 parts ~ 110 k rows" figure (cited twice as an ft-1 measurement, contradicting T1's 155,648) and the copy-rate figure (presented as an ft-1 rate; the file contains no unfiltered copy, and §12 and §40 disagree with each other).

---

## What the experiments settle / leave open

| Design question | Settled by ft-1 (25.3) | Left open |
|---|---|---|
| (a) day vs month, hot tier | mint-keyed floor = parts x 8,192; day = one granule per day-part regardless of mint age; month 19x cheaper on this window; compression identical; slot-window scans on a month part read most of it | open-month part count under 17 k flushes/day; merge amplification of month partitions; cost/frequency of the 55 GiB age-forced merge on prod disk; 24.8 parity; `index_granularity` as a second lever |
| (a) day vs month, cold/Blob tier | only by inference from parts-touched; nothing on Blob was run | GET count per part on Blob; cross-policy ATTACH (T5(b) skipped) |
| (b) token + MV dedup | exact replay of an identical block split is rejected by source and both MV levels; setting = 0 or no token double-folds; token beats content | non-identical chunking (silent loss scenario); the writer's real client path; 24.8; window sizing under prod flush rate; durability of `chunk_seq` |
| (c) Merge + FINAL / LIMIT 1 BY | FINAL is per member; cross-member duplicates and resurrected deletes; read-in-order not pushed through Merge; pruning pushes down | `LIMIT 1 BY` through Merge (untested); reader-side argMax-without-FINAL variant; any performance number; 24.8 |
| (d) holder_state hash partitions | one block -> one part per partition touched (32/32) | merge cost of the fan-out; cost of the weekly whole-table OPTIMIZE alternative |
| (e) EXCHANGE / RENAME with MVs | MV follows the name; source-side, one MV, Atomic DB, no concurrent inserts | 24.8; `pulse` DB engine; in-flight inserts; MV re-creation for the new schema; target-side MVs |
| (f) REPLACE PARTITION + MV | MV does not fire | none needed |
| (f) `min_age_to_force_merge_on_partition_only` | merges any partition whose parts are all older than the threshold (n = 1, 2-row parts) | big-part + late-small-part case; interaction with `max_bytes_to_merge_at_max_space_in_pool`; rewrite duration; 24.8 |
| (f) codecs, FixedString, granularity, projections, PK shorter than sort key | nothing | all of §13.3, §16, §30 codec table are unmeasured |
| Copy / migration rate | nothing (only filtered fills) | Phase 3 duration estimate needs a real unfiltered copy measurement |
