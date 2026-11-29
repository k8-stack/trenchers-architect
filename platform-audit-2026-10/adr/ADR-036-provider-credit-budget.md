# ADR-036: Provider credit budget: per-lane limits, a reserved status-oracle budget, per-chain provider budgets and breakers

**Status:** Proposed (audit 2026-10; accepted when the owner signs)  
**Date:** 2026-10-30  
**Stream:** platform audit 2026-10, document 17 (`../17-target-architecture-roadmap.md`)  
**Supersedes:** nothing; amends the Helius/provider assumptions in rev-2 ADR-012  
**Relates to:** ADR-020, ADR-021, ADR-029; doc 02 PA-02-02, PA-02-05; doc 05 PA-05-19; doc 12 PA-12-04; doc 16 section 3.3  
**Rev-2 position:** New. Amends rev 2's statements about Helius (134% of plan, 182.5 M LaserStream credits) which are replaced by the current composition: 132% projected, RPC 83% of credits, LaserStream 1.32 M/day.

## Context
- Helius cycle 10-15..11-14: 130.05 M of 200 M used at 18:35Z 10-29 (65.0% at 49.2% of the cycle); 8.82 M/day (RPC 7.34 M, LaserStream 1.32 M); exhaustion in 7.95 days (11-06 17:20Z); projected 264.06 M (132%); to finish at 200 M the daily budget is 4.59 M, so RPC must fall 55% (PA-16-01, PA-05-19).
- RPC is 108.3 M credits for 47.59 M requests (2.28 credits/request, 37.3 req/s); the estimator explains only about 60% of invoiced RPC; top lanes cohort_backfill, st-api (`getProgramAccounts`, 206 k calls, 2.06 M credits/7 d, not user-driven), wt_walk, holder_book, transfers_backfill (PA-02-05, PA-10-07).
- Live and fallback provider are the same vendor and key; failover never exercised in prod (PA-02-02).
- The same RPC reads decide whether a buy landed (EX-02) and feed the healers (`gap_heal`, `chain_catchup`); a credit event during a ClickHouse recovery removes both (PA-12-04).
- Plan fee and overage are not in any source read (Unknown); the $5/M overage in doc 16 is a placeholder, not a fact.
- An EVM provider adds its own CU limits (Alchemy method list/range limits page returned 404 for the audit, PA-11-12); one key serving both chains would couple them.

## Decision
1. Every RPC lane gets an explicit credit budget per day in configuration; the sum is below the daily plan budget with the LaserStream commitment (1.32 M/day) fixed.
2. The buy-status oracle and sell-recovery reads have a **reserved** budget that background lanes cannot spend, and a second endpoint/vendor for status reads when T-credits fires.
3. Pacing order: cohort_backfill, wt_walk, holder_book, transfers_backfill, then st-api `getProgramAccounts` callers (cache or move to ClickHouse where the data exists).
4. Per-chain provider budget and breaker for EVM, with a second endpoint configured before exposure (FM-IN-10); a runaway `getLogs` walk must not burn another chain's credits or the status oracle.
5. A per-lane label on every credit counter (`helius_credits_estimated_total{lane}`) and the estimator reconciled against the invoice monthly; the 40% unexplained share is investigated.
6. `RpcCreditBurnRateCeiling` (3 M/day) is exceeded 2.4x today; the alert is kept and a projected-exhaustion alert (T-credits) is the page.
7. Whether to upgrade the plan versus cut RPC is an owner decision (Q14) taken with the invoice in hand.

## Alternatives considered
- Upgrade the plan only: removes the pressure but keeps 83% of credits in background lanes of questionable value.
- Second vendor for all RPC: adds a contract and a code path; only the status oracle needs it first.
- Self-hosted node: capex and operations; a Q14 decision.
- Shed live ingest: never; LaserStream credits are separate and small.

## Consequences
- Positive: finishes the cycle under plan; recovery and execution no longer compete with backfills.
- Negative: backfills and repairs run slower; rollup drift repairs (D2) wait.
- Negative: attribution gap (40%) remains until the invoice reconciliation.
- Negative: reserved budget lowers the usable credit for other lanes.

## Invariants at risk
- I1 and I7: the buy-status oracle must keep working during a credit event (PA-12-04).
- D2: pacing background lanes delays repair of rollup drift.

## Rollback
- Per-lane budgets are environment values; raise them.

## How to validate safely in production
- `helius_usage` daily and per-lane `helius_credits_estimated_total`; the projected cycle end is the control.

## Evidence
- PA-02-02, PA-02-05, PA-05-19, PA-10-07, PA-12-04, PA-16-01, PA-11-12, FM-IN-09, FM-IN-10, FM-BX-02; doc 16 section 3.3.

## Acceptance criteria
- Projected cycle end <= 190 M for two consecutive cycles; `RpcCreditBurnRateCeiling` below 3 M/day for 7 days.
- Status-oracle reads never throttled by lane budgets in a synthetic exhaustion test.
- Per-lane credit counters reconcile with the invoice within 10%.
- EVM provider budget and breaker demonstrated by exhausting one chain's budget without affecting Solana healers.

## Revisit when
- T-credits fires again, or the Helius plan or pricing changes.
- The invoice shows overage is cheap relative to engineering time (then upgrade).
- A second vendor is contracted (then per-vendor budgets).
