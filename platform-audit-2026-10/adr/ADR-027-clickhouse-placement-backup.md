# ADR-027: ClickHouse: backups first, second server for wallet_tracker and the EVM family, replica on trigger, chain-first keys for new tables

**Status:** Proposed (audit 2026-10; accepted when the owner signs)  
**Date:** 2026-10-30  
**Stream:** platform audit 2026-10, document 17 (`../17-target-architecture-roadmap.md`)  
**Supersedes:** nothing; reorders ADR-005 and applies ADR-010  
**Relates to:** ADR-033, ADR-020, ADR-021; doc 07 Part A and C; PA-07-01, PA-07-02, PA-07-03, PA-07-12; PA-01-02  
**Rev-2 position:** Confirms ADR-005's order ('backups first', DB per VM family, `chain` first in keys, no per-chain clusters by default). Defers its 1 shard x 2 replicas + 3 Keeper topology to a trigger (T-chcpu, T-disk). Adds an explicit second-server decision driven by `wallet_tracker`.

## Context
- One pod, one container, no backup, no replica, no `Replicated*` table; 902 GiB (409 GiB on Blob cold tier, 491 GiB on one 1 TiB managed disk); backup manifests exist in `clickhouse.yaml` but are not what runs (PA-07-01).
- `wallet_tracker` (added 2026-10-11, 207-211 GiB, not tiered, 23% of local bytes) grew from about 2 GB/day to about 150-163 GB/day; local disk 55% used; full about 11-01 17:50Z; a full disk is a deadlock (PA-07-02, PA-16-01).
- CPU p99 3.10 of 4 cores; the walker re-inserts rows merges discard (473.7 GB removed vs 122.7 GB new) and hits memory limits (PA-07-15).
- Live server is 20 GB / 24 Gi on E4ps_v6; main's manifest says 40 GB / 48 Gi (never applied); applying it strands the node (PA-07-12, PA-01-02).
- The MCP `ch_query` role cannot see `wallet_tracker`, `wt`, `athprobe`, `scratch_*` (23% of bytes): every console total under-counts (PA-07-03).
- 13 settled days of `pulse.trades` hold duplicate keys and 65 of 464 frozen partitions have 2-14 parts on Blob; the owner-run repair is not applied (PA-07-07).
- Past online PVC expansions had 0 restarts (P20 to P30 on 10-28).

## Decision
1. Backup first: daily backup to a separate account with throttled I/O, retention written down, and one restore drill (small database + one large partition) on the lab cluster (R-02).
2. Free the disk now (R-01): pace or pause the walker; if it cannot pause, expand the PVC online.
3. A second ClickHouse server hosts `wallet_tracker`, `wt` and the future `pulse_evm` (R-15). Tracked-wallet history (`tracked_wallet_trades`, 14.5 GB in Postgres) moves there; Postgres keeps the recent window.
4. Replica / Keeper (ADR-005) only on trigger: T-chcpu with R-14 exhausted, or T-disk with tiering exhausted, or a stated RPO the backup cannot meet.
5. Chain-first sort keys for **new** tables only (`pulse_evm`, new rollups). No relayout of existing Solana `pulse.*` tables until a second EVM chain exists (ADR-020), then via P5.
6. Manifest/live drift is resolved by editing the repo to the live values (or an explicit resize plan) and the drift gate covering `clickhouse.yaml`; nobody applies the main file as is.
7. The ops role visibility gap is closed (grant read on `wallet_tracker`/`wt` metadata to the ops user) so totals are right.
8. Retention: settled partitions older than 60 days continue to tier to Blob; `wallet_tracker` gets its own policy and TTL set with its owner.

## Alternatives considered
- Replica first (rev 2 order): doubles cost, does not protect against bad mutations or drops; not a backup.
- Per-chain ClickHouse clusters by default: unnecessary at 7% volume (rev-2 review).
- Storage policy / TTL only for `wallet_tracker`: does not move CPU, merges or memory.
- Expand the PVC and do nothing else: 9.7 days at 163 GB/day.
- Move `wallet_tracker` to another vendor: a new database product; no evidence requires it.

## Consequences
- Positive: recoverability (D6) for the first time; the trading server sheds a 23% tenant.
- Positive: the EVM database has a home and a backup from day one.
- Negative: about +$190 node +$135 disk (assumed prices) and a 211 GiB migration.
- Negative: two ClickHouse servers to monitor; cross-database queries (if any) need care.
- Negative: backup restore time for 902 GiB is Unknown until drilled.

## Invariants at risk
- D6 (rebuildable from backup or replay), D2 (rollup identity) during migration.
- Backup I/O on a CPU-saturated server: throttle and run at the trough.

## Rollback
- Backup jobs can be disabled; the second server is populated by copy while the old database stays read-only; drop only after verification.
- Chain-first key policy applies to new tables only; no relayout is reversible without a refill.

## How to validate safely in production
- Restore of one small database and one large partition to the lab cluster; record RTO/RPO.
- Copy by partition, compare row counts and sampled digests (P6), switch writers by env.
- Watch `system.parts` by database via the in-pod client (the MCP role cannot see `wallet_tracker`).

## Evidence
- PA-07-01, PA-07-02, PA-07-03, PA-07-07, PA-07-12, PA-07-15, PA-01-02, PA-01-07, PA-01-09, PA-16-01, PA-17-01; FM-PS-01, FM-PS-02, FM-PS-06.
- Doc 07 Part C; doc 15 section 4 (c), A10; ADR-005, ADR-010 in rev 2.

## Acceptance criteria
- `system.backups` shows a successful daily backup; restore drill documented with RTO/RPO.
- Free disk >= 40% and projected full date beyond 30 days; `wallet_tracker` off the trading volume; ClickHouse A growth <= 20 GB/day.
- Second server backed up; MCP/ops console totals equal in-pod totals within 1%.
- Manifest/live drift gate covers `clickhouse.yaml`.
- Row counts and sampled digests equal between old and new `wallet_tracker` before the old copy is dropped.

## Revisit when
- T-chcpu or T-disk fires after ADR-033 work.
- A stated RPO below the daily backup interval.
- A second EVM chain (Solana relayout) or any chain > 50% of Solana's rate.
