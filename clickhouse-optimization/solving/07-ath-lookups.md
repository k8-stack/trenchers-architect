# Issue 7 · All-time-high (ATH) lookups re-read a token's whole year of candles and trades
**Linear:** [TRE-7079](https://linear.app/trenchersai/issue/TRE-7079) (related: TRE-6074 issue 1, TRE-6086 issue 3, TRE-6770 issue 6; product question = Decision 14)

**Status:** 2026-10-27 08:30Z: step 2 LIVE in prod (c3a005df8, switch ran 06:01Z, evidence 46). ATH reads ~68 GB/h before -> ~34 GB/h after (~0.8 TB/day ESTIMATE); target 0.5 NOT met. What is left: ath_candle_floor on candles_1m (~21 GB/h) = step 1 (PR 1 st#4000 live, PR 2 switch next, ft-1 rehearsal needs go); ath_seed ~10 GB/h. TODO: drop pulse.mint_price_summary_prev_g8192 after 10-28 06:00Z. 2026-10-26 ~15:00Z: NOT closed, target missed (4.86 TB/day measured 10-26 vs 0.5 max, evidence 44; ~3.2-3.4 after I7-T04 reached prod 5deb9d73b). Cause: every per-mint read costs one 8192-row granule per part (candles_1m 729 parts in 366 day partitions, day_high 30, summary 10). Step 2 (day_high + summary to G 256) MERGED to dev: st#3996 (code, 12:10Z), st#4006 (rustfmt + doc note), st#4008 (summary switch mutation boundary, Greptile P2 on #3996, AND both flags CH_MINT_PRICE_SUMMARY_RELAYOUT / CH_CANDLE_DAY_HIGH_RELAYOUT = "1" in staging + frankfurt), all 13:50Z. NOT on main/prod: waits on promotion st#3997 (blocked by dev red from st#3969, not ours). The switch runs on the next st-indexerd leader start; ESTIMATE ~2.0 TB/day after. Step 1 (candles_1m to month partitions + G 1024, design 07-ath-candles-1m-relayout.md, 4 PRs): PR 1 st#4000 (layout-agnostic writers/probes) MERGED dev 13:50Z; its real-CH test candles_1m_layout_clickhouse_tests.rs has not run yet (task-ci only runs non-ignored tests). PR 2 (switch behind CH_CANDLES_1M_RELAYOUT, off) next; ft-1 rehearsal blocked (evidence 45), needs Anand's go. ESTIMATE ~0.3 TB/day after step 1. Close only after 24 h under 0.5 TB/day in prod. Earlier (10-25): all P1-P6 merged and live e33aaefad.
**§14 (10-16 ~19:30Z) is the recommended method: ATH as a per-day `high` column in `pulse.mint_daily` (issue 1/2 pattern); A and B fall to GBs; it replaces §13.7's phase 2.** **§13 corrects three things below:** (1) the 1a bound source is `pulse.mint_daily` first day, NOT `creates.block_time` or the card's anchored `created_at` (both measured unsafe); (2) C's tokens are mostly old, so C falls to ~50 %, not ~10 %; (3) phase 2 cannot use `mint_price_summary` (U6), it needs a durable stamp with a `mint_daily` fingerprint. Where §5-§9 disagree with §13, §13 wins.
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

> **Note 2026-10-20 (from issue 9 §14):** st#3571 (this bound) was closed unmerged in favour of the `mint_daily.high` column (§14-§19), which is the right kind of fix. Program rule since 2026-10-20 (`CONTEXT.md` §2 rule 11, Anand): never make a per-token read cheaper by bounding it to the token's birth; it only helps young tokens. Fix the layout or keep the answer as state.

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
- **K6 (2026-10-16, §13.3).** The DQ ATH lane times out at 5 s on large batches 112 times a day (307 GB wasted); the served tokens in those batches get no ATH check that tick. 1a removes the cause.
- **K7 (2026-10-17, §18.5).** Floor lane: at `MAX_PENDING` (200,000) `requeue_into` (`:266`) and `settle_read` (`:280`) drop mints from memory without settling them (back only at the next restart, from the Redis mirror). Whether the cap is hit is UNKNOWN (no gauge).
- **K8 (2026-10-17, §18.7).** Every indexer boot replays the historical `MODIFY QUERY` chain of `candles_1s_mv` and `mint_daily_mv` (~2-3.6 s of old formulas live); 2 of 14 boots since 10-12 had a trade insert inside the window (17 and 7 rows).

---

## 9. Unknowns and how each is settled

**2026-10-16: U1-U6 are settled in §13 (U1 changes the bound source; U6 changes phase 2). Open: U2', U7, U8, R1-R3 in §13.8.**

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

## 13. Phase 0 and the settled unknowns (2026-10-16 ~18:30-19:00Z, read-only)

Evidence: `evidence/07-ath/11-` to `19-` (index in `00-INDEX.md`). Clock note: the work ran at 2026-10-16 18:30Z (10-17 in IST). `ebd949373` started 16:24:47Z, so **a full 24 h on the current image does not exist yet**. Phase 0 below = the trailing 24 h to 18:30Z (22 h on `68b8d6966`, 2 h on `ebd949373`), plus the 2 h alone. The clean 24 h re-measure is due after 2026-10-17 16:30Z (§13.8).

### 13.1 Cost per family, trailing 24 h vs 10-15 (MEASURED, `11-phase0-ebd949373.txt`)

| Family | 10-15 TB (calls) | Trailing 24 h TB (calls, M rows/call) | `ebd949373` 2 h × 12, TB/day (calls/day) |
|---|---:|---:|---:|
| A (DQ lane) | 5.49 (1,435) | **5.63** (1,460, ~72) | 5.87 (1,464) |
| B (raw seed, 3 hashes) | 4.02 (5,094) | **4.10** (5,076, ~15) | 3.28 (4,416) |
| C batch (floor) | 2.36 (4,577) | **2.39** (5,045, 8.8) | 0.95 (2,244) |
| C single (floor + seed) | 1.79 (9,476) | **1.81** (9,602, 3.5) | 1.68 (8,940) |
| D batch + single | 0.36 | **0.39** (16,047 + 33,879) | 0.43 |
| **Total** | **14.0** | **14.3** | 12.2 (2 h only; post-restart; C batch is bursty) |

- A is flat by the hour (57-65 calls, 205-295 GB per hour, 10-14 12:00 → 10-16 18:00). It does not move with restarts.
- B and C come in bursts (10-14 12:00-18:00; 10-15 17:00-19:00 at 815 B calls / 734 GB in one hour), matched by bursts of counter rebuilds (`history_rebuild_total{done}` 4,115 in the hour to 10-15 18:00 vs 631 in the hour to 13:00).
- New B hash `13571959721480733786` (2 calls, 28 M rows/call) appeared 18:26Z on `ebd949373`; same family, new text.
- **Restarts since 10-10 00:00Z: 17 process starts** (16 pod starts 10-10 04:11 → 10-16 16:24, plus 1 container restart in `st-indexerd-75d78677df-7lpk7`), about 2.6 a day (`12-phase0-prom.txt`).

### 13.2 Outcome counters, trailing 24 h (MEASURED, `12-phase0-prom.txt`, at 2026-10-16T18:30Z)

| Counter | 10-05 (day to 10-06 00:00) | 10-15 (day to 10-16 00:00) | Trailing 24 h | `ebd949373` 2 h |
|---|---:|---:|---:|---:|
| floor `read_failed` (token-failures) | | 2,590 | **2,976** | 8 |
| floor `unsupported` | | 122 | 93 | 3 |
| seed `covered` | 40,588 | 25,160 | 21,520 | 2,684 |
| seed `uncovered` | 2,596 | 4,851 | 4,940 | 333 |
| seed `over_cap` | 535 | 2,695 | 1,930 | 85 |
| seed `deferred` | 734 | 3,832 | 5,182 | 782 |
| seed `skipped_seeded` | 1,077 | 1,666 | 1,239 | 16 |
| raw read `ok` / `over_cap` / `error` | 2,380 / 233 / 0 | 5,003 / 252 / 0 | 4,997 / 176 / 7 | 352 / 8 / 6 |
| counter rebuilds `done` | 45,611 | | 35,176 | 3,949 |

### 13.3 U4 settled: why C and A reads fail (MEASURED, `13-u4-failures.txt`)

- C batch: **36 server timeouts at 10 s** in 24 h, on batches of avg 81 tokens (max 176), avg 41.7 M rows read before dying; 1 memory-limit failure. 37 failures × ~81 tokens ≈ the 2,976 token-failures. So the floor's "storm" is about 37 failed reads a day, not a read every 5 s: the next tick's retry mostly succeeds. The code path (requeue with no backoff, no expiry) is still as described in §3; its TB cost is small.
- **A: 112 server timeouts at 5 s** a day (avg 157 tokens, up to 500), 307 GB read and thrown away. The lane retries 3 times per tick, then those served tokens get **no ATH check** until a later tick succeeds. This is a correctness gap today (new defect **K6**, §8). 1a removes its cause (INFERRED).
- B: 70 `max_bytes_to_read` 2 GiB refusals (the cap working as designed), 2-3 memory-limit failures.
- Memory-limit failures (Code 241, "for user ... 18 GiB") across all families: server-wide pressure, not this lane.

### 13.4 U1 settled: which lower bound is safe (MEASURED, `14-u1-candle-writers.txt`, `15-u1-bound-safety.txt`)

**Every candle comes from `pulse.trades`.** MVs: `candles_1s_mv` (from `pulse.trades`) → `candles_1m_mv` (from `candles_1s`); `mint_price_summary_mv` (from `candles_1s`). Code writers of `candles_1m`: `candle_backfill.rs` (from trades, straight to 1m), `candle_repair.rs:580` (from `trades FINAL`). No other writer at `ebd949373`.

**Probe:** for every token with a candle on a probe day (one day part read, guarded at 20 M rows / 2 GB), is its earliest candle that day before the source's bound? 7 probes, ~399,000 token-days:

| Probe day (tokens) | `creates.block_time` − 1 day violated | anchored card `created_at` − 1 day violated | `mint_daily` first day violated | tokens with no `mint_daily` row |
|---|---:|---:|---:|---:|
| 2026-10-15 (81,161) | 0 | 0 | **0** | 0 |
| 2026-10-01 (95,777) | 0 | 0 | **0** | 0 |
| 2026-09-15 (65,299) | **13** | **15** | **0** | 0 |
| 2026-08-20 (83,289) | **27** | **35** | **0** | 0 |
| 2026-07-20 (36,657) | **15** | **14** | **0** | 0 |
| 2026-06-15 (37,224) | **3** | **3** | **0** | 0 |
| 2025-10-17 → 2026-05-31 (330) | **7** | **6** | **0** | 0 |

- **`creates.block_time` is NOT safe.** The violators are pool-native creates (`meteora_damm_v2_native`, `raydium_cpmm_native`): the create row dates a later pool, while the token traded earlier elsewhere (e.g. `DJTu7vi8…` candles from 09-09, create row 09-25; leads up to 266 days).
- **The card's anchored `created_at` is NOT safe** for the same tokens (3-35 a day). (Unanchored cards: hundreds a day have candles before `created_at`, as expected.)
- Even on clean days, 43,146 of 81,161 tokens have a candle up to **157 s before** their create (minute bucketing plus clock skew), so any bound needs a margin.
- **`pulse.mint_daily` first day is safe: 0 violations, and every token with a candle has a `mint_daily` row.** Why it holds: `mint_daily_mv` and `candles_1s_mv` fold the same `pulse.trades` inserts; `mint_daily_backfill` covered 2024-08-20 → 2026-08-13 (448 days, finished 08-26, `15-…`) while `candles_1m` holds 2025-10-17 → now; `mint_daily` has no TTL (`engine_full`).
- **What can delete a `mint_daily` cell (code):** the per-(token, day) repair (lightweight DELETE then re-insert from deduplicated rows) and phantom repair (`consistency_jobs/phantom_repair.rs:34-40`, which queues the same cells' candle rebuilds before and after its delete). The whole-day backfill rewrite (`mint_daily_backfill.rs:529`) is finished. Residual risk: during a delete-then-reinsert of a token's FIRST-day cell, a read could see a later first day for a moment (§13.7 R1, with the mitigation built into 1a).

### 13.5 U3 and U5 settled: age of the tokens A and C read (MEASURED, `17-u3-a-token-age.txt`, `18-u5-c-token-age.txt`)

Cost proxy: a read touches ~1 granule per active `candles_1m` part from its bound to now; 476 heavy parts exist since 06-01 (older parts hold under 12 k rows a month).

| Lane (window) | Token-reads | No `mint_daily` row | < 2 days | 2-30 days | ≥ 31 days | Bounded cost as share of today |
|---|---:|---:|---:|---:|---:|---:|
| A (10-16 08:00-10:00) | 7,381 | 624 | 5,456 | 1,058 | 243 | **5.8 %** |
| C batch, floor (06:00-12:00) | 1,673 | 0 | 11 | 503 | 1,159 | **52 %** |
| C single, floor | 1,307 | 0 | 9 | 510 | 788 | **47 %** |
| C single, seed | 955 | 0 | 32 | 61 | 862 | **65 %** |

- Over a whole day (two 6 h windows ran; two hit the guard): A 71-72 % under 2 days, 80-82 % under 8 days, 0.7 % before 06-12.
- **A tokens with no `mint_daily` row (8-13 %) are created-but-never-traded tokens:** 41 of 400 sampled, all with a create row in the last 2 days and **no summary row** (`17-…`). They have no candles (U1: no token with candles lacks a row).
- **Correction to §5.1/§7: C reads old tokens.** C batch only runs for tokens whose summary high would raise the card, and those are mostly 31+ days old. Bounding saves about half of C, not ~90 %.

### 13.6 1a proven exact with the `mint_daily` bound (MEASURED, `16-1a-bounded-equivalence.txt`)

Subset of 10 tokens from a live A batch: 3 born 10-16, one each 10-15, 10-09, 09-26, `6Hy5Ab…` (08-31) and `DJTu7vi8…` (09-09, the pool-native token whose create row says 09-25), and 2 tokens with no `mint_daily` row. Bound = first day − 1 day; no row → today − 1 day.

| Read | Rows | Bytes | Result |
|---|---:|---:|---|
| A current (two halves of 5, guard) | 13.9 M (bigger half) | 712 MiB | 7 rows, hash `15400099690923293753` XOR `14613811125380283770` = `2267152130561573187` |
| A bounded, OR of per-day groups | 9.3 M | 515 MiB | 7 rows, `2267152130561573187` (same) |
| **A bounded, one sub-read per bound group (UNION ALL)** | **4.27 M** | **228 MiB** | **7 rows, `2267152130561573187` (same)** |
| C current (4 tokens incl. `DJTu7vi8…`, `6Hy5Ab…`) | 12.4 M | 632 MiB | 4 rows, `7880460492573110138` |
| C bounded | 5.4 M | 299 MiB | 4 rows, `7880460492573110138` (same) |
| Bound lookup, 100 tokens, `mint_daily` | 0.44 M | 23 MiB | 22 ms |

The 7 newer tokens alone cost 0.85 M rows; the three tokens born 08-31 to 09-26 cost the rest, which is real history and must be read. **Build: one sub-read per bound group, not an OR.**

### 13.7 The three phases, settled from code and data

**Phase 1a (A and C bounded).**
- **Bound per token:** `b = day_start(min(mint_daily first day, summary first_ts day)) − 1 day`. Token with neither → `day_start(today UTC) − 1 day`.
  - `mint_daily` first day: safe by U1 (0 / ~399 k) and by construction (§13.4).
  - `mint_price_summary` `min(first_ts)`: no deletes ever (a `min` column fed by MV). Taking the min of the two can only widen the bound, never narrow it. It covers the moment a young token's first-day `mint_daily` cell is being repaired (R1).
  - No row in either: no stored trade and no candle yet (U1, §13.5). The only window is an insert in flight, where the read equals one taken a moment earlier. That non-atomicity already exists today between A's candle and summary branches (INFERRED). The next A read (≤ 600 s) is exact.
  - **Not used:** `creates.block_time`, the card's anchored `created_at` (both violated, §13.4).
  - The 1-day margin covers the 157 s skew 550×; it costs one extra day part.
- **Lookup:** one guarded read per A tick and per C batch: `SELECT mint, min(d) FROM (SELECT mint, min(day) d FROM pulse.mint_daily WHERE mint IN (…) GROUP BY mint UNION ALL SELECT mint, toDate(min(first_ts)) FROM pulse.mint_price_summary WHERE mint IN (…) GROUP BY mint) GROUP BY mint`. Cost ~23 MiB per 100 tokens, ~25-30 GB/day for A (ESTIMATE). Fresh every read, no cache: a history walk can add earlier days for a token (adoption), and a cached bound would then be too high. **If the lookup fails, the read fails** (no answer; today's retry path), never an unbounded fallback (that would turn a failure into a 3 GiB read).
- **Batches:** group the batch's tokens by bound day; the candle part of the statement becomes `UNION ALL` of `SELECT … FROM pulse.candles_1m WHERE mint IN (group) AND ts >= toDateTime(b) …`, one per group (≤ ~125 groups, usually a handful). A: inside `ath_sql` (`fanout/data_quality.rs:1266`), the summary branch unchanged. C: the inner `b` subquery of `clean_peak_sql_over` (`ath_clean_peak.rs:251`) becomes the same `UNION ALL`; the windows (`min(ts) OVER`, ±15 bars) see exactly the same rows because no row is removed. The seed's one-token C (`?` bound 3 times, `:247`) renders its one group the same way. D unchanged.
- **Tests:** bound ≤ first day − 1 day for every token, and today − 1 day with no row; every asked token in exactly one group; a failed lookup is a failed read; the C windows unchanged on a fixture with a bar before and after a group edge; mutation: drop the margin or use `creates` and a pinned fixture (the `DJTu7vi8…` shape) fails.
- **After-checks (go into `solved-todo-later.md` when it ships):** A rows/call 72 M → ~4-5 M and A timeouts 112/day → ~0; C batch rows/call 8.8 M → ~4.5 M and its timeouts → ~0; `ath_out_of_range` verdict rate and C `unsupported` rate unchanged (no behaviour change); a daily U1 probe (one day part) = 0 for 7 days.

**Phase 1b (floor lane: failures back off; only the unanswered go back).** In `ath_candle_floor.rs`:
1. `Entry` gains `fails: u16` (consecutive failed reads; `restore_into` sets 0).
2. New `fail_backoff(fails) = min(TICK × 2^fails, MAX_BACKOFF)`: 10 s, 20 s, 40 s, … 1 h after ~9 failures.
3. `requeue_into(set, batch)` (`:266`) becomes `requeue_failed(set, batch, now)`: `fails + 1`, `due = now + fail_backoff`, `attempts` and `noted_at` unchanged. **No expiry on failures** (a failed read never answers and keeps being retried, at most hourly). The 7-day `MAX_UNANSWERED_AGE` stays where it is today: successful reads with no summary row. This differs from §5.2, which said "apply the 7-day expiry"; the rule "a failed read must still be retried" decides it.
4. C failure (`:783-790`): today the whole batch goes back. New: the answered tokens that needed no clean read are settled exactly as on success (`apply_checked_floor` applies only the need set, `:594-610`, so for them success changes nothing); answered tokens without a row go through `settle_read` as today; **only the need set goes to `requeue_failed`.**
5. D failure / timeout (`:817-824`): the whole batch to `requeue_failed` (nothing answered).
6. `settle_read` (`:280`): unchanged, except a success clears `fails` (answered → settled; no row → `attempts + 1`, `fails = 0`).
7. C reads chunked: the need set is read in chunks of ≤ 32 tokens, and a token with `fails ≥ 2` alone, so one heavy token cannot hold 500 others (the 36 timeouts were batches of avg 81, max 176 old tokens; one old token reads ~3.5 M rows in ~0.25 s). Each chunk's failure requeues only its tokens.
8. K4 counter: `st_indexer_ath_candle_floor_total{event}` with drained / answered / settled / retried / abandoned / requeued_failed, and a gauge of the pending size.
- Value: correctness hygiene and the missing counter; TB effect small (ESTIMATE ≤ 0.1-0.2 TB/day, the re-run D + C of ~37 failed batches a day).

**Phase 2 (B's finished answer durable): U6 answered NO for `mint_price_summary`.**
- The seed's coverage rung needs `first_ts > horizon` (`trade_backfill.rs:2877-2889`). So no summary row can make a token older than ~29 days "covered", and those are B's tokens (§13.9). Writing B's peak there would not stop the raw read.
- `first_ts` / `last_ts` have five readers that mean "first or last candle": A's coverage rule (`data_quality.rs:1292`), C's launch-hour rule (`ath_clean_peak.rs`, `launch_ts`), the floor's `history_from` (`ath_candle_floor.rs:532`), the seed's coverage and ceiling, and search's `last_activity` (`search_ch.rs:1131`). A synthetic row would change their answers.
- The in-memory skip is voided by the in-memory write ledger (`ch_bounds.rs:1093-1161`, empty on boot), so a durable stamp needs its own durable proof that nothing changed.
- **Design:** on a complete seed only (invariant 4), write Redis `st:indexer:ath_seed_done:{mint}` = {raw peak, lifecycle floor, horizon, rule version, and the `mint_daily` fingerprint `sum(trades), sum(fp)` over [floor day, horizon day]}. The fingerprint is read BEFORE B runs. TTL 30 days (expiry only costs a re-read).
  - Next seed: same floor, same rule version, and the same fingerprint now ⇒ reuse the peak (`best = max(summary, stamped)`) and skip B. Any difference ⇒ run B as today.
  - Exactness (INFERRED from schema and code): B's answer is a max over the token's trades in [floor, horizon]. Any insert there (walk, heal, flag re-insert) adds to that day's `trades` and `fp` sums. A phantom delete goes with a cell repair that changes them. Trades after the old horizon are already in the summary, which the seed maxes in (the ceiling argument at `:2894-2903`). Redis down ⇒ no skip (fail closed, like the over-cap memo).
  - Beside the existing 7-day over-cap memo; ~100 k keys × ~200 B ≈ 20 MB (ESTIMATE). Kept off the card snapshot because prod Redis ran full on 10-12.
- **Value (MEASURED upper bound, `19-u6-phase2.txt`):** 10-12 → 10-16, 16,209 tokens, 26,057 finished B reads, **10,355 (39.7 %) re-read a token whose B read had already finished**, ~**2.0 TB/day** of B's ~4.4 TB/day. Part of that is legitimately re-armed by new history writes (unknown share, U7).

**U2 answered (MEASURED + INFERRED):**
- B's rise is not the fee scan: it skipped only 159 seeds on 10-05 (`exec_fee_rebuild_total{query_failed}`), and `GLOBAL_FEES_EXACT` is not set in the prod env.
- Not restarts: no post-restart surge in the hourly series.
- Not rebuild demand: rebuilds fell 45,611 → 35,176 a day.
- It is **tokens ageing past the rolling 29-day horizon:** `covered` fell 40,588 → 21,520 and `uncovered` rose 2,596 → 4,940. Of the tokens B finished on 10-16, **86 % were first traded more than 29 days ago** (median first day 08-13; 213 / 444 / 750 / 93 of 1,500 born ≤ 29 d / 30-60 d / 61 d to 06-12 / before 06-12). INFERRED consequence: **B grows as the Aug-Sep cohort keeps ageing, until phase 3 (Decision 14) folds that history once.**

### 13.8 Open risks and unknowns, and what settles each

| # | Risk / unknown | Settled by |
|---|---|---|
| R1 | A first-day `mint_daily` cell deleted and re-inserted (cell repair, phantom repair) while A or C reads: bound briefly too late | 1a takes `min(mint_daily, summary first_ts)` (summary never deletes); a daily U1 probe after ship = 0; repair counters show which days they touch |
| R2 | A future writer that adds candles without a `mint_daily` row, or deletes `mint_daily` without the candle rebuild | A pinned test listing the candle writers (fails when one is added); the daily probe |
| R3 | C chunk size 32 still times out on very heavy old tokens | After-number: C batch exceptions → ~0; else the `fails ≥ 2` single-token path isolates them |
| U2' | Re-measure phase 0 on a full 24 h of `ebd949373` | Rerun `11-` queries after 2026-10-17 16:30Z |
| U7 | Share of B repeats re-armed by real history writes (phase 2's true saving) | Phase 2's counter: stamp reused vs fingerprint changed |
| U8 | Exact A and C after-cost | After-numbers 24 h after 1a deploys |

### 13.9 Expected effect, updated (ESTIMATE from the trailing 24 h, 14.3 TB/day)

| | Now | After 1a | + 1b | + 2 | + 3 (Decision 14) |
|---|---:|---:|---:|---:|---:|
| A | 5.63 | ~0.36 (5.8 % + lookup) | ~0.36 | ~0.36 | ~0.36 |
| C batch + floor single | 3.35 | ~1.7 | ~1.6 | ~1.6 | removed with the floor lane (D14 point 6) |
| C single from seed | 0.85 | ~0.55 | ~0.55 | ~0.4 | 0 |
| B | 4.10 (and growing, U2) | 4.10 | 4.10 | ≥ ~2.1 | 0 |
| D | 0.39 | 0.39 | ~0.38 | ~0.3 | ~0 |
| **Total** | **14.3** | **~7.1** | **~7.0** | **~4.8-5.5** | **~0.4 + one fold** |

**Cost of delay:** 1a ≈ **7.2 TB/day** (A ~5.3, C ~1.9); phase 2 ≤ 2.0 TB/day; 1b ~0.1 TB/day; phase 3 ~4-6 TB/day and rising.

### 13.10 Recommendation
1a first: the largest saving, no product decision, proven exact on live data with a measured-safe bound, and it also ends A's 112 daily timeouts (K6), i.e. it restores checks that silently do not run today. 1b next or in the same review cycle (small, separate PR). Phase 2 after 1a, unless Decision 14 is approved first; phase 3 makes phase 2 unnecessary.

---

## 14. The best method: the ATH as a per-day column in `pulse.mint_daily` (2026-10-16 ~19:30Z, PROPOSED; supersedes §13.7's phase 2 and changes the order)

Anand (10-16): "we have a daily rollup table; with it we can get GBs instead of TBs; check how issues 1-6 were solved." Evidence `evidence/07-ath/20-daily-rollup-option.txt`.

**The pattern of issues 1-6 (MEASURED from the issue files):**
- Issue 1: the card's counters = `mint_daily` lifetime sum read once, plus writer deltas; corrected per (token, day) cell with a fingerprint, not by lifetime re-reads.
- Issue 2: a new column in `mint_daily` (`gfee_lamports`) filled by a separate view in the same trade insert (`mint_daily_gfee_mv`, no `MODIFY QUERY`, issue 4's D1 lesson); the cell rewrite made column-complete (`rollup_repair.rs` `with_gfee`).
- Issues 4, 5: compute once, keep durably, recompute only on change. Issue 6: bound by the rows' own day, then replace reads with writer receipts.

**ATH fits the same pattern exactly (MEASURED):**
- `candles_1s_mv`: `high = max(if(ohlc_eligible, greatest(open_price, price_sol), 0.))` over `pulse.trades WHERE is_wash_dust = 0 AND ohlc_side_pool = 0`, then `isFinite(price_sol) AND price_sol > 0`. B (`B-sample.sql`): `maxIf(greatest(open_price, price_sol), ohlc_eligible AND not sentinel)` over the same filters. Same expressions, same filters.
- Live check, 6 (token, day) pairs incl. the pool-native `DJTu7vi8…` and the 133 SOL spike day of `6Hy5Ab…`: **per-day `candles_1m` max(high) = per-day raw-trades max with B's expression, to the last digit, 6 of 6.** The raw read of those 6 days cost 5.4 M rows / 318 MiB.
- Max is idempotent: duplicate folds (the inflated candle days) do not change it.

**Design (PROPOSED):**
1. **Column** `mint_daily.high SimpleAggregateFunction(max, Float64)`, filled by a new separate view `mint_daily_high_mv` from `pulse.trades` with the candle builder's expression (the same builder the live 1s view is pinned to). It also outputs real `min_slot`/`max_slot`, as the gfee view does, because an omitted `min` column defaults to 0.
2. **Cell repair** gains `with_high` (the per-cell rewrite recomputes it from the deduplicated rows), so a phantom or wrong day is fixed by rewriting one cell: Decision 14 point 4 without a new table.
3. **One-time fill:** view first, then fill (max is idempotent, overlap is harmless):
   - cells from 2025-10-17 on: from `candles_1m` per day part (`mint`, `ts`, `high` = ~1.2 GB compressed read once);
   - the 1,981 cells before 2025-10-17 (1,426 tokens): from `pulse.trades`, each read bounded by `mint =` and its day.
   - Fill rows carry neutral `min_slot`/`max_slot` (or real ones from the cell) so no other column moves. Verify on a sample of (token, day) against trades, as above, before any reader switches.
4. **Readers:**
   - **B:** `max(high)` over the token's `mint_daily` days in [floor, now], one point read (~0.3 MB). Same answer as the raw read (per-day proof) and no 50 M-row cap, so the 1,930 `over_cap` seeds a day finally complete. B 4.10 TB → ~1-2 GB/day. The durable-stamp phase 2 (§13.7) is no longer needed.
   - **A:** `max(high)` and first day from `mint_daily` UNION the summary, instead of `candles_1m`. Same high for every token under 365 days (per-day proof); for older ones it adds history the candles dropped (more complete, never less). Coverage input moves from "first candle" to "first stored trade" (`mint_daily` first day / `min_slot` / `first_time`), which is what "we hold its history from birth" means; the `ath_out_of_range` rate is the after-check. A 5.63 TB → ~25-30 GB/day (measured lookup 23 MiB per 100 tokens). If the issue-1 card base read carries `max(high)`, A needs no read of its own (INFERRED, check at build).
   - **D / floor lane:** its summary read can read the same column; small either way.
   - **C (clean peak):** needs single bars (±15-bar windows), so a daily max alone cannot answer it. Interim: 1a bound (§13.7), 2.4+1.8 → ~2.2 TB. Final: a per-day `clean_high` computed once when a day's bars are final (one day part ~1.5 M rows/day read once), with the token's last ~15 bars and a supply change re-read live (forward windows make the tail provisional). Design detail still to write; ESTIMATE ~GBs/day.

**Expected (ESTIMATE, trailing 24 h base 14.3 TB/day):**

| | Now | Rollup column (A, B) + 1a for C | + per-day clean high for C |
|---|---:|---:|---:|
| A | 5.63 | ~0.03 | ~0.03 |
| B | 4.10 | ~0.002 | ~0.002 |
| C | 4.20 | ~2.2 | ~0.01-0.05 |
| D | 0.39 | ~0.39 (or ~0.03 moved to the column) | ~0.03 |
| **Total** | **14.3 TB** | **~2.6 TB** | **~0.1 TB (GBs)** |
| One-time | | ~1.2 GB candles + ~1-2 GB trades for 1,981 old cells | ~0.2 GB/day day-close pass |

**Order (PROPOSED):** P1 column + view + repair + fill (data only, no reader change, verified by sample); P2 B on the column; P3 A on the column; P4 C via 1a now, per-day clean high next; 1b (floor backoff) independent. Decision 14's product parts (coverage label on the wire, bots wait on unknown) stay Anand's decision; they no longer gate the cost.

---

## 15. Build (2026-10-16, Anand: "lets start and complete this end to end")

Brief files (session scratchpad `ath-brief/`: COMMON.md, STREAM-DATA.md, STREAM-FLOOR.md). Two agent streams, every behaviour behind a default-off flag, PRs into `dev`, merges / promotions / prod flags are Anand's steps.

| Stream | Clone | Branch → PR | Flag (default off) | What |
|---|---|---|---|---|
| DATA, PR 1 | `st-wt-ath-daily-high` | `feat/ath-daily-high-data` → **st#3573, Greptile 5/5, CI green (head `22f491c05`)** | `ATH_DAILY_HIGH`, `ATH_DAILY_HIGH_FOLD` | migration 0174 `mint_daily.high` + separate view `mint_daily_high_mv` + activation record + backfill-side view + column-complete cell rewrite + one-time fold from `pulse.trades` (~90 GiB once, per day, paced) + completion marker |
| DATA, PR 2 | `st-wt-ath-daily-high` | `feat/ath-daily-high-read` (stacked) → **st#3574, Greptile 5/5 (head `ba1101285`), tests green; lint red only from dev's own clippy break, fixed by st#3582** | `ATH_DAILY_HIGH_READ` (+ fold complete) | B's raw rung value and A's candle branch read `mint_daily.high` |
| FLOOR, PR 1 | `st-wt-ath-floor` | `feat/ath-candle-bound` → **st#3571, Greptile 5/5, CI green (head `9767a8a6a`), awaiting code-owner review (requested h-wal, shri-prakhar) + merge** | `ATH_CANDLE_BOUND` | 1a: A and C candle reads bounded per token (mint_daily / summary first day − 1 day), UNION ALL per bound group |
| FLOOR, PR 2 | `st-wt-ath-floor` | `feat/ath-floor-backoff` → **st#3572, Greptile 5/5 (head `3b68bd5b4`); CI green after re-running one unrelated flaky st-engine test; reviewers requested** | `ATH_FLOOR_BACKOFF` | 1b: failure backoff, only the unanswered requeued, C chunks ≤ 32, counter |
| C final | `st-wt-ath-clean` | `feat/ath-clean-day-pruned` → **st#3581 (stacked on #3571 + #3573), review in progress** | `ATH_CLEAN_DAY_PRUNED` | §16: exact day-pruned clean peak using `mint_daily.high` (replaces the earlier per-day stored clean-high idea: no new state needed) |

Fold source decision (MEASURED, `evidence/07-ath/21-fold-source-cost.txt`): raw trades for every day, 89.9 GiB compressed once (the 20 columns the expression reads). Not candles (1.2 GB) because exactness would rest on trust reasoning: `candle_day_trust` covers 2025-09-27 → 2026-09-24 only, 13 days are at older formula versions (101/127/132), and the wash-dust filter came after many candle days were built.

**Review fixes (orchestrator, 10-17):** #3571: bound read again after every bounded read (a moved bound = failed read, retried; Greptile P1), clippy, docs count two lookups. #3572: at most 4 clean reads per drain (`MAX_CLEAN_READS_PER_DRAIN`, the rest `deferred`, back unchanged), `answered` counted before the clean read, `drain_batch` returns `FloorEvents`.

**DATA deviations (in #3573's body):** no cutover WHERE on the view (a max cannot double); fold statements bounded by slot ranges (~5 M rows each, 20 M rows / 8 GB caps that throw), not mint-hash buckets (`pulse.trades` is slot-sorted); the fold reads into the indexer and inserts, post-checking 16 mints a day; a day folds 12 h after it ends (past phantom repair's 6 h); dirty-day reset, mutation fence, refold of withdrawn days; quote repair binaries refuse APPLY while the view exists and the fold is incomplete. #3574: reads only for trusted mints (repair trust token before and after, read generation bumped by a day rebuild). Coverage in A becomes "first stored trade within 1 h of creation".
**st#3582 (outside issue 7, unblocker):** `dev` fails clippy since #3579 (`base.clone()` on a Copy value in an exact_counters test); one-line fix, `no-regression-test`.

**Production order (Anand's hand steps, PROPOSED):** merge FLOOR PR 1 → deploy → `ATH_CANDLE_BOUND=1` (A, C save ~7 TB/day at once) → merge DATA PR 1 → deploy → `ATH_DAILY_HIGH=1` (column + view + activation) → `ATH_DAILY_HIGH_FOLD=1` (fold runs ~1-2 days) → merge DATA PR 2 → deploy → `ATH_DAILY_HIGH_READ=1` once the completion marker exists → FLOOR PR 2 any time → `ATH_FLOOR_BACKOFF=1`.

---

## 16. C final: day-pruned clean peak on top of `mint_daily.high` (PROPOSED, 2026-10-16; builds after DATA PR 1)

What C must return (MEASURED, `ath_clean_peak.rs:106-186` at `ebd949373`): per token the clean max, the raw max of retained 1m bars, the first retained bar, and the FDV ceiling. A bar is clean when `(supply <= 0 OR high * supply <= 1e9) AND (ts < first_ts + 3600 OR ((nb = 0 OR high <= 10 * nb) AND high <= 100 * mh))`, where `nb` is the max of the 15 bars before and after it (ROWS, not minutes) and `mh` the median of the 31-bar window.

**Exact day-pruned read (no new state):**
1. Per-day raw highs `H_d` come from `mint_daily.high` (point read, retained days only for the "retained" semantics: `day >= today - 365`). Raw max = `max(H_d)` (proved equal per day, §14).
2. First retained bar and `first_ts` are computed from the token's FIRST retained day only (one small read) and the summary, then passed into the bar read as constants, so they do not depend on which days are read.
3. Visit days in descending `H_d`. For a visited day `d`, read its bars plus context: earlier and later days until at least 15 bars lie on each side of `d` (or the token's first/last bar is reached; a day's bar count is known from the read itself, so context is extended in a second small read only when short). Compute the windows over that range and keep only day `d`'s bars as results: their `nb` and `mh` equal the full series' values because every row the ROWS window touches is present.
4. Stop when the best clean bar found `C*` is ≥ the next unvisited day's `H_d`: no bar there can exceed `C*`. That is exact because a bar's high ≤ its day's `H_d`.
5. If every day is visited without a clean bar, the answer is NoCleanBars, the same as today (that case reads what 1a reads).
6. The supply ceiling is applied per bar inside the read, as today.

**Cost (ESTIMATE):** most tokens resolve on the top day ± context (2-4 day parts instead of ~50 % of 476): C ~2.2 TB/day after 1a → ~0.1-0.2 TB/day.
**Tests:** equivalence against the full read on fixtures with spikes at day edges, sparse tokens (context spanning days), launch-hour bars, a ceiling-capped top bar, and no clean bar; a live equivalence run on a token subset (bounded) before the flag.
**Flag:** `ATH_CLEAN_DAY_PRUNED` (default off), requires `ATH_DAILY_HIGH` fold complete.

---

## 17. Live check of the day-pruning property (2026-10-17, MEASURED, `evidence/07-ath/22-c-prune-property.txt`)

Pruning (#3581) and A's switch (#3574) assume every candle bar of a day is ≤ that day's `mint_daily.high` (the current raw-seed rule). Test: per (token, day), the max kept 1m bar vs the raw-trades max with the column's expression, 15 hash-chosen tokens a day, six days:

| Day | Token-days | Equal | Candle BELOW column | Candle ABOVE column |
|---|---:|---:|---:|---:|
| 09-20 | 14 | 14 | 0 | 0 |
| 09-28 | 15 | 13 | 2 (relative diff ~1e-5, price-formula drift) | 0 |
| 10-02 | 15 | 15 | 0 | 0 |
| 10-05 | 15 | 14 | 0 | **1** |
| 10-10 | 15 | 15 | 0 | 0 |
| 10-14 | 15 | 15 | 0 | 0 |

The ABOVE case: `F2gQ74kYLGRWUM6gWpkah3u98NECyW4zeFN16HNspump`, 10-05 03:31, one `pumpswap_sell`; its candle (high 1.94e-11, 1 trade) was folded when the row counted as eligible; today's rule calls it dust. The candle day was never rebuilt under the newer formula.

**What it means:**
- **B (#3574): unaffected.** The column IS B's rule, so B's answer is identical by construction.
- **C pruning (#3581): not provably equal to today's C** on days whose candles were folded under an older formula: an unread day can hold a bar above its `high` (~1 in 89 token-days in this sample, usually tiny prices; a dust print can also be a spike). #3581's guard only catches it on days it reads.
- **A on the column (#3574):** where a card's ATH came from such a stale bar, the column (current rule) is lower, so the check can newly flag `ath_out_of_range` (the card shows a peak the current rule rejects). That is the check working, but it is a change in verdicts and must be measured before `ATH_DAILY_HIGH_READ`.
- Below-column drift (2/89) is harmless for pruning and only raises A's verified high (fewer flags).

---

## 18. Phase 0 on a full 24 h, U1 again, 1a measured on real batches (2026-10-17 ~10:30-10:55Z, read-only)

Evidence: `evidence/07-ath/23-` to `27-`. Window: 2026-10-16 10:00Z → 10-17 10:00Z.

**Images in the window (MEASURED, ReplicaSets):** `68b8d6966` to 16:24:47Z; `ebd949373` 16:24:47 → 20:54:31Z; `68b8d6966` again (rollback) 20:54:31Z → 10-17 09:02:34Z; **`f16360f82` since 10-17 09:02:34Z**. The ATH files (`data_quality.rs`, `ath_candle_floor.rs`, `ath_clean_peak.rs`) are identical across all three; `trade_backfill.rs` / `ch_bounds.rs` differ `68b`→`ebd` only in flag-cleanup and comments; `bot_decision.rs` changed `ebd`→`f163` only for cohort caps, the ATH gate is unchanged (`git diff`). So one 24 h covers one ATH behaviour. A is flat per hour on every image (217-242 GB/h). ClickHouse itself restarted 10-16 20:49:36Z (`uptime()`), 5 min before the rollback; the rollback's cause is UNKNOWN and not ATH.

### 18.1 Cost per family (MEASURED, `23-phase0-full24h-1017.txt`)

| Family | 10-15 TB (calls, M rows/call) | 24 h to 10-17 10:00Z TB (calls, M rows/call) | Change |
|---|---:|---:|---:|
| A (DQ lane) | 5.49 (1,435, 71.4) | **5.49** (1,468, 69.9) | flat |
| B (raw seed, 3 hashes) | 4.02 (5,094, 15.0) | **2.85** (3,981, 14.2) | −29 % |
| C batch (floor) | 2.36 (4,577, 9.5) | **0.92** (2,063, 8.3) | −61 % |
| C single (floor + seed) | 1.79 (9,476, 3.5) | **1.50** (4,817 + 3,145, 3.5) | −16 % |
| D (summary point/batch) | 0.36 | **0.33** (15,105 + 33,706 + 1,016) | −8 % |
| **Total** | **14.0** | **11.1** | −21 % |

- B and C fell because this window had no rebuild burst hour (max B 280 GB/h; 10-15 17:00 had 734). Seed `uncovered` fell 4,851 → 3,675 while rebuilds `done` held at 34,844. Why fewer old tokens were rebuilt is UNKNOWN; it is not a code change.
- **Exceptions (MEASURED):** A 137 (**126 timeouts at 5 s**, avg 359 tokens, 294 GB read and thrown away: K6 slightly worse than 112); C batch 32 (28 timeouts at 10 s, avg 95 tokens; 4 memory); B 37 at the 2 GiB cap + 3 memory; D batch 13 (11 memory, 2 timeouts).

### 18.2 Outcome counters, 24 h to 10-17 10:00Z (MEASURED, `24-phase0-prom-1017.txt`)

| Counter | 10-15 | Now |
|---|---:|---:|
| floor `read_failed` (token-failures) | 2,590 | **999** |
| floor `unsupported` | 122 | 31 |
| seed `covered` / `uncovered` | 25,160 / 4,851 | 22,707 / 3,675 |
| seed `over_cap` / `deferred` / `miss` / `error` | 2,695 / 3,832 / 404 / 0 | 1,371 / **5,587** / 368 / 14 |
| seed `skipped_seeded` | 1,666 | 963 |
| raw read `ok` / `over_cap` / `error` | 5,003 / 252 / 0 | 3,942 / 97 / 18 |
| DQ ATH lane `ok` / `error` | 1,357 / 14 | 1,330 / **38** |
| floor feed `live_fill within_10x` | 67,659 | 55,677 |

**Restarts since 10-10 00:00Z (MEASURED):** 21 pod starts + 3 container restarts = **24 process starts** (~3.2 a day), up from 17 at 10-16 18:30Z: 18:51Z, 18:55Z (`75b8466cd8-72fj4`, then 2 container restarts), 20:54Z and 21:04Z (rollback), 10-17 09:02Z. Each one empties B's memory stamp, A's cache and the floor's in-memory backoff.

### 18.3 U1 re-checked on two new days (MEASURED, `25-u1-recheck-1016.txt`)

| Probe day (tokens with a candle) | `mint_daily` first day − 1 d violated | summary `first_ts` day − 1 d violated | `creates.block_time` − 1 d violated (no create row) | anchored card `created_at` − 1 d violated |
|---|---:|---:|---:|---:|
| 2026-10-16 (83,440) | 0 | 0 | 0 (9,115) | 0 |
| 2026-09-01 (69,232) | 0 | 0 | **7** (12,603) | **9** |

Total now 9 probe days, ~552 k token-days: `mint_daily` 0, summary `first_ts` 0 on both days probed. `creates` and the anchored card time stay **unsafe** (and `creates` lacks a row for 11-18 % of tokens with candles). The 1a bound stays `min(mint_daily first day, summary first_ts day) − 1 day`.

### 18.4 1a measured on real batches (MEASURED, `27-1a-index-estimate.txt`)

Method: real statements from `system.query_log`; bound looked up per token; `EXPLAIN ESTIMATE` of the `candles_1m` branch, current vs one sub-read per bound group. **Calibration:** on one real 90-token A batch, the index estimate equalled real `read_rows` within 0.1 % in all 6 chunks (e.g. 14,703,651 est vs 14,703,220 real), and **all 6 result hashes were equal** current vs bounded.

| Lane | Batches | Bounded rows / today's rows | Range |
|---|---:|---:|---|
| A | 26 (6 from the last 2 h, 20 across 24 h) | **11.3 %** (20-batch day sample 10.6 %) | 1.8 % - 22 % |
| A, one heavy batch (13 of 90 tokens ≥ 31 d, one 452 d) | 1 | 48.7 % (real reads) | |
| C batch | 8 (last 2 h, 2-3 tokens each) | **30 %** | 13-49 % |
| C single | 12 | **44.6 %** | 59-99 % for 67-142 d tokens |

The 5.8 % in §13.5 was a proxy; this replaces it. What remains after the bound is real history of the old tokens (each reads one granule per day part since its first day); only the column (§14) removes that.

**1a effect (ESTIMATE = measured share × measured 24 h TB):** A 5.49 → ~0.6 + ~0.05 lookups ≈ **0.7**; C 2.42 → ~0.95. **Saving ~6.2 TB/day; total 11.1 → ~4.8 TB/day.**

### 18.5 1b: the code, at `f16360f82` (MEASURED, same lines as `ebd949373`)

- `requeue_into` (`ath_candle_floor.rs:266`) puts the batch back with `due` unchanged (already due), so it is retaken next tick; `attempts` unchanged; no expiry. **New: at `MAX_PENDING` (200,000) it `break`s, so failed mints leave memory without being settled** (they stay in the Redis mirror and only come back at the next restart). `settle_read` (`:280`) has the same silent drop on the unanswered branch (`continue` at the cap). Pending size is unmeasured (no gauge, K4), so whether the cap is ever hit is UNKNOWN.
- D failures (13 a day) requeue the whole batch and are counted by no metric; only C failures reach `read_failed`.
- `apply_checked_floor` (`:588-616`) applies only the need set, so on a C failure the other answered tokens can be settled exactly as on success.

### 18.6 Phase 2 / U6 re-confirmed, and why B grows (MEASURED, `26-b-horizon.txt`)

- `summary_covers_floor` (`trade_backfill.rs:2877`) needs `first_ts > horizon` and the floor `> horizon`. No summary row can make an older token covered: **U6 = NO** for `mint_price_summary`, unchanged.
- `ath_summary_horizon_unix` (`:2800`) = `max(now − 29 d, view created 2026-08-20 21:16:13)`, moved earlier only by `TERMINAL_ATH_SUMMARY_BACKFILLED_AT_UNIX`. **That stamp is not set in prod** (deployment env) and the one-time summary backfill (D5a) **never ran in prod** (`docs/architecture/clickhouse-promotion-checklist.md:268`). So the horizon rolls daily: every token passes from `covered` to raw B 29 days after birth. This is U2's mechanism. Running D5a now gains nothing (`candles_1s` keeps 30 days).
- Whether the rolling clamp is needed at all (the view alone proves completeness for tokens born after 08-20 21:16) is not stated in code: **U9**, below. The column (§19 P4) makes it moot.

### 18.7 New risk R4: each indexer boot replays old view formulas (MEASURED, `26-b-horizon.txt`)

At every boot the indexer re-runs the migration chain: `CREATE ... IF NOT EXISTS` then **15 `ALTER ... MODIFY QUERY` statements** that walk `candles_1s_mv` and `mint_daily_mv` through their historical formulas (e.g. `max(price_sol)` with no dust filter) to the current one, over ~2-3.6 s. Since 10-12, **2 of 14 boots had a `pulse.trades` insert land inside that window** (10-12 13:52:23, 17 rows; 10-16 21:08:16, 7 rows). Those rows were folded into candles and `mint_daily` by an older rule, and a stored max can never come back down. This is one source of the §17 "candle above the current rule" class (INFERRED; the 10-05 example predates `query_log`). It is small, but it breaks "per-day candle high = current rule" that the column readers and C pruning rely on.

### 18.9 Retention: the 29-day rule deletes nothing (MEASURED, `28-retention-check.txt`, system tables + one 8 M-row `day` count)

The 29 days is only B's trust edge for the summary (`trade_backfill.rs:2800`). Deletion is per-table TTL:

| Table | TTL | Oldest data | Size |
|---|---|---|---:|
| `mint_daily` | **none** | 2024-08-20 (1 row); dense from 2026-06 | 8.03 M token-days, 2.04 GiB |
| `mint_price_summary` | none | (one row per token) | 3.31 M rows |
| `pulse.trades` | **no delete**; moved to the cold volume after 60 days | 2024-08-20 | 2.10 B rows, 354 GiB |
| `candles_1m` | 365 days delete | 2025-10-17 | 97 M rows |
| `candles_1s` | 30 days delete (`ttl_only_drop_parts`, so 2 tiny parts from 08-25 linger) | 2026-09-17 (bulk) | 261 M rows |

`mint_daily` by month: 2024-08 → 2026-05 hold only 9,874 token-days in total (sparse early trades of a few tokens); 2026-06 659,893; 07 1,302,709; 08 2,146,215; 09 2,163,779; 10 (to the 17th) 1,742,878. So the planned per-day `high` column (P3) can hold every stored day for good, and B's answer can come from it for the token's whole stored life.

### 18.8 Open unknowns after today

| # | Unknown | Settled by |
|---|---|---|
| U9 | Is B's rolling 29-day clamp needed, or does the view alone prove the summary complete for tokens born after 08-20 21:16? | Moot once B reads the column (P4); not pursued |
| U10 | Does the 200,000 pending cap ever drop failed floor mints? | P2's pending gauge |
| U11 | Share of (token, day) cells where candle max ≠ current-rule max over the whole 365 days (sample: 1 above, 2 below of 89) | P3's one-time reconcile pass counts them all |
| U12 | A's `ath_out_of_range` verdict changes when A reads the column | P4b shadow counter, 7 days |

---

## 19. The end-to-end plan (2026-10-17, PROPOSED)

**Goal:** every ATH lane exact and cheap; total from 11.1 TB/day (MEASURED) to well under 1 TB/day (ESTIMATE); no reader switches until its source is proven equal; bots never see an unknown ATH as known. Phases P1-P6 need no product decision. P7 is Decision 14.

**How each phase ships:** one PR to `dev` from the kept branch where one exists (rebased on current `dev`), in its own clone; every behaviour behind a default-off flag; Greptile 5/5 and CI green; merges, deploys and prod flags are Anand's hand steps; the after-checks go into `solved-todo-later.md` the turn it ships. Savings below are ESTIMATE unless marked; after-numbers are taken 24 h after each flag goes on.

| Phase | What | Kept branch | Flag | Saves (TB/day) | Depends on |
|---|---|---|---|---:|---|
| **P1** | 1a: A and C candle reads bounded per token | `feat/ath-candle-bound` (#3571) | `ATH_CANDLE_BOUND` | **~6.2** | nothing |
| **P2** | 1b: floor failures back off; only the unanswered go back; no silent drop at the cap; counters | `feat/ath-floor-backoff` (#3572) | `ATH_FLOOR_BACKOFF` | ~0.1 (correctness) | nothing |
| **P3** | `mint_daily.high` column + its own view + cell repair + one-time fold from trades + candle/column reconcile | `feat/ath-daily-high-data` (#3573) | `ATH_DAILY_HIGH`, `_FOLD` | 0 (data only) | P5 lands first or with it |
| **P4a** | B reads the column | `feat/ath-daily-high-read` (#3574, B part) | `ATH_DAILY_HIGH_READ_B` | ~2.8 | P3 fold complete + verified |
| **P4b** | A reads the column (after a 7-day shadow) | same branch, A part | `ATH_DAILY_HIGH_READ_A` | ~0.7 | P3, reconcile done, U12 |
| **P5** | Boot replay fix: skip the historical `MODIFY QUERY` chain when the view already has its final definition | new | none (migration runner) | 0 (correctness) | nothing |
| **P6** | C day-pruned clean peak on the reconciled store | `feat/ath-clean-day-pruned` (#3581) | `ATH_CLEAN_DAY_PRUNED` | ~0.8 | P3 reconcile, P5 |
| **P7** | Decision 14: coverage label on the wire, bot ATH gate waits on "since X"/unknown, seed + floor lanes removed | new | per Decision 14 | ~0.3 + K5 closed | **Anand approves Decision 14** |

### P1 · Bound A and C (first)
- Bound per token `b = day(min(mint_daily first day, summary first_ts)) − 1 day`; neither row → today − 1 day (U1: no token with candles lacks a row, 0 / ~552 k).
- One lookup per A tick and per C read, read fresh (never cached: a walk can add earlier days); read again after the bounded read, and a bound that moved earlier = failed read, retried. A failed lookup = failed read (never an unbounded fallback).
- Candle part = `UNION ALL` of one sub-read per bound group (measured 2× better than an OR). A's summary branch and coverage rule unchanged (no candle is removed, so `min(ts)` is unchanged). C's windows see the same rows.
- Tests: bound ≤ every candle on fixtures incl. the pool-native `DJTu7vi8…` shape; each token in exactly one group; failed lookup = failed read; mutation tests (drop the margin, use `creates`) fail.
- After-checks: A rows/call 69.9 M → ~8 M; A timeouts 126/day → ~0 (K6: served tokens checked again); C batch rows/call 8.3 M → ~2.5 M; `ath_out_of_range` and C `unsupported` rates unchanged; daily U1 probe = 0 for 7 days.

### P2 · Floor lane (same review cycle as P1)
1. `Entry.fails` (consecutive failed reads). 2. `fail_backoff(f) = min(TICK × 2^f, MAX_BACKOFF)`: 10 s … 1 h. 3. `requeue_into` → `requeue_failed(set, batch, now)`: `fails + 1`, `due = now + fail_backoff`, `attempts`/`noted_at` kept, **never dropped at the cap** (the cap applies to new notes only), **no expiry on failure**. 4. C failure: only the need set goes back; other answered tokens settle as on success. 5. D failure / timeout: whole batch to `requeue_failed`. 6. `settle_read`: success sets `fails = 0`; the cap no longer drops silently. 7. C read in chunks ≤ 32, a token with `fails ≥ 2` alone. 8. Counter `st_indexer_ath_candle_floor_total{event}` (drained, answered, settled, retried, abandoned, requeued_failed, d_failed) and a pending-size gauge (K4, U10).
- After-checks: requeued_failed ≈ failed reads (~45/day), no 5 s retry loops in logs, pending gauge flat.

### P3 · The column, filled and reconciled (data only, no reader moves)
- `mint_daily.high SimpleAggregateFunction(max, Float64)` from a separate view `mint_daily_high_mv` on `pulse.trades` with the candle builder's exact expression and filters (§14, proven 6/6); real `min_slot`/`max_slot` in its rows.
- Cell repair `with_high`: every per-(token, day) rewrite recomputes it from the deduplicated rows, so a phantom or dust day is fixed by one cell (Decision 14 point 4, no new table).
- One-time fold from `pulse.trades` (~90 GiB once, paced by slot ranges under caps, each day 12 h after it ends), with a completion marker. Raw trades, not candles, because candle days are not all on the current rule (§17, §18.7).
- **New: candle/column reconcile.** One pass over `candles_1m` (~1.2 GB, once) compares each (token, day) candle max with the column; every mismatch is counted (U11) and queued to the existing candle repair for that cell. Then a daily pass on each closed day (one day part, ~1.5 M rows). After it, "every bar ≤ its day's column high" holds by construction, which P4b and P6 need.
- After-checks: sample of (token, day) column vs raw trades = equal (as §14); mismatch count goes to 0 after repair.

### P4 · Readers move to the column
- **P4a, B:** `max(high)` over the token's days in [floor, now] from `mint_daily`, one point read. Same answer as the raw read by construction (the column IS B's rule); no 50 M-row cap, so the ~1,371 `over_cap` and ~5,587 `deferred` seeds a day finally complete. B 2.85 TB → ~GBs. The durable-stamp idea (§13.7) and U9 are no longer needed.
- **P4b, A:** first a 7-day shadow: A computes both verdicts, counts disagreements (U12), serves the candle one. Switch only when every disagreement is explained (reconcile should make it 0). A ~0.7 → ~0.03 TB.
- D reads the same column (small).

### P5 · Boot replay fix (independent, small)
- The migration runner compares a view's current `create_table_query` with the chain's FINAL definition and skips the historical `MODIFY QUERY` steps when it already matches; a fresh database still walks the chain. Closes R4 for every candle and `mint_daily` view, not only ATH.
- Test: second boot issues 0 `MODIFY QUERY`. After-check: `query_log` shows 0 replay ALTERs on the next deploy.

### P6 · C day-pruned
- §16's exact method on the reconciled store: visit days in descending column high, read each with ±15-bar context, stop once the best clean bar ≥ the next day's high. Exact because every bar ≤ its day's column high (P3 reconcile + P5).
- Live equivalence on a token subset (bounded) before the flag. C ~0.95 → ~0.1-0.2 TB.

### P7 · Decision 14 (needs Anand)
- With P3 the store holds a per-day max for every stored trade back to 2024-08-20, so the one-time fold in Decision 14 point 2 is already done by P3.
- Remaining product parts: the ATH carries coverage (complete / since X / unknown) to the card and the wire; the bot entry gate stops passing on "since X" or unknown (K5, ~3 entries a day); the seed loop, summary re-reads and the newborn floor check are removed (point 6), since the card's one durable read now carries the ATH.
- No bot behaviour changes before approval.

### Expected effect (ESTIMATE from the measured 24 h, 11.1 TB/day)

| | Now (MEASURED) | +P1 | +P2 | +P3/P4a | +P4b | +P6 | +P7 |
|---|---:|---:|---:|---:|---:|---:|---:|
| A | 5.49 | 0.7 | 0.7 | 0.7 | 0.03 | 0.03 | 0.03 |
| B | 2.85 | 2.85 | 2.85 | ~0.01 | ~0.01 | ~0.01 | 0 |
| C | 2.42 | 0.95 | 0.9 | 0.9 | 0.9 | ~0.15 | ~0.05 |
| D | 0.33 | 0.33 | 0.33 | 0.1 | 0.1 | 0.1 | ~0 |
| **Total** | **11.1** | **~4.8** | **~4.8** | **~1.7** | **~1.0** | **~0.3** | **~0.1** |

### Order and cost of delay
1. **P1 now** (largest, exact, measured share, no schema change, fixes K6): each day of delay ≈ **6.2 TB**.
2. **P2 and P5** alongside (small, independent, correctness).
3. **P3** next (data only, ~1-2 days of fold), then **P4a** (≈ 2.8 TB/day once the fold completes; B also grows daily while it waits, §18.6), then the P4b shadow week.
4. **P6** after the reconcile.
5. **P7** when Anand decides Decision 14; it no longer gates any cost.

---

## 20. Do we need A, B, C at all? (2026-10-17 ~12:00Z, Anand's question; read-only; evidence `29-need-check.txt`)

### 20.1 What each lane changes (MEASURED)

| Lane | TB/day | What it changes |
|---|---:|---|
| A | 5.49 | `ath_out_of_range` entered for **~118 tokens/24 h** (403 / 7 d; `st_indexer_data_quality_flag_total` counts entries per token, `st-common/src/metrics.rs:8250`) out of ~52 k read: ~47 GB per flag |
| B (seed) | 2.85 | Pod log 10:01-12:01Z: **92 cards raised**, 82 via the raw path (`uncovered` 81, `miss` 1); the log fires only on `AthHistorySeed::Raised` (`trade_backfill.rs:4058-4068`). ≈ 1 in 4 B reads raises a card |
| Floor (D + C batch) | ~1.2 | Same 2 h: 4,459 checked, **551 raised** (12 %) |
| C | 2.42 | Refused 5,193 raises in 7 d (~740/day); in the 2 h log, 71 of 89 refusals were 10×-10,000× above the clean high (e.g. 360.9 vs 0.0345 SOL) |

### 20.2 Why (code at `f16360f82`, traced by a sub-agent, key lines re-checked by hand)

- **The live raise already uses the candle rule exactly** (`candle_verdict`, pinned to `candles_1s_mv` by golden tests, `terminal/mod.rs:1170-1238`). For fills that go through it, the card cannot exceed its candles.
- **Gap 2 (history writers don't raise the peak):** replay, gap heal and backfill-walk fills go through `bump_ath_from_trade`, which returns once `ath_price_sol` is set (`registry/mod.rs:35820-35826`, checked). Their highs reach the card only via B or the floor. INFERRED: the main source of the floor's 12 % and B's raises.
- **Gap 1 (ATH not durable):** the ATH lives in RAM plus Redis `registry:snapshot`; `pulse.token_card` has no ATH column; eviction writes the card back to `token_card` and drops the snapshot field (`mod.rs:33791`, checked). But evictions are now **~172/day** (`st_indexer_card_evictions_total` 24 h: cold 104, emergency 68, budget 0), not the 72-95 k of the 09-26 comment. A small cause today.
- **Gap 4:** the seed's "done" stamp is RAM only (`mod.rs:4553-4564`); 24 restarts since 10-10.
- **Gap 3 (junk in stored peaks):** pre-rule rows in candles and the never-lowered summary `max`. C exists for them, but C itself can leave an ATH too low: by design it refuses a real pump > 100× its neighbourhood (`ath_clean_peak.rs:52-56`, checked).
- **Floor's original job is finished:** the module docs describe the one-time fix for legacy USD peaks (`ath_candle_floor.rs:1-20`); it now runs for every newborn because every birth peak is provisional (`needs_floor`, `mod.rs:20347`).
- **A** compares the card with candles; its targets are only the history-written raises (B, floor), legacy conversions and candle rebuilds. Without A an inflated ATH would reach bots unblocked (`ath_out_of_range` is a Block reason, `st-common data_quality.rs:248, :269-273`).

### 20.3 Verdict (INFERRED from 20.1-20.2)

None of A, B, C, floor is a rule check the product needs for its own sake; each compensates for an upstream gap. Removing them without fixing the gaps would make ATHs wrong (too low on history-written and revived cards, junk on cards, inflated ATHs unblocked). Fixing the gaps makes them unnecessary:
1. History writers raise the peak through the same `raise_ath_on_candle_basis` (raise-only, slot-fenced) → floor and most of B have nothing to add.
2. The ATH is stored durably per (token, day) (`mint_daily.high`, §14) and planted back on revive/adopt → B becomes one point read, then goes; no 29-day horizon.
3. Junk is removed at the source (cell repair under current rules + the boot replay fix, §19 P3/P5) → C has nothing to refuse, and C's own "too low" limit goes with it.
4. A then checks a store that is right by construction; keep it until 1-3 ship, then measure and retire or shrink it.

To measure before building: what the ~118 A flags are; where the floor's ~6,600 raises/day come from (replay, gap heal, walk, newborn first fills).

---

## 21. Is `mint_daily` in sync with `pulse.trades`, column by column? (2026-10-17 ~12:30Z, MEASURED, `30-mint-daily-vs-trades.txt`, script `mdsync.py`)

Method: 25 hash-chosen tokens per day on 11 days (275 token-days); each column recomputed from `pulse.trades` with the views' own expressions (`mint_daily_mv`, `mint_daily_gfee_mv`; side pools excluded), duplicates removed by the table key `(slot, signature, event_index)` (`FINAL` costs ~1.9 GiB per read, so dedup in-query instead; reads by `mint =` + one day, PREWHERE, ~0.8 M rows each).

| Column | Result |
|---|---|
| `min_slot`, `max_slot`, `trades`, `buys`, `sells`, `vol_lamports`, `fees_lamports`, `gfee_lamports`, `gfee_dust_rows` | **In sync on all 275** |
| `fp` (trade fingerprint) | **Not filled before 2026-10-08**: 0 on every sampled row 06-20 → 10-01; filled from 10-08 (part day), complete from 10-09 (whole-table count: 0 zero cells from 10-09) |
| `gfee_lamports` family | Filled from **2026-09-18** (`gfee` zero on ~all cells before; by design, R2: no fee history backfill). `gfee_unstamped_rows` differs on 09-15 and earlier (counts unstamped rows only since the view) |
| `first_sig` / `last_sig` | Differ on some days before 08-25 (08-20: 9 / 1 of 25): **ties**, two trades in the same slot with the same `event_index` (checked: `E2Jw…` 08-20 slot 440475921, both index 0); the pre-08-25 order key cannot break them. From 08-25 the hash tie-break makes them deterministic (0 diffs on 08-26 and later) |
| `first_time` | 3 diffs on 08-01 only: `pulse.trades` holds every sampled trade of that day **twice**, copies 1 s apart in `block_time`, unmerged (23 of 25 tokens); `mint_daily` counted each once (correct); the 1 s is which copy is read |

**For issue 7 (P3 column):** this is the same behaviour the new `high` column would have. Adding a column fills nothing in the past (`fp` and the gfee family are the live examples), so the one-time fill is required and must be verified the same way. The counting columns themselves are exact against deduplicated trades. Side finding: `pulse.trades` partitions with unmerged duplicates (08-01) double any non-deduplicating reader; a max (B, the `high` column) is unaffected.

---

## 22. Columns added by issues 1-6, and is `mint_daily` in sync with `pulse.trades` for old days? (2026-10-18, MEASURED, `32-added-columns.txt`)

| Issue | Column | Filled from | Old days | Needs a fill? |
|---|---|---|---|---|
| 1 | `mint_daily.fp` | **2026-10-08** (record `~mint_daily_fp`, `fp_live_since`) | 0 | No: by design compared only from its since-day (`mint_daily_fp.rs` docs); older days report `fp="not_tracked"` and are checked on the five count legs. A fill would only strengthen old-day checks (optional) |
| 2 | `mint_daily.gfee_lamports`, `gfee_unstamped_rows` | **2026-09-18** (`GLOBAL_FEES_START_DAY=2026-09-18`; fold records `~gfeefold` 09-18 → 10-08, live view `~gfee_mv` 10-08) | 0 | No: R2 (no historical fee backfill); readers show "tracked since" |
| 2 | `mint_daily.gfee_dust_rows` | dust view 10-17 (`~gfee_dust_mv`); dust fold 10-12 → 10-17 (`~gfeedustfold`) | 0 | No (same rule) |
| 2 | `pulse.trades.fee_counted_lamports`, `fee_rule_version` | stamped rows only; `fee_rule_version = 0` rows fall back to the formula in the views | n/a | No |
| 5 | `pulse.cohorts.complete_through_slot` | not the daily table | | |
| 3, 4, 6 | none (4 changed the layout only) | | | |

**The count columns, old days (the system's own proof):** issue 1's daily reconciliation sweep (`CH_COUNTERS_RECONCILE_SWEEP_FROM=20240820`) compared every one of the **512 days** in `mint_daily` with deduplicated `pulse.trades` (`~reconcile`: 412 days `clean`, 112 days `mismatch` 2026-06-12 → 10-07, 1 `mass` day 07-06). Every mismatching cell went to the repair ledger: **80,556 cells, all repaired, 0 pending** (latest state per cell = 0; repairs 10-08 → 10-18, mostly 10-10 → 10-12). The mismatch days were not re-swept after repair, so they carry no `clean` stamp; the 275-sample (§21, taken after the repairs) matched on every count column. INFERRED: the count columns are in sync for all days; a re-sweep of the 101 mismatch-only days would prove it.

**For the ATH column (P3):** same pattern as `fp`/gfee: an activation record, a one-time fill for old days, and the reconciliation extended to compare `high` per cell.

---

## 23. Do we still store bad prices? Is C still needed? (2026-10-18, MEASURED, `33-junk-after-fixes.txt`, `junkcheck.py`)

Issues 1-6 do not validate prices except issue 3 (no phantom trades from abandoned blocks). Price sanity comes from the candle rules (dust 0159, side pool 0127, 10x exec guard, wash dust 0166).

**C's rule run on whole days of `candles_1m`** (bars `high > 0`, as C's SQL; launch hour exempt; ±15-bar windows):

| Day | Bars | Rejected bars | Tokens |
|---|---:|---:|---:|
| 07-15 | 258,003 | 632 | 488 |
| 08-20 | 595,866 | 492 | 133 |
| 09-01 | 677,409 | 33 | 22 |
| 09-20 | 526,589 | 110 | 55 |
| 10-10 / 10-14 / 10-17 | 426 k / 907 k / 754 k | 13 / 10 / 13 | 10 / 10 / 8 |

(A first run kept `high = 0` bars and over-counted 138 on 10-17; corrected above.)

**Would `mint_daily.high` from raw trades under today's rule drop them?** No: on 31 of 31 such token-days (12 on 07-15, 12 on 08-20, 7 on 10-17) the today-rule raw-trades day max equals the outlier exactly. The outliers are in `pulse.trades` and pass every current filter.

**What they are (one case read):** `Dg4B5ev…` 10-17 07:49, 5,015x its neighbours: a real `damm_v2_buy` of 9.35 SOL that moved a thin Meteora DAMM v2 pool from 2.65e-10 to 9.78e-5 SOL for an instant, sold into right after. A real on-chain wick, not a parse error.

**Meaning:** new data is far cleaner (~10 tokens/day vs hundreds on old days), but a daily max from trades still contains these wicks. Whether an instant wick counts as the ATH is a product definition (C says no). If it counts: C is not needed, A/B/C all read `mint_daily.high` only. If not: the outlier rule must stay (C on the 2-4 top days, or a once-per-day clean high).

---

## 24. Build 2026-10-18 (steps 1-4 in parallel)

| Step | PR | Head | State |
|---|---|---|---|
| 1 data path | **st#3609** → dev | `0907d992f` | open, mergeable; dev merged in 10-19 (`f0c63f9cb`); tests 20,102 pass / 2 fail = dev's own `fold_proof` tests (dev fails the same two, TRE-7215); Greptile 5/5 at this head; new fix: fold owes no day once `~high_fold_done` stands (a late day can no longer be reset to 0 while the column reads complete) |
| 2 readers | **st#3608** (base step 1) | `4b7494c45` | open; step 1 merged in; tests 20,117 / 20,119 (2 = dev's fold_proof); Greptile 5/5 at head |
| 3 day-pruned C | **st#3615** (base step 1) | `f85450e1f` | open; step 1 merged in; migration **0178**; dedup window + `last_at` on the bound table; round queries split under 128 KiB; tests 20,134 / 20,136 (2 = dev's fold_proof); Greptile 5/5 at head |
| 4 boot replay fix | **st#3613** → dev | `d17a8ad83` | open; Greptile 5/5 at head; task-ci all test steps success; PR CI `test` 19,986/19,987, the one failure is dev's own (`fold_proof` dedup-window test on dev's new `pulse.trades_marks` view, 0176, TRE-7215; dev's own CI red in the same step on `809c00af8`). Flag `CH_BOOT_VIEW_FINAL_ONLY` default off |

Step 1 vs #3573: cumulative diff applied with no conflicts (#3573's last commit had already merged dev's `GfeeCols`); NEW: `high` in the daily reconciliation (tracked days only: column + view with this rule hash + `~highfold` record or after activation; untracked days labelled `high="not_tracked"`; bit-exact; mismatch → repair ledger; metric `mismatch_fields_total{field="high"}`; flag off = SQL unchanged, pinned); fold fixes: inserts with `insert_deduplicate=0` (a dirty-day retry could otherwise be deduplicated away and leave highs at 0), completion no longer waits when the activation day has no trades partition, fold sets the completeness gauge each tick. Technical choice (orchestrator agrees): the reconciliation's high is compared over every stored copy of a fill, as every writer of the column folds every copy; comparing the lowest-slot copy only would flag cells the rewrite writes back unchanged (endless loop). Known limit: a day reconciled before it became tracked is compared on `high` only when its partition next changes (the fold's own post-check covers folded days).

---

**Step 2 notes:** flags split: `ATH_DAILY_HIGH_READ_B=1`; `ATH_DAILY_HIGH_READ_A=off|shadow|1` (shadow serves the candle answer, counts verdict pairs in `st_indexer_ath_daily_high_shadow_total{candle,daily,agree}`). Readers require `FoldState::readable_for` = fold complete AND no dirty day (Greptile P1; touches step-1 code inside #3608). **D left unchanged** (reasoned): the seed's cheap rung needs the summary's first candle for coverage, and a stale candle can sit above the column, so moving D could lower an answer; D is 0.33 TB/day.
**Step 3 notes:** pruning on `mint_daily.high` was proven NOT exact (test with a stale day whose candle is above the column). Instead migration **0178** adds a new table `pulse.candles_1m_day_high` (per mint, UTC day: max kept high + inserted-row count) filled by a view on `pulse.candles_1m` itself, so every kept bar is ≤ its day's bound whatever rule wrote it (every write to candles_1m is an INSERT; deletes only leave the bound higher). One-time fill ~1.2 GB (`ATH_CANDLE_DAY_HIGH`), completion record `~c1mhigh_done`; the pruned read (`ATH_CLEAN_DAY_PRUNED`) falls back to today's read on any moved bound, ring fence, backfill ledger change, `system.mutations` on candles_1m, or identity change. New table vs C4: justified by the failing exactness case. Step 3 does not need step 1's column.

---

**Step 4 notes:** root cause of the replay (INFERRED, reproduced on clickhouse-local 24.8.14.39): the schema fingerprint skip already exists but never matches, because ClickHouse stores 0165's wrapper with brackets (`WHERE (is_wash_dust = 0) AND (ohlc_side_pool = 0)`) and `main_pool_mint_ddl`'s "already wrapped" check misses that form, so Verify and Execute render different texts and every boot runs the full Execute pass. The PR makes Execute harmless (defer the 7 views' MODIFY QUERY, apply only the final once or skip when `formatQuery` proves it deployed; fail closed). Follow-up (not in the PR): fix the bracket check so the fingerprint matches and deploys skip DDL entirely.
**Merge check 10-19:** step 4 merges cleanly on dev; step 1 conflicts with current dev in `ch_shapes.rs`, `graduate_quote_repair.rs`, `rollup_repair/tests.rs` (dev moved 10-18), so steps 2 and 3 do too; step 1 agent sent back to merge dev.

---

**Final check 2026-10-19 (orchestrator):** all four PRs Greptile 5/5 at their exact heads. Merge simulation on dev `97fa8c34b` in order 1 → 2 → 3 → 4: 1 clean, 2 clean, **3 conflicts after 2** (both-sides additions in `ch_shapes.rs`, `clickhouse-observability.md`, `st-common.md`; resolve when 2 lands), 4 clean. Migrations after all: 0174 (step 1), 0176/0177 (dev), 0178 (step 3). Every PR's only red tests are dev's two `fold_proof` tests (TRE-7215 owner must fix dev first). Re-drive dedup for step 3's table relies on insert tokens (`candle_pool.rs:994-995`, `candle_repair.rs:1804`); a tokenless double insert only makes the pruned read fall back (row-count check), never wrong.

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

- 2026-10-17 ~10:30-11:00Z: phase 0 on a full 24 h (11.1 TB/day; A flat, B and C lower, no rebuild burst); 24 restarts since 10-10; U1 re-checked on 10-16 and 09-01 (mint_daily/summary 0, creates 7, card 9); 1a measured on 26 real A batches (11.3 %, index estimate calibrated against real reads, hashes equal), C 30-45 %; floor cap drop found; B grows because the summary backfill stamp was never set (rolling 29-day horizon); R4 boot replay of old view formulas (2 of 14 boots had trades inside). §19 end-to-end plan P1-P7.
- 2026-10-17: Anand closed every ATH PR (#3571-#3574, #3581); branches kept. Savings figures in §13-§16 are ESTIMATES (proxy model), not measurements; the candle re-layout idea for C is untested.
- 2026-10-16 ~20:00Z: build started (§15): agents DATA (column, fold, readers) and FLOOR (1a, 1b).
- 2026-10-16 ~19:30Z: Anand pointed at the daily rollup. §14: per-day candle high = per-day raw-trades max with B's expression (6/6); design = `mint_daily.high` column via its own view, cell repair, one-time fill from candles (~1.2 GB); A and B to GBs, C via 1a then per-day clean high.
- 2026-10-16 ~18:30-19:00Z: phase 0 (trailing 24 h; only 2 h on `ebd949373` exist) and U1-U6 settled read-only (§13). U1: `creates` and the anchored card time are unsafe bounds; `mint_daily` first day is safe (0 of ~399 k token-days). 1a re-proven exact with it (A, C). C's tokens are old (C falls ~50 %). U6: phase 2 cannot use the summary; durable stamp + `mint_daily` fingerprint. U2: B grows as tokens age past the 29-day horizon. K6 found (A timeouts).
- 2026-10-16: research (read-only). The ~14 TB/day family was traced to three statements. The bounded A read was proven identical on a live subset. The floor lane's endless requeue was found in code and in counters. The repeat seeds were measured. The code map was written by a sub-agent and checked against the code.
