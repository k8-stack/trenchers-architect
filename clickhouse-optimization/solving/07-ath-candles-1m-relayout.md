# 07 ATH: rebuild pulse.candles_1m to month partitions, G 1024

Status: DESIGN ONLY, 2026-10-26. Nothing built. Code refs are at origin/dev `6eec4e45b` (crates/st-indexer/src unless named).
Target: `tables/candles_1m.md:105-149`. Precedent: mint_daily re-layout st#3337 (`mint_daily_relayout.rs`, runbook in docs/architecture/st-indexerd.md "`pulse.mint_daily` re-layout").

## 0. The answer

- Rebuild `pulse.candles_1m` beside itself as AMT, `PARTITION BY toYYYYMM(ts)`, ORDER BY (mint, ts), G 1024, X4 codecs, TTL 13 months.
- Switch with the mint_daily protocol: in the leader's Execute schema pass, before any writer starts. Copy row for row, check every day, `EXCHANGE TABLES`, then move late rows in with `MOVE PARTITION` (no view fires).
- Every day-partition writer becomes layout-agnostic first (PR 1). DROP PARTITION {day} becomes an exact lightweight DELETE of the day's ts range. Nothing moves to REPLACE PARTITION (it would lose live rows of the open month).
- ESTIMATE: ATH candle reads fall from ~61 G rows/day to ~4.5 G rows/day (~13x). Full fallbacks fall ~40-100x. The cost moves to repair DELETEs (~25x more read per DELETE, small in total).
- Four PRs. One blocking unknown: whether the two views that read FROM candles_1m follow the name across EXCHANGE (U1). Measured on ft-1 before PR 2 is written.

## 1. Measured today (prod, 2026-10-26)

- MEASURED `engine_full`: `AggregatingMergeTree PARTITION BY toYYYYMMDD(ts) ORDER BY (mint, ts) TTL ts + toIntervalDay(365) SETTINGS index_granularity = 8192, ttl_only_drop_parts = 1, non_replicated_deduplication_window = 1000`. ClickHouse 24.8.14.39.
- MEASURED system.parts: 728 active parts, 366 partitions, 106.5 M rows, 7.44 GiB. Data lives in 202606-202610 (2.4 GiB in 202610, 127 parts). Recent days hold 4-8 parts each.
- MEASURED dependents (system.tables.dependencies_table): `candles_1m_last_close_mv`, `candles_1m_day_high_mv`. Writer view: `candles_1m_mv` (0015_candles_1m.sql:60, TO pulse.candles_1m). `candles_1m_backfill_mv` is created per run (candle_backfill.rs:424-426), absent now.
- MEASURED system.disks: `default` 153.63 GiB free of 503.65 GiB.
- MEASURED query_log, last 24 h, reads of candles_1m (avg SelectedParts / SelectedMarks, p50 read_rows, total rows):

| kind (shape) | calls | parts | marks | p50 rows | rows/day |
|---|---|---|---|---|---|
| floor pruned round (ath_candle_floor) | 25,258 | 141 | 161 | 708 k | 24.5 G |
| floor full, max(h) (ath_candle_floor) | 193 | 731 | 9,939 | 78.7 M | 15.2 G |
| seed round (ath_seed) | 23,036 | 79 | 79 | 274 k | 11.2 G |
| floor full, clean (ath_candle_floor) | 1,088 | 688 | 1,246 | 7.37 M | 9.0 G |
| seed full, clean (ath_seed) | 234 | 648 | 648 | 3.86 M | 0.9 G |
| chart_1m (all) | 17,515 | 40 | 40 | 33 k | 5.0 G |

Marks are about equal to parts in the rounds: one 8,192-row granule per part per mint (evidence 44).

## 2. Writers and how each lands after the switch

| # | writer | today (path:line) | after (month layout) | cost, correctness |
|---|---|---|---|---|
| W1 | live cascade `candles_1m_mv` from candles_1s | 0015:60 | No change. Inserts land in the open month. | Fewer parts per insert at UTC midnight. More merge bytes per row (bigger partition), ESTIMATE up to 2x merge IO, measure on staging (U4). |
| W2 | 1m backfill: drop day, then day insert through `candles_1m_backfill_null` + `candles_1m_backfill_mv` | candle_backfill.rs:577-579 (`DROP PARTITION {day}`), :538 insert, leases :1180 run, :1200 day | `DELETE FROM pulse.candles_1m WHERE ts >= toDateTime(d) AND ts < toDateTime(d+86400) SETTINGS lightweight_deletes_sync = 2, max_execution_time = N` + the day marker. Same ledger order: `started`, delete, insert, `done`. | Exact: the delete removes exactly the day's rows, as the drop did. Crash-safe: the DELETE is idempotent, the ledger and leases are unchanged. Cost: a mutation over the month's parts that overlap the day (reads mint and ts of those parts) instead of a metadata drop. |
| W3 | 1m backfill probes | :583 `day_rows_sql` (system.parts, partition_id = day), :864 `rung_days_sql` (DISTINCT partition_id) | `day_rows_sql`: `SELECT count() FROM pulse.candles_1m WHERE ts in day`. `rung_days_sql`: `SELECT toUInt32(toYYYYMMDD(min(min_time))) FROM system.parts WHERE ... active` (oldest day, metadata only). | Exact. day_rows becomes a real read (one month's ts column, ESTIMATE under 40 MB). |
| W4 | candle repair: stage, check, delete + copy (st#3704, HANDOVER P1) | candle_repair.rs:776 `delete_sql` (mint IN + day ts range, sync = 2, owner fence), :1042 `publish_sql` (insert from stage), stage DDL 0184 | No SQL change. The stage tables keep day partitions (they are separate tables). | Exact as today. Per DELETE the mutation reads the month's overlapping parts, not the day's: ESTIMATE ~25x more mutation read, still seconds. MutatePart per DELETE falls (parts in the table 728 to ~40). |
| W5 | quote scale settle | quote_scale_repair/settle.rs:1087 `delete_range_sql("pulse.candles_1m", ...)` | No change (mint + range lightweight DELETE). | Same as W4. |
| W6 | day bound fill (`candles_1m_day_high`) | candle_day_high.rs:140 `fill_sql(partition_id)`: `_partition_id = '{id}'` | Fill per month id is still valid SQL (`_partition_id = '202610'`). Change: accept a 6-digit id, and carry a month marker (below). | One-time fill only (completion record done by identity, candle_fold.rs:137-155). No refill at the switch if the view and the bound table keep uuid and mtime (U1). |
| W7 | last close fill + refold | candle_last_close.rs:133 `fill_sql` (`_partition_id`, parses it as a day for `rebuild_marker`), :284 refold delete, :297 refold insert `_partition_id = '{day}'` | `refold_insert_sql`: `ts >= day AND ts < day+1` instead of `_partition_id = '{day}'`. `fill_sql`: on a month id, carry the month marker, not `rebuild_marker(202610)`. | Today on a month layout the refold would fold the WHOLE month into last_close: wrong scope (harmless for argMax, but 30x the read). Must change in PR 1. |
| W8 | pool candles | candle_pool.rs:1064 `DROP PARTITION {day}` | Not this table: the target is `pulse.pool_candles_1m/1s` (:692). No change. | n/a |
| W9 | test/fixture insert | st-wallet-tracker store/ch.rs:4101 | Test-only path. No change. | n/a |

The marker. `rebuild_marker(day)` (candle_backfill.rs:916) tells the backfill that a fold reads that day (`rebuild_marker_expr`, :922). A month-wide fill gets `/* candle_rebuild_month:YYYYMM */`, and the backfill's busy check matches the day marker OR its month marker. Pure change plus a test.

Rejected: REPLACE PARTITION of a month from a stage (C#14). The live cascade writes into the open month all the time, and late folds and repairs write into closed months. A REPLACE would drop every row that landed after the stage copy. A lightweight DELETE by exact day range is exact and keeps today's ledger and leases.

## 3. Readers that rely on day partitions

| reader | path:line | issue on month layout | change |
|---|---|---|---|
| ATH pruned rounds | ath_clean_pruned.rs:606 `read_ranges`, :923 `round_sql`, `part` at :945 | None. `part = toYYYYMMDD(ts)` is a logical day tag in the result, not a physical partition. Day ranges still prune (part minmax on ts). | Doc comment at :595-604 only. Optional later: merge listed days inside one month into one range. |
| ATH day bounds | ath_clean_pruned.rs:876 (`candles_1m_day_high`) | None (separate table, month partitions already). | None. |
| candle trust verifier | candle_trust.rs:1126 `rung_partitions_sql`, :1279 parses partition_id as a day | BREAKS SILENTLY: a 6-digit id fails `yyyymmdd_to_epoch_day`, the row is dropped, M1 days vanish from the verifier. | For candles_1m on a month layout: `SELECT DISTINCT toUInt32(toYYYYMMDD(ts)) FROM pulse.candles_1m` (ts column only, ~117 MiB compressed today). Unknown cadence (U6). |
| candle repair rung probe | candle_repair.rs:1465 `rung_partitions_sql(day)` | Same: `partition_id = '{day}'` never matches, so the 1m rung always looks empty (message at :4039). | For candles_1m: `SELECT 1 FROM pulse.candles_1m WHERE ts in day LIMIT 1`. |
| fold fill partitions | candle_fold.rs:98 `PARTITIONS_SQL` | Lists month ids; fine with W6/W7. | None beyond W6/W7. |
| candle parity lane | candle_parity.rs:142 `toYYYYMMDD(ts) = {day}` on candles_1m, sharded by mint hash | Correct; reads the month's overlapping parts. | None (cost note, ~16-40 reads/day). |
| history integrity | history_integrity.rs:415 whole-day candles_1m drift | Correct; reads more. `HOT_COLD_TABLES` (:76) excludes candles_1m. | None. |
| chart reads (issue 8 lane, 1m rung) | terminal/candles.rs chart_1m shapes | None: ts windows. Gains from G 1024. st#3961 `day_prune.rs` names the mint's candle days; still correct, its gain shrinks. | None. |

Every changed probe reads the layout once from `system.tables.engine_full` (a `layout_of` like mint_daily_relayout.rs), so the code works on both layouts. Fresh environments keep 0015's day layout until switched.

## 4. Copy + swap procedure (PR 2, `candles_1m_relayout.rs`, flag `CH_CANDLES_1M_RELAYOUT`, off)

Runs in the leader's Execute schema pass, after the candles DDL and before the trade writer, candle backfill, repair, parity, pool, settle and folds start. With no writer running on this process, writes during the copy can only come from a late old leader; the steps are exact against that too.

1. Refuse (`busy`, retried next takeover) unless: no non-SELECT statement names candles_1s/candles_1m, no `INSERT INTO pulse.trades` runs, no candles_1m mutation is pending, `candles_1m_backfill_mv` is absent, and the Redis lease `candle_backfill:run` is free. Take that lease for the whole switch (blocks the backfill walk on any process).
2. `CREATE TABLE pulse.candles_1m_relayout_next` with the live column list and the target layout. Codecs per X4: mint ZSTD(1); ts Delta, ZSTD(1); open/close states ZSTD(1); high/low Gorilla, ZSTD(1); vol_* ZSTD(1); count sums T64, ZSTD(1). `PARTITION BY toYYYYMM(ts) ORDER BY (mint, ts) TTL ts + INTERVAL 13 MONTH SETTINGS index_granularity = 1024, ttl_only_drop_parts = 1, non_replicated_deduplication_window = 10000`. Add `INDEX ts_mm ts TYPE minmax GRANULARITY 1` (ESTIMATE under 1 MB; keeps whole-day scans near day size, measure in rehearsal, drop it if it does not help). COMMENT = marker `candles_1m_relayout v1 src=<live uuid> block=0`. Merges held.
3. `SYSTEM STOP MERGES pulse.candles_1m`.
4. Snapshot S = active parts, B = their max block number, written into the marker.
5. Copy per month m: `INSERT INTO next SELECT * FROM pulse.candles_1m WHERE _part IN S AND toYYYYMM(ts) = m SETTINGS optimize_on_insert = 0, max_threads = 2` (states copy as-is, same types). Check every part of S is still active.
6. Verify per day, S against the copy: row count and the wrapping sum of a hash of every stored row (key, simple columns, each state finalized on its own, as mint_daily step 6). Any difference, or a candles_1m mutation numbered above B, aborts before the exchange.
7. `EXCHANGE TABLES pulse.candles_1m AND pulse.candles_1m_relayout_next`. `candles_1m_mv` and the backfill view resolve TO by name (MEASURED for mint_daily on 24.8). Then check U1 from metadata (no test insert in prod): `dependencies_table` of the new `candles_1m` must list both views. If not, `DETACH TABLE` + `ATTACH TABLE` each of the two views (keeps uuid) while no writer runs, and re-check. Either way record the views' uuid and mtime before and after; a change fails the pass (it would refill and double `n_rows`).
8. Start the new table's merges. Late rows D = old-table parts above B. Copy D into a scratch table `candles_1m_relayout_late` (same DDL as next, no views), then `ALTER TABLE pulse.candles_1m_relayout_late MOVE PARTITION ID '<m>' TO TABLE pulse.candles_1m` per month. MOVE fires no view (U2), so D is not folded twice into day_high/last_close (it was folded when it first landed). A retry finds the scratch empty: idempotent. Marker gets `late=done`.
9. `RENAME TABLE pulse.candles_1m_relayout_next TO pulse.candles_1m_prev_day8192`; start its merges. Release the lease. Kept until Anand's go.

Guard (as mint_daily): next or late table present with the marker = half-finished switch; the pass fails, no candle writer starts, alert `ClickHouseCandles1mRelayoutUnfinished`, runbook names the manual finish.

Rollback. Before step 7: drop next and the scratch, start merges. After step 7: the reverse protocol by hand with ingest stopped (create a day-layout table, copy, verify, exchange), never from the kept table alone: it lacks every row written since the switch. Readers work on both layouts, so no code revert is needed.

Disk. MEASURED 153.63 GiB free. Need ~6-7.5 GiB for the copy (codecs ~59 B/row, ESTIMATE 6 GiB) plus the kept 7.44 GiB until dropped. Headroom ~140 GiB. There is no CH backup; the kept table is the backup.

Time. U3: copy of 106.5 M AMT rows. ESTIMATE 2-5 min, during which the new leader's ingest waits (it resumes from slot after). Measure on staging and ft-1. Over ~5 min: Anand picks a quiet window.

Anand's hand steps:
1. Go for the ft-1 rehearsal (U1-U5).
2. Go to set `CH_CANDLES_1M_RELAYOUT=1` in k8s/staging, then roll st-indexerd; read the equality line.
3. Go and window for production: flag on in k8s/frankfurt, roll st-indexerd (one takeover). Check the logged per-day equality and `st_indexer_candles_1m_layout{layout="month1024"} = 1`.
4. After ~7 days clean: go to drop `pulse.candles_1m_prev_day8192` (7.44 GiB, irreversible).

## 5. Before and after (ESTIMATE unless marked)

Model: rows ≈ (parts touched x 1 granule + token bars / 1,024) x 1,024. Parts touched = parts of the months the token's ranges span, after per-part ts minmax pruning. Assumed steady state (U4): closed month ~3 parts, open month ~8-15.

| read kind | today MEASURED parts / marks / p50 rows | after parts / marks / rows per call | rows/day today to after |
|---|---|---|---|
| floor pruned round (~13 mints) | 141 / 161 / 708 k | ~90 / ~110 / ~110 k | 24.5 G to ~2.8 G |
| seed round | 79 / 79 / 274 k | ~50 / ~55 / ~55 k | 11.2 G to ~1.3 G |
| floor full, max(h) | 731 / 9,939 / 78.7 M | ~60 / ~780 / ~0.8 M | 15.2 G to ~0.15 G |
| floor full, clean | 688 / 1,246 / 7.37 M | ~60 / ~150 / ~0.2 M | 9.0 G to ~0.2 G |
| seed full, clean | 648 / 648 / 3.86 M | ~60 / ~60 / ~60 k | 0.9 G to ~0.015 G |
| chart_1m short window (11.8 k calls) | 6 / 6 / 24.6 k | ~6-10 / ~8 / ~8 k | 2-3x less |
| chart_1m 28-day window (4.5 k calls) | 138 / 138 / 1.02 M | ~20 / ~25 / ~25 k | ~40x less |
| ATH total | | | ~61 G to ~4.5 G rows/day; ~3.3 TB to ~0.25 TB |

Costs that rise (ESTIMATE): each repair or backfill DELETE reads the month's overlapping parts (October: up to 33 M rows of mint + ts) instead of the day's ~1.3 M; ~370 per day (287 DELETE + 81 DROP, candles_1m.md:105). Whole-day scans (trust 16/day, parity, repair checks 41/day) read up to a month without the ts minmax index, near the day with it. Both are small next to the ATH saving. MutatePart/day ESTIMATE 182 k to ~15 k.

## 6. PRs (one phase = one PR to dev)

1. **PR 1, layout-agnostic writers and probes** (sonnet). DONE: st#4000, merged dev 2026-10-26 13:50Z (head 39300f95e); its real-CH test has not run yet (task-ci skips ignored tests); the repair publish_sql real-CH test moves to PR 2. `candles_1m_layout` helper; W2 DELETE instead of DROP on month layout; W3 probes; W6/W7 month ids, month marker, refold by ts range; candle_trust and candle_repair probes; doc comment at ath_clean_pruned.rs:595. Tests: pure SQL tests for both layouts (each changed fn); marker test (backfill busy on a month fill); a CI ClickHouse test that builds a month-layout candles_1m, rebuilds one day (rows before = rows after, no other day touched), runs a repair delete + publish, and checks trust lists the days. Ships no behaviour change on the day layout.
2. **PR 2, the switch** (opus), behind `CH_CANDLES_1M_RELAYOUT` off. `candles_1m_relayout.rs` + guard + metrics + alert + runbook. Tests: pure (layout parse, marker, step resume table); CI ClickHouse: full switch with a concurrent insert after B (lands once), a DELETE after B (aborts), a crash at each step (resume or refuse, never a lost or doubled row), the two views fire after the exchange and `n_rows` in day_high is not doubled, MOVE leaves the scratch empty.
3. **PR 3, flag on in staging, then prod** (k8s yaml only, two small PRs or one per env). Hand steps 2-3.
4. **PR 4, cleanup** after the prod switch: remove flag and switch body, keep the guard and kept-table drop (as TRE-6190 cleanup); optional closed-month `OPTIMIZE PARTITION FINAL` once per month (~0.4 GiB rewrite) if U4 shows many parts in closed months.

## 7. Open work from other sessions (read only, not touched)

| item | touches | conflict | order |
|---|---|---|---|
| st#3704, #3705, #3706, #3707 | candle_repair, parity, metrics | Merged in dev. PR 1 builds on them. | done |
| st#3708 (open) complete_to, gap_queue | no partition logic | none | any |
| st#3837 (open) pool switcher | candle_backfill.rs, candle_pool.rs | text conflict in candle_backfill.rs | merge before PR 1, rebase PR 1 |
| st#3961 (open) chart day_prune | terminal/candles.rs, day_prune.rs | none in code; gain shrinks after the switch | before or after; note in its PR |
| st#3962, #3959 (open) chart ring / labels | terminal/candles.rs | none | any |
| st#3949 (open) transfers month layout | history_integrity.rs | different lines; same protocol pattern | before PR 1 (reuse its helper if generic) |
| st#3743 (open) ATH exec price | ath_* (not ath_clean_pruned) | none expected | any |
| issue 8 (`08-chart-1s-reads.md`) | candles_1s / candles_usd_1s, F3 fence | none: those tables keep day partitions (X5) | any |
| issue 12 (`12-candle-repair-reads.md`, discussion mode) | candle_repair reads, C#14 idea | its REPLACE-month idea is rejected here; its read redesign must assume month layout for candles_1m | design after this doc |
| candles HANDOVER P2 (K1, K3 data restores) | candle_repair runs | must not run during the switch (schema pass prevents it) | before or after the switch |

## 8. Unknowns (block PR 2 until measured on ft-1)

- U1: after `EXCHANGE TABLES` on 24.8, do `candles_1m_day_high_mv` and `candles_1m_last_close_mv` fire on inserts into the new `candles_1m`? Do their uuid and metadata_modification_time stay? (Fold identity, candle_fold.rs:60-75.)
- U2: does `MOVE PARTITION TO TABLE` fire views on the destination? (INFERRED no.)
- U3: copy time of 106.5 M rows (ingest wait at takeover).
- U4: steady-state parts per open and closed month; merge IO versus today.
- U5: lightweight DELETE time on month parts, and its effect on merges.
- U6: how often candle_trust lists rung days (cost of the DISTINCT ts read).
