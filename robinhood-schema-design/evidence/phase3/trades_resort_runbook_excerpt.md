### 3.3 Timing model for prod (MODEL from §3.4)

ft-1 moved 200.7 M rows / 32.7 GiB at 190 k rows/s (copy) and 380 k rows/s
(merge), I/O-bound on a 60 MiB/s disk with 2 cores. Prod's P20 (2,300 IOPS /
150 MiB/s) and 4 cores lift both ceilings, but the model below uses ft-1's
rates unscaled, so it is an upper bound on the hot set and a floor on the
cold set (Blob reads are slower than local):

| set | rows | on disk | copy (190 k rows/s) | merge (380 k rows/s) | extra for the tier | estimate |
|---|---|---|---|---|---|---|
| hot, 45 partitions | 691 M | 109 GiB | 61 min | 30 min | verification ~10 min | **~1 h 40** |
| cold, 451 partitions | 870 M | 138 GiB | 76 min | 38 min | read from Blob through the 150 GiB cache (1,365 GETs of ~100 MiB), then 451 `MOVE PARTITION` uploads of ~0.2 GiB each | **~3-4 h** |
| total | 1.56 B | 248 GiB | | | | **~5-6 h**: the 4-h window in the architecture doc is short; book 8 h |

Peak extra local disk: the whole new hot set (~70 GiB after the measured
−38 %) plus at most two cold partitions in flight (~1 GiB) plus
`move_factor`'s 50 GiB: **≥ 150 GiB free is the right precondition**, and it
holds today (296 GiB).

### 3.4 Measured on ft-1 (MEASURED, 2026-09-19 22:36-23:20 UTC)

All 24 partitions, oldest first, one `INSERT ... SELECT` + one `OPTIMIZE ...
FINAL` each, `max_threads = 2`, live writer never paused (guard armed, zero
pauses). Ten partitions under 1,400 rows are omitted from the table (each
< 4 s wall, 1 part, exact). CPU seconds are the statement's own
`OSCPUVirtualTimeMicroseconds`; merge time and merge memory are from
`system.part_log`; the writer columns are `pulse.trades` inserts that
finished inside the partition's wall window.

| partition | rows in | rows out | copy s | copy CPU s | copy peak MiB | merge s | merge peak MiB | wall s | old MiB | new MiB | writer inserts | writer p95 ms | writer max ms | longest gap s |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 20260907 | 5,417,305 | 5,417,305 | 31.5 | 17 | 818 | 10.8 | 62 | 40 | 888 | 546 | 17 | 117 | 232 | 5 |
| 20260908 | 17,407,760 | 17,407,760 | 108.6 | 54.6 | 854 | 55.5 | 63 | 141 | 2,767 | 1,689 | 38 | 144 | 326 | 6 |
| 20260909 | 19,583,179 | 19,583,179 | 125.4 | 61.5 | 865 | 57.4 | 68 | 153 | 3,060 | 1,893 | 42 | 131 | 193 | 5 |
| 20260910 | 18,974,238 | 18,974,238 | 91.2 | 56.6 | 869 | 41.9 | 63 | 118 | 2,982 | 1,848 | 32 | 116 | 179 | 6 |
| 20260911 | 19,339,852 | 19,339,852 | 98.6 | 57.7 | 878 | 50.2 | 68 | 127 | 3,084 | 1,885 | 35 | 94 | 128 | 5 |
| 20260912 | 18,542,528 | 18,542,528 | 86.8 | 55.4 | 990 | 45.4 | 63 | 117 | 2,948 | 1,819 | 32 | 112 | 144 | 5 |
| 20260913 | 18,777,882 | 18,777,882 | 119.8 | 58.6 | 989 | 25.1 | 57 | 145 | 3,014 | 1,829 | 7* | 388 | 521 | 5 |
| 20260914 | 19,386,988 | 19,386,988 | 91.3 | 57.9 | 993 | 48.5 | 63 | 122 | 3,134 | 1,886 | 32 | 126 | 169 | 6 |
| 20260915 | 18,311,118 | 18,311,118 | 88.1 | 54.1 | 861 | 43.1 | 63 | 117 | 2,969 | 1,804 | 30 | 117 | 150 | 5 |
| 20260916 | 17,359,996 | 17,359,996 | 93.6 | 52.6 | 856 | 69.3 | 63 | 135 | 2,866 | 1,769 | 35 | 238 | 748 | 6 |
| 20260917 | 8,213,069 | 8,213,069 | 34.2 | 24.8 | 822 | 16.0 | 63 | 48 | 1,355 | 842 | 14 | 265 | 631 | 5 |
| 20260918 | 4,811,821 | 4,811,821 | 19.4 | 14.4 | 805 | 9.6 | 62 | 31 | 857 | 566 | 8 | 61 | 63 | 5 |
| 20260919 (live) | 15,871,219 | 15,765,069** | 62.4 | 48.6 | 871 | 52.3 | 74 | 93 | 2,805 | 1,762 | 24 | 509 | 619 | 5 |
| **total (24)** | **200,715,589** | **200,590,315** | 1,051 | 614 | | 525 | | **1,391** | **32,730** | **20,140** | | | | |

\* 20260913's copy lost its kubectl stream mid-INSERT (the server finished
the statement; the loop waited for it and verified the row count before the
`OPTIMIZE`); the writer window counts only the merge. \*\* today's partition:
15,871,219 physical rows held 15,788,016 distinct `(signature, event_index)`
keys of which 171 map to TWO mints (§9.3); the copy landed 15,765,069 rows =
distinct full keys `(mint, slot, signature, event_index)` after `FINAL`. Every
other partition: rows out = distinct keys, `keys_with_two_mints` = 0
(20260907 additionally has 875 keys whose two rows sit in two different
slots: distinct under both layouts, kept by both).

What the numbers say:

- **Throughput**: 190 k rows/s copy, 60 MiB/s of old bytes read per big
  partition, i.e. the E10 StandardSSD's sustained ceiling on the tenant, not
  ClickHouse. The merge adds ~45 % of the copy's wall time. Whole table:
  200.7 M rows in 26 min of statement time (1,391 s wall including the
  verification queries between partitions).
- **Memory**: the INSERT SELECT peaks at 0.8-1.0 GiB (one block of
  `max_insert_block_size` rows sorted by the new key); the merge at 57-74
  MiB. Neither approaches the 2 GiB per-query cap; the server stayed under
  its 7 GB cap throughout (pod cgroup 6.1 GiB avg / 7.5 GiB max including
  page cache; CPU ~1.0 core avg of the 2-core limit).
- **The writer did not notice**: per-window insert p95 94-388 ms (pre-run
  p95 103 ms; the guard threshold of 1,500 ms was never reached), worst
  single insert 748 ms, longest gap between inserts 6 s against the writer's
  5 s flush cadence. The one visible cost is the writer's p95 rising ~2-4x
  during the merge of the partition it is writing into (20260913, 20260919).
- **Size**: 32.7 GiB → 20.1 GiB on disk, **−38.5 %**, from the sort (mint,
  trader, event_index compress far better clustered) plus ZSTD(1) on
  `signature` and `trader`; `slot` and `block_time` lose their DoubleDelta
  advantage but are small.

---

## 5. What it buys, measured

Three instruments, all on ft-1, all MEASURED from `system.query_log`
(`read_rows`, `read_bytes`, `SelectedParts`, `SelectedMarks`, durations);
nothing estimated by a client.

### 5.1 Same-moment A/B replay (2026-09-19 23:35-23:44 UTC, both tables attached)

Every `pulse.trades` statement of benchmark workload `wl-2026-09-19` (17
shapes × today / week / old mint buckets, 16-17 statements each, the
UNBOUNDED text of build 0581ec6b7 so the layout alone is measured) plus one
pro-trader classify and the slot-keyed / trader-keyed shapes from the live
log, replayed once against the slot-first table and once against the
mint-first table, ten minutes after the swap, with the live writer running.
Concurrency 1, `max_threads` 2. Rows and bytes are per query (averages);
latency is p50 / p95 in ms. `rows ×` = old ÷ new.

| shape (bucket) | rows old | rows new | rows × | MiB old → new | parts old → new | marks old → new | p50 old → new | p95 old → new |
|---|---|---|---|---|---|---|---|---|
| A1 coverage probe (old) | 2,291,604 | 109,024 | **21** | 116 → 5.6 | 31 → 19 | 311 → 19 | 89 → 22 | 133 → 61 |
| A1 coverage probe (today) | 1,948,965 | 108,393 | 18 | 99 → 5.5 | 29 → 18 | 265 → 18 | 91 → 22 | 158 → 64 |
| A1 coverage probe (week) | 2,320,853 | 109,682 | 21 | 119 → 5.6 | 31 → 17 | 316 → 17 | 84 → 17 | 128 → 41 |
| A3 counters rebuild (old) | 2,199,378 | 112,244 | 20 | 117 → 9.3 | 31 → 17 | 298 → 17 | 148 → 62 | 282 → 562* |
| A3 counters rebuild (today) | 2,539,129 | 112,814 | 23 | 187 → 6.9 | 33 → 19 | 344 → 19 | 121 → 35 | 2,659 → 740 |
| A3 counters rebuild (week) | 3,456,884 | 109,486 | 32 | 304 → 7.4 | 33 → 15 | 467 → 16 | 153 → 49 | 4,417 → 106 |
| A4 exec fees (old) | 2,218,299 | 108,993 | 20 | 119 → 6.2 | 32 → 18 | 300 → 18 | 110 → 27 | 214 → 72 |
| A4 exec fees (today) | 2,040,119 | 109,131 | 19 | 109 → 6.3 | 31 → 17 | 277 → 17 | 93 → 41 | 186 → 92 |
| A4 exec fees (week) | 2,189,437 | 108,745 | 20 | 130 → 6.2 | 30 → 17 | 297 → 18 | 91 → 30 | 428 → 47 |
| A9 ATH seed `max(price)` (old) | 33,471,440 | 132,855 | **252** | 2,235 → 8.9 | 50 → 18 | 4,544 → 21 | 144 → 51 | **28,500 → 121** |
| A9 ATH seed (today) | 2,054,179 | 107,863 | 19 | 105 → 5.6 | 31 → 16 | 280 → 16 | 123 → 22 | 193 → 87 |
| A9 ATH seed (week) | 7,418,816 | 113,359 | 65 | 473 → 6.2 | 34 → 18 | 1,004 → 18 | 166 → 33 | 5,202 → 55 |
| C1 top traders, unbounded (old) | 2,617,176 | 108,781 | 24 | 187 → 12.5 | 31 → 16 | 357 → 17 | 106 → 72 | 432 → 119 |
| C1 top traders (today) | 2,234,481 | 109,980 | 20 | 128 → 12.0 | 32 → 18 | 306 → 18 | 80 → 49 | 224 → 100 |
| C1 top traders (week) | 2,106,303 | 108,548 | 19 | 115 → 11.5 | 31 → 17 | 286 → 17 | 85 → 47 | 155 → 79 |
| C2 top traders 7 d (old) | 1,061,586 | 66,048 | 16 | 73 → 7.1 | 18 → 8 | 144 → 8 | 49 → 30 | 202 → 64 |
| C2 top traders 7 d (today) | 1,201,144 | 66,981 | 18 | 83 → 7.6 | 19 → 8 | 162 → 8 | 55 → 34 | 135 → 85 |
| C2 top traders 7 d (week) | 1,104,635 | 66,017 | 17 | 72 → 7.4 | 19 → 8 | 149 → 8 | 50 → 35 | 106 → 89 |
| C3 search card metrics `mint IN` (old) | 2,606,405 | 109,369 | 24 | 188 → 8.3 | 32 → 17 | 355 → 17 | 127 → 61 | 557 → 139 |
| C3 search card metrics (today) | 2,163,291 | 109,260 | 20 | 135 → 7.3 | 32 → 19 | 295 → 19 | 83 → 54 | 129 → 100 |
| C3 search card metrics (week) | 2,106,303 | 108,548 | 19 | 130 → 7.0 | 31 → 17 | 286 → 17 | 98 → 56 | 251 → 100 |
| C4 tape 72 h (old) | 480,167 | 33,254 | 14 | 49 → 2.2 | 7 → 4 | 64 → 4 | 24 → 21 | 360 → 60 |
| C4 tape (today) | 490,677 | 34,213 | 14 | 46 → 3.5 | 7 → 4 | 65 → 4 | 39 → 36 | 148 → 501* |
| C4 tape (week) | 332,823 | 33,249 | 10 | 24 → 2.0 | 7 → 4 | 44 → 4 | 26 → 21 | 130 → 130 |
| C5 candles from raw (old) | 818,413 | 34,122 | 24 | 40 → 2.7 | 9 → 5 | 110 → 5 | 19 → 25 | 156 → 55 |
| C5 candles from raw (today) | 217,488 | 9,003 | 24 | 6.0 → 0.8 | 2 → 1 | 29 → 1 | 17 → 22 | 67 → 54 |
| C5 candles from raw (week) | 2,850,586 | 32,129 | **89** | 138 → 2.0 | 9 → 4 | 383 → 4 | 36 → 28 | 643 → 57 |
| C8 marks (old / today / week) | 255 k / 342 k / 155 k | 8.7 k / 9.6 k / 8.2 k | 29 / 36 / 19 | 18 → 0.6 / 22 → 1.5 / 7 → 0.5 | 3 → 1 | 34-45 → 1 | 18-27 → 18-25 | 230 → 54 / 88 → 62 / 54 → 36 |
| F6 window stats (old / today / week) | 473 k / 3,109 k / 545 k | 9.7 k / 18.7 k / 9.2 k | 49 / 167 / 60 | 22 → 1.4 / 71 → 1.5 / 33 → 1.4 | 1-2 → 1 | 64-412 → 1-2 | 44-106 → 22-30 | 151 → 88 / 285 → 460* / 192 → 51 |
| F7 busiest hour (old / today / week) | 1,712 k / 2,167 k / 2,975 k | 18.4 k / 25.5 k / 20.7 k | 93 / 85 / 144 | 65 → 1.0 / 57 → 1.2 / 106 → 1.0 | 4-7 → 2 | 229-396 → 2-3 | 35-69 → 7-10 | 156 → 156 / 186 → 286* / 294 → 105 |
| F7 newest by `mint IN` (today / week) | 65 k / 64 k | 54 k / 58 k | 1.2 / 1.1 | 1.9 → 3.2 / 1.5 → 3.4 | 1-2 → 1 | 8 → 7 | 6 → 7 / 12 → 7 | 14 → 30 / 21 → 10 |

\* p95 over 16-17 samples with the live writer and its merges running on
two cores; the p50 and the rows / bytes / marks columns are the stable
signal (benchmark README §4: judge work first).

Reading:

- **Every mint-keyed shape reads 14-250x fewer rows and 15-250x fewer
  bytes.** The new cost is ~108-113 k rows for a single-mint read whatever
  the mint's age: ONE granule (8,192 rows) per part that the query's
  partitions touch (16-19 parts, `marks_new` = `parts_new`), exactly the
  architecture doc's model (§6.3). On the old table the same read was the
  bloom filter's false-positive floor (~2 M rows, 265-467 marks) plus the
  mint's real rows for old mints (A9 old: 33 M rows, 4,544 marks).
- **The deadline kills are gone**: the A3 counters bucket that timed out
  2 of 16 old-mint statements at its 15 s deadline on the old table timed
  out 0 on the new; the A9 ATH seed p95 fell from 28.5 s to 121 ms.
- **Parts touched fell too** (31-50 → 16-19) because the copy left one part
  per partition; that is the compaction effect, and it is why prod compacts
  the cold tier in the same pass.
- The per-mint floor will fall further as the table settles: a granule is
  8,192 rows, so a mint with 300 rows still costs 8,192 per part; with
  `index_granularity` lowered or the parts merged across days it drops
  again. Not done here; the win is already ~20x.

### 5.2 Live traffic, same instrument, before and after

`system.query_log` on the deployed build (540174f9f, Phase 1-2 bounds ON),
per shape × mint age (`ops.v_ch_benchmark_mints`), excluding benchmark and
replay traffic. Before: 15:30-21:40 UTC (6 h 10 min). After: 23:31-23:51
UTC (the first 20 min on the mint-first table).

| shape (bucket) | calls before → after | rows avg before → after | rows × | p50 ms | p95 ms | errors before → after |
|---|---|---|---|---|---|---|
| A1 coverage (today) | 11,126 → 418 | 1,895,105 → 108,273 | 17.5 | 103 → 27 | 404 → 198 | 6 → 0 |
| A3 counters (old) | 2,142 → 43 | 6,976,068 → 134,164 | **52** | 210 → 181 | **12,629 → 439** | **167 → 0** |
| A3 counters (today) | 5,883 → 214 | 1,918,984 → 21,127 | **91** | 96 → 18 | 633 → 81 | 4 → 0 |
| A3 counters (week) | 1,634 → 50 | 4,715,726 → 73,648 | 64 | 232 → 53 | 6,849 → 199 | 47 → 0 |
| A4 exec fees (today) | 5,385 → 239 | 1,518,877 → 9,425 | **161** | 74 → 12 | 203 → 31 | 0 → 0 |
| A9 ATH seed (old) | 2,332 → 161 | 10,253,984 → 110,696 | **93** | 225 → 68 | 6,531 → 217 | 42 → 0 |
| A9 ATH seed (today) | 2,022 → 165 | 2,027,958 → 12,226 | 166 | 80 → 11 | 488 → 37 | 0 → 0 |
| A9 ATH seed (week) | 2,780 → 207 | 4,113,716 → 39,373 | 104 | 155 → 25 | 1,992 → 85 | 5 → 0 |
| F6 window stats (old / today / week) | 149 / 44 / 100 → 10 / 11 / 7 | 678 k / 2,967 k / 1,239 k → 9.0 k / 26.1 k / 10.5 k | 75 / 114 / 118 | 51 / 282 / 97 → 20 / 19 / 30 | 339 / 867 / 420 → 41 / 88 / 49 | 0 |
| F7 busiest hour (old / today / week) | 155 / 44 / 105 → 10 / 11 / 8 | 1,429 k / 3,862 k / 3,457 k → 21.6 k / 36.1 k / 25.3 k | 66 / 107 / 137 | 53 / 156 / 95 → 10 / 12 / 14 | 274 / 520 / 563 → 24 / 44 / 51 | 0 |
| F5 slot-landed window (none) | 160 → 6 | 223,099 → **7,348,266** | **0.03** | 99 → **2,068** | 342 → **5,194** | 0 |
| consistency physical count, slot window (none) | 40 → 4 | 228,887 → **12,186,216** | **0.02** | 130 → **3,592** | 331 → **6,449** | 0 |
| boot `max(slot)` (none) | 32 → 2 | 136 → 20,774,230 | 0.00001 | 2 → 222 | 13 → 239 | 0 |

The live bounded shapes gain MORE than the replay's unbounded ones (52-166x
against 18-32x) because the bound already prunes the partitions and the
mint-first key then prunes inside them: today's mints cost 9-21 k rows, one
or two granules. Twenty minutes is a short window; the harness run (§5.4)
is the 24-hour-grade number.

### 5.3 The honest column: what got worse, by how much, and what to do

| reader | before | after | why | fix |
|---|---|---|---|---|
| **F5 slot-landed window** (`slot_ledger.rs:2494` / `recount.rs:513`; 4,000-slot windows, no day bound; 160 calls / 6 h on ft-1) | 223 k rows, 99 ms p50 | 7.3 M rows, 2.1 s p50, 5.2 s p95 (live); replay 146 k → 12.1 M rows, marks 20 → 1,483 | `slot` is no longer a key prefix; inside a merged daily part a granule holds one o
| **consistency physical count** (`consistency_jobs.rs:224`; 4,000-slot windows; 40 calls / 6 h) | 229 k rows, 130 ms | 12.2 M rows, 3.6 s p50, 6.4 s p95 (live) | same | same |
| **gap-heal chunk** (`block_time >= now()-24h AND slot BETWEEN`, 30,000 slots; 310 calls / day) | 1.7 M rows, 462 ms | 13.0 M rows, 3.9 s (replay) | same, bounded to the day | same |
| **restart catch-up** (`WHERE slot > X ... LIMIT 1 BY`) | gap of 500 slots: +0 rows; 5,000: +0.05 M; 20,000: +0.9 M, 0.9 s, 164 MiB; 100,000: 6.65 M rows, 9.1 s | 500 slots: +0.1 M rows, 0.36 s; 5,000: +6.1 M, 1.2 s; 20,000: +12.1 M, 2.6 s, 295 MiB; **100,000 slots (~11 h): Code 241 at the 2 GiB query cap** (`ORDER BY` + `LIMIT
| **boot `max(slot)` probe** (once per boot) | 129 rows, 4 ms | 202 M rows, 1.6 s (whole `slot` column; on prod that includes every Blob part) | no key prefix, no WHERE | bounded to the newest 2 partitions under `CH_TRADES_MINT_ORDERED=1` (this PR): 21 M rows, 339 ms on ft-1, no Blob on prod |
| KOL frontier `max(block_time) WHERE block_time > now()-3d` (st-api; 88 calls / 6 h) | 29.9 M rows, 356 ms | 46.5 M rows, 999 ms | the three partitions are read in full either way; the old table's PK order let `max` stop earlier | **fixed in PR #2506 (`fix/kol-frontier-mint-first`) (st-api, TRE-4220)**: the frontier is `max(max
| trader-keyed: PnL backfill `PREWHERE trader IN (64)` 7 d | 103.1 M rows, 12.9 GiB, 22.0 s | 118.5 M rows, 12.7 GiB, **10.5 s** | the trader bloom is unchanged (14,024 → 14,520 marks); rows +15 % (whole granules of the bigger merged parts), bytes −2 % (ZSTD on `trader`), latency −52 % (13 parts instead of 77) | none neede
| trader-keyed: pro-trader classify D2, 28 d full scan | 202.2 M rows, 24.6 GiB, 92.8 s | 202.3 M rows, 24.6 GiB, **64.6 s** | full scan either way; the smaller table reads faster | none (the rollup arm D1 replaces it anyway) |
| trader-keyed: KOL day chunk `PREWHERE trader IN`, day-bounded | 1.85 M rows, 8 ms p50 | 1.62 M rows, 11 ms p50, p95 equal | neutral | none |
| `LIMIT 1 BY` / `FINAL` readers | | identical result sets on the 20 sampled mints (§4.1), F-shapes 49-167x cheaper | | none |

Net: the slot-window readers are the price of the re-sort, and on ft-1 they
cost 310 + 160×4 + 40×4 ≈ 1,100 calls/day at ~10 M rows ≈ 11 G rows/day,
against the mint-keyed reads' saving of ~25,000 calls/day × ~2-7 M rows ≈
100+ G rows/day on this tenant (and ~15 M rows per call on prod). The
re-sort is a large net win on day one, and `trades_recent` (Phase 5b) removes
the price entirely.

### 5.4 Benchmark harness

Run 2026-09-20 00:48-01:29 UTC on build `d3fb62bb3` (mint-first table,
Phase 2 bounds and 3b rungs on): workload `wl-2026-09-20-resort` pinned to
`wl-2026-09-19`, label `phase5-resort-2026-09-20-ws-v2-d3fb62bb3`, 147
statements, 0 errors, 0 aborted passes. Compared at c=4 warm against the
slot-first baseline `baseline-2026-09-19-ws-v2-0581ec6b7`; the compare
against `phase2-bounds-2026-09-19-ws-v2-8abd7bfd7` (same workload on the
bounded build, which isolates the re-sort) gives the same verdicts within
noise. Numbers are per query.

| family | p95 ms before → after | rows before → after | rows x | verdict |
|---|---|---|---|---|
| counters | 1,089 → 176 | 2,304,559 → 73,176 | 0.032 | improved (4 errors → 0) |
| exec_fee | 348 → 70 | 2,059,780 → 109,722 | 0.053 | improved |
| coverage_probe | 614 → 96 | 1,077,829 → 71,564 | 0.066 | improved |
| top_traders | 436 → 132 | 1,187,057 → 70,108 | 0.059 | improved |
| search_mint_in | 536 → 165 | 1,414,000 → 84,867 | 0.06 | improved |
| tape | 381 → 72 | 409,014 → 26,714 | 0.065 | improved |
| marks | 142 → 51 | 181,575 → 9,011 | 0.05 | improved |
| identity | 92 → 48 | 169,152 → 50,803 | 0.30 | improved |
| point_reads | 67 → 54 | 49,052 → 14,381 | 0.29 | improved |
| dev_ratio | 231 → 198 | 593,559 → 459,964 | 0.78 | improved |
| kol_leaderboard | 1,502 → 870 | 4,334,569 → 4,233,478 | 0.98 | improved; the frontier read is re-written by #2506 (not in this build) |
| ath_seed | 1,031 → 158 | 4,712,369 → 252,115 | 0.054 | NOT COMPARABLE (absolute windows) but the same direction |
| terminal_candles | 985 → 77 | 978,237 → 34,070 | 0.035 | NOT COMPARABLE (absolute windows); candle rungs on |
| consistency | 292 → 3,232 | 649,491 → 3,039,817 | 4.68 | REGRESSION: contains F5 (§5.3); Phase 5b routes it to `trades_recent` |
| holder_book | 44 → 24 | 14,323 → 67,002 | 4.68 | flagged, not a trades read: the holder tables were empty at baseline |

Two raw counter scans that hit the 15 s deadline on every baseline pass
(`err_a` 4) complete in this run. QPS at c=4: counters 5.5 → 55, exec_fee
18 → 87, coverage 20 → 78. At c=16 the tenant is core-saturated (2 vCPU) as
at baseline, so c > 16 measures the box, not the table.

### 5.5 Size

| | old (slot-first) | new (mint-first) | change |
|---|---|---|---|
| `pulse.trades`, 200.7 M rows at copy time | 32,730 MiB | 20,140 MiB | **−38.5 %** |
| per big partition (~19 M rows) | 2.9-3.3 GiB | 1.77-1.98 GiB | −39 % |
| active parts | 132 | 31 | one per partition + the live day's |
| sampled columns (823,832 rows, one part): `mint` | 6.86 MiB (5.1x) | 1.00 MiB (36.0x) | |
| `trader` | 28.3 MiB (1.25x) | 12.3 MiB (2.86x, ZSTD) | |
| `signature` | 70.0 MiB (1.00x) | 51.2 MiB (1.36x, ZSTD) | |
| `event_index` | 970 KiB (3.3x) | 58 KiB (55x) | |
| `slot` | 151 KiB (42.6x) | 2.04 MiB (3.1x) | worse, small |
| `block_time` | 168 KiB (38.2x) | 1.16 MiB (5.4x) | worse, small |

Prod (MODEL): 248 GiB → ~155 GiB; the hot set 109 → ~68 GiB, so the P20's
60-day hot window gains ~40 GiB of headroom and the Blob tier shrinks by
~50 GiB (fewer GETs per read too: one part per cold partition).

---

## 5b. Phase 5b: `pulse.trades_recent` (migration 0093) takes the §5.3 price away

**What it is.** A small, slot-ordered copy of `pulse.trades` for the readers
in §5.3 that walk a slot window without a mint predicate:
`migrations/clickhouse/0093_trades_recent.sql`. Same columns as `pulse.trades`
(the 0092 list, `ingest_time` MATERIALIZED included), `ReplacingMergeTree(block_time)`
under the OLD key `ORDER BY (slot, signature, event_index)` (so duplicates
collapse exactly as they did in the pre-0092 table), `PARTITION BY
toYYYYMMDD(block_time)`, `TTL block_time + 3 DAY DELETE` with
`ttl_only_drop_parts = 1` (retention is whole-part drops), no `storage_policy`
(default disk, never the Blob tier), no skip index, an explicit
`non_replicated_deduplication_window = 1000`. Fed by
`pulse.trades_recent_mv`, a materialized view on `pulse.trades` that names
every column (no `SELECT *`, no `ingest_time`: the target stamps its own) and
carries `WHERE block_time >= now() - INTERVAL 3 DAY`. That predicate is a
RETENTION bound, not a cutover: 0019 / 0022 need a cutover because their
targets are aggregates and a twice-folded row is a permanent over-count; this
target is a raw copy under the source's own dedup key, so a row that arrives
twice (MV + seed, MV + a heal's re-insert) is a duplicate that collapses at
merge and that every reader already collapses at read time. The predicate
keeps the history writers' old-day rows (walks, heals, re-drives write days to
months back) from leaving born-expired parts in old partitions of this table
(0021's mechanism, in miniature).

**Who reads it** (`crates/st-indexer/src/trades_recent.rs` is the ONE routing
decision; every routed statement is identical to its `pulse.trades` form
apart from the table name, so the catalogue shapes stay matchable): F5
`slot_ledger::landed_sql`, J3 `consistency_jobs::band_sql`, J7
