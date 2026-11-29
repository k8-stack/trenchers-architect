# ADR-024: Multi-mint ordering: primary mint first; decomposition only after DecodeContext

**Status:** Proposed (audit 2026-10; accepted when the owner signs)  
**Date:** 2026-10-30  
**Stream:** platform audit 2026-10, document 17 (`../17-target-architecture-roadmap.md`)  
**Supersedes:** the ingestion-architecture proposal to send multi-token transactions to lane 0 (rev-2 ingestion-architecture section 5.2 Q3, refuted by doc 14)  
**Relates to:** ADR-018, ADR-023; doc 14 section 5.1; PA-03-15, PA-14-05  
**Rev-2 position:** New. Refutes ingestion-architecture Q3 (lane 0 for multi-token), which copies the measured bottleneck.

## Context
- Lane 0 carries 43% of updates at 1.31 ms: all multi-mint and no-mint transactions (117 and 17 of 533 tx/s) plus control (PA-03-01).
- The per-mint ordering contract is already broken by the router: 8,792 multi-mint out-of-order fills in 7 d (3,374 + 5,418) plus 3,821 single-mint, of 17,759 per 152.4 M fills (PA-03-15, 1.2e-4 of fills).
- Only 'decompose a multi-mint transaction into per-mint events before partitioning' keeps per-mint order for both mints; it needs the parse stage to be independent of registry state, which it is not: parse arms read `pumpswap_pools`, `pending_pumpswap`, `bc_pda_cache`, `evicted_markets` and the quote book (PA-14-05, doc 03 5.2).
- Balancing lanes alone moves the bottleneck from lane 0 to the CPU envelope (PA-14-01).
- Router transactions on EVM (aggregator/router events) would also pin to a lane-0 equivalent (FM-IX-04).

## Decision
1. Multi-mint and no-mint transactions are routed by the **primary mint's** partition (key `(chain, primary mint)`, P=32 static partitions, 8 per worker); control frames and BlockMeta use the control path.
2. The secondary mint of a multi-mint transaction is as weakly ordered as today until decomposition; this is documented as an accepted residual (8,792 per 7 d) and tracked by the existing out-of-order counters.
3. Decomposition into per-mint events (B6) is gated on three things: `DecodeContext` (R-26) exists, E2 shows the share of multi-mint transactions whose mints' hash lanes differ is large enough to matter, and the zero-diff dual-decode gate passes.
4. The `primary mint` rule is a pure function of the decoded transaction and is recorded in the would-lane counter before it is enabled (P4).
5. EVM routing key uses `(chain, asset)` for token-scoped events and `(chain, account)` for wallet-scoped lanes (doc 11 B3).

## Alternatives considered
- Salt multi-mint transactions by signature hash: spreads load but guarantees interleaving across mints' folds.
- Decompose immediately: impossible while parse reads registry state; would be a risky refactor first.
- Keep lane 0 for multi-mint (rev 2): copies the measured bottleneck.
- Global total order via one sequencer: caps throughput at one worker.

## Consequences
- Positive: lane-0 pinning ends; the lane bound rises from 1,556 to at most 3,345 frames/s (the CPU still binds first).
- Positive: the rule is the same key a later work-conserving pool or key-range split needs.
- Negative: hash skew across 4 static workers is accepted until E1/E3 say otherwise.
- Negative: secondary-mint ordering unchanged until B6.

## Invariants at risk
- D8 (per-mint fills in on-chain order), W4 (counter overlay).
- D1 when `DecodeContext` refactors the parsers.

## Rollback
- Per-class routing flag restores lane-0 handling of multi-mint transactions.
- Decomposition (B6) is a separate flag and ships only after E2 shows the need.

## How to validate safely in production
- P4: read `st_indexer_ingest_tx_route_would_lane_total` for 7 days (E2); offline primary-mint distribution on a 1 h recording.
- Out-of-order counters (single-mint 3,821, multi-mint 8,792 per 7 d) must not rise; both-mint order counter must fall once B6 ships.
- Digest compare (P6) between lane and partition runs.

## Evidence
- PA-03-01, PA-03-15, PA-14-01, PA-14-05; doc 14 F3-F6, F26; doc 15 S3; E2 and E3.

## Acceptance criteria
- Out-of-order fill rate (17,759 per 152.4 M baseline) does not rise after R-19.
- Would-lane counters (E2) read for 7 days before the flag; the per-class flag turned on one class at a time.
- Lane-0 busy share falls from 0.342 core to the target in the lane-mix table (lanes within 1.5x of each other).
- Digests (P6) of cards between lane and partition runs >= 99.99% identical.

## Revisit when
- E3 shows a per-mint rate above lane headroom (then B2 leased pool).
- E2 shows decomposition is needed and R-26 is done (then B6).
- A second EVM chain with router/aggregator events appears.
