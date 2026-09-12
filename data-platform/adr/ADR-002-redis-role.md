# ADR-002: Redis role

**Status:** Accepted 2026-09-12

## Context
Redis is bus + snapshot + lock + queue + money ledger + caches in one instance; it is not a throughput bottleneck (0.13 cores) but it is an accidental database and the cause class of two OOM incidents (unbounded redis-rs consumers) and one corruption incident (`maxmemory` + `denyoom`, 465,945 cards lost). Redis's own docs: pub/sub is at-most-once, slow subscribers are disconnected at 32 MB/8 MB-60 s, AOF everysec loses ≤ 1 s, replication is async and loses acked writes on failover (`research/streaming-redis-multiregion-ingestion.md` §B).

## Decision
Redis stays as an **in-region leaf**: pub/sub for derived frames (chain-namespaced), the scalar `state:{chain}:{token}` hash, fenced locks and money headroom (fail closed), the `botcmd` control stream, rate limits and caches. It does **not** persist the fold (`registry:snapshot` deleted), transport durable consumers (bots, wallet writer, notifications move to the log / Postgres-first), hold money idempotency (`swap:idem` → Postgres intents), or replicate across regions (edges run an independent leaf filled by a relay). Every consumer is on the RESP3 push path with a bounded sender. AOF `everysec` on the home Redis; per-service ACLs.

## Alternatives considered
- Replace Redis with NATS/Dragonfly/Valkey: moves the same wasted bytes faster; the problem was role and topology, not the broker; rejected.
- Redis Cluster / sharded pub/sub: not needed below 100 k msg/s per instance; deferred with a trigger.
- Redis as the durable log (Streams): rejected (ADR-004).

## Why
It is the right tool for the real-time leaf and coordination, and it is already operated well; what was wrong is what it was asked to persist.

## Consequences
Migration steps R1–R9 in `redis-role-and-migration.md`; Redis-down becomes staleness + paused money paths, never loss; per-region leaves are cheap and independent.

## Revisit when
> 100 k msg/s per instance or > 50 % of a core (shard by chain); a money key needs cross-region semantics (it should not — move it to Postgres instead).
