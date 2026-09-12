# ADR-001: Source of truth

**Status:** Accepted 2026-09-12

## Context
Today the only durable record of a decoded Solana trade is the ClickHouse row written by the same process that decoded it, after it was folded into RAM and pushed to browsers; derived state is persisted only as a Redis hash (`registry:snapshot`); the EVM lane's truth is its ClickHouse table plus an in-RAM insert-once set. Redis holds a money ledger, the sole copy of unsigned swaps, per-period leaderboards and a control stream. Nothing states which layer is authoritative for what (`current-state-analysis.md` §2 Q9, `research/code-inventory-redis.md` §A).

## Decision
One owner per layer, and Redis owns none of them:

| Layer | Truth |
|---|---|
| L0 raw observation | the provider / the chain |
| L1 canonical chain event | the chain adapter (sole minter of `event_id` and height markers), durable on the per-chain log (7 d) and in ClickHouse forever (confirmed view) |
| L2 gated view | a pure function of L1 (`SlotGate`) |
| L3 derived state | the state builder, one per chain, checkpoint + cursor |
| L4 user-facing frames | derived from L3; none by contract |
| L5 money | Postgres (+ the chain for our own signatures) |

Rule: L5 never reads L3/L4 as truth. Redis holds caches, derived frames, scalar current state, fenced coordination, the control stream and the money headroom ledger (AOF-backed, home-only) — never the persistence of anything not rebuildable from L1 or L5.

## Alternatives considered
- ClickHouse as the log (append-only `events` table consumers tail): no per-consumer cursors, no backpressure, MVs fold on insert, replay = scans; rejected.
- Redis Streams as the log: RAM-bound retention, ≤ 1 s durability, lossy failover; rejected.
- Keep `registry:snapshot` and add replicas: replicas are async and lossy, and the hash is the fold's only persistence; rejected.

## Why
Every later property (replay, multi-consumer, multi-region, chain onboarding) depends on a fact record that exists independently of any process lifetime, and on knowing which store to believe when two disagree.

## Consequences
The state builder must checkpoint; the sink must be idempotent; Redis loses its snapshot role; a wipe of Redis costs seconds of rebuild and ≤ 1 s of control-stream writes, never data.

## Revisit when
A layer needs a second writer (never expected), or a product requires history at `processed` (then a provisional table with tombstones for that consumer).
