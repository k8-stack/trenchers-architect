# ADR-004: The broker behind the canonical log

**Status:** Accepted, rev 2 (2026-09-14), amended after independent review (tier by bake-off, partition plan, quotas, bot lane). **Reverses rev 1 (NATS JetStream).**

## Context
**Workload** (`scaling-and-capacity-model.md`):
- canonical events of ~0.2–0.5 MB/s today, ~1.5 MB/s at 25 chains, ~15 MB/s at 25 chains × 10×;
- ordered per token key within a chain;
- 7-day replay by cursor;
- consumers: one sink group, one state group, bot shards, edge relays and testing environments per chain;
- Rust services on arm64 AKS in Germany West Central, team under 10.

**Research** (F §2):
- **NATS JetStream 2.12.1 (Jepsen, 2025-12):**
  - fsyncs every 2 min but acks immediately, and lost 131,418 of 930,005 acknowledged writes on coordinated crash;
  - persistent split-brain issue #7567 unresolved at publication;
  - Synadia keeps the default and recommends `sync_interval: always`;
  - async-nats subscriber buffers are bounded by message count only.
- **Redpanda 26.2:** tiered storage, remote read replicas and Shadowing (cross-region DR) require the Enterprise licence; Community is BSL; NVMe preferred.
- **Kafka 4.x:** Apache-2.0 and KRaft-only, with a production floor of 6 stateful pods. Tiered storage has no built-in Azure plugin. Diskless topics are accepted but not shipped.
- **Azure Event Hubs:**
  - Premium: ~$975/month per PU (~5–10 MB/s ingress), 90-day retention with 1 TB included, Kafka protocol, geo-replication (sync or async) with consumer offsets, AZ redundancy.
  - Standard: cheap but 7-day retention, 32 partitions, no geo-replication.
  - Kafka transactions are preview.
- **WarpStream:** documents <100 ms p99 on Azure Premium Blob; commercial.

The category leader states "Push Postgres, Redis, Kafka, and ClickHouse hard" (E §1.1).

## Decision
1. **The contract is the Kafka protocol** behind the `EventLog` trait in `st-events`. Topics are `evt.{chain}.v1`, `ctl.{chain}.v1`, `rt.{chain}.v1` and one `dlq.{chain}.v1` (consumer name in a header). Keys are the token or market, salted to `token#k` for hot tokens flipped by the registry (per-token sequence restores order); ctl is keyed by height. **Partitions:** `evt` A = 8, B = 4, C = 2; `rt` 1–2; `ctl` 1; `dlq` 1. Partitions exist for per-token ordering and future parallelism; completeness across them is ADR-014's height markers. Idempotent producers use `acks=all`. Consumers commit **chain cursors** in their own store; broker offsets are a hint (ADR-014).
2. **The deployment is Azure Event Hubs in the home region, tier chosen by the bake-off.**
   - **Standard** (≈ $120–250/month at S1–S2; 1 MB/s per TU, 7-day retention, 32 partitions per hub, **10 event hubs per namespace**) is the default candidate while the chain count fits the hub quota. At 4 topics per chain that is 2 chains per namespace, so beyond that, multiple namespaces or Premium.
   - **Premium** (~$975/PU-month; 100 hubs and 200 partitions per PU; geo-replication) becomes required when hub or partition quotas, retention > 7 d, or a standby home with geo-replication demand it.
   - Quotas are modelled per scenario in `scaling-and-capacity-model.md` (T6).
3. **Bake-off gate before production use (migration Stage 2):**
   - run on **both** Standard and Premium;
   - (bot lane removed from the gate: bots use the hot lane per ADR-017);
   - produce p99 ≤ 50 ms and end-to-end consume lag p99 ≤ 250 ms at 5× today's peak canonical rate (≈ 6.6 MB/s DERIVED from ~1.32 MB/s peak), measured in Germany West Central on **2 PUs** (1 PU is rated ~5–10 MB/s, so 1 PU is the steady-state sizing and 2 PUs the burst test);
   - zero loss under producer and broker failover drills;
   - cost within 1.5× of the table in `scaling-and-capacity-model.md`.
   - **If the gate fails:** self-hosted Redpanda Community, 3 brokers, RF3 across AZs (inter-AZ traffic is free, F §5.6), same trait, same topics.
4. The ingest process keeps a **local producer spool** (bounded disk) so broker unavailability never blocks the provider socket and never loses events; the raw spool is the second line.
5. **Latency-critical paths do not use the broker at all (amended 2026-09-15, ADR-017).** The earlier argument that a broker hop is noise next to a 1.57 s ingest lag was wrong: that lag is mostly a whole-second-timestamp artifact, and our server hops total under 5 ms (`latency-architecture.md`). Display, bots and own-trade status use the hot lane. If a pre-execution (shred/preprocessed) signal lane is built, it runs adapter → in-region `redis-rt` → bots, and the log remains the authoritative stream.

## Alternatives considered
- **NATS JetStream R3** (rev 1). Rejected as the system-of-record log: default durability loses acknowledged writes, fsync-always throughput is unbenchmarked, and split-brain is open. Its mirrors and leaf nodes remain attractive for edge fan-out, but `rt.{chain}` over the Kafka protocol is sufficient at our volumes.
- **Redpanda Community.** Fallback. The lowest self-hosted ops cost, but DR and tiering need Enterprise.
- **Kafka on Strimzi.** More pods and no Azure tiering plugin for our retention needs.
- **WarpStream.** Viable and cheap at 20 MB/s but commercial, plus a vendor dependency; revisit at high scale.
- **Redis Streams.** RAM-bound and lossy on failover.

## Why
- A managed, AZ-redundant, geo-replicable Kafka-protocol log removes the one stateful cluster we would otherwise have to learn to operate.
- The protocol keeps every alternative a configuration change.
- At our volumes the price is below the cost of the engineering time to run a broker well.

## Consequences
- `rdkafka` (librdkafka C dependency) enters arm64 builds.
- Kafka-endpoint limits recorded: 1,000 consumer groups per namespace (bounds testing tenants × chains × consumers), Standard partition counts fixed at creation, transactions preview, gzip-only broker compression.
- Event Hubs specifics: SAS/Entra auth on the Kafka endpoint, partition count fixed per hub on Standard, gzip-only compression. Payloads are compressed in-message with zstd if needed.
- Testing tenants read prod's canonical log through dedicated consumer groups with read-only credentials (retiring the plaintext tee).

## Revisit when
- Sustained > 4 PUs (~$3.9 k/month), whether from throughput **or object quotas**, where WarpStream or Redpanda economics win.
- The latency gate fails.
- An exactly-once Kafka-to-Kafka processing need appears (Event Hubs transactions are preview).
- Kafka diskless topics ship and Strimzi supports them on Azure Blob.
