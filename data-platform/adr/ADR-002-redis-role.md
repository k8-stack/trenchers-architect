# ADR-002: Redis role — a disposable real-time tier, nothing more

**Status:** Accepted, rev 2 (2026-09-14), amended after independent review. Supersedes rev 1's "single in-region leaf" and rev 2's first draft (`redis-rt` + `redis-coord`).

## Context
Prod Redis is `redis:7-alpine`: 1 replica, AOF off, RDB every 15 min, no auth, `noeviction`, on the same node as the indexer (B §1). It currently serves six workload classes at once:
- the only live bus;
- the fold's checkpoint (`registry:snapshot` 820 MB, `registry:ledger` 239 MB);
- leader locks (one Lua-fenced, six unfenced);
- `swap:idem` (fails open) and `swap:intent` (sole copy);
- the `botcmd` stream (~41 entries);
- sole-copy checkpoints (`backfill7d:*`, `heal:*`, `backfill:trade_pending`, `registry:closed_mints`, `registry:cpmm_watch`) and period leaderboards (B §B1–B2).

Measured on 2026-09-14 (D §7):
- 14.8 k cmd/s;
- 44.7 MB/s in vs 6.0 MB/s out, where attributing the input mostly to bot fan-out is INFERENCE from a truncated sample;
- peak 1.96 GB against 1.95 GB `maxmemory`;
- 104 output-buffer disconnects.

The client is redis-rs 0.27.6, with unbounded pub/sub buffers and no response timeouts (B risk 8).

The repo enforces `maxmemory ≤ container limit / 1.7` because RDB-fork copy-on-write must never trip the OOM killer. The invariant is recorded in `k8s/frankfurt/data/redis.yaml` and enforced by `RedisLimitMaxmemoryDrift`.

Redis's own documentation (F §3) says:
- pub/sub is at-most-once;
- AOF `everysec` can lose about 1 s;
- asynchronous replication loses acknowledged writes on failover, so Redis cannot back fencing tokens.

The independent review (C4, A7, §5.6) showed that a persistent "coordination Redis" would make every Sentinel failover (≥ 30 s) a trading outage, and would not give sound fencing.

## Decision
**Redis is a disposable, per-region, real-time tier (`redis-rt`) and holds nothing that must survive its loss.**

1. **Keep in `redis-rt`:**
   - pub/sub for derived frames (`{chain}:board`, `{chain}:room:{token}`, `bots:events:{user}`, scalar channels);
   - scalar hot caches with TTLs;
   - interest sets (`{chain}:holders:wanted`);
   - non-money rate-limit counters.
   - Loss means STALE frames and client resync, never data loss and never a trading halt.
   - No persistence, no AOF.
2. **Move out of Redis:**
   - **Leadership** → Kubernetes `Lease` objects (etcd, linearizable within a cluster).
   - **Fencing epochs** → a Postgres sequence minted at lease acquisition, monotonic across a standby-home promotion in another cluster. An epoch-mint failure refuses to publish and alerts; it never silently runs unfenced (today's board failure mode, B risk 15).
   - **Money idempotency and prepared-swap intents** (`swap:idem`, `swap:intent`) → Postgres `order_intents`.
   - **`botcmd` control queue** → a Postgres queue (`FOR UPDATE SKIP LOCKED`; low volume).
   - **Derived-state checkpoints** (`registry:snapshot`, `registry:ledger`) → the `st-state` checkpoint (ADR-011).
   - **Sole-copy control cursors** (`backfill7d:*`, `heal:*`, `backfill:trade_pending`, `registry:closed_mints`, `registry:cpmm_watch`) → Postgres control tables or the state checkpoint.
   - **Period leaderboards** → a Postgres award log, with Redis zsets rebuilt as cache.
   - **`wallet:created:*`** → derived from ClickHouse.
3. **Delete:** the aggregate `bots:events` publish (no prod consumer) and dead channels.
4. **Money rate limits** degrade to an in-process limiter on Redis error (bounded over-allowance per pod). The intent row is the real double-spend guard, so money paths do not depend on Redis.
5. **Client rules everywhere:** response timeouts; byte-bounded push consumers; metered drops with a resync contract; Redis never required at boot for ingest, sink or state.
6. **Stage 0 interim** (until the snapshot leaves in Stage 3):
   - raise the container limit to 5 Gi and `maxmemory` to 2.9 GB **together**, keeping the 1.7× invariant, with the alert-rule constant in the same PR;
   - **do not** enable AOF on this instance (an 820 MB hash rewritten every second onto an 8 Gi PVC);
   - `swap:idem` fails closed until it moves.

## Alternatives considered
- **`redis-rt` + persistent `redis-coord` (AOF, Sentinel)** — the rev-2 first draft. Rejected by review:
  - async replication makes fencing epochs repeatable after failover;
  - failover windows halt money paths;
  - it adds a second stateful Redis to operate.
- **One hardened Redis for everything** (rev 1). Rejected: the bus and the guards need opposite contracts.
- **NATS for the bus.** Rejected: CPU is not the problem (0.16 cores), and async-nats buffers are count-bounded (F §2.3).
- **Redis Cluster / Sentinel.** No need once nothing durable lives in Redis.
- **Postgres LISTEN/NOTIFY as the bus.** Payload limits and primary connection budget.

## Why
Once facts, checkpoints, money guards and fencing live in stores built for them, Redis only has to be fast and disposable, and "Redis down" becomes a well-defined, harmless degradation.

## Consequences
- **Postgres gains** epochs, `botcmd` and intents. They are small in volume but are on the capacity model (T18).
- **Leadership code** moves to the Kubernetes Lease API, with the Postgres epoch mint.
- **Leaderboards and control cursors** need Postgres schemas.
- **Edges** run their own `redis-rt`, and nothing crosses regions.

## Revisit when
- `redis-rt` exceeds ~50 % of one core or 100 k msg/s: shard by chain.
- A consumer needs lossless fan-out: it belongs on the canonical log, not Redis.
