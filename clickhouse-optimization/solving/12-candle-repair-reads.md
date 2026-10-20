# Issue 12 · Candle repair re-reads a whole day of trades about 8 times per batch to fix a few buckets
**Linear:** [TRE-7417](https://linear.app/trenchersai/issue/TRE-7417) (related: TRE-6086 issue 3 (phantom cleanup is the repair demand), TRE-7113 issue 8; coordinate with the candle investigation `architect/candles/REPORT.md`, finding K1)

**Status:** RESEARCH DONE 2026-10-20 (read-only). Nothing built, nothing changed in production. Discussion mode: no code, PRs or infrastructure changes until Anand says go for a phase.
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
| U1 | The repair's code: where each statement is built, how batches are formed, the delete step, attempts | Code map at the deployed sha |
| U2 | How many buckets one phantom touches (seconds, minutes) and whether any repair reason needs a whole-day rebuild (`formula_*`, `operator` rebuilds do) | Code map + per-reason semantics; `formula_*` and `operator` keep the whole-day path |
| U3 | Why 10-20 shows 2.7 M rows/call and 1.54 TB by 11:34Z | `query_log` per hash for 10-20; ask the candle investigation whether its 10-10 re-run is running |
| U4 | The memory ceiling of a larger batch | `query_log` `memory_usage` of the inserts per batch size |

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
