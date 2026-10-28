# Issue 5 · Launch cohorts (snipers, bundlers, insiders) and the dev ratio
**Linear:** [TRE-6288](https://linear.app/trenchersai/issue/TRE-6288) (related: TRE-6190, TRE-6086, TRE-6074) 

**Status:** **LIVE 2026-10-20** (prod `a9494336b`): Part 1 (trust a stored cohort, `COHORT_TRUST_STORED=on`) and Part 2 (one-time re-derivation, `COHORT_REDERIVE=on`) both on directly per Anand 10-10 (§14). Part 2 is RUNNING: 78 of 130 creation days on 10-23; stall fix PR st#3840 (pruned stamps overflow); venue-trust fix st#3685 (epoch 3). The bot unknown-cohort block (Decision 12 point 5) is still OFF in prod. Insiders were left untouched by design: the cleanup copies `insiders` unchanged (see issue 14, TRE-7536). The line below is the original 10-08 status, kept for history.
**Steady-state reads (2026-10-28):** the one-time sweep ended ~10-24 05:00Z, but `cohort_backfill` + `cohort_birth` still read 6-18 TB/day (10-27: 6.25 TB, 285 K queries). That cost was never in this issue's scope and is owned by this issue's follow-up **TRE-8136** (`05-redesign-under-0.5tb.md` §6); issue 16 (`16-cohort-steady-reads.md`, TRE-8436) was filed the same day without knowing that and closed as its duplicate. Most TRE-8136 steps reached prod 10-27/28: 10-28 pace ~1.1 TB/day. This file stays the source for the trust model.
**Status (2026-10-08):** RESEARCH DONE (read-only); reviewed 2026-10-08 19:05Z. Nothing built, nothing changed in production.
**Owner:** Anand · **Opened:** 2026-10-08
**This file is self-contained.** A new session needs only this file and its evidence folder `evidence/05-cohorts/`. Start at `evidence/05-cohorts/00-INDEX.md`, which lists every query, script, code line and source. §12 holds the rules for working on this issue.

**Labels:**
- **MEASURED:** a production number with its query, or code at the deployed commit `d40111e62` with file:line.
- **INFERRED:** follows from measured facts or code, but not checked directly.
- **ESTIMATE:** arithmetic on measured rates.
- **PROPOSED:** a recommended design.
- **UNKNOWN:** not established; §9 says how to settle it.

**Deployed image:** st-indexerd, st-api and st-botd run `d40111e62` (promotion PR st#3237; ReplicaSets 10-08 10:10:31Z and 11:11:56Z; the current pod started 11:11:57Z, 0 restarts). Before that: `f123c8b45` (10-06 18:32Z), `af9b3b44b` (10-05 08:21Z), `c26c8d420` (10-04). The dev-ratio, dev-tokens and dev-lifetime files are identical in `af9b3b44b` and `d40111e62`. On `origin/dev` only `cohort_backfill.rs` moved since `d40111e62`, and only for issue 4's exact zero (commits `7184252dd`, `962ff3bec`) (MEASURED, `30-code-references.txt`).

**Windows:**
- Full day: **2026-10-07 00:00 → 10-08 00:00 UTC** (`f123c8b45`, no restart that day).
- After the deploy: **10-08 11:12 → 18:30 UTC** (`d40111e62`, after its second boot).
- Comparison: the workload-map window 10-04 08:00 → 10-05 08:00 (`../evidence/2026-10-05-step1b/cohorts/`).
- Trend: 10-02 → 10-08 (`system.query_log` starts 10-01).

**Families in this issue:** `cohort_backfill`, `cohort_birth` (its raw first-trade scan is also issue 4's), `dev_ratio`, `dev_tokens`, `dev_lifetime`, `insider_graph`.

---

## 1. The problem in plain words

When the indexer meets a token it did not see being created (a token adopted from a later trade, restored after a restart, or re-adopted after its card was evicted), it rebuilds the token's launch cohort: who sniped it, who bought in bundled blocks, who are insiders. Separately, for every new card it counts how many tokens the creator launched and how many graduated ("dev ratio").

Both answers are mostly **already known**:
- The cohort is stored in `pulse.cohorts` for almost every token (4.81 M rows). The indexer reads that row back, then **scans the launch window of `pulse.trades` again anyway**, because every restore marks the stored bundler set "stale". On the slot-sorted trades table one such scan reads every trade of every token in that 3-hour window (1.56 M rows) to answer one token.
- The dev counts change only when the indexer itself writes a create or a graduation, yet they are recomputed from `pulse.creates` about 27,000 times a day.

| Per day (10-07) | Calls | Read | Killed | What it is for | What it buys today |
|---|---:|---:|---:|---|---|
| Bundle-block rescan (`cohort_backfill`) | 25,248 | **2.76 TB** | 0 | bundler set of a token not seen born | for a stored row under the current rule, a change 1 time in 734; the rest is a slow one-token-at-a-time migration of old-rule rows |
| Raw first-trade scan (`cohort_birth`) | 2,286 | **2.17 TB** | 0 | launch anchor of a token with no create row | issue 4: almost always "nothing" or the trade written seconds earlier |
| Dev ratio (fast lane, sweep, non-birth list) | ~27,400 | **1.90 TB** | 8 | creator launched / migrated counts | a count that can change at most ~73,500 times a day, asked ~174,700 times |
| Transfers airdrop scan (DBC family) | 694 | 0.33 TB | 0 | airdrop bundlers of Meteora-family launches | reads the token's whole history, every day partition (560 on average) |
| Stored cohort read-back | 28,227 | 0.27 TB | 0 | the stored row | **the cheap path that should make the rest unnecessary (KEEP)** |
| Dev tokens panel, DBC scan, launch-window buys, insider reads, dev lifetime | ~45,000 | ~0.23 TB | 2 | | |
| **Total of the five families** | **~129,000** | **~7.67 TB** | **10** | | about 11 % of all ClickHouse reads |

(MEASURED: `02-cost-per-hash-1007.txt`, `01-shape-daily-trend.txt`, `dev-01-arms.txt`.)

**Three findings change the earlier picture:**
1. **Evictions are back, and they drive the repeats.** Budget evictions stopped after 10-05, but an emergency eviction storm started on 10-07 at 09:00 (165,325 cards in one hour, then ~3,000 to 4,700 an hour until the 10-08 11:11 restart; 0 an hour since). Bundle rescans went from ~400 to ~1,400 an hour at 09:00 (MEASURED, `11-…`, `04-…`).
2. **Even with no evictions, ~880 distinct old tokens an hour are restored and rescanned once each** (10-08 12:00-18:00, after the restart). 55 % to 90 % of the tokens restored on a day (10-03 to 10-08) had never been restored on an earlier day since 10-02. They arrive through adoption: any trade of a token whose card is not in memory (MEASURED, `12-…`, `21-…`). 99 % of the scanned tokens with a create row are older than 7 days (`13-…`).
3. **The rescan currently does real work, but the wrong way.** 94 % of stored rows were written under an older rule (sniper window 5 or unknown, or the legacy contiguity rule). A rescan of such a row re-derives it and changes it often (bundler count grows in 32 % of cases). A rescan of a row already under the current rule changes it **1 time in 734**. Today both are rescanned on every restore, forever (MEASURED, `17-…`, `18-…`).

**Requirements (`redesign/DECISIONS.md`):**
- C1: correctness is non-negotiable. C5: restarts, duplicates, phantoms and repairs are handled without full rebuilds. C7: never present a partial value as complete. C2/C4: optimize the work; no new table unless justified.
- **Decision 12 (in force):** keep cohorts for tokens not seen born; compute once per token and rule version; trust the stored cohort; recompute only when launch-window rows or the rule change; durable "cannot be determined"; unknown never passes a bot cap silently.
- **Decision 13 points 1-5 (in force):** the dev ratio is a labelled "tracked since" lower bound; one creator identity; per-creator state updated on create and graduation, seeded once; the lifetime chain fill switched off; unknown stays unknown. The one-time lifetime scan is deferred (`redesign/BACKLOG.md` U3) and is not part of this issue.

---

## 2. Live metrics (MEASURED)

### 2.1 Cost table per statement (10-07, `02-cost-per-hash-1007.txt`, `dev-01-arms.txt`, sample SQL in `03-…`)

| Arm (hash) | Table | Calls | TB | Rows/call | p50 / p95 / p99 ms | Killed | Parts avg (p95) | Partitions avg (max) | Zero-row share |
|---|---|---:|---:|---:|---|---:|---|---|---:|
| Bundle-block scan `11105056517820972097` | trades + trades_unpriced | 25,248 | 2.763 | 1.56 M | 227 / 890 / 1,495 | 0 | 117 (121) | 31 (33) | 0.53 |
| DBC bundle scan `13254855883517696508` | same, venue-scoped | 694 | 0.068 | 1.59 M | 215 / 696 / 1,025 | 0 | 117 | 31 | 0.85 |
| Transfers airdrop scan `2274781702963511153` | transfers | 694 | 0.334 | 8.69 M | 903 / 3,549 / 6,861 | 0 | 1,642 (1,776) | 560 (689) | 0.38 |
| Stored read-back `5746543909704258593` | cohorts | 28,227 | 0.268 | 36 k | 30 / 110 / 232 | 0 | 11.4 | 1 | 0.28 |
| Insider blank-guard read `34844931963085507` | cohorts | 2,290 | 0.005 | 38 k | 5 / 15 / 32 | 0 | 12 | 1 | 0.96 |
| Raw first-trade scan `2047730818414740887` | trades | 2,286 | 2.175 | 18.0 M | 1,212 / 2,325 / 4,078 | 0 | 237 (254) | 113 (138) | (one row always) |
| Launch-window buys `7829940261182563815` | trades | 25,942 | 0.020 | 9 k | 24 / 89 / 140 | 0 | 1.2 | 1 | 0.27 |
| Dev fast lane `13005673344981251936` + 9 shapes (incl. `18219410994681448334`) | creates + graduations | 26,834 | 1.573 | 0.70 M | 69 / 172 / 614 | 8 | 28 | 2 | 0.05 |
| Dev sweep, launched (15 hashes) | creates | 288 | 0.150 | 4.55 M | 1,567 / 2,182 / 2,607 | 0 | 12 | 1 | 0 |
| Dev sweep, migrated (15 hashes) | creates + graduations | 288 | 0.146 | 4.92 M | 503 / 682 / 1,546 | 0 | 21 | 2 | 0 |
| Dev non-birth list `4845001445039796741` | creates + graduations | 22 | 0.035 | 18.9 M | 3,480 / 4,734 / 5,370 | 0 | 66 | 2 | 0 |
| Dev tokens list `8827031586811551285` | creates | 278 | 0.091 | 4.54 M | 213 / 674 / 993 | 0 | 12 | 1 | 0 |
| Dev tokens count / mint → creator | creates | 569 | 0.003 | 67 k | 7 / 17 / 29 | 0 | 10 | 1 | 0 |
| Dev lifetime | creator_launch_history | 576 | 0.001 | 32 k | 13 / 30 / 86 | 0 | 2.5 | 1 | 0.50 |
| Insider known-funding guard `11046772637843894870` | wallet_links | 14,367 | 0.041 | 54 k | 9 / 25 / 167 | 2 | 9.5 | 1 | 0 |

Also on the cohort path, outside these families: the create-anchor read `12179270703265086821` (`creates_lookup`, 28,501 calls, 66 GB; one per reconstruction) and graduation point reads (`23-…`).

Why one bundle scan reads 1.56 M rows: `pulse.trades` is `ORDER BY (slot, signature, event_index)` and partitioned by day; production runs `CH_TRADES_MINT_ORDERED=0`. A `mint = ? AND slot BETWEEN` predicate selects every trade of every token in the slot range, and the `idx_mint` bloom filter barely prunes it (MEASURED, `06-…`, `20-…`; code comment `cohort_backfill.rs:1011-1057`). This is input for the schema step, not the fix here.

### 2.2 Trend (`05-daily-trend-per-arm.txt`, `01-…`, `dev-01-…`)

| Day | Bundle scans / TB | Raw birth scans / TB | Read-backs | Transfers scans / TB | Dev fast calls / TB | Dev other TB | Insider guard |
|---|---|---|---:|---|---|---:|---:|
| 10-02 | 7,521 / 0.70 | 774 / 0.70 | 8,601 | 177 / 0.08 | 0 / 0 (lane not yet live) | 0.14 | 7,454 |
| 10-03 | 13,671 / 1.33 | 1,459 / 1.33 | 15,691 | 286 / 0.13 | 10,299 / 0.58 | 0.37 | 12,010 |
| 10-04 | 15,924 / 1.57 | 1,477 / 1.36 | 17,895 | 380 / 0.17 | 18,590 / 1.02 | 0.48 | 13,199 |
| 10-05 | 19,824 / 2.07 | 2,060 / 1.91 | 22,378 | 549 / 0.25 | 20,750 / 1.19 | 0.45 | 12,789 |
| 10-06 | 19,407 / 2.16 | 2,274 / 2.14 | 25,895 | **4,228 / 1.93** | 20,389 / 1.19 | 0.46 | 11,272 |
| **10-07** | **25,248 / 2.76** | 2,286 / 2.17 | 28,227 | 694 / 0.33 | 22,491 / 1.47 | 0.44 | 14,367 |
| 10-08 (to 18:30) | 21,222 / 2.42 | 1,509 / 1.45 | 23,449 | 667 / 0.32 | 16,937 / 1.14 | 0.36 | 13,606 |

(The dev fast column here is the one main hash; with its other shapes the fast lane was 26,834 calls / 1.57 TB on 10-07.)

**Why the numbers moved (MEASURED unless marked):**
1. **10-07 09:00: emergency card evictions.** 165,325 evictions in that hour, then 2,500-4,800 an hour until the restart at 10-08 11:11, then 0 (`11-…`). Bundle scans per hour went from 335-640 to 1,000-2,100 at 09:00 and stayed there (`04-…`). Evicted cards come back through adoption and restore again: 2,329 tokens were restored 2 or more times on 10-07, 8,013 scans (class A, §2.3). The cause of the storm (memory pressure) is UNKNOWN (U9).
2. **After the restart the rate stayed high without evictions** (1,000-1,370 scans an hour, 12:00-18:00 on 10-08). 5,296 distinct stored tokens were restored once each in those 6 hours (`12-…`). Restarts themselves add a burst: the 10:00 hour of 10-08 (two boots) had 2,033 scans and 2,051 insider-guard reads.
3. **The dev fast lane gets dearer with no change in demand:** rows per call went 579 k (10-04/05) → 703 k → 779 k as `pulse.creates` grows (`dev-01-…`).
4. **10-06 23:00: one-off transfers spike.** 3,861 airdrop scans on 3,512 tokens in one hour (1.76 TB), 3,496 of them `…BAGS` tokens with no create row, 3,857 returning nothing. Only 5 were asked again later. The cause of that bulk adoption is UNKNOWN (U10) (`xfer-03-…`).
5. **Raw birth scans rose 1,573 (10-05 window) → 2,286 (10-07).** Issue 4 explains this arm: unanchored tokens and the D1 floor defect, not `CH_ZERO_AUTHORITATIVE` (`../04-coverage/` §5.2).

### 2.3 Who the scans are for (per token, 10-07, `08-…`, `13-…`, `14-…`, `15-…`)

Each token's day is classified by its read-back results (hit = a stored row exists):

| Class | Tokens | Read-back hits | Bundle scans | Scan TB | Raw birth scans | What it is |
|---|---:|---:|---:|---:|---:|---|
| A: hit 2+ times | 2,329 | 8,443 | 8,013 | 0.95 | 5 | stored row restored again (eviction → re-adoption; unanchored rows that never clear) |
| B: hit once | 11,477 | 11,477 | 11,309 | 1.34 | 11 | stored row restored once, rescanned once |
| C: miss once | 3,130 | 0 | 1,156 | 0.09 | 1,955 (1.86 TB) | first-time reconstruction (no stored row) |
| D: miss 2+ times | 1,498 | 0 | 4,398 | 0.35 | 191 (0.18 TB) | never settles: rescanned every 600 s |
| E: miss then hit | 119 | 332 | 331 | 0.03 | 124 | settled that day |
| F: no read-back | 68 | 0 | 41 | 0.004 | 0 | |

- **19,653 of the 25,248 scans (2.32 TB) re-scan a token whose cohort is already stored** (A + B + E). Decision 12 removes them.
- **Tokens with no create row** account for 9,578 scans (0.81 TB) and almost all raw birth scans. 1,007 of the class A tokens and 1,493 of the class D tokens have no create row: their stored or derived cohort is unanchored, and `restored_row_verdict` (`cohort_backfill.rs:844-857`) never clears the debt of an unanchored scan, so they are rescanned every 600 s while visible.
- Of the 6,568 no-create tokens seen that day: 2,301 first traded on 10-07 (likely issue 4's U8: a create-ingest gap), 3,221 first traded between 06-12 and 08-31, 206 before 06-12. 76 % end in `pump`.
- Age of the scanned tokens that have a create row: 11,612 of 11,815 (98 %) were older than 7 days at the scan (`13-…`).
- Window of the scan: 21,952 scans (13,420 tokens) ran the full 27,000-slot cap because the token had not graduated within 3 hours; 3,296 ended at graduation (`22-…`).
- Repeat per token: 12,588 tokens were scanned once that day, 2,566 twice, 1,074 three or more times (`07-…`). Gaps between repeated restores: 30 % under a minute (two paths at once), most others 10 minutes to 4 hours (`09-…`).

### 2.4 How often a rescan changes a stored cohort (`17-…`, `18-…`)

**There is no counter for this.** The cheapest available source is the pod log: each restore logs the stored row's sizes ("settled cohort restored … snipers=… bundlers=…") and the rescan that follows logs what it found ("membership settled … sniper_set=applied|rederived … bundlers=…"). Over the 2.75 hours of retained log on 10-08 (15:56-18:43 UTC, 2,154 restores of 2,127 tokens):

| Stored row (by the rescan's sniper verdict) | Restores | Scan found MORE bundlers than stored | Same count | Fewer (stored keeps them) |
|---|---:|---:|---:|---:|
| **Current rule** (`applied`: row stamped with the running window 2) | 734 | **1** | 463 | 270 |
| Old window, block-count row (`rederived`, `anchored=2`, window 5 or unknown) | 670 | 142 | 432 | 96 |
| Legacy contiguity row (`rederived`, `anchored=1`) | 276 | 161 | 107 | 8 |
| No settle line (answered with nothing new, or not answered) | 447 | | | |

- For a row under the current rule, the rescan added a bundler **once in 734** (0.14 %). For old-rule rows it is real work: 303 of 946 grew, and every one of them had its sniper set re-derived under window 2.
- `pulse.cohorts` by rule stamp (`17-…`, row versions without FINAL, ≈ tokens): legacy `anchored=1` 3.05 M (written up to 09-08); `anchored=2` window unknown 0.85 M; window 5 0.61 M; **window 2 (current) 0.27 M, all written since 10-05 08:24**. So 94 % of stored rows are under an older rule.
- The table takes 60,000-84,000 row writes a day (`17-…`), i.e. live growth and re-derivations are persisted.
- **Caveat:** this compares counts, not sets. "Same count" can hide a swap. The minimal measurement that proves it is a set comparison in memory at the rescan, counted by the row's rule stamp: `st_indexer_cohort_rescan_total{row_rule, snipers=same|changed, bundlers=same|added}` (phase 0).

### 2.5 Outcome counters (Prometheus, 10-07, `10-…`, `19-…`, `ins-03-…`, `dev-prom-01-…`)

| Series | 10-07 |
|---|---|
| Settle read-back: hit classified / hit unclassified / miss / error / skipped_resettle | 6,391 / 13,785 / 8,022 / 0 / 64 |
| Card evictions: budget / emergency / cold | 1,505 / **225,467** / 0 (10-06: 0 / 134 / 14; 10-08 to 18:30: 0 / 54,937 / 79) |
| Cohort publishes: sweep / reconciler / settle / recompute / evict | 128,312 / 66,671 / 16,590 / 282 / 38 |
| Durable cohort writes: marked / drained / dropped | 183,305 / 178,418 / 8,178 |
| Helius calls, lane `cohort_backfill` / `insider_graph` / `dev_lifetime` | 224,416 / 220,772 / 540 |
| Insider guard `kept_known_funding` (outcome changed) | 252 (1.75 % of asks) |
| Dev fast lane: ticks applied / skipped out of attempts / cards painted | 26,825 / 784 / 66,581 |
| Dev lifetime fills | 0 (every day) |

---

## 3. How it works today (MEASURED, code at `d40111e62`, lines in `30-code-references.txt`, `ins-00-…`, `dev-00-…`)

### 3.1 What a cohort is, and what is stored

- **Snipers:** non-creator buyers in the first W slots after the create (W = 2 since 2026-10-03, 5 before; `holder_ledger.rs:285`, `:322-335`). A fact of the launch window: it cannot change once the window has passed, unless rows are added into the window or the rule changes.
- **Bundlers:** every buyer in a block holding 4 or more counted transactions of the token (buys and sells, refused "dust" fills included; rules of 09-22 and 09-23, `:435`, `:464`, `:531`). **The live rule has no end slot**: `note_counted_tx` tags any block at or after the create slot for as long as the token's fills reach the live classifier (`:2124-2165`; `stats()` says "Bundler % needs no launch (the block rule counts any block)", `:2829`). PumpSwap fills never reach it (`cohort_backfill.rs` doc on `ch_bundle_blocks_sql`), so for pump.fun tokens the live rule effectively covers the bonding curve. Whether other venues' post-migration fills reach it is UNKNOWN (U3).
- **The reconstruction scan covers less:** `[create, min(graduation, create + 27,000 slots)]` (`cohort_backfill.rs:1133-1160`). The 27,000-slot cap (~3 h) was a cost cap (measured on 09-17, `:103-120`). Because it is not the whole rule, a bounded scan never counts as complete and always **unions** into the held set (`ch_cohort` `:1567-1590`; `settle_cohorts` `holder_ledger.rs:4204`).
- **Insiders:** a funding-graph classification anchored on the sniper set plus a shape rule; the published rule only adds (`insider_graph.rs`, `holder_ledger.rs` restore notes).
- **Held %** (what cards, filters and bots use) is live: the share of supply the members hold now, from in-memory balances.
- **`pulse.cohorts`:** `ReplacingMergeTree(updated_at) ORDER BY mint`, 4.81 M rows, 2.94 GiB; columns `mint, creator, create_slot, anchored, snipers, bundlers, insiders, updated_at, venue, sniper_window` (`06-…`). `anchored` is also the rule generation (1 = legacy contiguity rule, 2 = block-count rule, `rule_v2()`); `sniper_window` is the window the sniper set was derived under (0 = unknown). Rows are written on an anchored settle (`write_through_cohort`, `:2992`) and whenever a book's membership grows (`drain_cohort_writes`, `:3268`, up to 500 per 30 s sweep).

### 3.2 Restore and rescan (the 2.76 TB)

**Entry points** (both leader-only, INFERRED from the spawn after the leader takeover, `st-indexerd.rs:25866-25890`):
- **Adoption worker pool** (`cohort_backfill.rs:5466-5545`): the registry adopts any token whose card is not in memory on its first trade, then hydrates holders, anchors age and migration, and calls `reconstruct_cohort`.
- **30 s sweep** (`:5547-5860`): final-stretch, migrated and new columns (120 each plus 60-row non-pump slices) and open terminal pages; 40 reconstructions per sweep; a token at most every 600 s (`RECHECK`).

**The gate:** `needs_cohort_load = !born && (!cohorts_settled || bundles_stale)` (`holder_ledger.rs:4988-4993`).

**What happens per token** (`reconstruct_cohort_answer`, `:5034-5310`):
1. Read the stored row (`persisted_cohort_outcome`, hash `5746543909704258593`).
2. If found: `apply_persisted_cohort` restores it as settled and **always** calls `mark_bundles_stale` (`:2566-2600`, `:2591`). Its comment: "A persisted row is a FLOOR for the bundler set … flag the one whole-history scan it owes".
3. **Then, unconditionally** (`:5119-5135`): `cohort_from_ch` reads the create anchor (`creates_lookup`), the launch-window buys, the graduation slot, the bundle-block scan, and for the DBC family the transfers airdrop scan (`:2148-2216`).
4. A restored row only takes "evidence" from an anchored, non-weak scan; the debt is cleared when an anchored scan answered (`restored_row_verdict`, `:844-857`). Evidence is applied through `settle_cohorts`: snipers re-derived when the row's window differs from the running one (`COHORT_SNIPER_WINDOW_REDERIVE` on), bundlers unioned. Then the row is written back.
5. The same staleness is set on every **Redis snapshot restore** (`holder_ledger.rs:5580`), so after a boot every restored non-born book owes one scan.

**So the rescan runs once per (token, process, load).** Repeats come from re-loads: eviction then adoption, restarts, and tokens whose debt never clears.

### 3.3 Tokens with no create row (never settling)

- `cohort_from_ch` anchors on `earliest_trade_slot` instead (coverage → rollup → raw `min(slot)` scan memoized 6 h; issue 4 §3.5), marked unanchored. The window then starts at our first stored trade, which is the launch only if we indexed from birth.
- An unanchored cohort is published as provisional (`cohorts_known`, not settled). INFERRED from code: its `LaunchWindow` stays `Derived` because the launch probe only claims settled books, so a sniper % built from our first stored trades is published as if it were the launch (`holder_ledger.rs:3361-3420`, `:2815-2850`; defect D3, U5).
- It never settles, so it is rescanned every 600 s while visible, and the RPC oldest-walk (up to 30 signature pages and 40 transactions) is retried every 1,800 s (`:94`, `:5141`).

### 3.4 `cohort_birth`

- Raw `min(slot)` scan `2047730818414740887`: only for tokens with no create row (`earliest_trade_slot`, `:1696`). Owned by issue 4: R2 (`CH_ZERO_EXACT`, merged into dev on 10-08, shadow first) answers it from the rollup for anchored and unanchored tokens alike.
- Launch-window buys `7829940261182563815`: one cheap read per reconstruction (9 k rows). It disappears with the rescan.

### 3.5 Transfers airdrop arm (DBC family; `ins-00-…`, `xfer-*`)

- Runs 1:1 after the DBC venue-scoped bundle scan, on the reconstruction path only. It follows plain SPL transfers up to 3 hops from the bundle and create-block buyers and promotes early buyers that fan out to 3 or more wallets.
- **No slot or day bound:** `WHERE mint = ? AND kind = 'transfer' ORDER BY slot LIMIT 20000`, reading 560 day partitions on average (`03-…`, `02-…`). Transfers long after launch are followed too.
- `pulse.transfers` coverage (MEASURED, `xfer-01-…`): full until 2026-08-25; sparse 08-26 to 09-26 (the skipped backfill, Decision 11); 4.7-6.6 M rows a day since 09-27 from the live writer for tracked tokens. The code comments saying "coverage ends 2026-08-24, no live writer" are stale.
- 10-07: 320 tokens, 2.2 scans per token (the same restore cycle); 38 % return nothing.

### 3.6 Insider arms (`ins-*`)

- **Known-funding guard** (`insider_graph.rs:897-971`, `:1096-1170`): when a re-walked wallet's fresh row has a funder but no funding amount, ask whether a stored row already has one, so a merge cannot erase it. 14,365 asks on 10-07, every wallet once; it changed the outcome 252 times (1.75 %). It exists because the boot warm-load keeps only the newest 50,000 of 3.21 M wallets (RC34, `insider_reconciler.rs:112`). 0.04 TB/day.
- **Blank-guard read** `34844931963085507` (`cohort_backfill.rs:2707`): one read per token per process before a whole-row publish could overwrite an insider set this process never read. 2,290 a day, 96 % find no row. The restore read already returns `insiders`, so it is only reached for tokens without a stored row.

### 3.7 Dev ratio (`dev-*`)

- **Fast lane** (every 3 s, up to 64 creators per query, cards still unknown and at least 4 s past their block; 10 attempts per creator, reset by every applied sweep, `dev_ratio_reconciler.rs:653`). It paints a card only if the card's own mint is counted under the card's creator.
- **Sweep** (every 300 s): every visible creator (~270), two reads that touch nearly all of `pulse.creates`; repaints every visible card.
- **Non-birth list** (hourly): subtracts pool-opener rows stored as creates (RC17). It has returned **the same 965 rows on every read since at least 10-02**: a frozen leftover recomputed 22 times a day (`dev-11-…`).
- Asked vs changed on 10-07: at most ~73,500 changes possible (67,759 creates by 24,920 creators, 5,746 graduations) against ~174,700 creator-asks (`dev-04-…`).
- Unresolvable creators: 435 creators with no create row at all (14,943 asks, 15 %), down from 1,077 on 10-05; 1,671 cards a day have a creator but no create row (issue 4 U8) (`dev-03-…`).
- Creator identity (Decision 13 point 2): the sweep resolved 267 of 270 creators on 10-07; 14.6 of ~370 visible cards (3.9 %) showed unknown, against 30 of 80 in the 09-23 sample. The "too many" side is not measurable from counters (U12).
- Root cause of RC17 (MEASURED code, `dev-00-…`): `pulse.creates` is `ReplacingMergeTree(block_time) ORDER BY mint`, and pool-native rows go to it (only `meteora_dlmm` goes to `creates_provisional`), so a later pool row for an existing token replaces its birth row at merge.
- State lives only in RAM; restored cards start unknown (`snapshot.rs:3022-3025`) and the first sweep repaints them. No bot reads the ratio.

### 3.8 Dev tokens panel and dev lifetime

- `GET /terminal/{mint}/dev-tokens`: three reads, no server cache; the frontend polls every 60 s while the panel is open (170 creators, 1.6 calls each on 10-07). It finds the creator with `any(creator)` from `pulse.creates`, not the card's creator, and its count does not exclude non-birth rows (defect D7, size UNKNOWN).
- **Dev lifetime is still on** (Decision 13 point 4 not done): no `DEV_LIFETIME_*` variable is set, so the default 1,500 credits/h applies; 0 fills every day; ~216 failing Helius calls a day since 10-06 (`dev-06-…`, `dev-prom-01-…`).

### 3.9 Consumers (`ins-00-…`, `cons-01-…`)

- **Bot caps** `max_sniper_held_pct`, `max_bundle_supply_pct`, `max_insider_held_pct` (`st-sniper/src/bot_decision.rs:1323-1350`, launch `:2031`, migration `:2285`). An unknown value is `push_skip` "not reconciled yet": pass = true, skipped = true (`:780-788`). **An unknown cohort never blocks a buy.** The wire carries `Option<u16>`, so the bot does distinguish unknown from 0.
- Bots with a cohort gate (MEASURED 10-05, platform DB; not re-measurable this session because the ops MCP is down): 51 of 505 live running bots (48 sniper, 44 bundle, 27 insider cap), 159 of 1,434 paper bots.
- Migration entry frames with a cohort % unknown (lab `signals_frames`): seen_create = 0: 4, 5, 10, 4, 12 a day (10-04..10-08); seen_create = 1: 2, 4, 1, 5, 3. These buys skip the cap silently.
- **INFERRED risk:** when the ledger has no cohort for a card, the card keeps its previous value, and a snapshot restore copies the stored % (`registry/mod.rs:2768-2793`, `:10434-10449`, `:7355-7357`). A reloaded card can then show a frozen held % that the bot treats as known. Size UNKNOWN (U11).
- Frontend (`trenchers_fe` `4467d36aa`): Trenches chips render unknown as a "0%" stand-in with its own tone; the terminal shows per-wallet sniper / bundler / insider tags; Trenches filters hide a token whose % is unknown when a range is active.
- Dev ratio: the Trenches badge and tooltip, the token detail page, two server-side Trenches filters, the Dev Tokens tab label. No bot.

### 3.10 What the indexer already knows when it asks

- The stored row (sole writer is this process family, written with the rule stamps above).
- Its own writer commits: `terminal/candle_revision.rs` is called at the writer's commit arms for every repair-lane trade commit (gap heal, chain catch-up, history walk and heal, seven-day backfill, redrive, candle repair) and for boot-band rows, per token with the time span (`:1-60`, `:196`, `:240`; call sites `persistence/clickhouse.rs:4663`, `:18150`, `:18160`). **This is the existing signal for "rows were added into a token's launch window".**
- Every create and graduation passes the confirmation gate and the single writer task (`confirmed_gate.rs:448-449`, `persistence/clickhouse.rs:20407-20470`).
- The card: creator, create slot and anchor, graduation, venue, `seen_create`.

---

## 4. What Decisions 12 and 13 require, and the gap

### 4.1 Decision 12 (cohorts)

| Point | Requirement | Today | Gap |
|---|---|---|---|
| 1 | Keep cohorts for tokens not seen born | kept | none |
| 2 | Stored fact, computed once per token and rule version; a restore, eviction or reload reads the row and never re-scans | every load rescans (`:2591`, `:5119`, `:5580`) | **the restore must trust a current-rule row** |
| 3 | Recompute only when launch-window rows change (repair writes) or the rule changes; never by union with an earlier rule's result; the row says which rule produced it | the rule change is applied lazily, per restore, by union; only the sniper window is stamped; repairs are not tracked | a full rule stamp, a repair trigger, and a one-time re-derivation that replaces |
| 4 | First-time reconstruction once; a durable "cannot be determined" instead of retrying every 10 minutes | unanchored tokens retried every 600 s (scan) and 1,800 s (RPC) forever | a durable verdict with an event-driven retry |
| 5 | Unknown is explicit and never passes a cap silently | unknown skips the cap (`bot_decision.rs:1346`) | bot change; plus the frozen-% risk (U11) |

**Two corrections to Decision 12's evidence (MEASURED):**
- "Membership does not change once the window is closed" holds for **snipers**, not for **bundlers**: the live block-count rule counts any block while the token's fills reach the classifier (§3.1). The stored row is therefore "launch-era bundlers ∪ bundlers the live path tagged later". A rescan of a closed launch era cannot recover later blocks either, so trusting the row loses nothing the rescan provides, except for old-rule rows and repairs. But a naive "replace with the launch-era scan" would delete live-tagged members: in 270 of 734 current-rule restores the stored row had more bundlers than the era scan finds. Point 3's "replace" must therefore use a re-derivation over the same span as the live rule (§6.1, option C2).
- "The result repeats 99.7 % of the time" compared one scan with the next scan. Compared with the stored row, a rescan of an old-rule row changes it often (32 % grow); of a current-rule row, almost never (1 of 734). Both statements matter: the waste is rescanning rows already under the current rule; the old-rule rows need exactly one re-derivation each.

### 4.2 Decision 13 (dev ratio)

| Point | State today | Gap |
|---|---|---|
| 1. Labelled window count | done (scope on the wire; 0 lifetime cards) | none |
| 2. One creator identity | badge ~1-4 % unknown, 13 tokens a day keyed to another wallet; dev tokens panel still uses the create-row creator | dev tokens identity (D7); measure the "too many" side (U12) |
| 3. State, not a query | not started (three arms, ~1.9 TB/day) | per-creator state (§6.4) |
| 4. Lifetime fill off | **not done** (defaults on) | config change |
| 5. Unknown stays unknown | done on the wire | none |

---

## 5. What must stay exact (invariants)

| # | Invariant | Consumer if wrong |
|---|---|---|
| I1 | A stored cohort row is only trusted without a rescan when it was produced under the current rule (snipers and bundlers) and its launch window was closed and complete when it was written | bot caps, card %, filters, wallet tags |
| I2 | Any row added into a token's launch window after its cohort was stored (gap heal, chain catch-up, backfill, redrive, boot band, an out-of-band tool) causes exactly one re-derivation of that token | same |
| I3 | Live growth (bundlers and insiders the live path tags after the launch era) is never lost by a restore, a re-derivation or a rule migration | same |
| I4 | A cohort that cannot be determined is stored as such, shown as unknown, and never published as a value (no sniper % from a guessed window) | C7 |
| I5 | An unknown cohort value never passes a bot cap | R4-style bot safety |
| I6 | Dev launched / migrated counts equal what `pulse.creates` / `pulse.graduations` hold for that creator (after the non-birth rule), including rows committed seconds ago and never counting a row the writer dropped or the gate refused | badge, filters, detail page |
| I7 | All of the above across restart, eviction, leader handover, confirmation-gate drops (issue 3) and repairs | |

---

## 6. Options researched and ranked

### 6.1 Bundle-block rescan of stored cohorts (2.32 TB of the 2.76 TB)

| # | Option | Correctness | Reads/day | Reuses | Verdict |
|---|---|---|---:|---|---|
| **C1** | **Trust a current-rule, sealed row.** On a read-back or snapshot restore, do not set `bundles_stale` when: the row's rule stamp is current (`anchored = 2` and `sniper_window` = running window today; bump `anchored` to 3 at the next bundler-rule change, as the code already did for 2); and the row is **sealed**: written after its launch era ended plus a margin (era end = graduation slot or create + 27,000 slots, converted with the slot clock), and not marked by a repair since. A repair commit into a token's era (I2) marks it: in RAM if the book is loaded, and durably by rewriting the row with `sniper_window = 0`, which today's restore already treats as "re-derive once" | Exact for I1-I3: a sealed current-rule row is what a rescan would return (measured 1 change in 734, set-level check in phase 0); live growth stays in the row; repairs re-derive once. Restart: nothing in RAM is needed. Eviction: the row is the answer. Two-pod: only the leader runs the lane; a repair committed by the old leader in its drain window reaches the row through the durable mark | rescans only for first-time, old-rule and unsealed rows (§8) | the existing columns `anchored`, `sniper_window`, `updated_at`, `create_slot`; the repair hook `candle_revision::note_committed`; the existing rederive path | **1 (PROPOSED)** |
| **C2** | **One-time re-derivation of old-rule rows, in bulk, by day partition.** For each day D, read `pulse.trades` (+ `trades_unpriced`) of the tokens created on D over the **same span as the live rule** (create → graduation or end of curve trading, not the 3 h cap), compute snipers (window 2) and bundle blocks once, and write rule-current sealed rows that **replace** the old sets while keeping the stored `insiders` and any live-tagged bundlers outside the scanned span. Dry run first on one day (X2) | Exact under the current rule; ends the lazy migration; removes legacy contiguity members and pre-09-23 rule members (Decision 12 point 3). Repairs during the job: the hook marks; the job re-checks marks at the end | one pass: ~1.9 B rows once, read per day partition (≈16 M rows per day; ESTIMATE 0.2-0.4 TB in total, once) | the trades day partitions, `pulse.creates`, `pulse.graduations` | **2 (PROPOSED)**, after C1 is proven |
| C3 | Keep the lazy migration (rescan only old-rule or unsealed rows, i.e. C1 alone) | Exact, converges only as tokens come back: 8,000-10,000 never-restored tokens arrive every day and 94 % of 4.81 M rows are old-rule | ~1 TB/day for weeks (ESTIMATE) | | Interim state between C1 and C2 |
| C4 | Trades sorted by token (migration 0092, flag `CH_TRADES_MINT_ORDERED=0` today) | No logic change; each scan would read about one granule per part instead of 1.56 M rows | same calls, ~0 TB | 0092 | Schema step (T1), complementary; not a substitute for C1 (the work would still repeat) |
| C5 | Remember "already rescanned" in Redis across restarts | Does not help: most restores are tokens never restored before | | | Rejected |
| C6 | Reconstruct only when a consumer exists (visible, opened, bot-eligible) | Changes when a value exists; not needed once a restore is a point read | | | Rejected |

### 6.2 Tokens with no create row (D class, unanchored restores: ~0.73 TB scans + the raw birth scans)

| # | Option | Correctness | Verdict |
|---|---|---|---|
| **N1** | **Durable "cannot be determined"** in `pulse.cohorts`: after a read-back miss and a failed anchor (no create row, RPC walk did not reach the create), write a verdict row (`anchored = 0`, rule stamp, empty sets) whose meaning is "unknown, retry on a new input". Retry only when an input changes: a create row for that token is committed (writer hook on creates), or the rule changes. A later anchored row supersedes it (newer `updated_at`); write the verdict only right after a miss | I4 holds; the 600 s and 1,800 s retries end; the bot sees unknown. Restart and eviction read the verdict | **1 (PROPOSED)** |
| N2 | Do not run the bundle scan, the transfers scan or the raw birth scan for an unanchored token; do not publish a sniper % from an unanchored window (fix D3) | The window placement is a guess, so its result is not a cohort | **1, with N1** |
| N3 | Anchor once by RPC and store it | Keeps the RPC walk, but once per token; for tokens whose create the walk cannot reach (high volume, > 30 pages) it still fails | Keep as the one attempt inside N1 |
| N4 | Fix why young tokens have no create row (issue 4 U8: 2,301 such tokens first traded on 10-07) | Correct if it is a create-ingest gap | Investigate in issue 4 / its own issue |

### 6.3 Transfers airdrop arm (0.33 TB, 1.9 TB on spike days)

| # | Option | Verdict |
|---|---|---|
| **T1** | Bound the read to the launch era (the same window as the bundle scan: 1-2 day partitions instead of ~560); run it once per token and rule version (C1); never for an unanchored token (N2); a "silent" answer for a launch in the sparse 08-26 to 09-26 transfers gap becomes "cannot be determined (transfers not covered)" | **1 (PROPOSED)**. ESTIMATE ≲ 1 GB/day |
| T2 | Remove the arm until transfers are complete | Rejected: since 09-27 the table covers tracked launches, so removing it drops real airdrop bundlers |

### 6.4 Dev ratio (1.90 TB, all kills of these families)

| # | Option | Correctness across restart / eviction / two-pod / phantom / repairs | Reads | Verdict |
|---|---|---|---|---|
| **A** | **Per-creator `(launched, migrated)` in memory.** Seed once per boot with one grouped read of `pulse.creates` (applying the non-birth rule in the seed) and `pulse.graduations`; then +1 when the writer **commits** a confirmed create or graduation (never on send, so a dropped batch or a gate-dropped phantom is never counted); a set of tokens seen since boot de-duplicates; a create re-keyed by creator repair moves −1 / +1. Read the card's ratio from the map | Restart: re-seed. Eviction: no effect (per creator). Two-pod: the new leader seeds after takeover plus the drain bound, or reads rows with `ingest_time` after its seed. Phantom: counted after the gate. Repairs: creates written by repair lanes pass the same commit | seed ~0.45 GB and ~5 M rows per boot (EXPLAIN ESTIMATE only, `dev-08-…`) + ~1 GB/day of point reads | **1 (PROPOSED)**; memory 50-120 MB must be checked first (U8) because the pod runs near its limit (§2.2 point 1) |
| **B** | **Fix RC17 at the source:** send pool-native rows for tokens that already have a birth row to `creates_provisional`, as DLMM rows already are | Stops future birth rows being replaced at merge; makes the seed exact. ~100 historical tokens whose birth row is already gone stay a documented undercount | 0 | **1, with A** |
| C | Per-creator cache filled on first view + the same increments | ~25,000 creator reads/day at ~60 MB each ≈ 1.5 TB | | Fallback only, for re-reading one flagged creator |
| D | Durable counts in `pulse.creator_launch_history` or Redis | A second store to keep consistent; that table is reserved for U3's chain baselines | | Not needed while the seed costs ~0.5 GB |
| E | Aggregate projection or materialized view on `pulse.creates` | Not exact across merges; migrated needs a join; a new structure (C4) | | Rejected |

Also: **dev lifetime off** (`DEV_LIFETIME_ENABLED=off`, config only; delete or rebuild under U3). **Dev tokens panel:** keep the list (a real user panel, 0.09 TB/day), point its creator at the card's identity and its count at the map (D7). The list's 4.5 M rows per call is input for the schema step.

### 6.5 Insider arms (0.05 TB)

- Known-funding guard: **KEEP** for now (0.04 TB, 1.75 % useful). If touched: seed once per boot an in-RAM set of wallets that have a funding pair (~641 k keys, 30-45 MB ESTIMATE), add pairs this process sends; or read the stored row on a funder-cache miss before walking RPC (removes ~6,600 redundant Helius walks a day, costs more ClickHouse bytes). Not worth its own phase.
- Blank-guard read: **KEEP**; it is only reached for tokens without a stored row, and shrinks with N1.

### 6.6 Bot side (Decision 12 point 5)

- **Unknown cohort cap = do not buy on this frame** for `max_sniper_held_pct`, `max_bundle_supply_pct`, `max_insider_held_pct` (approved in Decision 12). Count the outcome (pass / below / unknown) in the engine next to `tally_gates`, not inside the pure gate, exactly as BACKLOG U1 describes for the fee gate.
- **A card whose ledger has no cohort must publish unknown, not keep its last value** (U11). Check first how often it happens (X5).

### 6.7 Why no new table

Every option reuses something that exists: `pulse.cohorts` and its `anchored` / `sniper_window` / `updated_at` columns (the rule stamp and the seal), the writer commit hook, the confirmation gate, `pulse.creates`, `pulse.graduations`, `creates_provisional`. Nothing needs a new ClickHouse table (C4). If phase 0 shows that `updated_at` versus the era end cannot express "sealed" exactly (U4), the one candidate change is a column on `pulse.cohorts` (`complete_through_slot`), decided in the schema step, not a table.

---

## 7. The plan, in phases (PROPOSED)

Every behaviour change is behind its own flag, default off. Phases 1 and 2 can run in parallel.

### Phase 0 · Observe (measurement only)

**Change:** counters, no behaviour change.
- `st_indexer_cohort_rescan_total{row_rule=current|old_window|legacy|unanchored, sealed=yes|no, snipers=same|changed, bundlers=same|added|fewer}`: a set comparison in memory at every rescan after a restore (U1).
- `st_indexer_cohort_era_touched_total{lane}` from `candle_revision::note_committed` / `note_committed_band`: repair commits whose rows fall inside the token's launch era (U2).
- `st_indexer_cohort_unanchored_total{reason}`: unanchored reconstructions by reason (no create row, RPC walk failed or not due).
- Bot: cohort-cap outcome `pass | below | unknown` by entry and mode, counted in the engine (U11 baseline).
- Dev map in shadow (A built and fed, nothing served): per-creator disagreements with each sweep result.

**Proof:** `rescan{row_rule=current, sealed=yes, bundlers=added}` ≈ 0 over 7 days including one restart (expected from §2.4: ~0.1 %); era-touched rate recorded; dev shadow 0 disagreements apart from rows in flight.
**Rollback:** none needed. **Depends on:** nothing.

### Phase 1 · Dev ratio as state (Decision 13 points 3 and 4)

**Change:** `DEV_LIFETIME_ENABLED=off` (config, can go first); option A serving the card; B (RC17 at source); dev tokens panel identity and count from the map (D7). Removes the fast lane, the sweep, the non-birth list and the panel's count and creator reads.
**Proof:** `dev_ratio` shape falls from ~27,400 calls / 1.9 TB / 8 kills to the seed (one per boot) + point reads (~1 GB/day); `dev_lifetime` calls 0; cards painted at ingest (no 4-9 s delay); unknown cards ≤ today's 3.9 %.
**Validation:** 7-day shadow (phase 0) with 0 disagreements; memory test of the map (U8, X4); a two-pod handover with a create committed during the drain.
**Rollback:** flag back to the lanes. **Depends on:** nothing from issues 1-4 (the commit hook it uses already exists in the writer; issue 3's gate is already on, so counting after commit is counting confirmed rows).

### Phase 2 · Trust the stored cohort (C1) + transfers bound (T1)

**Change:** `COHORT_TRUST_STORED=off|shadow|on`.
- Shadow: rescan as today, but decide "would skip" and count it against the rescan's outcome (phase 0 counter).
- On: a current-rule sealed row (read-back or snapshot) is applied without `bundles_stale`; old-rule or unsealed rows rescan once and are rewritten current and sealed; the repair hook marks stale (RAM + durable `sniper_window = 0` rewrite). The transfers scan is bounded to the launch era and runs only inside a re-derivation.
**Proof:** bundle scans fall from ~25,000/day to first-time + old-rule + unsealed + unanchored (ESTIMATE ~18,000 on day 1: ~13,000 old-rule or unsealed restores, ~1,150 first-time, ~4,400 unanchored until phase 3; falling as rows are rewritten); shadow shows 0 changed outcomes among would-skip rows; read-backs unchanged; no change in the share of frames with an unknown cohort.
**Validation:** testing cluster or lab: restart with books in their launch era; a gap heal into a sealed token's era must produce exactly one re-derivation; eviction and re-adoption read the row only.
**Rollback:** flag. **Depends on:** phase 0.

### Phase 3 · Durable "cannot be determined" (N1, N2)

**Change:** verdict rows for unanchored tokens; no bundle / transfers / raw birth scan for them; no sniper % published from an unanchored window (D3); retry on a create committed for the token or a rule change.
**Proof:** class D (rescanned every 600 s) falls from ~1,500 tokens / 4,400 scans a day to 0; the raw birth scan falls to tokens seen for the first time; cohort-lane Helius calls fall (U13 splits them).
**Rollback:** flag. **Depends on:** issue 4 R2 (`CH_ZERO_EXACT=on`), so the earliest-slot answer is exact and cheap; issue 4 U8 decides how many young tokens should have had a create row.

### Phase 4 · One-time re-derivation of old-rule rows (C2)

**Change:** a bounded job, one trades day partition at a time, writing rule-current sealed rows that replace old sets (keeping `insiders` and live-tagged bundlers outside the scanned span). **Rows in slots the chain abandoned are excluded by the job itself** (PROPOSED, 2026-10-08 review): issue 3 will not clean history (steps 5-6 not built, 10-09), and before the gate (10-08) ~440-2,800 phantom rows a day were stored (issue 3 §7 phase 5, ESTIMATE), so a re-derivation over raw history could promote a phantom buyer to a member that today's union already carries. Per day the job asks the chain which slots in that day were skipped (`getBlocks` finalized, ~17 calls a day per issue 3's survey cost, ESTIMATE ~2,000 calls for ~120 days) and filters `slot NOT IN (skipped)`; no delete, no new table. X2 first (one day, read-only on production within the 2 GB / 20 M row rule, compared with 200 current-rule rows of that day; also counts how many old-rule members sat in skipped slots).
**Proof:** rows by rule stamp: old-rule share falls from 94 % to ~0; bundle scans fall to first-time reconstructions only (~1,000-1,500 a day); spot checks equal.
**Rollback:** the old rows stay as older versions until merge; the job is resumable per day. **Depends on:** phase 2 on. No longer on issue 3 step 6 (not built, 10-09); the skipped-slot filter above replaces that dependency. P1 backups (`HAND-STEPS.md`) are not needed because no DDL runs, only inserts into an existing table.

### Phase 5 · Bot: unknown never passes a cohort cap (Decision 12 point 5)

**Change:** an unknown cohort value fails the cap ("do not buy on this frame"); a card whose ledger has no cohort publishes unknown instead of its last value (U11).
**Proof:** the phase 0 bot counter shows `unknown` outcomes as blocks; migration frames that bought with an unknown cohort: 0 (today 1 to 15 a day).
**Rollback:** flag. **Depends on:** phase 0 baseline; independent of the ClickHouse phases. Order with issue 2's fee-gate work (same pattern, R4).

```text
Phase 0 ──┬─► Phase 1 (dev ratio state; dev lifetime off can go first)
          ├─► Phase 2 (trust stored cohort, transfers bound) ──► Phase 4 (bulk re-derivation, after X2)
          ├─► Phase 3 (durable cannot-be-determined; after issue 4 R2 on)
          └─► Phase 5 (bot unknown = no buy)
Schema step (T1): trades by token (0092) and smaller granules on pulse.cohorts make the remaining reads cheap.
```

### 7.1 Dependencies on issues 1-4 (state on 2026-10-08 ~19:00Z, `gh pr view`)

| Issue | What this issue needs from it | State |
|---|---|---|
| 1 (counters, TRE-6074) | nothing blocking. Phase 1 copies part C's pattern (state from writer commits). Part B's daily reconcile repairs `mint_daily`, not trades, so it does not touch launch windows | part A/B/C live in prod since 10-08 (`d40111e62`); follow-ups st#3245 in dev |
| 2 (fees, TRE-6078) | none; phase 5 follows the same unknown-handling rule as its bot fee gate (R4) | card st#3247 in dev |
| 3 (phantoms, TRE-6086) | the confirmation gate is on in prod (`CH_CONFIRMED_GATE=1`, `_ALL=1`): ClickHouse rows, creates and graduations are confirmed, so re-derivations and the dev seed see no new phantoms. The live ledger tags cohorts before the writer (issue 4 U10), so a phantom fill can still put a member into a live-derived row (U15); issue 3 step 7 (I3-T03, building) retracts fills from the book and card, holders later, cohort tags not in its scope. **Steps 5 and 6 (hourly correction, history clean-up) will not be built (Anand, 2026-10-09)**: historical phantom rows stay in `pulse.trades`, so phase 4 must exclude abandoned-slot rows itself (§7 phase 4) instead of waiting | gate live since 10-08; step 7 building; steps 5-6 not built; step 8 open |
| 4 (coverage, TRE-6190) | R2 exact zero answers `cohort_birth` for anchored and unanchored tokens (phase 3 depends on it); R1 floor fix is its prerequisite. The cohort `have_from` and launch-probe reads stay issue 4's | #3245, #3250, #3253 merged into dev; promotion st#3249 OPEN; `CH_ZERO_EXACT=shadow` then `on` after 7 clean days |

---

## 8. Expected effect (ESTIMATE from 10-07 measured rates)

| Arm | Today (calls / TB / killed per day) | After | Phase |
|---|---|---|---|
| Bundle rescans of stored cohorts (A, B, E) | 19,653 / 2.32 / 0 | day 1: old-rule and unsealed only (~55-65 % of restores, ~1.4 TB); after phase 4: ~0 | 2, 4 |
| Never-settling and unanchored scans (D, A0) | ~7,300 / ~0.6 / 0 | once per token, then 0 | 3 |
| First-time reconstructions (C) | 1,156 / 0.09 | same (once per token) | |
| Raw first-trade scan | 2,286 / 2.17 | ≲ 100 / ≲ 0.1 (issue 4 R2) | issue 4 + 3 |
| Transfers airdrop scan | 694 / 0.33 (1.9 on spike days) | ≲ 1 GB | 2 |
| Launch-window buys, DBC scan, create-anchor reads | ~55,000 / ~0.15 | with the rescans | 2, 4 |
| Stored read-backs | 28,227 / 0.27 | same or fewer (KEEP); ~10× cheaper with smaller granules (schema step) | |
| Dev ratio | ~27,400 / 1.90 / 8 | seed per boot + ~1 GB/day / 0 | 1 |
| Dev tokens list | 278 / 0.09 | same (KEEP); identity fixed | 1 |
| Dev lifetime | 576 calls, ~216 failing Helius calls | 0 | 1 |
| Insider arms | ~16,700 / 0.05 / 2 | same (KEEP) | |
| **Total** | **~129,000 / ~7.67 TB / ~10** | **after phases 1-3 + issue 4 R2: ~2 TB on day 1, falling as old-rule rows are rewritten; after phase 4: ~0.6 TB (read-backs 0.27, first-time 0.09, dev tokens list 0.09, insider 0.05, rest small); ≲ 0.2 TB with the schema step** | |
| Bot buys with an unknown cohort cap | 1-15 migration frames a day | 0 | 5 |
| Cohort rows under an older rule | 94 % | ~0 | 4 |
| Sniper % published from a guessed window (no create row) | yes (INFERRED) | never | 3 |

---

## 9. Unknowns and the experiment that settles each

| # | Unknown | Checked so far | How to settle |
|---|---|---|---|
| U1 | Set-level change rate of a rescan by rule stamp (counts only today) | 2.75 h of pod log (`18-…`) | phase 0 counter, 7 days incl. one restart |
| U2 | How often repairs write into a token's launch era | the hook exists; no count | phase 0 `era_touched` counter |
| U3 | Whether non-pump venues feed post-migration fills to the live classifier (how far the live bundler rule reaches) | pump.fun: PumpSwap is not fed (code comment) | read the handle_* paths for LaunchLab, DBC, Moonshot, Bags migrations; phase 0 tag of the venue at tagging time |
| U4 | Whether "written after era end, not marked" is an exact seal for live-born rows (a process gap inside the era with a later gap heal is caught by the hook; anything else?) | code read §3.2, §3.10 | X1: on testing, kill the indexer inside a token's launch era, let gap heal run, check the hook fires and the row is re-derived once |
| U5 | Whether an unanchored cohort's sniper % really reaches the wire (D3) | code read only | lab `signals_frames`: frames of no-create tokens with `sniper_pct_bp` not null |
| U6 | What the 1,888 stored rows of tokens with no create row are anchored on (RPC walk?) and whether their windows are right | `14-…` | sample 20 against the chain (oldest signature) |
| U7 | The share of span-capped tokens (13,420 a day) with bundle blocks after the 3 h cap, i.e. the gap between the live rule and the reconstruction | `22-…` | X2 (the bulk dry run computes both spans) |
| U8 | Memory of the dev map (1.0-1.1 M creators, 50-120 MB) on a pod that hit emergency evictions | estimate only (`dev-08-…`) | X4: seed it in a testing build, measure RSS, pick the key type |
| U9 | Why emergency evictions stormed from 10-07 09:00 until the restart | `11-…` | memory and heap metrics of the indexer pod for 10-07 08:00-10:00; not this issue's fix, but it multiplies every lane that reloads a card |
| U10 | Why ~3,500 Bags tokens with no create row were adopted at 10-06 23:00 | `xfer-03-…` | registry adoption logs or `card_adopt` reasons for that hour |
| U11 | How often a reloaded card shows a frozen held % that the bot treats as known | code read only | X5: lab frames of seen_create = 0 tokens whose sniper % stays constant while holders and trades change |
| U12 | Dev cards showing too many tokens (identity) | not measurable from counters | sample 50 visible cards: card creator vs `pulse.creates` creator vs the on-chain curve creator |
| U13 | How the 224,000 `cohort_backfill` Helius calls a day split (balance walks vs oldest walks for never-settling tokens) | lane total only (`19-…`) | add a method label, or count oldest-walk calls in phase 0 |
| U14 | Whether the dev reconciler is leader-only | **ANSWERED 2026-10-08 (MEASURED, `31-…`): yes.** `run_until_leader_with` blocks at `st-indexerd.rs:22821` until the lock is held; `start_dev_ratio_reconciler` (`:24905`) and `start_cohort_backfill` (`:25890`) are spawned after it; a deposed leader steps down (`:23157`). The dev map is seeded by the process that wins leadership, after takeover | phase 1 handover test still checks a create committed in the drain window |
| U15 | How many live-tagged cohort members come from fills in slots the chain later abandoned (the live ledger tags before the gate; I3-T03 retracts book and card, not cohort tags) | issue 3 prod 24 h to 10-09: 49 abandoned slots, 585 fake fills pushed (issue 3 §7 "Decisions 2026-10-09") | phase 0: count cohort tags (sniper / bundler) whose slot gets the gate's `Abandoned` verdict, by kind; if not ~0, the tag must wait for the slot's verdict or be undone on retraction |

**Experiments:**
- **X1:** U4 restart-in-era test on testing.
- **X2:** bulk re-derivation dry run on one day partition, read-only on production after `EXPLAIN ESTIMATE` (one day of `pulse.trades` is ~16 M rows; stay under 2 GB / 20 M rows or run it on the testing cluster); compare with 200 current-rule rows of that day; it also settles U7.
- **X3:** dev map shadow (phase 0).
- **X4:** U8 memory test.
- **X5:** U11 lab frame check.

---

## 10. Defects found (verified unless marked; to be filed in `architect/redesign/FINDINGS.md` only when Anand says. Not filed here)

| # | Defect | Evidence |
|---|---|---|
| D1 | Every restore (read-back or Redis snapshot) marks the stored bundler set stale and rescans the launch era, even for rows under the current rule whose era closed before they were written (RC14) | `cohort_backfill.rs:2591`, `:5119-5135`; `holder_ledger.rs:5580`; `18-…` (1 change in 734) |
| D2 | The rule change is applied by union, so old-rule members (legacy contiguity rule, pre-09-22/23 bundler rules) stay for ever; only the sniper window is stamped | `holder_ledger.rs:4204`; `17-…` (94 % of rows old-rule) |
| D3 | INFERRED: an unanchored cohort (no create row) is published with a sniper % built from our first stored trades, because its launch window stays `Derived` | `holder_ledger.rs:3361-3420`, `:2815-2850`; `cohort_backfill.rs:2148-2216` |
| D4 | Unanchored tokens never settle: bundle scan every 600 s and RPC oldest-walk every 1,800 s while visible (RC15) | `:844-857`, `:90`, `:94`; `08-…`, `14-…` |
| D5 | The transfers airdrop scan has no slot or day bound (560 day partitions per call) and runs for unanchored tokens | `ins-00-…`; `02-…`, `xfer-03-…` |
| D6 | The live bundler rule (any block while fed) and the reconstruction (3 h cap) define bundlers differently, so a reconstruction is a floor of the live rule and must never replace a live-tagged set | `holder_ledger.rs:2124-2165`, `:2829`; `cohort_backfill.rs:1133-1160`, `:1567-1590`; `18-…` (270 of 734 stored rows larger than the scan) |
| D7 | The dev tokens panel finds the creator with `any(creator)` from `pulse.creates` instead of the card's creator, and its count ignores the non-birth rule | `dev-00-…` |
| D8 | RC17 root cause: pool-native rows go to `pulse.creates` (`ORDER BY mint`, replacing), so a later pool row replaces a token's birth row at merge; the hourly non-birth list recomputes a frozen 965-row answer | `dev-00-…`, `dev-11-…` |
| D9 | Decision 13 point 4 not implemented: the lifetime fill is on by default and fails every call | `dev-06-…`, `dev-prom-01-…` |
| D10 | Stale comments: transfers "coverage ends 2026-08-24 / no live writer" (`cohort_backfill.rs:1364-1395`, `:1493-1510`); "30-day trades TTL" (issue 4 D6) | `xfer-01-…` |
| D11 | Unknown cohort skips the bot cap silently (already decided in Decision 12 point 5) | `bot_decision.rs:1346`, `:780-788`; `cons-01-…` |

---

## 11. Product decisions (genuine, for Anand)

**DECIDED (Anand 2026-10-10): "show as is".** Older tokens keep the cohorts re-derived from everything still stored, a known small undercount; Part 2 may write a proof for them. The question was: for tokens launched before ~09-10, the dust and exotic-quote fills the CURRENT rule counts (as snipers since 10-09/10, toward bundle blocks since 09-23) are no longer stored (`trades_unpriced` keeps 30 days, X2-D4). Their cohorts can be re-derived from everything else, but not proven complete under the current rule. Show them as they are (a known small undercount: 2.6 % of bundlers on 10-07 launches), or mark that part unknown? This decides only whether Part 2 may write a proof for those rows; it blocks nothing in Part 1.

Before X2: no new questions. Everything in §6 and §7 follows from the code, the measurements and the two decisions already in force:
- Decision 12 decides that cohorts are kept, computed once, trusted, recomputed on repair or rule change, durable when undeterminable, and that unknown never passes a bot cap.
- Decision 13 decides the dev ratio's meaning, identity and state; its lifetime scan stays deferred (U3 in `BACKLOG.md`).

**Settled here from evidence, not product questions:**
- Which bundler definition the reconstruction must match: the one the live path already applies to every token we see born (any block while the token's fills reach the classifier; for pump.fun, the bonding curve). The 3 h cap was a cost cap, not a definition (§3.1, D6).
- Whether to migrate old-rule rows lazily or in bulk: bulk (one pass ≈ 0.2-0.4 TB once, against ~1 TB/day for weeks lazily).
- Unknown shown as "0%" on Trenches chips: an existing frontend choice outside ClickHouse scope (same as Decision 13 point 5).
- Launches in the 08-26 to 09-26 transfers gap: their airdrop bundlers are "cannot be determined", which C7 requires without a product answer. Re-opening Decision 11 (transfers backfill, skipped) would turn them into values; that is Anand's call if he ever wants it.

---

## 12. Rules for working on this issue

- Correctness first (C1, C7). Never skip a re-derivation that a rule change or a repair requires; never publish a cohort value built on a guessed window; never let an unknown pass a bot cap.
- Do not ask Anand to choose an implementation that code, metrics or production can answer. Only §11 goes to him.
- **Production is read-only.**
  - ClickHouse: `kubectl --context franktrench-production-admin -n trenchers exec -i clickhouse-0 -c clickhouse -- clickhouse-client --readonly 1 -q "<SELECT>"` (or `evidence/05-cohorts/chq.sh <file> < sql`). One statement at a time.
  - No data-table read unless it is bounded, `EXPLAIN ESTIMATE` ran first, and it stays under 2 GB / 20 M rows. `pulse.cohorts` (2.94 GiB, `ORDER BY mint`), `pulse.creates` (1.31 GiB), `pulse.graduations`, `pulse.coverage` and `pulse.mint_daily` point reads by `mint` are cheap; a scan of `pulse.cohorts` reading only `anchored` and `sniper_window` is ~4.8 M rows.
  - In `ops.ch_query_shapes_hourly`, never alias a column with its own name.
  - Prometheus: port-forward `svc/monitoring-kube-prometheus-prometheus` (namespace `monitoring`) to a local port (`PQ_PORT`, default 19171), filter `namespace="trenchers"`, stop the port-forward after.
  - Pod logs (`kubectl logs st-indexerd-…`) are allowed for counting; they keep only ~3 hours.
  - Lab: `clickhouse-lab-0`, user `lab_ro`, `pulse.signals_frames` (helper `labq.sh`).
- **Code:** read-only at the deployed image tag (`kubectl … get deploy st-indexerd -o jsonpath='{.spec.template.spec.containers[0].image}'`; `d40111e62` on 2026-10-08; check it, it changes) via `git -C /home/anand/TrenchersAI/solana-terminal show/grep`. Never checkout, pull or modify that repo. Never run cargo. Other sessions' branches (issue 1 `feat/counters-exact*`, issue 3 `feat/phantom-observe*`, `feat/confirm-*`, issue 4 `feat/coverage-*`, `fix/coverage-*`) are read-only from here; `cohort_backfill.rs` is also edited by issue 4 (R2 in `earliest_trade_slot`), so coordinate changes there.
- **Frontend:** `trenchers_fe`, read-only; say which commit you read (`4467d36aa` and `456f26383` were read for this file).
- **Keep this file current:** every new measurement goes into `evidence/05-cohorts/` and this file in the same turn; add post-ship checks to `solved-todo-later.md` when anything ships. Commit in `/home/anand/TrenchersAI/architect` without a Co-Authored-By Claude trailer, and only when asked.

---

## 14. Build: Part 1 (trust the stored cohort) and Part 2 (one-time re-derivation)

**Go from Anand 2026-10-09: "lets do part1 and part2"** (Part 1 = phase 2, Part 2 = phase 4). Build only: branch `feat/cohort-trust-stored` in the clone `~/TrenchersAI/st-wt-cohort-trust`, cut from `origin/dev` at `013970869` (issue 4's `cohort_backfill.rs` changes included). PRs go into `dev` with every flag default off. Merging, promotion and turning flags on stay Anand's hand steps.

### 14.1 Part 1 design (PROPOSED from the code at `origin/dev` `013970869`; line numbers there)

**Code finding that changes §6.1 C1 (MEASURED):**
- The repair hook `terminal/candle_revision::note_committed` only notifies chart rooms in RAM. It carries `(lane, mint, block time)` and no slot, and keeps nothing durable (`candle_revision.rs:196`). It cannot be the durable "re-derive once" mark on its own.
- The read-back SQL does not select `updated_at` (`cohort_backfill.rs:2327`), and `updated_at` compared with a create time needs a slot-to-time conversion (`slot_time.rs`: 400 ms nominal, 380-450 ms measured), which is not exact.
- A drain write from a restored book that still owes its scan stamps the row with its window and a fresh `updated_at` (`cohort_publish`, `:3282`), so "written after the era ended" does NOT prove the row was scanned. §6.1's seal by `updated_at` is therefore unsound. Replaced by the column below.
- `sniper_window = 2` proves the SNIPER set is under the current rule. It does not prove the bundler set: bundlers are unioned, so a window-2 row can still carry members from a pre-09-22/09-23 bundler rule. A rescan cannot remove them either (union). So Part 1 is exactly "skip a rescan that provably adds nothing"; removing old-rule members is Part 2.

**Design:**

| Piece | What |
|---|---|
| Column | migration: `ALTER TABLE pulse.cohorts ADD COLUMN IF NOT EXISTS complete_through_slot UInt64 DEFAULT 0 AFTER sniper_window` (metadata-only, like 0111). Meaning: every launch-era block of this mint at or below this slot is in the row's sets. `0` = not proven (every existing row; any row an older image writes) |
| Write | `cohort_publish` writes `complete_through_slot = live tip - margin` only when the book is anchored or born, does NOT owe a scan (`bundles_stale` false) and was not touched by a repair in its era this process; otherwise `0`. Same in the Redis snapshot export (serde default 0) |
| Trust (pure, unit-tested) | a restored row (read-back or snapshot) is applied WITHOUT `mark_bundles_stale` only when: `anchored = 2`, `sniper_window` = running window, `complete_through_slot >= create_slot + 27,000` (the era end the rescan would read; graduation only shortens it), and the mint is not in this process's era-touched set |
| Repair mark | writer commit arms pass the slot of every repair-lane and boot-band row; per mint, if a row's slot falls in `[create_slot, create_slot + 27,000]`: book loaded → mark stale and era-touched (its next row writes `0`, a rescan follows); book not loaded → bounded queue, the cohort sweep point-reads the row and, if its `complete_through_slot` covers the repaired slot, rewrites it with `0` |
| After a rescan | a settled rescan that found nothing new still rewrites the row once, so it gets its `complete_through_slot` and is trusted on the next load |
| Flag | `COHORT_TRUST_STORED=off|shadow|on`, default `off`. Shadow: decide, still rescan, compare the sets before and after the rescan, count `st_indexer_cohort_trust_total{decision,reason,outcome=same|snipers_changed|bundlers_added}` (this is phase 0's U1 counter). On: trusted rows skip the rescan |
| Era-touch counter | `st_indexer_cohort_era_touched_total{lane,loaded}` (phase 0's U2) |

**Proof before `on`:** 7 days of shadow: `decision=trust, outcome!=same` must be 0 (a non-zero count names the mint in a warn line and blocks `on`).

### 14.1b Part 1 build state (2026-10-10)

- Built on `feat/cohort-trust-stored` @ `fb9dc5a08` (cut from `origin/dev` `013970869`). Task CI `ci/cohort-trust` running; Greptile local review running. No PR yet.
- Final design deltas from §14.1 (from the code): the Redis snapshot format is NOT changed (a snapshot-restored book reaches the trust decision through the same read-back, so a restart still skips its scans; a born book restored from a snapshot writes `0` until reloaded once); the durable rewrite after a repair is queued for loaded books too (a loaded book's own row write can be shed with its eviction rescue) and is versioned at the stored row's `updated_at` + 1 ms so it can never roll back a newer row; trust also requires `anchored = 2` exactly (`CURRENT_RULE`).
- Production state seen 2026-10-10: image `a5d85a8b6` since 10-08 20:57Z (issue 4's R1 floor fix live, MEASURED in `solved-todo-later.md` I4-M01); issue 4 decided 10-10 that `CH_ZERO_EXACT=on` ships with st#3289, which is what phase 3 here waits on.
- Post-ship checks: `solved-todo-later.md` I5-P01..P05.

### 14.2 Part 2 (one-time re-derivation): starts with X2

Open design points, to settle with X2 (read-only, one day) before writing the job:
1. Bundlers under the live rule span the token's whole fed life, so one token's set needs every day it traded, not one day partition. The job must accumulate per mint across days, or read per mint over `[create, graduation]` with the trades-by-token order (0092) not live.
2. Concurrent live writes: the live drain writes the same rows while the job runs (ReplacingMergeTree, last `updated_at` wins), so the job must merge live-tagged members after its own read, not overwrite them.
3. Phantom rows in history: filter slots the chain skipped (§7 phase 4).

### 14.3 X2 result (2026-10-10, read-only; evidence `evidence/05-cohorts/x2-*`, summary `x2-00-SUMMARY.md`)

Run by an agent; key numbers re-checked in `x2-05-derive-cur-1007.txt` (169/184 equal on the capped span without the unpriced arm, 181/184 with it, 183/184 with the post-cap curve blocks). **Process breach (disclosed, `x2-11`):** two skipped-slot counts read 42 M rows (324 MB) each, over the 20 M-row rule (the `trades_unpriced` arm was not partition-bounded). Every other read stayed under 20 M rows / 1 GB; 67 queries, 11.4 GiB in total.

| Question | Answer (MEASURED unless marked) |
|---|---|
| Does a day-partition re-derivation reproduce current-rule rows? | Only over the token's whole fed curve life (not the 27,000-slot cap), with the `trades_unpriced` dust/exotic arm, plus the transfers airdrop arm for DBC: 183 of 184 non-DBC (2,2) rows of 10-07 12:00-13:00 equal; snipers 198/200 |
| How much does it change old-rule rows? | 93 of 195 rows (09-12 12:00-13:00) change: snipers -99/+40, bundlers -417/+1,129 (329 of the removals are post-graduation PumpSwap buyers, 88 DBC airdrop members). **Correction 2026-10-10 (MEASURED code, `registry/mod.rs` `handle_trade` / `cohort_venue_gate`: "pump.fun's PumpSwap era keeps counting"):** the live rule DOES count post-graduation PumpSwap blocks for pump.fun tokens, so those 329 are not old-rule members and a re-derivation must not drop them; the job reads non-DBC tokens through the end of its read and unions when later fills exist |
| U7 (cap vs live rule) | 11 of 3,234 mints (0.34 %) had fed bundle blocks after create + 27,000 on 10-07 (113 blocks, 338 buyers; stored rows hold 277) |
| Cross-day | 4.9 % of mints trade on their curve on more than one UTC day; 0 of the 200 reference rows needed a later day, one sampled mint did (6 members). Per-mint accumulation across days is needed for a small share (ESTIMATE 0.1-1 %) |
| Phantom rows | 0 reference members from skipped slots (81 skipped slots in 12 h of 10-07; 2 phantom curve blocks with buyers, other mints) |
| Cost of the full job | ESTIMATE ~0.37 TiB read once (1.96 B rows), 161 GiB of it on the cold blob disk (speed UNKNOWN); one day of the needed columns is ~4 GB, so the job must read per day in slot chunks |

**Defects found by X2 (not filed):**
- **X2-D1 (fixed in Part 1):** the cohort rule changed in production on 2026-10-10 04:11Z (image `34c733a7b`; commits `0df12da0d` and its train: dust and exotic-quote buys count as snipers, DBC venue scope, side pools excluded) with no change to `anchored` or `sniper_window`. A (2,2) row therefore does not say which rule made it. Part 1 now stamps every proof with `rule_epoch` (migration 0171) and trusts only the running `COHORT_RULE_EPOCH`; a test hashes the rule-defining source so a rule edit cannot ship without a decision on the epoch.
- **X2-D2:** the scan's sniper read (`ch_buys_sql`) has no PumpSwap filter, so a token that migrates in its create slot gains PumpSwap buyers the live path never sees (2 of 200 mints, 12 members). `pulse.trades` stores PumpSwap fills as `venue='pump.fun'`; only `ix_name` tells them apart.
- **X2-D3:** live tagging stops while a book is unloaded, so (2,2) rows are not the full-life rule either; a full-life re-derivation adds members to current rows too.
- **X2-D4 (needs a product answer, see §11):** `pulse.trades_unpriced` keeps 30 days. 3.01 M rows (tokens created 06-12..09-09) can no longer get the dust/exotic arm; 0.57 M more (09-10..09-22) lose it one day per day from now; 0.19 M tokens created before 06-12 have no trades at all. On 10-07 launches that arm is 2.6 % of bundlers and is now part of the sniper rule.
- **X2-D5:** pool-native "creates" (`meteora_damm_v2_native`, `raydium_cpmm_native`) carry launch cohorts with thousands of bundlers; INFERRED: the job must skip them (`a57be969a`: a pool init never anchors a birth).
- **X2-D6:** 6 stored members of one mint have only sell rows in `pulse.trades` (cause UNKNOWN); a pure replace would drop members the live path saw.

**What this changes in Part 2 (PROPOSED):**
1. Span = the token's fed curve life (create to graduation, fed venue only, PumpSwap excluded), not the 3 h cap; per-mint accumulation across days for the multi-day share.
2. Replace, not union (Decision 12 point 3), but keep members the job cannot re-derive from stored data (X2-D6, live tags in blocks missing from `pulse.trades`) only when they are provably live-observed; otherwise the row is not proven.
3. A proof (`complete_through_slot` + `rule_epoch`) is written only where every input of the current rule is still stored: tokens whose curve life lies inside `trades_unpriced` retention. Older tokens get their wrong old-rule members removed but carry no proof until X2-D4 is answered.
4. Skip pool-native creates (X2-D5); filter PumpSwap by `ix_name` (X2-D2, also a scan fix).
5. Read per day in slot chunks under the 2 GB / 20 M rule, or on the testing cluster.

### 14.4 Build state 2026-10-10

| Part | Branch / commit | State |
|---|---|---|
| Part 1 trust the stored cohort (`COHORT_TRUST_STORED`, migration 0171: `complete_through_slot`, `rule_epoch`) | `feat/cohort-trust-stored` @ `0f916412f` (rebased on `origin/dev` `f2e63fa63`) | Greptile local review rounds 1-5: 2/5, 2/5, 0/5, 4/5, **5/5** (every finding fixed: armed scans with `era_gen`, live-skip proof drop, repair version from the stamp counter written AT it, per-mint outstanding marks, retries, rule epoch + rule-source tripwire, grant re-check under the book guard, touched marked before the version, no claim for a touched mint). **PR st#3318 into dev (opened 2026-10-10).** Task CI: fmt+clippy green; one test fixed (gate now 4 statements); `quote_canonical::should_never_evict_an_entry_refreshed_after_it_was_ranked` fails, and fails identically on plain `origin/dev` (baseline task CI run 38035444565, 2026-10-10): pre-existing, not this change; every other test passes. No PR yet |
| Part 2 one-time re-derivation (`COHORT_REDERIVE=off|dry|on`, `cohort_rederive.rs`) | **PR st#3321** (base `feat/cohort-trust-stored`, stacked on #3318) @ `c797cbd20` | Greptile local review 10 rounds to **5/5** (each finding fixed: lint, st-common doc, whole-life by last fill slot, unpriced-absent fallback, ledger-reserved write version, DBC always unioned, live-rule span incl. PumpSwap era, progress marker `REDERIVED_BIT` on the rows instead of a cursor, capped passes, first-visit threshold, plausible getBlocks only + dropped-slot cap, newest-day boundary wait, rollup trust decided before reading it). Task CI (st-indexer + st-common): fmt+clippy green, tests only the pre-existing `quote_canonical` failure; full-workspace runs were killed by 2-core runner shutdowns |

**Part 2 as built (PROPOSED design §14.3, implemented):** per creation day, one read of the day's slot range plus D + 1 for every token (the lane's own predicates with the token list inlined, `GROUP BY mint, slot`), over the fed curve life; skipped slots dropped via one finalized `getBlocks` per day (no list, no write); bundlers replaced when the whole fed life was read (graduated inside the read, or no `mint_daily` day after D + 1), else unioned; snipers replaced; insiders, creator, venue kept; proof + epoch unless touched; never a mint with a loaded book or a row changed since the read; version from the stamp counter, drawn before the touched check. Dry mode: counts deltas and self-checks 5 non-DBC tokens a day against the per-token scan (must be `equal`). ESTIMATE ~0.7 TiB read once.

**Rollout changed (Anand 2026-10-10): both flags ON directly, no shadow week and no dry run.** `COHORT_TRUST_STORED=on` added to the prod + staging st-indexerd manifests in st#3318 (`0cafd24aa`); `COHORT_REDERIVE=on` in st#3321 (`d15900c31`, after merging #3318's branch in, `c652cd637`). Staging is inert (cohort backfill disabled). Consequence stated: with Part 1 on, trusted rows are not rescanned, so the shadow's "would have changed" measurement is not taken for them; Part 2's self-check still runs in `on`. Rollback for either: set the flag `off`. The PR descriptions' rollout sections still describe the staged plan (editing them was refused by the session's permission gate); commits and manifest comments carry the change.

**2026-10-12 update (MEASURED from git and GitHub):** task CI run 38062895859 on Part 2 `7643a6ee9` failed clippy on an unread `CandRow.cts` field (`cohort_rederive.rs:610`, left after the marker/proof split). Fixed in `e15c82bdd`: the field and its `argMax(complete_through_slot)` column were dropped from the candidate read. `dev` (`a026f22bf`) already made `seed_fresh_verdict_for_tests` `#[cfg(test)]`, so no separate dev fix PR is needed and the ci-only allow commit is retired. Merged `origin/dev` into Part 1 (`7a041f405`, clean, highest dev CH migration 0167, no 0171 clash) and Part 1 into Part 2 (`800282ea1`, clean). Task CI started on both heads with no workaround commit. Push + Greptile re-review pending on the CI result.

**2026-10-12 review round (MEASURED: git, GitHub, task CI).** GitHub Greptile had #3318 at 3/5 and #3321 at 1/5 with findings posted after the 10-10 pushes. All fixed, plus nine more from local Greptile rounds (`greptile review -b origin/dev`, rounds 1-12 today: 4, 3, 4, 3, 4, 3, 4, 4, 4, 4, 3, **5/5**; the last round reviewed the final commit only, so the GitHub re-review is the full check):

| # | Finding | Part | Fix |
|---|---|---|---|
| A | pool-init slot hid launch-era repairs | 1 | only a BORN book's create slot can place a repair outside the era |
| B | pruned stamps let the job outrank an in-flight image | 2 | pruned stamps kept by mint hash while the job may write (cap 1 M, watermark past it) |
| E | job kept writing after a step-down | 2 | job stops on `leader::stepped_down`; re-derived rows in their own writer buffer, aborted unsent after a step-down |
| F | in-SQL `SETTINGS` on >8 KiB statements (Code 164 on the POST path): every day would fail | 2 | guard as URL options (`trade_backfill::guarded_query`) |
| G | replayed CREATE restored a cleared proof | 1 | birth proof only on the first create with no prior loss |
| H | buys before the CREATE ignored | 1 | `pre_anchor_txs` counter withholds the birth proof |
| I | transfer repairs never withdraw a proof (no lane tag) | 1 | DBC-family rows never carry a proof (writer + restore) |
| J | trusted restore erased a sniper added during the read | 1 | `CohortToken` (book epoch, membership gen, era gen, pre-anchor count) taken before the read; the grant needs exactly the restore's own change |
| K | scan bounded at an early graduation proved the whole era | 1 | `Cohort::covers_era` / `ScanArm::may_prove` |
| L | repair after the job read a row left the done marker | 2 | job-scoped repair log (skip mints repaired after the day read began); a repair rewrite resets a MARKED row; while the job runs, repairs inside its 600,000-slot read span count |
| M | trade-only replace dropped transfer-backed bundlers (hot transfer lane) | 2 | a token with a plain transfer in its era keeps its stored bundlers (union) |
| N | done marker under non-default membership settings | 2 | job inert unless `rule_config_default()` |
| O | job's own pruned reservation blocked its retry | 2 | a retained stamp at or below `own_prev` is the caller's own |

Also: unread `cts` field (clippy) removed; `dev` merged into both (clean; dev's unused-helper lint was already fixed on dev, so no separate PR); PR descriptions' Rollout sections rewritten to "on directly" (GraphQL `updatePullRequest`, since `gh pr edit` fails on Projects classic). Rule-source hash for Part 2 now `0x17b017634a7a187c` (guard parameter removed from `blocks_sql`/`buys_sql`, no rule change, epoch kept). Task CI: Part 1 `4d095c45c` green (lint + all st-indexer/st-common tests, the old `quote_canonical` failure is gone on current dev); Part 2 runs at `1003abf65`. Part 1 pushed `4d095c45c`; Part 2 push after its CI.

~~Rollout order (hand steps for Anand):~~ merge Part 1 (PR into dev) -> promote -> 0171 applies at boot -> `COHORT_TRUST_STORED=shadow` 7 days (I5-P03 = 0) -> merge Part 2 -> `COHORT_REDERIVE=dry` with `_FROM`/`_TO` = 3 days (I5-R01) -> `on` (all days) -> `COHORT_TRUST_STORED=on`.

## 13. History

- **2026-10-05, workload map §3F** (`../evidence/2026-10-05-step1b/cohorts/`): bundle scan FIX UPSTREAM (69 % re-scan a stored cohort; 95 % for tokens older than 7 days; repeats return the same block count 8,174/8,185 and 1,211/1,214); raw birth probe FIX UPSTREAM "because `CH_ZERO_AUTHORITATIVE=0`"; read-back KEEP; transfers arm REMOVE until complete; dev fast lane and sweep PRECOMPUTE; non-birth list FIX UPSTREAM; dev tokens list KEEP; insider guard FIX UPSTREAM (2.6 % useful). Evictions then: ~243,000 a day.
- **2026-10-06, Decisions 12 and 13 in force** (`redesign/DECISIONS.md`); Decision 13's lifetime scan deferred as BACKLOG U3; Decision 11 (transfers backfill) skipped.
- **2026-10-07, issue 4:** the raw birth scan is not caused by the zero flag (unanchored tokens and the D1 floor); R2 exact zero designed for it.
- **2026-10-08, this issue (read-only research):**
  - Re-measured on 10-07 and after the `d40111e62` deploy: the five families read ~7.67 TB/day (bundle rescans 2.76 TB, up from 1.71 TB).
  - **Corrected:** evictions did not go away; an emergency eviction storm (10-07 09:00 to the 10-08 11:11 restart) drove repeat restores. Even without evictions, ~880 distinct old tokens an hour are restored through adoption.
  - **New:** the rescan changes a current-rule row 1 time in 734 but changes old-rule rows often; 94 % of stored rows are old-rule. This splits the waste (rescanning current rows) from real one-time work (the rule migration), which Decision 12 wants done once and by replacement.
  - **New:** bundlers are not a launch-window-only fact under the live rule (D6), so "replace" needs a re-derivation over the live rule's span.
  - **New:** dev lifetime still on (D9); RC17's root cause is the replacing `pulse.creates` key (D8); the non-birth list is frozen at 965 rows; unresolvable creators down to 435.
  - Plan in six phases (0-5); no new product decisions.
- **2026-10-08 19:05Z review** (`31-…`): image still `d40111e62`; promotion st#3249 open, so issue 4's `CH_ZERO_EXACT` shadow has not started in production (phase 3 waits on its 7 clean days after the promotion). U14 answered (dev and cohort lanes are leader-only). Issue 3 decided 10-09 not to build steps 5-6, so phase 4 now filters skipped slots itself (`getBlocks` per day) instead of waiting for a history clean-up; new U15 (cohort tags from phantom fills).
- **2026-10-28, issue 16 filed:** steady-state `cohort_backfill`/`cohort_birth` reads after the sweep (6-18 TB/day) filed as `16-cohort-steady-reads.md` (TRE-8436), then closed as a duplicate of the existing follow-up TRE-8136 (`05-redesign-under-0.5tb.md`), whose steps landed 10-27/28 (10-28 pace ~1.1 TB/day). Invariants: cohort membership and dev ratio exactly as defined here; bot unknown-block stays OFF; insiders untouched.
