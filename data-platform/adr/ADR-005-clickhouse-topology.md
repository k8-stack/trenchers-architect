# ADR-005: ClickHouse topology

**Status:** Accepted 2026-09-12

## Context
Production is one node, no replica, no Keeper, no sharding, unverified backups; ft-1 runs a second ClickHouse for the EVM lane; three services read directly; the write path has ~200× headroom while the read path already hits caps. Vendor guidance (`research/clickhouse-distributed-patterns.md`): scale vertically, then replicate, shard under duress; a Keeper ensemble cannot span regions; databases-per-tenant scale to tens; chain is a natural low-cardinality placement key that no product query crosses.

## Decision
- **One cluster per home region; never stretched.** Edge history = a read replica fed by its own sink group, not ClickHouse replication.
- **Database per VM family** (`pulse`, `pulse_evm`), **`chain` first in every sort key**, **partition by month, never by chain**.
- **Chain is the unit of placement**: a `ch_cluster` field per chain; a chain moves by `BACKUP`/`RESTORE` + cursor reset; no `Distributed` tables, no sharding key, ever.
- **Replicate before anything else**: `Replicated*MergeTree` + 3 dedicated Keeper pods + a second replica, with the router sending the sink to one replica and user reads to the other (the OSS compute-compute separation). Triggers in `scaling-and-capacity-model.md` §9.
- **Chain groups on trigger**: the elephant chain graduates to its own cluster when merge CPU / parts / insert p99 / disk gates fire.
- Sink-written only, sync inserts with dedup tokens; chproxy + workload classes + per-consumer quotas in front of every reader; hot SSD → Blob warm → Parquet cold + `DROP PARTITION`; backups verified by drill (P0).
- ft-1's `clickhouse-evm` is a test fixture; production `pulse_evm` on the home cluster.

## Alternatives considered
- Cluster per chain: 25 Keeper ensembles/backup pipelines for chains that are rounding errors (Coinhall: 23 chains on 4 vCPU); rejected.
- Shared table across VM families with `chain`: u64 lamports and u128 wei in one MV body; rejected (0051 rationale holds).
- Sharding with a `Distributed` table: the hardest-to-reverse decision, for a write path with 200× headroom; rejected.
- ClickHouse Cloud: SharedMergeTree/compute-compute would simplify, but tiering `TO DISK/VOLUME` is unsupported there and cost/control were not evaluated; not chosen now.

## Why
Isolation by database/table/consumer/cluster gives everything sharding would, without a sharding key; replication addresses the actual measured pain (reads killing writes).

## Consequences
Migrations move to `Replicated*` engines with macros; `trades_v2` re-key adds `chain`; repair primitive becomes "replay the range"; chproxy becomes a required component.

## Revisit when
A single chain's data no longer fits one large node even after graduating to its own cluster (then shard *that* cluster by token range — the only case).
