# Redesign decisions

Answers from Anand to the questions in `../workload-map.md` §6, with their rationale and what each one changes. This file is input to every later step of `../01-redesign-plan.md`. A decision here outranks a verdict or forecast written before it.

**Standing rule (Anand, 2026-10-05), applies to every decision below and to all later steps:**

> Do not trade away correctness merely to reduce ClickHouse reads. Preserve the product requirement → identify why the current implementation is expensive → redesign the computation and state → organize the data appropriately → write the query for that organization → benchmark it.

## Current requirements (in force)

| # | Topic | Status | Requirement in one line |
|---|---|---|---|
| R1 | Counters | **IN FORCE (2026-10-05, supersedes D1, D1a, D1b, D1c)** | The counter must be correct for the product. The exact required counter must be made cheap; the cost is not removed by accepting errors, disabling, sampling or weakening |
| R2 | Global Fees Paid | **IN FORCE (2026-10-05, supersedes D2, D2a to D2f)** | Exact fee tracking from the point the new system becomes authoritative. No historical backfill in this redesign unless evidence shows the product needs it. A tracked value is never mistaken for a lifetime value |
| R3 | Existing (inflated) fee values | **IN FORCE (2026-10-05, replaces question 3)** | Existing fee values cannot be blindly trusted as the authoritative source. The new fee state must be correct, durable, and correctable in either direction |
| R4 | Bots using the fee floor | **IN FORCE (2026-10-05, replaces question 4)** | Bots must receive a trustworthy fee value and must never make a buy decision on a silently incorrect or misleading fee total |
| Q-W | On-screen wording for a tracked (not lifetime) fee total | **DEFERRED (Anand, 2026-10-05)** | Not ClickHouse scope. The data carries coverage on the wire; how the UI words it is a later frontend decision |
| P3 | Fee counted per fill or per transaction | **DECIDED (Anand, 2026-10-05): keep the current definition** | Per trade event (per fill), as built today: a transaction with several fills adds its fee per fill |
| U1, U2 | Start the two no-schema units from `R3-R4-fee-state-and-bots.md` §8 | **APPROVED, DEFERRED (Anand, 2026-10-05): recorded in `BACKLOG.md`, to start later** | U1 bot gate outcome metric (unknown / below / pass); U2 build check that keeps ClickHouse and indexer HTTP off the bot's dependency tree |
| C1 to C7 | Common requirements | **IN FORCE (2026-10-05)** | See below |
| 5 to 28 | Remaining questions in `../workload-map.md` §6 | **being decided one at a time (from 2026-10-05)**; see "Decisions on questions 5 to 28" below | Questions 1 to 4 are now requirements R1 to R4 |
| Dec-5 | Quote-asset cards: deep pool history or live-only | **IN FORCE (approved by Anand 2026-10-10, option A; was skipped 2026-10-06)** | Live-only from first sighting: no pool probe, no pool walk, no walk request at adoption; gap repair and catch-up fills kept; coverage stated as tracked since first sighting, never "preparing" |
| Q11 | Transfers backfill: finish the historical window? | **SKIPPED by Anand 2026-10-06** (not investigated) | |
| Dec-12 | Launch cohorts for tokens not seen born | **IN FORCE (approved by Anand 2026-10-06)** | Keep them (bots depend on them); compute once per token and rule version, trust the stored cohort, recompute only when launch-window rows or the rule change; durable "cannot be determined"; unknown never passes a bot cap silently |
| Dec-13 | Dev ratio: is the window count enough | **IN FORCE (points 1 to 5 approved by Anand 2026-10-06); one-time lifetime scan DEFERRED to `BACKLOG.md` U3** | Yes, as a labelled "tracked since" lower bound; fix which wallet counts as the dev; keep the count as per-creator state updated on create and graduation; stop the lifetime chain fill (Helius refuses it, 0 fills in 7 days) |
| Dec-14 | All-time high (ATH) for older tokens | **PROPOSED 2026-10-06, awaiting approval** | ATH with coverage (complete / since a date / unknown); one bounded one-time fold for tokens with stored history, no lazy per-token scans; correctable at (token, day) grain; bot ATH gates wait instead of passing on a tracked or unknown ATH |

**How these are to be met.** Anand, 2026-10-05: "We were prescribing too much of the implementation ourselves." The implementation is to be determined from the actual code, schema, workload and metrics, not chosen by asking. Only genuine product or business decisions that cannot be determined technically go back to Anand. The analysis that answers R1 and R2 is `R1-R2-counters-and-fees.md` (this folder); it is the input to the schema and query redesign.

### R1 · Counters

- The counter must be **correct** for the product.
- The current verification cost (about 26 TB/day) may **not** be solved by accepting counter errors, disabling verification, sampling verification, or weakening the correctness requirement.
- Determine how to make the **exact required counter cheap**.
- The system should not repeatedly scan a token's entire trade history when there is a better way to maintain or verify the required state.
- To be determined from the actual architecture, not prescribed: the appropriate source of truth, the handling of live and unfinalized data, corrections, durability, and reconciliation.

### R2 · Global Fees Paid

- No historical fee backfill as part of this redesign, unless the evidence shows the product genuinely requires it.
- **Exact fee tracking from the point the new system becomes authoritative.**
- Existing tokens must have a meaningful tracked state.
- The product, the interface and the bots must **never mistake a tracked value for a complete lifetime value**.
- To be determined: the best way to establish, maintain, correct, persist and query that state.
- Do not assume a new table is necessary. Inspect the existing token, state and card models first.

### R3 · Existing fee values (the "inflated cards")

Anand's statement of the problem: 76,901 token cards currently hold fee values higher than the underlying data supports, about 711 SOL in total. (Evidence note, 2026-10-05: in 52 of 52 sampled *recent* cases this was a measurement artefact of the check reading ClickHouse a few seconds behind the card; whether the September observations contain real inflation is unknown. The requirement below holds either way.)

- Existing fee values cannot be blindly trusted as the authoritative source.
- The new fee state must be **correct, durable, and capable of being corrected in either direction**.
- No repair mechanism is assumed. To be determined from the architecture and evidence: how the current state transitions to the new authoritative state; what the source of truth is; whether correction can be incremental rather than a repeated full-history scan; whether the existing token or state table can be reused; how corrections and retractions work once live; behaviour after restart or partial failure; the cheapest architecture that preserves exactness.
- Not acceptable: setting values to zero, carrying them forward blindly, or creating a new table without analysis.
- Desired outcome: a trustworthy fee state the application and bots can safely consume, with a cheap and durable mechanism for maintaining and correcting it.

### R4 · Bots using the fee floor

Anand's statement of the problem: 13 live bots use the fee total in their buy decision; after a token card is reloaded the value can be understated, which can make a bot wrongly block a buy.

- Bots must receive a **trustworthy** fee value and must **never make a buy decision based on a silently incorrect or misleading fee total**.
- To be determined from the actual system: what state the bot should consume; what happens when the fee state is unavailable, stale or being reconciled; how `0`, a valid tracked value and an unknown value are distinguished; how quickly the value must be correct after a new trade; how restarts, corrections and retractions affect the bot-facing value; whether the bot reads ClickHouse or a lower-latency state layer; how the decision path is guaranteed never to trigger an expensive ClickHouse scan.
- Not assumed: "block the buy for unknown" or "allow the buy with the last value". The safest and most efficient behaviour is to be determined, with trade-offs explained.

**R3 and R4 are one connected problem:** correct fee state → durable authoritative state → cheap, low-latency access → reliable bot decision. The design optimizes the whole path, not only the ClickHouse query. The analysis is `R3-R4-fee-state-and-bots.md` (this folder), building on `R1-R2-counters-and-fees.md`.

### Common requirements (both problems, and the rest of the redesign)

1. **C1 · Correctness is non-negotiable.** Accuracy is not traded for fewer ClickHouse reads.
2. **C2 · Optimize the work, not just the SQL.** Ask whether the computation should happen at ingestion, be maintained as state, be aggregated, cached, moved out of ClickHouse, or queried differently.
3. **C3 · Optimize schema and queries together.** A query tuned against the existing schema is not the final solution. Determine the physical data organization that naturally serves the required workload.
4. **C4 · Avoid unnecessary new tables.** Reuse or redesign existing structures where possible. A new table only when the workload and physical-storage analysis justify it.
5. **C5 · Handle corrections and failures.** Restarts, duplicate and phantom data, corrections, retractions and recovery, without falling back to expensive full historical rebuilds.
6. **C6 · Use the existing metrics heavily.** Query-family costs, bytes read, rows read and returned, latency, parts, merges, disk busy, killed queries: to prove where the current design is wasteful and whether the proposed design improves it.
7. **C7 · Preserve product semantics.** Never present an incomplete or partial value as a complete lifetime value. Never silently weaken a correctness requirement.

### The chain the analysis follows

```text
Current requirement → current workload → why the current computation is expensive
→ what state actually needs to exist → best physical data organization
→ best query / access pattern → best ingestion, update and reconciliation strategy
→ benchmark against the current system
```

Per problem the analysis must: explain the current architecture and why it is expensive; identify unnecessary work; identify what must remain exact; propose the best data model, the best ClickHouse physical organization and the best query pattern; say whether an existing table can be reused; list any genuinely unresolved product decisions; and quantify the expected improvement from the existing metrics.

---

## Decisions on questions 5 to 28

Method (Anand, 2026-10-05): one question at a time, in order; each is investigated from code, schema, workload and metrics; the agent recommends; Anand approves before the next. Each entry records decision, evidence, current and recommended behaviour, why, impact, and whether schema, query or upstream change. Status is PROPOSED until approved, then IN FORCE. Nothing here is built.

### Decision 5 · Quote-asset cards (mSOL, jupSOL, xStocks and similar): deep pool history or live-only

**Status:** IN FORCE, approved by Anand 2026-10-10 ("yes go with A, delete it end to end"), after issue 4 measured the walk never started (0 since 09-30) and the pool probe still cost 38-72 reads/hour, ~half timing out, with the R4 gate on. Skipped 2026-10-06; proposed 2026-10-05. Evidence: `../evidence/2026-10-05-decisions/q05-quote-assets/README.txt`, `../evidence/2026-10-05-A1/coverage/`.

**The question restated.** These are established assets (543 mints in 7 days) that Trenchers adopts as cards when one of their own pools trades, so tokens quoted in them get a market. The question assumed "deep history" was being delivered at a cost. It is not: the cost is paid and nothing is delivered. The real question is whether any consumer needs these cards' trade history from before we first saw them.

**Current behaviour (MEASURED).**
- Adoption (`registry/mod.rs:20497`) builds a shell card and asks for a history walk of its primary pool (`QUOTE_ASSET_BACKFILL_MODE` unset → `primary_pool`). A card evicted and re-adopted asks again: 905 requests a day for ~380 mints.
- Before each walk decision the sweep runs the pool probe on `pulse.trades`: 43.7 M rows and 2.76 GB per call. 21.5 TB since it shipped on 09-30; 6.06 TB and 498 killed queries on 10-04; 4.48 TB and 453 killed on 10-05 by 14:00 UTC. It is the largest single source of killed queries after the counter verify.
- **No pool walk has ever started** (`walk_pool_address` 0 in 7 days): the legacy scheduler runs one walk at a time and the slot is always taken (`trade_backfill.rs:12088`). Each pair returns the same answer on every call.
- If walks did start, the default budget is 30,000 Helius credits per card per day (`quote_asset_backfill.rs:248`), a ceiling of ~16 M credits a day over 543 cards (ESTIMATE).
- The cards already hold history from when we first saw them: median first stored day 2026-09-06, p10 2026-06-21, median 10 trading days, 3.3 M trades in `pulse.mint_daily`.
- Gap heal and chain catch-up write ~15,000 primary-pool fills a day for these cards (`fill_written`); that is live-era repair, not deep history.

**Who consumes it (MEASURED, 7 days, reads touching the 543 mints).** Background work: ~21 TB. Everything interactive (users, pre-warmed rooms and canary together): ~0.13 TB. User chart history loads (`chart_1m`): 253 calls on 45 mints, ~36 a day. Tape pages: 11 calls. Top traders: 6. Bots cannot enter these cards: adoption sets `seen_create = false` and `migration_witnessed = false`, and both entry kinds need one of them.

**Recommended behaviour.**
1. **Live-only from first sighting.** A quote-asset card's history is what we have stored since we first saw it trade, plus live fills. No pool probe, no pool walk, no history walk request at adoption or re-adoption.
2. **Live-era gap repair stays.** Gap heal and catch-up keep writing primary-pool fills, so the tracked period has no holes (R1, C5).
3. **The coverage is explicit.** Counters, fees and charts of these cards are "tracked since first sighting", never lifetime (R2, C7). This is the same rule as P2 and needs no separate wording decision here.

**Why.** Nothing consumes pre-sighting history: bots cannot enter, user demand is ~36 chart history loads a day, and the deep walk has delivered nothing for a week without any consumer noticing (no metric, alert or reader depends on `walk_pool_birth_reached`). The cost is real and growing: 4 to 6 TB/day, about 450 to 500 killed queries a day, disk time on the serving node, and a latent RPC bill if the scheduler fuse ever opens. Historical charts of mSOL or xStocks are available on every other venue; they are not what Trenchers trades.

**Why not the existing `skip` switch as it is.** `skip` refuses every walker's fills for these cards, including gap heal and catch-up (`quote_asset_backfill.rs:353`, called from `gap_heal.rs:2682`, `:5906`, `chain_catchup.rs:2771` and others). Turning it on would leave holes in the tracked period and make counters and candles wrong after any outage. The change needed is narrow: "request no deep walk and run no pool probe" without "refuse repair fills".

**Implementation direction.** Upstream change in the indexer only:
- adoption requests no walk for a quote-asset card;
- the sweep runs no pool probe for it;
- repair writers keep the primary-pool admit rule;
- the pool-walk code path can then be removed.

No schema change. No new query. The pool probe query is removed entirely.

**Expected impact (ESTIMATE from measured rates).**

| | Today | After |
|---|---:|---:|
| Pool probe reads | 4 to 6 TB/day, rising | 0 |
| Killed queries | ~450 to 500/day | 0 from this family |
| Helius credits | 0 now; up to ~16 M/day if walks start | 0 |
| Correctness | gap repair kept; deep history never arrives | same gap repair; coverage stated as tracked |
| Schema / query / upstream | | none / pool probe removed / indexer change |

**Remaining dependencies (recorded, not decided here).**
- Re-adoption after eviction (cause T2) also re-runs other rediscovery lanes on these cards: counter verify 2.3 TB, exec fee 1.1 TB, ATH seed 0.25 TB, cohort lanes 0.2 TB, creates and graduations lookups ~35,000 calls over 7 days. These are covered by R1 to R4 and by `../workload-map.md` §6 questions 12 (cohorts), 14 (ATH) and 22 (migrated column). Adoption marks these cards `phase = Migrated, migration_anchored = false`, which feeds the migration-anchor loop of question 22.
- Rows written before the side-pool fix of #2819 may include side-pool prices for some of these mints. The number is UNKNOWN. The test is one bounded read per mint of `pool != primary` on `pulse.trades`. It belongs to the canonical-store cleanup (R1-R2 §4), not to this decision.

### Question 11 · Transfers backfill

**Status:** SKIPPED by Anand 2026-10-06. Not investigated. Step 1 facts stand (`../workload-map.md` §3E).

### Decision 12 · Launch cohorts (snipers, bundlers, insiders) for tokens not seen born

**Status:** IN FORCE, approved by Anand 2026-10-06. Evidence: `../evidence/2026-10-06-decisions/q12-cohorts-old-tokens/README.txt`, `../evidence/2026-10-05-step1b/cohorts/`.

**The question restated.** It assumed the cost is rebuilding cohorts for old tokens nobody needs. Both halves are wrong.
- **Most of the cost is not reconstruction. It is re-scanning cohorts already stored.** `pulse.cohorts` holds a cohort for about every token (4.56 M rows against 4.41 M creates). Of the day's scans, 9,621 tokens (1.31 TB) already had a stored cohort and were re-scanned because a restore marks the bundler set stale (RC14). Genuine first-time reconstructions were 2,038 tokens (42 GB of bundle scans plus 1,448 birth probes).
- **Bots do need these cohorts.** 51 of 505 live running bots gate on a cohort, and one in nine migration frames is on a card whose live flags were wiped by a reload. Those cards carry a stored cohort (931 of 936 sampled), so the value reaching the bot comes from exactly this path.

**Current behaviour (MEASURED).**
- **What a cohort is.** Membership is who sniped, bundled or was an insider at launch. It is a fact about the launch window and does not change once the window is closed (the module doc says so: `cohort_backfill.rs:1-40`). The held percentage is live, computed from in-memory balances.
- **Re-scans.** A restore marks the stored bundler set stale and re-scans a launch window that closed days or weeks ago. 95 % of scans are for tokens older than 7 days. The result repeats 99.7 % of the time (8,174 of 8,185 same day; 1,211 of 1,214 next day).
- **Never settles.** 1,197 tokens with no create row are re-scanned every 10 minutes (342 GB/day).
- **Union merge.** The stored set is merged with each re-scan as a union and is never lowered. In a sample of 97 restores, the re-scan found fewer bundlers 45 times, the same 44 times and more 8 times (stored 2,294 against re-scan 10 in one case). The sniper rule changed on 2026-10-03 (window 5 → 2). So members found under an older rule stay for ever. Which set is right is UNKNOWN.
- **Unknown skips the bot gate.** An unknown cohort skips the bot's cap (`bot_decision.rs:1090`, "not reconciled yet"), and the buy proceeds without the check. Measured on migration entry frames: 1 to 11 a day for reloaded cards, 0 to 4 a day for the others.

**Recommended behaviour.**
1. **Keep cohorts for tokens not seen born.** There is a real consumer (bot caps, card and terminal percentages, filters).
2. **A cohort is a stored fact, computed once per token and rule version** from the token's canonical launch-window trades. A restore, eviction or reload reads the stored row and never re-scans. This removes the A and B classes.
3. **Recompute only when its inputs change.**
   - A repair writer inserts rows into that token's launch window. This is the same written-cell signal as R1-R2 V1.
   - The rule changes. That triggers one bounded re-derivation per rule version.
   Never periodically, and never by union with an earlier rule's result. The stored row says which rule produced it (`sniper_window` already does).
4. **First-time reconstruction stays, once.** Use ClickHouse over the bounded launch window when the rows exist, else the existing RPC fallback. If neither can determine it, store a durable "cannot be determined" verdict rather than retrying every 10 minutes. This removes the D class.
5. **Unknown is explicit and never passes a cap silently.** Same principle as R4: unknown means do not buy on this frame. The same skip-on-unknown pattern exists for `top10_pct` and `dev_holdings`; this decision covers the cohort caps and notes those two for their own question.

**Why.** Membership is immutable, so re-deriving it is pure waste. The stored row is the authoritative source the system already writes but does not trust (cause T3). Exactness comes from recomputing on the events that can change the answer, not from re-scanning on a timer. The union merge and the skip-on-unknown gate are correctness defects regardless of cost.

**Implementation direction.**
- **Upstream (indexer):** trust the stored cohort on restore; event-driven recompute; durable "cannot be determined"; replace the union merge with a rule-versioned replace.
- **Bot:** unknown cohort means do not buy on this frame.
- **Reused:** `pulse.cohorts` as it is.
- **Query:** the bundle re-scan is removed for stored cohorts; the first-time scan stays bounded to the launch window.
- **Schema:** none expected. The verdict and rule version fit the existing row (`anchored`, `sniper_window`); confirmed in step 5.

**Expected impact (ESTIMATE from measured rates).**

| | Today | After |
|---|---:|---:|
| Bundle re-scans of stored cohorts (A, B) | 1.31 TB/day, 9,621 tokens | 0 |
| Never-settling re-scans (D) | 0.34 TB/day | one attempt per token, then 0 |
| First-time reconstruction (C, E) | ~0.06 TB/day | same |
| Stored read-back on restore | 0.18 TB/day, 19,182 calls | same or less (KEEP) |
| Bot buys with an unknown cohort cap | ~1 to 15 migration frames/day pass unchecked | 0 |
| Cohort sets mixing rule versions | yes, never lowered | one rule version per stored row |
| Schema / query / upstream | | none / re-scan removed / indexer + bot |

**Remaining dependencies.**
- `cohort_birth` raw first-trade probe (1.45 TB/day) runs because `CH_ZERO_AUTHORITATIVE=0`: question 7.
- The transfers airdrop scan (0.16 TB/day, verdict REMOVE until transfers are complete) depends on question 11, which is skipped.
- Card eviction and reload (cause T2) is what wipes `seen_create`. It is not changed here.
- The one-time re-derivation of stored cohorts under the current rule (to clear older-rule members) is sized in step 8.

### Decision 13 · Dev ratio ("this dev migrated X of Y tokens"): is the window count enough

**Status:** IN FORCE, points 1 to 5 approved by Anand 2026-10-06. The one-time lifetime scan in the addendum is NOT part of the decision: deferred by Anand to do later, recorded as `BACKLOG.md` U3. Evidence: `../evidence/2026-10-06-decisions/q13-dev-ratio/README.txt`, `../evidence/2026-10-05-step1b/cohorts/dev-*`.

**The question restated.** It asked whether counting only since our indexing began (2026-06-12) is acceptable, because "the lifetime scope delivers nothing today". That is now measured: the lifetime path has filled **0 creators in 7 days** (38,694 attempts truncated). Helius refuses the classic pump.fun read it depends on ("Too many accounts requested, use getProgramAccountsV2"). So every card already shows the window count, labelled "window". The real questions are: is a labelled window count correct enough for its consumers, and why does keeping it cost 1.47 TB a day?

**Current behaviour (MEASURED).**
- **Consumers.** The Trenches row badge with a scope-aware tooltip, the token detail page, two Trenches filters, and the Dev Tokens tab label. **No bot reads it.**
- **How it is computed.**
  - A 3-second fast lane re-counts each new card's creator from `pulse.creates` and `pulse.graduations`.
  - A 300-second sweep re-counts every on-screen creator, reading nearly all of `pulse.creates` twice per sweep.
  - 24 h: 24,245 calls, 1.47 TB, 0.7 M rows per call. The answer changed 63,268 times that day, each change an event the indexer itself ingested; it was asked 139,579 creator-times.
  - Not persisted: restored cards start unknown (`snapshot.rs:3022`).
- **Accuracy sample** (80 on-screen creators against the chain):
  - 35 right.
  - 8 too low because the dev launched before our window.
  - **37 wrong because of identity.** The create row is keyed to the wallet that sent the create, often a launch service, while the card names the curve's current creator. 7 showed too many; 30 showed nothing.
  - 1,077 never-resolvable creators cause half of all asks.

**Recommended behaviour.**
1. **The window count is the product answer, as a labelled lower bound** ("tracked since our indexing began"), as it already is on the wire and in the tooltip. It is exact for what it claims, nothing on the buy path uses it, and the pre-window error (8 of 80) is the smaller one. Lifetime is shown only where it is proven, which today is never.
2. **Fix who "the dev" is.** Count by the same creator identity the card shows, at both ends (launched and migrated). This is the larger error today (37 of 80), and a correctness defect whatever the scope.
3. **Make it state, not a query.** `launched` and `migrated` per creator are additive counts that change only when the indexer ingests a create or a graduation. Maintain them at that moment as state plus increments, seed them once at start, and read them from state. Pool-opener rows stored as creates (RC17) are excluded at write time instead of subtracted every hour. Where the per-creator state lives is decided in step 5. Candidates: an in-memory map seeded by one grouped read per boot, or an additive per-creator structure fed by the existing insert. `pulse.creator_launch_history` exists but holds chain baselines, not counts.
4. **Stop the lifetime chain fill in its current form.** It fails on Helius every time. Switch it off (`DEV_LIFETIME_CREDITS_PER_HOUR=0` already exists). Rebuild it with paginated reads only if lifetime dev history becomes a product requirement.
5. Unknown stays unknown on the wire. The card's "0/1" stand-in is an existing front-end choice, outside ClickHouse scope.

**Why.** A count that changes only on events the indexer ingests should be updated on those events, not re-derived 24,000 times a day. Correctness improves more from fixing the identity key than from any lifetime fill. The lifetime fill is pure cost with zero delivered.

**Implementation direction.**
- **Upstream (indexer):** per-creator state updated on create and graduation; one creator identity; pool-opener rows excluded at write; lifetime fill off.
- **Query:** the fast lane, the sweep and the hourly non-birth read are all removed; one bounded seed read per boot remains.
- **Schema:** none decided here (step 5 chooses memory or an additive structure); no new table assumed.
- **Kept:** the Dev Tokens panel list (`dev_tokens`, KEEP in Step 1).

**Expected impact (ESTIMATE from measured rates).**

| | Today | After |
|---|---:|---:|
| `dev_ratio` reads | 1.47 TB/day, 24,245 calls, 37 lost | one seed read per boot (well under 1 GB; ~17 boots a week) |
| Time to show a new card's ratio | 4 to 9 s (waits for the create to reach ClickHouse) | at ingest |
| Wrong because of creator identity | ~46 % of a sampled screen | 0 by construction (verified in step 7) |
| Lifetime fills | 0 delivered; ~3,300 failing attempts/day | off |
| Restored cards | start unknown | have their counts at boot |
| Schema / query / upstream | | step 5 / three arms removed / indexer |

**Remaining dependencies.**
- RC17 (pool-opener rows stored in `pulse.creates`) is fixed upstream as part of this.
- The creator identity rule touches `creator_repair` (12,494 calls/day) and question 28 (creator-less cards). Both are decided there, consistently with point 2.

**Addendum (2026-10-06, Anand asked for the cost of a lifetime baseline). DEFERRED by Anand 2026-10-06: not part of this decision; to be done later, tracked as `BACKLOG.md` U3.** If lifetime dev counts become a product requirement, the cheap route is a one-time bulk load, not a per-dev fill.
- **The load.** Page through every pump.fun bonding curve once with `getProgramAccountsV2`, reading only the creator and "complete" bytes, and build a starting (launched, migrated) per creator. From then on the live counts of point 3 are added.
- **Cost (ESTIMATE).**
  - Credits: 1 credit per page and up to 10,000 accounts per page, so roughly 1,000 to 3,000 credits for 10 to 30 M accounts. Even 10× worse stays under 0.02 % of the 200 M monthly plan.
  - Data and time: about 2 to 4 GB downloaded, 1 to 3 hours, once.
  - Storage: 2 to 4 M creator rows, about 0.1 to 0.2 GB. These go into the existing `pulse.creator_launch_history`, whose columns (`pump_created`, `pump_migrated`, `dbc_*`, `launchlab_*`, `complete`) already fit; no new table.
  - Meteora DBC and Raydium LaunchLab (97 % create coverage together with pump.fun) take the same pass at a few hundred credits.
  - Ongoing RPC: 0.
- **Exactness rules.**
  - The scan takes minutes, so record its start slot and check creates and graduations in that overlap against the scanned curve set before counting them, so none is counted twice.
  - A periodic full re-scan at the same cost reconciles drift in either direction.
- **Known gap.** Old pump.fun curves in the legacy layout carry no creator, so devs with old untouched launches are still undercounted. Their share is UNKNOWN until the scan counts them. The value is therefore labelled "complete" only for devs the scan can prove; anyone else stays a lower bound (C7).

### Decision 14 · All-time high (ATH) for tokens born before tracking

**Status:** PROPOSED 2026-10-06, awaiting approval. Evidence: `../evidence/2026-10-06-decisions/q14-all-time-high/README.txt`, `../evidence/2026-10-05-step1b/price-candles/`.

**The question restated.** "Must it be the true lifetime high for tokens born before 2026-08-20?" mixes three different groups:
- tokens born after about 2026-07-21, whose full history is already in `pulse.mint_price_summary`;
- tokens born 2026-06-12 to 07-21, whose history is in `pulse.trades` but was never folded into the summary;
- tokens born before 2026-06-12, whose early history we never stored at all.

So the question is really three: what does the product need, which part can be made exact once, and how is a high that cannot be complete presented to users and bots.

**Current behaviour (MEASURED).**
- **State already exists.** `pulse.mint_price_summary` is one row per token holding the maximum, folded automatically from 1-second candles (2.7 M rows, 150 MiB, no expiry). The card also raises its ATH live on each fill.
- **The cost is lazy rediscovery.**
  - After every counter rebuild the summary is re-read: 41,548 calls a day, 98.7 % of which change nothing, because the "already seeded" mark lives in memory.
  - For older tokens a raw-trades scan runs: 2,282 calls, **1.57 TB/day**, 12 M rows each. 407 over-cap and 900 deferred seeds a day never complete, so they retry.
  - The candle-floor check fires for every newborn token's first fill (16,270 calls, 0.17 TB).
  - Total: about **1.83 TB/day**.
- **The missing history is real.** In 59 of 60 sampled older tokens the raw peak was above the stored one, by up to 5.2×.
- **A stored maximum cannot be lowered.** A phantom, fork-twin or side-pool price folded in stays for ever, and fixing it needs the token's whole history.
- **Bots.**
  - 9 live bots use the entry gate "refuse if price is more than X % below ATH" (6 of them on migrations); 9 use the ATH-drawdown exit.
  - An unknown ATH skips the entry gate and lets the buy through (`bot_decision.rs:1235-1255`).
  - Measured exposure: tokens born before 08-20 reached a migration entry 22 times in 7 days, about 3 a day across all bots, out of 9,062. Launch entries are tokens born now, so their ATH is complete.

**Recommended behaviour.**
1. **The ATH is the highest price over a token's canonical trades, carried with its coverage**, as for fees (R2) and counters (P2):
   - complete when we hold the token's history from birth;
   - "since date X" when we do not (then it is an exact lower bound of the true high);
   - unknown until the card's one durable read lands.
2. **Make it exact once for every token whose history we hold.** One bounded, one-time fold of `pulse.trades` for 2026-06-12 to 2026-08-20, partition by partition. That reads about 35 to 40 GiB once and replaces the lazy per-token scans for good. After it, every token born since 2026-06-12 has a complete ATH.
3. **Tokens born before 2026-06-12 stay "since 2026-06-12".** There is no chain backfill (same reasoning as R2). This affects 13 bot entry frames in 7 days.
4. **The ATH must be correctable without a lifetime scan.** Requirement for step 5: hold the maximum at (token, day) grain, so a wrong day (a phantom or side-pool price) is fixed by recomputing that one day. The token's ATH is then the maximum over its days, and the card's ATH is that durable maximum combined with the maximum over unconfirmed fills in memory, so a retracted fill takes its price with it. The existing `pulse.mint_daily` cell is the natural candidate (same key, same insert, same cell check as R1-R2 V1). If step 5 confirms it, `pulse.mint_price_summary` becomes redundant. Not decided here.
5. **Bot rule, from the semantics (not a product choice).** A "since X" ATH can only be below the true one, so the drawdown it gives is a lower bound of the true drawdown.
   - Entry gate: drawdown above the cap → refuse (exact).
   - Drawdown at or below the cap, with the ATH complete → pass.
   - Drawdown at or below the cap, with the ATH "since X" or unknown → do not buy on this frame. Today that case passes.
   - The exit keeps using the ATH as it is. For a "since X" ATH it may fire late, never early; exposure is ~3 entries a day.
6. **Remove the rediscovery lanes.** The ATH arrives in the card's one durable read (R1-R2 pattern A), so the summary re-read, the raw seed loop and the newborn candle-floor check all go.

**Why.** The peak before tracking either exists in our store, and can be folded once, or does not, and cannot be bought back cheaply. Re-asking per token for ever (1.57 TB/day, with hundreds never completing) does neither. Calling an incomplete peak "lifetime" lets a corpse-bounce filter pass wrongly, so coverage has to travel with the value.

**Implementation direction.**
- **Upstream (indexer):** ATH carried with coverage; seed loops and the floor check removed; card ATH = durable max + pending max.
- **Bot:** the entry ATH gate waits on tracked or unknown.
- **One-time job:** the 06-12 to 08-20 fold.
- **Schema:** (token, day) grain for the maximum, decided in step 5; no new table assumed.

**Expected impact (ESTIMATE from measured rates).**

| | Today | After |
|---|---:|---:|
| ATH reads | ~1.83 TB/day, hundreds of seeds never finishing | ~0 recurring; ~35-40 GiB once |
| Tokens born since 06-12 with a complete ATH | partial (lazy, never finishes) | all |
| Bot entries passing the ATH gate on an incomplete or unknown ATH | ~3 a day possible | 0 (they wait) |
| Wrong ATH from a phantom or side-pool price | permanent | fixed by recomputing one (token, day) |
| Schema / query / upstream | | step 5 / three lanes removed / indexer + bot + one-time job |

**Remaining dependencies.**
- Which quantity is maximised must be fixed in Step 2: the card and the bots use USD market cap, while the summary holds the price in SOL. A USD peak is not the SOL peak times today's SOL price.
- Why 14,108 newborn cards a day sit below their own candle maximum is UNKNOWN. Point 4 removes the cause by construction, to be verified in step 7.
- The same "unknown skips the gate" pattern exists for the cohort caps (Decision 12, approved), the fee floor (R4), `top10_pct` and `dev_holdings`.

---

## Superseded record (2026-10-05, not in force)

> **Everything below this line is SUPERSEDED.** Anand withdrew the implementation-specific answers to questions 1 and 2 and their follow-ups (1a to 1c, 2a to 2f) on 2026-10-05: exact storage models, activation behaviour, zero versus unknown, reconciliation mechanics, backfill scope, table choice and query structure are **not** architecture decisions. They are kept only as a record of what was discussed and of the Step 1 facts attached to them, which remain valid evidence. Where the text below says "Decision", read "earlier answer, withdrawn". The requirements in force are R1, R2 and C1 to C7 above.

Earlier status table, kept for the record:

| # | Question | Status then | Earlier answer in one line |
|---|---|---|---|
| 1 | Counter accuracy | **DECIDED 2026-10-05** (D1) | Exact. No overcount is acceptable. Remove the cost by redesign, not by weakening the check |
| 1a | Exact against what | **DECIDED 2026-10-05** (D1a) | The canonical, de-duplicated set of valid, finalized trades. Phantom trades do not count; counting them today is a defect to fix upstream |
| 1b | Exact how soon | **DECIDED 2026-10-05** (D1b) | Continuously. No intentional long settle window; a short processing delay is acceptable; never hours of known-wrong state |
| 1c | A trade before finality | **DECIDED 2026-10-05** (D1c) | Count it at once in the live counter; reconcile if its block is abandoned. Live state is optimistic; authoritative state converges to the canonical finalized set. The correction is incremental, never a rebuild of the token's history |
| 2 | Global Fees Paid definition | **DECIDED 2026-10-05** (D2, refined the same day by D2a to D2c) | An exact running total maintained per trade and read as stored state. No raw-history recompute |
| 2a | Which tokens get full fee history | **DECIDED 2026-10-05** (D2a) | None by default. No historical fee backfill. Accounting starts at an agreed activation point, for actively tracked tokens |
| 2b | Starting point for older tokens | **DECIDED 2026-10-05** (D2b) | When the token enters the new authoritative fee tracking. The value is a *tracked* total, never called lifetime |
| 2c | What to show before a baseline exists | **DECIDED 2026-10-05** (D2c) | Unknown / not available. Never a partial value presented as lifetime |
| 2d | Fee activation point | **DECIDED 2026-10-05** (D2d) | The deployment/activation of the new fee accounting, not a historical date. The activation timestamp or version is recorded |
| 2e | Existing fee totals at activation | **DECIDED 2026-10-05** (D2e) | Not carried forward blindly. Trusted baseline → initialize from it; no trusted baseline → unknown. The tracked total must support correction |
| 2f | Display name and semantics | **DECIDED 2026-10-05** (D2f) | A tracked-since value is never presented as lifetime. "Lifetime Fees Paid" only when complete; otherwise "Tracked Fees Paid" or an explicitly documented scope. Unknown stays distinguishable from 0 |
| 3 to 28 | (see `../workload-map.md` §6) | open (15 partly settled by D1a) | |

---

## D1 · Counter accuracy (question 1)

**Decision.** Accuracy is non-negotiable. A 1 to 5 trade overcount is not acceptable, even at about 0.01 %, where the counter is used as a correctness or verification signal. The current cost of about 26 TB/day is also not acceptable.

**Target.** Exact result + minimal ClickHouse work.

**What this rules out.**
- Switching the post-write verification off (`CH_SHADOW_VERIFY_POST_WRITE=0`).
- Sampling it.
- Any design in which a counter may silently differ from the true total.

These were option 3 in `workload-map.md` §3A. That option is withdrawn.

**What Anand asks the redesign to investigate** (his list, kept verbatim in meaning):
- Why does verification need to scan the historical data?
- What exactly must be verified?
- Can the verification operate only on the changed or new portion?
- Can an appropriate aggregate or state be maintained incrementally?
- Can the ClickHouse data organization be redesigned to make exact verification cheap?
- Can the query be redesigned specifically for that physical organization?
- Can an existing appropriate table or state be reused, rather than creating a new table unnecessarily?

**Rationale.** The saving must come from better computation, state management, data organization and query design, not from accepting incorrect counters.

**What it changes in the record.**
- `counters_rebuild` keeps the verdict FIX UPSTREAM, now constrained: the fix must preserve exactness. The forecast range for this family is the "scoped verify" end (about 0.3 TB/day, INFERRED), not "off".
- The forecast in `workload-map.md` §1 is unchanged in size, because it already assumed a scoped verify rather than no verify.

**Facts from Step 1 that the later steps must carry with this decision** (MEASURED unless marked; evidence `evidence/2026-10-05-A1/counters/`):
1. Today's check is itself not exact. In three of four large disagreements examined, the rollup matched the unbounded deduplicated raw count and the *bounded* raw read was the wrong side, because the mint's lifecycle floor cut real history. So "exact" needs a defined reference; the present referee cannot be it.
2. The reason a check exists at all: a heal or backfill writer can re-deliver a row, and the rollup then folds it twice (cause T8 and RC4). About 15,300 such rows a day drive about 20,000 lifetime scans. Exactness is cheapest to guarantee where the duplicate is created, not after the fact.
3. Nothing repairs a detected disagreement today (`rollup_repair` shows no activity), so the same mints disagree repeatedly. Detection without correction does not deliver exactness.
4. A per-(mint, day) verify already exists for walk-written days. A check scoped to what was written is an existing pattern in the code, not a new idea.
5. Mints are marked for verification before the dedup filter decides whether any row is new, and re-marked on requeue; 583 mints never finish (14.5 TB/day).

**Where each of Anand's questions is answered in the plan.**

| Question | Step |
|---|---|
| What exactly must be verified; what "exact" means; which reference | Step 2 (requirement card for counters: correctness rules) |
| Can it operate on the changed portion only; can state be maintained incrementally | Step 2 (minimal data), then step 5 (where the state lives) |
| Can the data organization make exact verification cheap; reuse an existing table | Steps 4 and 5 |
| The query for that organization | Step 6 |
| Proof that the result is exact and cheap | Step 7 |

**Sub-questions 1a and 1b were answered the same day: see D1a and D1b below.**

### D1a · Exact against what (sub-question 1a)

**Decision.** Counters must be exact against the **canonical, de-duplicated set of valid, finalized token trades**. Phantom trades, from blocks that never finalize, must not contribute to the authoritative counter. The current behaviour of counting phantom or unfinalized trades is incorrect and is to be fixed upstream. Verification compares against a clearly defined canonical trade set, not against whatever rows currently exist in ClickHouse.

**What this rules out.** Using the stored rows of `pulse.trades` as they stand as the reference. Today that table contains phantom rows by design (candle repair rebuilds "as they stand"; nothing deletes a phantom).

**What it changes in the record.**
- The reference for every correctness rule in Step 2 (counters, volumes, candles that count trades, rollups) is the canonical set. "Canonical" has two parts, both now requirements: de-duplicated (one row per real trade) and finalized (the block was not abandoned).
- Cause T8 in `workload-map.md` §5.1 (ingestion at Processed commitment creates fork twins and phantoms) moves from "a cause of repair reads" to "a correctness defect with a decided direction".
- Question 15 (should phantom trades stay on charts) is settled for counters and strongly implied for charts; charts are confirmed with Anand before Step 2 writes the chart requirement.

**Facts from Step 1 to carry** (MEASURED): the scoreboard counts 199 forked rows a day over 99 signatures; the phantom audit found 563 rows stored at slots the chain skipped in one day; about 290 phantom slots a day are ledgered, from a job that replays one random hour per day (so roughly 1/24 of the real number); 141,760 `slot_missing_rows` and 4,917 `phantom_finalized` breaks are open in `pulse.ingest_breaks`. The size of the problem is small in rows and not yet fully measured.

### D1b · Exact how soon (sub-question 1b)

**Decision.** Exactness is maintained continuously. There is no intentional long settle window. A short internal processing or reconciliation delay is acceptable if technically necessary, but the system must converge quickly after ingestion or repair.

**Target.**

> New valid trade → counter updated → exact state available immediately after the normal ingestion path completes.

**What this rules out.** Designs that tolerate hours of known-incorrect state, and consistency "solved" by a nightly or next-day repair.

**What it changes in the record.**
- A next-day repair (how candle repair works today: closed days, two hours after day end) does not meet this for anything a counter depends on.
- The requirement card for counters (Step 2) states a convergence bound in seconds to minutes, to be fixed with a number in Step 2.

**One consequence of D1a and D1b together that needs an answer** (new sub-question 1c, below): trades arrive at Processed commitment within about a second, and finality comes later. "Only finalized trades count" and "updated immediately" pull in different directions for the seconds in between.

### D1c · A trade before finality (sub-question 1c)

**Decision.** Include the trade immediately in live counters, then reconcile if the block is abandoned. The product does not wait for finality before showing a counter update; the counter follows the live trade stream. Abandoned or forked trades are removed through reconciliation, so the final authoritative counter represents only the canonical, de-duplicated, finalized trade set.

> Live state can be optimistic; authoritative state must converge to the canonical finalized state.

The correction path must be incremental and cheap. It must not require repeatedly rebuilding the token's entire history.

**What it changes in the record.**
- There are two named states for a counter, and every requirement card says which one a consumer reads: the **live** value (optimistic, follows the stream) and the **authoritative** value (canonical; what verification compares against).
- A counter must be correctable **downward** by a known amount when a specific trade is retracted. Today's card counters are raise-only (`set_cumulative_counters` refuses a lower value) and the fee total likewise. That constraint cannot survive.
- A retraction has to be an event the system can act on: "this trade, in this abandoned block, is withdrawn". Today an abandoned block is discovered after the fact by a sampled replay (one random hour a day) and by a ledger of signatures seen at two slots; the correction is a full (token, day) rebuild. D1c replaces "detect later, rebuild" with "know which trades were withdrawn, subtract them".
- The same model applies to anything additive that counts trades: volumes, buys and sells, the daily rollup, candles' volume and trade count.

**Facts from Step 1 to carry** (MEASURED): the writer already drops the later copy of a forked trade before insert in most cases (27 of 32 sampled fork events were stored once); phantom rows are never removed; the correction lanes that exist today (post-write verify 26.4 TB/day, candle repair 0.8 TB/day plus inserts) are all of the "rebuild from history" kind this decision rules out.

---

## D2 · Global Fees Paid: definition and computation (question 2)

> **Refined the same day by D2a, D2b and D2c below.** The architecture in this section stands (compute once per trade, exact running total, read as stored state, reuse an existing token-state table). What changed: there is **no historical backfill by default**, the value is a **tracked** total from an activation point, and it must never be presented as a lifetime total. Where this section says "complete historical total" or "one-time complete backfill", read it with that refinement: the backfill is a possible later project, not part of this redesign.

**Decision.** Global Fees Paid must represent the complete required historical fee total. 16 September 2026 is not a permanent cutoff. The complete history will be backfilled so the initial value is correct for the required lifetime definition. After that baseline exists, the total is never again recomputed by scanning raw trade history.

**Target architecture (Anand's):**

```text
Historical trades
      ↓
One-time complete backfill
      ↓
Initial exact fee total per token
      ↓
New trade arrives
      ↓
Calculate that trade's fee once
      ↓
Increment the token's existing fee state
      ↓
Future query reads the current total directly
```

A request for Global Fees Paid reads the stored value (for example `TRUMP: fees_paid = 123.45 SOL`). It does not run `SUM(all historical trade fees)` over raw trades.

**Physical organization requirement.**
- Do not automatically create a new table for fees.
- First inspect the existing token, state and card tables and determine whether the fee total can be stored efficiently alongside the appropriate existing token-level state (for example next to `trade_count`).
- If the existing table is not suitable, redesign the relevant state or table as part of the overall redesign.
- Introduce a separate table only if the workload analysis proves it is the better physical design.

**Principle.** Compute the fee once when the underlying trade arrives, maintain an exact running state, and make future reads a small state lookup.

**What it changes in the record.**
- `exec_fee` keeps the verdict FIX UPSTREAM, and its direction is now fixed: a durable, exact running total. The recurring raw scan goes.
- `workload-map.md` question 2's alternative ("since 16 September, or since first seen") is rejected.
- A new piece of work exists that Step 1 did not count: the one-time historical fee backfill.

**Facts from Step 1 that the later steps must carry with this decision** (MEASURED unless marked; evidence `evidence/2026-10-05-A1/exec-fee/`):
1. **The fee legs do not exist in ClickHouse before 16 September.** The three fee columns are populated on 0 % of `pulse.trades` rows on 09-14 and 09-15, 19.8 % on 09-16 and 95.7 % on 09-17. Rows written by heal and replay carry zero legs too. So no ClickHouse query can produce the earlier history: the complete backfill has to re-derive fees from the source transactions (chain data), not from stored trades. Its size and cost are UNKNOWN and need their own estimate.
2. The fee is already computed per trade at ingestion and added to the in-memory card. What is missing is durability: the card loses the total on eviction, re-adoption and restart, and in the one mint checked a restored value did not reach the card's durable row.
3. Candidates that already exist for holding the state, to be judged in steps 4 and 5, not chosen here: `pulse.token_card.global_fees_paid_lamports` (added by migration 0139 on 10-03; max-merged on re-adoption and boot), the daily rollup `pulse.mint_daily` (carries venue fees only, not these legs), and the card snapshot in Redis.
4. The current write is raise-only: a lower derived value is refused and only counted (6,832 times a day). An exact running total must be correctable downward, or the 76,901 cards currently above what raw trades support (711 SOL) stay wrong. This is question 3, still open.
5. 13 live bots gate buys on this value; an unknown or zero value blocks a buy. Question 4 (how long it may be understated after a card returns) is still open and sets the durability requirement.

**Where it goes in the plan.**

| Part | Step |
|---|---|
| Requirement: exact lifetime total per token, live per trade; correction rules | Step 2 |
| Access pattern: one small state read per token | Step 3 |
| Why today's state does not hold (which table, why it does not track the card) | Step 4 |
| Where the running total lives; reuse of an existing token-state table | Step 5 |
| The read | Step 6 |
| One-time historical backfill: source, scope, cost, validation | Step 8 (as its own phase), sized earlier if Anand wants the estimate first |

**Sub-questions 2a, 2b and 2c were answered the same day: see D2a to D2c below.**

### D2a · Which tokens get the full fee history (sub-question 2a)

**Decision.** No historical fee backfill by default. Fees are not reconstructed for the roughly 4.4 million historical tokens unless the product explicitly requires lifetime historical fees. The new authoritative fee accounting starts from the agreed deployment or activation point and applies to tokens actively tracked by the system. If lifetime fees later become a hard product requirement, the historical reconstruction is a separate project with explicit scope and cost analysis.

**Rationale.** Do not spend significant infrastructure resources reconstructing historical data that has no product consumer.

**What it changes in the record.** The "new piece of work" noted under D2 (a one-time historical fee backfill from chain transactions) is removed from this redesign. The fact that fee legs are absent from stored trades before 2026-09-16 no longer blocks anything; it becomes a note for that possible later project.

### D2b · Starting point for older tokens (sub-question 2b)

**Decision.** There is no requirement to reconstruct the period before the new authoritative accounting starts. The accounting start point is when the token enters the new authoritative fee-tracking system. The value must not be claimed as a lifetime total while historical data has not been reconstructed. Product and schema must clearly distinguish

```text
tracked_fee_total
```

from a claimed

```text
lifetime_fee_total
```

until lifetime history actually exists.

**What it changes in the record.** The state carries, per token, the total *and* the point from which it is tracked (so a reader can tell tracked from lifetime). For a token born after activation and seen from its first trade, tracked and lifetime are the same value, and the state can say so.

### D2c · What to show before a baseline exists (sub-question 2c)

**Decision.** Not a normal partial value. For a token whose historical baseline is unknown, the value is exposed as **Unknown / not available** until the new authoritative accounting has established its baseline. Once tracking begins, the value is shown normally and maintained incrementally. **Never present a partial historical value as a complete lifetime fee total.**

**What it changes in the record.** Three states must be representable and distinguishable by every consumer: unknown, tracked since a known point, and (only if ever reconstructed) lifetime.

**Consequences the later steps must handle** (facts from Step 1; none of these reopens the decisions):
1. **Bots.** 13 live bots gate buys on this value, and an unknown or zero value blocks the buy. With "tracked since activation", an older token's total is lower than its true lifetime figure, so a fee floor passes later than it would on a lifetime number; with "unknown", it blocks. Question 4 (how long an understated or unknown value is tolerable) is still open and now matters more.
2. **The name on screen.** The frontend shows this as "Global Fees Paid" (an Axiom-parity field). D2b says a tracked total must not be presented as lifetime, so the label or an accompanying marker is a product item.
3. **Existing values at activation.** Cards today hold totals accumulated since 2026-09-16 or since first seen, some lost and restored, and 76,901 above what raw trades support (question 3, open). Activation needs a rule for them: carry over as "tracked since", or reset to unknown.
4. **Durability is the whole requirement.** A tracked total is only exact if it survives eviction, re-adoption and restart. Losing it cannot be repaired by a raw scan any more (that scan is what this decision removes), so the state must never be the in-memory card alone.

### D2d · Fee activation point (sub-question 2d)

**Decision.** The activation point is the deployment/activation of the new fee-accounting mechanism. No arbitrary historical date. From that point onward every qualifying trade contributes exactly once to the tracked fee total. The activation timestamp or version is recorded, so the meaning of the tracked total is explicit.

**What it changes in the record.** The state carries the activation marker (a timestamp or a version of the accounting). "Exactly once" is a requirement on the write path: a re-delivered trade (heal, replay, backfill) must not add its fee a second time, which is the same duplicate problem as D1.

### D2e · Existing fee totals at activation (sub-question 2e)

**Decision.** Existing fee-card values are not carried forward blindly. 76,901 cards are known to hold inflated values, so existing card totals cannot automatically become the authoritative baseline. For a token at activation:
- If a trusted baseline exists, initialize the tracked total from it.
- If no trusted baseline exists, mark the fee state **unknown**.
- Never treat a potentially incorrect existing value as authoritative merely to avoid initialization work.

After initialization: new trade → calculate its fee once → increment the exact tracked total. The tracked value must also support correction and reconciliation when necessary.

**What it changes in the record.**
- Question 3 (will the 76,901 inflated cards be repaired) is overtaken: they are not repaired in place; they are not trusted, and their state at activation follows the rule above.
- The fee total, like the counters, must be correctable (D1c applies: a retracted trade's fee is subtracted).

### D2f · Display name and product semantics (sub-question 2f)

**Decision.** A tracked-since value is never presented as if it were a lifetime value. If the existing name "Global Fees Paid" is kept, the interface must make the scope clear whenever the value is not lifetime-complete. Preferred distinction:
- **Lifetime Fees Paid:** only when complete lifetime history is actually known.
- **Tracked Fees Paid:** fees accumulated from the authoritative activation point.

If the product requires keeping the "Global Fees Paid" label, its scope is documented explicitly, so neither users nor bots read it as lifetime fees. An `unknown` state must remain distinguishable from `0`.

**What it changes in the record.**
- Every consumer of the value (API fields, WebSocket frames, the bot fee-floor gate, the AI tool that sets the floor, the frontend) must be able to tell unknown from zero and tracked from lifetime. Today an unknown or zero value is one case for the bot gate (both block the buy).
- The bot gate needs a stated rule for "unknown" and for "tracked since recently" (question 4, still open).

**One point to confirm (sub-question 2g).** D2c and D2e say a token with no trusted baseline is **unknown**; D2c also says that once tracking begins the value is shown normally. For a token that already exists at activation and has no trusted baseline, which is meant after activation: (a) it shows "Tracked Fees Paid: X since activation", starting from zero at the activation point, with the scope visible; or (b) it stays unknown, and only tokens first seen after activation ever show a value? Reading (a) follows D2b and D2d (the accounting start is when the token enters the new tracking, and that start is recorded); reading (b) follows the literal wording of D2e. They differ for every token alive at activation, and for the bots that gate on the value.

---

## Overall principle (Anand, 2026-10-05)

> For both counters and fees: do not sacrifice correctness to reduce ClickHouse reads. Instead, define the authoritative source of truth clearly and maintain the required state incrementally so that correctness is cheap.

**Implementation principle (Anand, 2026-10-05, with D1c and D2d to D2f):**

> Do the minimum work necessary to maintain an exact authoritative state. Do not repeatedly scan historical ClickHouse data.

- Counters: optimistic live updates plus canonical reconciliation.
- Fees: a trusted activation baseline, each new trade's fee calculated once, a running total that is durable and correctable.
- The ClickHouse schema and query design are built around this state model, not around repeated historical aggregation.

Things that follow for every later requirement card (Step 2):
- Any additive answer (a count, a sum) is specified as **state + increments + retractions**, with the event that retracts named.
- Each such answer says whether the consumer reads the live value or the authoritative one.
- Each answer names its **authoritative source of truth** before any storage or query is discussed.
- Where an answer is a running quantity (a count, a sum, a maximum), the default design question is "what state is maintained incrementally, and where is it durable", not "what do we scan".
