# ClickHouse at scale: primary-source research

**Research date:** 2026-09-12. Sources are official ClickHouse docs, the ClickHouse blog, Altinity KB/docs/blog, and vendor case studies. Every bullet is labelled **FACT** (stated in the cited source) or **INFERENCE** (synthesis). Gaps and things that could not be verified are flagged explicitly.

Produced for `../clickhouse-architecture.md` and `../storage-architecture.md`; the "Implications" section at the end is the input those documents use.

---

## 1. Sharding vs. replication

- **FACT** — ClickHouse's hardware sizing guide states outright: *"we generally recommend using the largest server available to prevent having to re-shard your data in the future"* and advises *"vertically scaling all replicas prior to adding additional replicas (horizontal scaling)."* — https://clickhouse.com/docs/guides/sizing-and-hardware-recommendations
- **FACT** — The same guide recommends *"at least three replicas per shard (or two replicas with Amazon EBS)"*, and gives memory:core ratios of 4 GB:1 (general purpose), 8 GB:1 (data warehousing), 2 GB:1 (compute-optimized). — same URL
- **FACT** — Sharding's stated benefit: *"data gets distributed across separate hosts and uses half the storage per node... queries are processed across both shards, which is more efficient in terms of memory utilization and reduces I/O per host."* Its stated cost: *"losing one of the hosts renders us unable to serve queries"* (a shard without replicas is a single point of failure). — https://clickhouse.com/docs/architecture/horizontal-scaling
- **FACT** — Replication is configured via `ReplicatedMergeTree` and is *"asynchronous and multi-master. INSERT queries (as well as ALTER) can be sent to any available server."* Blocks up to 1,048,576 rows are written atomically, and *"Data blocks are deduplicated"*, which makes INSERT retries idempotent. By default an INSERT is acknowledged by one replica; `insert_quorum` raises that. — https://clickhouse.com/docs/engines/table-engines/mergetree-family/replication
- **FACT** — Clusters are declared in `<remote_servers>` with `<shard>`/`<replica>` blocks; that structure *"acts as a template for distributed DDL queries... using the ON CLUSTER clause."* Macros *"allow using substitutions like `{shard}` and `{replica}`"*. — https://clickhouse.com/docs/architecture/horizontal-scaling
- **FACT** — The `Distributed` engine needs a sharding key for INSERTs, routing by *"remainder from dividing it by the total weight of the shards"*. By default distributed INSERTs are async: *"the data block is just written to the local file system. The data is sent to the remote servers in the background as soon as possible."* — https://clickhouse.com/docs/engines/table-engines/special/distributed
- **FACT** — `internal_replication=true` means *"the write operation selects the first healthy replica and writes data to it"* (ReplicatedMergeTree then replicates). — same URL
- **FACT** — `insert_distributed_sync` has been renamed `distributed_foreground_insert`; it defaults to `0` (background). — https://clickhouse.com/docs/operations/settings/settings
- **GAP** — The verbatim per-option descriptions of `load_balancing` and `prefer_localhost_replica` could not be retrieved (the settings page is a JS explorer). The Distributed engine page confirms both exist.
- **INFERENCE** — The consistent shape of official guidance is: *replicate for availability and read throughput; shard only when one machine cannot hold the data or absorb the ingest*. Resharding is treated as the thing to avoid. For a per-chain dataset that fits one large node, adding a second replica is strictly better than adding a shard.
- **INFERENCE** — A per-chain (or per-chain-group) cluster is effectively "sharding by chain" without a Distributed table. It gives the isolation benefit of sharding (blast radius, independent ingest rate, independent retention) with none of the Distributed-table complexity, and chain is a natural, stable, low-cardinality partition of the workload that no product query needs to cross.

---

## 2. Multi-region ClickHouse

- **FACT** — ClickHouse's KB answers "Does ClickHouse support multi-region replication?" with *"The short answer is 'yes'"*, but adds: *"we recommend keeping latency between all regions/datacenters in two-digit range, otherwise write performance will suffer"* because writes go through the distributed consensus protocol. US coasts would likely work; US↔Europe would not. — https://clickhouse.com/docs/resources/support-center/knowledge-base/cloud-services/multi-region-replication
- **FACT** — The replication docs claim replication *"works well when replicas reside in different datacenters"* because only source data crosses the network. — https://clickhouse.com/docs/engines/table-engines/mergetree-family/replication
- **FACT** — Altinity's cross-region blog is explicit that the coordination layer is the constraint: *"ZooKeeper is very sensitive to network latency, therefore the ZooKeeper cluster should be deployed in one region"*, while *"ClickHouse replication is asynchronous by design. So the latency between datacenters does not matter much."* Region B gets reads and replicated writes, not local writes. The alternative for true multi-region write: *"every one writing in one region with a dedicated ZooKeeper"* (independent clusters). *"setting it up requires quite a lot of work."* — https://altinity.com/blog/setting-up-cross-region-clickhouse-replication-in-kubernetes
- **FACT** — Altinity's HA architecture doc: *"Availability zones should be connected by highly reliable networking offering consistent round-trip latency of 20 milliseconds or less between all nodes"*, with read-only replicas tolerating more. ClickHouse write replicas and Keeper nodes should sit in *separate* AZs. — https://docs.altinity.com/operationsguide/availability-and-recovery/availability-architecture/
- **FACT** — Altinity's two-DC DR recipe: one cluster spanning both DCs, 3 active Keeper nodes in DC A plus **1 Keeper observer** in DC B. Failover = shut down DC A's ClickHouse, promote the observer, create two additional Keeper nodes, update configs. — https://kb.altinity.com/altinity-kb-setup-and-maintenance/dr-two-dc/
- **FACT** — `clickhouse-copier` is obsolete (moved to https://github.com/ClickHouse/copier). The documented replacement for cross-cluster movement is `remote()`/`remoteSecure()` with `INSERT INTO ... SELECT`. — https://clickhouse.com/docs/sql-reference/table-functions/remote
- **INFERENCE** — **ClickHouse does not have a supported "stretch a single cluster across distant regions" story.** A Keeper ensemble must live inside one low-latency region (≤~20 ms RTT). Three viable multi-region shapes: (a) one writable region + remote read replicas through a remote Keeper (fragile); (b) active + passive DR with a Keeper observer (manual failover); (c) fully independent per-region clusters, each with its own Keeper, fed by independent ingest from an upstream bus — the only shape with local writes in every region.
- **INFERENCE** — (c) is what the Goldsky architecture implements in spirit: the durable multi-region "replication" is the message bus, not ClickHouse replication. For a platform whose source of truth is a chain + a stream, re-deriving per region from the stream is cheaper and far more operable than stretching Keeper.

---

## 3. Tiered storage, object storage, and data-lake integration

- **FACT** — MergeTree supports multi-volume storage policies. `TTL expr [DELETE | RECOMPRESS codec | TO DISK 'xxx' | TO VOLUME 'xxx']`. `move_factor` (default 0.1) starts moves when free space drops below the factor; `max_data_part_size_bytes` routes large parts onward. — https://clickhouse.com/docs/engines/table-engines/mergetree-family/mergetree
- **FACT** — TTL is not immediate: *"it only occurs during table merges."* `merge_with_ttl_timeout` defaults to 14400 s. *"ClickHouse can drop entire partitions much more efficiently than deleting individual rows"* when partitioning aligns with the TTL expression. `TO DISK`/`TO VOLUME` tiering is *"Not supported in ClickHouse Cloud"*. — https://clickhouse.com/docs/guides/developer/ttl
- **FACT** — Supported external disk types include `s3`, `azure_blob_storage` (needs `storage_account_url`, `container_name`, connection string or account key), and a `cache` disk wrapping them (LRU; `path`, `max_size`, `cache_on_write_operations`). `s3_plain` is write-once; `s3_plain_rewritable` (24.4+) supports INSERT and merges. — https://clickhouse.com/docs/operations/storing-data
- **FACT** — *"Don't configure any AWS/GCS life cycle policy. This isn't supported and could lead to broken tables."* — https://clickhouse.com/docs/guides/separation-storage-compute
- **FACT** — Zero-copy replication: Altinity states *"Zero-copy replication is experimental. Altinity does not recommend using it"*, citing reference-count coordination complexity, extra Keeper load, and orphan files; set `<allow_remote_fs_zero_copy_replication>false</allow_remote_fs_zero_copy_replication>` explicitly. Upstream: disabled by default since 22.8; issue *"Zero-Copy replication ... on remote disk lost data during mutation."* — https://altinity.com/blog/clickhouse-mergetree-on-s3-intro-and-architecture, https://altinity.com/blog/clickhouse-mergetree-on-s3-administrative-best-practices, https://github.com/ClickHouse/ClickHouse/issues/39560
- **FACT** — Altinity's S3 best practices: keep S3 data for different servers on separate paths; add a disk cache for speed and *"cost reduction: minimizes S3 API calls"*; tier with `TTL ... TO VOLUME` after ~7 days because *"New data tends to merge actively. Doing it on block storage is much faster"*; set `perform_ttl_move_on_insert=false`; use `DROP TABLE ... SYNC`; add an S3 lifecycle rule only to abort incomplete multipart uploads. *"S3 API calls are metered and can become costly"*; merging in S3 *"may incur additional API costs, not to mention slower merge performance."* — https://altinity.com/blog/clickhouse-mergetree-on-s3-administrative-best-practices
- **FACT** — The `s3` table function reads and writes files, supports `INSERT INTO FUNCTION s3(...)` with `PARTITION BY` fan-out, and `s3Cluster` distributes reads. — https://clickhouse.com/docs/integrations/s3
- **FACT** — Iceberg: `icebergS3`/`icebergAzure`/... table functions; REST, Glue and Unity catalogs; v1/v2 read, v3 partial; since 25.7 INSERT into Iceberg is Beta behind `allow_insert_into_iceberg`. — https://clickhouse.com/docs/sql-reference/table-functions/iceberg
- **INFERENCE** — The cost profile of object-storage-backed MergeTree is dominated by *requests*, not bytes, and background merges are the request generator. Object storage fits data that has stopped changing; it does not fit the hot write path. Safe pattern: hot partitions on local/premium disk, `TTL ... TO VOLUME` after the merge storm subsides, a cache disk in front, zero-copy off, per-replica prefixes.
- **INFERENCE** — Two distinct "cold" strategies: `TTL TO VOLUME` keeps data queryable as a normal table but keeps paying merge/GET costs and keeps parts in Keeper; `INSERT INTO FUNCTION s3(... Parquet)` then `DROP PARTITION` removes it from the cluster entirely at the cost of `s3()`/Iceberg reads. For multi-year chain history the second is dramatically cheaper.

---

## 4. Write patterns

- **FACT** — Batch *"at least 1,000 rows, and ideally between 10,000–100,000 rows"* and keep *"around one insert query per second"* for synchronous inserts. Sync inserts are idempotent: *"it's safe to retry the insert — as long as the batch contents and order remain identical."* — https://clickhouse.com/docs/best-practices/selecting-an-insert-strategy
- **FACT** — "Too many parts" is thrown against `parts_to_throw_insert` (per partition) or `max_parts_in_total` (per table). Fixes are client-side batching, or `async_insert=1, wait_for_async_insert=1`, plus a low-cardinality partitioning key. *"Increasing parts_to_throw_insert or max_parts_in_total does not address the cause."* — https://clickhouse.com/docs/knowledgebase/exception-too-many-parts
- **FACT** — Async inserts flush on `async_insert_max_data_size` (100 MiB), `async_insert_busy_timeout_ms` (200 ms), `async_insert_max_query_number` (450). Recommended `async_insert=1, wait_for_async_insert=1`; `wait_for_async_insert=0` *"can cause potential overload."* — https://clickhouse.com/docs/optimize/asynchronous-inserts
- **FACT** — Buffer tables are discouraged: *"A recommended alternative ... is enabling asynchronous inserts"*; *"If the server is restarted abnormally, the data in the buffer is lost"*; *"it is not possible to have a reliable 'exactly once' write to replicated tables."* — https://clickhouse.com/docs/engines/table-engines/special/buffer
- **FACT** — Kafka options: ClickPipes (Cloud); Kafka Connect Sink; the Kafka table engine *"if you're self-hosting ClickHouse and need a low entry barrier option"*. Kafka engine caveats: *"At-least-once semantics"*, *"Limited horizontal scaling for consumers. Can't be scaled independently from the ClickHouse server"*, *"Limited error handling and debugging options."* — https://clickhouse.com/docs/integrations/kafka
- **FACT** — ReplacingMergeTree: `ver` optional; `is_deleted` `UInt8` and *"can only be enabled when `ver` is used"*; *"No matter the operation on the data, the version should be increased."* Purging deleted rows requires the experimental `allow_experimental_replacing_merge_with_cleanup` plus `OPTIMIZE TABLE ... FINAL CLEANUP`. Dedup is *eventual*; *"Using FINAL works okay if you have a small amount of data."* `insert_deduplication_token` lets you supply your own dedup key per batch. — https://clickhouse.com/docs/engines/table-engines/mergetree-family/replacingmergetree, https://clickhouse.com/docs/guides/developer/deduplication
- **FACT** — Materialized views are insert triggers: *"a ClickHouse materialized view is just a trigger that runs a query on blocks of data as they're inserted into a table"*; only inserts to the left-most table trigger; no backfill. Exactly-once governed by `deduplicate_blocks_in_dependent_materialized_views`; joins inside MVs raise insert latency (7.5 s vs 0.58 s in the doc's example). — https://clickhouse.com/docs/materialized-view/incremental-materialized-view
- **FACT** — Best practices explicitly include *"Avoid mutations"* and *"Avoid OPTIMIZE FINAL"*. — https://clickhouse.com/docs/best-practices
- **INFERENCE** — For a chain indexer the natural write path is decoder → bus → an external batching consumer doing synchronous inserts of 10k–100k rows at ~1/s/table, *not* the Kafka engine and *not* Buffer tables.
- **INFERENCE** — Reorgs map onto ReplacingMergeTree with `ver` and `is_deleted`, but because dedup is eventual and `FINAL` is expensive, read-time correctness must come from the query (argMax/`FINAL` on a narrow range). `insert_deduplication_token` keyed on (chain, height range, batch) makes replay-after-crash idempotent.

---

## 5. Schema design for trade/time-series data

- **FACT** — ORDER BY: low-cardinality, high-selectivity filter columns first; *"4-5 [keys] typically sufficient"*; the ordering key drives compression. — https://clickhouse.com/docs/best-practices/choosing-a-primary-key
- **FACT** — Partitioning: *"primarily a data management technique and not a query optimization tool"*; *"fewer than 100 - 1,000 distinct values"* is optimal; MergeTree docs: *"generally do not need a partition key more granular than by month."* — https://clickhouse.com/docs/best-practices/choosing-a-partitioning-key
- **FACT** — `LowCardinality` pays under ~10,000 distinct values; can be worse above ~100,000. — https://clickhouse.com/docs/sql-reference/data-types/lowcardinality
- **FACT** — Projections are *"an additional, hidden table"* kept in sync automatically; cost is *"writing data twice"*; no joins, no WHERE, no separate TTL; *"Lightweight updates and deletes aren't supported for tables with projections."* — https://clickhouse.com/docs/data-modeling/projections
- **FACT** — AggregatingMergeTree stores aggregate states; *"appropriate ... if it reduces the number of rows by orders."* — https://clickhouse.com/docs/engines/table-engines/mergetree-family/aggregatingmergetree
- **FACT (worked reference schema)** — ClickHouse's crypto tick-data blog uses `ORDER BY (symbol, ts)`, `LowCardinality(String)` symbol, `DateTime64(3) CODEC(DoubleDelta, ZSTD(1))`. 3.13 bn trades + 13.06 bn quotes → **76.81 GiB compressed (19x)**; a symbol+time filter read **4 of 383,083 granules**. — https://clickhouse.com/blog/historical-ticker-data
- **INFERENCE** — For a multi-chain trades table: `ORDER BY (chain, token, ts...)` with `LowCardinality` chain/venue first; `PARTITION BY toYYYYMM(ts)` keeps partition count in the documented band; adding `chain` to `PARTITION BY` multiplies partitions by chain count and is the easiest way to manufacture a "too many parts" incident.
- **INFERENCE** — Candles are the AggregatingMergeTree + incremental MV case (cascade 1s → 1m → 5m → 1h → 1d); holder balances are ReplacingMergeTree (mutable current state), not AggregatingMergeTree.

---

## 6. Multi-tenant / multi-chain isolation in one cluster

- **FACT** — ClickHouse documents five multi-tenancy shapes: (1) shared table + tenant field + row policies — *"simplest to manage ... when all tenants share the same data schema and data volumes are moderate (< TBs)"*, but *"where there is a significant gap in data volume between tenants, smaller tenants may experience unnecessary query performance impacts"*; (2) separate tables — *"doesn't scale for 1000s of tenants"*; (3) separate databases — *"useful if each tenant requires a large number of tables and possibly materialized views"*, *"doesn't scale for 1000s of tenants"*; (4) compute-compute separation (Cloud); (5) separate service per tenant — for data residency, *"harder to manage."* — https://clickhouse.com/docs/cloud/bestpractices/multi-tenancy
- **FACT** — Row policies make sense *"only if you have readonly access"* and must be defined on the underlying local tables for Distributed. — https://clickhouse.com/docs/operations/access-rights
- **FACT** — Quotas limit query counts, result rows/bytes, read rows/bytes, execution time, per interval. — https://clickhouse.com/docs/operations/quotas
- **FACT** — Workload scheduling (OSS): `CREATE RESOURCE cpu (MASTER THREAD, WORKER THREAD)`, `CREATE RESOURCE memory (MEMORY RESERVATION)`, `CREATE RESOURCE all_io (READ ANY DISK, WRITE ANY DISK)`, hierarchical `CREATE WORKLOAD ... SETTINGS weight/priority/max_concurrent_threads/max_memory/max_bytes_per_second`. — https://clickhouse.com/docs/operations/workload-scheduling
- **FACT** — Compute-compute separation (shared storage, read-only services that do no merges) is **ClickHouse Cloud only**. — https://clickhouse.com/docs/cloud/reference/compute-compute-separation
- **INFERENCE** — There is no OSS equivalent of compute-compute separation. The OSS approximation is N `ReplicatedMergeTree` replicas with router-steered traffic (ingest-adjacent to one, user reads to another), plus `workload` settings inside a node.
- **INFERENCE** — For multi-chain, the tenant analogue is the chain. Separate *databases* per chain (or per VM family with `chain` in every key) scales fine at 25; the "doesn't scale" warning is about thousands.

---

## 7. Query routing and caching

- **FACT** — chproxy is an HTTP proxy/LB for ClickHouse: routes to clusters by input user, masks credentials, limits per-user duration (`KILL QUERY`), rate and concurrency with queuing, IP ACLs, least-loaded + round-robin replica selection with health checks, per-user response cache with thundering-herd protection, Prometheus metrics, single binary. — https://www.chproxy.org/
- **FACT** — The query cache is *"transactionally inconsistent"* by design; default TTL 60 s; not shared between users by default. — https://clickhouse.com/docs/operations/query-cache
- **GAP** — No documentation describes "Keeper-based load balancing" for clients; it is not a mechanism.
- **INFERENCE** — The query cache is a per-node, 60-second, deliberately inconsistent cache: right for leaderboards and 24h aggregates, wrong for live trades; hit rate divides by replica count unless routing is query-hash-sticky.

---

## 8. Backups

- **FACT** — Native `BACKUP`/`RESTORE` targets `File`, `Disk`, `S3`, `AzureBlobStorage`; supports `ASYNC`, `ON CLUSTER`, incremental via `base_backup`; recommended *"weekly full backups and daily incremental backups"*. *"Replication doesn't protect against human errors."* — https://clickhouse.com/docs/operations/backup
- **FACT** — `clickhouse-backup` (Altinity) is the ecosystem tool; commonly deployed as a sidecar in server mode with a REST API on port 7171, surfaced as `system.backup_list` / `system.backup_actions`. — https://github.com/Altinity/clickhouse-backup, https://kb.altinity.com/altinity-kb-setup-and-maintenance/clickhouse-backup/
- **INFERENCE** — For chain data most tables are re-derivable from the chain; real backup targets are (a) non-derivable tables, (b) whatever takes unacceptably long to re-index, (c) DDL.

---

## 9. ClickHouse Keeper vs. ZooKeeper; co-location

- **FACT** — Keeper is C++/RAFT, linearizable reads and writes, ZooKeeper-protocol compatible; snapshots/logs incompatible; mixed ensembles impossible. — https://clickhouse.com/docs/guides/sre/keeper/clickhouse-keeper
- **FACT** — *"we strongly recommend using dedicated hosts for ClickHouse keeper in production environments"*; at least three nodes; *"4GB RAM is generally enough for each Keeper server."* — https://clickhouse.com/docs/architecture/cluster-deployment
- **FACT** — Altinity: embedded Keeper is *"suitable for testing purposes or smaller instances"*; *"we don't recommend running more than three Keeper nodes (excluding observers)."* — https://kb.altinity.com/altinity-kb-setup-and-maintenance/altinity-kb-zookeeper/clickhouse-keeper/
- **FACT** — Altinity sizing rules: 3 nodes; *"USE DEDICATED FAST DISKS for the transaction log!"*; ≥4 GB RAM; low network latency. *"slowness of the zookeeper is actually a symptom of some issue with ClickHouse schema/usage pattern (... enormous number of partitions/tables/databases with real-time inserts, tiny & frequent inserts)."* — https://kb.altinity.com/altinity-kb-setup-and-maintenance/altinity-kb-zookeeper/
- **INFERENCE** — Co-locating Keeper with ClickHouse is possible and recommended against; in Kubernetes the cheapest compliant arrangement is three small Keeper pods with anti-affinity. Only defensible for non-production namespaces.

---

## 10. Published blockchain / trading case studies

- **FACT — CryptoHouse (ClickHouse + Goldsky):** Solana transactions **79.34 TiB compressed / 468.91 TiB uncompressed**; non-voting transactions 17.89 / 162.20 TiB; token_transfers 3.08 / 18.84 TiB. Solana produces *"3000-4000 transactions per second"*; backfill *"close to 500k rows/second"*; live edge *"around 6000 rows per second written"*. Tables use **ReplacingMergeTree ordered by `block_timestamp` and `slot`** to dedupe at-least-once delivery. A raw query over 2.12 bn rows took 1.783 s; the MV-backed equivalent 0.007 s. — https://clickhouse.com/blog/announcing-cryptohouse-free-blockchain-analytics
- **FACT — Goldsky architecture:** direct indexers → **Redpanda** (Avro) → **Apache Flink** → ClickHouse, *"rates reaching 500k events/sec"*, across *"potentially thousands of ClickHouse clusters"*. Redpanda chosen for tiered storage to object storage. Reorgs handled through Flink changelog semantics. Public Base dataset ~1.25 bn rows, ~1.74 M events/day. — https://clickhouse.com/blog/clickhouse-redpanda-architecture-with-goldsky
- **FACT — Coinhall (omnichain trading terminal, 23 chains):** BigQuery → QuestDB → ClickHouse (2022). Candlestick queries **20 ms**; latest-price 8 ms; ASOF JOIN 50 ms. **Over 10 bn rows spanning four years in under 325 GB on disk.** Self-hosted on **4 vCPUs / 16 GB RAM at ~$50/month**. Techniques: AggregatingMergeTree, MVs, sparse-index tuning. — https://clickhouse.com/blog/trade-secrets-how-coinhall-uses-clickhouse-to-power-its-blockchain-data-platform
- **FACT — tick-data benchmark:** 16.2 bn rows in 76 GiB compressed; query latency unchanged at that size. — https://clickhouse.com/blog/historical-ticker-data
- **GAP** — No first-party Nansen-on-ClickHouse case study with numbers was found; no published ClickHouse case studies for Dune, Chainalysis, Sui/Mysten, Bitquery, Aptos or the Solana Foundation were found in this pass.
- **INFERENCE** — The most transferable number is Coinhall's: a 23-chain user-facing platform with 10 bn rows over 4 years on 4 vCPU / 16 GB / 325 GB. Swap/trade data compresses so hard that the dominant cost driver is whatever raw firehose you retain alongside it (CryptoHouse's 79 TiB Solana transactions table is four orders of magnitude larger than Coinhall's entire footprint).

---

## Implications for a 1→25 chain trading-data platform

**(This entire section is INFERENCE.)**

1. **Do not shard. Do not stretch. Multiply clusters (or databases) instead.** Scale vertically, then replicate, shard only under duress. Chain is a free, stable, low-cardinality partition of the workload that no product query crosses, so the growth path is more clusters/databases, not a Distributed table with a sharding key.
2. **The realistic topology is chain-groups, not chain-per-cluster.** 25 single-node clusters means 25 Keeper ensembles and 25 backup pipelines. Group them: one cluster for the elephant chain(s), one or two for the rest, with a database per chain or per VM family inside each. Elephant chains graduate to their own cluster when they earn it — a `BACKUP`/`RESTORE` or re-index from the bus, not a reshard.
3. **Keeper is the piece most likely to be got wrong.** Three dedicated Keeper pods per cluster, 4 GB RAM, fast PV, anti-affinity, never more than three voting members. Keeper slowness is a *symptom* of too many partitions/tables and tiny frequent inserts.
4. **Multi-region means independent clusters fed by the bus — nothing else is supported.** A region is a *consumer group*, not a replica. The DR shape (Keeper observer, manual promotion) is for the one cluster holding non-derivable state.
5. **The write path is: decoder → bus → external batcher → sync INSERT.** Not the Kafka engine, not Buffer tables. Batch 10k–100k rows, ~1 insert/s/table, per chain. `insert_deduplication_token` keyed on (chain, height range, batch) makes replay idempotent.
6. **Reorgs: ReplacingMergeTree with `ver` + `is_deleted`, but never trust the merge.** Reads must be correct without merges having run; `is_deleted` purging needs an experimental setting, so plan for tombstones to linger and make reads tolerate them.
7. **Candles are an MV cascade over AggregatingMergeTree; holders are ReplacingMergeTree.** Every MV taxes ingest; MVs never see updates, deletes or backfills.
8. **Schema:** `ORDER BY (chain, market, ts)`, `PARTITION BY toYYYYMM(ts)`, `LowCardinality` on chain/venue, `DoubleDelta+ZSTD` on timestamps and monotonic ids. Resist daily partitioning and resist `chain` in `PARTITION BY`.
9. **Tiering:** local hot → object warm at ~7–30 days → Parquet cold + `DROP PARTITION`. Budget object storage by requests, not bytes.
10. **Isolation inside a cluster:** databases per chain/family + workload scheduling + quotas; read/write split via replicas, since compute-compute separation is Cloud-only.
11. **Routing:** chproxy in front, not a bare LB. Treat the query cache as a per-node 60-second cache for aggregates only.
12. **Back up the non-derivable, archive the expensive-to-rebuild, re-index the rest.**
