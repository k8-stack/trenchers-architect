# Issue 12 · Candle repair re-reads a whole day of trades about 8 times per batch to fix a few buckets
**Linear:** [TRE-7417](https://linear.app/trenchersai/issue/TRE-7417) (related: TRE-6086 issue 3 (phantom cleanup is the repair demand), TRE-7113 issue 8; coordinate with the candle investigation `architect/candles/REPORT.md`, finding K1)

**Status:** PHASE 0 DONE 2026-10-20 (read-only, §13); joint design with K1 proposed (§14). Nothing built, nothing changed in production. Discussion mode: no code, PRs or infrastructure changes until Anand says go for a phase.

**Phase 0 headline (MEASURED, §13):** the ~800 `phantom_finalized` keys a day are not phantoms and not issue 3's cleanup. They come from J7's daily recount, which flags ~280 of the 300 slots it audits; 20 of 20 sampled flagged signatures are finalized, without error, in exactly the flagged slot. Every mint that traded in that ~66-second window gets a whole-day rebuild (754 keys for 10-19 from 14,462 canonical rows, 0 fork twins). T7, the chain-checked phantom detector that actually deletes phantoms, found 0 stored rows in 1,510 skipped slots in 7 days, and wrote 0 repairs in 12. A rebuild from stored trades cannot remove a phantom anyway (`candle_repair.rs:3025-3028`). So ~1.0 TB/day (6-day mean) rebuilds days that were already right. §1 below is the original framing, kept for history.
**Owner:** Anand · **Opened:** 2026-10-20
**This file is self-contained.** Evidence: `evidence/12-candle-repair/`. §11 holds the rules.

**Labels:**
- **MEASURED:** a production number with its query, or code with file:line.
- **INFERRED:** follows from measured facts or code, but not checked directly.
- **ESTIMATE:** arithmetic on measured rates.
- **PROPOSED:** a recommended design.
- **UNKNOWN:** not established; §9 says how to settle it.

**Ownership note.** `candle_repair` code is also the subject of the candle investigation, `architect/candles/REPORT.md` (another session, "awaiting go"). Its finding K1 is about correctness: a repair DELETEs a mint-day's candles, then the re-insert fails on memory, and the day is left empty (1,429 mints on 10-10). It proposes insert-before-delete. **Any change here must be made together with that fix, in one design,** not as a competing PR. This file covers only the read cost.

---

## 1. The problem in plain words

> **Corrected 2026-10-20 (§13.1):** the demand is not issue 3's cleanup. It is J7's false `phantom_finalized` flags, mapped to every mint traded in the flagged slots. The read pattern below is right; the cause of the demand was not.

When issue 3's cleanup removes a phantom trade (one from an abandoned block), every candle that trade fed is wrong. The repair queue then rebuilds that token's candles for that day: ~750-900 token-days a day, reason `phantom_finalized`.

The repair works in batches of up to 64 tokens for one day. Each batch:
- **runs about 8 separate reads of raw `pulse.trades` for that day:** three INSERT…SELECTs (1-second SOL, USD and quote candles), a "missing" check, two "unrated" checks and two count checks;
- **reads ~35-41 M rows each time,** essentially the whole day partition, because the `mint` bloom filter cannot skip much when 64 tokens are scattered across the day.

So one batch reads a full day of trades about 8 times, to rebuild **whole days**, when a phantom affects only the seconds and minutes it was in. On 10-19 that was 16 batches, 255 big reads and **1.09 TB**; the family is a steady **~1 TB a day**.

---

## 2. Live metrics (MEASURED)

### 2.1 Trend (`01-daily-and-hash.txt`)

| Day | Calls | TB | M rows/call (all statements) |
|---|---:|---:|---:|
| 10-14 | 4,750 | 1.04 | 0.99 |
| 10-15 | 4,725 | 0.96 | 0.93 |
| 10-16 | 4,673 | 1.05 | 1.03 |
| 10-17 | 4,785 | 0.91 | 0.87 |
| 10-18 | 4,741 | 0.97 | 0.92 |
| 10-19 | 4,790 | 1.10 | 1.03 |
| 10-20 to 11:34Z | 2,498 | **1.54** | 2.73 |

The jump on 10-20 is not explained yet. It may be the candle investigation's re-run of the 10-10 hole, or a larger batch (U3).

### 2.2 The big reads, 10-19 (`02-per-job.txt`)

4,790 statements in all. Only the **255 reads of more than 1 M rows matter: 1.091 of the 1.098 TB.** The rest are ~4,500 small bookkeeping statements.

| Statement | Kind | Runs | GB | M rows/run |
|---|---|---:|---:|---:|
| `INSERT INTO pulse.candles_q_1s … SELECT … FROM pulse.trades` | Insert | 16 | 174 | 38.8 |
| `INSERT INTO pulse.candles_usd_1s …` | Insert | 16 | 158 | 38.9 |
| "missing" check (1m re-derivation vs priced) | Select | 16 | 155 | 38.9 |
| `INSERT INTO pulse.candles_1s …` | Insert | 16 | 149 | 35.3 |
| "unrated" check | Select | 16 | 148 | 38.7 |
| "unrated" check, with minute list | Select | 14 | 139 | 41.5 |
| per-mint trade counts | Select | 32 | 129 | 17.5 |
| `count()` check | Select | 32 | 34 | 17.3 |
| break-key read | Select | 96 | 5 | 1.1 |

There were 16 batches of the `candles_1s` insert. They ran 05:00-09:00Z, with 64 tokens in each batch except the last, which had 4.

### 2.3 The queue (`03-queue.txt`; `pulse.candle_repair_queue`, ReplacingMergeTree, key `(day, mint)`, 35,059 rows)

| Reason | done | failed | Days |
|---|---:|---:|---|
| `phantom_finalized` | 24,082 | **2,866** | 09-09 → 10-19 |
| `fork_reinclusion` | 2,519 | 234 | 09-26 → 10-08 |
| `operator` | 2,166 | 0 | 10-16 |
| `formula_0127` / `formula_0122` | 2,014 / 1,044 | 86 / 42 | 09-22 → 09-28 |
| `fold_parity` | 2 | 0 | |

Per day since 10-15: `phantom_finalized` 891, 794, 777, 799, 754 (done). The 3,228 failed rows (09-22 → 10-10) are the candle investigation's K1 territory.

---

## 3. How it works today (MEASURED from the statements; code map not yet written, see U1)

For each batch of up to 64 tokens on one day, the repair:
1. re-derives `candles_1s`, `candles_usd_1s` and `candles_q_1s` from raw trades, one INSERT…SELECT per table, each reading the day's trades for the batch;
2. checks the result: a "missing" re-derivation of 1-minute bars vs priced bars, two "unrated" counts, and per-mint trade counts. Each check reads raw trades again.

Per the candle investigation, the repair DELETEs the mint-day first (lightweight delete), and `MAX_ATTEMPTS=5` marks the row `failed`.

---

## 4. What must stay exact (invariants)

1. After a repair, every candle bucket of the token-day equals the aggregation of its stored canonical trades (1s, USD, quote, and the 1m tables derived from them).
2. A failed repair never leaves a bucket emptier than before (K1; the candle investigation's fix).
3. The checks still prove the repair, without re-reading what was just written from the same source in the same pass.

---

## 5. Options, ranked

### 5.1 Repair only the affected buckets (PROPOSED; together with the K1 redesign)

- A phantom (or a re-included fork trade) has a known `block_time`, and a 1-second bucket depends only on the trades inside it. So the repair needs to rebuild only the seconds (and the minutes, for 1m) that held a changed trade.
- Read the batch's raw trades only for those time ranges: `mint IN (…) AND block_time IN [bucket ranges]`. That is a few seconds per phantom instead of a whole day.
- **Exact** by construction (invariant 1).
- **Cost (ESTIMATE):** ~800 phantoms a day × a few buckets each → kilobytes of rows instead of ~40 M rows × 8 × 16. **~1.1 → < 0.05 TB/day.**
- Fits K1's insert-before-delete: replace the affected buckets, with a version column or build-then-swap, instead of deleting the day.

### 5.2 Read once per batch, not ~8 times (PROPOSED, if 5.1 is not taken)

- Stage the batch's day of trades once: one INSERT…SELECT into a short-lived staging table, keyed by mint. Then derive the three 1s tables and run the checks from it, or check against the candles just written (invariant 3).
- **Cost (ESTIMATE):** 8 → 1-2 day scans per batch, **~1.1 → ~0.2 TB/day.**

### 5.3 Fewer batches per day (PROPOSED, small)

- Grouping a day's repairs into fewer, larger batches cuts the number of whole-day scans.
- Bounded by the memory limit that caused K1 (3.73 GiB per query), so it only helps together with 5.2 or 5.1.

### 5.4 Rejected

- **Skip the checks:** they prove the repair (C1).
- **Repair less often or let phantoms stand:** wrong candles (issue 3).

---

## 6. The plan, in phases (PROPOSED)

| Phase | What | Depends on |
|---|---|---|
| 0 | Code map of `candle_repair` (U1); explain the 10-20 jump (U3); agree one design with the candle investigation's K1 fix | candle investigation |
| 1 | Bucket-scoped repair (5.1) with insert-before-delete, in the same PR as K1 | phase 0 |
| 2 | If phase 1 is not taken: stage once per batch (5.2), and checks read the candles just written | phase 0 |

---

## 7. Expected effect (ESTIMATE, 10-19 rates)

| | 10-19 | After phase 1 | After phase 2 only |
|---|---:|---:|---:|
| `candle_repair` | 1.10 TB/day | < 0.05 | ~0.2 |

---

## 8. Defects found (to be filed in `architect/redesign/FINDINGS.md` only when Anand says)

- **R1.** One repair batch reads the same day of raw trades ~8 times (three inserts + five checks).
- **R2.** Repairs rebuild whole token-days when only the buckets holding a changed trade are affected.
- **R3 (in REPORT.md as K1).** Delete-then-insert leaves empty days when the insert fails; 3,228 failed rows are in the queue.

---

## 9. Unknowns and how each is settled

| # | Unknown | Settled by |
|---|---|---|
| U1 | The repair's code: where each statement is built, how batches are formed, the delete step, attempts | **SETTLED 10-20, §13.2** |
| U2 | How many buckets one phantom touches (seconds, minutes) and whether any repair reason needs a whole-day rebuild (`formula_*`, `operator` rebuilds do) | **SETTLED 10-20, §13.4** |
| U3 | Why 10-20 shows 2.7 M rows/call and 1.54 TB by 11:34Z | **SETTLED 10-20, §13.3** (operator re-drive of 2,166 keys, one-off) |
| U4 | The memory ceiling of a larger batch | `query_log` `memory_usage` of the inserts per batch size (64 mints ~1.0 GiB, 256 mints 1.32 GiB; §14.9) |

---

## 10. Product decisions (genuine, for Anand)

None. The one coordination question is which session builds it: this issue or the candle investigation, which already owns the K1 redesign of the same code. That decision is Anand's.

---

## 11. Rules for working on this issue

- Correctness first (C1). A repair must leave every bucket equal to its stored trades. A failed repair never empties a bucket. The checks stay.
- Coordinate with the candle investigation (`architect/candles/`); do not open a competing PR on `candle_repair`.
- **Production is read-only:**
  - ClickHouse: `evidence/12-candle-repair/chq.sh <file> < sql`, or `kubectl --context franktrench-production-admin -n trenchers exec -i clickhouse-0 -c clickhouse -- clickhouse-client --readonly 1 -q "<SELECT>"`.
  - Every data-table read is bounded, with `EXPLAIN ESTIMATE` first, under 2 GB / 20 M rows.
- Code: read-only via `git -C /home/anand/TrenchersAI/solana-terminal show/grep`, or `gh api …/contents?ref=` when the sha is not local. Never checkout, pull, fetch or modify that repo, and never `cd` into it inside a command that writes files. Never run cargo.
- Never read or print secrets.
- Keep this file and the evidence folder current in the same turn. Commit in `/home/anand/TrenchersAI/architect`, no Co-Authored-By Claude trailer.

---

## 12. History

- 2026-10-20: research (read-only).
  - Per-statement costs measured: 255 big reads = 99 % of the bytes, ~8 whole-day raw reads per 64-token batch.
  - Queue measured by reason and day: ~800 `phantom_finalized` a day.
  - Overlap with the candle investigation's K1 recorded.
  - `counters_rebuild` was considered first, but issue 1 was reopened for it on 10-20 by its own session, so it is not part of this issue.
- 2026-10-20 (later): Phase 0 (§13): demand traced to J7's false phantom flags, not issue 3; U1-U3 settled; joint design with K1 (§14).

---

## 13. Phase 0 results (2026-10-20, read-only)

Code at the deployed sha **`a9494336b`** (st-indexerd image tag, MEASURED `kubectl get deploy`). File `crates/st-indexer/src/candle_repair.rs` unless named. Evidence files `04`-`10`.

### 13.1 What really writes the ~800 `phantom_finalized` keys a day

| Fact | Label |
|---|---|
| Two producers use reason `phantom_finalized`: (a) the ledger scan, which maps J7's `pulse.ingest_breaks` `phantom_finalized` slots to the (mint, day) of **every trade in those slots** (`phantom_keys_sql` :3101, `consume_break_ledgers` :3278); (b) T7's phantom repair, which confirms a skipped slot with `getBlock`, queues, deletes the rows, queues again (`consistency_jobs/phantom_repair.rs:1441`) | CODE |
| `ingest_breaks` `phantom_finalized`, 10-09 → 10-20: 3,196 rows, **all J7 `open`** (228-300 a day, all written ~05:08Z); **0 T7 `resolved`** rows | MEASURED `04` |
| 20 sampled J7 "first=" signatures (10-19 and 10-20 runs): public RPC `getSignatureStatuses`: **20 of 20 `finalized`, `err: null`, in exactly the flagged slot**. Issue 3 found the same on 10-06 (20 of 20). | MEASURED `04` |
| The 10-20 05:08Z J7 run flagged 281 of 299 audited slots: 14,462 stored rows, **754 mints = the 754 keys done for 20261019**, 66 seconds (22:59:46-23:00:51Z), 2 minutes, **0 rows with a fork twin** | MEASURED `08` |
| T7, 7 days: 1,811 windows, 2.89 M slots audited, 1,510 skipped slots, **0 stored rows in them, 0 rows deleted** (the confirmation gate keeps phantoms out). J7 counted 6,173 "phantom rows" in the same 7 days. | MEASURED `09` |
| A rebuild reads trades as stored; it never removes a phantom ("rebuilt as it stands", :3025-3028). Its dedup collapses only a signature stored at two slots, and those pairs have their own producer (`fork_reinclusion`). | CODE |

**Conclusion (INFERRED from the rows above):** the J7-fed repairs rebuild days that already match their trades. Even a true J7 hit would not be fixed by them. Real phantoms are found and removed by T7, which queues its own repairs. Why J7 is wrong is issue 3's U4 (cross-reference only).

### 13.2 U1 · Code map

| What | Where (a9494336b) |
|---|---|
| Batch size: `DEFAULT_BATCH_MINTS = 2048`, env `CANDLE_REPAIR_BATCH_MINTS`, prod **256** (manifest note: a 1,429-mint batch for 20261010 hit Code 241 at 3.79 GiB vs 3.73 GiB) | :187, :230; `k8s/frankfurt/apps/st-indexerd.yaml:461` |
| **Why 64:** the ledger scan queues at most `BREAKS_PER_SCAN = 64` keys per ledger every `BREAK_SCAN_EVERY = 15 min`; the worker runs each trickle as one batch. 754 keys → 12 batches over ~3 h. The operator re-drive (keys already queued) ran in batches of 256. | :3047, :3050; MEASURED `05` |
| **Day choice:** `next_batch` takes the newest settled day (ended + 2 h, `REPAIR_SETTLE_SECS`) that is not backing off; the load is newest day first | :1363, :266, :1196 |
| Per batch, before any change: `usd_rows_without_rate` (the "unrated" read; a second time with Postgres's minute list when the first finds unrated rows, 14 of 16 batches on 10-19) | `usd_rates_ready` :1114, SQL :977 |
| Trust withdrawal and wait; ring/coalescer `HistoryWriteGuard` | `leased_run` :2649, :2678 |
| Steps: DELETE 1m, DELETE 1s, INSERT 1s (cascade folds 1m); a day past 1s TTL: DELETE 1m, INSERT 1m | `repair_steps` :1246 |
| Each DELETE = 3 lightweight deletes (SOL, quote, USD), `lightweight_deletes_sync = 2`, owner fence | `delete` :1754, `delete_sql` :718 |
| Each INSERT = 3 INSERT…SELECT from `pulse.trades FINAL` (SOL :674, quote :769, USD :845 + `sol_usd_minute` join), dedup `LIMIT 1 BY signature, event_index` over the day plus slot-bounded neighbours | `reinsert` :1790; `dedup_source_sql` :550, `day_slot_bound_sql` :606 |
| Verification (fenced): `raw_rows` count() ×2, `raw_counts` ×2, folded counts 1m, 1s, USD 1m (candle tables), `usd_bars_missing_price` (the "missing" 1m re-derivation) | `verify_fenced` :2057; SQL :895, :916, :924, :1014 |
| **Raw `pulse.trades` reads per batch: 10** (3 inserts, 1-2 unrated, 1 missing, 2 raw_counts, 2 raw_rows), each ~the whole day partition (19-21 M rows, 4.2-4.6 GB per day, MEASURED `07`) | CODE + MEASURED `02` |
| Attempts: `REPAIR_RUNS = 3` rewrites per batch, `STATEMENT_ATTEMPTS = 3`, `VERIFY_TRIES = 4`; `MAX_ATTEMPTS = 5` batch outcomes then `failed` | :249, :252, :257, :262, `state_after_failure` :1340 |

### 13.3 U3 · The 10-20 jump (MEASURED `05`, `06`)

| Window | What | Batches | TB |
|---|---|---:|---:|
| 05-08Z | J7 keys of 20261019 (64 per batch) | 12 | 0.832 |
| 10:15-11Z | **Operator re-drive: 2,166 keys of 20261016** (issue 4 step B, queued 10:16Z), 256 per batch, max 1.32 GiB per statement | 9 | 0.705 |
| all day | queue reads and bookkeeping (~4,600 small statements) | | 0.013 |
| **Last 24 h** | | **21** | **1.55** |

Not the candle investigation's 10-10 re-run (it is not built: `candles/build/PHASE1-repair.md`, unpushed). Steady state is the J7 line: **10-14 → 10-19 mean 1.00 TB/day**.

### 13.4 U2 · Which buckets a change affects, and what is known at queue time

A bucket's state depends only on the trades inside it (`candle_fold_select_sql` groups by mint and bucket, CODE). Two couplings reach outside a bucket: the dedup (a row is dropped if its first-seen twin is within the fork-pair margin, `FORK_PAIR_SLOT_MARGIN = 1,500` slots, :594) and the 0127 main-pool verdict for rows written before 0126, judged per (mint, hour) (`candle_history_source_sql`, INFERRED from :631-640; settle by reading it).

| Change | Buckets that change | Known at queue time? |
|---|---|---|
| J7 flag (today's demand) | none (the trades are canonical, §13.1) | n/a |
| T7 real phantom (rows deleted in skipped slot S) | per mint: the 1s bucket of each deleted row, its minute in every 1m table (SOL, USD, quote), and the bucket of its twin if one is stored (it becomes the kept copy) | yes, inside T7 (slots, keys, twins), but only (mint, day) reaches the queue (`phantom_repair.rs:1441`) |
| `fork_reinclusion` | the buckets of both copies | yes: `trade_key_breaks` holds `slot`, `other_slot`, `signature`, `event_index`, `mint`, `day` (MEASURED `07`) |
| `fold_unproven` | the buckets of one insert block's rows | the writer has the block; only (mint, day) is queued (`fold_proof.rs:792`) |
| `fold_parity` (J4) | a sampled (mint, hour) | the hour; queued as (mint, day) |
| `formula_*`, `operator` | the whole day by definition | whole-day path stays |

The queue row carries only `(day, mint, reason, state, attempts, detail, ver)`; it is a ReplacingMergeTree on `(day, mint)` (MEASURED `07`), so a scope written on it would be lost when two requests for one key collapse. The append-only ledgers do not collapse: `trade_key_breaks` is a MergeTree on `(day, mint, kind)`, `ingest_breaks` one row per slot.

`block_time` never goes backwards across slots: 0 reversals and 0 two-second slots in 18,291 consecutive slots (MEASURED `10`). So a slot window whose first and last slots lie outside a minute holds every row of that minute.

---

## 14. Joint design with K1 (PROPOSED, one change in `candle_repair.rs`)

### 14.1 D0 · Stop the false demand (≈ 1.0 TB/day)

- The ledger scan stops turning J7 `open` slots into candle keys (remove the J7 source from `consume_break_ledgers`, :3285-3287). `fork_reinclusion` and T7's own enqueue stay.
- A J7 claim that should still be acted on goes through T7's chain check first: J7's 300 slots are contiguous, so one `getBlocks` call (public RPC) answers all of them; only a confirmed skipped slot with stored rows becomes a T7 repair (delete, then the scoped candle repair below). Issue 3 owns J7; this is a cross-reference.
- Why this keeps every invariant: no real phantom loses its repair (T7 finds, deletes and queues them); no check is removed; the repairs it stops are rebuilds of days that already equal their trades (§13.1).

### 14.2 D1 · Scope from the evidence, at repair time

- The queue stays the "what" marker. The "where" comes from the append-only ledger for that key: `trade_key_breaks` rows since the key's last `done` (fork pairs today; T7 adds one row per deleted key, kind `abandoned_slot_deleted`, as issue 3 Phase 5 already plans). No new table and no queue migration (C4).
- A key with no scope evidence (`operator`, `formula_*`, `fold_parity`, `fold_unproven`, a pre-0126 row in scope) takes the whole-day path (§14.6).

### 14.3 D2 · Exact read bounds

- Slot window per key: `W = [min(S) − 1,500, max(S) + 1,500]`, on `pulse.trades`' leading sort key, so the primary key prunes it. ESTIMATE: ~3,000 slots × ~97 rows ≈ 0.3 M rows, against ~20 M rows × 10 reads now.
- Rebuild unit = (mint, minute). The minutes `M` are every minute in the time span of the core `[S − 200, S + 200]` where the mint has a stored trade **or** a candle row (a candle that exists only because of the phantom must be removed too). The candle read is `ORDER BY (mint, ts)`, so it is tiny.
- Proof of completeness per minute: the first and last slots of `W` must have `block_time` outside every minute of `M`. Otherwise `W` doubles and the read repeats. Monotone `block_time` (§13.4) makes this exact.

### 14.4 D3 · One raw read per pass

- The deduplicated source rows (same `FINAL` + `LIMIT 1 BY` as today) are read once into a session `TEMPORARY` table (Memory engine, dies with the session, no schema object).
- From it: the three 1s folds into K1's stage tables (`0179`), the "unrated" and "missing" checks, and the source counts.
- The only other raw access is the concurrency fence: `count()` over `W` before and after (primary-key pruned, physical rows), plus the existing `InsertFence` watch of the batch's (mint, day) cells. It is a fence, not a second derivation.

### 14.5 D4 · Swap with K1's stage, check, record, delete, copy

- Order (K1 Phase 1, `d8e7957e4`):
  1. stage;
  2. check the stage against the source counts;
  3. write `'publishing'` to `candle_repair_publish`;
  4. lightweight DELETE of only `(mint, ts ∈ M)` in the six live tables;
  5. copy stage → live (1s copy cascades 1m, `deduplicate_blocks_in_dependent_materialized_views = 1`, one token per family);
  6. write `'published'`.
- **How the 1m tables follow:** all 60 seconds of each minute in `M` are deleted and re-copied, and the 1m row of that minute is deleted first. So each 1m bucket is rebuilt by the cascade from exactly its seconds. A day past the 1s TTL inserts 1m for `M` directly (today's path).
- **Not insert-before-delete in the live table:** in an AggregatingMergeTree a background merge can fold an old and a new state of one bucket into one row that nothing can split (the K1 build's finding, agreed).
- **K1:** nothing is deleted until the stage agrees. The ledger makes an owed copy durable. Change to Phase 1: a failed copy is retried **in the same pass** under the same token (idempotent, proven by Phase 1's dedup tests), not after the 40-minute day lease.
- **Residual, stated plainly:**
  - Between the DELETE and the copy, the scoped buckets read empty. That is a few minutes of a few mints for the copy's duration (ESTIMATE: milliseconds), against a whole day of 64-256 mints for 40-95 s today (N1).
  - "Never emptier, even for an instant" needs versioned rows (K1's L-1).

### 14.6 Whole-day fallback (5.2, for keys without scope)

- Same steps, with `W` = the day's slot range (`day_slot_bound_sql`).
- **One day scan per batch** into the temporary table, instead of 10 (12 with Phase 1 as written, which adds two `raw_counts` reads in `check_stage`).
- Memory: the batch's rows only. UNKNOWN until measured (U4); today's statements peak at 1.32 GiB at 256 mints.

### 14.7 How the checks prove the repair

- (a) The stage equals the source per (mint, minute): count, buys, sells. USD: the same counts, plus every bar the rates price holds a price. Quote: the same counts.
- (b) After the copy, the live 1s, 1m and USD 1m counts over `(mint, M)` equal the stage. Only candle tables are read.
- (c) The fence did not move.
- Together: every rebuilt bucket equals the fold of its stored canonical trades (invariant 1). Buckets outside `M` were not touched and did not change (§13.4).

### 14.8 Expected effect (ESTIMATE on 10-14 → 10-20 rates)

| | Now | After D0 | After D0-D4 |
|---|---:|---:|---:|
| Steady state (J7-fed) | 1.00 TB/day (MEASURED mean) | ~0.01 (bookkeeping) | ~0.01 |
| A real phantom or fork pair | ~70 GB per batch (a whole day ×10) | same | ~0.3 M rows (~0.1 GB) |
| A whole-day re-drive (10-20's 2,166 keys) | 0.705 TB | same | ~0.07 TB (1 scan per batch instead of 10) |
| K1 Phase 1 as written, alone | | | +2 day reads per batch (~+12 %) |

### 14.9 Open risks and unknowns, and what settles each

| # | Risk or unknown | Settled by |
|---|---|---|
| U4 | Memory of the one-scan temporary table at 256 mints | `query_log.memory_usage` of the staging run's source read; stays under 3.73 GiB or the batch shrinks |
| U5 | Some J7 flags are real phantoms that T7 misses | T7 forward counters stay the detector (`phantom_skipped_slot_rows_total`, now 0 in 7 d); route J7's slots through T7's `getBlocks` (D0) and count confirmed skips for 7 days |
| U6 | Pre-0126 rows: the hour-level main-pool verdict couples buckets within an hour | read `terminal::candle_history_source_sql`; any row without a stored verdict in scope widens the scope to its hour |
| U7 | Copy duration (the residual empty window) | `query_log`: DELETE end to copy end per scoped batch, after deploy |
| U8 | `TEMPORARY` table needs one HTTP session per batch | code check of the store's client (session id); single ClickHouse server today |
| R4 | Removing the J7 feed also removes incidental rebuilds (keys a J7 window happened to cover) | J4 `fold_parity` and `fold_unproven` remain the producers for wrong candles; after-number: J4 disagreements per day unchanged |

### 14.10 Cross-reference for the candle investigation (forward as is)

> Issue 12 Phase 0 (2026-10-20): the ~800 `phantom_finalized` repairs a day are J7 false flags (20/20 finalized in the flagged slot; T7 0 rows in 1,510 skipped slots, 7 d), ~1.0 TB/day of no-op whole-day rebuilds. Your Phase 1 (`d8e7957e4`) adds 2 more whole-day `raw_counts` reads per batch in `check_stage` (~+12 %). Proposed joint change: drop the J7 source from `consume_break_ledgers`, scope T7/fork repairs to (mint, minute) with a slot-bounded read, read the raw source once per pass into a temporary table, keep your stage/check/publish/copy, and retry a failed copy in-pass. Details: `clickhouse-optimization/solving/12-candle-repair-reads.md` §13-§14.

### 14.11 Defects found in Phase 0 (not filed in `FINDINGS.md`; Anand decides)

- **R4.** The ledger scan turns J7's false `phantom_finalized` flags into whole-day rebuilds of every mint traded in the flagged slots (~754-891 a day, ~1.0 TB/day), and those rebuilds could not remove a phantom even when J7 is right.
- **R5.** `BREAKS_PER_SCAN = 64` every 15 min splits one day's keys into 12-16 batches, and each batch re-reads the whole day 10 times.
