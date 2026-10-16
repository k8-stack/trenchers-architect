# Issue 7 · All-time-high (ATH) lookups re-read a token's whole year of candles and trades
**Linear:** [TRE-7079](https://linear.app/trenchersai/issue/TRE-7079) (related: TRE-6074 issue 1, TRE-6086 issue 3, TRE-6770 issue 6; product question = Decision 14)

**Status:** RESEARCH DONE 2026-10-16 (read-only). Nothing built, nothing changed in production. Discussion mode: no code, PRs or infrastructure changes until Anand says go for a phase.
**Owner:** Anand · **Opened:** 2026-10-16
**This file is self-contained.** A new session needs only this file and its evidence folder `evidence/07-ath/` (start at `00-INDEX.md`; code map in `30-code-references.md`). §11 holds the rules.

**Labels:**
- **MEASURED:** a production number with its query, or code at the deployed commit `ebd949373` with file:line.
- **INFERRED:** follows from measured facts or code, but not checked directly.
- **ESTIMATE:** arithmetic on measured rates.
- **PROPOSED:** a recommended design.
- **UNKNOWN:** not established; §9 says how to settle it.

**Deployed image (MEASURED, ReplicaSets):**
- st-indexerd `ebd949373` since 2026-10-16 16:24Z.
- Before that: `68b8d6966` (10-15 20:40Z, and again 10-16 11:41Z) and `5f3c5049a` (10-15 19:01Z).
- The 10-15 numbers below ran on those two images. Four cleanup commits that reached main on 10-16 (`f9826e541`, `246302c8a`, `87c9a07b1`, `78ffb8236`; issues 1, 2 and 4 flag removal) are in `ebd949373`; phase 0 re-measures on it.

**Product question:** Decision 14 in `redesign/DECISIONS.md` (ATH for tokens born before tracking) is **PROPOSED, awaiting Anand since 2026-10-06**. Phases 1-2 below need no decision. Phase 3 is Decision 14.

---

## 1. The problem in plain words

The card, the boards and the bots show a token's all-time high. Four lanes check or rebuild that number by reading ClickHouse:
- **A, a data-quality check:** "is the card's ATH above anything the candles ever showed?", for every token on a board or a token page, every 10 minutes.
- **B, a seed:** "what was the peak before we started tracking?", from raw trades, after counter rebuilds.
- **C, a "clean peak":** the highest candle that isn't an outlier, used before raising a card's ATH.
- **D, two point reads** of the per-token summary.

On 10-05 these lanes cost ~1.8 TB a day. **On 10-15 they cost ~14 TB a day, 37 % of all ClickHouse reads.** A and C did not exist on 10-05 (A from 10-09, C from 10-10), and B grew 3.6×.

Three reasons:
1. **A and C name the tokens but not the dates.** `pulse.candles_1m` is split into one part per day and keeps 365 days. A read by token touches all 365 day parts for every token, even when the token is a day old. One A read of 42 tokens (37 of them born that day, none before 09-25) read 62 M rows / 3 GiB. **Bounded by the batch's first trading day, it returns exactly the same answer** (same rows, same hash) for 1/21 of the rows (§2.3).
2. **A failed C read is retried every 5 s, forever.** The floor lane puts the whole batch of up to 500 tokens back with no backoff and no age limit (`ath_candle_floor.rs:266`, `:789-823`). That is 2,590 to 12,752 token-failures a day.
3. **B asks raw trades a question whose answer never changes.** It asks for the peak before tracking began, and the "already asked" mark lives in memory only. Over 4 days, 3,004 of 12,602 tokens were seeded on 2-4 different days. 2,700 to 7,400 a day hit the 50 M-row cap and never finish, so they come back. This is the part Decision 14 removes for good, with a one-time fold.

---

## 2. Live metrics (MEASURED)

### 2.1 Trend (`01-daily-trend.txt`; `system.query_log` now starts 10-10)

| Day | `ath_candle_floor` TB (calls, M rows/call) | `ath_seed` TB (calls) | Sum |
|---|---:|---:|---:|
| 10-10 | 7.99 (25,549, 5.8) | 3.94 (40,604) | 11.9 |
| 10-11 | 7.80 | 2.95 | 10.8 |
| 10-12 | 10.11 | 5.26 | 15.4 |
| 10-13 | 12.09 | 5.71 | 17.8 |
| 10-14 | 14.15 (30,703, 8.6) | 9.43 (75,286) | 23.6 |
| 10-15 | 9.01 (26,915, 6.2) | 5.00 (46,619) | 14.0 |
| 10-16 to 18:00 | 6.40 | 3.39 | 9.8 |

On 10-15, all reads came to 38.0 TB, so ATH was 37 % of the total. The workload map (10-04/05) had `ath_seed` raw 1.10 TB, summary 0.12 TB and `ath_candle_floor` 0.22 TB.

### 2.2 Per statement, 10-15 (`02-cost-per-hash-1015.txt`; family letters as in `30-code-references.md`)

| Family | Shape | Calls | TB | Rows/call | Tokens/call | What |
|---|---|---:|---:|---:|---:|---|
| A | candle_floor (DQ lane) | 1,435 | **5.49** | 71.4 M | 155 avg, ≤ 1,000 | `candles_1m` UNION summary, no time bound |
| B | seed | 4,658 | **3.97** | 15.0 M | 1 | raw `pulse.trades` peak over ~1 year (bloom filter on mint) |
| C batch | candle_floor | 4,577 | **2.36** | 9.5 M | 9.6 avg, ≤ 522 | clean peak: `candles_1m` + 3 window functions, no time bound |
| C single | candle_floor | 4,902 | 0.92 | 3.5 M | 1 | same, one token (3 literals) |
| C single | seed | 4,574 | 0.87 | 3.5 M | 1 | same statement, from the seed |
| D batch | candle_floor | 15,098 | 0.24 | 0.29 M | 6.7 | summary `mint IN` |
| D single | seed | 36,951 | 0.12 | 0.06 M | 1 | summary point read |
| B (old text) | seed | 436 | 0.05 | 2.0 M | 1 | same family; the SQL text changed |

Exceptions on 10-15: 106 (floor) and 92 (seed). p99 is 5.0 s for A and 18.1 s for B.

### 2.3 A: one read taken apart, and the bounded variant (`05-A-sample-birth.txt`, `06-A-equivalence.txt`)

- **Full batch** (10-15 23:45:59, 42 tokens): 61.7 M rows, 3.06 GiB, 1.9 s. First trading day (`pulse.mint_daily`): 37 tokens 10-15, 40 within 7 days, oldest 09-25.
- **8-token subset**, current statement vs. the same statement with `AND ts >= '2026-10-14'` (the subset's first day) on the candle branch:

| | Parts (EXPLAIN) | Rows read | Bytes | Time | Result |
|---|---:|---:|---:|---:|---|
| Current | 558 | 12,573,090 | 639 MiB | 264 ms | 7 rows, hash `15694793312824090994` |
| Bounded | 15 | 591,016 | 31.6 MiB | 26 ms | **7 rows, same hash** |

- Check: those tokens have **0** candles before the bound.
- Why it costs so much: `candles_1m` is `PARTITION BY toYYYYMMDD(ts) ORDER BY (mint, ts)`, 365 partitions, TTL 365 days (`04-schemas.txt`). A `mint IN` condition costs at least one granule per token per day part.

### 2.4 Repeat asks (`03-repeat-per-mint-1015.txt`, `08-B-cross-day-repeat.txt`)

- **A:** 52,672 distinct tokens on 10-15, ~2 reads per token per day (served tokens, re-read every 10 min while served).
- **C batch:** 12,069 tokens, 1.21 reads per token.
- **B:** 3,996 tokens on 10-15, 1.14 reads per token. Over 10-12 → 10-15, 12,602 tokens: seeded on 1 day 9,598; on 2 days 1,919; on 3 days 820; on all 4 days 265.
- A B read spans about a year of `pulse.trades` by `block_time`. For example, `DG1Sos…` is scanned from 2025-10-07, though its first trading day is 2026-08-04. Each read costs 4.5 M to 22 M rows, because the bloom filter must open one 4-granule block per trade-bearing block.

### 2.5 Outcome counters, per day (`10-prom-outcomes.txt`; days are windows ending 00:00Z)

| Counter | 10-11 | 10-12 | 10-13 | 10-14 | 10-15 | 10-16 |
|---|---:|---:|---:|---:|---:|---:|
| `ath_peak_refused{path=candle_floor, reason=read_failed}` | 671 | 4,152 | 12,752 | 6,061 | 738 | 2,590 |
| seed `covered` (summary proves coverage) | 28,533 | 28,604 | 26,077 | 26,916 | 33,974 | 25,160 |
| seed `uncovered` (goes to raw B) | 4,027 | 3,333 | 5,165 | 5,559 | 7,657 | 4,850 |
| seed `over_cap` (B hit the cap, retried later) | 1,170 | 1,215 | 1,756 | 2,518 | 7,442 | 2,695 |
| seed `deferred` (budget, retried later) | 324 | 283 | 3,218 | 3,131 | 2,341 | 3,832 |
| seed `miss` | 25 | 52 | 355 | 413 | 491 | 404 |
| seed `skipped_seeded` (memory stamp hit) | 563 | 867 | 1,060 | 1,187 | 1,415 | 1,666 |

Other counters in the window ending 10-16 00:00:
- `ath_raw_read{ok}` 5,003, `{over_cap}` 252.
- `data_quality_ath_lane{ok}` 1,357, `{error}` 14.
- `provisional_peak_ignored{live_fill, within_10x}` 67,659: every newborn's first priced fill queues it for the floor check.
- `live_retract_ath_lowered` 44.
- `ath_auto_repair{disabled}` 2 (the repair is off).

---

## 3. How it works today (MEASURED, `ebd949373`; full detail and lines in `evidence/07-ath/30-code-references.md`)

- **A, data-quality "verified ATH" lane** (`fanout/data_quality.rs:1266` SQL, `:1365` loop).
  - Every 60 s it reads up to 500 "wanted" tokens. Wanted means served on a board, HTTP card, quality route or token batch in the last 10 min, in memory, cap 5,000.
  - A token is re-read when its cache is older than 600 s, or when its card ATH moved.
  - The result is used only if FRESH, SETTLED, and COVERING: the first candle must be within 1 h of the card's anchored `created_at`.
  - If the card's ATH is more than 10 % above the verified high, the token gets verdict `ath_out_of_range`, which blocks it and marks `ath` untrusted for bots.
  - Deadline 5 s; no row or byte cap. Nothing durable: a restart re-reads everything.
  - New since 10-05 (`3027b7ef9`, `830855751`; main in #3275 10-09).
- **B, raw seed** (`trade_backfill.rs:3790` SQL, `:3859` run).
  - It runs at the end of each counter rebuild (coverage queue, walk settle, history heal, gap healer) when the summary rung cannot prove the summary covers the token from birth. In practice that means tokens older than ~29 days.
  - Cap 50 M rows / 2 GiB, `read_overflow_mode = throw` ⇒ `over_cap`.
  - The "seeded" stamp is in memory only.
  - Why calls rose since 10-05 is INFERRED. The likeliest cause is `GLOBAL_FEES_EXACT` (`4079f9580`, main 10-09): it removed the exec-fee raw scan whose failures used to return before the seed ran. More restarts and more rebuild demand are the other candidates (U2).
- **C, clean candle peak** (`ath_clean_peak.rs:251`).
  - Every retained 1m bar of the token (365 days), three window functions, joined to `token_card` and the summary.
  - Used before raising a card ATH. It judges the candidate Supported, Unverifiable, Unsupported (use the clean max) or NoCleanBars.
  - Deadline 10 s; no row cap. New since 10-05 (`6320a09f6`, #3132, prod 10-10).
- **Floor lane** (`ath_candle_floor.rs`).
  - Every 5 s (`TICK`) it takes up to 500 pending tokens and runs the D batch read. For the tokens whose summary high would raise the card, it runs C.
  - **On any failure** (C error `:789`, D error `:819`, timeout `:823`), `requeue_into` (`:266`) puts the whole batch back with `attempts` and `due` unchanged. The backoff (`:240`) and the 7-day expiry (`MAX_UNANSWERED_AGE`) run only after a *successful* read (`settle_read`). So a failing batch is retried every 5 s with no end.
  - Its feed: nearly every newborn token, at its first priced fill (`registry/mod.rs` ~19826, `63c46883b`). The create sets a provisional USD ATH, so the check fires.
  - No Prometheus counter of its own; drains and requeues are visible only in logs (`target="ath_candle_floor"`).
- **Coverage and bots.**
  - "Complete since birth" exists only inside the indexer: the in-memory seed stamp, and A's 1-hour rule. Nothing about completeness reaches the bots.
  - In `crates/st-sniper/src/bot_decision.rs`, an unknown ATH skips `entry_ath_drawdown` and lets the buy through. Only `ath_out_of_range` forces the gate to fail. This is the gap Decision 14 point 5 closes.

---

## 4. What must stay exact (invariants)

1. A, C and the floor must see every candle of the token that exists. A bound may only remove day parts that provably hold none of the token's candles.
2. A's coverage rule uses `min(ts)`, so the bound must be at or below the token's true first candle. Otherwise a token with an early candle would look "covering" when it isn't.
3. A failed read must never count as an answer. Retries must stay, with a backoff.
4. B's answer for a token is fixed once its pre-tracking window is read completely. Stamping it durably may never stamp an `over_cap`, `deferred` or `error` outcome.
5. Bots: nothing here may make an unknown or incomplete ATH look known (Decision 14 point 5 is the place that changes bot behaviour).

---

## 5. Options, ranked

### 5.1 Phase 1a: bound A and C by each token's earliest possible candle (PROPOSED, no product decision)

- **The bound.** A token cannot trade before it was created on chain, and candles come from trades. The safe lower bound is therefore its creation time (`pulse.creates.block_time`), less a margin of one day. Where there is no create row, `pulse.mint_daily` `min(day)` is the earliest stored trading day.
  - The `mint_daily` fallback is safe only if every candle comes from a stored trade. That is U1; the experiment in §9 settles it.
  - Tokens with neither source keep today's unbounded read.
- **Batches.** Group each batch by bound, so newborns read 1-2 day parts.
  - One bound per batch, the minimum, is simplest; one older token then widens the whole batch.
  - Better: split into newborn (bound within 7 days) and older reads.
- **Exactness, measured:** same rows and same hash on a live subset (§2.3). Tokens with a create row get it by construction.
- **Cost (ESTIMATE):**
  - A: ~70 % of the tokens it reads are under 2 days old (37 of 42 in the sample). A newborn read touches 2-3 parts instead of 365. **5.5 → ~0.3-0.6 TB/day.**
  - C batch has the same shape: **2.4 → ~0.2 TB/day.**
  - C single, for older tokens, gains less: ~1.8 → ~1 TB/day.
- **Where it lives:** `data_quality.rs` `ath_sql`, `ath_clean_peak.rs` `clean_peak_sql_over`. Both need the bound per token, from `pulse.creates` (cheap point reads by `mint`) or from the card's anchored `created_at`, which is already in RAM and which A already trusts.

### 5.2 Phase 1b: failed floor batches back off and expire (PROPOSED, no product decision)

`requeue_into` should count the attempt and apply `backoff`, and also apply the 7-day expiry. The fix also stops putting back mints that were already answered in the same pass: only the C-pending ones go back.
- Exact: a failed read still never answers.
- It removes the 5-s retry storm of the C and D batches (read failures 671 → 12,752 a day).
- Add a counter for drains and requeues, so the lane can be measured.

### 5.3 Phase 2: B's answer stamped durably (PROPOSED, no product decision)

Today a restart and every new rebuild re-run B for a token whose pre-tracking peak was already read completely.
- Store the outcome where the summary is: one row per token in `pulse.mint_price_summary`, which already holds the folded maximum and `first_ts`. Writing the B peak as that token's summary row makes the next seed's summary rung "covered", so the raw read never repeats. No new table.
- Only an `ok` outcome is stamped (invariant 4).
- Removes the 2-4-day repeats (~24 % of tokens). It does not touch `over_cap` (the 50 M cap). **Saving ESTIMATE ~1 TB/day.**

### 5.4 Phase 3: Decision 14 (needs Anand)

- A one-time bounded fold of `pulse.trades` for 2026-06-12 → 08-20 (~35-40 GiB once) makes the summary complete for every token born since 06-12.
- That retires B entirely (~4 TB/day) and the over-cap retries.
- It also gives the ATH its coverage label and closes the bot gap, where an unknown ATH passes the entry gate.
- The design is already written in Decision 14. It is only waiting for approval.

### 5.5 Rejected

- **Cap A's rows or tokens per tick:** hides the cost and loses checks.
- **Read A less often:** it is a safety verdict on served tokens.
- **Drop A or C:** they catch real wrong ATHs (C's `unsupported` = 122 a day on 10-15). Correctness first (C1).
- **Re-partition `candles_1m` by month:** a 6.7 GiB rewrite; the bound gets the same effect with no schema change. The redesign's step 5 may still revisit the layout.

---

## 6. The plan, in phases (PROPOSED)

| Phase | What | Depends on |
|---|---|---|
| 0 | Re-measure 24 h on `ebd949373` (cleanup commits may have moved B's calls; U2). Count restarts 10-10 → 10-16. | nothing |
| 1a | Per-token lower bound on A and C, from `creates.block_time` − 1 day or the card's anchored `created_at`; batches split newborn vs older. Pinned by a test that the bound is ≤ the earliest candle | U1 for the `mint_daily` fallback only |
| 1b | Floor lane: failed batches back off and expire; requeue only the unanswered; drain/requeue counter | nothing |
| 2 | B's `ok` result stamped durably into the summary row | nothing |
| 3 | Decision 14 (one-time fold, coverage label, bot gate) | **Anand approves Decision 14** |

1a, 1b and 2 are independent, each one PR to dev. 1a gives the most.

---

## 7. Expected effect (ESTIMATE from the 10-15 rates)

| | 10-15 | After 1a + 1b | After 2 | After 3 |
|---|---:|---:|---:|---:|
| A | 5.49 | ~0.5 | ~0.5 | ~0.5 |
| C batch + single | 4.15 | ~1.2 | ~1.2 | ~0.6 (newborns complete; fewer raises to check) |
| B | 4.02 | 4.02 | ~3.0 | **0** |
| D | 0.36 | ~0.3 | ~0.3 | ~0.1 |
| **Total** | **~14.0 TB/day** | **~6 TB/day** | **~5 TB/day** | **~1.2 TB/day** |

---

## 8. Defects found (to be filed in `architect/redesign/FINDINGS.md` only when Anand says)

- **K1.** Floor lane: a failed read requeues the whole batch with no backoff and no expiry; the batch retries every 5 s indefinitely (`ath_candle_floor.rs:266`, `:789-823`). Measured 671-12,752 token-failures a day.
- **K2.** A and C read 365 day parts per token with no time bound, including newborns (§2.3).
- **K3.** B's completed answer is held in memory only; tokens are re-seeded on later days (§2.4).
- **K4.** No Prometheus counter for the floor lane's drains or requeues.
- **K5 (known, Decision 14).** An unknown ATH lets a bot entry pass the ATH drawdown gate (`st-sniper/src/bot_decision.rs`).

---

## 9. Unknowns and how each is settled

| # | Unknown | Settled by |
|---|---|---|
| U1 | Are there candles earlier than a token's first stored trade or its create time (imports, gap-heal, reused addresses)? | One bounded read per day for a sample of served tokens: `min(ts)` in `candles_1m` vs `creates.block_time` and `mint_daily` `min(day)`; expected 0 earlier |
| U2 | Why B's calls rose 1,909 → 4,658 (the fee change, restarts, rebuild demand) | Phase 0: B calls on `ebd949373` for 24 h; restart count; exec-fee `query_failed` on 10-05 vs now |
| U3 | Share of A's tokens under 2 days old over a whole day (the sample was 37/42) | `mint_daily` `min(day)` over a day of A's token lists (bounded per batch) |
| U4 | What makes the floor's C reads fail (timeout at 10 s vs error) | Pod logs `target="ath_candle_floor"` for 3 h; after 1a most should go away |
| U5 | The real cost of C single for older tokens after 1a | After-numbers |
| U6 | Whether a B row may be written into `mint_price_summary` without changing `first_ts` semantics (the seed's coverage rung reads `min(first_ts)`), or the stamp needs its own column | Read the summary MV and the seed's coverage rung in code before building phase 2 |

---

## 10. Product decisions (genuine, for Anand)

- **Decision 14** (proposed 2026-10-06, in `redesign/DECISIONS.md`): approve or amend. It is only needed for phase 3 (~4 TB/day, plus the bot gap).
- No other decision: 1a, 1b and 2 follow from the measurements.

---

## 11. Rules for working on this issue

- Correctness first (C1). Never drop a check to save reads. A bound must provably cover every candle. A failed read never counts as an answer. Never stamp an incomplete seed.
- Do not ask Anand to choose an implementation that code, metrics or production can answer. Only §10 goes to him.
- **Production is read-only:**
  - ClickHouse: `evidence/07-ath/chq.sh <file> < sql`, or `kubectl --context franktrench-production-admin -n trenchers exec -i clickhouse-0 -c clickhouse -- clickhouse-client --readonly 1 -q "<SELECT>"`.
  - Every data-table read is bounded, with `EXPLAIN ESTIMATE` first, under 2 GB / 20 M rows. A full A batch (3 GiB) is over the limit, so test on token subsets.
  - Read `pulse.trades` (351 GiB) only by `mint =` plus a `block_time` range.
- Prometheus: port-forward `svc/monitoring-kube-prometheus-prometheus` (namespace `monitoring`) to 19171, `evidence/07-ath/pq.sh`, filter `namespace="trenchers"`, stop the port-forward after.
- Code: read-only at the deployed tag via `git -C /home/anand/TrenchersAI/solana-terminal show/grep`. Never checkout, pull, fetch or modify that repo, and never `cd` into it inside a command that writes files. Never run cargo.
- Keep this file and the evidence folder current in the same turn. Commit in `/home/anand/TrenchersAI/architect`, no Co-Authored-By Claude trailer.

---

## 12. History

- 2026-10-16: research (read-only). The ~14 TB/day family was traced to three statements. The bounded A read was proven identical on a live subset. The floor lane's endless requeue was found in code and in counters. The repeat seeds were measured. The code map was written by a sub-agent and checked against the code.
