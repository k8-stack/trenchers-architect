# Issue 6 · The transfers backfill re-reads the whole `pulse.transfers` table to prove its own rows landed
**Linear:** [TRE-6770](https://linear.app/trenchersai/issue/TRE-6770) (related: TRE-6288 issue 5, TRE-6190 issue 4)

**Status:** **DONE 2026-10-19** (closed by Anand's go). st#3557 (fix), st#3565 (flags on), st#3590 (flags removed, old reads deleted) all merged and live in prod `97913ebbf`. ClickHouse reads of the transfers backfill 5,458 GB (10-16) → 0.72 GB (10-18) and 0.36 GB (10-19); 0 lost rows, 0 re-walks; 0 Helius credits added by the fix. The backfill job itself (Helius credits, finish date, disarm at `done`, the speed-up idea) is handed to its owner shri-prakhar (§11, 10-19). Post-ship watches I6-M04 and I6-M06 live in `solved-todo-later.md`.
**Owner:** Anand · **Opened:** 2026-10-12
**Claude session:** `6fe71ddc-cc91-4232-874b-b03607dbd97b` (`claude --resume 6fe71ddc-cc91-4232-874b-b03607dbd97b`; transcript `~/.claude/projects/-home-anand-TrenchersAI/6fe71ddc-cc91-4232-874b-b03607dbd97b.jsonl`)
**This file is self-contained.** A new session needs only this file and its evidence folder `evidence/06-transfers/` (start at `00-INDEX.md`). §10 holds the rules.

**Labels:**
- **MEASURED:** a production number with its query, or code at the deployed commit `a398274d4` with file:line.
- **INFERRED:** follows from measured facts or code, but not checked directly.
- **ESTIMATE:** arithmetic on measured rates.
- **PROPOSED:** a recommended design.
- **UNKNOWN:** not established; §8 says how to settle it.

**Deployed image:** st-indexerd `68b8d6966` (ReplicaSet 2026-10-16 11:41:41Z; `git diff a398274d4 68b8d6966 -- transfers_backfill.rs` empty, MEASURED 10-16). Before that `cdf46151d` since 2026-10-12 12:18:24Z (promotion #3411) and `a398274d4`. `git diff a398274d4 cdf46151d -- transfers_backfill.rs` is empty and the file last changed in `41f300ec5` (10-06), so the code read here is what has run all week (MEASURED).

**Workload-map context:** Question 11 ("is the rest of the window worth finishing?") was **SKIPPED by Anand 2026-10-06**. This file does not reopen it. The job keeps running to the end of its window; this issue is only about making it cheap while it does.

---

## 1. The problem in plain words

`pulse.transfers` had a hole from 2026-08-25 to the first deploy of the live transfer writer. A one-time job, the **transfers backfill**, fills it. It walks every launch created in the window, fetches that launch's early transactions from Helius and writes the transfer rows.

Before the job moves its saved position (the "cursor") past a launch, it proves that the launch's rows really are in the table. That is a good rule: a row handed to the writer is not yet a row in the table. But the proof is a query that names the launches and a slot range and **does not name the day**. The table is split into one part per day (902 day parts, Jan 2024 → today), so every proof searches all 902 parts, about 37 M rows, to find a few hundred rows that all sit in one or two days.

It runs about 1,314 times a day. **It costs 1.9 to 2.9 TB a day (about 90 % of the job's reads). In 7 days it has never found a missing row** (`rewalk` = 0).

Telling the query which day to look in returns **exactly the same rows** (same count, same hash) for **1/96 of the bytes**.

---

## 2. Live metrics (MEASURED)

### 2.1 Cost per arm per day (`03-daily-per-arm.txt`, `system.query_log`, `log_comment` shape `transfers_backfill`)

| Day | Landed check | Trade filter | Worklist | Cursor + capped |
|---|---:|---:|---:|---:|
| 10-06 | 2,921 GB (1,313 calls, 42.0 M rows/call) | 164 GB | 0.9 GB | ~0 |
| 10-07 | 2,822 GB | 175 GB | 1.3 GB | ~0 |
| 10-08 | 2,585 GB | 232 GB | 2.3 GB | ~0 |
| 10-09 | 2,644 GB | 217 GB | 1.3 GB | ~0 |
| 10-10 | 2,373 GB | 244 GB | 2.3 GB | ~0 |
| 10-11 | 1,906 GB (1,314 calls, 27.4 M rows/call) | 257 GB | 0.7 GB | ~0 |
| 10-12 to 12:48 | 1,444 GB (698 calls, 39.1 M rows/call) | 116 GB | 1.3 GB | ~0 |

Exceptions: 1 in 7 days. The graduation point read per launch (`graduation_slot_from_ch` in `open_job`) is tagged under the cohort shapes; the workload map put it at ~68 GB/day.

### 2.2 One landed check, taken apart (`04-sample-landed-sql.txt`, `05-…`, `06-…`)

The newest statement at 12:46Z: 9 launches, slots 449,192,308 → 449,217,373 (about 1 h 52 min of chain), 562 rows returned.

| | Parts | Rows read | Bytes | Time | Result |
|---|---:|---:|---:|---:|---|
| As it runs today | 1,932 | 30,303,343 | 1.50 GiB | 753 ms | 562 rows, hash `2980746505945258020` |
| Same query + `block_time` in [09-21, 09-23) | 8 | 260,172 | 16.12 MiB | 14 ms | **562 rows, same hash** |

The rows' own times span 09-21 22:39 → 09-22 00:30. Why it costs this much: `pulse.transfers` is `PARTITION BY toYYYYMMDD(block_time)`, `ORDER BY (mint, slot, signature, event_index)` (`02-schemas.txt`). A `mint IN (…)` condition finds each launch inside every day part, so every part costs at least one 8,192-row granule per launch: 9 launches × ~900 parts. The slot condition is not on the partition key, so it prunes nothing at the part level.

### 2.3 Progress (`01-cursor-and-capped.txt`, `07-progress-and-eta.txt`, `08-prom.txt`)

- Lane `traded100+dbc:20260825T160000:20260927T170000`: every launch in the DBC family, plus every other launch with ≥ 100 trades. `done = 0`.
- Cursor at slot **449,182,520**, 278,924 launches walked, 1,681,711 pages, 16.8 M credits (10-12 12:45Z).
- **1,123,605 of 1,406,302** launch positions in the window are behind the cursor (79.9 %); 282,697 remain, 28,483 of them in the DBC family. The window's last create is at slot 451,057,743.
- Capped tail: **11,239** launches parked with their early-era walk unfinished (`pulse.transfers_backfill_capped`, `done = 0`). The job resumes them only after the main walk.
- Pace: ~5,960 pages an hour (the 60,000 credits/h cap, every hour since 10-09); 1.43 M credits/day; ~541 K rows and ~29 K launches a day.
- The durable cursor moves in steps (it waits for a whole 50,000-row worklist chunk to be verified). Over the last 3 days: 448,507,016 (10-09 12:00) → 449,182,520 (10-12 03:00), about 225 K slots a day.
- 7-day events: `rewalk` 0, `cursor_write_failed` 0, `late_create` 0, `worklist_read` 32, `worklist_reread` 7. `unproven` 0 and `held` 0 at 12:50Z.

**ETA (INFERRED):**
- The main walk has ~1.88 M slots left. At ~225 K slots/day it ends around **10-20/21**.
- The 11,239 capped launches follow. One resume round at ~20 pages per launch is ~225 K pages, ≥ 38 h at the cap, and a launch may need more than one round.
- So `done` comes around **10-22 to the end of October**. The landed check runs until then (the loop exits only on the durable `done`).

### 2.4 Trade filter: already fixed by issue 4 (`09-trade-filter-explain.txt`)

`SELECT mint FROM pulse.mint_daily WHERE mint IN (≤ 200) GROUP BY mint HAVING sum(trades) >= 100`.
- It read ~7.9 M rows a call until 12:00Z today.
- Issue 4's `mint_daily` re-layout (one partition, `index_granularity = 1024`; new part `all_1_9_1` at 12:23:16Z) took it to **~186 K rows, ~10 MiB, 56-175 ms** a call, 182 of 7,171 granules.
- At ~580 calls a day that is ~6 GB/day instead of ~250 GB. No work left here.

### 2.5 Re-check 2026-10-12 12:56-12:58Z (`10-recheck-2026-10-12.txt`, MEASURED)

- Cursor row: slot **449,182,520** (unchanged), 278,924 launches, 1,682,823 pages, `done = 0`, written 12:56:20.
- Capped tail: **11,239** open, `done = 0`, newest write 12:55:46.
- Landed check, last 24 h (12:57 10-11 → 12:56 10-12): **1,312 calls, 2,374 GB**, 34.2 M rows/call (p50 29.7 M), 0 exceptions.
- Prometheus 7 d: `rewalk` **0**, `cursor_write_failed` 0, `late_create` 0; `done` 0; durable slot 449,182,520; `unproven` 8; `held` 0. Nothing has changed since §2.3.
- Largest batch in 24 h (`big-landed.sql`): **52 launches**, slots 449,180,389 → 449,200,139, 3.5 GiB, 71 M rows. `EXPLAIN ESTIMATE` as it runs: 1,943 parts, 67.2 M rows. Bounded to [09-20, 09-23) (wider than the real ±1 day bound would be): **13 parts, 752 K rows** (~89x fewer). This settles U3.
- U2 sample: the same 52 launches, window days only (08-24 → 09-29, 19.1 M rows / 969 MiB read): 1,014 keys, **0 keys in two partitions, 0 keys with two block times**.

### 2.6 Re-check 2026-10-16 14:00-14:13Z (`11-recheck-2026-10-16.txt`, MEASURED)

**The main walk is finished; the job is in the capped-tail resume, and the landed check costs more, not less.**

| | 10-12 | 10-16 |
|---|---:|---:|
| Cursor slot | 449,182,520 | **451,057,743** (= the window's last create; main walk done) |
| Launches walked / pages / credits | 278,924 / 1.68 M / 16.8 M | 355,492 / 2.22 M / 22.2 M |
| Capped rows | 11,239 open | **13,626 open, 819 closed** (closing since 04:17Z) |
| `done` | 0 | 0 |
| Landed check, last 24 h | 1,312 calls, 2,374 GB | **1,312 calls, 4,104 GB**, 56.9 M rows/call, 0 exceptions |
| `rewalk` 7 d / 24 h | 0 | **0 / 0**; `cursor_write_failed` 0; `held` 0; `shed_historical` (transfers, 7 d) 0 |
| `unproven` | 8 | **200** (24 h max 200) |

Per day, landed check: 10-12 2,518 GB, 10-13 2,804, 10-14 2,820, 10-15 2,687, **10-16 to 14:07 2,991 GB in 773 calls (69 M rows/call)**. The trade filter stays fixed (10-14 GB/day since 10-13).

**Why it got more expensive.** The resume started ~04:00Z. Per hour since then: ~55 calls, **230-265 GB/h (≈ 5.7 TB/day)**, 60-80 launches per batch, slot span 130 K → 880 K (~4 days of chain), vs 7-25 launches and 10-23 K slots before. A wider batch still searches all ~2,000 parts, with more launches per part.

**The same batch is re-read every minute until it lands.** The newest statement (`resume-landed.sql`, 69 launches, slots 441,667,950 → 442,546,531) ran at 14:10:36, 14:11:45 and 14:12:44, each 81.8 M rows, 4.53 GiB, 3.7-5.8 s, **24,514 rows**.
- INFERRED from code (`refill_capped` :1142, `capped_open_sql` LIMIT 200 :670): the resume queues the 200 oldest open capped rows; a row closes only after its proof; old-partition rows land when the writer's cold batch flushes (25,000 rows or 2 h, `OLD_COLD_FLUSH_MAX_AGE` `persistence/clickhouse.rs:1616`). So 200 launches wait on the flush (`unproven` pinned at 200) and the check repeats on them every minute. The resume closes ~91 launches/h (819 in 04:17-13:00), and pages fell to ~4,070/h (97,680 in 24 h), below the 6,000/h credit cap: **this phase is limited by proof latency, not credits.**

**Day bound on today's batches (EXPLAIN ESTIMATE, then run):**

| Batch | As it runs | Bounded by create days ±1 | Ratio |
|---|---:|---:|---:|
| Live in-flight batch (creates 08-25 → 08-29), bound [08-24, 08-31) | 1,998 parts, 81.8 M rows | 883 parts, 12.9 M rows | 6.3x |
| Next batch one day ahead (70 open capped, creates 09-03), bound [09-02, 09-05) | 1,998 parts, 80.5 M rows | 25 parts, 0.53 M rows | ~150x |

- Equivalence on the live batch: bounded **24,514 rows** = the live statement's 24,514 result rows; the same keys inside the window but outside the bound ([08-31, 10-01), 8.6 M rows read): **0 rows**. The unbounded statement itself was not re-run (81.8 M rows is over the 20 M read rule); its result count comes from `query_log`.
- Why the in-flight batch gains only 6.3x: the cold days it hits hold hundreds of unmerged parts: **08-25 502 parts (495 level 0), 08-27 311**, 08-26 42, 08-28 41, all on `blob`. The `hot_cold` policy's `cold` volume has `prefer_not_to_merge = 1`, so backfill parts there never merge; 0 merges running. The open tail's days (08-29 → 09-27) hold 1-28 parts each, so the ratio returns to ~100-150x as the resume moves on. Part growth today is ~1 small part per partition per 2 h; `parts_to_delay_insert` = 1,000 / `parts_to_throw_insert` = 3,000 per partition: no insert risk before `done` (INFERRED).
- The capped read (`capped_open_sql`) now runs ~2,750 times a day for 6.5 GB: small, no change proposed.

**Revised ETA (INFERRED):** 13,578 untouched open rows + 48 re-capped at ~91 closed/h ≈ 150 h ≈ 6-7 days → `done` ≈ **10-22 to 10-24**. 48 of 867 resumed rows (5.5 %) needed another round.

### 2.7 Do we need the fix? Real resource cost, last 24 h to 2026-10-16 ~14:20Z (`12-need-check-2026-10-16.txt`, MEASURED)

`read_bytes` (the "TB/day" above) counts uncompressed column bytes the query processed, mostly served from the page cache and ClickHouse's file cache. The physical cost is much smaller:

| | Landed check | Everything else | Landed share |
|---|---:|---:|---:|
| Calls | 1,312 | 2,449,037 | 0.05 % |
| `read_bytes` | 4.16 TB | 38.73 TB | 9.7 % |
| CPU (OSCPUVirtualTime) | **0.8 CPU-hours** | 20.5 CPU-hours | 3.8 % of use; **0.8 % of the 4-core limit (96 CPU-hours/day)** |
| Query wall time | 1.0 h | 33.8 h | |
| Read from Azure blob | **2.6 GB** (4,865 GETs) | 418.8 GB | 0.6 % |
| Real disk reads (OSReadBytes) | **22.9 GB** | 3,508 GB | 0.7 % |

Per call: p50 2.6 s, p95 4.5 s, max 34 s, 2.25 CPU-s, 84 MB memory. ClickHouse pod: limit 4 CPU / 24 GiB; load average (15 min) 2.52.

**Verdict (INFERRED from the above):** the check does not hurt production in any way that matters: under 1 % of CPU capacity, negligible disk and blob, no money cost (fixed VM). It ends by itself at `done` in ~6-7 days. A change to the indexer's proof path, plus review and a promotion, would save ~0.8 CPU-hours a day for ~5 days. **Not worth building. Recommend closing issue 6 as "no action, self-ending".** Nothing else waits on this fix: issue 5's T1 and `COHORT_RESETTLE` wait on `done`, which comes at the same time either way.

Side note for the program (not acted on): the redesign's TB/day figures are `read_bytes`. For cache-resident reads like this one they overstate the physical cost a lot, so CPU and disk numbers belong next to them when ranking issues.

### 2.8 Is the landed check needed at all? (`13-is-check-needed-2026-10-16.txt`)

**Yes (INFERRED from code and measurements below).** What it protects against:
- Rows the job sends go to the writer's old-partition lane and wait in memory **up to 2 h** (`OLD_COLD_FLUSH_MAX_AGE`, `persistence/clickhouse.rs:1616`) before they are written. A graceful shutdown gets 20 s to flush (`OLD_SHUTDOWN_BUDGET` :1671). A hard kill (OOM, node loss) loses the rows with no counter.
- The durable cursor only moves past launches whose rows the check has seen. After a restart the job resumes from that cursor, so lost rows are walked again. Without the check, the cursor would be saved on hand-off and a crash would leave silent holes. `done` would then be false, and issue 5 trusts `done`.

**Does it happen? (MEASURED, 14 days):**
- 11 st-indexerd rollouts in 6 days (10-10 → 10-16).
- **1 OOMKilled restart** (`kube_pod_container_status_last_terminated_reason`, around 2026-10-12 07:40Z).
- `pulse.shed_ranges`: at 07:14:54 on 10-12, `in_flight` markers for ~1,550 transfer rows in the backfill's slot range (partitions 20260922, 20260825, 20260909, 20260911) were never marked `recovered`. INFERRED: these rows were in memory when the old pod ended. Not verified row by row, because that would need a `pulse.transfers` read without a mint list.
- Real loss counters: `shed_historical` 0 and `dropped` 0 (14 d); `rewalk` 0 (14 d); `worklist_reread` 13.
- So `rewalk` = 0 does not mean the check is idle. Restarts are where it does its job: they rewind to the cursor it held back.

**Steady state:** every "missing" answer it gives is a row not flushed yet (delay), never a loss.

**Cheaper replacement?** The writer's `shed_ranges` ledger records sheds and in-flight markers. But a hard kill leaves only a stale marker (partition + slot range), not row keys. Trusting it instead of reading would need new plumbing (5.2), for a job that ends in ~7 days. Not worth it.

**Conclusion:** keep the check as it is. It costs under 1 % of CPU (§2.7) and ends at `done`. No code change.

---

## 3. How it works today (MEASURED, `crates/st-indexer/src/transfers_backfill.rs` at `a398274d4`)

- **Worklist** (`worklist_sql`, :337): `pulse.creates FINAL` in (slot, mint) order inside the window, 50,000 rows a read, handed out 200 at a time. Scope `traded` keeps every DBC-family launch, plus others whose `traded_filter_sql` (:563) lifetime trades are ≥ 100.
- **Per launch** (`open_job`, :1174): the era is [create slot, min(graduation, create + 27,000)], the same window the cohort readers use. A page is 100 transactions from `getTransactionsForAddress` on the mint (10 credits). Rows are derived by the live writer's own `derive_live`, so overlapping rows carry the same key and merge away.
- **Rows → writer:** `send_writer_batch` (:1448) hands them to the writer's old-partition lane. That lane batches per partition, flushes a cold (> 30 day) partition at 25,000 rows or after 2 h, and sheds past 1,500 parts. The page records each row's key `(mint, slot, signature, event_index)` (:1440). Every `TransferRecord` also carries `block_time` (`writer.rs:1264` family), and that value is what decides the row's partition.
- **Landed check** (`prove_and_persist`, :1480; `landed_sql`, :662):
  - It runs at most once a minute (`CURSOR_WRITE_EVERY`).
  - It takes up to `VERIFY_BATCH` = 100 finished launches (:959) and reads `SELECT mint, slot, signature, event_index FROM pulse.transfers WHERE mint IN ? AND slot >= lo AND slot <= hi LIMIT 1000000`.
  - It moves the cursor only over the leading launches whose every key is present (`landed_prefix`, :642).
  - If the oldest unproven launch waits ≥ 6 h (`REWALK_AFTER_DEFAULT_SECS`), it rewinds and walks again (`rewind`, :1598). That has never happened in the 7 days of metrics.
- **End:** `run_lane` (:1629) loops until the durable cursor row has `done = 1`. That needs the worklist walked and every capped launch closed.

---

## 4. What must stay exact (invariants)

1. The cursor never passes a launch whose rows are not in `pulse.transfers` (the reason the check exists; issue 5's `COHORT_RESETTLE` trusts `done`).
2. A row lost by the writer (shed, backoff) is found and re-walked.
3. `done` means every row of the window is present.

The fix in §5 keeps all three, because it changes only which parts the same proof searches, not what it proves.

---

## 5. Options, ranked

### 5.1 Recommended: bound the landed check by the rows' own day (PROPOSED; NOT built, superseded by the commit receipts of §12-§13)

> **Note 2026-10-20 (issue 9 §14):** the root cause of this read's cost is the table layout of `pulse.transfers` (911 day partitions, 2,985 tiny parts frozen on the no-merge cold tier). The ideal fix for every reader of the table is the re-layout in `tables/transfers.md` §3a. Program rule since 2026-10-20 (`CONTEXT.md` §2 rule 11): no per-token birth-day bounds as a cost fix.

The page already holds every row's `block_time`, and that value alone decides which day part the row is stored in.
- Carry `min_bt` and `max_bt` next to each finished launch's keys.
- Add `AND block_time >= ? AND block_time < ?` to `landed_sql`, bound to `[min_bt − 1 day, max_bt + 1 day)`.

**Exactness.** A key the job sent can only be stored in the partition of its own `block_time`, which lies inside the bound. So the bounded query returns every row the unbounded one returns for these keys (MEASURED on a live statement: same 562 rows, same hash, §2.2). The day of padding is only a margin; it costs 2 to 3 parts instead of 1.

**Edge case.** Could another writer (the live writer, the hot walk) store the same key with a different `block_time`, and so in another partition? Only if two sources disagree on a slot's block time.
- That is INFERRED impossible: both take it from the chain.
- It is harmless even if it happened. The check needs *this* job's row present; a copy in another partition is a duplicate that the table's per-partition dedup would never merge anyway.

**Cost (ESTIMATE).**
- Batches range from 9 to 100 launches. A 100-launch batch over ~3 parts touches ~100 × 3 granules ≈ 2.5 M rows at most; the sample read 260 K for 9.
- That gives **≤ 0.05 TB/day instead of 1.9-2.9 TB/day**.
- Change size: one SQL string, two fields on `Finished`, the bind, and a test pinning the bound. It touches only `transfers_backfill.rs`.

**Value.** It is worth it only while the job runs.
- (10-12 estimate, superseded) ~10 days × ~2.4 TB ≈ 20-25 TB.
- **10-16 (§2.6):** the check now runs at ~5.7 TB/day and `done` is ~6-7 days out. Bounded, the in-flight cold band (08-25 → 08-28) costs ~0.9 TB/day while it lasts, the rest of the tail ~40 GB/day (ESTIMATE from the two EXPLAINs). Shipped in ~2 days it saves **~20-25 TB**; **each day of delay costs ~5-5.7 TB.**

**Exact change (PROPOSED, 10-16; only `crates/st-indexer/src/transfers_backfill.rs`):**
- `Job` and `Finished` gain `bt: Option<(i64, i64)>`: min and max `block_time` in ms of the rows the job sent. Folded in the page handler next to `job.keys.extend(keys)` (:1466) from `y.rows[*].block_time` (the value `TransferRow::from_record` stores unchanged, `persistence/clickhouse.rs:18384`). `push_unproven` / `finish_mint` carry it; a launch with no rows has `None` and adds nothing.
- New pure `landed_time_bound(batch) -> Option<(i64, i64)>`: `lo` = start of the UTC day of the batch's min `block_time` minus 1 day; `hi` = start of the UTC day after the max `block_time` plus 1 day (exclusive).
- `landed_sql` becomes `SELECT mint, slot, signature, event_index FROM pulse.transfers WHERE mint IN ? AND slot >= toUInt64(?) AND slot <= toUInt64(?) AND block_time >= fromUnixTimestamp64Milli(toInt64(?)) AND block_time < fromUnixTimestamp64Milli(toInt64(?)) LIMIT 1000000` (the same time idiom as `worklist_sql` :351); `prove_and_persist` (:1480) binds `lo`, `hi`. `landed_prefix`, `should_rewalk`, `rewind` and the `done` rule are untouched.
- Tests: (a) the bound contains every key's `block_time` with at least one whole day each side, including rows at 23:59:59.999 and 00:00:00.000 and a batch spanning many days; (b) `landed_sql` contains both `block_time` predicates and 5 binds (the existing `matches('?').count() == 3` assertion moves to 5); (c) a batch whose launches have no rows still skips the read; (d) the bound comes from row `block_time`, not slot.

### 5.2 Writer commit acknowledgement instead of a read (the workload map's FIX UPSTREAM)

The writer already knows each insert's outcome. An acknowledgement path exists for card rows, but not on the old-partition lane this job uses.
- It would remove the read entirely: ~0.05 TB/day more saving than 5.1.
- It needs new plumbing through a lane that batches across sources and sheds, and the job ends in ~2 weeks.

**Not recommended:** much more code and risk for ~0.05 TB/day on a finite job.

### 5.3 Finish sooner: raise the credit cap (a spend decision, §9)

`TRANSFERS_BACKFILL_CREDITS_PER_HOUR` = 60,000 (~$0.30/h, ~$7/day).
- (10-12) Doubling it roughly halves the days left (INFERRED; the Helius limiter and writer flush horizon must keep up).
- **10-16: moot for the rest of the job (INFERRED, §2.6).** The main walk is over; the resume runs ~4,070 pages/h, below the 6,000/h cap, held back by proof latency (200 launches in flight, cold flush ≤ 2 h). More credits would not move `done`.

### 5.4 Rejected

- **Probe less often** (e.g. every 10 minutes): the cost is per probe, so this only divides it, and it slows the cursor.
- **Skip the probe:** breaks invariant 1. Correctness is not traded for reads (C1).
- **Change the table's sort key:** a 45 GiB rewrite for a job that ends this month.

---

## 6. The plan (PROPOSED)

| Step | What | Depends on |
|---|---|---|
| 1 | Bound the landed check by day (5.1), behind no flag: same proof, fewer parts. Test: the bound covers every key's `block_time`; the SQL contains the partition predicate. PR to dev, then main with the next promotion | nothing |
| 2 | After deploy: the 24 h after-numbers (landed GB/day, rows/call; `rewalk` still 0; cursor still advancing) into this file and `solved-todo-later.md` | 1 |
| 3 | When `done = 1`: confirm the loop exited (no `transfers_backfill` shape in `query_log`); hand off to issue 5 (its transfers bound T1 and `COHORT_RESETTLE` wait on `done`) | the job |

---

## 7. Expected effect (ESTIMATE)

| | Today | After step 1 | After `done` |
|---|---:|---:|---:|
| Landed check | 1.9-2.9 TB/day | ≤ 0.05 TB/day | 0 |
| Trade filter | ~0.006 TB/day (fixed 10-12 by issue 4) | same | 0 |
| Worklist + graduation reads | ~0.07 TB/day | same | 0 |
| **Family** | **~2.2-2.9 TB/day** | **~0.1 TB/day** | **0** |

---

## 8. Unknowns and how each is settled

| # | Unknown | Settled by |
|---|---|---|
| U1 | Exact pages left in the capped tail (how many resume rounds) | **Partly measured 10-16 (§2.6):** 819 closed + 48 re-capped in the first ~9 h (5.5 % need another round), ~91 closed/h, ETA 6-7 days. Settled by a daily count of `done = 1` vs re-capped rows in `transfers_backfill_capped` |
| U2 | Whether any other writer stores a transfer key with a different `block_time` | **Sample 2026-10-12: 0 of 1,014 keys (52 launches, §2.5).** **10-16: live 69-launch batch, bounded count 24,514 = live result 24,514; 0 rows of those keys elsewhere in [08-31, 10-01).** Not blocking either way: the bounded result is a subset of today's, so it can never prove more; a mismatch could only cause one extra re-walk, which writes this job's own copy inside the bound. Full answer: the 24 h after-number `rewalk` stays 0 |
| U3 | Cost of a full 100-launch bounded check | **Settled 2026-10-12 (§2.5):** the largest real batch in 24 h is 52 launches; its bounded EXPLAIN is 13 parts / 752 K rows vs 1,943 / 67.2 M. ESTIMATE ~20-30 GB/day bounded. **Revised 10-16 for the resume phase:** ~150x on fresh days, only 6.3x on the cold 08-25 → 08-28 days (300-500 unmerged parts each), so ~0.9 TB/day while in-flight stragglers sit there, ~40 GB/day after. Confirmed by the step-2 after-numbers |
| U4 | Why `unproven` sits at exactly 200 | INFERRED 10-16: the 200-row capped read waits on proof of its rows (cold flush ≤ 2 h). Not blocking. Settled after deploy by closes per hour vs the old-lane flush cadence |

---

## 9. Product / spend decisions (genuine, for Anand)

- **S1 (optional).** Raise `TRANSFERS_BACKFILL_CREDITS_PER_HOUR` to finish sooner (5.3)? Not needed for the read saving; it only moves the date the window is complete. Default: leave it at 60,000. **10-16: recommend no.** In the resume phase the job uses ~4,070 pages/h of the 6,000 allowed; credits are not what holds it back (§2.6).

There is no implementation choice to make: 5.1 is decided by the measurement in §2.2.

## 12. Plan v2 (2026-10-16, PROPOSED, discussion only): zero landed-check reads, no transfer lost

Goal (Anand 10-16): the landed-check I/O goes to 0 and no transaction is ever lost, including when the indexer is killed. Evidence: `14-whole-flow-2026-10-16.txt` plus §2.6-2.8.

### 12.1 What the flow is today (MEASURED, code `68b8d6966`)
1. The job walks a launch, derives rows, and hands them to the writer channel (`send_writer_batch`).
2. Rows older than the live window go to the writer's old-partition lane and wait in memory up to 2 h or 25,000 rows per day partition. The writer then probes ClickHouse for rows already present, inserts, and on success marks the chunk COMMITTED (`fold_committed_chunk`, `note_mints_committed_now`). If the insert cannot succeed, it sheds and records the range in `pulse.shed_ranges`.
3. The job does not know the outcome, so every minute it reads `pulse.transfers` to find out (4.1 TB / 24 h logical, 0.8 CPU-h).
4. The durable cursor moves only over proven launches. On a restart the job resumes there, so rows lost in memory are walked again.
5. Deploys: 1 replica, RollingUpdate maxSurge 1 / maxUnavailable 0, leader lock (the new pod waits until the old one lets go), grace 60 s, old lane gets 20 s to flush at shutdown. `shed_historical` 0 in 14 days, so deploys flush in time (INFERRED). The one real loss path seen is a hard kill: 1 OOM on 10-12.

The writer already knows the exact moment each row is committed. The job pays a read only to learn what the writer already knows.

### 12.2 The change: a commit receipt from the writer instead of a read
- **Writer side (`persistence/clickhouse.rs`, both transfer arms):** for rows with `source = Backfill` only, the writer reports each row's key back to the job on a receipt channel. It reports the key at one of three outcomes:
  - **committed**: the old-lane commit arms, including an ambiguous attempt the existing read-back proved, plus the live transfers inserter's commit, because rows from 09-20 onward may be under the old-partition age.
  - **already present**: dropped by the pre-existence probe; the row is in the table, so this counts as committed.
  - **lost**: shed, or refused past retention.
- **Job side (`transfers_backfill.rs`):** each unproven launch keeps its set of outstanding keys.
  - A committed receipt removes a key.
  - A launch with an empty set is proven, and the cursor moves exactly as today (`landed_prefix` rule unchanged).
  - A lost receipt re-walks that launch right away, instead of after 6 h.
  - `landed_sql` and its read are removed. **Landed-check reads: 0.**
- **Kill safety (the case Anand raised):** the receipts live in the same process as the buffer. If the indexer is killed, both are gone together, and the durable cursor was only moved over receipted launches. The new process resumes from the durable cursor and walks those launches again from Helius, the chain being the source of truth. **No row is lost.** The cost of a crash is re-walk credits: in the resume phase, up to ~2 h of work, ~8 K pages ≈ 80 K credits ≈ $0.40 (ESTIMATE).
- **Commit strength:** `insert.end()` OK means ClickHouse wrote the part. The landed check reads that same state today, so this is no weaker (INFERRED). `fsync_after_insert` stays off; a ClickHouse node power loss is out of scope for both designs.

### 12.3 Deploy handover (Anand's idea)
- Moving the in-memory buffer to the new pod during a deploy is possible, but it adds a cross-pod transfer path, and it cannot help on an OOM or node loss, which is the only loss seen.
- With receipts it is not needed for correctness: anything not committed is walked again.
- To make deploys cost no re-walk, use the drain the code already has. On SIGTERM the old pod flushes its old lane before the new pod takes the leader lock. Measure the shutdown flush time on the next deploys. If it ever nears 20 s, raise the old-lane shutdown budget within the 60 s grace, or raise the grace. No buffer transfer.
- So: deploys lose nothing and cost nothing; a hard kill loses nothing and costs one short re-walk.

### 12.4 Tests (pin the rules)
- A launch is proven only when every key has a committed or already-present receipt; one missing key holds it and every launch after it.
- A lost receipt makes the launch re-walk and never moves the cursor past it.
- A simulated kill (receipts dropped, durable cursor kept) re-walks exactly the unproven launches.
- Receipts are sent only for `source = Backfill`; live transfers get no receipts and keep their cost.
- The production half of `transfers_backfill.rs` contains no `FROM pulse.transfers` read.
- Writer tests: each commit, ambiguous-landed, pre-existence-drop and shed arm sends its receipt once.

### 12.5 Rollout
- Behind a flag (`TRANSFERS_BACKFILL_RECEIPTS`, default off). With it off, today's check runs unchanged as the fallback.
- PR to dev; Anand merges and promotes; then the flag on in prod.
- Staging cannot run the job, because staging never connects to Helius.
- After-numbers (24 h): the landed shape is gone from `query_log`; receipts committed/lost counts; `rewalk` and `unproven`; the cursor and capped closes keep moving.

### 12.6 What stays (MEASURED, 24 h)
- The writer's own probes for transfers (`persist_probe`): 21.9 GB.
- The capped-list poll: ~2,750 reads, 6.5 GB. Could be held in memory (the job is that table's only writer); optional.
- Trade filter ~12 GB and worklist ~2 GB.
- None is part of the proof.

### 12.7 Timing (INFERRED)
- The job ends ~10-22 to 10-24. Build, review and promotion take ~2-3 days, so in this run receipts save a few days.
- The same receipt fits the per-mint trade walk, which today uses the `TradeFlush` barrier plus a key read-back. That is the lasting value, for any future backfill.
- Writer changes touch every ingest path, so the flag stays off until reviewed.

## 13. Build (2026-10-16, go from Anand: "go ahead, build it with the capped list in memory")

- Clone `~/TrenchersAI/st-wt-transfers-receipts`, branch `feat/transfers-backfill-receipts`, cut from origin/dev `43933ea61`. Commits: `d95413148` (feature), `243c00cc2` (Greptile review 1 fixes), `0df1dbe5f` (log narrowing).
- Files changed:
  - `transfer_receipts.rs` (new): a process-local inbox with a 2 M cap; overflow only sends proofs to the fallback.
  - `persistence/clickhouse.rs`: `OldLaneRow::receipt_key`, plus hooks at the commit arm, the pre-existence drop, the 3 admit sheds, the retention refusal and the insert-failed shed.
  - `transfers_backfill.rs`: `prove_by_receipts`, a fallback probe after 3 h, and the capped RAM copy.
  - `docs/architecture/st-indexerd.md`.
- Flags (default off): `TRANSFERS_BACKFILL_RECEIPTS`, `TRANSFERS_BACKFILL_CAPPED_IN_MEMORY`. Manifests unchanged: turning the flags on is Anand's hand step after promotion.
- Greptile local review 1 (0/5) found two real receipt holes, both fixed:
  - (a) The in-chunk dedup may keep another producer's copy of a key, so a dropped backfill copy was reported landed before the survivor was inserted. Now keys report for every transfer row (any source), and a dropped key reports only when no copy survives.
  - (b) The ambiguous-attempt arm's `old_row_exists` matches `(slot, signature, event_index)` WITHOUT the mint, so for transfers it can match another mint's row. That arm now sends no receipt; the fallback probe decides those rows.
  - It also flagged scope against the old Linear text. The Linear connector was not connected, so the scope update could not be posted to TRE-6770; it is in the PR description.
  - Review 2: **5/5, no findings**.
- **Defect found, NOT fixed here (out of scope):** `old_row_exists_sql` (`persistence/clickhouse.rs:3010` at `68b8d6966`) omits the scope column (mint) for `pulse.transfers`. After an ambiguous insert, a different mint's row with the same `(slot, signature, event_index)` makes the writer accept the chunk as landed and drop it, so transfer rows of any producer can be lost silently. INFERRED from code; how often it happens is UNKNOWN (count the "already present server-side" log line for table=transfers). Needs Anand's call to open as its own issue.
- Lost receipts do not rewind at once (a row the writer always refuses, e.g. past retention, would loop); they wait for the 6 h rewind as before.

---

## 10. Rules for working on this issue

- Correctness first (C1). The cursor must never pass a launch whose rows are not proven present.
- Production is read-only: `evidence/06-transfers/chq.sh <file> < sql`, or `kubectl --context franktrench-production-admin -n trenchers exec -i clickhouse-0 -c clickhouse -- clickhouse-client --readonly 1 -q "<SELECT>"`. A data-table read must be bounded, `EXPLAIN ESTIMATE` first, < 2 GB / 20 M rows. `pulse.transfers` is 458 M rows / 45 GiB: never read it without a `mint IN` list.
- Prometheus: port-forward `svc/monitoring-kube-prometheus-prometheus` (namespace `monitoring`) to 19171, `evidence/06-transfers/pq.sh`, filter `namespace="trenchers"`, stop the port-forward after.
- Code: read-only at the deployed tag via `git -C /home/anand/TrenchersAI/solana-terminal show/grep`. Never checkout, pull or modify that repo. Never run cargo.
- Keep this file and the evidence folder current in the same turn. Commit in `/home/anand/TrenchersAI/architect`, no Co-Authored-By Claude trailer.

---

## 11. History

- 2026-10-19: **CLOSED** on Anand's go. Issue 6 = the landed-check read cost; it is fixed and cleaned up. The backfill job is not issue 6's work: its Helius credits (~150 K/day billed, ~2.5 M to finish, ESTIMATE), its finish (~10-30), its disarm at `done` and the speed-up proposal below (`TRANSFERS_BACKFILL_MAX_TX_PER_MINT=10000`) go to its owner shri-prakhar. Branches `feat/transfers-backfill-receipts`, `chore/transfers-backfill-receipts-flags`, `chore/transfers-backfill-receipts-cleanup`, CI branch `tre6770-receipts` and the clone deleted. Reads after merge: `21-reads-after-merge-2026-10-19.txt`.
- 2026-10-19: speed-up PROPOSED (awaiting go). Pace is bound by 200 launches in flight (`WORKLIST_BATCH`) x the writer's 2 h cold flush, and each resume reads only 2,000 tx (`TRANSFERS_BACKFILL_MAX_TX_PER_MINT`) before re-parking: 24 h = 853 closed, 1,740 re-parked. Credits 18.7 K/h est vs the 60 K/h cap; rows sent 17 K/h; old-lane drops 0; pod memory peak 19.3 of 20 GiB. Proposal: manifest PR setting `TRANSFERS_BACKFILL_MAX_TX_PER_MINT=10000` (lane key unchanged, cursor kept, proofs unchanged; same total credits, ~3x rate, capped by 60 K/h). ESTIMATE done ~10-23 instead of ~10-30. Evidence `20-speed-2026-10-19.txt`.
- 2026-10-19 15:00Z: cleanup stage 1 live. st#3590 merged 10-18 14:23Z (`f41f82863`), prod `97913ebbf`; no flag env on the pod. Backfill reads 0.36-0.72 GB/day, 0 landed checks; receipts landed 65,741 since boot, lost 0; rewalk 0, fallback 0 over 2 days; 9,584 capped open (~850 closes/day, slower than 10-18 after the restarts). Evidence `19-day2-2026-10-19.txt`.
- 2026-10-18 09:05Z: 24 h check. Backfill `read_bytes` 0 TB since go-live (10-17 00:00-09:05Z was 2.346 TB, before the deploy). Receipts landed 110,006 / lost 0 / overflow 0; fallback 0; rewalk 0; capped_load 1; 1,505 capped closed (10,619 open); 0 restarts. M01, M02, M03, M05 PASS; M04 runs to 10-24. st#3590 merged dev into the branch (`6d9f21dda`) to clear dev's clippy red. Evidence `18-24h-check-2026-10-18.txt`.
- 2026-10-17: cleanup stage 1 PR **st#3590** into dev (`a5ce62079`, local Greptile 5/5): both flags removed, `prove_by_probe` and the every-time capped `LIMIT 200` read deleted; fallback probe, done-time table check, one-time load and 6 h rewind kept; env lines out of both manifests. Merge after the 24 h check.
- 2026-10-17 09:36Z: **LIVE in prod.** Deploy `f16360f82` (contains st#3557 + st#3565), st-indexerd ReplicaSet 09:02:34Z, lane start 09:05:30Z with `receipts=true capped_in_memory=true`; resumed from the cursor (355,492 done); `open capped rows read into RAM open=12124`. First 31 min (MEASURED, `17-after-deploy-2026-10-17.txt`): landed check **0 calls** (before: 55/h, ~256 GB/h); capped-table reads 2 (the load) vs ~300/h before; receipts landed 51, lost 0, overflow 0; fallback probe 0; rewalk 0; credits unchanged (~23 K / 30 min). Most receipts wait on the 2 h cold flush, so the 24 h checks stay open.
- 2026-10-17 ~07:00Z: st#3565 (flags) merged to dev 10-16 19:16Z. Not in prod: no promotion yet, and prod st-indexerd was rolled back to `68b8d6966` at 2026-10-16 20:54Z (new ReplicaSet, not via the deploy workflow; cause not known here). Next: promote dev → main and deploy.
- 2026-10-16 18:51Z to 19:01Z (UTC): stop tried and undone. Anand asked to stop the Helius spend; I set `TRANSFERS_BACKFILL_ENABLED=0` on prod (backfill credits went to 0), then Anand said not to stop it and I removed the switch. The backfill resumed from its durable cursor (355,492 launches done, capped resume). Disarm PR st#3566 closed. During this, ClickHouse was OOMKilled at 18:56:43Z (restart 11, back 18:57:05Z) and the second standby exited twice on connect errors before going Ready (the old leader kept serving). The extra indexer rollouts may have added to ClickHouse memory pressure (INFERRED). Evidence `16-stopped-2026-10-16.txt`.
- 2026-10-16: I6-T-CLEAN rewritten to the program rule (`solved-todo-later.md` top): stage 1 removes both flags and deletes the old every-minute probe and capped read once the checks pass, keeping the 3 h fallback probe, the one-time capped load and the 6 h rewind as fail-safes; stage 2 after `done` disarms the window and removes the branches, clone and task CI. The earlier text only said "unset the flags", which would have switched the old read back on.
- 2026-10-16: flags PR **st#3565** into dev (Anand asked): `TRANSFERS_BACKFILL_RECEIPTS=1` and `TRANSFERS_BACKFILL_CAPPED_IN_MEMORY=1` on st-indexerd in prod (after the `transfers-backfill-arm.sh` block, so the script keeps them) and staging (inert: no `TRANSFERS_BACKFILL_FROM`, no Helius).
- 2026-10-16 18:02Z: st#3557 merged to dev (`718b277e9`). Hosted Greptile 5/5; workspace tests green (51 min). The PR lint job was red only on issue 1's `exact_counters.rs` fmt carried from dev, fixed on dev by st#3558. Docs audit: CONTEXT.md issue 6 row and the evidence index row for `14-…` brought current.
- 2026-10-16 ~15:45Z: Plan v2 built on `feat/transfers-backfill-receipts` (§13); local Greptile 5/5 after fixing two receipt holes; writer defect `old_row_exists` without mint recorded.

- 2026-10-16 ~15:10Z: Plan v2 (§12): writer commit receipts replace the landed read (0 reads); kill safety from the durable cursor + re-walk; deploy drain instead of buffer transfer. Discussion only.

- 2026-10-16 ~14:50Z: is the check needed (`13-…`): yes. Rows wait up to 2 h in writer memory; 1 OOM kill (10-12 ~07:40Z) and 11 rollouts in 6 days; ~1,550 in-flight transfer rows at 07:14:54 never marked recovered. The check holds the durable cursor behind them so a restart re-walks. Keep as is.

- 2026-10-16 ~14:25Z: need check (`12-need-check-…`): 0.8 CPU-hours/day (0.8 % of the 4-core limit), 22.9 GB disk, 2.6 GB blob; the TB figure is cache-served logical bytes. Recommendation changed to no build; let the job end.

- 2026-10-16 14:13Z: re-check (`11-recheck-…`). Image `68b8d6966`, backfill code unchanged. Main walk done (cursor 451,057,743); capped resume since ~04:00Z, 13,626 open / 819 closed; landed check 4.1 TB in 24 h and ~5.7 TB/day pace (same batch re-read every minute while cold flushes land); `rewalk` 0. Day bound measured on the live batch (6.3x, cold days with 300-500 unmerged parts) and on the next batch (~150x); equivalence on the live batch (24,514 = 24,514, 0 outside). S1 now moot (proof-bound, not credit-bound). ETA `done` 10-22 to 10-24. Code change unchanged, awaiting go.

- 2026-10-12 13:00Z: re-check (`10-recheck-…`): nothing moved since research; 2,374 GB in the last 24 h; image now `cdf46151d` with the same backfill code; U3 settled by EXPLAIN (52-launch batch, 67.2 M → 752 K rows); U2 sample 0 of 1,014 keys. Code change specified, awaiting go.
- 2026-10-12: research (read-only). Landed check measured and taken apart; bounded variant proven identical on a live statement; trade filter found already fixed by issue 4's re-layout; progress and ETA measured.
