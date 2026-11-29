# Blank window after a re-seed: root cause and fix options

Linear TRE-10898 (parent TRE-10797). Investigation only, read-only. Written 2026-11-23.
Tags: **[P]** verified on production, **[C]** verified in code (origin/main), **[I]** inferred.

## 1. Conclusion

1. **The hypothesis is wrong.** Opening an old token did not insert anything into old
   `pulse.trades` partitions. In the 7 days to 2026-11-23 there is not one trade insert
   with `producer=history_walk` or `producer=history_heal` [P]. About 450 `open` interest
   marks and about 200k marks in all happened on 2026-11-23 [P] with no history-walk
   insert. The day watermarks moved because of **a different writer**: the **seven-day
   launchpad backfill** (`producer=seven_day_backfill`, `BACKFILL_7D=1`), which on the
   02:34 UTC deploy walked the **new venue `wavebreak`** back to its first trade (floor
   2026-06-26) and wrote 393 genuinely new trades into 25 old day partitions [P].
2. **The inserted rows are real, new trades**, not re-inserts. Every row in the parts
   checked is a key (signature, event_index) that was not stored before, and they belong
   to `...wave` mints (venue `wavebreak`, `ix_name wavebreak_*`), never to the opened
   token (DcRF is a pump.fun mint) [P]. The writer's old-partition lane also drops rows
   that already exist before insert (`CH_OLD_LANE_DEDUP`, default on) [C], so a
   re-insert cannot create a part there.
3. **The chain has two blank windows per touched day, for every token**, because trust
   is per day, not per mint [C]:
   - **Window A (insert to first new verdict): 9 to 27 min.** The moved watermark voids the
     verdict on the reader side at once (`distrusting_moved`). The verifier re-judges days
     one per minute, newest first.
   - **Window B (re-seed): about 17 to 22 min, 4.5 to 5.5 hours after the insert.** The
     6-hourly backfill walk sees `SourceMoved` and rebuilds the day: drop partition, insert
     (about 1.5 min with no candles at all), then the day stays untrusted until the verifier
     judges it again. That wait was 16.7 min for 15 Aug because a verifier pass failed
     (ClickHouse 10 s timeout) and the verifier then slept its **15 min** error pause.
4. **Window B is pure cost.** The live cascade had already folded the new trades at insert,
   and the verifier had already passed the day. Re-judging after the re-seed gave
   **identical raw and folded counts for 19 of 20 days** that were judged both times (the
   twentieth, 30 Sep, differs by +29 folded) [P].
5. **Recommended fix (smallest safe):** do not re-seed a `SourceMoved` day whose newest
   verdict is trusted and was made at the day's current watermark; only stamp the ledger
   watermark forward. Plus shorten the verifier's error/idle pause when a seeded day is
   waiting. Details and alternatives in section 7.

## 2. What inserted into the old partitions (question 1)

### 2.1 Part, query and producer [P]

```sql
SELECT partition, name, min_block_number, max_block_number, rows, modification_time
FROM system.parts WHERE database='pulse' AND table='trades'
  AND partition IN ('20260930','20260726','20260801','20260814','20260815','20260816')
  AND modification_time > '2026-11-20' ORDER BY partition, modification_time
```

| day | new part | rows | part_log `NewPart` (UTC) |
| --- | --- | --- | --- |
| 20260930 | 20260930_23433948_23433948_0 | 1 | 04:37:49 |
| 20260815 | 20260815_23433953_23433953_0 | 4 | 04:38:14 |
| 20260814 | 20260814_23433954_23433954_0 | 109 | 04:38:15 |
| 20260816 | 20260816_23433955_23433955_0 | 2 | 04:38:17 |
| 20260726 | 20260726_23433958_23433958_0 | 10 | 04:38:28 |
| 20260801 | 20260801_23433959_23433959_0 | 2 | 04:38:29 |

All six are single-insert level-0 parts, each the newest in its partition, and the block
numbers are consecutive (23433935..23433970): one writer flush split by day. In total 25
old partitions got one tiny part each between 04:37:30 and about 04:39, plus 3 more at
02:42:26..31 (days 20261028..30).

`system.query_log` for the insert behind 20260815 (`query_id st-indexer:trades:tb2:b194b34a...:4`):
user `trenchers`, UA `clickhouse-rs/0.13.3`, and the `log_comment`:

```
shape=trades_insert lane=writer writer=old_partition table=trades producer=seven_day_backfill
```

Producer split of ALL trades inserts per day (`system.query_log`, 11-17..11-23): `history_walk`
0, `history_heal` 0 on every day; `seven_day_backfill` 18 on 11-21 and 37 on 11-23; gap_heal
10 to 94 a day; catch_up 7 to 22 a day [P].

```sql
SELECT event_date, countIf(log_comment LIKE '%history_walk%') hw, countIf(log_comment LIKE '%history_heal%') hh,
       countIf(log_comment LIKE '%seven_day%') sd
FROM system.query_log WHERE type='QueryFinish' AND query_kind='Insert' AND event_date>='2026-11-16'
  AND log_comment LIKE '%table=trades%' GROUP BY event_date ORDER BY event_date
```

### 2.2 Which rows [P]

```sql
SELECT mint, count() FROM pulse.trades WHERE _partition_id='20260815'
  AND _part='20260815_23433953_23433953_0' GROUP BY mint
```

| day | mint (all end in `wave`) | rows in new part |
| --- | --- | --- |
| 20260815 | 3wg8xCwyTLPbwj1en26VDDbznz57Fz2E6kEamnT2wave | 4 |
| 20260930 | DhSx8SRk9A3sNze2B2Pk9dnDsfcgQZufsqyWm4qkwave | 1 |
| 20260816 | FxqRMFCY76raQUfM1kELzavJSBWCiF9k8VScNHkVwave | 2 |
| 20260801 | FYLjEcnK5yPmJ5H6Az1TBMeAhmrFL2GJ148JHo8rwave | 2 |
| 20260814 (109 rows) | 3wg8...wave 87, 9RFQ...wave 15, Fxq...wave 7 | |
| 20260726 (10 rows) | 2jwR...wave 7, Dnrq...wave 3 | |

Row detail for 3wg8...wave on 15 Aug: the 4 rows from the new part are `wavebreak_sell`,
`venue=wavebreak`, `writer_epoch=1058739`, `ingest_time=2026-11-23 04:38:14.021`
(block times 04:58, 05:01, 07:34, 07:35 on 15 Aug). The 9 other rows of the same mint and
day are `damm_v2_*` rows ingested on 15 Aug. The new rows are the venue's own trades that
the indexer never decoded before the venue existed.

### 2.3 New or re-inserted? [P]

```sql
SELECT count(), uniqExact(signature,event_index) FROM pulse.trades
WHERE _partition_id='20260815' AND mint='3wg8xCwyTLPbwj1en26VDDbznz57Fz2E6kEamnT2wave'
```

Result 13 / 13 for 15 Aug (also 4/4 for 30 Sep, 2/2 for 1 Aug, 2/2 for 16 Aug). No key
appears twice across parts, so the new rows are not duplicates of stored rows.

Code [C]: the old-partition lane pre-filters keys that already exist
(`crates/st-indexer/src/persistence/clickhouse.rs` `old_lane_dedup_enabled`,
about L1939-1955, default on; metric `HEAL_ALREADY_IN_TABLE_FILTERS{old_partition}`),
so even a replaying producer cannot add a part of already-stored rows to a partition
two or more days old.

### 2.4 Why 04:38 and not 02:38 [P/C]

The wavebreak walk logged `program done ... trades=393` at 02:38:31 [P, Loki, pod
st-indexerd-6847b66965-75dz4]. Its floor was `floor_ts=1782441435` (2026-06-26 03:17), the
program's first-ever walk. The old-partition lane holds a sub-threshold day chunk for
`OLD_COLD_FLUSH_MAX_AGE = 7200 s` past the cold horizon
(`persistence/clickhouse.rs:1658`) [C], so the parts appeared 02:38 + 2 h = 04:37..04:38.
(The three days 28..30 Oct are younger, flushed at 02:42.)

### 2.5 The open-to-history-walk path [C]/[P]

`interest::global().mark()` (`terminal/interest.rs`) only records the mint, wakes the
backfill loop and calls `open_check::note_open`. `trade_backfill.rs` walks a mint only
when `deep_history_missing` / `forward_history_missing` say history is missing, and
skips a mint whose history is complete on both sides ("SETTLED"). Nothing in 7 days
shows it wrote a single row [P]. I did not run a probe on production, so a
cold mint with missing history could still insert; that case is rare and would
touch one mint's days.

## 3. The chain and measured timings (question 2)

Rule set [C]:

- **Reader side.** `DayTrustSnapshot::build(...).distrusting_moved(rows, watermarks)`
  (`candle_trust.rs:1170-1173`, `:492-512`): any verdict whose `source_watermark` differs from
  the day's current `max(max_block_number)` reads as untrusted. The snapshot refreshes every
  60 s (`REFRESH_EVERY`). `build` also marks a day untrusted when the ledger `done_at` is
  not older than the verdict (`judged_after_seed`, `:2529`) and while the ledger says
  `started` (`from_rows`, `:420`).
- **Verifier.** `current_verdicts` drops moved verdicts, so `next_day_to_verify` (`:1762`)
  picks the day again; one day per pass, newest first, 30 s pause when work remained, **15 min
  pause when idle or when a pass failed** (`:122-123`, `:2570-2577`).
- **Backfill.** `classify_day` (`candle_backfill.rs:~712-745`): ledger `done`, current seed
  version, `source_moved(ledger.source_watermark, now)` gives `PlanReason::SourceMoved` and a
  rebuild from `pulse.trades FINAL`; the partition is dropped first (`drops_first`). Planning
  happens only when a walk starts, every `REWALK_EVERY = 6 h` (`:2508`) or at boot.

Timeline, 15 Aug (DcRF's day) [P unless noted]:

| time (UTC) | event |
| --- | --- |
| 04:38:14 | wavebreak rows land in 20260815, watermark moves to 23433953 |
| ~04:39 | reader snapshot refresh: verdict void, day untrusted [C/I, not observed live] |
| 04:55:55 | verifier writes a new trusted verdict (`raw 16099952, folded 16107267`), **window A about 17.7 min** |
| 08:39:33 | backfill walk 2 starts, plans 25 days, all `reason=SourceMoved` (`source_moved=25`) |
| 09:50:31 | day 20260815 rebuild starts, partition dropped (WARN log) |
| 09:51:59 | `done_at` in ledger (candles back, trust still void) |
| 09:51:13 | verifier pass fails (10 s timeout on the rung partition probe), then sleeps 15 min |
| 10:07:14 | verifier writes the new verdict (identical counts) |
| 10:07:14 | day servable again: **window B = 16 m 43 s** from the rebuild start |

Across the days (log "day verified complete" vs table):

| day | insert | verdict 1 | window A | rebuild start | verdict 2 | window B (start to verdict) |
| --- | --- | --- | --- | --- | --- | --- |
| 20260930 | 04:37:50 | 04:46:31 | 8.7 min | 09:11:25 | 09:28:07 | 16.7 min |
| 20260816 | 04:38:17 | 04:54:53 | 16.6 min | 09:44:38 | 10:06:42 | 22.1 min |
| 20260815 | 04:38:14 | 04:55:55 | 17.7 min | 09:50:31 | 10:07:43 | 17.2 min |
| 20260814 | 04:38:15 | 04:56:59 | 18.7 min | 09:55:33 | 10:08:42 | 13.2 min |
| 20260726 | 04:38:28 | 04:58:59 | 20.5 min | 10:04:48 | 10:10:49 | 6.0 min |
| 20260626 (oldest) | 04:38:~30 | 05:05:07 | 26.6 min | 11:15:24 | 11:19:42 (table) | 4.3 min |

(Log lines print the pass end; the table `version` is a few seconds earlier, for
example 10:07:14.775 vs the log 10:07:43. The table values match the ledger/verdict query
below; I used the log for window A because the first verdicts were overwritten.)

```sql
SELECT l.day, l.done_at, fromUnixTimestamp64Milli(toInt64(t.version)) judged,
       dateDiff('second', l.done_at, fromUnixTimestamp64Milli(toInt64(t.version))) gap_s
FROM (SELECT * FROM pulse.candles_1m_backfill_ledger FINAL WHERE done_at >= '2026-11-23 08:00:00') l
LEFT JOIN (SELECT * FROM pulse.candle_day_trust FINAL WHERE rung='1m') t ON t.day=l.day ORDER BY l.done_at
```

Seed-to-verdict gaps (25 days): 42 s to 1158 s, median about 8 min. Why they vary [C/P]:
the verifier sleeps 15 min whenever a pass finds nothing (0930: verifier finished 1009 at
09:11:58, the seed of 0930 landed 09:12:42, next pass 09:27); and on a failed pass
(09:51:13 failure, next success 10:06:15, which hit 0816, 0815 and 0814).

Re-seed cadence on 2026-11-23: walk starts 02:37 (boot), 08:39 (planned 25), 10:55 (planned 5
after the 10:12 deploy restart), 13:25 (planned 0). Walk 2 rebuilt one day every 4 to 5 min
(each day takes a whole-day insert, 0.8M to 1.3M rows), newest day first, 08:43 to 11:15
for 25 days [P]. Normal baseline: the ledger shows 1 re-seeded day per day (the daily
adoption of the day crossing the 21-day line) on every day 11-10 to 11-22, and 26 on
11-23 [P].

Was the day unservable from the moment of the insert (hours)? No: **two separate windows,
minutes each, not hours**. Between verdict 1 and the re-seed (about 4.5 h) the day was
trusted and served. At the re-seed, candles are physically gone for about 1.5 min
(`dropping its partition first` 09:50:31 to `done_at` 09:51:59), then untrusted until the
verdict. A day can have several blank windows if more inserts arrive.

## 4. Blast radius (question 3)

- **All tokens, for the whole day.** The verdict is per (rung, day), and per-mint trust
  (`TERMINAL_CANDLE_TRUST_PER_MINT`) is off [C]. The 22 days touched at 04:38 were each
  void for every one of 60k to 90k mints that traded that day, twice.
- **With PR #4841 (`trust_span.rs`, live 10:12 UTC; flag default on) [C]:** a moved or
  re-seeded day is stored as `days.insert(day, false)`
  (`candle_trust.rs` `build`/`distrusting_moved`), so `Walk::class` returns
  `Bad{explicit:true}`, the same as an untrusted verdict. So:
  - a window that spans such a day serves the trusted runs on both sides (up to 4) and
    reports the day in `trust_cut`;
  - a window **ending on** such a day serves only the trusted runs below it and cuts the
    day (`touches_to` false, `needs_span` true when at least one run exists);
  - a window whose **every day** is untrusted (DcRF's single 15 Aug window) has no run:
    `span_plan` returns `None`, the read goes back to the single route and returns
    `from == to` with zero bars [C/I]. #4841 does not fix that case;
  - count mode: `page_skip` moves the cursor to the first trusted day below and reports
    `trust_cut`; it never says `exhausted` at the edge [C]. So the DcRF page would show the
    28 to 30 Jul bars. The frontend does not read `trust_cut` yet (PROGRESS.md), so it
    cannot tell the user why 15 Aug is missing.
  - an untrusted day **inside the 28-day legacy window** disables the extension (`analyze`
    returns `None`) [C]; days this old are not in it.
- The observed blank (11-23 about 10:00) was **before** #4841 went live (10:12), so it was
  the old behaviour: everything behind the day lost, `exhausted: true`.
- Point readers (mini chart, last close) still refuse the day for every mint [PROGRESS.md].

## 5. Frequency (question 4)

Day-watermark moves on partitions older than 2 days, from `system.part_log` `NewPart` joined
to `system.query_log` producers (part_log keeps 11-16..11-23) [P]:

| date | producer | parts / partitions | partitions older than 35 d |
| --- | --- | --- | --- |
| 11-17 | none | 0 | 0 |
| 11-18 | catch_up 1, gap_heal 1, restart_replay 181 parts in 1 partition | 3 partitions | 0 |
| 11-19 | none | 0 | 0 |
| 11-20 | catch_up 3 | 1 | 0 |
| 11-21 | seven_day_backfill 17 | 15 (11-03..11-21) | 0 |
| 11-22 | catch_up 1 | 1 | 0 |
| 11-23 | seven_day_backfill 28 | 28 | **21** |

```sql
SELECT event_date, count() newparts, uniqExact(partition_id) partitions
FROM system.part_log WHERE database='pulse' AND table='trades' AND event_type='NewPart'
  AND event_date>=today()-8 AND partition_id < toString(toYYYYMMDD(today()-35))
GROUP BY event_date
```

Result: only 2026-11-23 has any (21 parts, 21 partitions, 373 rows). Before 11-23 there was
no move on a partition older than 35 days in the whole window. `SourceMoved` re-seeds before
11-23: none (ledger shows only the daily adoption).

So **11-23 was a one-off**: the first wavebreak walk, not the old tokens becoming viewable.
Steady state from what is seen now: about 1 old-partition day per day from catch_up /
gap_heal (partitions 2 to 5 days old, never ledgered because they are younger than the
21-day adoption line, so they void a verdict for minutes but are not re-seeded). The
recurring risks are new-venue onboardings through `BACKFILL_7D` programs (each could touch
20+ days) and any repair replay that reaches back more than 21 days.
Opening old tokens adds nothing measurable [P].

## 6. Is the extra data needed? (question 5)

- The inserted rows are new and needed: the day's candles for the `wave` mints were
  incomplete without them [P rows; I for "candles incomplete"].
- But **only those mints changed**, and the live cascade (the candle views fire on INSERT
  blocks) folded them at insert time: the verifier judged each day complete (folded within
  99..102 % of raw) at 04:43 to 05:05, before any re-seed [P].
- The re-seed then produced the same counts for 19 of 20 days (table in 3, from Loki
  "day verified complete"): for example 20260815 raw 16099952 / folded 16107267 both times;
  20260930 differs by +29 folded [P]. The reason for the rule (a late replay of an existing
  trade counts twice in the live fold, `candle_backfill.rs:663-667`) does not apply to
  old partitions, because the old lane drops pre-existing keys before insert [C].

## 7. Fix options

| # | change | removes | risk | size |
| --- | --- | --- | --- | --- |
| **b** (recommended) | In `classify_day`, a `done` day whose watermark moved is not rebuilt when the newest verdict for it is `trusted`, current formula, and made at the day's **current** watermark; the walk only advances the ledger `source_watermark` (one ledger row) | all of window B (25 re-seeds on 11-23; about 100 min of backfill load, 25 whole-day drop+insert of 0.5M to 1.3M rows) | A late replay that a live (non-old) writer double-folded in a partition older than 2 days would be accepted if inside the verifier band 99..102 %: the verifier is the check the reseed was standing in for; the old lane dedup covers replays | about 60 to 100 lines in `candle_backfill.rs` (plan input: map day to (trusted, watermark)) + unit tests |
| **b2** | Verifier: do not sleep 15 min after a failed pass or when the ledger has a seeded day without a newer verdict; retry in 30 to 60 s, or let `day seeded` wake it. Also make the idle probe cheap enough to run every 1 to 2 min | the 15 min tail on windows A and B (median 8 min, max 19 min) | more frequent metadata reads on the background lane | about 20 lines in `candle_trust.rs` (`VERIFY_IDLE_PAUSE`, error arm) |
| c | Stale-while-revalidate on the reader: a moved day whose previous verdict was trusted stays trusted for up to N min (say 60) after the move is first seen, or until the new verdict | window A fully; part of window B (not the 1.5 min drop, nor a day with `started`) | the double-fold case would serve a slightly inflated day for N min; reverses the explicit design of `distrusting_moved` (#2686); needs per-process "first seen" state | about 100 lines + tests, subtle |
| a | History walk skips stored rows / complete mints | nothing here | none | already true; no change needed |
| d | Per-mint trust (`TERMINAL_CANDLE_TRUST_PER_MINT`) | the all-mints blast radius when only a known mint changed | needs a per-day list of mints whose rows moved; the verifier only lists "short" mints; turning the flag on changes behaviour for every day | large |
| e | Batch re-seeds (at most once per N h) | repeats only | the walk already runs every 6 h and rebuilds each day once per walk; day stays blank per rebuild | none useful |

Recommendation: **b + b2**. Together they turn the 11-23 event into window A only (9 to 27
min, shortened further by b2 to about 1 to 3 min per day), with no rebuild. Keep c as the next
step if window A still matters. For the DcRF-shaped case (every day in the window untrusted)
the real remedy is still not serving "empty": the frontend should treat `trust_cut` as
"retry/loading", not as "no history" (fe follow-up, not part of this fix).

What to monitor after the fix:

- the walk's `planned ... source_moved=N` line per walk (Loki `"candle backfill: planned"`);
  expect 0 on the days after a venue onboarding;
- `pulse.candles_1m_backfill_ledger` days with `done_at` today minus the 1 daily adoption;
- seed-to-verdict gap: `candle_day_trust.version` minus ledger `done_at`, p95 under 5 min;
- verifier failure lines `candle day trust: verifier pass failed`;
- the untrusted-days gauge (note it counts days with exceptions as trusted);
- NewPart on partitions older than 35 days per day (the query in 5), tagged by producer.

## 8. Not done / limits

- I did not open an old token on production and did not read any live blank; reader-side
  voiding at 04:39 is from code, not an observed read. The 09:50 to 10:07 blank is
  corroborated by PROGRESS.md.
- `system.part_log` has only 7 days; the history before 11-16 cannot be shown.
- The wavebreak floor (`floor_ts` 2026-06-26) comes from the walk's own log; I did not trace
  why a "7-day" walk reaches that far (it is the program's first walk, not `days=7`).
- No fix was made, so nothing was logged to the Fixes tracker; log it when a PR exists.

## 9. Code references (origin/main, fetched 2026-11-23)

- `crates/st-indexer/src/terminal/interest.rs` `mark()`: marks, wakes loop, `open_check::note_open`.
- `crates/st-indexer/src/trade_backfill.rs` module docs L1-110: walk only when history is missing, settled mints skipped.
- `crates/st-indexer-core/src/writer.rs:~470-520`: `WriteLane` labels (`history_walk`, `seven_day_backfill`, ...).
- `crates/st-indexer/src/persistence/clickhouse.rs:1658` (`OLD_COLD_FLUSH_MAX_AGE`), `:1742` (`is_old_partition_ms`), `:1939` (`CH_OLD_LANE_DEDUP`).
- `crates/st-indexer/src/candle_backfill.rs:~648-745` (`PlanReason`, `classify_day`), `:2508` (`REWALK_EVERY`), `:2750-2800` (plan), `:1090` (`source_watermark_sql`).
- `crates/st-indexer/src/candle_trust.rs:122-123` (verifier pauses), `:420-570` (`from_rows`, `build`, `distrusting_moved`), `:1143-1175` (snapshot install), `:1715` (`current_verdicts`), `:1762` (`next_day_to_verify`), `:2529` (`judged_after_seed`), `:2570-2577` (pause after error).
- `crates/st-indexer/src/terminal/candles/trust_span.rs`: `Walk::class`, `analyze`, `span_plan`, `page_skip`.
