# ADR-001: Source of truth per layer

**Status:** Accepted, rev 2 (2026-09-14). Supersedes rev 1.

## Context
Today the only durable record of a Solana trade is the ClickHouse row written by the process that decoded, folded and published it. If that write drops (8,696 flush errors in 7 days), the fact is gone until `gap_heal` re-walks the chain (D §6.2, B risk 6). Resume is disabled in prod, so RAM state keeps permanent holes (B §1.2). Derived state is persisted only as Redis hashes (`registry:snapshot` 820 MB, `registry:ledger` 239 MB; D §7). Several checkpoints (`backfill7d:*`, `heal:*`, `registry:closed_mints`, `registry:cpmm_watch`) and period leaderboards exist only in Redis (B §B1). On the EVM lane, pushed `stats`/`bar`/`status` values exist only on the wire (A §0.6). Provider replay is not a recovery plan: the LaserStream fork-true window is about 20 min and replay about 24 h (E §2.9).

## Decision
Every layer has exactly one owner and one recovery path (`target-architecture.md` §5):
- **L0'** raw spool (Blob) is our copy of provider frames. Owner: ingest.
- **L1** canonical events are minted only by the adapter, identified by chain cursor plus `event_id`, and carried by the log (7 d).
- **L3** derived state is owned by `st-state`, checkpointed by chain cursor, and rebuilt from checkpoint plus replay.
- **L5** ClickHouse holds the confirmed view and rollups, is replicated and backed up, and can be re-sunk.
- **L6** Postgres owns money, users, intents, and low-volume control cursors that today live only in Redis.
- Redis holds only coordination state that expires or can be rebuilt.

## Alternatives considered
- **ClickHouse as the only durable record** (today). Rejected: the writer drops rows, a replay depends on the provider, and ClickHouse has no backups.
- **The broker as the archive** (long retention). Rejected: retention cost, and backfill through the broker is slow (Goldsky moved backfill to columnar reads for a 12× gain, E §2.5).
- **A separate normalised OLTP database of events.** Rejected: it duplicates ClickHouse and the raw spool with no consumer that needs it.

## Why
It is the smallest set of stores where every fact and every derived value has a tested recovery path that does not depend on a third party's retention.

## Consequences
- Checkpoints move off Redis.
- The adapter becomes the only place that decides event identity and finality.
- Recovery runbooks become "replay from cursor X", which the observability plan must be able to verify.

## Revisit when
A consumer needs history older than the raw spool's retention that ClickHouse does not hold, or a provider offers durable cursors covering our full filter (Triton Fumarole-class products; E §2.10) at lower total cost than our own spool.
