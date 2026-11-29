# ADR-025: Card tiering and parking, gated on E5, E6 and E7

**Status:** Proposed (audit 2026-10; accepted when the owner signs)  
**Date:** 2026-10-30  
**Stream:** platform audit 2026-10, document 17 (`../17-target-architecture-roadmap.md`)  
**Supersedes:** nothing; amends ADR-011 decision 6 (explicit card eviction)  
**Relates to:** ADR-018, ADR-024; doc 14 sections 2.5, 4.4, 5.4; PA-14-06, PA-14-10, PA-03-04, PA-03-06  
**Rev-2 position:** Amends ADR-011: rev 2 resolved memory by explicit eviction; this ADR prefers parking (compact form, lazy un-park) over destroying state, but only after three experiments confirm the gain and the cost.

## Context
- 600,158 cards at 9.09 GB live and 16.09 GB RSS (retention 1.77x); every card costs the same 15.2 KB upper bound; only 73,169 cards (12.2%) have a 24 h trade ring (PA-03-04, doc 03 4.1).
- One pod reached 20.39 GB of 21.47 GB (94.9%) in the 10-27 flood; lifetime highwater 19.97 GiB of 20 GiB; 5 OOMKills in 7 d; headroom 1.08 GB at the flood peak (PA-16-01).
- The cap holds RSS flat by evicting: 419,777 'emergency' vs 8,167 'budget' evictions in 7 d; eviction destroys state and causes thin re-adoption (PA-03-06).
- A parked form could free 2.5-7.3 GB of live heap (4.4-12.9 GB RSS at 1.77x) [Modelled upper bound]; bytes per card split is Unknown (E5).
- Memory, not CPU, decides how many chains one indexer holds (PA-16-04).
- Board columns pin cards for 7 days; 145 k token-card lookups/day read cards; counters read a ClickHouse base.

## Decision
1. Do not park yet. Immediately: relabel evictor tiers (2c), enable the existing jemalloc feature after E4, and raise the pod limit from 20 to 24 GiB (+4 GiB; the node has about 11 GiB free) as a bridge.
2. Run E5 (heap profile bytes per structure), E6 (active mints by horizon) and E7 (serialise/deserialise cost) before any parking code is shipped.
3. Then build a **shadow** parked store: a read-only compact form populated in parallel, compared at every would-be un-park.
4. Go live per tier only if E7 shows un-park p99 x un-park rate <= 5% of one worker, the shadow matches, and T-mem has fired (RSS p99 > 85% of limit after the allocator fix, or E5/E6 show >= 2.5 GB recoverable).
5. Parked cards must be rebuildable (a parked card is a checkpoint of idle state, never the only copy); counters keep their ClickHouse base.
6. Rooms stay actors (2,029 tasks already) with the drop-newest policy for a lossy view; no actor-per-token.

## Alternatives considered
- Raise the limit only (option 0): moves the cliff; the node limit sum is already 112% of allocatable.
- Actor per token: bundles isolation (not needed, no hot token observed) with parking; XL rewrite (PA-14-10).
- Out-of-process `st-state` (ADR-011): boot 227 s versus a 60 s target, checkpoint serialisation CPU unmeasured.
- Aggressive eviction: destroys state; thin re-adoption.

## Consequences
- Positive: the one memory lever that does not need an actor model; widens burst headroom.
- Negative: un-park latency on read paths (145 k token-card lookups/day) and board columns must be accounted for.
- Negative: gain unmeasured until E5; the ADR can be 'not adopted' by the experiments.
- Negative: W4 and D2 exposure if a parked card is un-parked stale.

## Invariants at risk
- W4 and D2 (counters) when a card is parked and un-parked; board column indexes pin cards for 7 days.
- D6: a parked card is a checkpoint of idle state, not the only copy.

## Rollback
- Per-tier flag; the shadow store never serves reads until E7 passes; deleting it has no effect on live state.

## How to validate safely in production
- Read-only shadow parked store populated in parallel and compared at every would-be un-park.
- E5 heap profile, E6 active set, E7 offline serialise/deserialise; acceptance un-park p99 x rate <= 5% of one worker.
- Eviction counters by tier before and after; thin re-adoption rate must not rise.

## Evidence
- PA-14-06, PA-14-10, PA-03-04, PA-03-06, PA-16-04, PA-14-09; doc 14 E5, E6, E7.

## Acceptance criteria
- E5 components sum to >= 90% of `st_heap_live_bytes`; E6 reports the active fraction by 1 h / 6 h / 24 h; E7 acceptance met.
- RSS/live <= 1.35 after the allocator fix; burst headroom >= 4 GB at the flood peak.
- Shadow store matches the live card at each would-be un-park (>= 99.99%).
- Thin re-adoption rate and 'emergency' evictions do not rise.

## Revisit when
- E5 shows bytes per card are dominated by structures that cannot be compacted.
- T-mem fires.
- A second chain is planned in the same process (memory then decides, PA-16-04).
