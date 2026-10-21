# ClickHouse storage-layer feature catalogue for pulse.transfers

Research only. Nothing was run on any cluster. Target: ClickHouse 24.8.14.39 LTS, single node, `pulse.transfers` as described in the brief.
Date: 2026-10-21. Releases checked: 24.8 LTS, 25.3 LTS, 25.8 LTS, 26.3 LTS, 26.8 LTS (2026-08-27), 26.9.

## How to read this

- **In 24.8**: YES means the feature or setting is present in the 24.8 branch source or docs. I checked settings presence by grepping the release-branch source files (links in the Sources section).
- **Verdict**: USE = do it in the redesign. MAYBE = worth a measured test. NO = not useful for this table.
- **UNKNOWN** means I could not confirm the version from an official source.
- Source keys like [MT], [CL25] point to the Sources list at the end. Every row cites at least one.

## 0. Five findings that drive the verdicts

1. **Why every part costs at least one granule.** PK analysis runs per part. For `mint = X` on the first key column ClickHouse binary searches the marks [PK]. If X sorts inside a part's [first mark, final mark] range, the granule that X would fall in must be read, even if X is absent. A small part with mixed mints is one granule wide, so it always matches. A per-granule `bloom_filter` or `set` skip index on `mint` is the storage-level tool that rejects those granules. When it rejects every granule of a part, that part is not read [SKIP].
2. **Cold parts never merge, but `OPTIMIZE ... PARTITION ... FINAL` still works on them in 24.8.** The regular merge selector skips parts on a `prefer_not_to_merge` volume (`shall_participate_in_merges`) [SRC-MM] [SRC-PART]. The OPTIMIZE-partition path (`selectAllPartsToMergeWithinPartition`) does not check that flag [SRC-MM]. The merged part's space is reserved on the TTL destination or on a volume at or after the source parts' volume (`max_volume_index`). So the result is written back to blob, with no local disk staging [SRC-SMT] [SRC-MTD].
3. **Likely origin of the tiny cold parts.** `perform_ttl_move_on_insert` defaults to true [SRC-VOL]. An insert of rows already past the 30-day TTL (backfill, late writers) reserves space directly on the cold volume [SRC-MTD]. Each such insert block becomes its own part on blob, and that part then never merges. Setting `perform_ttl_move_on_insert=false` on the cold volume makes those inserts land on hot, merge there, and move later [MT].
4. **Binary signature does not shrink disk.** 88 base58 chars carry about 64.4 bytes of information. The measured ratio of 1.4 (about 88/64) means ZSTD is already near entropy. Signature disk cost has a floor of about 492 M x 64 B = 29.3 GiB whether it is stored as String or FixedString(64). This is an inference from the measured numbers. FixedString only saves CPU and RAM on compares, merges and FINAL.
5. **ReplacingMergeTree dedups only within a partition** [RMTG]. The version column here is `block_time` and the partition key is `toYYYYMMDD(block_time)`. A re-insert of the same (mint, slot, signature, event_index) with a corrected `block_time` on another day is never collapsed. Any redesign that keeps RMT must keep the partition key a function of an immutable column (for example derived from `slot`, or a coarser month bucket that the fix cannot cross).

## 1. MergeTree family engines and FINAL

| Feature | What it does | Version / 24.8 | Later LTS changes | Verdict for this table |
|---|---|---|---|---|
| MergeTree | Base sorted, partitioned, part-based engine [MT] | Ancient. YES | n/a | NO as-is. Dedup is relied on, so plain MT would need dedup elsewhere. |
| ReplacingMergeTree(ver) | Keeps the max-`ver` row per sorting key at merge time. Ties keep the last inserted [RMT] | Ancient. YES | 25.10: faster FINAL with `is_deleted` [CL25]. 26.9: FINAL on RMT up to 40% less CPU [CL26] | **USE** (keep). Required by the dedup contract. |
| RMT `is_deleted` | UInt8 delete marker. Needs `ver`. Rows are physically removed only with `allow_experimental_replacing_merge_with_cleanup` + `OPTIMIZE ... FINAL CLEANUP` or auto cleanup [RMT] | 23.2 per my knowledge, not re-verified (UNKNOWN). `clean_deleted_rows` deprecated in 24.1 [CL24] | 25.3: auto cleanup merges of whole partitions after a timeout (`enable_replacing_merge_with_cleanup_for_min_age_to_force_merge`), experimental [CL25] [SRC-M253] | **NO**. History is never deleted. |
| AggregatingMergeTree | Merges rows into aggregate states | Ancient. YES | n/a | NO for this raw table. Fine for side rollups via MV. |
| SummingMergeTree | Sums numeric columns per key | Ancient. YES | n/a | NO. Raw event rows. |
| CollapsingMergeTree / VersionedCollapsingMergeTree | Sign-based row cancellation | Ancient. YES | 25.8: lightweight updates fixed for Collapsing [CL25] | NO. Writers do not emit sign rows. |
| CoalescingMergeTree | Per-column "last non-null wins" upsert at merge [CMT] | **25.6+** only [CMT] [CL25] | n/a | NO. No partial-column updates here. |
| FINAL: `do_not_merge_across_partitions_select_final` | FINAL processes each partition independently [RMTG] | YES, default 0 in 24.8 [SRC-S248]. 23.12+ applies it automatically only when the partition key is a prefix of the sorting key [RMTG] | n/a | **USE** if any read uses FINAL. Our partition key is not a sort-key prefix, so set it explicitly. |
| FINAL: vertical FINAL (`enable_vertical_final`) | Marks duplicates as deleted instead of merging rows | 24.1 on by default [CL24]. 24.5 off, 24.6 fix. Default true in the 24.8 source [SRC-S248] | n/a | Keep the default. |
| FINAL: split intersecting / non-intersecting ranges | Only overlapping ranges go through the merge step | YES, both on by default in 24.8 [SRC-S248] | 24.x "MergeTree FINAL does not compare rows from same non-L0 part" [CL24]. 25.1 level-1 parts on insert with `optimize_on_insert` enable more FINAL shortcuts [CL25] | Keep the defaults. |
| FINAL reads the full sorting key | FINAL needs every ORDER BY column to dedup [RMTG] | YES | n/a | Design point: `signature` (29 GiB) is in ORDER BY, so every FINAL read pulls it. |
| FINAL + PREWHERE | PREWHERE is not applied with FINAL unless `optimize_move_to_prewhere_if_final` [RMTG] | YES, default 0 [SRC-S248] | n/a | MAYBE. Safe only for filters on sort-key columns (mint, slot). |

## 2. Partitioning, keys and granularity

| Feature | What it does | Version / 24.8 | Later changes | Verdict |
|---|---|---|---|---|
| PARTITION BY design | Partitions are the unit of merge, TTL drop and partition ops. Merges never cross partitions [MT] [RMTG] | YES | n/a | **USE coarser partitions** (month or week instead of day). 911 day partitions and their small parts are the root of the 9.3 M-row floor. Writer checks on `toYYYYMMDD(block_time) = D` still prune through the per-part minmax of the partition-key column (block_time). Caveat: with monthly partitions the newest month stays hot until 30 days after month end, which can put about 2 months on a 60 GB-free hot disk. Weekly is the safer compromise. |
| PRIMARY KEY separate from ORDER BY | PK must be a prefix of ORDER BY. Only PK columns go into primary.idx [MT] | YES | n/a | **USE** `PRIMARY KEY (mint, slot)` with `ORDER BY (mint, slot, signature, event_index)`. Dedup stays on the full ORDER BY. primary.idx no longer carries 88-char signatures. |
| `index_granularity` | Rows per granule, default 8192 [MT] [SRC-M248] | YES | 25.12: per-projection granularity via `WITH SETTINGS` [CL25] | **USE a smaller value** (1024 to 2048). The per-part floor drops from 8192 rows to 1024 to 2048. Marks and PK grow 4 to 8x but stay small (about 0.5 M granules for 492 M rows at 1024). |
| `index_granularity_bytes` (adaptive) | Caps granule bytes. Default 10 MiB. 0 disables adaptive granularity [SRC-M248] | YES | n/a | Keep the default. Rows are small, so granules are row-capped. Adaptive mode also writes the final mark that bounds the last granule [PK]. |
| `use_const_adaptive_granularity` | Constant granularity per part, so granularity can be compressed in memory [SRC-M253] | **Not in 24.8 source**. Present in 25.3 [SRC-M253] | 25.3 also has `enable_index_granularity_compression` (on) | NO. Memory is not the bottleneck. |
| Primary key in memory / `primary_key_lazy_load` | Loads PK on first use, not at startup [CL24] | 24.2, on by default. YES [SRC-M248] | 24.4 `SYSTEM UNLOAD PRIMARY KEY`. 24.7 unloads PK of outdated parts [CL24] | Keep the default. |
| `use_primary_key_cache` / `prewarm_primary_key_cache` | LRU cache for PK instead of keeping all PKs in memory [CL24] | **24.12+**. Not in 24.8 [SRC-M248] | In 25.3 and 25.8 [SRC-M253] | NO. The PK is small once signature is out of the PK. |
| `prewarm_mark_cache` | Loads marks into mark cache on insert, merge and startup [CL24] | **24.11+**. Not in 24.8 | 25.3 adds `columns_to_prewarm_mark_cache` [SRC-M253] | MAYBE after an upgrade. It avoids first-touch mark loads from blob for cold parts. |
| `primary_key_compress_block_size`, `compress_primary_key`, `primary_key_compression_codec` | Compression of primary.idx on disk [SRC-M248] | YES (65536, true, ZSTD(3)) | n/a | Keep the defaults. |
| `primary_key_ratio_of_unique_prefix_values_to_skip_suffix_columns` | Skips loading suffix PK columns when the prefix is nearly unique [SRC-M248] | YES, 0.9 | n/a | Keep the default. Irrelevant once PK = (mint, slot). |
| PK analysis: binary search vs generic exclusion | Binary search when the filter is on the first key column. Generic exclusion search for later key columns, which works best when predecessors have low cardinality [PK] | YES | 26.9: faster PK analysis for large IN sets [CL26] | Context. `mint = X` gets binary search. `owner IN (...)` cannot use the PK at all. |
| Why each part costs at least 1 granule | Explained in finding 1. The granule bounding X is read unless a skip index rejects it [PK] [SKIP] | n/a | n/a | Fix it with fewer parts, smaller granularity and a mint skip index (section 3). |

## 3. Data skipping indexes

| Feature | What it does | Version / 24.8 | Later changes | Verdict |
|---|---|---|---|---|
| GRANULARITY semantics | One index entry per N primary granules. Default 1 [MT] [SKIP] | YES | 25.5: skip index evaluation over many granules at once [CL25] | GRANULARITY 1 for mint. A large GRANULARITY gives about one entry per part, but the entry then covers every mint in the part and loses selectivity. |
| Can a skip index skip a whole part? | Yes, in effect. Skip indexes drop granules ("dropped 6102/6104 granules") and a part with all granules dropped is not read [SKIP] | YES | 26.8: skip-index substreams up to 1 MiB packed into one `skp_idx.packed` archive per part [CL26] | **USE** a mint index to kill the 1-granule-per-part floor. |
| `bloom_filter(fpr)` | Per-block bloom filter. Default fpr 0.025. Good for many discrete values [SKIP] | YES | 26.9: not chosen for `!=` / `NOT IN` conditions [CL26] | **USE on `mint`** (GRANULARITY 1). It only checks granules the PK already kept (about 1 to 2 per part), so evaluation is cheap. MAYBE on `from_owner` / `to_owner` for `owner IN (...)`: owners are not sort-correlated, so expect weak pruning. Test it. |
| `set(max_size)` | Exact distinct values per block. Empty (no skipping) if over the limit [SKIP] | YES | n/a | MAYBE on `mint`. Exact, but a granule of a mixed small part may exceed max_size. Bloom is safer. |
| `minmax` | Min and max per block. Cheapest index [SKIP] | YES | 25.3: `add_minmax_index_for_numeric_columns` / `_string_columns` auto-create [SRC-M253] | **USE on `slot`** (and optionally `block_time`) with a large GRANULARITY. Slot ranges then prune whole parts. The partition minmax covers only block_time. |
| `tokenbf_v1` / `ngrambf_v1` | Token and n-gram bloom filters. Now deprecated [MT] [SKIP] | YES | Deprecated in favour of `text` | NO. Exact-match workload. |
| `text` (full-text, inverted) | Per-part dictionary + posting lists. Supports `=` [TEXT] | Experimental `inverted`, renamed `full_text` in 24.5 [CL24]. Experimental in 24.8 (`allow_experimental_full_text_index`) [SRC-S248] | 25.5 renamed `gin`, 25.6 renamed `text`, 25.11 beta, **26.2 GA** [CL25] [TEXT] [REL262]. 26.3 LTS ships it GA [REL263] | MAYBE after an upgrade to 26.3/26.8 LTS: a posting-list index on owners for `owner IN (...)`. **Upgrade-gated.** NO on 24.8 (experimental). |
| `vector_similarity` | ANN index [MT] | Experimental in 24.8 [SRC-S248] | Beta 25.5/25.7, GA 25.8 [CL25] | NO. No vectors. |
| `use_skip_indexes_if_final` | Lets skip indexes run under FINAL [SRC-S248] | YES, **default 0 in 24.8** [SRC-S248] | 25.6: default 1, plus `use_skip_indexes_if_final_exact_mode` (default 1) [SRC-SCH258] [CL25] | **USE (set to 1)** for FINAL reads in 24.8. It is safe for a mint index because duplicates share mint (mint is in the dedup key). Exact mode is **upgrade-gated (25.6+)**. |
| `MATERIALIZE INDEX` | Builds the index on existing parts [SKIP] | YES | 25.3: `materialize_skip_indexes_on_merge` toggle [SRC-M253] | USE only if an index is added in place. On cold parts this is a mutation that rewrites on blob. A rebuild is cleaner. |
| Skip index evaluation cost | Every value is tested. Wasted where a value appears in most blocks [SKIP] | YES | 25.8+: `secondary_indices_enable_bulk_filtering` [SRC-S258]. About 25.9: `use_skip_indexes_on_data_read` (off) [CL25] | Low cost for mint (PK pre-filters). On blob, the index files are extra object reads per part. A cached disk helps (section 8). |

## 4. Projections

| Feature | What it does | Version / 24.8 | Later changes | Verdict |
|---|---|---|---|---|
| Normal (reordered) projection | Hidden per-part copy with its own ORDER BY. Kept in sync on insert [PROJ] | YES | 25.8: parallel replicas use projections [CL25] | MAYBE for owner-first lookups, for example `ORDER BY (to_owner, mint, slot)` with a column subset. Costs a second copy of those columns (owners about 14 GiB). |
| Aggregate projection | Pre-aggregates per part [PROJ] | YES | n/a | NO for the main reads. MAYBE for per-mint counters. |
| Projections with RMT: `deduplicate_merge_projection_mode` | `throw` (default) blocks projections on RMT. `drop` / `rebuild` allow them [APROJ] | **24.8**, default throw [SRC-M248] [SRC-SCH258] | n/a | Required if any projection is added: set `rebuild`. |
| `lightweight_mutation_projection_mode` | Behaviour of lightweight DELETE on projection tables [APROJ] | 24.7. **Query-level setting in 24.8** [SRC-S248]. MergeTree setting in 25.3 [SRC-M253] | n/a | NO. No deletes. |
| Projections + FINAL | Not supported with FINAL [MT] | YES (limitation) | n/a | Constraint. Any read that needs FINAL cannot use a projection. |
| `_part_offset` lightweight projection | Stores only the projection key + `_part_offset`. Reads go back to the base part [PROJ] | **25.5+** [PROJ] [CL25]. 25.8 forbids `_part_offset` in projections "until stabilized" [CL25] | 25.6: part-level pruning using several projections' PKs, no granule-level pruning yet [PROJ]. 25.11: usable as a secondary index [CL25]. Newer syntax `PROJECTION p INDEX col TYPE basic` [APROJ] [MT]. 26.8: `use_projection_index_in_read_pools` (experimental) [CL26] | MAYBE, **upgrade-gated**. This is the cheap owner index (owners + offset, no column copy). It is not usable on 25.8 LTS (forbidden). Target 26.3 or 26.8 LTS and re-check stability. |
| `optimize_use_projections` | Auto projection selection, on by default [PROJ] | YES [SRC-S248] | n/a | Keep the default. |
| Projections on cold storage | Projection parts live inside the parent part, so they move with it under TTL. This is my inference from the part-level design [PROJ] | YES | 25.11: fix for TTL-emptied parts with projections [CL25] | Neutral. Adds to blob bytes and object count. |
| Patch parts disable projections | Projections are not used while any patch parts exist [UPD] | 25.7+ | n/a | Reason to avoid lightweight UPDATE if projections are adopted. |

## 5. Part format, merges and limits

| Feature | What it does | Version / 24.8 | Later changes | Verdict |
|---|---|---|---|---|
| Wide vs compact parts | Compact = one file for all columns. Used below `min_bytes_for_wide_part` (10 MiB) or `min_rows_for_wide_part` (0) [MT] [SRC-M248] | YES | 25.5: compact format with per-substream marks. 25.8: `write_marks_for_substreams_in_compact_parts` on by default, and servers older than 25.5 cannot read the new parts [CL25] | Keep the defaults. **Upgrade note:** after 25.8, rollback to 24.8 is unsafe once new compact parts exist. |
| Packed / full-part storage (`min_bytes_for_full_part_storage`) | Whole part in one object | Present but "Only available in ClickHouse Cloud" [SRC-M248] | 26.8: packed skip-index archive (OSS) [CL26] | NO (Cloud only). |
| Sparse serialization (`ratio_of_defaults_for_sparse_serialization`) | Stores mostly-default columns sparsely. 0.9375 [SRC-M248] | YES | n/a | Automatic. Only `source = ''` might qualify. No action. |
| `max_bytes_to_merge_at_max_space_in_pool` | Max merged part size, 150 GiB [SRC-M248] | YES | n/a | Keep it, or lower it (for example 10 GiB) if hot-disk headroom for merges is a concern. |
| Merge selector algorithms | 24.8 has only the Simple selector (no setting) [SRC-M248]. 24.10 adds `Trivial` [CL24]. 25.3 adds `merge_selector_algorithm` (experimental, default SIMPLE), `merge_selector_base`, the small-parts-at-right heuristic [SRC-M253] | Partially | 25.10 / 25.12 heuristics that trade write amplification for fewer parts [CL25] | NO. Partition and TTL design fixes part count, not the selector. |
| `min_age_to_force_merge_seconds` + `min_age_to_force_merge_on_partition_only` | Forces merge of old ranges or whole partitions. Ignores the max-bytes limit unless `enable_max_bytes_limit_for_min_age_to_force_merge` [SRC-M253] [CL25] | YES (both, default off) [SRC-M248] | 24.12 fix for partition-only getting stuck [CL24] | **USE** on hot (for example 3600 s, partition-only). Each partition then collapses to one part before its TTL move. It does not act on cold parts (prefer_not_to_merge). |
| `max_parts_in_total`, `parts_to_delay_insert`, `parts_to_throw_insert` | 100000 / 1000 / 3000 (per partition) [SRC-M248] | YES | n/a | Keep. Not binding today. |
| `merge_with_ttl_timeout`, `merge_with_recompression_ttl_timeout` | Min interval between TTL delete / recompress merges, 4 h [SRC-M248] [TTL] | YES | n/a | Irrelevant. No delete TTL. Matters only if RECOMPRESS is used. |
| `number_of_free_entries_in_pool_to_lower_max_size_of_merge` (8), `..._execute_mutation` (20), `..._execute_optimize_entire_partition` (25) | Pool-pressure guards [SRC-M248] [SRC-MM] | YES | n/a | Note: OPTIMIZE of a whole partition needs 25 free pool slots, or it is refused while the pool is busy [SRC-MM]. |
| `OPTIMIZE TABLE ... PARTITION p FINAL` on object storage | Merges every part of the partition. Bypasses prefer_not_to_merge. Result reserved on the TTL destination or a later volume, so it is written to blob. Needs free space over sum_bytes x margin on the policy's max-unreserved disk [SRC-MM] [SRC-SMT] [SRC-MTD] | YES (24.8) | 25.12: TTL drop merges can run on cold volumes [CL25] | **USE** to compact the 2,841 cold parts per partition with no local disk. Cost: blob reads and writes of each partition once. Run it one partition at a time. |
| Vertical merges | Column-by-column merge. Activates at 11 or more non-PK columns or 131072 rows [SRC-M248] | YES | n/a | Our 8 non-PK columns mean horizontal merges. Memory stays bounded by `merge_max_block_size` (8192 rows). Fine. |
| `optimize_row_order` | Reorders rows within equal keys for compression [SRC-M248] | YES (off) | n/a | NO. ORDER BY is fully unique. |

## 6. Data types and codecs

| Feature | What it does | Version / 24.8 | Later changes | Verdict |
|---|---|---|---|---|
| FixedString(N) for raw keys | Fixed width, no length prefix | Ancient. YES | n/a | MAYBE for `signature` FixedString(64) and owners FixedString(32). Disk gain for signature is about zero (finding 4). Owners may gain some. Main gain is CPU, RAM and merge speed. Measure on staging first. |
| `base58Encode` / `base58Decode` / `tryBase58Decode` | Bitcoin-alphabet base58 [STR] | 22.7 / 22.7 / 22.10. YES [STR] | n/a | Enables a binary storage path with text on read. |
| ALIAS column | Not stored. Computed at read. Excluded from `SELECT *` by default [CREATE] | YES | n/a | MAYBE: `signature String ALIAS base58Encode(signature_bin)` keeps SELECTs unchanged. Limits: an ALIAS cannot be in ORDER BY (only stored columns sort), and `WHERE signature = 'x'` on the ALIAS gets no PK use. Writers must also change their INSERT column. |
| MATERIALIZED / EPHEMERAL | MATERIALIZED is computed and stored at insert. EPHEMERAL is not stored and only feeds other defaults [CREATE] | YES | n/a | MAYBE: `signature_txt String EPHEMERAL` + `signature_bin FixedString(64) DEFAULT base58Decode(signature_txt)` lets writers keep sending text. |
| LowCardinality | Dictionary-encoded strings | YES | n/a | Keep on kind / venue / source. NO for mint / owners (high cardinality). Mint is 0.15 GiB already. |
| Delta / DoubleDelta | Delta prep codecs (cannot be used alone) for numbers and dates [CODEC] | YES | n/a | MAYBE `slot CODEC(Delta, ZSTD)`: slot rises within each mint. 0.5 GiB today, small upside. |
| T64 | Crops unused high bits for integers [CODEC] | YES | n/a | MAYBE on `amount_raw` (2.1 GiB) and `event_index`. Test against plain ZSTD. |
| GCD | Divides by GCD. Prep codec for ints, decimals, dates [CODEC] | UNKNOWN version (docs give none). Believed 23.x. Verify on staging | n/a | NO. No common divisor expected. |
| Gorilla / FPC | Float codecs [CODEC] | YES | ALP is beta (`enable_alp_codec`) in newer docs [CODEC] | NO. No floats. |
| ZSTD(level) / LZ4HC | ZSTD 1 to 22, default 1. LZ4HC 1 to 12. Self-managed default is LZ4 [CODEC] [CREATE] | YES | n/a | **USE explicit `ZSTD(3)`** on owners and amount. The 1.4 ratio on random base58 suggests ZSTD is already the server default. If the server `<compression>` config is LZ4, explicit ZSTD is a large win. Check the server config. |
| Compression on cold tier | Parts are copied byte for byte. The codec is the one written at merge time. This is an inference; no doc states it | YES | n/a | Choose codecs before the TTL move. |
| TTL RECOMPRESS | Recompresses parts at a TTL age through a merge [MT] [TTL] | YES | n/a | MAYBE: `TTL block_time + 25 DAY RECOMPRESS CODEC(ZSTD(9))` while the part is still on hot. Recompress merges are not picked on the prefer_not_to_merge cold volume. Small gain, because signature is at entropy. |

## 7. TTL

| Feature | What it does | Version / 24.8 | Later changes | Verdict |
|---|---|---|---|---|
| `TTL ... TO VOLUME/DISK` | Moves parts when the TTL expires. A part's TTL is its max value [MT] [TTL] | YES | 25.6: Date32 / DateTime64 TTL expressions supported [CL25] | **USE** (keep). |
| `perform_ttl_move_on_insert` (volume option) | When true (the default), an insert of already-expired rows is written straight to the TTL destination [SRC-VOL] [SRC-MTD] | YES | n/a | **USE `false` on cold.** Stops backfill and late inserts from creating unmergeable parts on blob (finding 3). |
| `prefer_not_to_merge` | Merge selector ignores parts on that volume. Docs say "You should not use this setting" [MT] [SRC-MM] | YES | n/a | MAYBE drop it on a cached cold disk once parts are already big. Keep it if blob merge traffic is a cost concern. OPTIMIZE FINAL works regardless (finding 2). |
| RECOMPRESS / GROUP BY / WHERE / DELETE | Recompress, roll up (GROUP BY must be a PK prefix), conditional delete [MT] [TTL] | YES | 25.12 TTL column fixes [CL25] | DELETE and GROUP BY: **NO** (history kept). RECOMPRESS: MAYBE (section 6). |
| `ttl_only_drop_parts` | Delete TTL only drops whole parts [SRC-M248] | YES | 25.2: respected on MATERIALIZE TTL [CL25]. 26.x: fix for expired columns never cleared [CL26] | No effect here (no delete TTL). Harmless. |
| `materialize_ttl_after_modify` / `MATERIALIZE TTL` | Re-evaluates TTL on existing parts after ALTER [TTL] | YES | n/a | Use when a new TTL is set on the rebuilt table. |
| Moves vs merges ordering | No setting means "move only after merging". Moves run in the background move pool. Merged parts reserve on the TTL destination if expired [SRC-MTD] [SRC-SMT] | YES | n/a | Achieve it by design: `min_age_to_force_merge_*` on hot (merges well before 30 d) plus no TTL move on insert. |
| `ALTER TABLE ... MOVE PARTITION/PART TO DISK/VOLUME` | Manual move. Errors if a merge or move already took it [PARTN] | YES | n/a | **USE** as an alternative compaction path: move a cold partition to hot, let it merge, and TTL moves it back. Bounded by 60 GB free on hot. |
| Merge on cold | Background merges: no (prefer_not_to_merge). OPTIMIZE FINAL: yes, written to blob (finding 2) | YES | 25.12: TTL drop merges on cold [CL25] | See section 5. |

## 8. Storage policies, object storage, cache

| Feature | What it does | Version / 24.8 | Later changes | Verdict |
|---|---|---|---|---|
| Volume options: `move_factor` (0.1), `load_balancing`, `volume_priority`, `least_used_ttl_ms`, `max_data_part_size_bytes` [MT] | Free-space-driven moves, ordering, part size caps per volume | YES | n/a | Keep. Note: with big monthly or weekly parts, `move_factor` can push a live partition's big part to cold when hot fills. Size the hot disk or cap with `max_data_part_size_bytes`. |
| Azure Blob disk (`azure_blob_storage`) | Object storage disk with local metadata [STORE] | YES | 25.8: native Azure client lowers cold-query latency [CL25] | In use. |
| Metadata `plain` / `plain_rewritable` | Metadata in the bucket. plain_rewritable allows merges. Azure since 24.5 [STORE] [CL24] | YES | 25.12: own layout for plain_rewritable [CL25] | NO. Single node, local metadata is fine. Migration risk with no read win. |
| Filesystem cache disk (`type cache`) | Local cache in front of blob. `max_size`, `boundary_alignment` 4Mi, `max_file_segment_size` 32Mi, `background_download_threads` 5, `cache_on_write_operations` false [STORE] | YES | 25.6: SLRU default policy [CL25] | **USE the cached disk (`blob_cached`) in the new table's policy.** Skip-index and mark files on 2,800 cold parts are then served locally after first touch. |
| `enable_filesystem_cache` (query, default true) | Per-query cache use [STORE] | YES | n/a | Keep on. |
| `read_from_filesystem_cache_if_exists_otherwise_bypass_cache` | Passive mode: use hits, never fill [STORE] | YES | 25.3: bigger-buffer disabled in passive mode (merges) [CL25] | **USE** for backfill scans and OPTIMIZE runs, so they do not evict hot read data. |
| `cache_on_write_operations` / `enable_filesystem_cache_on_write_operations` | Write-through cache for INSERT and merges [STORE] | YES | n/a | MAYBE. Whether TTL moves populate the cache is UNKNOWN. Test it. |
| `force_read_through_cache_for_merges` | Merges read through cache [SRC-M248] [CL24] | YES (24.3+) | n/a | NO for blob compaction (would flush cache). |
| Zero-copy replication | Shares parts across replicas. "Not ready for production" [STORE] | YES (off) | n/a | NO. Single node. |
| `background_move_pool_size`, `background_pool_size` (server) | Threads for moves and merges [SRC-SS] | YES | n/a | Keep. Raise moves only if TTL moves lag. |

## 9. Mutations, virtual columns, statistics

| Feature | What it does | Version / 24.8 | Later changes | Verdict |
|---|---|---|---|---|
| Lightweight DELETE (`_row_exists` mask) | Marks rows deleted and removes them at merge [DEL] | GA 23.3 [REL233]. YES | 24.9: `DELETE ... IN PARTITION` [CL24]. 25.5: apply on the fly [CL25] | **NO**. History is never deleted. |
| Lightweight UPDATE (patch parts) | Writes patch parts applied at read and merged later [UPD] | **25.7+** [UPDFAQ]. Beta in 25.8 [CL25] | 26.8: patch part v2 format (backward incompatible) [CL26] | NO. Append-only data. It also disables projections and skip indexes on patched columns [UPD]. |
| `enable_block_number_column` / `enable_block_offset_column` | Persist `_block_number` / `_block_offset`. Needed for lightweight UPDATE [UPD] | Both present in 24.8 [SRC-M248]. Offset column added in 24.4 [CL24] | n/a | NO. |
| `_part_offset` virtual column | Row position in a part. Usable in PREWHERE since 24.3 [CL24] | YES | 25.5 projections (section 4) | Only relevant through projections. |
| Column statistics (`allow_experimental_statistics`, `allow_statistics_optimize`) | Per-column stats (tdigest, uniq, count_min, minmax/basic) for PREWHERE ordering and, later, part pruning [MT] [CL24] | Experimental since 23.11 [REL2311]. Experimental in 24.8 [SRC-S248] | 25.12: `allow_statistics_optimize` on by default (join ordering) [CL25]. Current docs: `use_statistics`, `use_statistics_for_part_pruning` default 1, version UNKNOWN [STATS]. 26.8: stats materialized on INSERT by default [CL26] | NO on 24.8. MAYBE after a 26.x upgrade: part pruning by slot / block_time stats (a minmax skip index does the same today). |
| Query condition cache | Caches per-part granule filter results per predicate [CL25] | **25.3+**, on by default 25.4 [SRC-SCH258] | 26.8: restored after lightweight DELETE [CL26] | MAYBE after an upgrade. Helps repeated identical writer checks. Little help for varied mints. |

## 10. Zero-downtime rebuild tooling

| Feature | What it does | Version / 24.8 | Verdict |
|---|---|---|---|
| `EXCHANGE TABLES a AND b` | Atomic swap of two table names. Atomic / Shared database only. Multi-pair is not atomic [EXCH] | YES | **USE** for cutover. Confirm `pulse` is an Atomic database. |
| `ATTACH PARTITION ... FROM`, `REPLACE PARTITION`, `MOVE PARTITION ... TO TABLE` | Copy or move parts between tables. Require the same structure, partition key, ORDER BY, primary key and storage policy. Index superset allowed [PARTN] | YES (24.6: attach from another disk by copy [CL24]) | NO for the rebuild itself, because changing partition key, PK or codecs breaks the "same" rule. **USE** them only for back-filling identical-schema staging tables into the new table. |
| `FREEZE PARTITION` | Hard-link snapshot under `shadow/` [PARTN] | YES | MAYBE. A cheap local safety net before cutover. Note the "no backups" adjudication. |
| INSERT SELECT block sizing: `min_insert_block_size_rows` (about 1 M), `min_insert_block_size_bytes` (about 256 MiB), `max_insert_block_size` [SRC-S248] [LOAD2] | Larger blocks give fewer, bigger initial parts. Set rows to 0 and size by bytes [LOAD2] | YES | **USE**: rows=0, bytes about 1 to 2 GiB uncompressed. |
| `max_insert_threads` (default 0 = serial) | Parallel INSERT SELECT [SRC-S248] [LOAD2] | YES | **USE 1 or 2**. Memory rule of thumb: peak ≈ 3 x block_bytes x threads [LOAD2]. Keep peak at or below about 6 GB under the 20 GB cap. |
| `optimize_on_insert` (default 1) | Applies the RMT merge to each inserted block [SRC-S248] | YES | Keep on. It dedups within each block for free. |
| `insert_deduplicate` + `non_replicated_deduplication_window=1000` | Block-hash insert dedup [SRC-S248] [SRC-M248] | YES | Keep. Retrying a failed INSERT SELECT block is safe. 25.12 adds `insert_select_deduplicate` [CL25]. |
| Where rebuilt parts land | Expired rows reserve on cold at insert when `perform_ttl_move_on_insert` is true [SRC-MTD] | YES | **Plan:** insert month by month (old months go straight to blob), then `OPTIMIZE TABLE new PARTITION m FINAL` per month. That merges on blob with no local staging. Alternative: set `perform_ttl_move_on_insert=false`, merge on hot, then let TTL move. That path is limited by 60 GB free (a 33 GiB month needs about 2x during its final merge). |

## Upgrade-gated wins (not available on 24.8)

| Win | Needs | Note |
|---|---|---|
| Exact-mode skip indexes under FINAL, on by default | 25.6+ (25.8 LTS) | On 24.8, set `use_skip_indexes_if_final=1` by hand. |
| `prewarm_mark_cache`, primary key cache | 24.11 / 24.12+ (25.3 LTS) | First-touch mark loads on cold parts. |
| Query condition cache | 25.3+ | Repeated writer checks. |
| Auto minmax indexes (`add_minmax_index_for_*`) | 25.3+ | Convenience only. A manual minmax index works on 24.8. |
| `_part_offset` projection index for owner lookups | 25.5+, but forbidden in 25.8. Secondary-index use 25.11+. Target 26.3 / 26.8 LTS | Biggest owner-lookup lever without copying columns. |
| Text index GA (posting lists, `=` / IN on owners) | 26.2+ (26.3 LTS) | Alternative owner index. |
| Statistics-based part pruning | 26.x (exact version UNKNOWN) | Overlaps with a minmax skip index. |
| Packed skip-index files per part | 26.8 LTS | Fewer blob objects per part. |
| FINAL CPU -40% on RMT, faster large-IN PK analysis | 26.9 | Not LTS. |
| Upgrade hazard | 25.8 writes compact parts that servers older than 25.5 cannot read [CL25] | No rollback to 24.8 after that. |

## Sources

- [MT] https://clickhouse.com/docs/engines/table-engines/mergetree-family/mergetree
- [RMT] https://clickhouse.com/docs/engines/table-engines/mergetree-family/replacingmergetree
- [RMTG] https://clickhouse.com/docs/guides/replacing-merge-tree
- [CMT] https://clickhouse.com/docs/engines/table-engines/mergetree-family/coalescingmergetree
- [PK] https://clickhouse.com/docs/guides/best-practices/sparse-primary-indexes
- [SKIP] https://clickhouse.com/docs/optimize/skipping-indexes
- [TEXT] https://clickhouse.com/docs/engines/table-engines/mergetree-family/textindexes
- [PROJ] https://clickhouse.com/docs/data-modeling/projections
- [APROJ] https://clickhouse.com/docs/sql-reference/statements/alter/projection
- [UPD] https://clickhouse.com/docs/sql-reference/statements/update
- [UPDFAQ] https://clickhouse.com/docs/resources/support-center/knowledge-base/general-faqs/updates.md
- [DEL] https://clickhouse.com/docs/sql-reference/statements/delete
- [CREATE] https://clickhouse.com/docs/sql-reference/statements/create/table
- [CODEC] https://clickhouse.com/docs/reference/statements/create/table/codec
- [STR] https://clickhouse.com/docs/reference/functions/regular-functions/string-functions.md
- [STORE] https://clickhouse.com/docs/operations/storing-data
- [TTL] https://clickhouse.com/docs/guides/developer/ttl
- [PARTN] https://clickhouse.com/docs/sql-reference/statements/alter/partition
- [EXCH] https://clickhouse.com/docs/sql-reference/statements/exchange
- [STATS] https://clickhouse.com/docs/reference/settings/session-settings/use-statistics.md
- [LOAD2] https://clickhouse.com/blog/supercharge-your-clickhouse-data-loads-part2
- [REL233] https://clickhouse.com/blog/clickhouse-release-23-03
- [REL2311] https://clickhouse.com/blog/clickhouse-release-23-11
- [REL262] https://clickhouse.com/blog/clickhouse-release-26-02
- [REL263] https://presentations.clickhouse.com/2026-release-26.3/ and https://aiven.io/blog/aiven-for-clickhouse-263-lts
- [CL24] https://clickhouse.com/docs/whats-new/changelog/2024
- [CL25] https://clickhouse.com/docs/whats-new/changelog/2025
- [CL26] https://clickhouse.com/docs/whats-new/changelog
- [SRC-M248] https://raw.githubusercontent.com/ClickHouse/ClickHouse/24.8/src/Storages/MergeTree/MergeTreeSettings.h
- [SRC-M253] https://raw.githubusercontent.com/ClickHouse/ClickHouse/25.3/src/Storages/MergeTree/MergeTreeSettings.cpp
- [SRC-S248] https://raw.githubusercontent.com/ClickHouse/ClickHouse/24.8/src/Core/Settings.h
- [SRC-S258] https://raw.githubusercontent.com/ClickHouse/ClickHouse/25.8/src/Core/Settings.cpp
- [SRC-SCH258] https://raw.githubusercontent.com/ClickHouse/ClickHouse/25.8/src/Core/SettingsChangesHistory.cpp
- [SRC-SS] https://raw.githubusercontent.com/ClickHouse/ClickHouse/24.8/src/Core/ServerSettings.h
- [SRC-MM] https://raw.githubusercontent.com/ClickHouse/ClickHouse/24.8/src/Storages/MergeTree/MergeTreeDataMergerMutator.cpp (lines about 346, 415, 549, 595)
- [SRC-SMT] https://raw.githubusercontent.com/ClickHouse/ClickHouse/24.8/src/Storages/StorageMergeTree.cpp (CurrentlyMergingPartsTagger, about line 420)
- [SRC-MTD] https://raw.githubusercontent.com/ClickHouse/ClickHouse/24.8/src/Storages/MergeTree/MergeTreeData.cpp (tryReserveSpacePreferringTTLRules)
- [SRC-PART] https://raw.githubusercontent.com/ClickHouse/ClickHouse/24.8/src/Storages/MergeTree/IMergeTreeDataPart.cpp (shallParticipateInMerges)
- [SRC-VOL] https://raw.githubusercontent.com/ClickHouse/ClickHouse/24.8/src/Disks/VolumeJBOD.cpp (perform_ttl_move_on_insert default true, prefer_not_to_merge)
