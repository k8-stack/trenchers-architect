# ClickHouse architecture

*Topology, isolation, write path, read path, tiering, backups and the chain question for the analytical store. Schema facts from `research/code-audit-clickhouse-schema.md`; vendor guidance from `research/clickhouse-distributed-patterns.md`; volumes from `scaling-and-capacity-model.md`.*

---

## 1. Where we are

| Environment | Shape | Facts |
|---|---|---|
| Production | **one** node (`chpoole4`, E4ps_v6 4 vCPU/32 GB, 24 Gi limit, `max_server_memory_usage` 20 GB), P20 512 GiB, 3-tier policy (SSD → `blob_cached` → Azure Blob `ch-cold`), image 24.8.14.39 | no replica, no Keeper, no `Replicated*` engine anywhere in migrations; backup sidecar in the manifest, **drill log empty**, readiness scorecard marks offsite backups and restore drill FAIL; 1.58 cores used; `pulse.trades` 1.38 B rows / 219 GiB, ~3.3 GB/day; reads on `pulse.trades` were 93 % of all server read bytes |
| ft-1 | two nodes: Solana CH (6 GB RSS, 55 % of 64 Gi) + `clickhouse-evm` (6 GB cap, `pulse_evm` only) | `metric_log` merges killed 603 `pulse_evm` inserts in 40 min until removed; the EVM board query reads 7.1 M rows in 9.9 s against a 10 s cap |
| ft-2/ft-3 | none; read ft-1's Solana CH with a SELECT-only user | charts blank when ft-1's CH is down |

Both lanes write **directly from the indexer process** and three services read directly (`st-indexerd` HTTP, `evm-api`, `st-api`) with per-query guards but no proxy, no quotas per consumer, no read/write split.

## 2. Decisions

### 2.1 One cluster per home region; never stretched

A Keeper ensemble must live inside one low-latency region (≤ ~20 ms RTT; ClickHouse's own KB: "keep latency between all regions in two-digit range"; Altinity: "ZooKeeper… should be deployed in one region"). The only active/active multi-region shape is independent per-region clusters fed by the bus. So: **one ClickHouse cluster per home region**; an edge region gets a **read replica fed by the sink** (its own consumer group on the log — a region is a consumer, not a replica) only when the edge needs local history reads. Cross-region `ReplicatedMergeTree` is not used.

### 2.2 Database per VM family, `chain` first in every key

`pulse` (SVM) and `pulse_evm` (EVM) stay separate databases on the same cluster. This is exactly ClickHouse's documented multi-tenancy shape #3 (databases per tenant group), which scales to tens of tenants. The reasons in migration 0051's header hold: u64 lamports vs u128 wei in one MV body is "conditional soup"; per-family numeraire MV ladders; per-family repair primitives. Within a family, chains share tables with `chain LowCardinality(String)` as the **sort-key prefix** — `pulse_evm` already does this everywhere; `pulse.token_card` and every table since R11 do; **`pulse.trades` gets it in the `trades_v2` re-key** (`ORDER BY (chain, mint, block_time, slot, signature, ix_path, sub)`), which also fixes the slot-first key that makes every mint-keyed read a bloom-filtered scan (93 % of server read bytes).

**Partition by month** (`toYYYYMM`) on fact tables, **never by chain**: the partition count must stay in the documented 100–1,000 band across N chains and multi-year retention; `chain` in `PARTITION BY` multiplies parts and manufactures "too many parts". Consequence: the house repair primitive changes from per-day `DROP PARTITION` (cross-chain destructive) to **replay the range from the log** (`ingestion-architecture.md` §6) with `DELETE WHERE chain = ? AND block_time BETWEEN` for the rare case.

### 2.3 Chain is the unit of placement, not of clustering

`clickhouse-evm` per chain would be 25 Keeper ensembles, 25 backup pipelines, 25 `users.d` at 25 chains, for chains most of which are rounding errors (Coinhall: 23 chains, 10 bn rows, 4 vCPU/16 GB). Instead:

- The registry carries `ch_cluster` per chain (`multi-chain-architecture.md` §2).
- Start with **one cluster** (`gwc-a`) holding both families. Production `pulse_evm` for Robinhood is created there; ft-1's `clickhouse-evm` remains a testing fixture whose *node* isolation was the point (the Solana CH is the hottest pod on the tenant), not its database isolation.
- When the cluster trigger fires (merge CPU > 60 % for 6 h, parts > 50 % of `parts_to_throw_insert`, insert p99 > 2 s, disk > 70 %), the elephant chain(s) graduate to `gwc-b` by `BACKUP DATABASE … TO AzureBlobStorage` / `RESTORE` on the target and a sink cursor reset, and the long tail stays on `gwc-a`. No `Distributed` tables, no sharding key, no resharding — ever. Chain is a free, stable, low-cardinality partition of the workload that no product query crosses (portfolio across chains is Postgres).

### 2.4 Replicate before anything else

Vendor guidance is unambiguous: scale vertically, then replicate, shard only under duress. The first structural change to production ClickHouse is **a second replica + three dedicated Keeper pods** (4 GB RAM, fast PV, anti-affinity, never co-located with a server in production, never more than three voting members), engines migrated to `Replicated*MergeTree` with `{shard}`/`{replica}` macros. Triggers: read-path `max_execution_time` hits > 0.1 % of queries, memory-cap kills on the write path caused by reads (measured on ft-1), any HA requirement for history reads, or a required RPO below the log's 7 d. The replica gives the OSS approximation of compute-compute separation: **the router sends the sink to one replica and user reads to the other**. Insert dedup (`insert_deduplication_token`, replicated dedup window) already assumes the replicated form.

### 2.5 Write path: sink, sync inserts, dedup tokens

- Only `ch-sink-{chain}` writes fact tables. Batches ≤ 50 k rows / ≤ 5 s per table (ClickHouse: 10k–100k rows, ~1 insert/s/table); RowBinary; `insert_deduplication_token = "{topic}:{partition}:{first}-{last}"`; `deduplicate_blocks_in_dependent_materialized_views=1`; `non_replicated_deduplication_window` (or replicated) on every fact table **and every MV target**; cursor committed after the ack. Never `async_insert` (it merges inserts with different tokens into one block and destroys retry safety — `clickhouse-runbook.md:37-47`), never Buffer tables, never the Kafka engine (at-least-once, consumers cannot scale independently, limited error handling).
- Sink consumes the **confirmed** view on Solana: no provisional row reaches ClickHouse, so `pulse.*` needs no tombstones and the additive MVs fold each confirmed event once. EVM keeps `ver` + `is_deleted` as an ordinary column (never `ReplacingMergeTree(ver, is_deleted)`, which physically deletes at merge and destroys the audit trail) for `UndoRange`s deeper than the confirmed depth; affected buckets rebuilt by runbook; reads tolerate lingering tombstones (`is_deleted = 0` + `argMax`/narrow `FINAL`).
- Backfill and heal go through the same sink from the backfill topic with the R12 pre-existence probe — the mechanism that stopped the 102.16 % `mint_daily` double-fold.

### 2.6 Read path: proxy, quotas, workload classes

- **chproxy** (or an equivalent) in front of every reader: per-user rate/concurrency limits with `KILL QUERY` on overrun, credential masking, health-checked replica selection, a response cache with thundering-herd protection. Today three services hit :8123 directly with three different guard conventions and three statements with no guard at all.
- **Workload scheduling** (OSS `CREATE WORKLOAD`): `interactive` (terminal reads, weight 9, `max_concurrent_threads`, `max_memory`), `background` (backfills, reconcilers, weight 1), `ai` (`st_ai_ro` model-authored SQL, hard `max_bytes_per_second` and `max_memory`) — the AI relay forwards model SQL uninspected and is the largest unbounded read surface in the system; quotas per consumer role (rows read, bytes, execution time per hour/day).
- The built-in query cache (60 s, transactionally inconsistent) is used for leaderboards and 24 h aggregates only, never for live trades; routing is query-hash-sticky where the cache matters.
- The two heaviest Solana terminal reads (`traders.rs:407/438`, full-lifetime per-mint scan of `pulse.trades`) have a rollup (`trader_pnl_daily`) that is unreachable because it lacks decimal provenance; and three of six Solana MV ladders are built but unread. The `trades_v2` re-key + a decimals-aware `trader_pnl_daily_v2` + `TERMINAL_CANDLE_MV_TRUSTED_AFTER_UNIX` set (the candle MV is effectively off without it) are read-path fixes that need no new infrastructure. Details: `query-architecture.md`.
- The EVM board (`/robinhood/pulse`) is not fixable by tuning: it aggregates every token over 7 days per request. It is replaced by the state builder's board (`target-architecture.md` §4.4); until then the interim is a `(chain, token, bucket)` AggregatingMergeTree `token_board_5m` with `uniqState(trader)`/`argMaxState(price)` and candidate-set-first SQL.

### 2.7 Tiering and retention

| Tier | Medium | Rule | Notes |
|---|---|---|---|
| Hot | local Premium SSD (P20 today; Premium SSD v2 when IOPS bind) | facts 60 d (`pulse`), 60 d (`pulse_evm`, currently **no TTL** — add); derived (candles 30 d, rollups 90 d) DELETE | `perform_ttl_move_on_insert=false` (a volume parameter) so merges happen on fast disk; `ttl_only_drop_parts=1` where partition = TTL unit |
| Warm | Azure Blob volume via `blob_cached` (cache disk 45 Gi SLRU, zero-copy replication explicitly `false`, per-replica prefixes via macros) | `TTL … TO VOLUME 'cold'` after the merge storm | cost is **operations**, not bytes (July 2026 lesson: $250–680/mo op-dominated before the fix); `prefer_not_to_merge=true` on the cold volume |
| Cold | Parquet on Blob (nightly export exists: `cold_export.rs`) + `DROP PARTITION` after verified export | > 1 year, or any chain the product no longer serves interactively | removes parts from Keeper — the resource that actually constrains a 25-chain cluster; queryable via `azureBlobStorage()`/Iceberg |

Never-delete facts (`trades`, `transfers`, `creates`, `graduations`, `cohorts`, `coverage`, `exports`) keep the owner ruling of 2026-07-31 ("start putting them to cold storage because that is cheap") — cold, not gone. The coupled pair `candles_1s` (30 d) vs `trades` (60 d) is rebuildable and stays.

### 2.8 Backups (P0, before any of the above)

The prod manifest carries `altinity/clickhouse-backup:2.8.0` (`server --watch`, 1 h incremental / 24 h full, 180 remote); the docs disagree on whether it is live, the running pod was observed without the sidecar on 2026-09-11, and the drill log is empty. Backups exist when a restore drill into a scratch instance succeeds and row counts match. What to back up: DDL always; non-derivable tables (`pulse.creates`, `graduations`, `cohorts`, `coverage`, `exports`, `token_card`, `pulse_evm.tokens`, `quote_assets`, `image_mirror`, `watermark`) always; `trades` incrementally because re-indexing > 30 days exceeds any sane RTO; derived tables never (rebuild). Replication does not protect against dropping the wrong table on the wrong cluster — with 25 chain-scoped operations that probability goes up 25×.

## 3. Topology over time

```mermaid
flowchart LR
  subgraph T0["Today"]
    A0[("prod: 1 node, pulse")]; B0[("ft-1: pulse")]; C0[("ft-1: clickhouse-evm pulse_evm")]
  end
  subgraph T1["Stage 5 (migration-plan): one home cluster, two families"]
    A1[("gwc-a replica 1<br/>pulse + pulse_evm<br/>sink-written")] --- K1["Keeper ×3 (dedicated)"]
    A1 --- A1b[("gwc-a replica 2: user reads")]
    P1["chproxy: interactive / background / ai workloads"] --> A1 & A1b
  end
  subgraph T2["Trigger-gated: chain groups"]
    A2[("gwc-a: long tail (18 C + 6 B chains)")]; A3[("gwc-b: elephant (solana)")]
    K2["Keeper ×3"] --- A2; K3["Keeper ×3"] --- A3
  end
  subgraph T3["Trigger-gated: edge history"]
    E1[("edge read replica fed by its own sink group")]
  end
  T0 --> T1 --> T2 --> T3
```

## 4. Isolation model, per concern

| Concern | Unit | Mechanism |
|---|---|---|
| Schema / types / numeraire | database per VM family | `pulse`, `pulse_evm` |
| Insert failure blast radius (`parts_to_throw_insert` is per table) | table | one fact table per family; `chain` in the key, not the partition |
| Write rate / backpressure | consumer per chain | `ch-sink-{chain}`; a jammed chain lags its own cursor |
| CPU/disk contention between chains | cluster (chain group) | placement map; trigger-gated graduation |
| Reads vs writes | replica | router: sink → replica 1, users → replica 2 |
| Consumers vs each other | workload + quota | `interactive` / `background` / `ai`; per-role quotas |
| Region | cluster per home region | never stretched; edges fed by the bus |
| Environment | separate cluster per environment (as today) | ft tenants mirror the log, not the database |

## 5. What we do not do

- `Distributed` tables or a sharding key (chain is the placement unit; the write path has ~200× headroom).
- Cross-region replication of ClickHouse.
- ClickHouse Cloud features that do not exist in OSS (SharedMergeTree, compute-compute separation, ClickPipes) — the replica + router is the OSS equivalent.
- Zero-copy replication (experimental, Altinity recommends against; explicitly disabled).
- `async_insert`, Buffer tables, the Kafka engine, unscoped `OPTIMIZE FINAL`, mutations as a repair primitive, lifecycle policies on the Blob container.
- A raw-frame lake in ClickHouse (79 TiB for Solana transactions at CryptoHouse is four orders of magnitude larger than the trades we keep; facts only).
