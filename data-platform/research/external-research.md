# External research: synthesis (rev 2)

*2026-09-14. Synthesis of `competitors-and-indexers.md` (E) and `infra-building-blocks.md` (F), both primary-source reports with a URL on every fact. This file keeps the three categories the brief asked for strictly apart: **FACT** (what the researched system actually does, with the report section holding the citation), **INFERENCE** (what that teaches us), **RECOMMENDATION** (what we build, with a pointer to the ADR). If a competitor claim could not be substantiated, it is listed as such and not used.*

---

## 1. Trading terminals (our direct competitors)

| System | FACT | INFERENCE | RECOMMENDATION |
|---|---|---|---|
| **Axiom** | Its own Rust Engineer job post (Austin, ~2026-09-01) names Postgres, Redis, Kafka and ClickHouse; Solana and EVM real-time indexing "where ten milliseconds is a product difference"; 100 k+ lines of Rust; Geyser/gRPC ingest; WebSocket fanout (E §1.1). First-hand network observation: regional `cluster-gcp-*` ws origins behind Cloudflare, a non-CDN transaction host on AWS ap-southeast-1, per-chain fleets by DNS name including Robinhood, BNB, ETH and Base (E §1.1). | Our component *classes* match the category leader; the gap is operating model (per-chain fleets, regional ws, a separate write path), not technology choice. Their public latency bar is 10 ms per hop. | Keep Rust + Redis + ClickHouse; adopt a Kafka-protocol log (ADR-004); separate the write hostname from regional read/ws hostnames (ADR-007). Do **not** copy per-chain fleets (ADR-006). Measure per-hop latency against a stated budget (`observability.md`). |
| **GMGN** | README claims "multi-region deployment, millisecond response — order submission under 0.3 seconds end-to-end"; chain list includes sol/bsc/base/eth/robinhood; `openapi.gmgn.ai` shows Envoy behind Cloudflare (E §1.2). | Envoy suggests Kubernetes; no data-store disclosure. | Nothing architecture-specific to adopt beyond confirming Robinhood is a contested chain. |
| **Trojan** | Job posts: TypeScript (Bun), Postgres and/or ClickHouse; an EVM backend role (E §1.3). | ClickHouse is common in this category. | — |
| **DEX Screener, Birdeye, Mobula, Photon, BullX, Padre** | Custom indexers; no storage/streaming/reorg disclosures found (E §1.4–1.8). | Little to learn from public material. | Not used as evidence. |
| **Codex** (data API) | Commitment is a per-subscription parameter: `Preprocessed` (Solana only), `Processed`, `Confirmed`; "on Base, `Processed` streams unconfirmed Flashblocks"; reorg-aware candles recompute; stable `eventId` for idempotent delivery (E §1.6). | Commitment as a first-class tier lets one pipeline serve trading UIs (earliest signal) and storage (confirmed). | `ChainEvent.commitment` + `FinalityGate` views (ADR-009); stable `event_id` (ADR-014); candles recompute on correction. |
| **Moralis** | Streams send two payloads per event: unconfirmed then confirmed, possibly out of order; only confirmed is billed (E §1.7). | Double delivery with upsert on stable id is simple and robust. | Consumers upsert/dedupe by `event_id`; provisional → confirmed is a state transition, not a second fact. |

**Unsubstantiated and not used:** internal architectures of Codex, Birdeye, DEX Screener, Mobula, Chainbase, Token Terminal (E §5).

## 2. Blockchain data infrastructure with published architecture

| System | FACT | INFERENCE | RECOMMENDATION |
|---|---|---|---|
| **StreamingFast Firehose / Substreams** | Merged-block files (dbin, 100 blocks) in object storage (S3/GCS/Azure/Ceph); `ForkStep {NEW, UNDO, FINAL}`; opaque cursors; `final_blocks_only`; clients must persist cursors (E §2.1). | Durable log = object storage; live tail in memory; reorgs are stream steps. | Raw spool in Blob with height bundles (ADR-013); `HeightMarker{Undo,Final}` (ADR-009); cursor-based checkpoints (ADR-014). |
| **Coinbase ChainStorage / ChainNode** | Raw blocks as blob objects + KV metadata (S3 + DynamoDB); reorgs as a strictly ordered +/- event log with monotonic sequence, canonical = highest sequence per height; ingestion separated from parsing; 1,000–1,500 blocks/s. Later **carved Solana out** of the 60-chain generic design ("lowest common denominator"; Geyser + parallel RPC into a dedicated Kafka cluster; 12× throughput) (E §2.2). | Keep raw data so parsers can be re-run; a single generic abstraction for all VMs fails at Solana's rate. | Separate raw spool from decode (ADR-013); Solana keeps a dedicated adapter under the shared contract (ADR-006). |
| **Goldsky** | 2023: Redpanda + Flink + ClickHouse `ReplacingMergeTree`. 2026 (CTO post): Turbo on DataFusion reads history from a ClickHouse data lake, then switches to WarpStream at the tip; backfill 50 k → 600 k rows/s by moving from per-message Avro to Arrow batches; at-least-once with two-phase checkpointing; reorgs as DELETE markers (E §2.5). | Brokers are for the tip; backfill belongs to columnar storage; Goldsky left self-run Redpanda for an object-store Kafka. | Backfill from raw spool / ClickHouse in batches, never through the broker (ADR-003, ADR-004); at-least-once + idempotent sinks. |
| **Allium** | Reorg detection by parent-hash mismatch and walkback; "Default" (post-confirmation) vs "Latest" tiers; four consumer rules (store hash, write idempotently, recompute derived state, set depth by exposure); published confirmation table (Ethereum 12, Base 15, Arbitrum 300, BSC 15, Polygon 50, Solana 1 slot at `confirmed`) (E §2.4). | Depth is per chain and per exposure. | Registry finality depths seeded from this table, then measured (ADR-009). |
| **Dune** | Parquet + Delta Lake + Trino; raw data minutes after finality; curated hourly (E §2.3). Iceberg-internally claim **not substantiated**. | A lake fits hourly analytics, not a trading terminal's live path. | No lake now (target §8). |
| **Bitquery** | Kafka proto streams, 4-hour retention, duplicates possible, no ordering guarantee; ClickHouse over 40 chains (E §2.6). | Commercial feeds push dedupe to consumers. | Consumers never assume exactly-once. |
| **Nansen; CryptoHouse** | Nansen: > 100 TB, BigQuery → ClickHouse Cloud. CryptoHouse: Solana `transactions` 581.6 B rows / 166 TiB compressed; `ReplacingMergeTree` for at-least-once; MVs turn 1.8 s scans into 7 ms (E §2.7–2.8). | Full raw Solana history is two orders of magnitude beyond what a terminal needs; MVs are the read-cost lever. | Store decoded facts + rollups, not raw ledger, in ClickHouse (ADR-005). |
| **Helius** | LaserStream: ~24 h replay, ~20 min fork-true in memory, finalized-only beyond; no rollback notifications; 9 regional endpoints; connects to multiple nodes and dedupes. Archive: memory (minutes) → Postgres (~2 weeks) → ClickHouse, then **replaced ClickHouse with RocksDB for point lookups** (~60 disk I/Os per signature lookup; p95 350 → 30 ms; storage 330 → 190 TB) (E §2.9). | Provider replay is a latency tool, not recovery. ClickHouse is wrong for random-key lookups, right for scans and aggregates. | Own raw spool (ADR-013); point lookups off ClickHouse (ADR-005 §9, ADR-008). |
| **Triton (Old Faithful, Fumarole)** | Old Faithful: CAR archives on disk/Ceph/S3/HTTP with signature and slot indexes, ~500 GB per epoch. Fumarole: 4-day retention, server-side cursor per subscriber, at-least-once, multi-node timeline, independent regional clusters whose cursors do not replicate; $0.08/GB (E §2.10). | A provider-side durable cursor product now exists for Solana; regional cursors are not portable. | Chain-native cursors (ADR-014); Fumarole is a revisit trigger for ADR-013. |
| **reth ExEx, cryo, Alchemy, QuickNode, Base, Arbitrum feed** | ExEx notifications `ChainCommitted/Reorged/Reverted`; Alchemy re-emits reorged logs with `removed:true`; QuickNode detects parent-hash mismatch; Base: Flashblocks ~200 ms (<0.001 % reorg), L2 block ~2 s, L1 final ~20 min; Arbitrum feed carries `sequenceNumber` and soft finality (E §2.12). | EVM finality is a stack of tiers; `removed:true` is a free signal we currently ignore. | Honour `removed`; parent-hash tracker; sequencer/Flashblock feeds as provisional tier (ADR-009, `ingestion-architecture.md`). |
| **Robinhood Chain** | Arbitrum Orbit L2, DA on Ethereum, BoLD with whitelisted validators, 6d 8h challenge, "not even Stage 0", mainnet 2026-07-01; chain id 4663; public sequencer feed `wss://feed.mainnet.chain.robinhood.com`. Measured: 101.5 ms blocks, ~145 tx/s, 4.63 logs/tx, ~750 logs/s, feed ~120 KB/s JSON (E §2.13). "Runs Reth" **not substantiated**. | It produces blocks faster than Solana produces slots; per-block RPC round-trips will not scale; soft finality depends on one sequencer. | Sequencer feed as hot path + receipts walk as truth; depth + L1 posting as tiers; no per-block RPC on the live path (ADR-006, ADR-009). |

## 3. Infrastructure building blocks

| Topic | FACT | INFERENCE | RECOMMENDATION |
|---|---|---|---|
| **ClickHouse scaling** | Vertical first, then replicas (≥ 3, or 2 with durable disks), shard last — resharding is expensive; parallel replicas experimental and disabled with `FINAL`; zero-copy replication "not recommended for production"; Keeper needs ≤ ~20 ms RTT (Altinity); multi-region only within "two-digit" ms (F §1.1–1.2, §1.8). | Our write path (~275 KB/s) is nowhere near the case for sharding; replicas are for HA and read/write split; regions need independent clusters. | ADR-005. |
| **ClickHouse correctness** | Insert dedup window = 10,000 blocks / 3,600 s (replicated), 0 for non-replicated MergeTree; lightweight UPDATE Beta, skips projections, small updates only; VersionedCollapsingMergeTree accepts any order with parallel writers; `do_not_merge_across_partitions_select_final` speeds `FINAL` (F §1.3–1.5). | Replay safety cannot rely on dedup tokens; reorg retraction via mutations is wrong for frequent small corrections. | Deterministic versions from `event_id`; confirmed-only sink; VersionedCollapsing for deep corrections (ADR-005, ADR-009). |
| **ClickHouse ops** | Workload scheduling (CPU, IO, concurrency) exists in OSS; chproxy is MIT, HTTP-only, not official; ClickHouse Inc. ships an official Apache-2.0 operator; native `BACKUP` to Azure Blob; Blob Hot LRS $0.018–0.0196/GB-month in GWC (F §1.8–1.9). | Isolation and backups are achievable without new vendors. | chproxy + per-workload users + backups to a separate account (ADR-005, ADR-010). |
| **NATS JetStream** | Jepsen 2.12.1 (2025-12-08): default fsync every 2 min with immediate ack; lost 131,418 of 930,005 acked writes on coordinated crash; persistent split-brain (#7567); Synadia keeps default, recommends `sync_interval: always`; async-nats buffers bounded by count only (F §2.3). | Not a system-of-record log without fsync-always and our own benchmark. | Rejected as the canonical log (ADR-004). |
| **Redpanda** | 26.2: tiered storage, remote read replicas, Shadowing (DR), Iceberg, RBAC are Enterprise; Community is BSL; NVMe preferred (F §2.2). | Community fits as a self-hosted fallback without tiering or DR. | ADR-004 fallback. |
| **Kafka** | 4.x KRaft-only; tiered storage has no built-in RemoteStorageManager and no compacted topics; share groups GA in 4.2; diskless topics (KIP-1150) accepted, not shipped (F §2.1). | Self-run Kafka is heavier than we need. | Use the protocol, not the self-run cluster (ADR-004). |
| **Azure Event Hubs** | Premium ~$1.336/PU-hour (~$975/month), ~5–10 MB/s per PU, 90-day retention, 1 TB/PU included, Kafka protocol, geo-replication (sync/async) on Premium and Dedicated with consumer offsets; Kafka transactions preview; gzip only (F §2.4). | Managed, AZ-redundant, geo-replicable log at our volume for less than the cost of running one. Latency undocumented. | Default broker behind a bake-off gate (ADR-004). |
| **WarpStream** | Azure Premium Blob p50/p99 < 100 ms with lightning topics; BYOC pricing per GiB written/stored; Confluent-owned (F §2.5). | Cheapest option at ~20 MB/s; vendor dependency. | Revisit trigger at > 4 PUs (ADR-004). |
| **Redis** | Pub/sub at-most-once; `client-output-buffer-limit pubsub 32mb 8mb 60`; AOF `everysec` may lose ~1 s; replication async, `WAIT` not CP; Sentinel needs a majority; Redis 8 adds AGPLv3; Valkey 9 BSD (F §3). | Redis is right for disposable fan-out, caches, rate limits and short-lived coordination; wrong for logs and sole copies. | Split by durability class (ADR-002). |
| **Stream correctness** | Exactly-once across heterogeneous sinks is not practical; store offsets with output; transactional outbox requires idempotent consumers; Flink credit-based backpressure; Firehose cursors survive forks (F §4). | Effectively-once = at-least-once + idempotent sinks + checkpoint-with-data. | ADR-014; `reliability-and-failure-model.md`. |
| **Multi-region** | AWS static stability and cell guidance; xDS keeps last-known-good config; Cloudflare 2023 data plane survived control-plane loss; Cloudflare geo steering on all plans; Azure Front Door ws: 2 h max, 3,000 concurrent connections/profile; Supabase read replicas: REST `GET` only, auth on primary (F §5.1–5.4). | Control plane must not be on the request path; ws edge stays Cloudflare; Postgres-backed auth needs a regional session cache. | ADR-007, ADR-016. |
| **Azure network pricing** | Inter-AZ transfer free (2024; legacy retail meters still list $0.01 — confirm on invoice); inter-region $0.02/GB within Europe or North America, $0.05/GB Europe → other continents, $0.08/GB from Asia; GWC → East US 94 ms, → Central India 139 ms, → Southeast Asia 166 ms (F §5.5–5.6). | Shipping derived frames is cheap; shipping firehoses is not. | Only `rt.{chain}` crosses regions (ADR-007). |
| **Pipeline observability** | Google SRE: end-to-end freshness and correctness SLOs; Burrow lag-evaluation state machine; OTel messaging spans with links (Development status) (F §6). | Offset lag alone lies; measure time lag and chain-head vs pipeline freshness separately. | `observability.md`. |

## 4. Patterns that recur across serious platforms (and whether we adopt them)

| # | Pattern (E §3) | Adopt? | Where |
|---|---|---|---|
| 1 | Raw data in object storage; broker carries only the tip | **Yes** | ADR-013, ADR-004 |
| 2 | Reorgs as append-only correction stream with cursor/sequence | **Yes** | ADR-009, ADR-014 |
| 3 | Commitment exposed as a tier | **Yes** | target §4, ADR-009 |
| 4 | At-least-once + idempotent sinks | **Yes** | ADR-014 |
| 5 | Multiple upstream nodes, dedupe, race | **Yes** (≥ 2 providers per chain; race where cost allows) | `ingestion-architecture.md` |
| 6 | Hot/warm/cold serving tiers with engine chosen by access pattern | **Yes** (read model / ClickHouse / Postgres-KV for point lookups) | ADR-005, ADR-008 |
| 7 | Solana gets a dedicated lane | **Yes**, under a shared contract | ADR-006 |
| 8 | Per-chain fleets (terminals) vs chain-agnostic pipelines (vendors) | **Vendor model** | ADR-006 |
| 9 | Region-local stateful clusters + client failover; no cross-region consensus | **Yes** | ADR-007 |

## 5. Prior research corrected in rev 2

- Axiom **does** disclose its stack (job post), contrary to the 2026-09-12 report.
- Goldsky's "Redpanda + Flink" is the 2023 state; 2026 is ClickHouse lake + WarpStream.
- NATS JetStream is not "strongly durable within a cluster" by default (Jepsen).
- Event Hubs geo-replication is available on Premium, not preview/Dedicated-only.
- Inter-region pricing is $0.05–0.08/GB across continents, not $0.02; inter-AZ is free.
- `insert_deduplication_token` does not make old replays idempotent.
- Blob Hot LRS in GWC is ~$0.018–0.0196/GB-month, not ~$0.045.
- Robinhood Chain DA/finality are documented (L2BEAT, Robinhood docs); block time measured at 101.5 ms.
- Solana slot time is in flight (~316 ms measured, target 200 ms) and Alpenglow is scheduled for 2026-09-28; Jito ShredStream shut down 2026-09-05.

Full citations: `competitors-and-indexers.md` §6 and `infra-building-blocks.md` bibliography.
