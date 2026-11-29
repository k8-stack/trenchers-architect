# ADR-026: EVM finality and reorg stance: T0/T1/T2 views, confirmed-only ClickHouse, removed logs honoured

**Status:** Proposed (audit 2026-10; accepted when the owner signs)  
**Date:** 2026-10-30  
**Stream:** platform audit 2026-10, document 17 (`../17-target-architecture-roadmap.md`)  
**Supersedes:** nothing; applies and partly details ADR-009 for Robinhood Chain  
**Relates to:** ADR-020, ADR-029; doc 11 sections A2 and B5; PA-11-05, PA-11-06, PA-11-10, PA-11-11; FM-IN-13  
**Rev-2 position:** Confirms ADR-009 (adapter emits height markers; FinalityGate views per consumer; ClickHouse confirmed-only on every chain). Adds the EVM-specific tiers and the pending product choices (Q7, Q8). None of it exists in main for either chain.

## Context
- Robinhood Chain is an Arbitrum Orbit L2: single operator, first-come-first-served sequencer; soft finality sub-second; batch posted to L1 about 12-15 min; 6d 8h fraud-proof challenge window with 2 whitelisted validators (doc 11 A1/A2).
- Rollback source is sequencer behaviour, not fork choice; depth 8 (0.8 s) in ft-1 is a latency choice with no measured basis; no parent-hash break histogram exists (PA-11-11).
- ft-1 ignores `removed:true` logs and drops `block_hash`; insert-once on `(block_number, log_index)` loses a canonical trade after an orphan swap (PA-11-05/-06).
- Block time is undocumented by Robinhood (marketing '100ms'; measured 101.5 ms on 2026-09-14); timestamps can be equal across blocks; never use `block.number` inside contracts (L1 estimate).
- On Solana, the confirmed-slot gate holds ClickHouse rows but processed-commitment phantoms still reach cards, WS fan-out and bot signals (PA-02-03, FM-IN-12).
- In main the name `SlotGate` is a deploy-handover writer gate; ADR-009's finality gate is a different, unbuilt thing (PA-11-15).

## Decision
1. Three tiers: **T0 soft** (sequencer feed / newHeads) for live price, latest wins; **T1 depth-N** (N chosen from X2, not 8 by default) for ClickHouse sink, candles and counters; **T2 posted** (batch posted to L1 / receipt `status`) for accounting final. T3 (challenge window) matters only if the product holds funds on-chain for users.
2. ClickHouse never receives provisional rows on any chain: the sink is confirmed-only (T1 on EVM, confirmed slot on Solana).
3. The adapter emits `HeightMarker {Confirmed|Final|Dead|Undo|CoverageGap}`; `removed:true` logs and parent-hash discontinuities produce `Undo`/`Dead`; additive folds reverse on `Undo`; candles of affected buckets are recomputed from corrected facts.
4. Default (until Q7/Q8): depth-N only for display, counters confirmed-only, bot triggers not driven by T0 on EVM, notifications at T1. If Q7/Q8 choose provisional display with `corrected` frames, ADR-032 gains a `corrected` frame kind.
5. Sequencer-down is a stall, not a reorg: the freshness alert is chain-head-relative and pages.
6. The Solana equivalent (gate processed-commitment events from live consumers, FM-IN-12) is a separate change tracked with the multi-chain finality work, with the same marker contract.

## Alternatives considered
- ft-1's fixed depth-8 walk: no basis; ignores removed logs.
- T0 everywhere: lets orphaned trades reach history.
- T2 everywhere: 12-15 min latency, unacceptable for a trading terminal display.
- Log-based finality through a broker: no broker (ADR-019).

## Consequences
- Positive: no provisional rows reach history; reorgs become recomputation, not corruption.
- Negative: display latency at T1 is depth-N x block time (about 1 s at N=10); the product may want T0 with corrections.
- Negative: markers and undo paths touch candles, counters, ATH, cohorts and bots.
- Negative: X2 needs 7 days of observation before N is chosen.

## Invariants at risk
- D1/D2 (no provisional rows in ClickHouse history), D7 (identity), I3 (ledger = chain) for bot accounting on T2.

## Rollback
- Depth N and the view per consumer are configuration; confirmed-only ClickHouse is enforced by the sink gate, which can be tightened but not silently relaxed.

## How to validate safely in production
- X2: 7 days of `newHeads` logging parent-hash breaks and `removed:true` logs before choosing N.
- Replay recorded heights containing a reorg: no orphan row remains; candles recomputed for affected buckets.
- Chain-head-relative freshness alert tested with a synthetic page.

## Evidence
- PA-11-05, PA-11-06, PA-11-10, PA-11-11, PA-11-15, PA-02-03; FM-IN-13, FM-IN-12, FM-IN-14; doc 11 A1, A2, B1.3, B5; ADR-009 in rev 2.

## Acceptance criteria
- X2 histogram collected; N chosen with a stated tolerance.
- Recorded-height replay containing a reorg leaves no orphan row in `pulse_evm`; recomputed candles equal the corrected facts.
- `removed:true` handled in replay; an UNDO reverses an additive counter exactly.
- Chain-head-relative freshness alert fires in a synthetic sequencer-stall test.
- No Robinhood data is user-visible before this passes (R-36 gate).

## Revisit when
- Doc 11 Part C Q7/Q8 answers.
- Robinhood publishes block time, sequencer ordering guarantees or a finality API.
- A reorg deeper than N is observed.
