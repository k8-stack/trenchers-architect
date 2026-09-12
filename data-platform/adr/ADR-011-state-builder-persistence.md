# ADR-011: State builder and its persistence

**Status:** Accepted 2026-09-12

## Context
The fold (`TokenRegistry`, boards, rooms, windows, holder books, candle rings) lives in the ingest process's RAM and is persisted only as `registry:snapshot` in Redis (1.5 GB, gzip per card, every 1 s); a restart is a 60–90 s serving blackout; the 2026-08-11 Redis-full incident corrupted it; tenants seed their boards by copying another environment's hash; the EVM lane ported its own candle/holder logic into the chain crate.

## Decision
- **One state builder per chain** (`st-state-{chain}`), out of the ingest process, consuming the log's provisional view; single writer; leader + warm standby fenced by producer epoch; lease loss stops *publishing*, not the process.
- **Field-class apply**: latest-wins fields at once; additive/monotone at confirmed; structural provisionally with eviction on `DEAD`; reconcilers submit through the builder's queue (removes the clone-mutate-commit race).
- **Persistence = local checkpoint (redb on PVC) every 60 s with per-partition cursors and the dedupe window** + log replay; boot ≤ 1 min; `registry:snapshot` deleted.
- **Outputs**: board ticks/snapshots and room frames to the Redis leaf (rev-5 protocol, per chain), `state:{chain}:{token}` scalar hash, `rt.{chain}.*` subjects for edges, a read runtime for `st-serve`.
- **Shared wire types** (`board_contract`, `room_contract`); the EVM builder is built on them and absorbs the lane's `candles.rs`/`holder_ledger.rs`.
- Shard by partition range only at > 3 M cards or apply p99 > 1 s (serve-side merge designed then).

## Alternatives considered
- Keep the fold in the adapter and just checkpoint: the serving blackout and the ingest/serve coupling remain; rejected.
- One builder for all chains: RAM and tick time sum across chains; rejected.
- Redis replicas for the snapshot: async, lossy, and still a database; rejected.

## Why
Derived state must be rebuildable from the durable log with a bounded procedure, served by something that is not ingesting, and per chain so a bug or a flood is contained.

## Consequences
Builder + serve split (Stage 4) with a dual-path parity gate; `RollingUpdate` for adapters; per-builder PVCs; `board_shadow` parity is the promotion gate.

## Revisit when
The elephant chain crosses the shard trigger.
