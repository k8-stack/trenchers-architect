# External research — synthesis

*Three primary-source research reports were produced for this package on 2026-09-12. This file is the synthesis: what the researched systems do (**FACT**), what we learn (**INFERENCE**), what we adopt (**RECOMMENDATION**). Every FACT below is cited in the underlying report; nothing here is asserted about a competitor beyond what its own material or first-hand observation supports.*

| Report | Scope |
|---|---|
| [`competitors-and-data-infra.md`](competitors-and-data-infra.md) | Axiom, GMGN, BullX, Padre, Nova, Trojan, Photon, Bloom, Maestro; Helius LaserStream, Yellowstone, Shyft, Firehose/Substreams, Goldsky, SQD, Envio, Dune, Nansen, Allium, Bitquery, QuickNode Streams, Alchemy, Ponder |
| [`clickhouse-distributed-patterns.md`](clickhouse-distributed-patterns.md) | ClickHouse sharding/replication, multi-region, tiering/object storage, write patterns, schema, multi-tenancy, routing, backups, Keeper, blockchain case studies (CryptoHouse, Goldsky, Coinhall) |
| [`streaming-redis-multiregion-ingestion.md`](streaming-redis-multiregion-ingestion.md) | Kafka, Redpanda, NATS JetStream, Redis Streams, Event Hubs, Pulsar, WarpStream/AutoMQ; Redis at scale; multi-region patterns (AWS, Google SRE, Cloudflare post-mortem, Slack cells, Figma, Netflix); blockchain ingestion semantics (Firehose, Solana commitments, EVM finality, Robinhood Chain docs, Alchemy); capacity numbers; Azure prices from the retail API |

Also: [`prior-work.md`](prior-work.md) (the three earlier architecture docs and the verified facts carried forward) and the four code traces (`code-trace-*.md`, `code-audit-clickhouse-schema.md`, `code-inventory-redis.md`).

---

## 1. Competitor terminals

**FACT**
- No trading terminal publishes anything about its data stores; zero evidence for ClickHouse/Postgres/Redis/Kafka at Axiom, GMGN, BullX, Photon, Padre, Nova. Trojan's job posts are the only stack disclosure in the category (TypeScript/Bun, Postgres + ClickHouse + Redis + Opensearch, Kafka/Redpanda, AWS EKS, self-run Solana RPC/indexing nodes; no Rust).
- Axiom: nine `cluster-gcp-*` WebSocket regions (user-selectable), uWebSockets serving tier, Next.js on Vercel behind Cloudflare, per-chain service fleets replicated by name (`*-base`, `*-bnb`, `*-eth`, `*-robinhood`), a **write path on a separate apex on bare EC2 in Singapore with no CDN**, and a browser client that health-pings five relays (Jito, Nozomi, 0slot, Astralane, Helius Sender) and routes by measured latency; Turnkey for keys; durable nonce accounts.
- GMGN: one anycast Cloudflare hostname, Envoy upstream, "multi-region deployment… order submission under 0.3 seconds end-to-end" as the only infra claim; a public Ed25519-signed API with leaky-bucket weights; supports `sol/bsc/base/eth/robinhood/arc/stable`.
- BullX: six named edges (Tokyo, Frankfurt, Amsterdam, London, US-W, US-E) gated behind a fee tier; API Gateway + CloudFront backend. Padre: on-chain arbitration of fan-out submission (a program finalizes the fastest, discards the rest). Bloom: EU1/US1 routing, seven chains incl. Robinhood and Arc. Maestro: twelve chains. Photon: effectively Solana-only now.
- Robinhood Chain and Arc appear in GMGN, Bloom, Maestro and Axiom's CT records — a convergent, very recent chain addition.
- Nobody publishes a latency number; the relay vendors do (Nozomi "same-slot at median", Jito "50 ms ticks").

**INFERENCE**
- Multi-chain at the incumbents is fan-out-by-copy (Axiom's DNS shows it), not a chain-agnostic pipeline; it works for them at their team size and is exactly the trajectory our EVM lane is on.
- Region selection is a product decision: Axiom exposes it, GMGN hides it. Both split the CDN-fronted read path from a bare-metal write path near the leader.
- The category's competitive surface is chain count, region count and relay set — all three are deployment patterns, which is what this package makes cheap.

**RECOMMENDATION**
- Adopt the read/write split at the DNS level when execution latency becomes a product feature (out of scope here; noted in `multi-region-architecture.md`).
- Do not copy per-chain fleets; make chain an instance of a platform (ADR-006).
- Start with geo steering (GMGN's model); user-selectable regions only if measured insufficient (ADR-007).

## 2. Data-infrastructure comparables

**FACT**
- Helius LaserStream: replay ≤ 24 h, **fork-true only for the last ~20 min**, finalized-only beyond; "Geyser does not send explicit rollback notifications for forked-away updates"; nine regions; zstd opt-in (70–80 % reduction); Shyft's lookback is 150 slots.
- Firehose/Substreams: opaque cursors that survive forks; `STEP_NEW/UNDO/FINAL`; `BlockUndoSignal{last_valid_block, last_valid_cursor}` watermark; ForkDB; merged blocks in object storage; "atomically delete reversible data AND persist last_valid_cursor together".
- Goldsky Turbo: parent-hash walkback at ingest → `_gs_op` CDC changelog to sinks; at-least-once; ClickHouse sinks as `ReplacingMergeTree(insert_time, is_deleted)`; Redpanda + Flink internally at up to 500 k events/s.
- Allium: two stream tiers (Default post-confirmation-depth; Latest may include reorged data); **Solana ingested at `confirmed`, 1 slot**; rules: store the block hash, make writes idempotent, recompute derived state rather than incrementing it, set confirmation by exposure.
- Alchemy: `removed:true` on logs is tri-state (absent ≠ false); `newHeads` re-emits duplicate heights with no undo flag.
- CryptoHouse: Solana transactions 79 TiB compressed; live 6 k rows/s; backfill 500 k rows/s. Coinhall: 23 chains, 10 bn rows, 4 years, 325 GB, 4 vCPU/16 GB, 20 ms candles. Nansen: ClickHouse > 100 TB, from BigQuery. Dune: Trino over Parquet + Delta, deliberate ingest delay on reorg-prone chains, Solana curated tables every 6 h.
- Solana fork semantics are undocumented at Goldsky, SQD, Dune, QuickNode, Bitquery; only Allium states a Solana policy.

**INFERENCE**
- The mature designs agree on the shape: a sequenced, fork-aware fact stream with consumer-owned cursors, corrections as first-class records, and side effects made idempotent rather than rolled back. They differ on mechanism (undo steps vs changelog vs re-streamed blocks vs confirmed/latest tiers).
- On Solana, whoever consumes a processed-level stream owns fork reconciliation; the 20-minute fork-true boundary is the edge that bites a resume-from-slot design.
- Trade facts compress so hard that the platform's storage is dominated by whatever raw data it chooses to keep — keep facts, not frames.

**RECOMMENDATION**
- Per-height markers + `SlotGate` for SVM; parent-hash `UndoRange` for EVM; confirmed view for storage (ADR-003, ADR-009).
- Treat the 20-minute boundary explicitly: beyond it, emit `FINAL` from finalized replay (`ingestion-architecture.md` §2.1).
- Store the block hash on every EVM event; never key on block number alone; `removed` handled as tri-state.
- No raw-frame lake (ADR-010); Parquet cold of facts.
- Enable LaserStream compression (Stage 0).

## 3. ClickHouse

**FACT** (vendor docs, Altinity)
- "Use the largest server available to prevent having to re-shard"; scale vertically, then replicate; ≥ 3 replicas per shard recommended.
- Keeper must live in one low-latency region (two-digit ms); cross-region = independent clusters fed by a bus, or active/passive DR with a Keeper observer.
- Batch 10k–100k rows, ~1 insert/s/table; never Buffer tables; Kafka engine is at-least-once with consumers that cannot scale independently; `insert_deduplication_token` for idempotent batches; MVs are insert triggers that never see updates/deletes/backfills; avoid mutations and `OPTIMIZE FINAL`.
- Partition by month, < 1,000 partitions; `LowCardinality` pays under ~10 k values; `ORDER BY` low-cardinality first.
- Tiering: TTL TO VOLUME/DISK (OSS only), cache disk, zero-copy replication experimental and not recommended, no bucket lifecycle policies; object storage cost is per operation; Parquet + `DROP PARTITION` evicts parts from Keeper.
- Multi-tenancy: shared table + tenant key for moderate volumes; separate databases scale to tens of tenants; compute-compute separation is Cloud-only (OSS equivalent = replicas + router); workload scheduling and quotas exist in OSS; chproxy provides per-user limits, `KILL`, caching, replica selection.
- Three dedicated Keeper nodes, 4 GB RAM, fast disk; Keeper slowness is a symptom of too many parts/tiny inserts.

**INFERENCE** — chain is a natural placement key; chain groups, not chain-per-cluster; replicate before sharding; the write path is never the first bottleneck here; the read path and Keeper hygiene are.

**RECOMMENDATION** — ADR-005 in full: cluster per home region, DB per family, `chain` first in keys and never in partitions, replica + Keeper + chproxy, chain placement, monthly partitions, sink with dedup tokens, Parquet cold.

## 4. Streaming brokers and Redis

**FACT**
- Kafka: KRaft-only since 4.0; production floor 3 controllers + 3 brokers; tiered storage GA in 3.9 with **no built-in plugin** (Azure Blob via Aiven/LinkedIn third-party); EOS is end-to-end only with transaction-aware sinks.
- Redpanda: single binary, Raft per partition; **tiered storage, remote read replicas, shadowing are Enterprise**; Community is BSL; k8s needs dedicated NVMe-class nodes, requests=limits, 2.22 GiB/core.
- NATS JetStream: Raft R1/R3/R5; mirrors/sources/leaf nodes/gateways for cross-region (eventual across clusters); byte-bounded pull consumers; official `async-nats`; Helm is the supported k8s path; **no object-storage tiering**; 1 MiB default payload.
- Redis Streams: PEL/XAUTOCLAIM; AOF everysec ≤ 1 s loss; async replication loses acked writes; single-key-per-shard; no tiering.
- Event Hubs: Standard 7-day cap, per-event billing (~$1,451/mo per chain at 20 k ev/s), 40-TU cap; Premium PU ~$975/mo; geo-DR replicates metadata only.
- Redis pub/sub is at-most-once; `client-output-buffer-limit pubsub 32mb 8mb 60`; classic-cluster PUBLISH broadcasts to all nodes; sharded pub/sub in 7.0; single-threaded command execution; no official statement "don't use Redis as a system of record" — the case is built from the durability facts.
- Azure: inter-region $0.02/GB; **global VNet peering $0.07/GB**; inter-AZ $0.01/GB each way; D4ps_v6 ~$123/mo; P20 = 2,300 IOPS / 150 MB/s (the real broker ceiling); Blob 40 k req/s per account.

**INFERENCE** — at 2–100 MB/s per chain every option is far from its ceiling; the decision is ops surface, licence, Rust client boundedness and cross-region primitives. Redis is fast, not durable; making it faster does not make it a log.

**RECOMMENDATION** — ADR-004 (JetStream behind a trait), ADR-002 (Redis as a leaf), never carry cross-region traffic over global VNet peering.

## 5. Multi-region patterns

**FACT** — AWS: control plane vs data plane, static stability, ~50 % overcapacity for zone loss, cell-based architecture with the thinnest router; Cloudflare 2023: nominal active/active anchored by one facility, the network kept serving because the data plane did not depend on the control plane; Slack: AZs as cells with per-AZ drain in seconds; Figma: a small fixed set of sharding keys; Netflix: region evacuation < 10 min, cost-neutral hot standby; Cloudflare LB geo/proximity steering vs Traffic Manager (DNS-only); EU Data Boundary / GDPR: on-chain public facts likely not personal data, user accounts joined to wallet activity likely are.

**INFERENCE** — the ownership key here is the chain; a region is a consumer; the control plane must not be a runtime dependency; the sharding keys are `chain`, `token`, `user`.

**RECOMMENDATION** — ADR-007; the edge kit; the placement map as the steering config; residency review before user-data replicas at edges.

## 6. Capacity references

**FACT** — Solana ~1.3–3.8 k non-vote TPS, 317 ms blocks, 12.8 s finality; Base 2 s blocks (200 ms flashblocks), ~90 TPS current / 2.5 k max; BNB 450 ms / 650 ms finality; Arbitrum 250 ms; Robinhood Chain: chain id 4663, ETH gas, FCFS sequencer, official sequencer feed `wss://feed.mainnet.chain.robinhood.com`, **block time/finality/DA undocumented**; HyperEVM numbers unavailable; ClickHouse single node ~4 M rows/s; Kafka 3 brokers 605 MB/s; Redis SET ~180 k/s unpipelined; no public DEX-events/s figure for any chain.

**RECOMMENDATION** — the capacity model uses our own measured per-chain rates for classes A and C and an explicit ASSUMPTION for class B; measure, never cite, DEX events/s.
