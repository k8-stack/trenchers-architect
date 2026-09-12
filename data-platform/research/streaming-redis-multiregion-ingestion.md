# Research: durable logs, Redis's role, multi-region patterns, blockchain ingestion semantics, capacity numbers

*Primary-source research, 2026-09-12. Azure dollar figures marked `[retail API]` come from the Azure Retail Prices API for germanywestcentral, USD PAYG. FACT / INFERENCE labelled throughout; gaps listed at the end. Input for `../ingestion-architecture.md`, `../redis-role-and-migration.md`, `../multi-region-architecture.md` and `../adr/`.*

---

All research is in. Here is the report.

---

# Primary-source research: durable log, Redis's role, multi-region patterns, blockchain ingestion semantics, and capacity numbers

Research date: **2026-09-12**. Every bullet is labelled **FACT** (directly stated by the cited source) or **INFERENCE** (my reasoning on top of sources). Azure dollar figures marked `[retail API]` were pulled live from the Azure Retail Prices API (`https://prices.azure.com/api/retail/prices`) for `armRegionName=germanywestcentral`, USD, pay-as-you-go — these are authoritative and resolve several conflicts that the JS-rendered pricing pages could not.

---

## A. Durable log / streaming options

Target shape: per-chain normalized event stream, 1k–20k events/s per chain, 1–5 KB each → **2–100 MB/s per chain**. Replay from cursor, per-partition ordering, three consumer families (ClickHouse sink, state builders, bot/notification engines).

### A.1 Apache Kafka

**KRaft and minimum footprint**
- **FACT** — KRaft was marked production-ready for *new* clusters in Kafka 3.3 (KIP-833); 3.5 was the designated ZooKeeper→KRaft "bridge release". https://cwiki.apache.org/confluence/display/KAFKA/KIP-833:+Mark+KRaft+as+Production+Ready
- **FACT** — Kafka 4.0 (released 2025-03-18) removed ZooKeeper entirely; Kafka is KRaft-only. https://kafka.apache.org/40/getting-started/upgrade/
- **FACT** — Official ops docs: "A Kafka admin will typically select 3 or 5 servers for [the controller] role… with 3 controllers, the cluster can tolerate 1 controller failure; with 5 controllers, the cluster can tolerate 2." https://kafka.apache.org/41/operations/kraft/
- **FACT** — Combined mode (broker+controller on one node) is supported but explicitly discouraged: "Combined mode is not recommended in critical deployment environments," and "it is not possible to roll or scale the controllers separately from the brokers in combined mode." Same URL. Confluent Platform does not support combined mode in production at all: https://docs.confluent.io/platform/current/kafka-metadata/kraft.html
- **INFERENCE** — Practical production minimum is **3 dedicated controllers + 3 brokers = 6 pods with persistent volumes**, spread across 3 AZs. That is the real floor for "small RF3 Kafka," not 3 nodes.

**Durability**
- **FACT** — RF=3 + `min.insync.replicas=2` + `acks=all`: a write is acked once 2 of 3 replicas persist it; tolerates 1 broker down. If 2 of 3 are unavailable, producers get `NotEnoughReplicasException` rather than silently under-replicating. https://www.conduktor.io/kafka/kafka-topic-configuration-min-insync-replicas
- **INFERENCE** — This is a deliberate availability-for-durability trade: the log *stops accepting writes* rather than accept an unreplicated write. For a chain ingester that must not drop blocks, that means the ingester needs its own local spool/backpressure path, or it will stall during a 2-broker outage.

**Tiered storage (KIP-405)**
- **FACT** — KIP-405 reached GA / production-ready in **Kafka 3.9**. https://cwiki.apache.org/confluence/x/9xDOEg
- **FACT** — Opt-in via `remote.log.storage.system.enable=true` cluster-wide and `remote.storage.enable=true` per topic. **Compacted topics are explicitly not supported.** Kafka fetches from remote storage **one partition at a time per fetch request** — a documented throughput bottleneck for remote reads. https://kafka.apache.org/41/operations/tiered-storage/
- **FACT** — **Kafka ships no built-in `RemoteStorageManager`.** You must supply a plugin. Same URL.
- **FACT** — Two open-source plugins support **Azure Blob**: Aiven's https://github.com/Aiven-Open/tiered-storage-for-apache-kafka (S3 + GCS + Azure Blob) and LinkedIn's https://github.com/linkedin/kafka-remote-storage-azure
- **INFERENCE** — This is the single biggest operational asterisk on self-managed Kafka on Azure. Tiered storage — the thing that makes long replay affordable — is a third-party plugin you vet and operate yourself, and the "one partition per fetch" limit means a large historical backfill replay will be slower than hot-tier reads by a wide margin.

**Exactly-once**
- **FACT** — Idempotent producer (since 0.11) dedupes retries via producer ID + per-partition sequence. Transactions give atomic multi-partition writes; `isolation.level=read_committed` consumers read only up to the Last Stable Offset. https://docs.confluent.io/kafka/design/delivery-semantics.html
- **INFERENCE (important)** — Kafka EOS is end-to-end only when *both* ends are transaction-aware. A ClickHouse sink is not. Kafka's EOS therefore guarantees the *log* has no producer-retry duplicates; it does **not** make ClickHouse writes exactly-once. The sink still needs its own idempotent-write strategy. See §D.5.

**Rust clients**
- **FACT** — `rdkafka` wraps librdkafka, fully async, ~v0.39, 34.9M+ all-time crates.io downloads, supports producer transactions. https://crates.io/crates/rdkafka — but its own docs say it is "under active development… APIs are likely to change." https://lib.rs/crates/rdkafka
- **FACT** — `rskafka` (InfluxData) is pure Rust but has **no consumer groups, no offset tracking, no transactions, no batching/linger**. https://github.com/influxdata/rskafka
- **INFERENCE** — `rdkafka` is the only realistic choice. Its pre-1.0 version understates maturity (librdkafka underpins the Python/Go/Node clients too), but it does mean a C dependency in the build and cross-compilation friction for arm64 images.

**Kubernetes (Strimzi)**
- **FACT** — Strimzi supports KRaft via `KafkaNodePool` CRs for separate controller/broker pools. https://strimzi.io/blog/2024/03/22/strimzi-kraft-migration/
- **FACT** — Known open rough edges: controller-only nodes cannot be rolled individually, and a controller pod stuck `Pending` during a rolling update can break quorum and fail reconciliation. https://github.com/orgs/strimzi/discussions/11333 and https://github.com/strimzi/strimzi-kafka-operator/issues/9654
- **INFERENCE** — For a team already fighting AKS node-pool churn, Strimzi's rolling-restart behaviour is a real, budgetable operational risk, not a theoretical one.

**Throughput and cost**
- **FACT** — Confluent's reference benchmark: 3 brokers on AWS `i3en.2xlarge` (8 vCore, 64 GB, 2×2500 GB NVMe, 25 Gbps), 100 partitions, 1 KB messages, RF=3 → **peak stable 605 MB/s**, **p99 = 5 ms at 200 MB/s**. Disk I/O was the binding constraint. https://developer.confluent.io/learn/kafka-performance/
- **FACT** — Confluent Cloud list pricing: Basic $0.14/eCKU-hr, Standard ~$0.75/eCKU-hr (~$385/mo entry), Enterprise ~$1.75–2.25/eCKU-hr, plus $0.02–0.05/GB ingress/egress and ~$0.08/GB-mo storage. https://www.confluent.io/confluent-cloud/pricing/ Billed via Azure Marketplace: https://docs.confluent.io/cloud/current/billing/overview.html
- **INFERENCE** — At 100 MB/s aggregate across all chains, Kafka is at roughly **1/6 of a 3-broker cluster's demonstrated ceiling**. Throughput is not the decision variable here; operational surface is.

### A.2 Redpanda

- **FACT** — Single binary, Seastar thread-per-core, bypasses the Linux page cache and manages its own I/O, **Raft per partition** for data *and* metadata (unlike Kafka, where Raft covers metadata only). No separate controller quorum process. https://docs.redpanda.com/current/get-started/architecture/
- **FACT (licensing — the decisive fact)** — Community Edition is **BSL**; Enterprise features are under the Redpanda Community License. **Tiered Storage is Enterprise-only** and requires an active Enterprise license; on expiry "topics cannot be created or modified to enable Tiered Storage features." Also Enterprise-gated: Continuous Data Balancing, Remote Read Replicas, RBAC, Audit Logging, Iceberg Topics, Leader Pinning, Shadowing (cross-region), Whole-Cluster Restore, Cloud Topics. https://docs.redpanda.com/current/get-started/licensing/overview/
- **FACT** — Since **v24.3**, new clusters get an automatic **30-day trial license** for all enterprise features; after expiry, inactive enterprise features are disabled and active ones enter a "restricted" state. Same URL.
- **FACT** — **Azure Blob tiered storage is first-party and natively supported** (also ADLS with hierarchical namespaces): `cloud_storage_enabled`, `cloud_storage_azure_shared_key`, `cloud_storage_azure_storage_account`, `cloud_storage_azure_container`; defaults to `<account>.blob.core.windows.net`. https://docs.redpanda.com/current/reference/properties/object-storage-properties/
- **FACT (sizing, official)** — "~1 GB/sec of writes for each core," with a conservative planning figure of **~100 MB/s per core**; minimum **2 GB RAM per core**; minimum **2 MB per topic-partition replica** (worked example: 10,000 partitions × RF3 × 2 MB = 60 GB). Network example for 3-node RF=3: 150 MB/s replication + 75 MB/s ingress + 75 MB/s egress = 225 MB/s. https://docs.redpanda.com/current/deploy/redpanda/manual/sizing/
- **FACT (K8s)** — Min 2 physical cores/node, **4 strongly recommended**; K8s requests should be **2.22 GiB per core**; requests == limits; even core counts to align with the static CPU manager; `--lock-memory`. XFS or ext4 only — **NFS explicitly unsupported** for data or tiered-storage cache. "Locally attached SSDs, typically NVMe, are strongly recommended for production." Azure families called out: **Dads_v5/v6/v7, Dds_v4–v7, Dpds_v5/v6, Las/Ls**. https://docs.redpanda.com/current/deploy/redpanda/kubernetes/k-requirements/
- **FACT** — Kafka-wire-compatible, so `rdkafka` works unchanged. https://www.conduktor.io/glossary/redpanda-vs-kafka
- **CONFLICT, flagged** — Redpanda's own benchmark claims up to 70x lower p99 than Kafka at 1 GB/s (https://www.redpanda.com/blog/redpanda-vs-kafka-performance-benchmark). An independent 2026 benchmark reports the opposite under sustained load: Kafka 211K rec/s vs Redpanda 89K rec/s (2.4x), with Redpanda winning single-partition `acks=1` small-message cases. https://computingforgeeks.com/kafka-vs-redpanda-benchmarks/
- **INFERENCE** — Both benchmarks push to 500 MB/s–1 GB/s. At 2–100 MB/s per chain, the disagreement is immaterial. The real Redpanda decision is: **6 pods → 3 pods, and first-party Azure Blob tiering, in exchange for a paid Enterprise license** (because tiering is the whole point of choosing it here).

### A.3 NATS JetStream

- **FACT** — Streams replicate via Raft, R1/R3/R5, **max 5 replicas**; a write commits on quorum. https://docs.nats.io/learn/clustering/replication-and-r3
- **FACT** — **Mirrors** copy one source stream preserving original sequence numbers; **Sources** aggregate many streams (sequences not preserved). Replication is store-and-forward: replicas can disconnect and catch up. Works across **leaf nodes**. https://docs.nats.io/nats-concepts/jetstream/source_and_mirror
- **FACT** — **Superclusters** connect clusters via **gateways**, which forward only traffic with cross-cluster interest. https://docs.nats.io/concepts/topologies
- **FACT (critical for multi-region)** — Within a cluster, Raft gives strong consistency; across mirrored/sourced streams (i.e. cross-region), consistency is only **eventual**. https://www.synadia.com/blog/multi-cluster-consistency-models
- **FACT** — Pull consumers are recommended for new projects; only `AckPolicy.Explicit`. `max_ack_pending` defaults to **1000**. Pull fetch supports **byte-bounded `max_bytes`** alongside message count — whichever limit hits first ends the pull. https://docs.nats.io/learn/jetstream/pull-consumers
- **FACT** — Global ordering within a stream is guaranteed. https://github.com/nats-io/nats-server/discussions/5180
- **FACT** — Default `max_payload` is **1 MiB**; raisable to 64 MB but "it is not recommended to use values over 8MB." https://beta-docs.nats.io/reference/config/max_payload
- **FACT** — `async-nats` is the official Rust client with a built-in `jetstream` module; the older `nats` crate is deprecated. https://docs.rs/async-nats/latest/async_nats/jetstream/ https://github.com/nats-io/nats.rs
- **FACT** — The **Helm chart is the supported K8s path**; `nats-operator` is deprecated. https://github.com/nats-io/nats-operator
- **FACT (confirms the gap)** — **No native object-storage tiering.** Open, unresolved requests explicitly compare the gap to Pulsar's tiered storage: https://github.com/nats-io/nats-server/issues/4871 and https://github.com/nats-io/nats-server/discussions/5486. NATS "Object Store" is a chunked-blob API *on top of* regular JetStream storage, not tiering.
- **NOT FOUND** — No authoritative nats.io throughput benchmark. NATS's stated position is that published benchmarks are "not credible" and users should self-benchmark. https://nats.io/blog/cli-benchmark/ Do not cite a msgs/s figure for JetStream.
- **INFERENCE** — JetStream is the cheapest operationally (one binary, Helm, no ZK/controllers) and has the *best native cross-region story* of any option here via mirrors/gateways. Its disqualifier for this workload is retention: no tiering means retention is bounded by provisioned disk, and 1 MiB default payload is fine for 1–5 KB events but needs a config bump if raw Solana transactions are ever carried.

### A.4 Redis Streams

- **FACT** — `XREADGROUP` with consumer groups; group holds a shared last-delivered-ID cursor, each consumer has its own **PEL**; `XACK` clears it; `XAUTOCLAIM` reassigns idle unacked entries in one call. https://redis.io/docs/latest/develop/data-types/streams/ https://redis.io/docs/latest/commands/xautoclaim/
- **FACT** — Trimming via `MAXLEN` (count) or `MINID` (ID floor, i.e. time-based); `~` enables approximate trimming. https://redis.io/docs/latest/commands/xadd/
- **FACT** — AOF `appendfsync everysec` (default): "you may lose 1 second of data if there is a disaster." https://redis.io/docs/latest/operate/oss_and_stack/management/persistence/
- **FACT** — Replication is asynchronous; acknowledged writes can be lost on failover. `WAIT` "does not make Redis a strongly consistent store… it is possible to still lose a write synchronously replicated to multiple replicas." https://redis.io/docs/latest/commands/wait/
- **FACT** — All Redis types including Streams are single-key, so a stream lives entirely on one shard. https://redis.io/docs/latest/operate/oss_and_stack/reference/cluster-spec/
- **FACT** — No object-storage tiering. Redis Enterprise "Auto Tiering"/"Flex" is **DRAM + local SSD** via Speedb, not S3/Blob. https://redis.io/docs/latest/operate/rs/databases/flash/
- **INFERENCE** — Single-key-per-shard is actually *convenient* here: one stream per chain is naturally ordered and naturally shardable. The disqualifiers are (a) memory-bound retention — replay depth is literally RAM, and (b) the ≤1s durability window plus async-replication loss on failover, which is not acceptable for a log that is the source of truth for a ClickHouse sink.

### A.5 Azure Event Hubs

- **FACT** — Not Kafka code; a proprietary broker implementing the Kafka wire protocol from **protocol version 1.0** onward. Standard/Premium/Dedicated only (not Basic). Idempotent producers and consumers supported. **Kafka Transactions: public preview, Premium/Dedicated only.** Kafka Streams: public preview, Premium/Dedicated, no ksqlDB. Compression: **Premium/Dedicated only, gzip only.** https://learn.microsoft.com/en-us/azure/event-hubs/azure-event-hubs-apache-kafka-overview
- **FACT** — SAS-token generation is **not supported** on the Kafka endpoint. Kafka consumer groups are auto-created (native Event Hubs consumer groups are not). https://learn.microsoft.com/en-us/azure/event-hubs/apache-kafka-frequently-asked-questions
- **FACT (quotas)** — https://learn.microsoft.com/en-us/azure/event-hubs/event-hubs-quotas

| Limit | Basic | Standard | Premium | Dedicated |
|---|---|---|---|---|
| Max message size | 256 KB | 1 MB | 1 MB | 20 MB |
| Max retention | 1 day | 7 days | 90 days | 90 days |
| Storage | 84 GB/TU | 84 GB/TU | 1 TB/PU | 10 TB/CU |
| Max units | 40 TU | 40 TU | 16 PU | 10 CU |
| Partitions/hub | 32 | 32 | 100 (200/PU ns) | 1,024 (2,000/CU) |
| Compacted hub | — | 1 GB/partition | 250 GB/partition | 250 GB/partition |

- **FACT** — 1 TU = **1 MB/s or 1,000 events/s ingress**; 2 MB/s or 4,096 events/s egress. https://learn.microsoft.com/en-us/azure/event-hubs/event-hubs-scalability
- **FACT** — Capture writes **Avro** to Blob/ADLS (Parquet only via a separate Stream Analytics path). Free on Premium/Dedicated, billed per-TU/hour on Standard. https://learn.microsoft.com/en-us/azure/event-hubs/event-hubs-capture-overview
- **FACT** — **Geo-disaster recovery (GA) replicates metadata only — not messages.** Separate **geo-replication** (data + metadata) is public preview, **Dedicated tier only**. https://learn.microsoft.com/en-us/azure/event-hubs/event-hubs-geo-dr https://learn.microsoft.com/en-us/azure/event-hubs/geo-replication
- **FACT `[retail API]`, Germany West Central, USD PAYG** — Standard Throughput Unit **$0.03/hr**; Basic TU $0.015/hr; Standard Ingress Events **$0.028 per 1M**; Standard Capture **$0.10/hr**; Premium Processing Unit **$1.336/hr**; Dedicated Capacity Unit **$6.849** (meter unit-of-measure is reported as "1/Day" but the value is consistent with the published hourly CU rate — treat the unit as suspect); Premium/Dedicated Extended Retention **$0.13/GB-mo**; Geo Replication Zone 1 Data Transfer **$0.09/GB**.
- **INFERENCE (the killer number)** — 20k events/s = **20 TUs** just for ingress event count, before bytes. At 2 KB that is 40 MB/s = **40 TUs by bandwidth**, above Standard's 40-TU cap for a *single chain*. Plus ingress events: 20k/s × 86400 × 30 = 51.8 Bn events/mo × $0.028/M ≈ **$1,451/mo in event charges alone, per chain**. Standard tier is structurally unfit; you land on Premium PUs (~$975/mo per PU) or Dedicated. And Standard's **7-day retention cap** kills "replay from cursor" as a recovery tool anyway.

### A.6 Apache Pulsar (brief)

- **FACT** — Built-in async geo-replication configured **per-namespace**. https://pulsar.apache.org/docs/next/concepts-replication/ Replicated subscriptions (PIP-33) sync cursor state across regions sub-second. https://github.com/apache/pulsar/wiki/PIP-33:-Replicated-subscriptions
- **FACT** — Tiered storage offloaders support **Azure Blob** via jclouds. https://pulsar.apache.org/docs/4.0.x/tiered-storage-azure/
- **FACT** — Requires operating **BookKeeper bookies + brokers + a metadata store** as separate components. https://pulsar.apache.org/docs/next/administration-zk-bk/
- **FACT** — Rust client `pulsar-rs` is pure Rust, transferred to **StreamNative** (a vendor) in 2022 — not an ASF-hosted official client. https://github.com/streamnative/pulsar-rs
- **NOT FOUND** — No production-readiness/1.0 statement for `pulsar-rs`.
- **INFERENCE** — Pulsar has the best *feature* match (geo-replication + Azure tiering + replicated cursors) and the worst operational match: three stateful components for a small team, plus the least mature Rust client of the shortlist.

### A.7 Object-storage-native Kafka (brief)

- **FACT** — WarpStream was acquired by Confluent in Sept 2024. https://www.confluent.io/press-release/confluent-acquires-warpstream-to-advance-next-gen-byoc-data-streaming/ Zero-disk stateless agents, BYOC (runs in your own cloud account), control/data plane split. https://www.warpstream.com/bring-your-own-cloud-kafka-data-streaming
- **FACT (vendor's own docs, so latency numbers are self-reported)** — p99 write **~400–600 ms** on standard object storage; **<1.5 s p99 end-to-end**; on **Azure Premium Blob**, p99 Produce **<150 ms**; "Lightning Topics" claim p99 <50 ms. https://docs.warpstream.com/warpstream/kafka/advanced-agent-deployment-options/low-latency-clusters
- **FACT** — Bufstream: Kafka-compatible on S3-compatible object storage, self-hosted; cost claims (8–10x cheaper than Kafka) are Buf's own. https://webflow.buf.build/blog/bufstream-kafka-lower-cost
- **FACT** — AutoMQ is **Apache-2.0**, diskless Kafka on object storage, with documented **Azure** support and Terraform examples. https://github.com/AutoMQ/automq
- **INFERENCE (decisive)** — 400–600 ms p99 produce latency is fine for the ClickHouse sink and state builders, and **not** fine for a bot/sniper engine where the event-to-order path is the product. If this class is used, it must be a second tier behind a low-latency hot path, not the only bus.

---

## B. Redis's appropriate role at scale

- **FACT** — "Redis' Pub/Sub exhibits **at-most-once** message delivery semantics… Once the message is sent by the Redis server, there's no chance of it being sent again. If the subscriber is unable to handle the message (for example, due to an error or a network disconnect) **the message is forever lost**." Redis's own docs then point to Streams for stronger guarantees. https://redis.io/docs/latest/develop/pubsub/
- **FACT** — `redis.conf` defaults: `client-output-buffer-limit pubsub 32mb 8mb 60` — **32 MB hard, 8 MB soft sustained 60s**. "A client is immediately disconnected once the hard limit is reached, or if the soft limit is reached and remains reached for the specified number of seconds." https://raw.githubusercontent.com/redis/redis/7.4/redis.conf
- **FACT** — Redis Cluster classic pub/sub: "The clients can send SUBSCRIBE to any node and can also send PUBLISH to any node. **It will simply broadcast each published message to all other nodes.**" https://redis.io/docs/latest/operate/oss_and_stack/reference/cluster-spec/
- **FACT** — Sharded Pub/Sub (Redis 7.0, `SSUBSCRIBE`/`SPUBLISH`) exists to fix exactly that: "It restricts the propagation of messages to be within the shard of a cluster." https://redis.io/docs/latest/develop/pubsub/
- **INFERENCE** — This pair of facts is the mechanical explanation for slow-subscriber OOM/disconnect incidents: a slow consumer's output buffer grows until it crosses 8 MB/60s or 32 MB, and in classic cluster mode every `PUBLISH` costs O(N) bus traffic regardless of where interest lives. Neither is a bug; both are documented behaviour of a fire-and-forget primitive being asked to be a bus.

**Durability**
- **FACT** — `appendfsync everysec` (default): "you may lose 1 second of data if there is a disaster." `always` is "very very slow, very safe." RDB alone: "you should be prepared to lose the latest minutes of data." https://redis.io/docs/latest/operate/oss_and_stack/management/persistence/
- **FACT** — "Redis uses by default asynchronous replication… acknowledged writes can still be lost during a failover." https://redis.io/docs/latest/operate/oss_and_stack/management/replication/
- **FACT** — `WAITAOF` (7.2+) carries the same caveat: "Unless waiting for all members of a cluster to fsync writes to disk, data can still be lost during a failover or a Redis restart." https://redis.io/docs/latest/commands/waitaof/
- **FACT** — "Redis Cluster does not guarantee **strong consistency**… Redis Cluster will lose writes that were acknowledged by the system to the client." https://redis.io/docs/latest/operate/oss_and_stack/management/scaling/ Cluster spec adds: "**last failover wins** implicit merge function… There is always a window of time when it is possible to lose writes during partitions." https://redis.io/docs/latest/operate/oss_and_stack/reference/cluster-spec/

**Topology**
- **FACT** — Sentinel: quorum detects failure, but failover requires "the vote of the **majority of the Sentinel processes**"; the docs walk a misconfigured 2-Sentinel topology and name the result "a *permanent split brain condition*." https://redis.io/docs/latest/operate/oss_and_stack/management/sentinel/
- **FACT** — Cluster recovers after `NODE_TIMEOUT` + a few seconds (failover usually 1–2 s); "not a suitable solution for applications that require availability in the event of large net splits." Cluster spec, same URL as above.
- **FACT** — Redis Enterprise Active-Active uses CRDTs for "strong eventual consistency… local values may differ across replicas for short periods of time, but they all eventually converge." https://redis.io/docs/latest/operate/rs/databases/active-active/
- **FACT** — Cluster multi-key ops only work when all keys hash to the same slot (hash tags); no cross-slot transactions. Cluster spec.

**Threading and memory**
- **FACT** — "Redis is mostly single threaded"; `io-threads` threads only the socket `write(2)`/buffer transfer, not command execution. https://raw.githubusercontent.com/redis/redis/7.4/redis.conf
- **FACT** — Redis 8 GA claims "2x more ops per second throughput by enabling multithreading… up to 112% improvement," up to 87% latency reduction on 90/149 commands vs 7.2.5. https://redis.io/blog/redis-8-ga/
- **FACT** — Official benchmarks: SET ~180K req/s and LPUSH ~188K req/s without pipelining; **SET ~1.54M and GET ~1.81M req/s with `-P 16`**; 1M random-key SETs at ~72K req/s with 99.76% ≤1 ms. Docs also restate: "It is not designed to benefit from multiple CPU cores. People are supposed to launch several Redis instances to scale out." https://redis.io/docs/latest/operate/oss_and_stack/management/optimization/benchmarks/
- **FACT** — Memory is the hard limit; `maxmemory-policy` governs eviction. https://redis.io/docs/latest/develop/reference/eviction/ Disk tiering (Auto Tiering / Flex) is Enterprise-only and is local SSD, not object storage. https://redis.io/docs/latest/operate/rs/databases/flash/

**Cache vs source of truth**
- **FACT** — Redis's own framing: "Redis… serves your cache reads and keeps them **in agreement with your source of truth**," with data "replicated to Redis Enterprise as it changes in the system of record." https://redis.io/blog/cache-consistency-strategies/
- **HONEST GAP** — There is **no single official redis.io sentence** saying "do not use Redis as your system of record," and Redis's marketing elsewhere pushes the opposite ("real-time data platform"). The argument has to be built from the durability/consistency facts above, not attributed as explicit Redis guidance.

**Alternatives (brief)**
- **FACT** — Valkey: Linux Foundation BSD-3 fork of Redis 7.2 (March 2024); 8.0 added enhanced multi-threaded I/O; 9.0 (Oct 2025) added atomic slot migration and clusters to 2000 nodes. https://www.linuxfoundation.org/blog/a-year-of-valkey
- **FACT** — Dragonfly: multi-threaded shared-nothing, each thread owns a keyspace slice; 6.43M ops/s on one `c7gn.16xlarge`; **BSL 1.1**, converts to Apache 2.0 on 2029-03-01. https://www.dragonflydb.io/docs/about/license
- **FACT** — KeyDB: multithreaded fork, acquired by Snap May 2022; "no separate commercial product and no paid support options available." https://github.com/Snapchat/KeyDB Maintenance-status concerns are secondary-source only.
- **INFERENCE** — None of these change the analysis: they make Redis faster, not durable. Swapping Redis for Valkey/Dragonfly does not turn pub/sub into a log.

---

## C. Multi-region data architecture patterns

**Home region / single writer**
- **FACT** — AWS distinguishes active-active multi-writer (DynamoDB Global Tables, the only managed AWS DB allowing multiple active writers with conflict detection) from active-passive single-writer (Aurora Global Database), and documents **write forwarding** — "forward write queries from a secondary Region endpoint to the primary Region to simplify logic in application code." All cross-region replication there is eventually consistent. https://aws.amazon.com/blogs/architecture/creating-a-multi-region-application-with-aws-services-part-2-data-and-replication/
- **HONEST GAP** — AWS never uses the phrase "home region per dataset." That vocabulary is community, not vendor.
- **FACT** — Single-writer principle: one owner mutates state, everyone else sends messages; when one writer saturates, **partition by ownership** so writers share no mutable state and need no cross-partition coordination. https://hftengineer.com/posts/single-writer-principle/
- **FACT** — Google SRE book: a stable leader simplifies design but increases latency for distant regions since all state-changing ops route through it; majority quorums tolerate f failures with 2f+1; the book recommends **five replicas minimum** in production across distinct failure domains, and warns against ad-hoc heartbeat leader election. https://sre.google/sre-book/managing-critical-state/
- **FACT** — CRDT vs leader: "A single-leader (primary-replica) setup chooses consistency… CRDTs enable active-active replication at the cost of eventual consistency. Consensus is required when a single authoritative decision must be made across replicas… CRDTs are applicable when independent updates to shared state must eventually converge." https://redis.io/blog/how-crdts-power-active-active-database-replication/
- **HONEST GAP** — No canonical academic CRDT-vs-leader paper was retrieved; Kleppmann/DDIA content is via secondary summaries only (paywalled).
- **INFERENCE** — For this platform the natural ownership key is **the chain**. Each chain's ingest, its log partitions, and its state builders have exactly one home region; other regions get read replicas and derived views. That sidesteps write conflicts entirely and makes "region evacuation" mean "move a chain's home," which is a small, testable operation.

**Control plane vs data plane, static stability**
- **FACT** — AWS: "Control planes provide the administrative APIs used to create, read and describe, update, delete, and list (CRUDL) resources, while data planes handle day-to-day service traffic… Data planes typically have higher availability design goals than control planes and are usually less complex." Guidance: minimise control-plane operations during a degradation event. https://docs.aws.amazon.com/wellarchitected/latest/reliability-pillar/rel_withstand_component_failures_avoid_control_plane.html
- **FACT** — "Static stability using Availability Zones": "In a statically stable design, the overall system keeps working even when a dependency becomes impaired." **Bimodal behaviour** — a workload behaving differently under failure — is the thing to eliminate. For a 3-AZ active-active deployment, pre-provision **~50% overcapacity (each zone able to carry ~66%)** so losing a zone needs no scaling event. https://aws.amazon.com/builders-library/static-stability-using-availability-zones/
- **FACT (the best case study)** — Cloudflare's Nov 2–4 2023 outage: PGE maintenance → transformer ground fault → both utility feeds and all 10 generators down → UPS rated 10 min lasted 4. **~40.5 hours** total. Despite three nominally active-active Oregon facilities, PDX-04 alone hosted the largest analytics cluster and the Kafka/ClickHouse log-processing pipeline. Dashboard, APIs, analytics and logging died; **"Throughout the incident, Cloudflare's network and security services continued to work as expected… traffic through our network was not impacted."** Remediations: "Remove dependencies on our core data centers for control plane configuration of all services"; "Ensure that the control plane running on the network continues to function even if all our core data centers are offline"; and the admission "We had never tested fully taking the entire PDX-04 facility offline." https://blog.cloudflare.com/post-mortem-on-cloudflare-control-plane-and-analytics-outage/
- **INFERENCE** — The single most transferable lesson: *nominal* redundancy that one facility silently anchors is not redundancy. A per-chain audit of "which single node/AZ would take this chain's whole pipeline down" is the cheapest high-value exercise available.

**Cell-based architecture**
- **FACT** — "A cell-based architecture uses multiple isolated instances of a workload… Each cell is independent, does not share state with other cells, and handles a subset of the overall workload requests." A thin **cell router** ("the thinnest possible layer") maps by partition key; a separate control plane provisions cells and migrates tenants. "If a workload uses 10 cells to service 100 requests, when a failure occurs in one cell, 90% of the overall requests would be unaffected." Explicitly not necessarily more infra. https://docs.aws.amazon.com/wellarchitected/latest/reducing-scope-of-impact-with-cell-based-architecture/what-is-a-cell-based-architecture.html
- **FACT** — Slack, after a June 30 2021 us-east-1 gray failure ("a network link that connects one availability zone with several other availability zones… experienced intermittent faults") made **AZs the cells**: every service in every AZ, strict same-AZ traffic containment, per-AZ drain via Envoy weighted clusters + RTDS through their xDS control plane, propagating "on the order of seconds," targeting drain of an AZ "within 5 minutes" for a 99.99% SLA. https://slack.engineering/slacks-migration-to-a-cellular-architecture/
- **FACT** — Shuffle sharding: with 8 instances and shards of 2 there are "56 potential shuffle shards" vs 4 disjoint shards; with shards of 4 and 3 retries "we can reduce the impact to 1/1680 of our total customer base." https://aws.amazon.com/blogs/architecture/shuffle-sharding-massive-and-magical-fault-isolation/

**Routing by dataset ownership**
- **FACT** — Figma's DBProxy separates logical from physical sharding; sharding keys drawn from a small fixed set — **user_id, file_id, org_id** — since "most tables at Figma could be naturally associated with one of these"; shadow-planning tested candidate schemes against live traffic; targeted 90% query coverage; 9-month design-to-production; 100x growth handled. https://www.figma.com/blog/how-figmas-databases-team-lived-to-tell-the-scale/
- **FACT** — Discord's own blog documents the failure mode of one-owner-per-partition under skew: on the BEAM VM "when someone joined a guild with 100,000 members, they would have to build a new list with 100,001 members," fixed with a Rust-backed SortedSet (0.4–2.85 µs inserts) serving guilds "from the 3 person guild… to 200,000 people." https://discord.com/blog/using-rust-to-scale-elixir-for-11-million-concurrent-users
- **HONEST GAP** — The frequently-cited `shard = (guild_id >> 22) % num_shards` formula appears only in third-party explainers, not a Discord engineering post. Treat as unverified.
- **INFERENCE** — Figma's "small fixed set of sharding keys" maps directly: **chain_id, token/mint, user_id**. Picking those three up front, and refusing any query that cannot be answered within one of them, is what makes cells possible later.

**Region evacuation**
- **FACT** — Netflix Chaos Kong simulates full-region failure in production "every few weeks," and during a real us-east-1 issue Netflix "experienced a brief availability blip… but sidestepped any significant impact." https://netflixtechblog.com/chaos-engineering-upgraded-878d341f15fa
- **FACT** — Project Nimble cut full region failover from "close to an hour to less than 10 minutes," "cost neutral," via per-microservice hot-standby pools injected into live clusters rather than cold scaling. https://netflixtechblog.com/project-nimble-region-evacuation-reimagined-d0d0568254d4
- **FACT** — Uber runs multi-region Kafka specifically for region-level failover https://eng.uber.com/kafka/ and a 350 PB dual-region data lake with HiveSync replica consistency checks ahead of failover. https://www.uber.com/us/en/blog/building-ubers-data-lake-batch-data-replication-using-hivesync/
- **HONEST GAP** — Stripe's multi-region post exists (https://stripe.dev/blog/load-balancing-stripe-api-calls-multiple-aws-regions) but could not be fetched; only its existence is confirmed.

**Geo steering**
- **FACT** — Cloudflare **geo steering** routes by country/region/(Enterprise) PoP to fixed pools — the right tool for hard data-residency routing; **proximity steering** routes to the nearest pool by lat/long, using EDNS Client Subnet for non-proxied requests. https://developers.cloudflare.com/load-balancing/understand-basics/traffic-steering/steering-policies/geo-steering/ https://developers.cloudflare.com/load-balancing/understand-basics/traffic-steering/steering-policies/proximity-steering/
- **FACT** — Anycast: every Cloudflare DC announces the same prefix; "if a data center goes offline, BGP withdraws the route, and traffic shifts to the next nearest location" — no DNS change on failover. https://blog.cloudflare.com/a-brief-anycast-primer/
- **FACT** — Azure Traffic Manager offers Priority, Weighted (1–1000), Performance (explicitly "can't account for real-time changes in network configuration or load"), Geographic, Multivalue, Subnet. https://learn.microsoft.com/en-us/azure/traffic-manager/traffic-manager-routing-methods
- **FACT** — Azure's own layering: "Front Door and Traffic Manager are the global tier… Inside a region, Azure Load Balancer (layer 4) and Application Gateway (layer 7) spread traffic." Traffic Manager "sits outside the path, in DNS"; Front Door terminates TCP/TLS at edge PoPs and "sits in the path of every request." https://learn.microsoft.com/en-us/azure/aks/reliability-multi-region-deployment-models
- **INFERENCE** — Traffic Manager is DNS-only, so failover is bounded by client TTL honouring and it cannot do per-request steering. For a platform already on Cloudflare with an existing anycast footprint, Cloudflare LB geo steering plus origin health checks is the lower-latency, lower-cost option; Front Door's value would be Azure-native WAF/private-origin integration, not routing quality.

**Azure specifics — real numbers `[retail API]`, Germany West Central, USD PAYG, 2026-09-12**
- **FACT** — **Inter-region data transfer: $0.02/GB** (`Standard Inter-Region Data Transfer`).
- **FACT** — **Inter-AZ data transfer: $0.01/GB In *and* $0.01/GB Out** (`Standard Inter-Availability Zone Data Transfer In`/`Out`). **This resolves the conflict** between the "same-AZ transfer is free" line on the pricing page and third-party claims: same-AZ is free, *cross*-AZ is $0.01/GB each way.
- **FACT** — **Global VNet peering: $0.035/GB Inter-Region Ingress AND $0.035/GB Inter-Region Egress** (`Global Virtual Network Peering`) — i.e. **$0.07/GB** for one cross-region transfer, **3.5x the plain inter-region rate**.
- **FACT** — Internet egress: first 100 GB/mo free; then **$0.087/GB** (one meter) / **$0.08/GB** (another), tiering down to $0.05/GB at ~150 TB. Ingress free. Also corroborated at https://azure.microsoft.com/en-us/pricing/details/bandwidth/ (NA/EU $0.087/GB first 10 TB; Asia/Oceania/MEA $0.12/GB; South America inter-region $0.16/GB).
- **FACT** — **Azure Front Door base fees: Standard $35/month, Premium $330/month** `[retail API]`; Standard requests from **$0.009–0.01125 per 10K**; Premium requests from $0.0259/10K; Premium Data Transfer Out from **$0.0825/GB** (Zone 1) down to $0.0054/GB in cheaper zones; edge-to-origin in NA/EU $0.02/GB. Corroborated at https://learn.microsoft.com/en-us/azure/frontdoor/understanding-pricing
- **FACT** — AKS spreads nodes evenly across zones 1/2/3 with a zonal node pool; Standard LB balances across zones. https://learn.microsoft.com/en-us/azure/aks/reliability-zone-resiliency-recommendations Standard tier: **99.95% API-server SLA with AZs, 99.9% without, ~$0.10/cluster-hour (~$73/mo)**; Free tier has no financially-backed SLA. https://learn.microsoft.com/en-us/azure/aks/free-standard-pricing-tiers
- **FACT** — Azure's three multi-region AKS models with verbatim trade-offs: active-active (no data loss, high resiliency, better utilisation / complex, costly, needs LB); active-passive (simpler, cheaper / data-loss risk, longer recovery, underutilised); passive-cold (cheapest / highest data-loss risk, manual activation, "out-of-scope" for serious production). Recommended global LBs: Front Door, Traffic Manager, cross-region Load Balancer, Fleet Manager. https://learn.microsoft.com/en-us/azure/aks/reliability-multi-region-deployment-models
- **FACT** — Reference VM prices `[retail API]`, Linux PAYG: **D4ps_v6 $0.168/hr (~$123/mo)**, **D8ps_v6 $0.335/hr (~$245/mo)**, **D8s_v5 $0.46/hr (~$336/mo)**, **L8s_v3 (local NVMe) $0.832/hr (~$607/mo)**.
- **INFERENCE (cost model that matters)** — At 40 MB/s of cross-region stream replication, one chain's continuous replication costs 40 MB/s × 2.59 Ms/mo ≈ **103.7 TB/mo**. At **$0.02/GB** that is **~$2,074/mo**; over **global VNet peering at $0.07/GB it is ~$7,260/mo**. Two conclusions follow: (1) never carry cross-region stream traffic over global VNet peering when plain inter-region transfer will do; (2) replicating the *raw* firehose across regions is the single largest line item in a multi-region design, so replicate **derived, compacted views** and keep the raw log home-region-only.

**Data residency**
- **FACT** — Microsoft's EU Data Boundary is "a geographically defined boundary within which Microsoft has committed to store and process Customer Data and personal data," covering the 27 EU states plus Liechtenstein, Iceland, Norway, Switzerland. https://learn.microsoft.com/en-us/privacy/eudb/eu-data-boundary-learn
- **FACT** — GDPR Art. 44 restricts EEA-outbound personal-data transfers; fines up to €20M or 4% of global turnover. On-chain immutability conflicts with rectification/erasure; the recommended pattern is to keep personal data **off-chain** with only pointers/hashes on-chain. https://www.europarl.europa.eu/RegData/etudes/STUD/2019/634445/EPRS_STU(2019)634445_EN.pdf
- **INFERENCE (needs legal review, not settled)** — Public on-chain trade events are plausibly not personal data once fully public and pseudonymous; **user accounts joined against wallet activity** very likely are, and would need EU-region storage for EU users. This is the argument for putting the *user/control plane* under a residency-aware home-region rule even if the *chain data plane* is replicated freely.

---

## D. Blockchain-specific ingestion semantics

**D.1 Fork / undo (the model to copy)**
- **FACT** — Firehose: each block sent to clients carries "Block number and hash," "Last irreversible block information," and "Fork step (new, undo, or irreversible)." Each ForkDB event contains "the step's type of `new`, `undo`, or `irreversible`," the block it relates to, and a cursor. Example sequence: `new 1b, new 2b, undo 2b, new 2a, new 3a`. https://firehose.streamingfast.io/firehose/architecture/data-flow
- **FACT** — "Clients can resume streaming from any cursor, **even if the block was on a fork that has since been abandoned**," because "all forks are preserved in the forked blocks storage." The cursor "contains information that is required to reconstruct an equivalent forked or canonical instance" of the ForkDB. Same URL.
- **INFERENCE** — This is the single most important design borrowing available. A normalized event should carry `(step, block_ref, parent_ref, last_irreversible)` and the cursor should be opaque-but-self-describing enough to rebuild fork state. Anything less means a consumer that reconnects mid-reorg cannot know whether to undo.

**D.2 Solana finality**
- **FACT** — Official commitment table: **processed** = received block + on majority fork + contains target tx; **confirmed** adds "66%+ stake voted on block"; **finalized** additionally requires "**31+ confirmed blocks built atop block**." https://docs.anza.xyz/consensus/commitments
- **FACT** — solana.com phrasing: processed is "the newest view, but **it can still be rolled back**"; confirmed is "directly voted on by a supermajority of stake"; finalized has "maximum lockout." https://solana.com/docs/rpc
- **FACT** — Chainspect reports Solana block time **317 ms** and **finality 12.8 s**. https://chainspect.app/chain/solana
- **FACT** — **Alpenglow (SIMD-0326)** passed governance with **98.27% approval** (Sept 2025), targeting ~150 ms finality via Votor (replacing vote transactions) with Rotor replacing Turbine in a later phase; Solana Foundation targets activation with **Agave 4.3 in October 2026**, after live community validator testing from May 2026. https://solana.com/upgrades/alpenglow and https://crypto.news/solana-alpenglow-targets-150ms-finality-in-october/ (the governance-result figure is from news coverage of the vote, not a Solana Foundation page — treat the percentage as secondary-sourced)
- **INFERENCE** — Today the ingestion cursor must be `(slot, block_hash, parent_slot)` with a rollback window of ~32 slots ≈ 13 s, and the 12.8 s confirmed→finalized gap is the window in which UNDO must be supported. If Alpenglow ships as designed, that window collapses to sub-second and the undo path becomes far cheaper — but **do not design it away**, because the undo path is also what handles operator restarts and RPC provider disagreement.

**D.3 EVM finality**
- **FACT** — Official block tags: `safe` = "the latest safe head block"; `finalized` = "the latest finalized block"; `latest` = "the latest proposed block." https://ethereum.org/en/developers/docs/apis/json-rpc/
- **FACT** — OP Stack (Base): the **unsafe** head "is the highest unsafe L2 block that a rollup node knows about… nodes may apply L2 blocks out of band ahead of time, and then **reorg when L1 data conflicts**"; the **safe** head "may only be reorged out due to L1 reorgs"; the **finalized** head is derived from L1 blocks "older than two L1 epochs (64 L1 time slots)" and is "an irreversible block hash." https://specs.optimism.io/glossary.html and https://docs.optimism.io/stack/rollup/outages
- **FACT** — Arbitrum: soft finality at sequencer inclusion (~250 ms); hard finality after the L1 batch finalizes (~15 min), at which point "clients can treat their transaction's finality as equivalent to that of an ordinary Ethereum transaction." Force inclusion via the Delayed Inbox after 24 h; a sequencer outage past that window "can lead to a reorganization of blocks in Arbitrum." https://docs.arbitrum.io/how-arbitrum-works/deep-dives/sequencer and https://docs.arbitrum.io/learn-more/faq
- **FACT** — BNB BEP-126 fast finality: a block is **justified** when it gets ⅔+ validator attestation in its direct child's header, and **finalized** once it is justified and its direct child is also justified; "Once a block has been finalized, it won't be reverted forever"; achieved "within two blocks in most cases." https://github.com/bnb-chain/BEPs/blob/master/BEPs/BEP126.md (the `docs.bnbchain.org/.../fast-finality/` page 404s)
- **INFERENCE** — The practical L2 rule: **the sequencer-fed hot path is the unsafe head and it can reorg.** A trading product must consume the unsafe head for latency and reconcile against `safe` on a lag, treating the gap as an UNDO window minutes wide (13 min on Base and Arbitrum per Chainspect) rather than seconds.

**D.4 Robinhood Chain — what is actually documented**
- **FACT** — Official docs confirm: Arbitrum Orbit / "Arbitrum Dedicated Blockchains," fully EVM-compatible, native gas token **ETH**, and a **first-come-first-served sequencing model** where "the order is determined strictly by the arrival time at the sequencer… no transaction can bypass others by paying higher fees." https://docs.robinhood.com/chain
- **FACT** — Network details: **mainnet chain id 4663**, testnet **46630**; recommended RPC `https://robinhood-mainnet.g.alchemy.com/v2/{API_KEY}`, WS `wss://robinhood-mainnet.g.alchemy.com/v2/{API_KEY}`; **sequencer feed `wss://feed.mainnet.chain.robinhood.com`**; public RPC `https://rpc.mainnet.chain.robinhood.com` is "rate-limited and not recommended for production"; explorer `robinhoodchain.blockscout.com`. https://docs.robinhood.com/chain/connecting
- **HONEST GAP — this is the most important negative finding** — The official docs **do not state block time, finality model, AnyTrust-vs-Rollup configuration, DA layer, reorg semantics, or throughput.** Third-party sources claim ~100 ms blocks, Ethereum settlement, and EIP-4844 blob DA, and that it went live 2026-07-01 (e.g. https://eco.com/support/en/articles/15859739-what-is-robinhood-chain-inside-robinhood-s-arbitrum-l2), but **none of that is officially documented**. The codename "Pons" appears only as the name of a DEX on the chain in third-party listings, not as an official chain codename in Robinhood's docs — I found no official use of "Pons" for the chain itself.
- **INFERENCE** — Two actionable consequences. (1) The **sequencer feed websocket** is the real low-latency ingestion surface and is officially documented — it should be the primary hot path, with Alchemy RPC as the reconciliation path. (2) Because finality is undocumented, the safe default is to inherit **generic Arbitrum Orbit semantics**: sequencer-soft immediately, hard finality only after L1 batch finalization, and treat everything before that as reorg-eligible. Do not assume Orbit-chain finality matches Arbitrum One's without confirmation from Robinhood.

**D.5 Stream semantics and delivery**
- **FACT** — Alchemy `logs`: "When a chain reorganization occurs, logs that are part of blocks on the old chain will be emitted again with the property **removed set to `true`**… If `removed` is not included in the response payload then the logs are still a part of the canonical chain." https://www.alchemy.com/docs/reference/logs
- **FACT** — Alchemy `newHeads`: "you may see multiple headers emitted with the same height (block number), and when this happens the **later (highest) block number should be taken as the correct one** after a reorganization." https://www.alchemy.com/docs/reference/newheads
- **INFERENCE** — `newHeads` gives you *no explicit undo signal* — only duplicate heights. A consumer that keys purely on block number will silently corrupt on reorg. The `logs` `removed:true` flag is the only first-class undo signal in the standard EVM subscription surface, and it is per-log, not per-block. Any normalized event model must therefore synthesize block-level UNDO from parent-hash mismatch, not rely on the provider to emit it.
- **FACT** — Exactly-once delivery is impossible: "FLP and the Two Generals Problem are **not design complexities, they are impossibility results**." The practical answer: "The way we achieve exactly-once delivery in practice is by faking it… Either the messages themselves should be idempotent… or we remove the need for idempotency through deduplication." https://bravenewgeek.com/you-cannot-have-exactly-once-delivery/
- **FACT** — ClickHouse `ReplacingMergeTree`: "Data deduplication occurs **only during a merge**. Merging occurs in the background **at an unknown time**, so you can't plan for it." "Queries can, therefore, produce incorrect answers… To obtain correct answers, users will need to complement background merges with query time deduplication [`FINAL`]." And "do not count on" `OPTIMIZE`. https://clickhouse.com/docs/engines/table-engines/mergetree-family/replacingmergetree
- **FACT** — ClickHouse offers `insert_deduplication_token` "for each batch of rows to ensure that multiple inserts of the same batch won't result in the same rows being re-inserted" — necessary when columns use non-idempotent defaults like `DateTime64(3) DEFAULT now()`. https://clickhouse.com/docs/guides/developer/deduplication For async inserts the equivalent is `async_insert_deduplicate`. https://clickhouse.com/blog/asynchronous-data-inserts-in-clickhouse
- **INFERENCE (concrete recommendation)** — Do not pursue exactly-once. Use at-least-once delivery plus a natural idempotency key — **`(chain_id, block_hash, tx_hash, log_index)`** on EVM and **`(chain_id, slot, block_hash, tx_signature, instruction_index)`** on Solana — set as the `insert_deduplication_token`, with `ReplacingMergeTree` for eventual convergence and `FINAL`/`argMax` at query time for correctness. Note that `block_hash` (not `block_number`/`slot`) must be in the key, or a reorged block's events will be mistaken for duplicates of the canonical block's.

**D.6 Backfill parallelism and checkpointing**
- **FACT** — `cryo` chunks by block range, **default 1,000 blocks per file**, configurable via `--chunk-size` or `--n-chunks`, with `--align` to snap boundaries to regular intervals "e.g. (1000 2000 3000), not (1106 2106 3106)". Separate `--max-concurrent-chunks` and `--max-concurrent-requests`. Output Parquet (default), CSV, JSON. Warning: "cryo's default settings will slam a node too hard for use with 3rd party RPC providers." https://github.com/paradigmxyz/cryo
- **FACT** — Envio HyperSync claims "up to 1000x faster than traditional RPC methods" with client libraries for **Python, Rust, Node.js, Go**; examples cite an Arbitrum log scan in 2 seconds. **No blocks/s or events/s figure is published.** https://docs.envio.dev/docs/HyperSync/overview
- **INFERENCE** — `cryo`'s aligned-chunk convention is worth copying wholesale: aligned boundaries make a backfill chunk idempotently re-runnable and make "which ranges are done" a set of integers rather than a cursor, which is exactly what you want for parallel backfill across N workers. Reserve opaque cursors for the *live* tail, where fork state matters, and use aligned block ranges for the *historical* body, where it does not.

---

## E. Capacity reference numbers

**Chain throughput** (source: Chainspect live dashboard, a third-party aggregator — good for orders of magnitude, not for billing)
- **FACT** — Solana: current **1,360 tx/s**, max over 100 blocks **11,015 tx/s**, theoretical 65,000, block time **317 ms**, finality **12.8 s**. https://chainspect.app/chain/solana
- **FACT** — Base: current **88.6 tx/s**, max **2,515 tx/s**, block time **2 s**, finality **13 m 13 s**; 319K tx in the measured hour, avg fee $0.017. https://chainspect.app/chain/base
- **FACT** — BNB Chain: current **203 tx/s**, max **3,252 tx/s**, block time **450 ms**, finality **650 ms**. https://chainspect.app/chain/bnb-chain
- **FACT** — Arbitrum One: current **16.3 tx/s**, max **2,036 tx/s**, block time **250 ms**, finality **13 m 48 s**. https://chainspect.app/chain/arbitrum
- **FACT (official Base docs)** — Full block time **2 s**; **10 flashblocks per block at ~200 ms**; flashblock build P50 ~10 ms; **full block gas budget ~400M gas**; per-tx max 16,777,216 gas; first flashblock ~40M gas. "Base has sustained multiple bursts of over 5,000 TPS," with the caveat that "there is no single transactions-per-second value that applies to every workload." DA throughput is the primary bottleneck. https://docs.base.org/base-chain/network-information/throughput-and-limits
- **FACT (Solana real-TPS range, secondary)** — Q1 2026 true (non-vote) TPS averaged **1,303**, an all-time high; mid-2026 analytics put non-vote TPS between **1,600 and 3,800** with total TPS spiking above 6,000. https://x.com/SolanaFloor/status/2046134368813699392
- **HONEST GAPS** — Chainspect's Hyperliquid page loads but **every metric is an unpopulated dash** — no usable HyperEVM number. **No public throughput figure of any kind was found for Robinhood Chain.** I also found **no reliable public figure for DEX swap events per second** on any chain; Dune/DefiLlama dashboards were not reachable within the search budget. Treat "DEX trade events/s" as a number you must measure from your own indexer, not cite.
- **INFERENCE (the capacity model)** — Solana at ~1.4–3.8k non-vote TPS, with perhaps 5–15% of transactions being DEX trades producing 1–5 normalized events each, lands in the **hundreds to low thousands of events/s** range — i.e. the low end of the stated 1k–20k band. The 20k figure is a peak/multi-chain aggregate, not a Solana steady state. Size the *hot path* for 20k and the *steady state* for ~2k.

**ClickHouse ingest**
- **FACT** — **~4 million rows/second** sustained on a single ClickHouse Cloud server (59 cores, 236 GiB) loading 65 billion rows in ~240 min, with 32 parallel insert threads and a 10M-row insert block. https://clickhouse.com/blog/supercharge-your-clickhouse-data-loads-part2
- **FACT** — Batch **≥1,000 rows minimum, 10,000–100,000 optimal**; keep sync inserts to roughly **one insert query per second**. https://clickhouse.com/docs/best-practices/selecting-an-insert-strategy
- **FACT** — `parts_to_delay_insert` default **1000** (inserts delayed); `parts_to_throw_insert` default **3000** (inserts rejected). https://clickhouse.com/docs/operations/settings/merge-tree-settings
- **FACT** — Async inserts: `async_insert_busy_timeout_ms` default **200 ms OSS / 1000 ms Cloud**; flush triggers on whichever of time/size/count fires first; `wait_for_async_insert=1` is the default (durable, blocks until flush). https://clickhouse.com/blog/asynchronous-data-inserts-in-clickhouse
- **INFERENCE** — At 20k events/s a **1-second batch is 20,000 rows** — squarely in the optimal 10k–100k window, at 1 insert/s, exactly as documented. The 4M rows/s single-node ceiling means ClickHouse ingest is **200x headroom** on this workload. The realistic failure mode is not throughput but **too-many-parts from high-cardinality partition keys** — partitioning by `(chain_id, toYYYYMM(ts))` rather than anything per-token is the load-bearing decision.

**Kafka / Redpanda per-broker**
- **FACT** — Confluent: **605 MB/s peak stable** across 3 `i3en.2xlarge` brokers (RF=3, 100 partitions, 1 KB msgs); **p99 5 ms at 200 MB/s**; disk-bound at ~655 MB/s combined disk bandwidth. https://developer.confluent.io/learn/kafka-performance/
- **FACT (vendor benchmark, Confluent vs competitors)** — Kafka **605 MB/s**, Pulsar **305 MB/s**, RabbitMQ **38 MB/s** on identical hardware. https://www.confluent.io/blog/kafka-fastest-messaging-system/
- **FACT** — Redpanda: ~1 GB/s per core claimed, **100 MB/s per core** as conservative planning; 2 GB RAM/core; 2 MB per partition-replica. https://docs.redpanda.com/current/deploy/redpanda/manual/sizing/

**Redis**
- **FACT** — SET ~180K req/s and LPUSH ~188K req/s unpipelined; **SET ~1.54M / GET ~1.81M req/s with `-P 16`**. https://redis.io/docs/latest/operate/oss_and_stack/management/optimization/benchmarks/
- **HONEST GAP** — **No official Redis pub/sub or Streams throughput number exists.** Do not cite one. The relevant scaling fact is structural, not numeric: in classic cluster mode every PUBLISH is O(cluster size), and per-subscriber fan-out multiplies bytes by subscriber count against a 32 MB per-client buffer ceiling.

**Azure hardware ceilings**
- **FACT** — Max NIC bandwidth: **D4ps_v6 12,500 Mbps**, **D8ps_v6 15,000 Mbps**, **D16ps_v6 15,000 Mbps** (Arm64 Cobalt 100, 4 GiB/vCPU). https://learn.microsoft.com/en-us/azure/virtual-machines/sizes/general-purpose/dpsv6-series **D8s_v5 and D16s_v5 both 12,500 Mbps.** https://learn.microsoft.com/en-us/azure/virtual-machines/sizes/general-purpose/dsv5-series
- **FACT** — Uncached Premium SSD limits: D4ps_v6 **212 MB/s / 6,400 IOPS**; D8s_v5 **290 MB/s / 12,800 IOPS**; D16s_v5 **600 MB/s / 25,600 IOPS**. Same URLs.
- **FACT** — Premium SSD: **P10 = 500 IOPS / 100 MB/s**, **P20 = 2,300 IOPS / 150 MB/s**, **P30 = 5,000 IOPS / 200 MB/s** (burst P30 to 30,000 IOPS / 1,000 MB/s, unlimited duration). **Premium SSD v2** baseline 3,000 IOPS + 125 MB/s free, scaling to 80,000 IOPS / 2,000 MB/s. https://learn.microsoft.com/en-us/azure/virtual-machines/disks-types
- **FACT** — Azure Blob per-account defaults: **40,000 req/s** and **60 Gbps ingress / 200 Gbps egress** in high-tier regions (20,000 req/s, 25/50 Gbps elsewhere); single block blob target **3,000 req/s**. https://learn.microsoft.com/en-us/azure/storage/blobs/scalability-targets-standard-account
- **FACT `[retail API]`** — Blob Hot LRS storage ~$0.0451–0.049/GB-mo (tiered); Cool LRS **$0.01/GB-mo**; Hot LRS write ops $0.0702/10K; Cold LRS write ops $0.234/10K.
- **INFERENCE (the binding constraint)** — 20k events/s × 2 KB = **40 MB/s = 320 Mbps**, or 2.6% of a D8ps_v6 NIC. With RF=3 replication that is ~120 MB/s of broker-side disk write = **960 Mbps**, still only 6.4% of NIC — but **P20's 150 MB/s and 2,300 IOPS is the real ceiling**, and a P10 at 100 MB/s / 500 IOPS is *not* adequate for a broker. The correct sizing conclusion: network is never the constraint at this scale; **managed-disk IOPS is**, which is exactly why Redpanda's docs push local NVMe (Lsv3/Dads) and why P30-or-Premium-v2 is the floor for any broker or ClickHouse node.

---

## Comparison table

Cost column: "rough cost at RF3 small" = 3 replicas sized for ~100 MB/s aggregate, Germany West Central PAYG, compute only, excluding storage/egress. Derived from `[retail API]` VM prices above — **INFERENCE**, not quoted pricing.

| | **Kafka (KRaft, Strimzi)** | **Redpanda** | **NATS JetStream** | **Redis Streams** | **Azure Event Hubs** | **WarpStream / AutoMQ** |
|---|---|---|---|---|---|---|
| **Durability** | Strong. RF3 + `min.insync=2` + `acks=all`; rejects writes rather than under-replicate | Strong. Raft per partition, quorum commit | Strong within a cluster (Raft quorum); **eventual across regions** | **Weak.** AOF everysec ≤1 s loss; async replication loses acked writes on failover | Strong, managed; Kafka transactions only in **preview**, Premium/Dedicated | Object-storage durable (11 nines class); ack after object write |
| **Replay from cursor** | Yes, offsets; unlimited retention with tiering | Yes, offsets; unlimited with Tiered Storage (Enterprise) | Yes — `by_start_sequence` / `by_start_time`; depth bounded by disk | Yes — stream IDs + PEL; **depth bounded by RAM** | Yes, but **7 d Standard / 90 d Premium+** hard cap | Yes, effectively unlimited (object storage is the log) |
| **Per-partition ordering** | Yes, per partition | Yes, per partition | Yes — **global order per stream**; no intra-stream parallel partitions | Yes — stream is single-key, single-shard, inherently ordered | Yes, per partition (32 Standard / 1,024 Dedicated) | Yes, per partition |
| **Tiering to object storage** | KIP-405 GA in 3.9, **but no built-in plugin**; Azure Blob via Aiven/LinkedIn third-party; **no compacted topics**; one-partition-per-fetch remote reads | **First-party Azure Blob + ADLS** — but **Enterprise licence required** | **None.** Open feature request only | **None.** Enterprise "Flex" is local SSD, not Blob | Capture → Blob/ADLS in **Avro** (an archive, not a replayable tier) | **It is the design.** Native Azure Blob (WarpStream, AutoMQ) |
| **Cross-region** | MirrorMaker2 / Cluster Linking (commercial); DIY | Shadowing / Remote Read Replicas — **Enterprise**; Stretch Clusters via operator | **Best in class** — mirrors, sources, leaf nodes, gateways with interest-based forwarding | Nothing native; Enterprise Active-Active CRDT doesn't apply to streams | **Geo-DR replicates metadata only**; true geo-replication = preview, Dedicated only | Stateless agents + regional object storage; region = a bucket |
| **Rust client maturity** | `rdkafka` (librdkafka), 34.9M downloads, pre-1.0, C dep; `rskafka` lacks consumer groups | Same `rdkafka` (Kafka wire protocol) | `async-nats` — **official, nats-io org**, built-in `jetstream`, pre-1.0 | `redis-rs` (mature, already in use) | Same `rdkafka`, minus unsupported APIs | Same `rdkafka` |
| **K8s ops burden** | **Highest.** 3 controllers + 3 brokers = 6 stateful pods; Strimzi rolling-restart/quorum issues open | **Moderate.** 3 pods, one binary; strict reqs: XFS/ext4, no NFS, 2.22 GiB/core, requests==limits, local NVMe preferred | **Lowest.** Helm StatefulSet, single binary, operator deprecated in favour of Helm | Lowest (already running) — but it isn't a log | **Zero** (managed PaaS) | Low — stateless agents, no PVs; state is the bucket |
| **Rough cost, RF3 small** | 3 brokers D8ps_v6 + 3 controllers D4ps_v6 ≈ **$1,104/mo** compute + P30 disks | 3 × D8ps_v6 ≈ **$735/mo** (or 3 × L8s_v3 NVMe ≈ **$1,821/mo**) **+ Enterprise licence (not public)** | 3 × D4ps_v6 ≈ **$369/mo** + disk | Already paid; RAM is the cost | **Structurally expensive:** 20k ev/s exceeds Standard's 40-TU cap; Premium PU $1.336/hr ≈ **$975/mo/PU**; ingress events alone ≈ **$1,451/mo/chain** at $0.028/M | Agents ≈ 3 × D4ps_v6 **$369/mo** + Blob $0.0451/GB-mo; AutoMQ is **Apache-2.0**, WarpStream is commercial BYOC |
| **Disqualifier for this workload** | Operational surface + third-party tiering plugin | Enterprise licence is mandatory if you want the tiering you're choosing it for | No object-storage tiering → retention = provisioned disk | Memory-bound retention + ≤1 s durability + lossy failover | 7-day Standard retention + per-event billing + metadata-only geo-DR | **p99 produce 400–600 ms** — fine for sink/state, wrong for the bot path |

---

## What I could not find (stated plainly)

1. **Robinhood Chain block time, finality model, DA layer, reorg semantics, and throughput are not in the official docs.** Chain id (4663/46630), RPC/WS endpoints, the sequencer feed URL, FCFS sequencing, ETH gas, and Orbit/EVM-equivalence *are*. "Pons" appears in third-party listings only as a DEX on the chain, not as an official chain codename.
2. **No HyperEVM/Hyperliquid throughput numbers** — Chainspect's page renders with all metrics blank.
3. **No public DEX-trades-per-second figure** for any chain, and **no public typical-normalized-trade-event-size figure**. These must come from your own indexer.
4. **No official NATS JetStream throughput benchmark** — NATS explicitly discourages published benchmarks.
5. **No official Redis pub/sub or Streams throughput number.**
6. **No single official Redis statement** saying "don't use Redis as the system of record" — the case must be built from the durability facts.
7. **Kafka tiered storage + JBOD interaction** is not addressed either way in current official docs.
8. **Redpanda Enterprise licence pricing is not public**, and no primary changelog itemises exactly which features moved between BSL and Enterprise at v24.3 (only the 30-day auto-trial change is documented).
9. **Kafka/Redpanda benchmarks conflict** — Redpanda's own benchmark and an independent one reach opposite conclusions about sustained-load throughput. At 2–100 MB/s per chain, both are far from either system's breaking point, so the disagreement should not drive the decision.
10. **Kleppmann/DDIA is secondary-sourced only** (paywalled), and no canonical academic CRDT-vs-leader paper was retrieved.
11. **Stripe's multi-region mechanism** — post exists, body unfetchable.
12. **Discord's `guild_id >> 22` sharding formula** is third-party only, not confirmed from a Discord engineering post.
13. **AKS-specific cross-zone billing** is not documented separately; the `[retail API]` `Standard Inter-Availability Zone Data Transfer In/Out` meters at $0.01/GB each way are the authoritative general answer, and I am inferring they apply to AKS pod/node traffic.

Note: the session's WebSearch budget (200 calls) was exhausted partway through. All Azure dollar figures above were recovered directly from the Azure Retail Prices API, which is more authoritative than the JS-rendered pricing pages, and resolved two conflicts the earlier research had flagged as unresolved (cross-AZ transfer, and global VNet peering vs plain inter-region transfer).
