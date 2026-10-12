# Issue 6 · The transfers backfill re-reads the whole `pulse.transfers` table to prove its own rows landed
**Linear:** [TRE-6770](https://linear.app/trenchersai/issue/TRE-6770) (related: TRE-6288 issue 5, TRE-6190 issue 4)

**Status:** RESEARCH DONE 2026-10-12 (read-only). Nothing built, nothing changed in production. Discussion mode: no code, PRs or infrastructure changes until Anand says go.
**Owner:** Anand · **Opened:** 2026-10-12
**This file is self-contained.** A new session needs only this file and its evidence folder `evidence/06-transfers/` (start at `00-INDEX.md`). §10 holds the rules.

**Labels:**
- **MEASURED:** a production number with its query, or code at the deployed commit `a398274d4` with file:line.
- **INFERRED:** follows from measured facts or code, but not checked directly.
- **ESTIMATE:** arithmetic on measured rates.
- **PROPOSED:** a recommended design.
- **UNKNOWN:** not established; §8 says how to settle it.

**Deployed image:** st-indexerd `cdf46151d` since 2026-10-12 12:18:24Z (promotion #3411; before that `a398274d4`). `git diff a398274d4 cdf46151d -- transfers_backfill.rs` is empty and the file last changed in `41f300ec5` (10-06), so the code read here is what has run all week (MEASURED).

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

### 5.1 Recommended: bound the landed check by the rows' own day (PROPOSED)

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
- If it ships in ~3 days and the job runs to ~10-25, it saves ~10 days × ~2.4 TB ≈ **20-25 TB**.
- Each day of delay costs ~2.4 TB.

### 5.2 Writer commit acknowledgement instead of a read (the workload map's FIX UPSTREAM)

The writer already knows each insert's outcome. An acknowledgement path exists for card rows, but not on the old-partition lane this job uses.
- It would remove the read entirely: ~0.05 TB/day more saving than 5.1.
- It needs new plumbing through a lane that batches across sources and sheds, and the job ends in ~2 weeks.

**Not recommended:** much more code and risk for ~0.05 TB/day on a finite job.

### 5.3 Finish sooner: raise the credit cap (a spend decision, §9)

`TRANSFERS_BACKFILL_CREDITS_PER_HOUR` = 60,000 (~$0.30/h, ~$7/day).
- Doubling it roughly halves the days left (INFERRED; the Helius limiter and writer flush horizon must keep up).
- That halves the remaining read cost even without 5.1.
- With 5.1 shipped, the reads no longer matter and this is only about when the data is complete.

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
| U1 | Exact pages left in the capped tail (how many resume rounds) | After the main walk, `st_indexer_transfers_backfill_pages_total` vs open rows in `transfers_backfill_capped` per day |
| U2 | Whether any other writer stores a transfer key with a different `block_time` | **Sample 2026-10-12: 0 of 1,014 keys (52 launches, §2.5).** Not blocking either way: the bounded result is a subset of today's, so it can never prove more; a mismatch could only cause one extra re-walk, which writes this job's own copy inside the bound. Full answer: the 24 h after-number `rewalk` stays 0 |
| U3 | Cost of a full 100-launch bounded check | **Settled 2026-10-12 (§2.5):** the largest real batch in 24 h is 52 launches; its bounded EXPLAIN is 13 parts / 752 K rows vs 1,943 / 67.2 M. ESTIMATE ~20-30 GB/day bounded. Confirmed by the step-2 after-numbers |

---

## 9. Product / spend decisions (genuine, for Anand)

- **S1 (optional).** Raise `TRANSFERS_BACKFILL_CREDITS_PER_HOUR` to finish sooner (5.3)? Not needed for the read saving; it only moves the date the window is complete. Default: leave it at 60,000.

There is no implementation choice to make: 5.1 is decided by the measurement in §2.2.

---

## 10. Rules for working on this issue

- Correctness first (C1). The cursor must never pass a launch whose rows are not proven present.
- Production is read-only: `evidence/06-transfers/chq.sh <file> < sql`, or `kubectl --context franktrench-production-admin -n trenchers exec -i clickhouse-0 -c clickhouse -- clickhouse-client --readonly 1 -q "<SELECT>"`. A data-table read must be bounded, `EXPLAIN ESTIMATE` first, < 2 GB / 20 M rows. `pulse.transfers` is 458 M rows / 45 GiB: never read it without a `mint IN` list.
- Prometheus: port-forward `svc/monitoring-kube-prometheus-prometheus` (namespace `monitoring`) to 19171, `evidence/06-transfers/pq.sh`, filter `namespace="trenchers"`, stop the port-forward after.
- Code: read-only at the deployed tag via `git -C /home/anand/TrenchersAI/solana-terminal show/grep`. Never checkout, pull or modify that repo. Never run cargo.
- Keep this file and the evidence folder current in the same turn. Commit in `/home/anand/TrenchersAI/architect`, no Co-Authored-By Claude trailer.

---

## 11. History

- 2026-10-12 13:00Z: re-check (`10-recheck-…`): nothing moved since research; 2,374 GB in the last 24 h; image now `cdf46151d` with the same backfill code; U3 settled by EXPLAIN (52-launch batch, 67.2 M → 752 K rows); U2 sample 0 of 1,014 keys. Code change specified, awaiting go.
- 2026-10-12: research (read-only). Landed check measured and taken apart; bounded variant proven identical on a live statement; trade filter found already fixed by issue 4's re-layout; progress and ETA measured.
