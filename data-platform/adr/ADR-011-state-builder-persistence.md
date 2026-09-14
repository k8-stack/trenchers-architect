# ADR-011: State builder persistence

**Status:** Accepted, rev 2 (2026-09-14).

## Context
- **Solana derived state:** 857,558 cards, ~12.4–14.1 GB RSS, about 16 KB/card all-in (DERIVED: 14.1 GB ÷ 857,558 cards), up 43 % in two days of measurement (D §6.2).
- **Its only persisted form:** Redis `registry:snapshot` + `registry:ledger` (1.06 GB), flushed every second, on a Redis at `maxmemory` (D §7). A past `maxmemory` incident lost 465,945 cards.
- **Consequences today:**
  - HTTP binds only after hydrate, so every deploy is an outage.
  - Resume is disabled, so RAM holes are permanent.
  - EVM derived state (holder ledgers, cohorts, snipers, bundlers) is RAM-only, replayed via RPC catch-up after every restart, and partly rewritten into ClickHouse at 4.5 k rows/s (A risk 9; D §2.3).
  - ft tenants seed their board by copying staging's Redis hash.

## Decision
1. `st-state` checkpoints to a **local PVC** (embedded KV such as redb or RocksDB) every 60 s. Contents: per-chain state, **the chain cursor of the last applied event**, the consumer's dedupe window, and the `(epoch, tick)` clock.
2. The checkpoint is **mirrored to Blob** hourly (48 h retained), so a new node or region can bootstrap without the leader.
3. **Boot:**
   - load the checkpoint;
   - seek the log to the cursor (fall back to the raw spool if the cursor is older than log retention);
   - replay to the live edge;
   - only then take the publishing lease.
   - Target: ≤ 60 s for Solana at today's size.
4. **Leader plus warm standby per chain.** Leadership is a Kubernetes `Lease`; the fencing epoch is minted in Postgres at acquisition (ADR-002). The standby tails the log and keeps a checkpoint; cross-token outputs advance only over complete heights (ADR-014), so the standby is equivalent to the leader. The epoch gates publishing (not the process), and promotion takes ≤ 10 s.
5. **RAM model:** `state_ram = live_cards × heap_per_card + holders × heap_per_holder + fixed`, measured by heap profile. RSS ÷ cards (~16 KB) is only an upper bound, because it includes allocator retention and caches. Today's card growth (+43 % in two days) is driven by eviction policy (`memory_budget` tiered eviction), not load.
6. **Card lifecycle is part of the state contract.** Explicit eviction (dead or dust tokens after N hours idle, configurable per chain) bounds RAM. Evicted cards rehydrate from ClickHouse on demand.
7. **Holder, cohort and bundle state live here, not in ClickHouse.** ClickHouse receives periodic compact snapshots (for example top-N holders per token every M minutes) and confirmed transfer facts, not full rewrites.

## Alternatives considered
- **Redis snapshot** (today): wrong durability class, memory ceiling, shared failure domain.
- **Postgres as the checkpoint:** a GB-scale blob churn per minute on the money database.
- **ClickHouse as the checkpoint:** mutation-heavy and the wrong access pattern.
- **Replay from genesis:** too slow, and provider-dependent.

## Why
The checkpoint belongs to the process that owns the state, keyed by the same cursor as the log, so recovery is deterministic and independent of Redis.

## Consequences
- PVC and Blob mirror per chain.
- A boot sequence test in CI (checkpoint + replay yields identical state digests).
- Registry card eviction policy work.

## Revisit when
- A chain's state exceeds ~60 % of the largest practical node (T7). **Design, written now so the trigger does not start a redesign:** per-token folds shard by key range across N builder processes; cross-token aggregates (boards, cohorts, bundles spanning mints, wallet PnL) move to one aggregator process that consumes the shards' per-token deltas at complete-height boundaries. The aggregator's state is O(active tokens × summary), not O(cards × history).
