# F: Infrastructure building blocks, primary-source research

**Date:** 2026-09-14. **Scope:** external, primary-source research for the TrenchersAI multi-chain, multi-region data platform redesign (Azure AKS Frankfurt / Germany West Central, arm64 pools, self-hosted ClickHouse, Redis, Supabase Postgres, small team).
**Leads re-verified:** `architect/data-platform/research/clickhouse-distributed-patterns.md` and `streaming-redis-multiregion-ingestion.md` (both 2026-09-12). See section 7 for confirmed / corrected / unsubstantiated.

**Labels:** **FACT** = stated in the cited source (URL on every fact). **INFERENCE** = my reasoning on top of facts. **RI** = RECOMMENDATION-INPUT (a point the architecture docs should weigh; not a decision).
**Pricing:** figures tagged `[retail API]` were pulled on 2026-09-14 from `https://prices.azure.com/api/retail/prices`, region `germanywestcentral` unless stated, USD PAYG, 730 h/month. The Retail Prices API can list stale meters (see section 5.6 on inter-AZ), so treat it together with the public pricing page.

**Current versions as of 2026-09-14 (for reference):** ClickHouse 26.8 LTS; Apache Kafka 4.3.0 (2026-05-22); Strimzi 1.2.0; Redpanda 26.2; NATS server 2.12.x; Redis 8.x (BACKUP command in 8.10); Valkey 9.x; Flink 2.3; Altinity operator 0.27.1 (2026-06-04).

---

## 0. Strongest findings (read this first)

1. **NATS JetStream's default durability does not match "Raft quorum = durable".** Jepsen (NATS 2.12.1, 2025-12-08) found acknowledged writes lost on coordinated power failure. The cause: by default JetStream fsyncs only every 2 minutes but acks right away. A single OS crash plus a partition or pause produced persistent split-brain (#7567, unresolved at publication). Synadia (2025-12-22) will **not** change the default and recommends `sync_interval: always` where loss matters. Anyone choosing JetStream as the durable log must plan capacity with fsync-always.
2. **Azure pricing corrections that change the multi-region cost model.** (a) Traffic between AZs in a region is **free**. Azure dropped the $0.01/GB charge in 2024, so the prior research's $0.01/GB each way is stale, and a self-managed RF3 log across 3 AZs costs nothing extra for replication traffic. (b) **Inter-region is $0.02/GB only within a continent.** Europe to another continent is **$0.05/GB**. Asia to anywhere, including Singapore↔Mumbai, is **$0.08/GB**. Frankfurt↔US-East/Singapore/Mumbai costs 2.5x what the prior model assumed. (c) Global VNet peering is $0.035/GB each way only for Zone-1 regions. Asian regions are $0.09/GB each way.
3. **Event Hubs geo-replication is now documented for Premium *and* Dedicated.** It offers sync (RPO 0) or async modes and replicates consumer offsets. The prior research said it was preview and Dedicated-only. Premium is ~$975/month per PU and 1 PU ≈ 5–10 MB/s. That makes Event Hubs Premium a real managed option at 1–10 MB/s. Past ~20 MB/s with 7-day retention it gets expensive.
4. **Redpanda 26.2 still gates Tiered Storage, Remote Read Replicas, Shadowing (cross-region DR), Cloud Topics, Iceberg, RBAC and Leader Pinning behind the Enterprise license.** Community is BSL. The license price is not public.
5. **Kafka 4.2 (2026-02) made Share Groups (queues) GA.** KIP-1150 Diskless Topics was **accepted 2026-03-02 but has not shipped**; Kafka 4.3 contains no diskless. Tiered storage (GA since 3.9) still ships **no RemoteStorageManager** and does not support compacted topics.
6. **ClickHouse guidance stands: scale vertically, then add replicas, and shard last.** Four refinements. (a) Lightweight `UPDATE` is **Beta** (25.7+, on by default from 25.8), for small changes only (≤~10%), and projections are skipped while patch parts exist. (b) Parallel replicas are still **experimental** and disabled with `FINAL`. (c) Zero-copy replication is "not recommended for production". (d) **Insert dedup tokens only protect within `replicated_deduplication_window` = 10,000 blocks / 3,600 s.** A replay older than an hour is *not* deduplicated by the token, so it has to be absorbed by ReplacingMergeTree versioning or query-time dedup.
7. **Azure Front Door is unfit for a WebSocket fan-out tier.** WebSocket connections last at most **2 hours**, the idle timeout is 5 minutes, and each profile allows **3,000 concurrent global connections**. Cloudflare supports WebSockets on all plans but can drop connections during its deploys, so clients must reconnect.
8. **async-nats (Rust) bounds subscriber buffers by message count only.** The default is 65,536 messages and there is no byte bound. This is the same unbounded-memory shape as the Redis pub/sub backlog incidents: a bound of 65,536 × a large payload is effectively no bound.

---

## 1. ClickHouse (self-managed, OSS)

### 1.1 Replication, Keeper, failure behaviour
- **FACT** — "If ClickHouse Keeper is unavailable when a server starts, replicated tables switch to read-only mode." By default an INSERT waits for one replica; use `insert_quorum` for more. "For each INSERT query, approximately ten entries are added to ZooKeeper through several transactions" (per block of up to 1,048,576 rows). "Duplicating data in different datacenters is the main goal of replication." — https://clickhouse.com/docs/engines/table-engines/mergetree-family/replication
- **FACT** — Keeper: "for a 3-node cluster, it will continue working correctly if only 1 node crashes"; if too many nodes are lost, "Raft will stop working", and a forced single-node recovery mode is "your last resort"; use hostnames, not IPs ("Changing hostname is equal to removing and adding the server back"). With `force_sync`, the log storage disk should be local. Four-letter commands `mntr`, `srvr`, `cons`, `lgif` are available for monitoring. — https://clickhouse.com/docs/guides/sre/keeper/clickhouse-keeper
- **FACT** — Dedicated Keeper hosts are strongly recommended in production; ≥3 nodes; "4GB RAM is generally enough". — https://clickhouse.com/docs/architecture/cluster-deployment
- **FACT (Altinity)** — Do not run more than 3 voting Keeper nodes (observers excluded); use dedicated fast disks for the log; Keeper slowness is usually a symptom of schema/usage problems such as too many partitions or tiny frequent inserts. — https://kb.altinity.com/altinity-kb-setup-and-maintenance/altinity-kb-zookeeper/ , https://kb.altinity.com/altinity-kb-setup-and-maintenance/altinity-kb-zookeeper/clickhouse-keeper/
- **FACT** — Multi-region: "The short answer is 'yes'. However, we recommend keeping latency between all regions/datacenters in two-digit range, otherwise write performance will suffer"; US↔Europe is given as the case that would suffer. — https://clickhouse.com/docs/resources/support-center/knowledge-base/cloud-services/multi-region-replication
- **FACT (Altinity)** — AZs for write replicas and Keeper need "consistent round-trip latency of 20 milliseconds or less". — https://docs.altinity.com/operationsguide/availability-and-recovery/availability-architecture/
- **FACT** — Azure P50 RTT, 30 days to 2026-07-30: Germany West Central → West Europe 11 ms, North Europe 26 ms, Poland Central 23 ms, **East US 94 ms**, **Central India 139 ms**, **Southeast Asia 166 ms**; Southeast Asia→Central India 53 ms; East US→Southeast Asia 224 ms; East US→Central India 198 ms. — https://learn.microsoft.com/en-us/azure/networking/azure-network-latency
- **INFERENCE** — Frankfurt↔US-East at 94 ms is technically "two-digit" but is exactly the transatlantic case ClickHouse warns about, and it is 4–5x Altinity's 20 ms bound. Keeper must not span Frankfurt and any other target region. A Keeper ensemble can span AZs inside Germany West Central.
- **RI** — One Keeper ensemble per region per cluster: 3 dedicated pods, anti-affinity across AZs, local/fast PV. Cross-region "replication" should be separate clusters fed from the log, not ReplicatedMergeTree across regions.

### 1.2 Sharding vs vertical vs replicas
- **FACT** — "ClickHouse doesn't automatically shard, and re-sharding your dataset will require significant compute resources"; use "the largest server available to prevent having to re-shard"; vertically scale all replicas "prior to adding additional replicas"; ≥3 replicas per shard (2 with EBS); target CPU 10–20% for analytics; memory:storage 1:100–1:130 for high-volume/long retention, 1:30–1:50 for frequent access. — https://clickhouse.com/docs/guides/sizing-and-hardware-recommendations
- **FACT** — Sharding without replicas: "losing one of the hosts renders us unable to serve queries". — https://clickhouse.com/docs/architecture/horizontal-scaling
- **FACT** — Parallel replicas (`enable_parallel_replicas`, `cluster_for_parallel_replicas`, `max_parallel_replicas`) are described as experimental with known limits: "disabled with FINAL", projections not used, weak with JOINs/CTEs, no gain on small scans. — https://clickhouse.com/docs/deployment-guides/parallel-replicas
- **INFERENCE** — Parallel replicas are the only "scale reads without sharding" tool in OSS, and they don't work with `FINAL`, which is the reorg-correct read path. Don't plan capacity around them for ReplacingMergeTree tables.
- **RI** — Scale in this order: bigger node → second/third replica (HA + read split) → separate cluster per chain-group (isolation) → shard only a single table that cannot fit on the largest node. Topology table in 1.10.

### 1.3 Inserts
- **FACT** — Batch ≥1,000 rows, ideally 10,000–100,000; about one insert per second; sync inserts are safe to retry with identical batch contents and order. — https://clickhouse.com/docs/best-practices/selecting-an-insert-strategy
- **FACT** — Defaults: `parts_to_delay_insert` 1000, `parts_to_throw_insert` 3000, `max_parts_in_total` 100000, **`replicated_deduplication_window` 10000**, **`replicated_deduplication_window_seconds` 3600**, `non_replicated_deduplication_window` **0**, `allow_remote_fs_zero_copy_replication` 0. — https://clickhouse.com/docs/operations/settings/merge-tree-settings
- **FACT** — Async inserts: adaptive busy timeout is on by default since 24.2 (50 ms min, 200 ms max OSS; 1000 ms Cloud). Since **26.2**, `deduplicate_insert` (default enabled) applies automatic dedup to sync *and* async inserts on tables with dedup logs. Recommended `async_insert=1, wait_for_async_insert=1`; with `wait_for_async_insert=0` the server acks once data is buffered, "without waiting for it to reach storage". — https://clickhouse.com/docs/optimize/asynchronous-inserts
- **INFERENCE (important nuance)** — Block-level dedup keeps hashes for only the last 10,000 blocks or 1 hour. `insert_deduplication_token` makes a *fast* retry idempotent. It does **not** make a replay from a cursor hours old idempotent. Plain (non-replicated) MergeTree has dedup off by default (window 0). Long replays must rely on ReplacingMergeTree `ver` plus query-time dedup.
- **FACT** — Kafka options: ClickPipes is at-least-once and managed only (Cloud/BYOC); the Kafka Connect Sink is listed as "Exactly-once" and can be self-hosted; the Kafka table engine is at-least-once, "Can't be scaled independently from the ClickHouse server", and is the stated self-hosted low-barrier option. — https://clickhouse.com/docs/integrations/kafka
- **RI** — The external batching consumer (1 insert/s/table, 10k–100k rows) stays the right pattern. Commit log offsets only after a successful insert, and keep replay windows under 1 h, or make tables replay-safe via versioning.

### 1.4 Reorg retraction engines
- **FACT** — ReplacingMergeTree: dedup only at merge; `FINAL` has overhead, less when filtering on key columns; PREWHERE isn't applied with FINAL when WHERE doesn't use key columns; `do_not_merge_across_partitions_select_final=1` cut an example from 2.338 s to 0.994 s; since 23.12, no cross-partition merging when the partition key is a prefix of the sorting key; `OPTIMIZE ... FINAL CLEANUP` for `is_deleted` is still **experimental** (`allow_experimental_replacing_merge_with_cleanup`). — https://clickhouse.com/docs/guides/replacing-merge-tree
- **FACT** — CollapsingMergeTree uses `Sign` ±1; production reads should aggregate with `sum(Sign * x)`; FINAL is "not recommended for use with large amounts of scanned data". — https://clickhouse.com/docs/engines/table-engines/mergetree-family/collapsingmergetree
- **FACT** — CollapsingMergeTree "allows only strictly consecutive insertion"; VersionedCollapsingMergeTree "allows inserting the data in any order with multiple threads" using a `Version` column. — https://clickhouse.com/docs/engines/table-engines/mergetree-family/versionedcollapsingmergetree
- **INFERENCE** — Reorg UNDO maps naturally onto VersionedCollapsingMergeTree: write a −1 row with the same version for each undone event. Readers use `sum(sign)` aggregates, which stay correct before merges and never need FINAL. This suits additive aggregates (volumes, counts). ReplacingMergeTree with `is_deleted` suits "latest state" tables. Both need parallel writers to be safe, which rules out plain CollapsingMergeTree.

### 1.5 Lightweight deletes / updates
- **FACT** — Lightweight `UPDATE` is **Beta**. It works on MergeTree/Replacing/Collapsing/VersionedCollapsing (+Replicated/Shared) and needs `enable_block_number_column` and `enable_block_offset_column`. It can't update primary/partition-key columns. "Projections will not be used if there are patch parts". It is meant for small updates (~10% of the table); frequent small updates risk too many parts; it adds SELECT overhead (~40 bytes/updated row of patch data). — https://clickhouse.com/docs/reference/statements/update
- **FACT** — Introduced in 25.7 (experimental), enabled by default as Beta in 25.8 (PR #85952). — https://clickhouse.com/blog/updates-in-clickhouse-2-sql-style-updates (ClickHouse blog; version detail as reported in https://clickhouse.com/blog/clickhouse-release-25-07)
- **FACT** — Lightweight DELETE writes a `_row_exists` mask; "Deleting large volumes of data with the lightweight DELETE statement can negatively affect SELECT query performance"; tables with projections need `lightweight_mutation_projection_mode`; for frequent deletes use partitioning + `DROP PARTITION`. — https://clickhouse.com/docs/guides/developer/lightweight-delete
- **RI** — Don't use lightweight UPDATE/DELETE for reorgs. Reorgs are frequent and small, and the too-many-parts risk and projection loss conflict with the hot path. Reserve them for rare corrections (GDPR, bad backfill).

### 1.6 Projections vs MVs vs refreshable MVs
- **FACT** — Projections are hidden tables kept in sync; they cost a second write; no joins/WHERE/separate TTL; lightweight updates/deletes aren't supported with projections. — https://clickhouse.com/docs/data-modeling/projections
- **FACT** — Incremental MVs are insert triggers on the left-most table; no backfill; joins raise insert latency. — https://clickhouse.com/docs/materialized-view/incremental-materialized-view
- **FACT** — Refreshable MVs periodically recompute (replace or `APPEND`), support dependencies between views, and are intended for complex joins, batch denormalization, and dbt-like DAGs. — https://clickhouse.com/docs/materialized-view/refreshable-materialized-view
- **INFERENCE** — Candles: incremental MV into AggregatingMergeTree. Leaderboards/top-holders/joins against token metadata: refreshable MV (seconds–minutes). Alternate sort orders on the same table (e.g. by wallet): projection, unless the table also needs lightweight updates.

### 1.7 Partitioning and ORDER BY
- **FACT** — Partitioning is for data management; aim for "fewer than 100 - 1,000 distinct values"; queries across all partitions can be slower than no partitioning. — https://clickhouse.com/docs/best-practices/choosing-a-partitioning-key
- **FACT** — ORDER BY: low-cardinality/high-selectivity columns first; 4–5 keys usually enough. — https://clickhouse.com/docs/best-practices/choosing-a-primary-key
- **INFERENCE** — `PARTITION BY toYYYYMM(ts)` with ~25 chains × 24 months = 600 partitions if chain is *added* to the partition key. That sits at the top of the band, and part counts multiply by active partitions under insert. Prefer `PARTITION BY toYYYYMM(ts)` with `ORDER BY (chain, token, ts)`, or a database per chain-group with chain omitted from the partition key.

### 1.8 Object storage, tiering, zero-copy, backup
- **FACT** — "Zero-copy replication is disabled by default in ClickHouse version 22.8 and higher. This feature is not recommended for production use." "Object storage (e.g. disk = 's3') does not imply shared metadata." Azure Blob disks support connection string, shared key, or managed identity. The cache disk is LRU. `s3_plain_rewritable` (24.4+) supports inserts/merges but not mutations or replication. — https://clickhouse.com/docs/operations/storing-data
- **FACT** — TTL `TO DISK/VOLUME` is not supported in ClickHouse Cloud; TTL applies at merges (`merge_with_ttl_timeout` 14400 s). — https://clickhouse.com/docs/guides/developer/ttl
- **FACT** — Native `BACKUP ... TO AzureBlobStorage('<conn>/<url>', '<container>', '<path>', ...)`; incremental backups need all prior backups to restore; ON CLUSTER supported. — https://clickhouse.com/docs/operations/backup
- **FACT** — `clickhouse-backup` (Altinity) supports Azure and object-disk tables via provider-side copy, with a warning about high network traffic when CopyObject is incompatible. — https://github.com/Altinity/clickhouse-backup
- **FACT `[retail API]`** — GPv2 Blob Hot LRS stored $0.0196 → $0.0188 → $0.018/GB-month (volume tiers); Hot write ops $0.054/10K; read ops $0.0043/10K.
- **RI** — With zero-copy off, every replica stores its own copy of object-disk parts. Object tiering multiplies Blob bytes by the replica count. Parquet export + `DROP PARTITION` for cold history stays the cheaper path.

### 1.9 Isolation, routing, Kubernetes
- **FACT** — Workload scheduling covers CPU (`max_concurrent_threads`, `max_cpus`, `max_cpu_share`), IO (`max_bytes_per_second`), `max_concurrent_queries`, `max_queries_per_second`, and memory reservation (experimental). "CPU scheduling is not supported for merges and mutations yet." Queries select a leaf workload via the `workload` setting (settings profiles can default it). — https://clickhouse.com/docs/operations/workload-scheduling
- **FACT** — chproxy: MIT, HTTP-only, "not an official ClickHouse project". — https://github.com/ContentSquare/chproxy ; features https://www.chproxy.org/
- **FACT** — ClickHouse Inc. now ships an **official Kubernetes operator** (Apache-2.0) with CRDs `ClickHouseCluster` and `KeeperCluster`; it needs cert-manager. — https://github.com/ClickHouse/clickhouse-operator , https://clickhouse.com/blog/clickhouse-kubernetes-operator
- **FACT** — Altinity operator 0.27.1 (2026-06-04, FIPS-enabled), 0.27.0 (2026-05-08: CHI can reference CHK by name), 0.26.3 (2026-04-17). — https://docs.altinity.com/releasenotes/altinity-kubernetes-operator-release-notes/
- **FACT** — SharedMergeTree (Cloud): replicas don't talk to each other; metadata lives in Keeper, data in shared storage; faster scale-up/down; `SYSTEM SYNC REPLICA LIGHTWEIGHT` for read-your-writes. — https://clickhouse.com/docs/cloud/reference/shared-merge-tree
- **UNVERIFIED (secondary)** — ClickHouse Cloud list prices (compute unit = 8 GiB RAM/2 vCPU; ~$0.2181 Basic / $0.2985 Scale / $0.3903 Enterprise per unit-hour; storage ~$25.30/TB-month) come from third-party teardowns, e.g. https://dev.to/beton/clickhouse-pricing-teardown-2026-209h . The official billing doc gives only examples and no per-unit rates: https://clickhouse.com/docs/cloud/manage/billing/overview . Azure-specific rates were not verified.

### 1.10 ClickHouse topology options (INFERENCE, built on the facts above)

| Option | Writes | HA | Ops cost | When |
|---|---|---|---|---|
| A. 1 shard × 1 replica per region | local | none (restore/re-index) | lowest; still needs Keeper for Replicated engines | dev/staging, derivable-only data |
| **B. 1 shard × 2–3 replicas, 3 Keeper, 3 AZs** | local, any replica | survives 1 node/AZ; reads split across replicas | moderate | **default for prod per chain-group** (vendor guidance) |
| C. Multiple clusters by chain-group (each = B) | local | blast radius per group | N × Keeper, N × backups | when one chain dominates ingest/merges |
| D. N shards × 2 replicas + Distributed | sharding key | yes | highest; resharding is painful | only when one table exceeds the largest node |
| E. Replicas across regions sharing Keeper | cross-region Keeper commits | brittle | high | **avoid** (above latency guidance) |
| F. Independent cluster per region fed from the log | local | per region | = B per region | multi-region reads |
| G. ClickHouse Cloud (SharedMergeTree) | managed | managed | $ (unverified Azure price) | reference design / buy-vs-build check |

---

## 2. Durable logs and streams

### 2.1 Apache Kafka 4.x
- **FACT** — Kafka 4.0 is KRaft-only. KRaft: "typically select 3 or 5" controllers; `2N+1` to tolerate N failures; combined mode "not recommended in critical deployment environments"; dynamic quorum (KIP-853, `kraft.version=1`); controller sizing "5GB of main memory and 5GB of disk space on the metadata log director is sufficient". — https://kafka.apache.org/42/operations/kraft/
- **FACT** — Tiered storage production-ready in 3.9 (with KIP-950 disablement, KIP-956 quotas). — https://kafka.apache.org/blog/2024/11/06/apache-kafka-3.9.0-release-announcement/
- **FACT** — Current (4.2) limitations: "Apache Kafka doesn't provide an out-of-the-box RemoteStorageManager implementation"; "No support for compacted topics"; tiering must be disabled on all topics before disabling at broker level. — https://kafka.apache.org/42/operations/tiered-storage/
- **FACT** — Azure Blob RSM plugins are third-party: Aiven https://github.com/Aiven-Open/tiered-storage-for-apache-kafka , LinkedIn https://github.com/linkedin/kafka-remote-storage-azure (from prior research; repositories exist).
- **FACT** — 4.2.0 (2026-02-17): "Kafka Queues (Share Groups) is now production-ready" (RENEW ack, lag metrics); Streams server-side rebalance GA; Streams DLQ support in exception handlers; Java 25. — https://kafka.apache.org/blog/2026/02/17/apache-kafka-4.2.0-release-announcement/
- **FACT** — 4.3.0 (2026-05-22): follower fetch from tiered offset, `cordoned.log.dirs`, coordinator buffer limits; no diskless topics. — https://kafka.apache.org/blog/2026/05/22/apache-kafka-4.3.0-release-announcement/
- **FACT** — KIP-1150 Diskless Topics accepted 2026-03-02 (9 binding votes); implementation is in KIP-1163 (core) and KIP-1164 (coordinator); no release date; Aiven's Inkless fork is the reference implementation. — https://aiven.io/blog/kip-1150-accepted-and-the-road-ahead , https://cwiki.apache.org/confluence/display/KAFKA/KIP-1150:+Diskless+Topics
- **FACT** — Idempotent producer and `acks=all` are defaults since 3.0 (KIP-679). — https://cwiki.apache.org/confluence/display/KAFKA/KIP-679%3A+Producer+will+enable+the+strongest+delivery+guarantee+by+default
- **FACT** — EOS read-process-write uses transactions within Kafka; for external systems, store the offsets with the output so that "both data and offsets are updated, or neither is". — https://docs.confluent.io/kafka/design/delivery-semantics.html
- **FACT** — Strimzi removed ZooKeeper support from 0.46; the latest line is **1.x** (1.2.0 supports Kafka 4.2.0–4.3.1 and broker cordoning; Restricted PSS by default). — https://strimzi.io/kraft/ , https://github.com/strimzi/strimzi-kafka-operator/releases
- **UNVERIFIED** — The prior research's "remote reads fetch one partition at a time per fetch request" is not in the current 4.2 limitations list. Treat it as possibly fixed or undocumented and benchmark it.

### 2.2 Redpanda
- **FACT** — Docs version 26.2. Community is BSL ("Users cannot provide Redpanda as a commercial streaming or queuing service to others"; converts to Apache 2.0 four years after each merge). Enterprise (RCL) features: Audit Logging, **Cloud Topics**, Continuous Data Balancing, Intra-Broker Balancing, Fetch Read Coalescing, FIPS, GBAC, **Iceberg Topics**, Kerberos, **Leader Pinning**, OIDC, **Remote Read Replicas**, RBAC, Schema Registry Authz, Server-side Schema ID Validation, **Shadowing**, **Tiered Storage**, Topic Deletion Control, Topic Recovery, Whole Cluster Restore; operator Stretch Clusters are also gated. New clusters get a 30-day trial; after expiry "Topics cannot be created or modified to enable Tiered Storage"; "Only one trial license is permitted per email and business domain." — https://docs.redpanda.com/current/get-started/licensing/overview/
- **FACT** — Shadowing (25.3, Nov 2025): async, offset-preserving, whole-cluster replication (topics, configs, consumer offsets, ACLs, schemas) to a hot standby in another region; built into the broker, no MirrorMaker2. — https://docs.redpanda.com/current/manage/disaster-recovery/shadowing/overview/ , https://www.redpanda.com/blog/25-3-enterprise-disaster-recovery
- **FACT** — Supports x86_64 and AArch64; ≥2 physical cores/node, ≥2 GiB/core; XFS/ext4; local NVMe strongly recommended; one node per broker; K8s ≥1.27. — https://docs.redpanda.com/streaming/current/deploy/redpanda/kubernetes/k-requirements/ , https://docs.redpanda.com/streaming/current/deploy/redpanda/manual/production/requirements/
- **UNVERIFIED** — The Enterprise license price is not published.

### 2.3 NATS JetStream
- **FACT (Jepsen, 2025-12-08, NATS 2.12.1)** — Default `sync_interval` means NATS "calls fsync to flush data to disk only once every two minutes, but acknowledges messages immediately". Coordinated OS crashes lost "roughly thirty seconds of writes: 131,418 out of 930,005 messages". Truncation/bitflips in `.blk` files on a minority of nodes lost acknowledged writes (679,153 of 1,367,069 in one test; #7549). Snapshot corruption made nodes delete stream data (#7556). A single OS crash plus pauses/partitions caused persistent split-brain (#7567). Stream deletion on process crash in 2.10.20–22 was fixed in 2.10.23 (#6888). — https://jepsen.io/analyses/nats-2.12.1 , https://github.com/nats-io/nats-server/issues/7564 , https://github.com/nats-io/nats-server/issues/7567
- **FACT (Synadia response, 2025-12-22)** — Keeps the 2-minute default ("one size often does not fit all"); recommends `sync_interval: always` for high-durability needs; clustering fixes in 2.11/2.12, peer-removal fixes in 2.12.3. — https://www.synadia.com/blog/jepsen-nats-2-12-1
- **FACT** — `sync_interval: always`: "a explicit sync will occur on every write", degrading max throughput. In 2.12, with `always`, replicated streams sync WAL entries but not upper stream-layer writes. — https://docs.nats.io/reference/2.12/config/jetstream/sync_interval , https://nats.io/blog/nats-server-2.12-release/
- **FACT** — License: after the 2025 dispute, NATS stays Apache-2.0 under CNCF; Synadia will not fork under BSL. — https://www.cncf.io/announcements/2025/05/01/cncf-and-synadia-align-on-securing-the-future-of-the-nats-io-project/
- **FACT** — Dedup via `Nats-Msg-Id` within `duplicate_window` (default 2 minutes); "Exactly Once" = dedup + double-ack (`AckSync`). — https://docs.nats.io/using-nats/developer/develop_jetstream/model_deep_dive , https://docs.nats.io/reference/config/jetstream/limits/duplicate_window
- **FACT** — Leaf nodes need a JetStream **domain**, otherwise a leaf "extends the hub's JetStream rather than running its own"; cross-domain copying uses mirrors/sources. — https://docs.nats.io/running-a-nats-service/configuration/leafnodes/jetstream_leafnodes
- **FACT** — Cross-cluster (mirror/source) consistency is eventual. — https://www.synadia.com/blog/multi-cluster-consistency-models (prior research)
- **FACT** — Client slow consumers: "Rust sets a single `subscription_capacity` on the connection options that applies to every subscription"; "Rust and C# cap message count only, not bytes"; "The Rust client defaults to a 65,536-message buffer per subscription"; most clients drop on overflow and fire the async error callback. — https://docs.nats.io/learn/resilient-clients/slow-consumers
- **FACT** — No native object-storage tiering (open requests). — https://github.com/nats-io/nats-server/issues/4871
- **INFERENCE** — JetStream's multi-region primitives (mirrors, sources, leaf nodes, gateways) are still the best of the self-hosted options. Its durability defaults and unresolved split-brain issue argue against it as *the* system-of-record log for ClickHouse. It remains strong as a regional fan-out/edge bus fed from a durable log.

### 2.4 Azure Event Hubs
- **FACT** — Quotas (page 2026-02-05). Standard: 1 MB message, 7-day retention, 84 GB/TU, 40 TU, 32 partitions, ingress billed per million events, Capture priced separately. Premium: 1 MB, 90 days, 1 TB/PU, 16 PU, 100 partitions/hub (200/PU namespace), ingress and Capture included. Dedicated: 20 MB, 90 days, 10 TB/CU, 1,024 partitions/hub. Geo-replication: Premium and Dedicated. Kafka consumer groups: 1,000/namespace. — https://learn.microsoft.com/en-us/azure/event-hubs/event-hubs-quotas
- **FACT** — 1 TU = ingress 1 MB/s or 1,000 events/s, egress 2 MB/s or 4,096 events/s; exceeding it throttles with ServerBusy. "One PU and one event hub (100 partitions) can approximately offer core capacity of ~5-10 MB/s ingress and 10-20 MB/s egress." Per-partition planning: Standard ~1 MB/s in, Premium/Dedicated ~1–2 MB/s in. Standard partition count can't change after creation. — https://learn.microsoft.com/en-us/azure/event-hubs/event-hubs-scalability
- **FACT** — Kafka endpoint: Kafka 1.0+ protocol; Standard/Premium/Dedicated; **Transactions: public preview, Premium/Dedicated**; Kafka Streams preview; compression Premium/Dedicated, gzip only; idempotent producers supported; "at-least once" is a core tenet; generated SAS tokens unsupported on the Kafka endpoint. — https://learn.microsoft.com/en-us/azure/event-hubs/azure-event-hubs-apache-kafka-overview
- **FACT (page 2026-07-10)** — Geo-replication: "available on the Premium and Dedicated tiers only". Primary-secondary; the secondary is not readable or writable. Sync mode = RPO 0 but availability tied to both regions. Async = configurable max lag, throttles the primary if exceeded. Consumer offsets replicated for Kafka. Customer-initiated promotion "typically completes in under two minutes". Premium pays for the same PUs in the secondary plus per-GB replication. Same-continent secondary recommended. — https://learn.microsoft.com/en-us/azure/event-hubs/geo-replication
- **FACT `[retail API]`** — Standard TU $0.03/h; Standard ingress events $0.028/M; Standard Capture $0.10/h; Premium PU $1.336/h; Dedicated CU $6.849/h; Premium/Dedicated extended retention $0.13/GB-month; Geo Replication Zone 1 transfer $0.09/GB. A meter "Standard Kafka Endpoint $0.09/h" (effective 2018) also exists; the public page doesn't show it, so its applicability is **unverified**.

### 2.5 Diskless / object-store Kafka
- **FACT** — WarpStream produce latency (vendor doc): S3 Standard p50 250 ms / p99 500 ms; S3 Express p50 <80 / p99 <150 ms; **Azure Premium Blob p50 <100 / p99 <100 ms with lightning topics**. Premium blob storage costs "10x higher", so new data lands in premium and compacts to standard. — https://docs.warpstream.com/warpstream/kafka/advanced-agent-deployment-options/low-latency-clusters
- **FACT** — WarpStream pricing (BYOC): write $0.01/GiB uncompressed for the first 50 TiB/month, then $0.0075…; storage $0.01/GiB (0–50 TiB), $0.0085 (50–300 TiB)…; cluster tiers Dev $0.0345, Fundamentals $0.1725, Pro $0.52083 "per 15-minute interval" (the page wording is ambiguous; unit **unverified**); no networking charges for BYOC. Owned by Confluent since 2024. — https://www.warpstream.com/pricing , https://www.confluent.io/press-release/confluent-acquires-warpstream-to-advance-next-gen-byoc-data-streaming/
- **FACT** — AutoMQ OSS: Apache-2.0, v1.5.5; README lists "S3 or any S3-compatible storage, such as MinIO"; default deployment has "hundreds of milliseconds of latency"; single-digit ms is Enterprise. AutoMQ's own Azure article tells readers to "confirm Azure object storage support boundaries for the target deployment". — https://github.com/AutoMQ/automq , https://www.automq.com/blog/kafka-on-azure-blob-storage-architecture-options-and-tradeoffs
- **FACT** — Bufstream was acquired by CoreWeave (2026-05-08). — https://buf.build/blog/coreweave-acquires-bufstream
- **INFERENCE** — On Azure specifically, WarpStream is the only diskless option with documented native Azure Blob support and low-latency numbers. AutoMQ OSS on Azure Blob is not documented. Kafka diskless topics are at least one release away.

### 2.6 Redis Streams as a log
- **FACT** — Streams support at-most-once and at-least-once; pub/sub is at-most-once. — https://redis.io/docs/latest/develop/pubsub/
- **FACT** — Default AOF `everysec` "may lose 1 second of data"; RDB-only means losing "the latest minutes"; replication is async, and `WAIT` doesn't make Redis CP ("acknowledged writes can still be lost during a failover"); `min-replicas-to-write` only bounds the loss window. — https://redis.io/docs/latest/operate/oss_and_stack/management/persistence/ , https://redis.io/docs/latest/operate/oss_and_stack/management/replication/
- **INFERENCE** — Memory-bound retention plus a lossy failover rules Redis Streams out as the replayable source of truth. Streams fit short work queues where the producer can re-derive.

### 2.7 Log options comparison (facts cited above; ratings are INFERENCE)

| | Kafka 4.x (Strimzi) | Redpanda 26.2 | NATS JetStream 2.12 | Event Hubs Premium | WarpStream (BYOC) | Redis Streams |
|---|---|---|---|---|---|---|
| License | Apache-2.0 | BSL core; Enterprise for tiering/DR | Apache-2.0 (CNCF) | managed | commercial | AGPLv3/RSAL/SSPL (Redis 8); Valkey BSD |
| Durability default | RF3, `acks=all`, idempotent (3.0+ default) | Raft/partition, fsync on ack | **ack before fsync (2-min default)**; Jepsen loss/split-brain | managed, AZ | object store before ack | ≤1 s AOF; lossy failover |
| Ordering | per partition | per partition | per stream (subject filters) | per partition | per partition | per stream key |
| Producer dedup | idempotent producer (PID+seq) | same (Kafka API) | `Nats-Msg-Id` 2-min window | idempotent producer | Kafka API | none built-in |
| Transactions / EOS | yes (Kafka→Kafka) | yes | dedup+double-ack | **preview** | per vendor | MULTI only |
| Offsets | `__consumer_offsets` | same | server-side consumer state | service (geo-replicated) | service | PEL per group |
| Replay depth | disk, or unbounded w/ tiering (3rd-party RSM) | unbounded w/ Enterprise tiering | disk only | ≤90 d, 1 TB/PU incl. | object store | RAM |
| Cross-region | MM2 (DIY) | **Shadowing (Ent.)** | mirrors/sources/leaf/gateway | geo-replication (Premium+) | multi-region (Ent.) | none |
| Queue semantics | Share groups GA 4.2 | Kafka API (share groups support unverified) | work-queue retention | no | Kafka API | consumer groups |
| Ops on AKS | 6+ stateful pods; Strimzi 1.x mature | 3 pods, NVMe preferred | lightest | none | stateless agents | already run |
| p99 produce | low ms (disk) | low ms | low ms (worse with fsync always) | managed (unpublished) | ~100 ms Azure Premium Blob | sub-ms |
| Disqualifier here | ops surface; tiering plugin | license cost opaque | durability defaults + open Jepsen issues | $$ at ≥20 MB/s; transactions preview | latency for bot path; vendor | not a log |

---

## 3. Redis's recommended role

- **FACT** — Pub/sub is at-most-once: "If the subscriber is unable to handle the message ... the message is forever lost"; for stronger guarantees see Streams. Sharded pub/sub (7.0) "restricts the propagation of messages to be within the shard", unlike global pub/sub where "each message propagates to each node". — https://redis.io/docs/latest/develop/pubsub/
- **FACT** — `client-output-buffer-limit pubsub 32mb 8mb 60` default. — https://raw.githubusercontent.com/redis/redis/7.4/redis.conf
- **FACT** — Persistence: "use both persistence methods ... if you want a degree of data safety comparable to what PostgreSQL can provide"; AOF-only is discouraged; Redis ≥7 uses multi-part AOF; **Redis 8.10 adds the `BACKUP START/SEAL/LIST/CLEANUP` family** for online, cluster-staggered backups. — https://redis.io/docs/latest/operate/oss_and_stack/management/persistence/
- **FACT** — A master with persistence off plus auto-restart can wipe all replicas; disable auto-restart in that setup. — https://redis.io/docs/latest/operate/oss_and_stack/management/replication/
- **FACT** — Sentinel needs a majority of Sentinels to fail over (a 2-Sentinel setup can split-brain); Cluster loses acked writes during partitions ("last failover wins"). — https://redis.io/docs/latest/operate/oss_and_stack/management/sentinel/ , https://redis.io/docs/latest/operate/oss_and_stack/reference/cluster-spec/
- **FACT** — Client-side caching (tracking): the default mode keeps a server-side invalidation table (memory ∝ keys × clients; evicting an entry sends an invalidation); BCAST mode keeps no server memory but CPU ∝ prefixes; RESP3 pushes invalidations on the same connection; on connection loss, **flush the local cache**; put a max TTL on every cached key; beware the two-connection race (use a placeholder). — https://redis.io/docs/latest/develop/reference/client-side-caching/
- **FACT** — Redis 8 (2025-05-01) adds **AGPLv3** alongside RSALv2/SSPLv1 and folds JSON/TimeSeries/Query Engine into core. — https://redis.io/blog/agplv3/
- **FACT** — Valkey 9.0 (2025-10-21): atomic slot migration, multiple databases in cluster mode, pipelining memory prefetch up to +40% throughput. — https://www.linuxfoundation.org/press/valkey-9.0-delivers-performance-and-resiliency-for-real-time-workloads
- **FACT** — Dragonfly is BSL 1.1. — https://www.dragonflydb.io/docs/about/license
- **HONEST GAP (unchanged)** — No single redis.io sentence says "don't use Redis as the primary DB". The case rests on the durability and consistency facts above.

### Redis roles table (INFERENCE / RI)

| Role | Fit | Conditions |
|---|---|---|
| Hot cache in front of CH/PG | **Good** | TTLs everywhere; data re-derivable; client tracking with flush-on-disconnect |
| Real-time fan-out (pub/sub) to WS servers | **OK, lossy by design** | sharded pub/sub in Cluster; clients resync from snapshot/cursor on gap; watch output buffer limits |
| Rate limits, locks, sessions | Good | loss = brief over-allowance; don't use Redis locks for money-moving exclusivity without fencing |
| Short work queues (Streams + consumer groups, XAUTOCLAIM) | OK | producer can re-emit; bounded MAXLEN/MINID |
| Durable event log / system of record | **No** | ≤1 s AOF loss, async failover loss, RAM-bound retention |
| Cross-region replication | No (OSS) | per-region Redis rebuilt from the regional log |

---

## 4. Stream processing correctness

- **FACT** — Exactly-once delivery is impossible in general; practical systems "fake it" with idempotent messages or dedup. — https://bravenewgeek.com/you-cannot-have-exactly-once-delivery/ (prior research; blog, not vendor)
- **FACT** — Kafka EOS covers Kafka-to-Kafka; external sinks must commit offsets atomically with output. — https://docs.confluent.io/kafka/design/delivery-semantics.html
- **FACT** — Transactional outbox: messages are sent "if and only if the database transaction commits"; the relay may publish duplicates, so consumers must be idempotent. — https://microservices.io/patterns/data/transactional-outbox.html
- **FACT** — Flink credit-based flow control: "If a receiver cannot keep up, its available credits will eventually hit 0 and stop the sender", isolating backpressure per logical channel. — https://flink.apache.org/2019/06/05/a-deep-dive-into-flinks-network-stack/
- **FACT** — Flink 2.3 event time: "A Watermark(t) declares that event time has reached time t ... there should be no more elements ... with a timestamp t' <= t"; late elements handled via allowed lateness; operator event time = min of inputs. — https://nightlies.apache.org/flink/flink-docs-stable/docs/concepts/time/
- **FACT** — Kafka 4.2 Streams adds DLQ support in exception handlers. — https://kafka.apache.org/blog/2026/02/17/apache-kafka-4.2.0-release-announcement/
- **FACT** — Firehose emits `new`/`undo`/`irreversible` steps; the cursor carries block number+hash, the last irreversible block, and the step; clients "can resume streaming from any cursor, even if the block was on a fork that has since been abandoned". — https://firehose.streamingfast.io/firehose/architecture/data-flow
- **FACT** — Event Hubs forced failover: offsets may differ within max lag; "Some data might have duplicate processing and you must handle it on the client side." — https://learn.microsoft.com/en-us/azure/event-hubs/geo-replication
- **INFERENCE / RI**
  - Aim for **effectively-once via idempotent sinks**, not transactions. Every sink write should be keyed by a natural id including `block_hash`. The ClickHouse dedup token covers fast retries (≤1 h window). Engine versioning (Replacing `ver`, VersionedCollapsing `sign/version`) covers long replays.
  - **Checkpoint = (log offset, chain cursor)** committed *after* the sink acknowledges. Store it in the sink itself where possible (e.g. a ClickHouse `ingest_checkpoints` ReplacingMergeTree row in the same batch) so the offset and the data move together.
  - **DLQ**: a per-consumer poison topic/stream with the original offset/cursor and error. Alert on DLQ rate. Never block a chain's partition forever on one bad event.
  - **Backpressure end to end**: bounded channels by *bytes* (not only count; see async-nats), a producer spool when the log rejects writes, and credit/pull-based consumers (Kafka fetch, JetStream pull `max_bytes`) instead of push pub/sub.
  - **Reorgs as stream semantics**: UNDO is an event, not a delete. Downstream builders emit compensations (−1 rows, version bumps). Watermark = last irreversible block (slot finality), not wall-clock.

---

## 5. Multi-region architecture

### 5.1 Control plane / data plane, static stability, cells
- **FACT** — "In a statically stable design, the overall system keeps working even when a dependency becomes impaired"; the EC2 data plane keeps traffic working while its control plane is impaired; pre-provision rather than launch during recovery. — https://aws.amazon.com/builders-library/static-stability-using-availability-zones/
- **FACT** — Control planes do CRUDL, data planes serve traffic and have higher availability goals; avoid control-plane actions during recovery. — https://docs.aws.amazon.com/wellarchitected/latest/reliability-pillar/rel_withstand_component_failures_avoid_control_plane.html
- **FACT** — Cells: "Each cell is independent, does not share state with other cells"; the partition key should match the service's "grain"; the cell router is "the thinnest possible layer"; the control plane provisions cells and migrates customers; cells don't necessarily need more infra. — https://docs.aws.amazon.com/wellarchitected/latest/reducing-scope-of-impact-with-cell-based-architecture/what-is-a-cell-based-architecture.html
- **FACT** — xDS: "the last known configuration received by Envoy will persist until the connection is reestablished"; delta xDS sends only changes; eventual consistency with ACK/NACK. — https://www.envoyproxy.io/docs/envoy/latest/api-docs/xds_protocol
- **FACT** — Cloudflare 2023 core-DC outage: the data plane kept working while the control plane and analytics died; remediation was to remove data-plane dependencies on core DCs. — https://blog.cloudflare.com/post-mortem-on-cloudflare-control-plane-and-analytics-outage/
- **RI** — Global config (flags, chain registry, feature toggles, routing tables) should be **pushed to each region and cached with last-known-good semantics** (the xDS model). A region should run on stale config if Frankfurt is gone. Regional data planes (log consumers, ClickHouse replicas, WS servers) must not make synchronous calls to Frankfurt on the request path.

### 5.2 What to replicate globally vs keep regional (INFERENCE / RI)
- **Global (small, control-plane):** users/accounts (home-region pinned, see residency), bot configs, feature flags, chain/token metadata, routing tables. Push with versioning; propagation lag of seconds is acceptable.
- **Regional (large, data-plane):** normalized chain event log replicas, ClickHouse derived tables, Redis caches, WS session state. Rebuild from the log, don't replicate DB-to-DB.
- **Single home region (writer):** anything money-moving (orders, wallet ops, bot execution). Route writes to the home region, or give the chain's home region the executor. Active-passive with a tested promotion.

### 5.3 Traffic steering
- **FACT** — Cloudflare geo steering: country/region on all plans, PoP steering Enterprise-only; ordered pool failover; "pool sets" recommended for new setups. — https://developers.cloudflare.com/load-balancing/understand-basics/traffic-steering/steering-policies/geo-steering/
- **FACT** — Cloudflare WebSockets: supported on all plans; Cloudflare deploys may terminate connections; idle connections are closed; use heartbeats. — https://developers.cloudflare.com/network/websockets/
- **FACT (page 2026-07-17)** — Azure Front Door WebSocket: Standard/Premium; idle timeout 5 min; "remain open for no longer than two hours"; "each Azure Front Door profile supports up to 3,000 concurrent global connections"; no SSE. — https://learn.microsoft.com/en-us/azure/frontdoor/standard-premium/websocket
- **FACT** — Front Door config changes can take up to 15 minutes to propagate (~30 min back-to-back); HTTP keep-alive timeout 90 s; unicast routing replaced anycast; no gRPC to origin. — https://learn.microsoft.com/en-us/azure/frontdoor/front-door-faq
- **RI** — Keep Cloudflare as the global steering and WS edge. Front Door's WS limits disqualify it for the realtime tier. Clients must treat reconnect as normal: resume from sequence/cursor, snapshot on gap.

### 5.4 Postgres (Supabase) multi-region
- **FACT** — Supabase Read Replicas: async replication with lag; read-only (`select`); the API load balancer geo-routes to the closest DB since 2025-04-04; replicas serve only REST `GET`; Auth, Storage and Realtime can't use replicas; recommended for read-heavy (80%+) workloads or geographic distribution. — https://supabase.com/docs/guides/platform/read-replicas
- **INFERENCE** — Supabase replicas give regional *reads* only. Writes and Auth stay in the primary region, so user-facing writes from Singapore pay ~166 ms RTT to Frankfurt. Pin user writes to a home region, or keep write paths async.

### 5.5 Latency (Azure P50 RTT, ms, 30 days ending 2026-07-30) — https://learn.microsoft.com/en-us/azure/networking/azure-network-latency

| from \ to | West Europe | East US | East US 2 | Central India | Southeast Asia |
|---|---|---|---|---|---|
| Germany West Central | 11 | 94 | 93 | 139 | 166 |
| East US | 83 | — | 8 | 198 | 224 |
| Central India | 139 | 201 | 204 | — | 53 |
| Southeast Asia | 169 | 224 | 228 | 53 | — |

### 5.6 Azure data transfer pricing (CORRECTED)
- **FACT** — Bandwidth page: "Data transfer within same Availability Zone: Free". Inter-region: NA↔NA **$0.02/GB**, Europe↔Europe **$0.02/GB**, Asia↔Asia **$0.08/GB**; "From Europe to other continents" **$0.05/GB**; "From Asia to other continents" **$0.08/GB**. Internet egress Europe: first 100 GB/month free, next 10 TB **$0.087/GB** (Microsoft network routing). — https://azure.microsoft.com/en-us/pricing/details/bandwidth/
- **FACT `[retail API]`** — `Bandwidth Inter-Region` meters: "Intra Continent Data Transfer Out – Europe" $0.02; "Inter Continent Data Transfer Out – NAM or EU To Any" $0.05 (first 5 GB free); "– ASIA To Any" $0.08; "Intra Continent – Asia" $0.08; South America $0.16.
- **FACT (secondary, with primary link)** — Azure stopped charging for data transfer across availability zones (announced ~June 2024): InfoQ https://www.infoq.com/news/2024/06/azure-az-transfer-fees/ citing https://azure.microsoft.com/en-us/updates/update-on-interavailability-zone-data-transfer-pricing/ (the primary update page didn't render for fetching). The Retail API still lists `Standard Inter-Availability Zone Data Transfer In/Out` at $0.01 (effective 2021-01-01). **INFERENCE:** those are legacy meters; the public page has no inter-AZ charge. Confirm on an actual invoice.
- **FACT `[retail API]`** — VNet peering: intra-region $0.01/GB in and out; **global peering germanywestcentral $0.035/GB in and out; southeastasia/westindia/southindia etc. $0.09/GB each way**.
- **INFERENCE** — Replicating 20 MB/s (52.6 TB/month) Frankfurt→US East or →Singapore over normal inter-region transfer costs ~**$2,630/month** at $0.05. Singapore→Mumbai costs ~$4,200 at $0.08. Frankfurt→another EU region costs ~$1,050. At 1 MB/s these become ~$131, ~$210 and ~$53. Replicate compacted/derived streams, not raw firehoses.

---

## 6. Observability for data pipelines

- **FACT** — Google SRE Workbook pipeline SLOs: freshness ("X% of data processed in Y" / "oldest data is no older than Y"), correctness via golden data, isolation of high-priority data, and **end-to-end** measurement because "customers only care about the SLO for the sum of all stages". — https://sre.google/workbook/data-processing/
- **FACT** — Burrow evaluates lag over a sliding window (default 10 committed offsets): OK if any lag in the window is zero; **STALLED/ERROR** if the offset doesn't move and lag is flat or rising; **WARNING** if offsets advance but lag never decreases; **STOPPED/ERROR** if the time since the last commit exceeds the window's span. It argues MaxLag thresholds aren't objective. — https://github.com/linkedin/Burrow/wiki/Consumer-Lag-Evaluation-Rules , https://github.com/linkedin/Burrow/wiki
- **FACT** — OTel messaging semconv is in **Development** status (not stable); PRODUCER spans for create/send, CONSUMER for process, CLIENT for receive/settle; attach creation context to every message header; batches use **span links** as "the default mechanism to correlate producers and consumer(s)". — https://opentelemetry.io/docs/specs/semconv/messaging/messaging-spans/
- **FACT** — Kafka 4.2 adds share-group lag metrics; Event Hubs geo-replication exposes a `ReplicationLag` log metric in seconds. — https://kafka.apache.org/blog/2026/02/17/apache-kafka-4.2.0-release-announcement/ , https://learn.microsoft.com/en-us/azure/event-hubs/geo-replication
- **RI** —
  - **Freshness SLI per chain per region** = now − event time of the newest row visible in the serving table, and separately now − chain head time. Report both, so "chain halted" isn't mistaken for "pipeline stalled".
  - **Lag in time, not offsets**: stamp `ingest_ts` at the decoder; each consumer exports `now - ingest_ts` of its last committed record (Burrow-style state machine on top).
  - **Trace sampling across the log**: inject W3C traceparent in the message header; consumers create a CONSUMER span with a *link*. Sample at the decoder (e.g. 1 in N blocks), not 100%.
  - **Reconciliation**: per (chain, block range) row-count and hash parity between the log (count of events per block) and ClickHouse (`count()` by block). Run on finalized ranges only; alert on mismatch; feed the DLQ/replay tool.

---

## 7. Cost table (~1 and ~20 MB/s ingest, 7-day retention, Germany West Central, USD/month; INFERENCE built on cited unit prices)

Assumptions: raw bytes (no compression credit), 7 days = 605 GB/replica at 1 MB/s and 12.1 TB/replica at 20 MB/s; 52.6 TB written per month at 20 MB/s. Self-managed RF3 across 3 AZs (inter-AZ free). Unit prices: D4ps_v6 $0.168/h ($123), D8ps_v6 $0.335/h ($245), Premium SSD v2 $0.00013/GiB-h ($0.0949/GiB-month), Blob Hot GPv2 $0.0188/GB, Blob write $0.054/10K — all `[retail API]`; Event Hubs and WarpStream as cited in section 2.

| Option | ~1 MB/s | ~20 MB/s | Notes |
|---|---|---|---|
| Kafka (3 brokers + 3 controllers, local PSSDv2) | ~$800 (3×D4ps $368 + 3 small controllers ~$185 + 3×800 GiB $228) | ~$5,600 (3×D8ps $734 + controllers $185 + 3×16 TiB $4,665) | disk dominates at 20 MB/s |
| Kafka + tiered storage (1 day local, 7 d Blob) | ~$700 | ~$1,850 (brokers $734 + ctrl $185 + 3×2.5 TiB $730 + Blob 12.1 TB $227) | + Blob ops; 3rd-party RSM |
| Redpanda Community (no tiering) | ~$600 | ~$5,400 | 3 nodes, no controllers |
| Redpanda Enterprise (tiering) | ~$500 + license | ~$1,700 + license | license price not public |
| NATS JetStream R3 (fsync always) | ~$600 | ~$5,400 | no tiering; fsync-always throughput needs benchmark |
| Event Hubs Standard | ~$120 + storage overage (2 TU $44 + events $74 at 1k ev/s) | ~$1,300 + overage (25 TU $548 + events $736 at 10k ev/s) | 84 GB/TU included; 32-partition cap; overage rate not captured |
| Event Hubs Premium | ~$975 (1 PU, 1 TB incl.) | ~$3,000–5,200 (2–4 PU + 8–10 TB × $0.13) | geo-replication doubles PUs + $/GB |
| Event Hubs Dedicated | ~$5,000 (1 CU) | ~$5,000 (1 CU, 10 TB incl.) | only sensible well above 20 MB/s |
| WarpStream BYOC (Azure) | ~$700–1,100 | ~$1,300–1,700 (write $489 + storage ~$110 + agents $368 + Blob $227 + PUT ops ~$170 + cluster $126–504) | cluster-fee unit ambiguous; Premium Blob for low latency adds cost |
| Cross-region copy of the stream | $53 EU / $131 EU→US/SG / $210 SG↔IN | $1,050 / $2,630 / $4,200 | per destination region |

---

## 8. Prior research (2026-09-12): confirmed / corrected / unsubstantiated

### Confirmed
- ClickHouse: vertical first, then replicas, avoid resharding; ≥3 replicas; multi-region "two-digit range" guidance; zero-copy not recommended; parts thresholds 1000/3000; async insert recommendation; Buffer tables discouraged; partition cardinality 100–1,000; Kafka engine caveats; workload scheduling exists in OSS; compute-compute separation is Cloud-only; native BACKUP to AzureBlobStorage.
- Kafka: KRaft-only 4.0; 3/5 controllers; combined mode discouraged; tiered storage GA 3.9 with no built-in RSM and no compacted topics.
- Redpanda: Tiered Storage, Remote Read Replicas and Shadowing are Enterprise-gated; 30-day trial (the 26.2 list is longer, adding Cloud Topics, GBAC, Iceberg, Leader Pinning).
- Event Hubs quotas, TU definition, Premium PU $1.336/h, Standard ingress $0.028/M, Kafka transactions still preview.
- Redis: pub/sub at-most-once; sharded pub/sub scope; 32mb/8mb/60 buffer; AOF everysec ≤1 s; async replication loses acked writes; Redis 8 AGPL; Valkey 9 features.
- Firehose new/undo/irreversible cursors; AWS static stability and cell definitions; Cloudflare geo steering.

### Corrected
1. **Inter-AZ transfer** is free (2024 change), not $0.01/GB each way. The retail meters are legacy.
2. **Inter-region $0.02/GB** applies only within a continent. EU→other continents is $0.05; Asia→anywhere and Asia↔Asia are $0.08. The prior "$2,074/month per chain at 40 MB/s" is right only for EU↔EU. EU→US/Asia is ~$5,200.
3. **Global VNet peering "$0.07/GB round trip"** holds only for Zone-1 region pairs. Asian regions are $0.09/GB each way.
4. **Event Hubs geo-replication** is not "public preview, Dedicated only". It is documented for Premium and Dedicated with sync/async modes (page 2026-07-10).
5. **NATS JetStream "Strong within a cluster (Raft quorum)"**: the defaults ack before fsync (2-min interval), Jepsen lost acked writes and hit split-brain, and fsync-always is needed.
6. **async-nats "byte-bounded"**: `max_bytes` exists for JetStream pull fetches, but the core client subscription buffer is count-only (65,536 messages default).
7. **AutoMQ "documented Azure support"**: the OSS README documents only S3/S3-compatible; Azure Blob support is BYOC/enterprise or unclear.
8. **`insert_deduplication_token` makes replay idempotent**: only within 10,000 blocks / 3,600 s (replicated) and not at all on non-replicated MergeTree by default (window 0).
9. **Async insert busy timeout 200 ms**: adaptive 50–200 ms since 24.2; 26.2 adds `deduplicate_insert` for async.
10. **Blob Hot LRS ~$0.045–0.049/GB-month**: GPv2 Hot LRS in GWC is $0.018–0.0196. The prior figure likely came from a different product meter.
11. **WarpStream Azure p99 "<150 ms"**: the current doc says p50/p99 <100 ms on Azure Premium Blob with lightning topics.
12. **Bufstream** now belongs to CoreWeave (2026-05-08).

### Unsubstantiated / still open
- Kafka remote-read "one partition per fetch" limitation: not in the 4.2 docs; unverified for 4.x.
- Redpanda Enterprise pricing; ClickHouse Cloud per-unit Azure prices (third-party only); WarpStream cluster-fee unit; Event Hubs "Standard Kafka Endpoint $0.09/h" meter applicability; Event Hubs Standard storage overage rate.
- Alpenglow 98.27% approval figure (secondary source in prior research).
- Whether global VNet peering charges replace or add to inter-region bandwidth charges (not stated on the peering overview page).
- NATS throughput with `sync_interval: always` on Azure Premium SSD v2: no primary benchmark; must self-benchmark.
- Whether Redpanda supports Kafka share groups (KIP-932): not checked.

---

## 9. Bibliography (primary unless marked)

ClickHouse
- https://clickhouse.com/docs/engines/table-engines/mergetree-family/replication
- https://clickhouse.com/docs/guides/sre/keeper/clickhouse-keeper
- https://clickhouse.com/docs/architecture/cluster-deployment
- https://clickhouse.com/docs/architecture/horizontal-scaling
- https://clickhouse.com/docs/guides/sizing-and-hardware-recommendations
- https://clickhouse.com/docs/resources/support-center/knowledge-base/cloud-services/multi-region-replication
- https://clickhouse.com/docs/deployment-guides/parallel-replicas
- https://clickhouse.com/docs/best-practices/selecting-an-insert-strategy
- https://clickhouse.com/docs/operations/settings/merge-tree-settings
- https://clickhouse.com/docs/optimize/asynchronous-inserts
- https://clickhouse.com/docs/integrations/kafka
- https://clickhouse.com/docs/guides/replacing-merge-tree
- https://clickhouse.com/docs/engines/table-engines/mergetree-family/collapsingmergetree
- https://clickhouse.com/docs/engines/table-engines/mergetree-family/versionedcollapsingmergetree
- https://clickhouse.com/docs/reference/statements/update
- https://clickhouse.com/blog/updates-in-clickhouse-2-sql-style-updates
- https://clickhouse.com/blog/clickhouse-release-25-07
- https://clickhouse.com/docs/guides/developer/lightweight-delete
- https://clickhouse.com/docs/data-modeling/projections
- https://clickhouse.com/docs/materialized-view/incremental-materialized-view
- https://clickhouse.com/docs/materialized-view/refreshable-materialized-view
- https://clickhouse.com/docs/best-practices/choosing-a-partitioning-key
- https://clickhouse.com/docs/best-practices/choosing-a-primary-key
- https://clickhouse.com/docs/operations/storing-data
- https://clickhouse.com/docs/guides/developer/ttl
- https://clickhouse.com/docs/operations/backup
- https://clickhouse.com/docs/operations/workload-scheduling
- https://clickhouse.com/docs/cloud/reference/shared-merge-tree
- https://clickhouse.com/docs/cloud/manage/billing/overview
- https://github.com/ClickHouse/clickhouse-operator ; https://clickhouse.com/blog/clickhouse-kubernetes-operator
- https://presentations.clickhouse.com/2026-release-26.8/
- Altinity: https://kb.altinity.com/altinity-kb-setup-and-maintenance/altinity-kb-zookeeper/ ; https://docs.altinity.com/operationsguide/availability-and-recovery/availability-architecture/ ; https://docs.altinity.com/releasenotes/altinity-kubernetes-operator-release-notes/ ; https://github.com/Altinity/clickhouse-backup
- https://github.com/ContentSquare/chproxy ; https://www.chproxy.org/
- Secondary: https://dev.to/beton/clickhouse-pricing-teardown-2026-209h

Logs / streams
- https://kafka.apache.org/42/operations/kraft/ ; https://kafka.apache.org/42/operations/tiered-storage/
- https://kafka.apache.org/blog/2024/11/06/apache-kafka-3.9.0-release-announcement/
- https://kafka.apache.org/blog/2026/02/17/apache-kafka-4.2.0-release-announcement/
- https://kafka.apache.org/blog/2026/05/22/apache-kafka-4.3.0-release-announcement/
- https://cwiki.apache.org/confluence/display/KAFKA/KIP-1150:+Diskless+Topics ; https://aiven.io/blog/kip-1150-accepted-and-the-road-ahead
- https://cwiki.apache.org/confluence/display/KAFKA/KIP-679%3A+Producer+will+enable+the+strongest+delivery+guarantee+by+default
- https://docs.confluent.io/kafka/design/delivery-semantics.html
- https://strimzi.io/kraft/ ; https://github.com/strimzi/strimzi-kafka-operator/releases
- https://docs.redpanda.com/current/get-started/licensing/overview/ ; https://docs.redpanda.com/current/manage/disaster-recovery/shadowing/overview/ ; https://www.redpanda.com/blog/25-3-enterprise-disaster-recovery ; https://docs.redpanda.com/streaming/current/deploy/redpanda/kubernetes/k-requirements/
- https://jepsen.io/analyses/nats-2.12.1 ; https://www.synadia.com/blog/jepsen-nats-2-12-1 ; https://github.com/nats-io/nats-server/issues/7564 ; https://github.com/nats-io/nats-server/issues/7567 ; https://github.com/nats-io/nats-server/issues/7549
- https://docs.nats.io/reference/2.12/config/jetstream/sync_interval ; https://nats.io/blog/nats-server-2.12-release/ ; https://docs.nats.io/learn/resilient-clients/slow-consumers ; https://docs.nats.io/running-a-nats-service/configuration/leafnodes/jetstream_leafnodes ; https://docs.nats.io/reference/config/jetstream/limits/duplicate_window ; https://docs.nats.io/using-nats/developer/develop_jetstream/model_deep_dive
- https://www.cncf.io/announcements/2025/05/01/cncf-and-synadia-align-on-securing-the-future-of-the-nats-io-project/
- https://learn.microsoft.com/en-us/azure/event-hubs/event-hubs-quotas ; https://learn.microsoft.com/en-us/azure/event-hubs/event-hubs-scalability ; https://learn.microsoft.com/en-us/azure/event-hubs/azure-event-hubs-apache-kafka-overview ; https://learn.microsoft.com/en-us/azure/event-hubs/geo-replication
- https://docs.warpstream.com/warpstream/kafka/advanced-agent-deployment-options/low-latency-clusters ; https://www.warpstream.com/pricing
- https://github.com/AutoMQ/automq ; https://www.automq.com/blog/kafka-on-azure-blob-storage-architecture-options-and-tradeoffs
- https://buf.build/blog/coreweave-acquires-bufstream

Redis
- https://redis.io/docs/latest/develop/pubsub/ ; https://redis.io/docs/latest/operate/oss_and_stack/management/persistence/ ; https://redis.io/docs/latest/operate/oss_and_stack/management/replication/ ; https://redis.io/docs/latest/develop/reference/client-side-caching/ ; https://redis.io/blog/agplv3/ ; https://raw.githubusercontent.com/redis/redis/7.4/redis.conf
- https://www.linuxfoundation.org/press/valkey-9.0-delivers-performance-and-resiliency-for-real-time-workloads ; https://www.dragonflydb.io/docs/about/license

Stream processing
- https://microservices.io/patterns/data/transactional-outbox.html
- https://flink.apache.org/2019/06/05/a-deep-dive-into-flinks-network-stack/ ; https://nightlies.apache.org/flink/flink-docs-stable/docs/concepts/time/
- https://firehose.streamingfast.io/firehose/architecture/data-flow

Multi-region / Azure / edge
- https://aws.amazon.com/builders-library/static-stability-using-availability-zones/
- https://docs.aws.amazon.com/wellarchitected/latest/reliability-pillar/rel_withstand_component_failures_avoid_control_plane.html
- https://docs.aws.amazon.com/wellarchitected/latest/reducing-scope-of-impact-with-cell-based-architecture/what-is-a-cell-based-architecture.html
- https://www.envoyproxy.io/docs/envoy/latest/api-docs/xds_protocol
- https://blog.cloudflare.com/post-mortem-on-cloudflare-control-plane-and-analytics-outage/
- https://developers.cloudflare.com/load-balancing/understand-basics/traffic-steering/steering-policies/geo-steering/ ; https://developers.cloudflare.com/network/websockets/
- https://learn.microsoft.com/en-us/azure/frontdoor/standard-premium/websocket ; https://learn.microsoft.com/en-us/azure/frontdoor/front-door-faq
- https://supabase.com/docs/guides/platform/read-replicas
- https://learn.microsoft.com/en-us/azure/networking/azure-network-latency
- https://azure.microsoft.com/en-us/pricing/details/bandwidth/ ; https://prices.azure.com/api/retail/prices
- https://learn.microsoft.com/en-us/azure/virtual-network/virtual-network-peering-overview
- Secondary: https://www.infoq.com/news/2024/06/azure-az-transfer-fees/

Observability
- https://sre.google/workbook/data-processing/
- https://github.com/linkedin/Burrow/wiki/Consumer-Lag-Evaluation-Rules
- https://opentelemetry.io/docs/specs/semconv/messaging/messaging-spans/
