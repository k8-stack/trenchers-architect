# ADR-012: Scale by trigger, not by intuition

**Status:** Accepted 2026-09-12

## Context
The brief asks for a future-proof architecture without prematurely building a hyperscale system for a testing environment. Measured headroom is large in some places (write path ~200×, Redis ~10×, ingest lanes ~20×) and already exhausted in others (EVM board query at its 10 s cap; per-session egress 7–17× design; reads killing writes on the EVM node).

## Decision
Every capacity step in this package is bound to an alert rule (`scaling-and-capacity-model.md` §9, `multi-region-architecture.md` §10) and is **not built until the rule fires** (sustained 1 h unless stated). The set:

| Step | Trigger |
|---|---|
| Second ClickHouse cluster (elephant chain) | merge CPU > 60 % 6 h · parts > 50 % of throw · insert p99 > 2 s · disk > 70 % |
| ClickHouse replica (read/write split) | serve `max_execution_time` hits > 0.1 % · memory-cap kills caused by reads · HA requirement |
| Log brokers/disk | disk > 60 % at 7 d · produce p99 > 20 ms |
| Shard a state builder | apply p99 > 1 s · cards > 3 M · RSS > 70 % |
| Per-key `/ws` index | > 300 sessions/pod · fan-out CPU > 30 % |
| CDN broadcast shards | egress > 50 MB/s · a room > 10 k viewers · non-EU p75 TTFB > 300 ms after CDN fixes |
| Edge region | CDN shards deployed **and** non-EU p75 > 300 ms |
| Edge ClickHouse replica | edge history p95 > 500 ms sustained |
| Second provider per chain | outage > 10 min · plan > 90 % by day 20 twice |
| Standby home per chain | a provider/region outage > 15 min recurs after provider failover exists |
| Shard Redis pub/sub by chain | > 100 k msg/s per instance · CPU > 50 % of a core |
| Kafka-protocol broker swap | a consumer group needs partition-parallel instances · tiering beyond 7 d required |

What is built without a trigger is only what is *required now* (`architecture-review.md` §4): the safety floor, the contract, the boundary, the demotion of Redis, the process split, the replica/proxy/backups.

## Alternatives considered
- Build the hyperscale shape now: cost, complexity and dual paths for an environment with 47 peak sessions; rejected.
- No triggers ("scale when necessary"): not a policy; rejected.

## Why
The capacity model shows which component saturates first per axis; alerts make those thresholds operational; the architecture is what makes each step a capacity action rather than a redesign.

## Consequences
The alert rules are part of the deliverable; each trigger has a named next step and a runbook stub; the review revisits the thresholds quarterly against measurements.

## Revisit when
Any trigger fires (then act), or measurements show a threshold is mis-set.
