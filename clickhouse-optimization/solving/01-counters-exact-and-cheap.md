# Issue 1 · Token lifetime counters: exact, without lifetime re-verification

**Status:** **CLOSED 2026-10-18** (all parts live in prod `a015b61d0`, flags removed; `counters_rebuild` 25.4 → ~0.8 TB/day; see the closing row in §11). **Reopened 2026-10-20** for a residual `counters_rebuild` ~1-2 TB/day that the T-CLEAN pass missed (§11, last rows); handled by this issue's session. The line below is the original 10-06 status, kept for history.
**Status (2026-10-06):** IMPLEMENTATION IN PROGRESS on branch `feat/counters-exact`. Nothing changed in production.
**Opened:** 2026-10-06 · **Owner:** Anand · **Linear:** [TRE-6074](https://linear.app/trenchersai/issue/TRE-6074/clickhouse-redesign-issue-1-exact-token-counters-without-the-23-tbday)
**This file is self-contained.** A new session needs only this file and its evidence folder `evidence/01-counters/` (raw SQL, PromQL, code references, sources). The rules for working on it are at the end.

Labels: **MEASURED** (a production number with its query, or code at commit `af9b3b44b` with file:line), **INFERRED**, **ESTIMATE**, **PROPOSED**, **UNKNOWN**.

---

## 1. The problem in plain words

Every token card shows lifetime counters: trades, buys, sells, SOL volume and venue fees. Users see them on the token boards and the terminal, and filters use them. No bot gate reads them.

To keep those counters honest, the indexer re-checks a token's whole trade history in ClickHouse every time a repair writer touches that token. That re-check is the single most expensive thing ClickHouse does:

| Last 24 h (to 2026-10-06 07:00 UTC) | Value |
|---|---|
| Lifetime re-check reads (`counters_rebuild`) | **22.8 TB**, 20,852 calls |
| Share of all ClickHouse reads (71.7 TB) | **32 %** |
| Re-checks killed for running too long | **2,177** |
| Rows read per re-check | ~9.1 million |
| Re-checks that agree with the rollup | 18,130 (96.4 %) |
| Re-checks that disagree | 570, and nothing repairs them |

And it does not even protect the copy users see. The counter on the in-memory card is the least exact copy of the four that exist.

**The requirement (R1, Anand, 2026-10-05):** the counter must be correct for the product. The cost may **not** be removed by accepting errors, disabling the verification, sampling it, or weakening it. The exact counter must be made cheap. No repeated scans of a token's whole history. Restarts, duplicates, rows from abandoned blocks, corrections and recovery must all be handled without full rebuilds. Avoid new tables unless the analysis justifies them.

---

## 2. Live metrics

### 2.1 Cost by day (MEASURED, `evidence/01-counters/01-clickhouse.txt`)

| Day | Re-check calls | TB read | Killed |
|---|---:|---:|---:|
| 2026-10-03 | 17,604 | 28.49 | 2,843 |
| 2026-10-04 | 21,132 | 31.13 | 2,861 |
| 2026-10-05 | 20,877 | 23.57 | 2,330 |
| 2026-10-06 (to 07:00) | 6,325 | 7.53 | 780 |

(10-03 and 10-04 include a 16-hour episode in which a safety bound switched itself off.)

### 2.2 The related reads, last 24 h (MEASURED)

| Family | Calls | TB | Rows per call | Killed |
|---|---:|---:|---:|---:|
| `counters_rebuild` (lifetime re-check) | 20,852 | 22.84 | 9.1 M | 2,177 |
| `mint_daily_counters` (rollup reads, all arms) | ~142,700 | 1.48 | ~183,000 | 16 |
| `counters_bound_shadow` (checks the re-check's floor) | 197 | 0.24 | 20.9 M | 0 |
| `fold_confirm` (daily rollup confirmation) | 320 | 0.02 | 7.1 M | 0 |

### 2.3 Outcome counters, last 24 h (MEASURED, `evidence/01-counters/02-prometheus.txt`)

| Counter | Value |
|---|---:|
| Re-check after a repair write: agree / disagree / error | 18,130 / 570 / 319 |
| Sampled re-check: agree / disagree / error | 244 / 7 / 5 |
| Rollup door 1 (with fees): refused, `gate_closed` | 46,644 |
| Rollup door 2 (without fees): served | 46,637 |
| Rollup door 2: refused, `zero_flag_off` (real fallbacks) | 7 |
| Rebuilds: done / timed out / failed | 43,750 / 1,911 / 982 |
| Repairs of a disagreeing cell (`rollup_repair`), 7 days | 0 |
| Daily rollup gate | open; worst fold ratio 100 |

### 2.4 Tables involved (MEASURED)

| Table | Rows | Size | Parts | Partitions | Key |
|---|---:|---:|---:|---:|---|
| `pulse.trades` | 1.88 B | 308 GiB | 1,669 | 502 (by day) | ORDER BY (slot, signature, event_index) |
| `pulse.mint_daily` (the rollup) | 7.16 M | 1.83 GiB | 49 | 20 (by month) | ORDER BY (mint, day) |

---

## 3. How it works today

### 3.1 Four copies of the same numbers

| Copy | What it is | Exact? | Can it go down? |
|---|---|---|---|
| In-memory token card | what users see | **No.** It applied about 540 trades twice in one day, and a card that comes back after eviction starts from zero | No: raise-only (`registry/mod.rs:15779-15781`) |
| Redis snapshot | a copy of the card, written every second | copies the card's errors | follows the card; deleted on eviction |
| `pulse.mint_daily` | one cell per (token, day), summed by a materialized view inside every trade insert | **Yes against stored rows:** total trades equal stored trade rows exactly on 8 of 8 days checked (`research/30-ch-day-identity.txt`) | No: only by deleting and rebuilding a cell |
| `pulse.trades` | every stored fill | contains rows that are not real trades (§3.4) | no delete path |

### 3.2 The rollup

`pulse.mint_daily` is filled by the view `pulse.mint_daily_mv` on every insert into `pulse.trades`. The view groups only the inserted batch by (token, day) and writes one small row; background merges add rows with the same key together. Columns: `trades`, `buys`, `sells`, `vol_lamports`, `fees_lamports` (venue fees), `min_slot`, `max_slot`, and first/last trade states (`first_sig`, `first_time`, `last_sig`, 73 % of the table's bytes). A token's lifetime value is `sum(...) WHERE mint = X`.

Consequences: a stored row is always counted; an inserted duplicate is counted twice; nothing can be subtracted.

### 3.3 The re-check

```text
repair writer (gap heal, catch-up, walks) accepts rows for a token
   → token stamped "recently written" for 3,600 s                 ch_bounds.rs:1119
   → its next counter rebuild reads the lifetime sum from the rollup
   → because it is stamped and CH_SHADOW_VERIFY_POST_WRITE=1,
     it re-derives the WHOLE LIFETIME from pulse.trades and compares   trade_backfill.rs:4170-4206
   → agree: apply the rollup value; disagree: apply the raw value, log; error: apply nothing
   → applied only if it raises tx_count                            registry/mod.rs:15779-15781
```

Why it is so expensive and does so little:
- **No notion of what was written.** It re-reads the token's whole life even when a heal added a handful of rows. Repair writers inserted roughly 15,000 to 26,000 rows a day.
- **Stamped before dedup and re-stamped on every requeue** (`trade_backfill.rs:7646-7654`, `gap_heal.rs:3605-3612`, `:6527`): tokens whose scan can never finish are re-checked all day.
- **The two sides count different things.** The raw side counts distinct `(signature, event_index)`; the rollup counts stored rows. A transaction stored at two slots makes them differ by one, permanently. Most of the 570 disagreements are this, or the re-check's lifecycle floor cutting real history (the rollup was right in three of four large cases examined).
- **Nothing repairs a disagreement.** `rollup_repair` has made 0 repairs in 7 days. The per-(token, day) verify that exists (`rollup_repair::note_post_write`) has never run, because only walk settles feed it and walks are held by the hot-horizon guard (3,996 skipped a day).
- **The first batch after every boot is never stamped** (`persistence/clickhouse.rs:2444-2448`): 8,866 rows in 7 days that no check ever looks at.

### 3.4 Rows that are not real trades (MEASURED, `research/`)

The indexer ingests at **Processed** commitment, about a second before the cluster confirms a block.
- **Rows from blocks that never finalized ("phantoms"):** about 983 a day in the hourly audit (7-day average 835). Nothing removes them; they are counted in the rollup and on cards.
- **Fork re-inclusions:** the same transaction appears at two slots, about 700 to 2,800 times a day (p50 slot gap 6, max 116). The writer's key door keeps the first copy that arrives.
- **The door often keeps the wrong copy.** In a sample of 40 rows from 10-05 fork pairs, the kept copy was in a non-finalized slot 28 times (`research/51-fork-pair-canonical-sample.txt`). The sample is clustered (several rows per transaction), so the rate is uncertain, but it is clearly large. INFERRED: a large part of the "phantom" rows are made by the door itself.
- **Both copies stored ("twins"):** about 70 to 130 a day (INFERRED from one bounded hour).

### 3.5 What the writer already guarantees (MEASURED, 24 h)

22.28 M rows inserted in 19,128 commits, 0 insert failures, 0 probe failures. Dedup doors dropped 2,369 in-batch, 102 already committed, 9 boot-band, 8 pre-existing. Same-key duplicate rows in the table: about 0 (FINAL count equals physical count at confirmation on 16 of 16 days). Door state is lost at restart (15 min / 400,000 keys).

### 3.6 Card evictions (MEASURED)

75,000 a day on 10-03; 241,000 on 10-04 to 10-05, including a 174,000 emergency burst at 10-05 04:58 that dropped the card count from 600,000 to 429,000; **194 in the last 24 h**. This is not a policy change: the card store is refilling (512,000 now, ~85,000 a day) and budget evictions of 60,000 to 75,000 a day should return around 10-07 (INFERRED). Re-adoptions are still ~8,500 a day, and 6,660 of them are still thin after an hour.

---

## 4. What must stay exact

1. Each **canonical** trade counted exactly once in the durable aggregate. Canonical = one fill identified by `(signature, event_index)`, in a block the cluster confirmed.
2. No non-canonical row counted (phantoms, the abandoned copy of a fork pair, twins).
3. What a user reads converges to the durable aggregate plus the trades not yet durable, and is never permanently above or below it.
4. Any violation of 1 or 2 is detected by a check that is **complete** (cannot miss one) and **exact** (integer equality, every token, every day), and is then corrected.

---

## 5. Options researched

### 5.1 The first proposal, and what the research found wrong with it

The first proposal (`redesign/R1-R2-counters-and-fees.md` §2, 2026-10-05) was: gate durable writes on confirmation; card = durable sum + pending fills; verification = V1 "check each (token, day) cell a repair writer wrote" + V2 "day identity" (sum of cells = rows of the day).

| Part | Finding (MEASURED unless marked) |
|---|---|
| Confirmation gate | **Feasible and cheap.** Our stream protocol carries slot status (PROCESSED, CONFIRMED, FINALIZED, DEAD, …) (`laserstream-core-proto-9.3.0/proto/geyser.proto:64-72, 138-141`). We do not subscribe to it today (`laser.rs:1972-2010`); the Helius SDK subscribes to processed slots only and hides them (`helius-laserstream-0.4.1/src/client.rs:102-113`). Cost under ~1,000 credits a day (INFERRED, helius.dev billing). Confirmed trails processed by 0 to 1 slot, ≤ 400 ms (public RPC sample, not our stream). The writer already holds rows up to 5 s, so the gate adds ~0 durable lag |
| V1 written-cell check | **Unaffordable on today's layout.** One (token, day) check reads 13.7 to 21.3 M rows, about 0.75 to 1.2 GB, even for a token with 7,135 trades that day; the mint bloom index prunes only 6 of 8 parts (`research/40-ch-cell-check-estimates.txt`). The proposal's "58 MB" was wrong by 15 to 20×. At ~26,000 cells a day that is ~25 TB again |
| V2 day identity | **Not a complete detector.** It is true every day while ~1,000 non-canonical rows a day are stored, and it cannot see offsetting errors between tokens |

### 5.2 Ranked designs (from `research/00-INDEX.md` and the research report)

| # | Design | Correctness | Reads/day (ESTIMATE) | Main risk |
|---|---|---|---|---|
| **1** | **Gate at Confirmed** (slot-status subscription; gate in the writer's live flush and in the replay lanes) **+ per-day full-cell reconciliation with a fingerprint + card = durable sum + acked deltas + pending overlay** | Only canonical rows are ever stored, within seconds; every cell of every token checked exactly once a day; card can go down | ~4 to 11 GB reconciliation + 0.1 to 0.8 TB card reads today (~0.05 TB after a `mint_daily` re-layout) | Whether CONFIRMED arrives for every slot (UNKNOWN); behaviour when confirmation stalls |
| 2 | Same without the gate: store at Processed; the daily reconciliation drops finalized-skipped slots and picks the canonical twin | Exact after the day is sealed (D+2); provisional before | same | ~1,000 wrong rows a day for up to 2 days; other rollups (candles, trader PnL) stay wrong |
| 3 | First proposal as written (gate + V1 + V2) | V2 incomplete; V1 misses unstamped first-batch rows | ~25 TB on today's layout | depends on re-sorting `pulse.trades` |
| 4 | Retract later: negative deltas into `mint_daily` plus a lightweight DELETE of dead-slot rows | Exact for `mint_daily`; candles and trader PnL need rebuilds | small | ~300 mutations a day; `mint_daily` sums are unsigned; many views to keep consistent |
| 5 | A `uniqExact` aggregate keyed by trade identity, or an authoritative counter in Postgres or Redis | Fixes same-key duplicates only, not phantoms or volume; Redis is not durable here; Postgres at ~330 writes/s | uniq states are GBs per read for big tokens | high |

Rejected after research (ClickHouse 24.8.14.39 semantics): a collapsing `trades` table with signed rows (every one of 20+ read shapes changes, and duplicates move to the cancel rows); a tombstone column with ReplacingMergeTree (the view folds the tombstone as a new row).

### 5.3 Design 1 in detail (PROPOSED, current best; not proven)

**a. Confirmation gate.**
- Add one slot filter to stream A: `filter_by_commitment = false`, `interslot_updates = true` (DEAD arrives as an interslot update). Consume `UpdateOneof::Slot`.
- The writer's live flush (`persistence/clickhouse.rs:19256-19272`) commits only rows whose slot is CONFIRMED and keeps the rest for the next flush. Rows of a slot that dies, or is bypassed by a confirmed chain (the `parent` field), are dropped.
- The same gate applies to every lane that writes trades. Gap-heal gRPC replay is hard-coded Processed (`gap_heal.rs:5077`). Block walks and catch-up use RPC, finalized by default (INFERRED).
- Fallback rule needed because coverage is unknown: a held slot that never receives CONFIRMED is resolved when FINALIZED passes it (keep if it is on the finalized chain, drop otherwise).
- Effect: phantoms and the wrong fork copy are never stored. The canonical copy is the only one committed, apart from a twin that arrives after the door's window, which the reconciliation catches.

**b. Per-day full-cell reconciliation.**
- Once per day partition (and for the few older partitions a repair touched that day), one pass: `GROUP BY mint` over the partition read with FINAL, computing the five sums plus a fingerprint `sum(cityHash64(signature, event_index))`.
- Compare cell by cell with `pulse.mint_daily` for that day. The fingerprint needs one new summed `UInt64` column in `mint_daily` (8 bytes per cell). It makes "same totals, different trades" detectable.
- Twins: detect in sliding slot windows (a blockhash is valid ~150 slots; measured max pair gap 116).
- A mismatching cell is rewritten from the values computed in the same pass (no second raw read), through the existing `rollup_repair` rewrite path, and alerted.
- Cost: the needed columns of one day partition are 3.62 GiB uncompressed (2.29 GiB compressed); partitions touched on 10-05 were today, yesterday and two old days with 12 and 84 rows (`research/41-…`, `42-…`). About 4 to 11 GB a day, against 22.8 TB today.
- This replaces the lifetime re-check, the bound shadow, and the incomplete day identity. It is complete: it checks every cell of every token, not only cells someone wrote.

**c. The card.**
- Card = lifetime `mint_daily` sum, read once when the card appears + per-token deltas the writer emits when it commits rows after that read (use the existing keyed insert fence so the read and the commit stream form one consistent cut) + an in-memory overlay of fills not yet durable, keyed `(signature, event_index)`, so a duplicate delivery is a no-op and an abandoned fill is removed.
- No raise-only rule. Memory for the overlay: ~5,000 entries (~1 MB) at 10 s of durable lag; ~32,000 (~6 MB) during a 60 s confirmation stall (fill rate 332/s average, 528/s peak).
- One lifetime read per card appearance: today 176,000 to 186,000 rows over 43 to 50 parts, ~10 MB. At 10,000 to 80,000 appearances a day that is 0.1 to 0.8 TB a day. With `mint_daily` unpartitioned and granularity 1024, ~8,000 rows and under 0.5 MB (ESTIMATE).

**d. What is reused.** The writer's dedup doors and keyed insert fence; `rollup_repair`'s cell rewrite; the daily confirmation scheduling (`fold_confirm`, day gate); the hourly phantom audit, kept as the monitor that proves zero phantoms are stored. **New tables: none.** New columns: one fingerprint sum in `mint_daily`.

### 5.4 Dependency on table organization (recorded by Anand, 2026-10-06)

The daily verification is only as good as the tables it reads, and today the data is not organized for it. Anand's direction: record this now, and fix the table organization as its own step after the current step (the workload and requirements work), in the schema redesign (step 5 of `../01-redesign-plan.md`).

What today's layout means for this issue (MEASURED unless marked):
- **`pulse.trades` is sorted by slot, not by token.** A once-a-day pass over a whole day partition still works on today's layout (~3.6 GiB of needed columns per day, `research/41-ch-day-partition-columns.txt`), because it reads the day anyway. But anything that asks about one token reads 13 to 21 million rows (`research/40-ch-cell-check-estimates.txt`): checking one suspicious cell, rebuilding a cell from its rows, or explaining a mismatch. With trades organized by token inside a time partition, a token-day is its own few hundred rows (INFERRED).
- **`pulse.mint_daily` is partitioned by month with 8,192-row granules.** One token's lifetime read opens 43 to 50 parts and ~180,000 rows to return one row, and the card reads it on every appearance. Unpartitioned with small granules: ~8,000 rows (ESTIMATE).
- **73 % of `mint_daily`'s bytes are first/last-trade states** that the counters never read.
- **Day partitions of `pulse.trades` keep receiving late rows** from repair lanes (four partitions touched on 10-05), so "a day is sealed" needs an explicit rule before the daily verification can mark a day final.

What is decided now: nothing about the new layout. The requirements this issue puts on it are:
1. A day of trades can be read once, cheaply, with FINAL semantics, for the daily reconciliation.
2. One token's rows for one day can be read without scanning the day.
3. One token's lifetime sums are one small read.
4. A day has a defined "sealed" point after which late rows are either refused or force a re-check of that day.

These go to step 5 as inputs, together with the other surviving reads. Until then, design 1 can run on today's layout at the costs in §5.3, and the per-token paths (rebuilding a single cell, card reads) stay expensive.

### 5.5 What this design deliberately does not decide

- The `pulse.trades` sort order and the `mint_daily` layout: decided in step 5 (§5.4 lists what this issue requires of them).
- The `mint_daily` layout change (unpartitioned, smaller granules). It makes card reads cheaper; it is an improvement, not a requirement for correctness.

---

## 6. Open unknowns and the experiment that settles each

| # | Unknown | Experiment | Where | Cost |
|---|---|---|---|---|
| E1 | Does LaserStream send CONFIRMED (or DEAD) for every slot, and with what delay on our stream? | One-hour subscription with `slots{filter_by_commitment:false, interslot_updates:true}` plus block meta; count per slot which statuses arrive and when | staging/lab indexer or a small script; needs the Helius key (Anand) | < 1,000 credits |
| E2 | Real cost and peak memory of the per-day reconciliation pass | Run the pass on a copied day partition (~21 M rows); then once on production off-peak with a session byte cap of ~4 GB after `EXPLAIN ESTIMATE` | lab ClickHouse `clickhouse-lab-0`, then prod read-only | minutes |
| E3 | Card read cost on a re-laid `mint_daily` | Copy the 1.8 GiB table to the lab in the new layout; replay 1,000 token reads from the query log | lab | small |
| E4 | Gate correctness end to end | Replay one hour of the stream on a test indexer with an injected abandoned slot and a fork pair; check only the canonical copy is committed and the card overlay retracts | lab / test indexer | hours |
| E5 | Stored-twin rate over a full day | 24 sliding one-hour bounded reads on production (~50 MB each), one at a time | prod read-only | ~1.2 GB total |
| E6 | Distinct (token, day) cells written by repair lanes per day | A measurement-only counter at the commit site | needs a small code change | n/a |
| E7 | Rate at which the door keeps the wrong fork copy | Re-run the fork-pair sample de-duplicated by transaction (one row per signature), ~200 pairs | prod read-only + public RPC | small |

---

## 7. Validation before switching

- **Correctness:** for a set of days, the reconciliation's per-cell values equal `mint_daily` after the gate is live (0 mismatching cells), and the phantom audit reports 0 stored phantom rows.
- **Card:** for a sample of tokens across sizes, the card value equals durable sum + overlay at every check; after an injected restart and an injected eviction, the card returns to the same value from one read.
- **Cost:** `counters_rebuild` 22.8 TB/day → 0; reconciliation ≤ 11 GB/day; card reads measured.
- **Rollback:** each part has a switch: the gate can be turned off (writes return to Processed); the reconciliation is read-only apart from cell rewrites; the old re-check can be re-enabled until the new path has run clean for a week.

---

## 8. Expected effect (ESTIMATE, to be replaced by measurements)

| | Today | After design 1 |
|---|---:|---:|
| Lifetime re-check reads | 22.8 TB/day | 0 |
| Bound shadow | 0.24 TB/day | 0 |
| Reconciliation | (none) | 4 to 11 GB/day |
| Card lifetime reads | ~1.5 TB/day | 0.1 to 0.8 TB/day; ~0.05 after re-layout |
| Killed queries from this family | ~2,200/day | 0 expected |
| Non-canonical rows stored | ~1,000/day | 0 |
| Disagreements nobody repairs | ~570/day | every mismatch found and rewritten daily |
| Card double-applies / zero after reload | yes | no (duplicates are no-ops; reload rebuilds from one read) |

---

## 9. Product decisions still open for this issue

**P4 DECIDED by Anand 2026-10-06: GROSS.** The card's lifetime `total_volume_sol` is the gross sum of every fill, wash legs included, exactly as `mint_daily.vol_lamports`; part C switches the live PumpSwap increment to gross. `CountedTally` (wash detection) is unchanged. Original question: displayed lifetime volume, gross or wash-netted? See section 11. Today the card shows net volume between rebuilds and gross after each rebuild. Gross is exact and cheap now; net needs a new stored column and is exact only from the day it starts. Blocks part C only.

**P2. Lifetime counters of tokens not seen from birth.** For a token the indexer adopted mid-life, the durable sum covers only the trades we hold. A coverage flag exists on the card (`history_complete`) and no screen reads it. Show a marker, show nothing different, or hide the counter until history is complete? This does not block any experiment above. **Decided 2026-10-16 (Anand): show a marker.** Keep the number and mark it as counted since a date, the same pattern as Global Fees Paid's `global_fees_since`.

---

## 10. Rules for working on this issue

- Correctness is non-negotiable. Never propose accepting errors, or disabling, sampling or weakening the verification.
- Do not ask Anand to choose an implementation the code, schema, workload or metrics can answer; determine it and show evidence. Only genuine product decisions go to him.
- Production is read-only. ClickHouse: `kubectl --context franktrench-production-admin -n trenchers exec clickhouse-0 -c clickhouse -- clickhouse-client --readonly 1 -q "<SELECT>"`. No data-table read unless bounded, `EXPLAIN ESTIMATE` first, under 2 GB / 20 M rows. Prometheus: port-forward `svc/monitoring-kube-prometheus-prometheus` (namespace `monitoring`), filter `namespace="trenchers"`.
- Code: read only, at the deployed commit, via `git -C /home/anand/TrenchersAI/solana-terminal show/grep <sha>`. Never checkout, pull or modify that repo. Never run cargo locally.
- Discussion mode: no code, PRs or infrastructure changes unless Anand says so for that specific step.
- Keep this file current. Every new measurement goes into `evidence/01-counters/` and this file in the same turn. Commit in `/home/anand/TrenchersAI/architect` without a Co-Authored-By Claude trailer.

## 11. Implementation (started 2026-10-06, Anand: "lets go", build end to end, deploy to staging)

**Branch:** `feat/counters-exact` in TrenchersAI/solana-terminal, cut from `main` at `af9b3b44b` (the commit production runs). Clone: `~/TrenchersAI/st-wt-counters-exact`. Every part is behind its own flag, default OFF, so with all flags off the branch behaves exactly like `main`. Staging deploy: `gh workflow run deploy-staging.yml --ref feat/counters-exact` (MEASURED 2026-10-06: `main` and `dev` carry identical ClickHouse migrations, so the deploy's schema-behind-dev guard passes; staging currently runs `3f155be75`, a `dev` build).

| Part | Flag(s) | Sub-branch | Status |
|---|---|---|---|
| A. Slot-status feed (answers E1) + confirmation gate in the writer | `ST_SLOT_STATUS`, `CH_CONFIRMED_GATE` (+ `_STALL_MS` 10000, `_MAX_HOLD_MS` 30000, `_MAX_ROWS` 200000) | `feat/counters-exact-gate` | **merged** into `feat/counters-exact` (837d0822e), task CI green. **Anand 2026-10-06: no Helius spend on staging**, so `ST_SLOT_STATUS=0` and `CH_CONFIRMED_GATE=0` there; E1 and the gate cannot be measured on staging (see open point below) |
| B. Per-day exact reconciliation + `mint_daily` fingerprint (migration 0141) | `CH_COUNTERS_RECONCILE`, `CH_MINT_DAILY_FP`, `CH_MINT_DAILY_FP_SINCE` | `feat/counters-exact-reconcile` | **merged** (7d9f6ac80); its own task CI green; merged A+B task CI green (run 37452271921: fmt, clippy, tests) |
| C. Exact card (durable sum + committed deltas + identity-keyed overlay; gross volume per P4) | `CARD_COUNTERS_EXACT` | `feat/counters-exact-card` | **merged** (e7b3b6ec1), its task CI green; joined to B (`note_rollup_rewrite` after every cell rewrite, b88b6575d); full-branch task CI green (run 37457775503) |
| Switch-off of the lifetime re-check | existing `CH_SHADOW_VERIFY_POST_WRITE=0` | none | only after B runs clean on staging |

**Part A known limits (from its build report):** the writer's committed-through and the gap healer's watermark lag by the hold time (sub-second normally, up to 30 s); a slot bypassed after the slot ledger sealed it (64 slots) gives a false J1 break, counted in `st_indexer_slot_ledger_late_abandoned_drops_total`; rows in a feed coverage gap are released, not dropped, so phantoms can still leak around disconnects (counted, and still visible to the hourly phantom audit).

**Part B choices and limits (from its build report):** raw side is `LIMIT 1 BY mint, signature, event_index` (the same canonical rule the cell rewrite uses, not FINAL), in 20,000-slot chunks with a 1,024-slot overlap so a whole day never needs ~21 M keys in memory (`LIMIT 1 BY` cannot spill); a twin pair more than 1,024 slots apart would be missed (measured max gap 116). Change detection per day from `system.parts` max block number / data_version; results persisted in the 0094 ledger as `mint='~reconcile'`, `state=2` (no new table). Fingerprint compared only from `CH_MINT_DAILY_FP_SINCE`, which must be the UTC day after deploy. Risk on first enable: more than 65,536 mismatching cells in a day turn into a day sweep and `distrust_all` sends rollup reads to raw until it drains (watch `st_indexer_rollup_distrust_all`). E2 (real cost) still to be measured on staging.

**Part C design and limits (from its build report):** every trade INSERT takes a sequence number before it is sent; a base read records the sequences started before and after it plus the in-flight set, so each committed batch is either in the base, added on top, or (overlap) triggers a re-read: a committed row is counted exactly once. Ambiguous inserts send no rows and re-read their mints after 300 s; old-partition commits re-read their mints. Boot does one bulk read of `mint_daily` in 16 hash buckets. The card mirrors `mint_daily`, including any error it holds, which is why B runs first. The one-shot backfill and the `unpriced_reprice` tool still change `mint_daily` without telling cards (corrected on the next read). A V4 self-check (`st_indexer_card_counters_formula_drift_total`) measures today's card error at every first read.

**Staging deploy 1 (2026-10-06 ~12:00 UTC):** `feat/counters-exact` @ `aac0e92e7`, deploy run 37459696878; rollback = redeploy `dev` (was `3f155be75`). Flags on staging: `CH_COUNTERS_RECONCILE=1`, `CH_MINT_DAILY_FP=1`, `CH_MINT_DAILY_FP_SINCE=2026-10-07`, `CH_SHADOW_VERIFY_POST_WRITE=1` (old check still on), `CARD_COUNTERS_EXACT=0`, `ST_SLOT_STATUS=0`, `CH_CONFIRMED_GATE=0`.

**E2 first result, staging (MEASURED 2026-10-06 12:08-12:17 UTC, `evidence/01-counters/staging-2026-10-06/E2-first-reconcile-days.txt`):** deploy healthy (image `aac0e92e7`, 0 restarts), 0141 applied 12:05:32 (`fp` column present, live MV folds `cityHash64(signature, event_index)`). First three days reconciled, all clean: 09-29 83,801 cells agree / 0 disagree (72 s, 17 chunks), 09-30 91,061 / 0 (25 s), 10-01 93,745 / 0 (38 s). Cost for the three days (14.4 M + 17.1 M + 17.3 M = 48.9 M trade rows): 73 queries, 10.18 GiB read, 101 M rows read, peak memory 198 MiB, longest query 3.8 s. That is ~3.4 GiB per staging day of ~16 M rows, so ~4.5 GiB per production day of ~21 M rows (ESTIMATE by row ratio), against 22.8 TB/day for the lifetime re-check: about 5,000 times less. Rows read are ~2x the day's rows (chunk planning pass + 5 % overlap + rollup side). All 7 days of the window (09-29 to 10-05) finished by 12:35 UTC, all clean, 83,801 to 93,745 cells each, 25 to 72 s each, 0 disagreements. Independent check of 10-05 on staging: 21,806,322 rows = 21,806,322 distinct trade ids = `mint_daily` sum(trades), so staging stored no twins and 0 disagreements is the right answer. **Detection itself has not yet been exercised on real data** (only by unit tests): a positive control (a deliberately wrong cell on a non-shared ClickHouse) is still to do.

**Positive control planted (2026-10-06 13:43:59 UTC, Anand approved):** one staging cell made wrong by +1 trade / +1 buy (`22AdBkUCqFU2rCz37dNm5sjz54asHUYwDyAuH86Mpump`, day 2026-10-06: rollup 52/22 vs raw 51/21; `evidence/01-counters/staging-2026-10-06/B3-positive-control-plant.txt`). Expected to be caught, repaired and re-verified when 10-06 is sealed (~2026-10-07 02:00 UTC).

**Staging deploy 2 CANCELLED (2026-10-06 ~13:50 UTC) before it applied anything:** Anand reversed the Helius approval ("we can't connect staging with the helius"). Staging never opened a slot feed (live pod verified `ST_SLOT_STATUS=0`, `CH_CONFIRMED_GATE=0`). Manifest reverted and the policy exception removed (`6b4c45c3b`). **Staging deploy 3** (run 37473935056, `6b4c45c3b`): B on, fingerprint from 10-07, `CARD_COUNTERS_EXACT=1`, A off, old lifetime check still on.

**Deploy 3 result (MEASURED 2026-10-06 ~14:05 UTC, `evidence/01-counters/staging-2026-10-06/C-card-drift-first-boot.txt`):** image `6b4c45c3b`, slot feed and gate OFF, exact card ON. Boot bulk read of `mint_daily`: first attempt failed on all 16 buckets (`query_error`, cause not logged), retry 2 min later served 488,817 cards in 50.5 s; 51,147 cards have no rollup row and take their own read (5,591 `zero_unproven`). **First measurement of today's card error (V4, cards whose old value differs from the exact one, of ~489k):** tx_count under-counted on 106,674 cards and over-counted on 2,704; buys under 64,372 / over 1,757; sells under 76,301 / over 1,872; volume under 78,470 / over 2,814; fees under 72,093 / over 16,447. So on staging about one card in five showed too few trades. 802 live fills in the overlay, 44,153 committed rows applied, 1 ambiguous cut re-read.

**DEFECT found in part C on staging (MEASURED, `evidence/01-counters/staging-2026-10-06/C-read-storm.txt`):** after the exact card was switched on, 509,506 point reads of `mint_daily` (2.41 TiB) in 2.5 h over ~51,000 distinct mints, ~100,000 rows each, in ~1 h bursts separated by the 30-minute fallback pause. Two retry loops: mints with no rollup row whose zero cannot be proven (`zero_unproven`, 403,682 retries) and mints whose rollup gate is closed (`gate_closed`, 288,884 retries). Also the first boot bulk read failed on all 16 buckets with an unlogged error. On production this would cost about as much as the check it replaces, so **C must not go to production until fixed**. Fix on `feat/counters-exact-cardfix` (Anand: "fix it end to end"), first round task-CI green at `9d72cd3ae`: cards that cannot be made exact are parked on today's counters and woken only by an event that can change the answer (committed row, rollup rewrite, gate/verdict change, 6 h jittered backoff via a cheap presence probe); all gates checked in memory before any query; per-card error backoff plus a global error circuit; a global read budget (`CARD_COUNTERS_READS_PER_SEC` 20, burst 200); boot bulk decides absent mints in the same pass and logs failed buckets. Expected ~25,000 point reads/day (~125 GB/day, ESTIMATE) against ~6 M/day measured. New query shapes `card_base`, `card_base_bulk`, `card_base_probe`. **Second round requested:** a correctness hole the agent found (pre-existing, unmasked by C): a non-zero base for a mint whose lifetime includes a day `mint_daily` does not cover can be understated; such cards must be parked (`uncovered_history`) and keep today's raise-only counters, and the drift metric must skip parked cards.

The useful part of the same run: 351 duplicate live fills suppressed in 4.4 h (~1,900/day on staging) that the old card would have counted twice.

**Staging deploy 4 (2026-10-06 ~20:03 UTC, `5bdc56da0`, the card fix):** healthy, Helius flags off. No read storm: in the first 20 min the card issued no point-read flood; 201 cards parked on `gate_closed` instead of looping, 52 reads deferred by the budget. The boot bulk read now names its earlier failure: `error=Closed`, the rollup gate was shut. **Why it is shut: the planted positive control.** The existing fold-confirm screen compares each day's rollup total with stored rows and found 2026-10-06 inflated by exactly one (rollup 18,063,978 vs 18,063,977 rows), so it shut the whole rollup gate (`cause="inflated_days" days=1`). That is a second, independent detector catching the planted error within minutes, but it also means every exact card stays on today's counters (pending) until the cell is repaired, expected when the daily reconciliation runs on 10-06 (~02:00 UTC 10-07). No raw-scan storm followed (the top staging read shapes in the next 30 min were unrelated).

**Pre-existing cost seen on staging (not caused by this work):** `rollup_repair` reads ~2 to 3.5 GiB per (mint, day) verify on today's slot-ordered `pulse.trades` (17 to 20 M rows each), steadily 20 to 170 GiB/hour since at least 2026-10-05 14:00 UTC (~1.7 TB/day on staging). This is the "per-cell check is unaffordable on today's layout" finding in section 5.1, live. Every mismatch the reconciliation finds is repaired through this path, so a day with many mismatches would cost ~3 GiB x 3 runs per cell; the reconciliation already computes the raw values, so passing them to the rewrite instead of re-deriving is a follow-up.

**B3 positive control PASSED (MEASURED 2026-10-07 02:04 UTC, `evidence/.../B3-positive-control-plant.txt`):** the reconciliation of 2026-10-06 found 108,872 cells agreeing and exactly 1 disagreeing, the planted cell, on exactly the planted fields (trades 52 vs 51, buys 22 vs 21), handed it to repair as evidence, and the repair rewrote it in 989 ms (cell now 51/21/30 = raw). The gate reopened. Two independent detectors caught the planted error: the existing day-level fold screen within minutes, and the new per-cell reconciliation at its scheduled run.

**Second card storm (MEASURED 2026-10-07 04:50 UTC onward):** on staging 522,212 cards are parked `uncovered_history` (staging's rollup has uncovered days, as predicted) and 53,347 `zero_unproven`; only 27,916 are exact. At the 6 h park expiry each uncovered card issued a point read that again answered uncovered_history: ~12,000 reads / ~55 GiB per 10 min (at the 20/s budget), 150,614 queued, ~2.4 TiB per 6 h cycle. Fix requested (`feat/counters-exact-cardfix2`): in-memory park conditions (uncovered_history, gate_closed, distrusted) re-check in memory on expiry and never query while still blocked; a gate reopen is served by bulk reads. Production push waits for this fix.

**Production decisions (Anand 2026-10-07):** all flags on in production for a real test, path `dev` first then `main`, and the confirmation gate only together with the dropped-block audit (built: `feat/counters-exact-prodsafety`, merged into `feat/counters-exact` at `81e57e41c`; wrong drops are re-checked with `getBlocks` and re-ingested through the J7 targeted path, with a proven-canonical override so the gate does not drop them again; fingerprint start day is now automatic).

**PR into dev opened 2026-10-07: TrenchersAI/solana-terminal#3216** (`feat/counters-exact` → `dev`, all flags default off). Marked do-not-merge until the cardfix2 read-storm fix lands. Production switches in `k8s/frankfurt/apps/st-indexerd.yaml` (CH_COUNTERS_RECONCILE, CH_MINT_DAILY_FP, CARD_COUNTERS_EXACT, ST_SLOT_STATUS, CH_CONFIRMED_GATE = 1, CH_SHADOW_VERIFY_POST_WRITE stays 1) were refused twice by the permission classifier, then added with Anand's explicit permission (commit `ce292ca55`, on PR #3216).

**Staging order (revised 2026-10-06):** Anand: one staging deploy once C is ready (no A+B-only deploy). Then B on (fingerprint from the day after deploy) → several clean days → `CH_SHADOW_VERIFY_POST_WRITE=0` → C on. A stays off on staging (no Helius spend). **Open: where E1 (does LaserStream confirm every slot) and the gate get measured**, since staging may not open a Helius connection; options are a later explicit approval, or prod's existing stream A carrying the slot frames to the tee (a prod change). Until then the gate stays off everywhere and B's daily check carries correctness.

**Facts learned from the code while planning (MEASURED at `af9b3b44b`):**
- The staging indexer ingests prod's tee (`ST_INGEST_SOURCE=tee`) but holds its own `HELIUS_API_KEY`, so the slot feed is a separate slots-only subscription, independent of the ingest source.
- The Helius SDK does pass a caller's own `slots` filter through, but with replay on it moves its reconnect cursor on every slot update (`helius-laserstream-0.4.1/src/client.rs:195-199`); the slot feed therefore runs with replay off.
- Every write lane goes through one writer queue (`persistence/clickhouse.rs:18185`), so one hold point covers all lanes. Held rows must be reconciled with the persist frontier and the slot ledger (J1), and released, not lost, at shutdown.
- The fold-confirm loop (`mint_daily.rs:2277`) already reads one day of `pulse.trades FINAL` per run (18 M rows in 3.7 s / 71 MiB): the reconciliation reuses its schedule and guards.
- `rollup_repair` rewrites a cell by re-deriving it from raw (`rollup_repair.rs:1845`); mismatching cells are fed to it as evidence cells, which are never dropped.
- `CH_SHADOW_VERIFY_POST_WRITE=0` removes the forced lifetime re-check, but a 1 % sampled lifetime check still runs (`ch_bounds.rs:945-980`).
- **Card (part C) findings:** no dedup on the card at all (`bin/st-indexerd.rs:6338-6339`). Plausible double-apply causes: SDK silent reconnect replay re-delivering frames, Processed-commitment fork re-inclusion, `chain_catchup` racing live, slot-granular restart replay edge. The commit door max-merges the counters (`registry/mod.rs:16912`, `17097`), which would resurrect a corrected lower value, so it must change with C.
- **Card volume and fee definitions (MEASURED from code at `af9b3b44b`, read-only survey 2026-10-06):**
  - tx/buy/sell counts: true per-fill counts, wash legs included, on both the live path (`registry/mod.rs:22061-22066`, `35029-35036`) and in `mint_daily` (`count()`, `countIf(side)`). `mint_daily` gives them exactly; the card adds 1 for the create (`trade_backfill.rs:4823-4827`).
  - `total_fees_sol`: live PumpSwap adds the wash-scaled fee, and the trade row stores the same scaled split (`bin/st-indexerd.rs:3023-3062`, `parsers/pump_swap.rs:760-786`), so `mint_daily` matches it except (a) the MV clamp rewrites a fee leg above 10 % of notional (55 % for DAMM v2) to 30 bps where the live path does not, and (b) gap-heal PumpSwap rows store the full unscaled fee (`gap_heal.rs:2017-2028`). (b) is a durable-store correctness defect in its own right.
  - **`total_volume_sol` is inconsistent today, by documented design:** live PumpSwap adds wash-netted volume (`registry/mod.rs:22082`), every counter rebuild overwrites it with gross `sum(sol_amount_lamports)` (`registry/mod.rs:15802`, doc `docs/architecture/st-indexerd.md` ~12240, test at `registry/mod.rs:37011`). No durable store holds net volume, and it cannot be recomputed exactly from `pulse.trades` (no matched-notional column; pre-0089 rows have no pool; dust and secondary-pool legs never become rows). Gross is exactly available from `mint_daily`.
  - The wash-detection tally `CountedTally` (`registry/mod.rs:3162-3176`) is off the wire and must never be rebuilt from `mint_daily` (pinned by tests).
  - **Consequence: one genuine product decision (P4) blocks part C only.** Exactness requires one definition for the displayed volume. Gross: exact and cheap now (`mint_daily` + switch the live PumpSwap increment to gross). Net: needs a new counted-notional column on `pulse.trades` and in `mint_daily`, exact only from the day it is written; older history stays gross or is marked tracked. A and B do not depend on it.

### Production (from 2026-10-08)

**Shipped:** #3216 was superseded by **#3235** (issue 1 + issue 3 combined) → `dev` 2026-10-07 17:01 UTC, fixes **#3239**, promotion **#3237** → `main` 2026-10-08 10:00 UTC, `deploy-frankfurt` run 37760570329 → image `d40111e62`. All five switches = 1; `CH_SHADOW_VERIFY_POST_WRITE=1` (old check still on).

**First 30 to 35 min (MEASURED, prod metrics :8092 and query_log):** slot feed connected, confirmed/finalized advancing; gate healthy, 355,718 live trade rows released after confirmation, 68 held, no wrong drop; reconciliation of 7 days in 235 s, 28.9 GB read (~4.1 GB/day), 664,343 cells agree, **1,228 disagree** (~175/day; fields trades 1228, vol 1228, fees 1202, buys 785, sells 619); card boot 16 bulk statements, no storm.

**Prod defect 1, repair loop:** `rollup_repair` 1,205 queries / 570 GiB in 35 min (~23 TB/day pace): each reconcile evidence cell is verified from raw (~470 MB) and then refused by the hourly budget (60), and verified again on every retry; 55 repaired, 144 refused, 1,358 pending, 1,288 mints distrusted (their reads fall back to raw). **Mitigation (Anand, 2026-10-08 ~11:05 UTC):** `kubectl set env deploy/st-indexerd CH_MINT_DAILY_REPAIR_PER_HOUR=2000` on prod (was 60). **This is cluster drift from the manifest until the fix PR sets it.** Code fix in progress: `fix/counters-repair-budget-before-verify` (budget before any raw read, reconcile cells skip the pre-verify, separate evidence budget, read metrics).

**Prod defect 2, exact card parked:** 932 ready, 393,796 parked `uncovered_history`, 50,991 `zero_unproven`. Root cause (MEASURED in code at `main`): the day-coverage floor uses `metadata_modification_time` of `pulse.mint_daily_mv` (`mint_daily.rs` `mv_metadata_day_sql`, `zero_floor_day`), and migration 0141's `MODIFY QUERY` moved it to the deploy day (prod 2026-10-08, staging 2026-10-06), so nearly every mint looks born before the floor. Nothing wrong is shown (cards stay on today's counters), but part C has almost no effect until fixed. Code fix in progress: `fix/counters-mv-coverage-floor` (persist the MV coverage start, move it only on a cutover change, one-time seed env).

**Stopgap result (MEASURED 2026-10-08 11:25 UTC, 18 min after):** 125 cells repaired, 0 refused; pending evidence 1,483 (re-hydrated after restart plus new mismatches); `rollup_repair` ~60 to 140 GiB per 5 min (~1 to 1.6 TB/h) because every repair now runs with its pre-verify. ESTIMATE: backlog empties in ~3.5 h for ~3.5 to 5 TB in total, then stops (my earlier "~1.5 TB in ~1 h" was too low).

**Fixes in PR st#3245 (`fix/counters-prod-followups` → `dev`)**, task CI green (run 37769869735): budget before verify + reconcile cells skip the pre-verify + evidence budget 600/h (`fa0e647ba`); persisted MV coverage start + seed (`b2c81c669`); prod manifest `CH_MINT_DAILY_REPAIR_EVIDENCE_PER_HOUR=600`, `CH_MINT_DAILY_MV_SINCE=20260813` (`c1a310971`). Seed proof (MEASURED, read-only): prod `pulse.mint_daily_backfill_ledger` has every day 20260801..20260813 with no gap; cutover 20260807; so floor = 0.

**st#3245 merged into `dev` 2026-10-08 11:58 UTC** (merge `5aa108b3c`, head `33bb57272`, merged by Anand by accident before the last Greptile pass; content is correct). Greptile 4/5 at merge: P1 (old seed could apply to a re-created view) and P0 (st-common doc) were fixed in `33bb57272`; the only remaining finding was the PR description's old seed format, corrected after merge. Task CI on `33bb57272` green (run 37772671945). Prod seed is now view-bound: `CH_MINT_DAILY_MV_SINCE=20260813:137c0b37-f606-4a61-a6ad-5ea42071e769`. Next: `dev` → `main` promotion (Anand), `deploy-frankfurt`, then checks I1-M28 / I1-M29; the kubectl-diff check stays red until then because of the stopgap drift.

**Promotion review (st#3249, dev → main, 2026-10-08):** Greptile raised two P1 findings in #3245 code, both valid: (1) the coverage seed never ran when the schema fingerprint matched (Verify-accepted boot skips both `note_boot` calls), so prod cards would have stayed parked; (2) the new evidence repair budget (default 600) bypassed `CH_MINT_DAILY_REPAIR_PER_HOUR=0` (verify-only). Finding (1) was fixed in `dev` by another session's st#3254 (forces the Execute pass when a record or seed write is due). st#3255 was rebuilt on current `dev` to carry only finding (2) (`d3e2e5a34`, task CI run 37828091472 green; this also removed its merge conflict and its Greptile P2, which was on the dropped seed test) and **merged into `dev` 2026-10-08 18:56 UTC** (`fcd1724fb`). Promotion #3249 (head `fcd1724fb`) now contains both fixes. #3249's other two findings (GLOBAL_FEES_EXACT frontend merge; wallet-tracker limit and promotion description) are not issue 1 and were left alone.

**Production deploy 2 (2026-10-08 20:47 UTC, image `a5d85a8b6`, #3249 promoted 19:55):** contains #3245, #3254, #3255; env matches the manifest (repair 60/600, seed `20260813:137c0b37-…`); stopgap drift gone. MEASURED 2026-10-09 ~07:55 UTC: **exact card 400,425 ready** (was 932; `uncovered_history` 0, so the seed works), 49,363 parked `zero_unproven` (prod `CH_ZERO_AUTHORITATIVE=0`), ~1 k point reads/h; first-load drift tx_count under on 21,830 cards, over on 1,532; gate healthy, 8.85 M live trade rows released, 39 dropped as abandoned, dropped-block audit 10/10 `confirmed_abandoned`, 0 wrong drops; reconciliation 610,352 agree / 410 disagree; `coverage_lookup` 934 GB in 11 h (~2 TB/day, was 7 to 17); `counters_rebuild` 3.2 TB in 11 h (~7 TB/day, was ~23).

**Prod defect 3, repairs do not converge:** `rollup_repair` 17.73 TiB in 11 h (~2.2 GB per query, 1 to 2.5 TiB/h, steady): reconcile repairs 23 repaired vs **76 still_disagree**, recovered cells re-pre-verified after restart (3,992 pre-verify raw reads). **Mitigation (Anand, 2026-10-09 ~08:10 UTC):** `kubectl set env CH_MINT_DAILY_REPAIR_EVIDENCE_PER_HOUR=5` (manifest 600: drift until the fix PR). Cells stay distrusted (reads on the raw path), nothing dropped. Result (MEASURED 08:08 to 08:30 UTC): reads fell only to ~140 to 270 GiB per 10 min (from ~300); 242 refusals cost 0 reads, but 174 pre-verify raw reads still ran, because the #3245 budget is REFUNDED when a verification does not end in a rewrite, so verifications are effectively unbounded (the budget caps rewrites, not reads). Fix in progress: `fix/counters-repair-converge` (root cause of still_disagree, no re-pre-verify after restart, one raw read per repair, a never-refunded read budget).

**Repair non-convergence: root cause and fix (2026-10-09), PR st#3287 into `dev`.** Root cause (read-only prod evidence on cell `39ahtL8y…` / 20261008): the rewrite was correct (rollup = canonical raw exactly), but `verify_fenced` used the GLOBAL insert fence, so with a `pulse.trades` insert every ~4 s every post-verify was `Inconclusive`. After 4 tries a new rewrite run started, 3 runs per cell, ~24 raw reads (~60 GB), ending `still_disagree`. Also: the reconciliation summed chunk partials with saturating adds while ClickHouse wraps (false mismatches, e.g. 20260825 vol 2^64-1), and the budget refund left verifications unbounded. Fix (`addfc98cd` + manifest `df105888b`): keyed `(mint, day)` fence; one raw read per rewrite run (compute the canonical cell once, insert the values, verify by a KB-sized read-back); `deferred` instead of loop; reconcile cells skip the pre-verify, also after a restart; every raw read charged, capped at 4× budget per hour; wrapping reconcile sums; prod evidence budget 60/h in the manifest (replaces the kubectl 5). Expected ~2.2 GB per reconcile cell, ~0.4 TB/day steady (ESTIMATE). Open for issue 2: gfee deltas inserted into `mint_daily` around a rewrite could double fee legs.

**st#3287 ready (2026-10-10 06:15 UTC):** merged `dev` into the branch to resolve the conflict with TRE-6026 (side fills excluded: the `ohlc_side_pool = 0` filter carried into `canonical_cell_sql` and both verify reads; read-back reads `mint_daily`, whose views already exclude them) and updated `docs/architecture/st-common.md` (Greptile P0). Head `cc08e5d32`, task CI green (run 38030050119), Greptile re-review "0 comments" and the `greptile 5/5` gate passes; merges cleanly into current `dev`. The kubectl-diff check fails by design until deploy (cluster drift: evidence budget 5 vs repo 60). Global-fees double count around a rewrite: still possible for a few seconds, self-correcting (the fold's re-read sends the cell to repair); a full fix (fold takes the cell's keyed fence) belongs to issue 2.

**Production deploy 3 (2026-10-10 07:04 UTC, image `3a723ceea`, #3287 via promotion #3308):** env matches the manifest (evidence budget 60, routine 60): the kubectl drift (5) is gone. First 11 min (MEASURED): 35 repairs, **all converged on the first run** (`converged_total{runs="1"}` 35), `still_disagree` 0; raw reads: rewrite 36, pre-verify 9 (≈ 1 raw read per repair); pending evidence 237 (draining at 60/h, ~4 h, ~0.5 TB once, ESTIMATE); cards ready 395,491; gate healthy, slot feed connected.

**Old check switch-off (I1-T01), owner asked 2026-10-10 for "earliest 10-11 after 3 days of agreement".** Not yet agreeing (MEASURED, 24 h to 06:47 UTC): old check 5,061 agree / 117 disagree / 248 error; daily check 1,754,655 / 493 cells. 19 mints the old check flagged in ~2.5 h have no daily-check ledger row; one traced (`8TiMkgv…`, 10-10: rollup 35,228 vs 35,184 canonical after excluding 63 side fills) points to TRE-6026's side-fill rule change deployed ~04:10 UTC (transition, INFERRED). Structural gap: the old check verifies a touched mint's whole lifetime; the daily check covers the last 7 days plus re-touched days, so cells on untouched old days are never re-verified. Proposed prerequisite: a one-time full-history reconciliation sweep (2026-08-07 onward, ~64 days × ~4 GB ≈ 0.25 TB once; lookback clamp 25 needs a small change), then 3 days of I1-M30 agreement, then `CH_SHADOW_VERIFY_POST_WRITE=0` via the manifest (~10-13/14).

**History sweep + day-batched repair, PR st#3319 into `dev` (2026-10-10):** `CH_COUNTERS_RECONCILE_SWEEP_FROM` (prod manifest `20240820`, first day the rollup owns: backfill ledger 20240820..20260813, MEASURED) visits every historical day once, oldest first, paced after normal work, persisted; prod TTL is a MOVE to cold so all days are readable (cold read ~70 GB once); DELETE-TTL days skipped. Day-batched repair: one raw pass per day computes all due cells (`canonical_cells_sql`, same rule and side-fill filter), per-cell snapshot/DELETE/values INSERT/read-back, Deferred on straddle. Expected one-time cost ~0.5 TB (vs ~24 TB per-cell). Mass-mismatch valve: a sweep day with > 5,000 bad cells is recorded and alerted, not flooded into the ledger; **the old check stays on while any such day is unresolved**. Task CI: one failing test `quote_canonical::…should_never_evict…` also fails on plain `dev` (dev regression, not this PR).

**Production deploy 4 (2026-10-10 10:48 UTC, image `637e92744`, #3319 via promotion #3317):** history sweep running (`CH_COUNTERS_RECONCILE_SWEEP_FROM=20240820`): after 1 h 12 sweep days clean, 484 remaining; day batches 7 ran / 22 cells repaired with 1 raw read each; repairs all converge on run 1; cards ready 405,938. Last hour: `counters_rebuild` 278 GB (~6.7 TB/day, old check still on), `rollup_repair` 116 GB, reconcile + sweep 4.4 GB. Sweep pace one day per 270 s tick = ~36 h, so **PR st#3329** (`fix/counters-sweep-done-and-pace`): the missed Greptile fix (`done` counts both lanes, new `blocked_mass` state) + `CH_COUNTERS_RECONCILE_SWEEP_DAYS_PER_TICK` (prod manifest 10, ~6 to 8 h, ESTIMATE).

**Old-check agreement, first look (2026-10-10, MEASURED via Loki):** 95 distinct mints flagged by the old check between 10-09 11:38 and 10-10 12:20 (90 with rollup > raw, median gap 2); only 5 of them have daily-check ledger rows. Their histories span many old days not yet swept (e.g. `73WHRAL…` from 2026-04, `3JUj6Z…` from 2026-08-28), so the gap is expected until the sweep is `done`. **Agreement test (owner wants it today):** after the sweep is `done`, the old check's disagreement count must fall to ~0 (except today's open day, reconciled tonight); then `CH_SHADOW_VERIFY_POST_WRITE=0`.

**2026-10-12 (MEASURED 06:12 UTC, image `241ec2a2a`):** repairs drained (pending evidence 2, distrusted mints 2; `rollup_repair` 0.56 TB on 10-11 vs 33.9 TB on 10-09). Sweep: every owned day reconciled except 2026-07-06 (`reconcile:mass`), state `blocked_mass`. **Correction:** the old check is still ~19 to 21 TB/day in `ops.ch_query_shapes_hourly` (19.17 / 19.49 / 21.05 TB on 10-09/10/11); the earlier "~6.7 TB/day" came from scaling one hour of `system.query_log` and was wrong. Total SELECT 58.5 TB on 10-11. Old-check disagreements 34 in 24 h (was ~117); two flagged mints checked and found exact now (`7JAUD…` side fills, `HooDY…` 1,357 = 1,357 on all 8 days); the rest is the old check's bounded-read noise or cells repaired after being flagged. 2026-07-06 mismatches only on `fees_lamports` (26,622 of 46,945 cells; trades/buys/sells/vol agree), so it does not affect what the old check verifies. **PRs:** st#3404 (repair a mass day in chunks of 1,000, ~6.5 to 7 h) and **st#3405** (`CH_SHADOW_VERIFY_POST_WRITE=0`, I1-T01, owner decision to finish today).

**I1-T01 DONE: old lifetime check OFF in production (2026-10-12 ~07:12 UTC).** #3405 merged into `dev` 06:54 UTC, promoted, `deploy-frankfurt` run 38215547124 (image `a398274d4`; st-indexerd rolled and runs `CH_SHADOW_VERIFY_POST_WRITE=0`). MEASURED `system.query_log`, shape `counters_rebuild` per 10 min: 40 to 48 GiB before the deploy (06:50 to 07:10), then 6.48 MiB, 61 MiB, 7.7 MiB (07:30 to 07:50), effectively zero apart from the 1 % sampled safety net. The deploy run is marked failed: the workflow's rollout wait for `st-ws-server` timed out (it is now 2/2 on `a398274d4`), so later pin checks did not run (`alt-fleetd`, `st-mcpd` still on `241ec2a2a`). Total-read saving to be confirmed over 24 h (I1-M31). #3404 (mass day 2026-07-06, fees-only) still open.

**End-to-end check 2026-10-16 ~11:00 UTC (MEASURED, prod image `68b8d6966`, pod up 14 h):** all switches on (old check `CH_SHADOW_VERIFY_POST_WRITE=0`); sweep state **`done`** (2026-07-06 repaired by the mass lane); reconciliation this pod run: 28 days (22 clean, 6 mismatch passes on 10-15 while late rows arrived), 2,454,525 cells agree / 14 disagree, fingerprint compared on 16 days (`fp="tracked"`); repairs 13 repaired, 3 still_disagree, 5 deferred, 3 budget-refused, ledger pending 0, distrusted 0; exact cards 419,677 ready / 4 parked (`zero_unproven`), 321 duplicate live fills suppressed in 14 h; gate healthy, 10.55 M live trade rows released, 446 dropped as abandoned, 23 drops audited `confirmed_abandoned`, 0 wrong drops; slot feed connected; 1 % sampled old check 148 agree / 2 disagree / 3 error.

**Cost, TB/day (`ops.ch_query_shapes_hourly`):**

| Shape | 10-05 (before) | 10-15 (after) |
|---|---:|---:|
| `counters_rebuild` (old lifetime check) | 23.57 | 0.91 |
| `counters_bound_shadow` | 0.25 | 0.01 |
| `mint_daily_counters` (old rollup reads) | 1.57 | 0.07 |
| `counters_reconcile` (new daily check) | 0 | 0.18 |
| `rollup_repair` | 0 | 0.00 |
| `card_base*` (exact card) | 0 | 0.02 |
| **Issue 1 total** | **25.39** | **~1.19** |

Total SELECT across all work: 78.2 TB (10-05) → 37.1 TB (10-15); the rest of that drop is other issues (e.g. `coverage_lookup` 17.8 → 0.2, issue 4 plus the #3245 coverage seed).

Open: remove `CH_COUNTERS_RECONCILE_SWEEP_FROM` / `_SWEEP_DAYS_PER_TICK` from the prod manifest (sweep done); 10-15 was re-reconciled 6 times in 30 min with 1 to 4 changing cells (late rows landing after the 2 h seal; settled since 05:39); I1-T-CLEAN later.

### 11.x I1-T-CLEAN cleanup PR (2026-10-16)

| Item | State |
|---|---|
| PR | st#3548 into dev, branch `chore/counters-exact-cleanup` @ `eee4b4e8b` (re-merged with dev after #3546 fixed dev's compile break; conflict with #3540 in `exact_counters.rs` resolved by dropping its `enabled()` guard) (merged with dev after #3534; one conflict in the staging manifest, comments only) |
| Removed flags | `CH_COUNTERS_RECONCILE`, `CH_MINT_DAILY_FP`, `CARD_COUNTERS_EXACT`, `CH_SHADOW_VERIFY_POST_WRITE`, sweep settings (st#3536) |
| Kept | `ST_SLOT_STATUS` (staging never Helius), gate switches (issue 3), budgets and tuning knobs, 1 % sampled shadow, `ch_bounds` stamps |
| CI fix | run 38902164862 failed 2 tests in `board_publisher.rs` (MEASURED): they assumed the exact store off. The 4 exact gfee fields are now base `BOARD_CARD_FIELDS`; `BOARD_GFEE_FIELDS`, `board_fields_for`, `gfee_card::active` deleted. No board change in prod (store was on there) |
| Greptile round 1 (0/5, 4 findings) | fixed in `0563fd8b0`: (1) P1 read-only indexer: the store's on/off and all its guards restored from dev, `enabled()` = process writes ClickHouse (`CLICKHOUSE_URL` set, `CH_READ_ONLY` unset) instead of the flag; prod/staging st-indexerd unchanged, testing read-only indexer stays off; (2) P0 scope: normal days never become new mass days, `MASS_CHUNK=0` hands all cells over (dev behaviour); invalid `CH_MINT_DAILY_FP_SINCE` compares nothing (fail closed); (3) P2 observability doc row; (4) P1 description: staging moves from forced post-write to sampled check |
| Greptile round 2 (3/5, 2 findings) | fixed in `e1fc40ea3`: chunk-repair e2e test starts from a recorded mass day; `ExactStore::forget` always clears (store-off mode keeps dust replay identities) |
| Merged | st#3548 merged to dev 2026-10-16 (`4d7f4e161`, head `447c40e94`, re-merged with dev after #3547). Tests job PASSED on that head (run 38922907642, MEASURED); lint FAILED on rustfmt (one long `assert!` in `should_run_only_where_the_process_writes_clickhouse`) -> follow-up st#3558 |
| Deployed | promoted in st#3555 (main `ebd949373`, contains `4d7f4e161`); deploy-frankfurt success 16:07 UTC; pod `st-indexerd-75b8466cd8-pgw4q` on image `ebd949373` since ~16:27 |
| Prod check 2026-10-16 ~16:40 UTC (MEASURED) | pod env: none of the removed flags present; `ST_SLOT_STATUS=1`, `MASS_CHUNK=1000`, `CLICKHOUSE_URL` set, no `CH_READ_ONLY` (store on). Logs: gate ON, fp automatic, "exact card counters running". Boot bulk read first deferred ("rollup_repair distrusts every mint", ledger hydrating), then served: cards 437,095 ready / 14 parked / 0 pending, gfee 437,095 ready / 14 unknown, lost batches 0, overlay refused 0. Reconcile since boot: 1 day clean, 86,405 cells agree / 0 disagree, mass cells 0. Repair pending 2 evidence / 0 routine. Gate wrong drops 0, slot feed connected |
| ROLLBACK FOUND 2026-10-17 (MEASURED) | prod st-indexerd went back to `68b8d6966` (pre-#3548) at 2026-10-16 20:54Z, RS `6b446bfdb8`, then pod `5597b44488` 21:04Z. Not a deploy-frankfurt run (last one 16:07Z `ebd949373`): the old pod spec came back WITH its env, so `CARD_COUNTERS_EXACT=1`, `CH_COUNTERS_RECONCILE=1`, `CH_MINT_DAILY_FP=1`, `CH_SHADOW_VERIFY_POST_WRITE=0` and the issue-3 gate flags are set again; issue-1 behaviour is intact, on the old code. Before it: `ebd949373` pod `55b5dd9cdd` (18:51Z) hit `TOO_MANY_SIMULTANEOUS_QUERIES` (56/56) and ATH read timeouts, lost leadership 19:00Z and exited with trades_dropped=5224, flush_errors=763. Cause and who rolled back: UNKNOWN (no note in architect/ or memory). Cluster env now differs from the main manifest. Must be explained before #3563 is promoted |
| Redeploy + trip RCA 2026-10-17 (MEASURED) | Anand redeployed `f16360f82` (deploy 08:50Z, pod 09:02Z): #3558/#3560/#3562/#3564 live, no TOO_MANY_SIMULTANEOUS_QUERIES, day 10-16 reconciled clean, repair pending 0, 428,811 cards ready. Exact-zero latch ACTIVE: trip ver 1792202486708 (02:01Z, reconcile_undercount 20261016, 23 mints) parks 54,629 cards `zero_unproven`. Cause: 6 `pulse.trades` inserts (17:57Z x3, 20:00Z x3, ~12k rows, image ebd949373) ran no materialized view while the ClickHouse user hit its 11.18 GiB memory limit (code 241 in `system.query_views_log`; 241 errors 16:00Z-20:54Z only, gone after the rollback). Issue-1 query shapes stayed small (counters_reconcile max 0.2 GB in the window). Same inserts also missed candles_*, trader_pnl_daily, mint_price_summary (NOT repaired by issue 1; other owners). Ack approved by Anand 10-17: PR st#3588 (`CH_ZERO_EXACT_TRIP_ACK=1792202486708`, frankfurt manifest only). Old flag env vars remain on the live Deployment (rollback drift; unread by the new code) |
| REGRESSION 2026-10-24 (MEASURED) | #3826 live 10-23 08:01Z (`515ee6e1d`). Since then the reconciliation wrote NO records (last 10-23 08:09Z): every high-tracked pass fails at the first chunk with `Unknown identifier 'ingest_time'`, because `ingest_time` is MATERIALIZED and the high-tracked source is `(SELECT *, {priced} FROM pulse.trades ...)`. Repair and the non-high form read the table directly (unaffected). Fee probe still 4. Fix PR st#3909 (`SELECT *, ingest_time, ...`, test `should_name_ingest_time_in_every_chunk_source`), validated read-only on prod. Needs merge + deploy ASAP; then the backlog since 10-23 and the 4 days run |
| Status 2026-10-22 (MEASURED) | #3691 live since 10-20 15:16Z. 11 of the 15 stale-fee days reconciled clean; 07-16/17/27/28 re-flag `mismatch` every pass with identical numbers (repair reports `repaired` but rewrites the same value), so the fee tier stays closed (probe 4) and `counters_rebuild` still runs (~0.2-0.5 TB per 6 h). Cause: same-slot duplicate copies (re-ingest 08-01/08-05, different amounts, cold parts not merged) make `LIMIT 1 BY`/`argMin(.., slot)` pick arbitrarily, so pass and repair disagree. Fix PR st#3826: shared `COPY_ORDER_SQL`/`COPY_KEY_SQL` (lowest slot, then newest `ingest_time`); prod read-only check: both forms give 1,443,255,185,194 every run |
| Fix PR st#3691 (2026-10-20) | Root cause of the fee leg (MEASURED): 15 backfill-ledger days 07-16..07-30 ledgered 08-11..13 (before the fee epoch 08-13 08:33Z) keep `stale_fee_model_days_sql` > 0 forever; their last reconcile records are `mismatch` (10-10 sweep), never re-checked after repair. PR: (1) rebuild reads nothing for counters when `ExactStore::rebuild_redundant` (ready + fees owned, or pending while the fee tier is trusted; parked keeps old path); (2) fees_owned follows the current fee tier; (3) fee gate treats a pre-epoch day reconciled `clean` after the epoch as current (prod probe validated: 15 now, 414 qualify); (4) reconcile re-checks a drained `mismatch` day after 12 h. Expected: 15 days re-checked, gate opens, `counters_rebuild` ~0 (parked only) |
| **REOPENED 2026-10-20: `counters_rebuild` still runs** (MEASURED) | Last 24 h: 715 calls, 2.7 TB, avg 3.7 GB, 166 killed (code 159 timeout). Steady ~10-30 calls/h (~1-1.5 TB/day) plus restart bursts (after the 09:28Z restart: 244 + 103 calls, ~1.4 TB in 2 h, a third killed). One caller left: `trade_backfill::raw_rebuild_counters` (lifetime re-derivation) from `rebuild_counters_inner`. Sources (24 h, prom): ~370 the 1% sampled `rollup_vs_raw` check (330 agree, 40 error), ~350 raw fallback when the rollup answers `unavailable` (`gate_closed` 40,228 answers, mostly while a new pod boots; `zero_unanchored` 1,712). I1-T-CLEAN listed deleting this re-derivation; #3548 did NOT (only forced post-write + bound shadow). For an exact-owned card the result is not applied to the counters (`exact_owned` skip), so the counter part is waste; but for cards whose exact base read did NOT trust the fee leg (`card_counters_fee_leg_untrusted_total` ~378k) it is still the only path that lowers an inflated `total_fees_sol` (coverage-complete gate). Fix needs a design for that fee leg before the re-read can go |
| **ISSUE 1 CLOSED 2026-10-18** (MEASURED) | All issue-1 PRs merged and deployed (prod image `a015b61d0`, deploy 2026-10-18 12:46Z, includes #3588 trip ack). Latch cleared: `CH_ZERO_EXACT_TRIP_ACK=1792202486708` live, no "trip latch is ACTIVE"; cards 362,463 ready / 2 parked / 0 pending. Old-path reads ~0.8 TB/day vs 25.4 TB/day on 10-05. Env drift FIXED 2026-10-18 ~15:00Z (Anand ran `kubectl set env ... -` for the 22 unread leftovers; MEASURED: 0 left on the Deployment, new pod `9f6bdffb5` leader, gate on, exact counters running, no latch, cards 365,304 ready / 1 parked / 0 pending, gate wrong drops 0, slot feed connected). Left to Anand: delete the agent worktree `architect/.claude/worktrees/agent-a76cf1450a06c09e0`, clone `st-wt-counters-cardfix`, and the merged `feat/counters-since` branches. Follow-ups owned elsewhere: st#3595 (every stored trade folded by every view), st#3594 (per-mint zero distrust), candles/trader_pnl/mint_price_summary rows missed on 10-16 |
| Read-volume check 2026-10-17 (MEASURED, `ops.ch_query_shapes_hourly`) | 10-16: old paths (`counters_rebuild` + `mint_daily_counters`) 0.618 TB over the 18 h the table holds (00:00 to 17:00 UTC; it has nothing later yet), about 0.82 TB/day at that rate (ESTIMATE); repair 0.017 TB, new paths 0.214 TB. Under the ~1 TB/day bar (10-05: 25.4 TB/day). The 4 hours after the 16:27 deploy show no rise. Re-check one full post-deploy day once the table catches up |
| Remaining items 2026-10-16 | settled with measurements in solved-todo-later (T00/T01/T14/T15 done; T02/T10/T11/T12 closed, triggers not met; T03 -> issue 3, T08/T16 -> issue 2, T05 -> redesign step 5, T04 partly done by R5, T06 not needed). Open: st#3558 (fmt + docs), st#3560 (I1-T07 repair tools re-read cards), T09 owner decision, cardfix clone |
| Open | st#3558 (rustfmt of one test line; dev lint red until merged). Read volume after the deploy not yet in `ops.ch_query_shapes_hourly` (last full hour 15:00; old paths 8 to 67 GB/h on 10-16): re-check 10-17 that `counters_rebuild` + `mint_daily_counters` stay under ~1 TB/day |

## 12. History of this issue

- 2026-10-01 to 10-05: identified in the workload map as the largest family (26.4 TB/day); first proposal in `redesign/R1-R2-counters-and-fees.md` §2.
- 2026-10-06: Anand: the daily verification depends on well-organized tables, which we do not have; record it and fix the organization after the current step (§5.4).
- 2026-10-06: live metrics refreshed; research found the confirmation gate feasible, V1 unaffordable on today's layout, V2 incomplete, and the door keeping the wrong fork copy; design 1 ranked first.
- 2026-10-06 (later): Anand approved the build; branch `feat/counters-exact` off `main`; parts A and B in progress (section 11).
