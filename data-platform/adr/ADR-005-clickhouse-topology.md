# ADR-005: ClickHouse topology and data model

**Status:** Accepted, rev 2 (2026-09-14).

## Context
Prod (D §6.3, B §4, C §5):
- **Deployment:** one node (24.8.14, 4 vCPU / 24 Gi, 512 Gi disk, 37.5 % used); no replica, no Keeper, **no backups**; blob tier after ~40–60 days.
- **Reads:** 1.08 M SELECTs/day; 2,476 60-second timeouts/day (0.23 %), 1,089 row-limit and 336 byte-limit rejections; memory peak at the 24 Gi limit.
- **Hot query:** one bundle-detection shape uses ~1.1 cores continuously. Per-mint queries read 15–30 M rows because `pulse.trades` is ordered `(slot, signature, event_index)` while serving filters by `mint`. The mint-first projection and `trades_v2` are unapplied.
- **Writes:** ~275 KB/s uncompressed, 5.5 inserts/s.
- **Access:** all workloads share one read-write user; priority profiles exist but are unused; no chproxy; st-api is a second writer.

ft-1 EVM:
- a dedicated ClickHouse by deployment choice, not by code (A §5c);
- the holder snapshot rewrite writes 392 M rows/day (55 GiB) and 142 GiB/day of merges for 1.3 M trades/day;
- candle MVs not applied on the running pod (applied only by a manual `EVM_MV_PASS`; A §1, D §2.2);
- versions skewed (25.3 vs prod 24.8).

Vendor guidance (F §1):
- vertical, then replicas (≥ 2–3), shard last;
- Keeper must not span > ~20 ms RTT;
- parallel replicas are experimental and disabled with `FINAL`;
- lightweight UPDATE is Beta and unsuitable for frequent small corrections;
- zero-copy replication is not recommended;
- insert dedup covers only 10 k blocks or 1 h.

Helius removed ClickHouse from random-key point lookups (E §2.9).

## Decision
1. **One ClickHouse cluster per home region. Never stretched.** Edge history is proxied home. A regional read cluster, if ever needed, is an independent cluster fed by its own sink consumer group.
2. **Topology: 1 shard × 2 replicas + 3 dedicated Keeper pods** across availability zones, Replicated* engines, managed by the ClickHouse or Altinity operator. The sink writes to a preferred replica and fails over to the other on error (sink-side logic, `insert_quorum` left at 1); chproxy routes user reads to the non-preferred replica with fallback (behaviour to be verified in Stage 4, not assumed).
3. **Database per VM family** (`pulse` for SVM, `pulse_evm` for EVM). `chain` is first in every sort key and never in the partition key; partitions are monthly, except a daily partition on the elephant chain's hot fact table where day-granular TTL moves require it (ADR-010).
4. **Chain is the unit of placement.** The registry records `ch_cluster` per chain. The elephant chain graduates to its own cluster by backup/restore plus a sink cursor reset, on the triggers in ADR-012. No `Distributed` tables, no sharding key.
5. **Query-shaped storage before hardware:**
   - facts ordered for their access path (`trades` by `(chain, token, block_time, event_id)`; a wallet-ordered table or projection for wallet reads);
   - rollups via incremental MVs for additive series (candles, daily per-token, per-trader);
   - refreshable MVs for leaderboards and joins;
   - bundle detection and holder state computed by `st-state`, not by scans or snapshot rewrites.
6. **Confirmed view only** (ADR-009). Fact tables are ReplacingMergeTree keyed by `event_id` with deterministic versions (from commitment and correction sequence, never wall-clock), so replays of any age collapse. Additive rollups (incremental MVs) are **not** replay-safe on their own: sink batches are deterministic cursor ranges carrying `insert_deduplication_token = {chain}:{from_cursor}-{to_cursor}` with `deduplicate_blocks_in_dependent_materialized_views=1`, which makes a crash-and-retry within the dedup window (10 k blocks / 1 h, replicated tables) safe for dependent MVs too; **any non-live insert** (a replay older than that window, a DLQ redrive, a `decoder_version` bump, a deep correction) **rebuilds the affected rollup partitions from the fact table** instead of emitting compensating rows. Batches are cut only at complete-height boundaries (ADR-014 §3) and recorded in a `sink_batches` ledger (pending/committed). Fact sort keys contain no block-scoped positions (`pulse.trades_v2` and `pulse_evm.trades` order by `(chain, token, block_time, event_id)`). A re-placed event therefore needs an `is_deleted` row **with its old key**, which the deep-correction runbook writes from the ledger's placement record. The Blob warm tier receives **no plain inserts**: corrections older than the hot window go through a staging table and `REPLACE PARTITION`, because warm parts do not merge. Class-A chains get their own fact table family so rebuilds never rewrite small chains. VersionedCollapsingMergeTree is not used for facts (it cancels +1/−1 pairs but does not remove a replayed duplicate +1); it is reserved for a chain with frequent deep reorgs, and only with a pending/committed checkpoint protocol.
7. **Workload isolation:** chproxy in front of every reader; users per workload (`sink`, `market`, `api`, `ai`, `backfill`, `ops`) with settings profiles and quotas now; workload scheduling (`max_concurrent_queries`, `max_bytes_per_second`) after version alignment, since prod runs 24.8.14 and the minimum version for the workload SQL is unverified. No service holds the admin credential.
8. **Backups before anything else:** native `BACKUP … TO AzureBlobStorage` to a **separate** storage account, daily full plus hourly incremental on hot tables, and a monthly restore drill with row-count parity.
9. **Not ClickHouse:** tx-by-signature and wallet transaction history at scale. Use a Postgres table or an embedded KV index keyed for the lookup, or bound ClickHouse reads by `(chain, wallet|token, time)`.

## Alternatives considered
- **Cluster per chain:** N Keeper ensembles and backup pipelines. Rejected by default.
- **Sharding with `Distributed`:** the least reversible choice, for a write path that is not the bottleneck. Rejected.
- **ClickHouse Cloud (SharedMergeTree):** attractive compute-compute separation, but TTL `TO DISK/VOLUME` is unsupported and Azure prices are unverified (F §1.9). Re-evaluate at the elephant-cluster trigger.
- **A single shared table across VM families:** incompatible numeric domains (u64 lamports vs u128 wei) in MV bodies. Rejected.
- **Replica first, data model later** (rev 1). Rejected: a replica doubles the cost of scanning 30 M rows per request; it does not remove the scan.

## Why
The measured pain is read cost from access-path mismatch and the complete absence of HA and backups. Fixing the data model removes most of the read cost; replication plus backups remove the existential risk; placement by chain gives isolation without a sharding key.

## Consequences
- Migrations move to Replicated engines with macros.
- `trades_v2` cutover per table.
- chproxy becomes mandatory.
- Every service gets a distinct ClickHouse user.
- The ft-1 `clickhouse-evm` stays a test fixture.
- Production EVM data lands in `pulse_evm` on the home cluster.
- Versions align (one version across prod, staging and testing).

## Revisit when
- One chain's hot set does not fit the largest node on its own cluster: shard that cluster by token range, the only sharding case.
- Parallel replicas become GA with `FINAL` support.
- ClickHouse Cloud on Azure proves cheaper including operations.
