# Issue 14 · Insider graph: walks repeated after every restart, and a "funder" that drifts for busy wallets
**Linear:** [TRE-7536](https://linear.app/trenchersai/issue/TRE-7536) (related: TRE-6288 issue 5, TRE-7416 issue 11)

**Status:** RESEARCH DONE 2026-10-21 (read-only). Nothing built, nothing changed in production. Discussion mode: no code, PRs or infrastructure changes until Anand says go for a phase.
**Owner:** Anand · **Opened:** 2026-10-21
**This file is self-contained.** Evidence: `evidence/14-insider-graph/` (start at `00-INDEX.md`; code map in `30-code-references.md`). §11 holds the rules.

**Labels:**
- **MEASURED:** a production number with its query, or code with file:line (`ig` = `insider_graph.rs`, `rec` = `insider_reconciler.rs`, `hl` = `holder_ledger.rs`).
- **INFERRED:** follows from measured facts or code, but not checked directly.
- **ESTIMATE:** arithmetic on measured rates.
- **PROPOSED:** a recommended design.
- **UNKNOWN:** not established; §9 says how to settle it.

**Scope note.** This is a **Helius RPC** cost (plus one correctness defect), not a ClickHouse read cost. Issue 5 researched the insider ClickHouse reads (~0.05 TB/day), kept them as they are, and built nothing for insiders (MEASURED: its cleanup copies `insiders` unchanged).

**Deployed:** st-indexerd `98d9c5dac` (10-21). No `INSIDER_*` or `ST_INSIDER_SHAPE_RULE` env var is set, so production runs every default.

---

## 1. The problem in plain words

The insider graph traces who funded a token's creator, its snipers and its top holders.
- It spends **~280 K Helius credits a day** (10-20): 169 K `getSignaturesForAddress` and 111 K `getTransaction`. That is about 5 % of the ~5.4 M credits a day, ~$1.40 a day at the code's $5 per million.
- It does ~56 K mint walks a day, almost all `complete`.

Three findings:
1. **Half of the walks re-learn what is already stored.** Of the 70,572 `wallet_links` rows written on 10-20:
   - 37,581 (53 %) were for wallets already in the table;
   - 19,758 (28 % of all writes) were **identical**, same funder and same amount.

   The in-memory funder cache never expires, but after a restart only the newest 50 K of the stored rows are loaded back (~6 restarts in 48 h). Creator walks skip that cache entirely (a 6 h, RAM-only cache). Nothing reads `wallet_links` before walking.
2. **The "funder" of a busy wallet is not its real funder.** A walk reads at most 2 pages of signatures and takes the fee payer of the oldest one it reaches. For a wallet with more than ~2,000 signatures that is not the first transaction, and it moves forward over time: **7,853 stored funders changed on 10-20.** The value feeds the Top Traders funder column and the creator's "funded by".
3. **The walk barely decides insiders any more.**
   - The shape rule (no RPC) owns the published insider set: 445,860 wallets were shape-only on 10-20, against 16,862 found by both and 8,988 by the walk only.
   - The walk's set is merged in only for tokens this process did not see born.
   - What the walk alone still feeds is the creator intel (funded-by, wallet age) and the Top Traders funder columns.

---

## 2. Live metrics (MEASURED)

### 2.1 Helius credits by lane, 1 day to 10-21 00:00 (`02-prom-1d.txt`, `03-prom-totals.txt`)

| Lane | Credits |
|---|---:|
| `wt_walk` (getTransactionsForAddress) | **2.50 M** |
| `transfers_backfill` | 0.46 M |
| `holder_book` (gPAv2 + getSlot) | 0.61 M |
| **`insider_graph`** (getSignaturesForAddress 169 K + getTransaction 111 K) | **0.28 M** |
| `alt_fleetd`, `st-api`, `deposit_ledger`, `st-botd`, `cohort_backfill`, others | the rest |
| **All lanes** | **5.41 M** (billed `helius_credits_used` 5.59 M) |

Insider-graph credits per day, 10-08 → 10-20: 221 K, 272 K, 258 K, 297 K, 264 K, 346 K, 278 K, 240 K, 254 K, 294 K, 211 K, 198 K, 247 K.

### 2.2 Walks and rules (`02-prom-1d.txt`)

| Counter (1 day) | Value |
|---|---:|
| `insider_graph_walks_total{complete}` | 56,486 (10-14 → 10-20: 48.9-59.0 K a day) |
| `insider_graph_walks_total{incomplete}` | 3 |
| `insider_rule_wallets_total{shape_only / both / legacy_only}` | 445,860 / 16,862 / 8,988 |
| `insider_shape_total{tx_applied / set_changed / cap_hit}` | 25,977,709 / 217,338 / 58,151 |
| `cohort_insider_blank_total{resolved / guarded / held_back}` | 5,342 / 2,571 / 37 |

### 2.3 What the walks wrote, 10-20 (`04-wallet-links.txt`)

`pulse.wallet_links` holds 4,650,193 rows for 3,648,219 wallets (06-12 → now). Rows written per day: 30.8 K-70.6 K.

| Rows written 10-20 | Wallet already stored | Same funder | Funder changed | Identical (funder and amount) |
|---:|---:|---:|---:|---:|
| 70,572 | **37,581 (53 %)** | 29,728 | **7,853** | **19,758 (28 %)** |

Also (code map): ~64.75 K rows were written against 110.9 K `getTransaction`, so ~46 K wallet walks produced no row (no funder found, or an unchanged creator walk).

---

## 3. How it works today (MEASURED; lines in `30-code-references.md`)

- **Trigger:**
  - `start_insider_reconciler` sweeps the visible window every 30 s (`rec:98`, `:323-331`).
  - A mint is walked when its card has no insider %, its creator intel is missing, or its book is not yet classified (`rec:93`, `:359`).
  - Limits: each mint at most once per 600 s, at most 30 mints per sweep, with backoff for stuck mints; no credit budget. The ceiling is ~86 K mint walks a day; production ran ~65 % of it.
- **One mint walk** (`compute_insider_set`, `ig:454`): the creator, each sniper and the top 10 holders. For each wallet not in the cache it reads 1-2 `getSignaturesForAddress` pages (cap 2, `ig:81-108`), then one `getTransaction` of the oldest signature reached (`ig:1296`, `:1476`).
  - It learns the **funder = that transaction's fee payer**.
  - It writes `funded_lamports` / `funded_at` only when the balance went from 0 *and* the walk reached the wallet's first transaction.
  - Output: `pulse.wallet_links` (`ig:1096-1127`).
- **Caches:**
  - The funder cache is in RAM and never expires (`ig:76`, `:994`). At boot only the newest 50 K stored rows are loaded back (`rec:112-156`).
  - Creator walks check only a 6 h, 10 K-entry RAM creator cache (`ig:1034`), so a creator still in the sweep is re-walked every 6 h and after every restart, writing nothing (`ig:1065`).
  - Nothing reads `wallet_links` before a walk; the only read is after, to decide whether to write.
- **Consumers:**
  - The shape rule owns the published insider set. The walk's set is recorded beside it (`registry/mod.rs:26256-26263`, `hl:5318-5360`) and merged only for mints not seen born (`hl:5478`, `:5503`).
  - The walk alone feeds `creator_funded_by`, the creator wallet age, and the Top Traders funder and funded-SOL columns (`terminal/traders.rs:1772`).
  - `dev_funded_subset` (`ig:590`) has no caller.
- **The code's own note on caching forever:** "a deliberate trade, not a fact" (`ig:44-52`), because of the 2-page cap.

---

## 4. What must stay exact (invariants)

1. A funder shown to users or bots is the wallet's real first funder. If the walk could not reach the first transaction, it says **unknown**, never a later fee payer.
2. The published insider set is unchanged by anything here (the shape rule owns it).
3. A wallet already resolved to its real first funder is never walked again: on chain that answer cannot change.

---

## 5. Options, ranked

### 5.1 Phase 1: store whether the funder is final, and stop re-walking final wallets (PROPOSED)

- Add to the stored link whether the walk **reached the wallet's first transaction** (`final`) or stopped at the page cap (`capped`).
- Before walking a sweep's wallets, look them up: one batched `wallet_links` read of `wallet IN (…)` per sweep (≤ 30 mints × ~12 wallets). A cheap point read; `wallet_links` is ordered by wallet. Or warm-load only the `final` set at boot, if memory allows (U2).
- Never re-walk a `final` wallet. Use the same lookup for creator walks.
- **Saving (ESTIMATE):**
  - At least the 28 % identical re-walks.
  - Most of the 53 % already-stored wallets, i.e. those that are `final`.
  - Most of the creator re-walks.
  - Roughly 40-55 % of the lane: **~280 K → ~130-170 K credits/day** (~$0.6-0.8/day saved).

### 5.2 Phase 2: show "unknown" for capped wallets (PROPOSED; correctness)

- A `capped` wallet's funder is not shown as a funder (Top Traders column, creator "funded by"). It is marked unknown.
- Optionally, deepen the walk for creators only: they are few, and their funder matters most.
- Fixes invariant 1. Stops the 7,853 changed rows a day.

### 5.3 Phase 3: walk only what still has a consumer (PROPOSED, after 5.1)

- The sniper and top-holder walks matter only for tokens not seen born (the merge) and for the Top Traders funder column.
- For tokens seen born, walk only the creator; resolve Top Traders funders on demand, cached by issue 11's funders cache.
- **Saving (ESTIMATE):** most of what remains. Needs U3 first.

### 5.4 Not recommended

- **Raise the page cap for every wallet:** more credits. Do it for creators only (5.2).
- **Drop the walk entirely:** the creator intel and the funders column still need it.

---

## 6. The plan, in phases (PROPOSED)

| Phase | What | Depends on |
|---|---|---|
| 1 | `final`/`capped` stored with each link; batched lookup before walking; no re-walk of `final`; creators through the same lookup | U2 |
| 2 | `capped` funders shown as unknown; deeper walk for creators | phase 1 |
| 3 | Walk snipers and top holders only where the merge or the funders column needs them | phase 1, U3, issue 11 phase 2 |

---

## 7. Expected effect (ESTIMATE)

| | 10-20 | After 1 | After 3 |
|---|---:|---:|---:|
| `insider_graph` credits/day | ~280 K | ~130-170 K | ~50-80 K |
| Stored funders changing per day | 7,853 | 7,853 | 0 (after phase 2) |

In money this is small (~$1/day). The correctness fix (phase 2) is the more important part. **For Helius cost, `wt_walk` at 2.5 M credits/day (~$12.5/day) is the lane that matters** (U4).

---

## 8. Defects found (to be filed in `architect/redesign/FINDINGS.md` only when Anand says)

- **N1.** The funder of a wallet with more than ~2,000 signatures is a later fee payer, not its funder, and it changes over time (7,853 changed rows on 10-20). Shown in Top Traders and the creator intel.
- **N2.** Restarts drop all but 50 K of ~3.65 M known funders; known wallets are walked again (53 % of the rows written on 10-20).
- **N3.** Creator walks bypass the funder cache and re-walk every 6 h and after each restart, writing nothing.
- **N4.** `dev_funded_subset` has no caller.
- **N5.** No metrics for cache hits vs walks, walks that change nothing, or walks per mint by reason.

---

## 9. Unknowns and how each is settled

| # | Unknown | Settled by |
|---|---|---|
| U1 | Share of stored links that are `final` (reached the first transaction) vs `capped` | Not stored today. Estimate from `funded_lamports > 0` (written only when the first transaction was reached) per wallet; then phase 1 stores it |
| U2 | Memory to warm-load the `final` set at boot (~3.65 M wallets) | ESTIMATE ~0.4 GB for all; likely too much for st-indexerd. The batched lookup per sweep avoids it |
| U3 | Which walks feed a consumer: tokens not seen born (merge) vs Top Traders funders vs nothing | Per-reason walk counters (N5), then a day of counts |
| U4 | What `wt_walk` spends 2.5 M credits/day on | A separate issue (wallet-tracker walks) |

---

## 10. Product decisions (genuine, for Anand)

- **D1 (wording only).** How an unknown funder looks in Top Traders and creator intel ("unknown", or blank). Showing a wrong funder is not an option (C1).

---

## 11. Rules for working on this issue

- Correctness first (C1). Never show a funder the walk could not prove. The published insider set must not change.
- **Production is read-only:**
  - ClickHouse: `evidence/14-insider-graph/chq.sh <file> < sql`, or `kubectl --context franktrench-production-admin -n trenchers exec -i clickhouse-0 -c clickhouse -- clickhouse-client --readonly 1 -q "<SELECT>"`.
  - Every data-table read is bounded, with `EXPLAIN ESTIMATE` first, under 2 GB / 20 M rows.
- **Helius:** no new RPC calls from this session. Measure from Prometheus (`helius_credits_estimated_total{lane}`), port-forward `svc/monitoring-kube-prometheus-prometheus` to 19171, `evidence/14-insider-graph/pq.sh`, stop the port-forward after.
- Code: read-only via `git -C /home/anand/TrenchersAI/solana-terminal show/grep`, or `gh api …/contents?ref=` when the sha is not local. Never checkout, pull, fetch or modify that repo, and never `cd` into it inside a command that writes files. Never run cargo.
- Never read or print secrets.
- Keep this file and the evidence folder current in the same turn. Commit in `/home/anand/TrenchersAI/architect`, no Co-Authored-By Claude trailer.

---

## 12. History

- 2026-10-21: research (read-only).
  - Helius credits by lane and the walk counters measured; the 10-20 `wallet_links` writes compared with what was already stored.
  - The code map was written by a sub-agent; it explains the measured re-walks (50 K warm-load, creator cache bypass) and the drifting funders (2-page cap).
  - Issue 5's session confirmed that it built nothing for insiders.
