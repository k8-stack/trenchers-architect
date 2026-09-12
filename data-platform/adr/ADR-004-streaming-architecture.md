# ADR-004: Streaming architecture (the broker behind the log)

**Status:** Accepted 2026-09-12 — **reverses the prior plan's Redpanda choice**

## Context
Workload: Rust, arm64 AKS, ≤ 10 people; per chain 0.2–0.6 MB/s today, 6–15 MB/s at 25 chains × 10×; ~300 B events; per-token order; ≤ 7 d replay; consumers = one sink + one builder + bot shards per chain; cross-region need = derived-frame mirrors to edges. Research (`research/streaming-redis-multiregion-ingestion.md` §A): Kafka production floor is 6 stateful pods (3 controllers + 3 brokers) plus a third-party tiering plugin on Azure; **Redpanda tiered storage, remote read replicas and cross-region shadowing are Enterprise-licensed**, Community is BSL, and its k8s requirements are dedicated NVMe nodes, requests=limits, 2.22 GiB/core (~$735–1,821/mo); NATS JetStream is a single binary with Helm, Raft R3, byte-bounded pull consumers, an official pure-Rust client, and native leaf nodes/mirrors/gateways for cross-region — but no object-storage tiering and manual partitioning; Redis Streams and Event Hubs Standard are structurally unfit; object-storage Kafka has 400–600 ms p99 produce.

## Decision
**NATS JetStream, R3, behind the `EventLog` trait in `st-events`.** One stream per chain (`evt.{chain}.v1`; global order within the stream satisfies per-key order), `ctl.{chain}.v1`, `evt.{chain}.backfill.v1`; 7-day disk retention sized per chain; pull consumers with `max_bytes`; mirrors/leaf nodes carry `rt.{chain}.*` to edges and `evt.*` mirrors to testing clusters. Three small pods co-located on existing nodes with anti-affinity and PVCs.

The `EventLog` trait (`produce`, `subscribe(topic, group, start)`, `commit`) is the architectural decision; the broker is a capacity/ops decision. A Kafka-protocol broker (Redpanda or Event Hubs Premium) is the documented swap.

## Alternatives considered
- **Redpanda Community 3×RF3** (prior plan): automatic consumer-group partition assignment and `rdkafka` maturity are real advantages, but not needed while consumers are one-per-chain; the tiering the design would want is Enterprise; dedicated NVMe nodes and a C dependency in arm64 builds; no native cross-region without Enterprise.
- **Kafka/Strimzi**: heaviest ops; third-party Azure tiering; rejected.
- **Redis Streams**: RAM-bound, lossy failover; rejected.
- **Azure Event Hubs**: Standard unfit (40-TU cap, 7 d, per-event billing); Premium ~$975/PU is the zero-ops fallback if the team refuses to run brokers.
- **WarpStream/AutoMQ**: produce p99 too high for the bot path; rejected as the only bus.

## Why
Lowest operational surface for this team; pure-Rust bounded client (the OOM class); native multi-region primitives that the edge kit needs; cost. The one weakness (manual partition parallelism) matters only when a single consumer cannot keep up with a chain, which is the same trigger that shards the state builder.

## Consequences
Run JetStream in the testing cluster first; sizing is disk (7 d × bytes/s per chain); a swap to Kafka protocol is a trait implementation + topic/partition creation, not a consumer rewrite.

## Revisit when
A consumer group needs partition-parallel instances (a Solana-class chain at ~10×); licence-free tiering beyond 7 d is required; `async-nats` regresses; or the team chooses a managed Kafka-protocol service.
