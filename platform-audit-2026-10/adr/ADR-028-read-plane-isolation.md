# ADR-028: Read-plane isolation: terminal HTTP out of the ingest process

**Status:** Proposed (audit 2026-10; accepted when the owner signs)  
**Date:** 2026-10-30  
**Stream:** platform audit 2026-10, document 17 (`../17-target-architecture-roadmap.md`)  
**Supersedes:** nothing; chooses the path ADR-008 describes  
**Relates to:** ADR-018, ADR-023, ADR-028; doc 14 section 7; PA-04-07, FM-IX-02, FM-SO-01  
**Rev-2 position:** Uses ADR-008 (`st-market` read models with replicated read models, chain in path) as the destination but does not require the whole of it: separation of the ingest and read processes is the decision; the read-model store is a later choice.

## Context
- The ingest process also serves terminal HTTP (candles 731,242 and snapshot 174,927 requests in 72 h, doc 05 4.6); the read runtime has one worker and nothing bounds in-flight read tasks globally (PA-03, FM-IX-02).
- On 10-27 four pods reached 46 k-102 k alive tasks before OOMKill; the candle flood fed an OOM loop; the emergency edge rule then blocked 252 real IPs for 19 h (FM-SO-01, rank 1).
- #4049 bounds candle pages only; any other read shape reproduces the pattern.
- Restart catch-up after each OOM costs 140-227 s boot, a freeze and a replay burst (cascade 3).
- Doc 14: the read-plane isolation is outside the processing model and no option fixes it by itself (partly, FM-IX-02).

## Decision
1. Move candles, snapshot, board-page and other terminal HTTP read endpoints into a separate process (`st-market` path, ADR-008) with its own memory limit, concurrency bound and shedding; the ingest process keeps only the fold and publication.
2. The read process reads from ClickHouse, the Redis hot set and, where needed, a card view; it does not duplicate the live heap.
3. Edge policy stays per-route budgets with a block-rate alert; never re-add a tight per-IP `/candles` limit (one terminal sends about 2,000 candle requests a minute).
4. In the interim (before the separation): a global in-flight cap on the read runtime and a per-endpoint shed with 429 and an alert on task count.
5. Sequencing: after Phase 1 exits and ADR-033 headroom exists, because the read plane is also a ClickHouse client.

## Alternatives considered
- Bound read tasks only (interim): reduces the failure but keeps the shared fate.
- Keep reading in the ingest process, rely on edge limits: proven fragile on 10-27.
- Full `st-market` multi-chain read models now: larger than needed; separable later.

## Consequences
- Positive: a request pattern can no longer kill ingest; FM-IX-01 loses its trigger.
- Positive: the same process serves EVM read endpoints under `/{chain}/...`.
- Negative: a new process to deploy and monitor; read parity risk; ClickHouse read load may rise slightly.
- Negative: XL if done as full `st-market`; L as a split.

## Invariants at risk
- D2 (rollup identity) and read parity between the in-process and the separated read plane; I5 for any stale price read by bots.
- Memory: the read plane needs its own card view; do not duplicate the 9 GB live heap.
- FM-SO-01: an over-tight edge rule is itself a failure; the shed must be at the origin and observable.

## Rollback
- Route flag per endpoint family (candles, snapshot, board pages); traffic can be sent back to the ingest process.
- The ingest process keeps the old handlers (disabled) until the exit criteria are met.

## How to validate safely in production
- P8 canary routes by percentage; compare responses (hash of body) between old and new for a sample.
- Lab-cluster flood drill: a candle flood must not move ingest lag or RSS of the ingest pod.
- Compare ClickHouse read bytes per endpoint before and after to confirm no duplicate reads.

## Evidence
- FM-IX-02, FM-IX-01, FM-SO-01, PA-03-02 (restart cascade), PA-04-07, PA-10-12, PA-17-11; doc 14 section 7; ADR-008 in rev 2.

## Acceptance criteria
- A synthetic candle flood in the lab cluster does not change ingest lag, RSS or task count of the ingest pod.
- The read process has its own memory limit and a concurrency cap; shed counters and an alert exist.
- Response parity (body hash) between old and new paths on a sample >= 99.9%.
- No edge rule blocks real users: block-rate alert silent for 14 days.

## Revisit when
- The read volume grows such that ClickHouse read headroom is the limit (ADR-033).
- A multi-region edge (rev-2 ADR-007) becomes a requirement.
- Another endpoint family shows the same accumulation pattern.
