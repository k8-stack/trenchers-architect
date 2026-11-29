# ADR-018: Processing model: staged convergence (Option D), destination B, triggers for C

**Status:** Proposed (audit 2026-10; accepted when the owner signs)  
**Date:** 2026-10-30  
**Stream:** platform audit 2026-10, document 17 (`../17-target-architecture-roadmap.md`)  
**Supersedes:** the sequencing (not the direction) of ADR-003, ADR-004 and ADR-011 in `architect/data-platform/`  
**Relates to:** ADR-019, ADR-023, ADR-024, ADR-025, ADR-031; doc 14 (candidates), doc 15 (options A-D), doc 16 (capacity)  
**Rev-2 position:** Partly supersedes. Rev 2 is essentially option C plus extras and required the canonical log and out-of-process state before a production multi-chain UI. This ADR confirms ADR-011's direction (checkpoint + cursor + standby), confirms ADR-014's identity, and retires the log/state-split as a prerequisite; they become trigger-gated.

## Context
- The measured problem is recovery and catch-up shaped, not steady-throughput shaped: indexer 2.52 of 7 cores with 6.6e-5 CFS throttling, lane queues empty until 10-26, 59,001 saturation events on 10-27/28 coinciding with 7+ restarts, 17 indexerd pods in 72 h (PA-03-02, PA-05-12).
- Lane 0 (1,556 frames/s) and the process CPU envelope (1,217-1,750 frames/s) almost coincide, so balancing lanes alone moves the bottleneck to CPU (PA-14-01). Production has never run above 872 frames/s (5-min max); E1 has not run.
- 17 of the 20 highest-ranked failure modes are fixed by changes identical in every option; the processing model decides only FM-IN-12, FM-IX-06, FM-IX-12 and part of FM-IX-02 (PA-15-01).
- Option C (durable log, out-of-process state) is blocked by three unestablished preconditions: fold determinism (E9 never run), a complete replay source (provider replay conditional, `gap_heal` repays ClickHouse only) and parse independent of registry state (PA-15-04).
- Doc 16 found ClickHouse CPU (p99 3.10 of 4 cores) is the first traffic-driven limit at 1.3-1.4x load, before the indexer; it applies equally to all options.
- Scores (Judgement, published in `evidence/15-options/scoring.csv`): B 102, D 96, A 88, C 80 of 140; re-weighted for scale B 107, D 96, C 95, A 82.

## Decision
1. Adopt **Option D** as the architecture of record: today's four-worker fold over one registry, doc 14's fixes in order 2d, 2e, 2a, 2b, 2c behind flags, with seams S1-S7 reserved (S1 `ChainEvent`/`event_id`, S2 writer decoupled from `CH_*` DDL, S3 router keyed by `(chain, primary mint)` with P=32 static partitions, S4 ring + bounded spill, S5 `DecodeContext`, S6 parked card store, S7 stop folding/publishing pre-warm rooms nobody views).
2. Name **Option B** (staged modular partitioned processing: decode pool, leased work-conserving partitions, tiered card store, publication stage) as the destination for the processing model. Individual B stages (B2 leased pool, B3 live parking, B5 publication stage, key-range split) fire only on the triggers T-cpu, T-mem, T-lag, T-pub.
3. Sequence ClickHouse CPU headroom (ADR-033, R-14/R-15) **before** fixes 2a/2b, because they raise the indexer's ceiling and so the write rate into a ClickHouse that is already at 77% p99; S2 comes first among indexer changes because the 269 s freeze also creates the catch-up burst.
4. Treat the log (option C) as trigger-gated by T-det (E9 passes at >= 99.99% card digests **and** a product requirement for replay), never as a prerequisite for the multi-chain UI.
5. No stage may claim a boot-time reduction until E10 decomposes the 227 s boot.
6. Re-open this ADR with then-current numbers whenever a trigger in `17 section 11.2` fires; each triggered step gets its own ten-field entry.

## Alternatives considered
- Option A (incremental, no seams): cheapest per step but does not enable a key-range split or the EVM identity; S3/S4/S5 are then bought later at higher cost.
- Option B now: best end state on technical merit under every weighting, but L-risk migration, five mechanism changes at once, and its gain over D rests on E1, E5, E8, none run.
- Option C now (rev 2): +$725-935/month Standard (+$1,550-1,660 Premium), XL migration, E9 unrun, and the problem is not throughput; 25-57% of the $2.9k infra-only run-rate.
- Candidate 4 (actor per token): memory benefit is separable (parking), isolation benefit targets a hot token not observed (PA-14-10); XL rewrite of an 81,571-line registry.
- Do nothing: catch-up 105 s lane-bound, p99 ingest lag 117-296 s observed, RSS 80% of limit, 5 OOMKills/7 d.

## Consequences
- Positive: every step is flag-gated and reversible; the seams (S1, S5) make both B and C cheaper later; the ordering spends the first quarter on the failure rows that matter.
- Positive: no new stateful system is introduced.
- Negative: single-process ceiling stays (2.8-4.0x mean on 7 cores, 5.2-7.4x on 13 usable cores); R2 (3x peak hour) is not reachable without ClickHouse work and a larger node.
- Negative: RAM-only derived state (rooms, memory tail, trader books, counter overlay) is lost on crash (F31) until a checkpoint is justified.
- Negative: S5 is a large refactor of 17 parsers' registry reads; D1 risk is controlled only by the zero-diff dual-decode gate.
- Rev-2 documents that say the log is required before a multi-chain UI must be relabelled (PA-15-13).

## Invariants at risk
- D1 (every parsed trade stored exactly once) for 2e/S5; D8 (per-mint fills in on-chain order) for 2a/S3; W3/W6 (dropped row noted and repaid; the fold never blocks on the writer) for 2b/S2; I5 (stale signals) when spill replays old frames.
- W4 (exact-counter overlay and eviction semantics) is the most exposed invariant: 4-6 of the steps touch it.
- D6 (rebuildable): S6 parking must not become the only copy of a card.

## Rollback
- Every fix and seam has an environment flag (pattern P3) and ships dark; turning the flag off restores the previous path.
- The router key can fall back to the four-lane assignment per transaction class.
- The first irreversible step is deleting an old path; this ADR forbids that before the exit criteria for the phase are met.

## How to validate safely in production
- P1 tee replay on ft-1 or the lab cluster at 1x-4x (E1) before any prod flag; staging is a 25% sample and shares the control plane (PA-12-05).
- P2 shadow standby running the new build and writing to scratch tables before it takes the lease; P4 would-lane counters for routing; P6 per-card digests (>= 99.99%).
- One flag per day in prod, standby first, with `ev_*` conservation (ADR-030) as the stop condition.

## Evidence
- PA-15-01, PA-15-04, PA-15-05, PA-15-09, PA-15-10, PA-15-13; PA-14-01, PA-14-02, PA-14-03, PA-14-05, PA-14-09; PA-16-02; PA-03-02, PA-03-12, PA-03-13.
- Doc 15 sections 8, 10, 12; doc 14 section 9; doc 16 section 12.
- Roadmap changes: R-14, R-15, R-17..R-21, R-22, R-25, R-26, R-27, R-29.

## Acceptance criteria
- Phase 1 exits: handover freeze p99 < 10 s with a rehearsed `CH_*` flip; slow handler calls (>= 50 ms) down >= 50% on the same recording; RSS/live <= 1.35; out-of-order fill rate (17,759 per 152.4 M) not higher.
- Each flag-gated fix ships dark, then on the standby (P2), then the leader.
- Zero-diff gate for any parser change (per-venue parsed event sets identical on the tee).
- The trigger table is reviewed quarterly and on any alert in `17 section 11.2`; the review is minuted.
- E1, E4, E10, E2, E3, E6 are run before Phase 2 starts; results recorded here.

## Revisit when
- T-cpu, T-mem, T-lag, T-pub, T-det, T-chain or T-chcpu fires.
- E1 shows marginal cost near 5.75 ms/frame while R2 is planned (then B2 and the larger node move up).
- E9 passes and the product states a replay requirement (then C1-C4 start in shadow).
