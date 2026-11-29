# ADR-022: Redis split: disposable bus, separate registry-mirror instance, policy order

**Status:** Proposed (audit 2026-10; accepted when the owner signs)  
**Date:** 2026-10-30  
**Stream:** platform audit 2026-10, document 17 (`../17-target-architecture-roadmap.md`)  
**Supersedes:** nothing; amends ADR-002 interim step 6 and decision 2 (checkpoints)  
**Relates to:** ADR-021, ADR-035; doc 06 sections 7, 9 (options 1, 2, 2b, 8); PA-16-03  
**Rev-2 position:** Confirms ADR-002 (Redis is a disposable real-time tier) but replaces its Stage 0 interim (raise limit to 5 Gi and `maxmemory` to 2.9 GB) with a different bridge and changes the destination of the mirror: not the `st-state` checkpoint (deferred) but a separate, byte-budgeted Redis instance that can be retired if CH hydrate suffices.

## Context
- One unauthenticated, unreplicated Redis 7.4.11 pod, `noeviction`, AOF off, RDB `save 900 1`, carries seven workloads (bus, 2.77 GB mirror, locks, `botcmd`, `swap:idem`, `auth:revoked`, about 430 k cache keys) (PA-06-03).
- 85.1% of `maxmemory` (3.393 of 3.985 GB at 10-29 18:00Z), +0.21 to +0.34 GB/day, third full event in 18 days; mirror = 81.5% of memory (registry:ledger 1.68 GB + registry:snapshot 1.09 GB) (PA-06-01, PA-16-01).
- The flush script (EVALSHA, about 3,700 args, 10-44 ms) is 69% of command CPU and stalls every PUBLISH; hourly `HKEYS` 167 ms; fork 112 ms per 15 min (PA-06-05).
- The container limit is 6.5 Gi; the repo rule is `maxmemory <= limit / 1.7`; +1 GB maxmemory needs +1.7 GB limit; 5.0 GB / 8.5 GB buys about 4.7 days (doc 16 section 3.2).
- A second Solana-like chain cannot fit this instance; a Robinhood-like chain takes 0.35 GB (59% of headroom) (PA-16-03).
- `botd:watching` rewrites are 16 MB/s = 53% of Redis ingress and about 80 MB resident (PA-06-10).
- The leader fence uses a fused Lua check that requires the lock and the data on the same instance (doc 06 6.6).

## Decision
1. Bridge now: raise `maxmemory` and the container limit **together** (keeping the 1.7x rule and the alert-rule constant in the same change); do not enable AOF; remove the stale 1.14 GB `temp-233998.rdb`.
2. Cut the mirror's growth with cold-prune / a byte budget (TRE-5451), then move the mirror to its own instance `redis-mirror` with its own `maxmemory`, own RDB, no lock key, no pub/sub.
3. The leader fence uses the Postgres epoch as arbiter: the mirror flush carries the epoch; readers reject a stale epoch; the Lua fence remains for the lock on the bus instance.
4. The mirror is a boot accelerator, rebuildable from ClickHouse `pulse.token_card`; retire it if E10 shows CH hydrate plus frontier replay meets the boot target (doc 06 option 8).
5. Bus instance policy: `noeviction` until every durable item (ADR-021) has left; then `allkeys-lru` becomes allowed and is a separate decision. Auth, named clients and response timeouts (ADR-035) apply to both instances.
6. Reduce bus bytes: `botd:watching` written on change or at a lower cadence; stop folding and publishing pre-warm rooms nobody views (S7).
7. Per-channel publish bytes (`rt_publish_bytes_total{hop}`) are added so the 7.17 TB/72 h unattributed input is explained (ADR-030).

## Alternatives considered
- Raise limits repeatedly (option 0): the fourth raise in 18 days; node ceiling about 4.5 GB; blocks indexer rollouts at the next raise.
- Three Redis pods (bus / mirror / coordination): operations overhead, no replicas, same no-AOF issue; two are enough at these numbers.
- Per-chain Redis now: multiplies every instance; deferred until a second chain exists and is measured (I2).
- Snapshot + event-log hybrid for the mirror: needs a log store; ClickHouse already holds the card image.
- Redis Cluster: no need once nothing durable lives in Redis; no per-key isolation inside one Redis (doc 06 option 9).

## Consequences
- Positive: the main instance falls to about 0.6 GB; the 10-44 ms flush leaves the bus; SUBSCRIBE refusals (seen 10-12) and `-OOM` on guards stop being caused by the mirror.
- Positive: the mirror's bounded failure (slower boot) no longer causes bus outages.
- Negative: one more pod, 4-5 GB node memory (the `dataarm8` node is 64% used but the limit sum is 112% of allocatable).
- Negative: new fence design is untested (PA-17-06); the boot hydrate path changes.
- Negative: until the move lands, the bridge raises the limit sum on a node already over-committed.

## Invariants at risk
- W5 (one indexer leader per epoch): the fence loses same-instance Lua atomicity; arbiter becomes the Postgres epoch checked at flush and by readers.
- D6 (rebuildable): the boot hydrate path changes; a stale mirror must never be mistaken for current state.
- D3: dropping `noeviction` before durable items leave would silently lose guards.

## Rollback
- Mirror target is a flag (P3); dual-write to both instances for 24 h and compare `HLEN` and sampled field digests before the old keys are deleted.
- The bus instance keeps `noeviction` until every durable item has left; `allkeys-lru` is a later, separate decision.

## How to validate safely in production
- P2 shadow standby boots from the new mirror before taking the lease.
- Restart rehearsal on ft-1 / lab: flush script p99 < 5 ms on the bus, RDB fork time and COW measured.
- Watch `used_memory`, `-OOM` counts, leader refresh latency, and `rt_publish_roundtrip_seconds`.

## Evidence
- PA-06-01, PA-06-03, PA-06-05, PA-06-10, PA-06-12, PA-06-15, PA-16-01, PA-16-03, PA-17-06, FM-RM-01, FM-RM-08, FM-RM-03.
- Doc 06 sections 3.4, 6, 9; doc 16 section 3.2; ADR-002 in rev 2.

## Acceptance criteria
- Bus instance used/maxmemory <= 60% for 14 days; `-OOM` replies 0; flush script p99 on the bus < 5 ms or the script no longer runs there.
- Standby boots from `redis-mirror` and takes the lease in a P2 cutover with no `aborted_*` reason attributable to the mirror.
- A stale-epoch mirror flush is rejected in a lab drill.
- `botd:watching` bytes/s down >= 70%; per-channel bytes available.
- No AOF anywhere; `maxmemory <= limit / 1.7` holds on both instances (`RedisLimitMaxmemoryDrift` clear).

## Revisit when
- E10 shows CH hydrate is fast enough (retire the mirror).
- Subscribers per channel > 20 or > 2 regions (bus options reopen).
- T-redis fires again after the move (used > 75% of maxmemory).
