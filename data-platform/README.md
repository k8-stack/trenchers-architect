# Data platform architecture package (rev 2)

*2026-09-14, amended the same day after an independent adversarial review. Supersedes rev 1 (2026-09-12, git `64682fc`). An end-to-end redesign for the blockchain data infrastructure: from production Solana plus the `ft-1` Robinhood testing lane to a multi-chain, multi-region platform. The platform scales by adding chains, workers, storage, query capacity and regions, without Redis, one ClickHouse, one API server or one geography becoming the next bottleneck.*

**Evidence base** (all under `research/`, every claim cited file:line, command, or URL):

| Ref | File | What |
|---|---|---|
| A | `code-trace-evm-lane.md` | Robinhood lane at `origin/robinhood` @ `379403d60` |
| B | `code-trace-solana-platform-redis-clickhouse.md` | prod Solana lane, platform Redis/ClickHouse at `origin/main` @ `3f057dbae` |
| C | `code-trace-serving-path.md` | APIs, WS, FE, ingress at both SHAs + `trenchers_fe` |
| D | `live-measurements-2026-09-14.md` | ft-1 and prod measured read-only (kubectl, ClickHouse `system.*`, Redis `INFO`, Prometheus, Helius) |
| E | `competitors-and-indexers.md` | Axiom, GMGN, Codex, Firehose, Coinbase ChainStorage, Goldsky, Helius, Triton, Allium, chain throughput measured |
| F | `infra-building-blocks.md` | ClickHouse, Kafka/Redpanda/NATS (Jepsen)/Event Hubs/WarpStream, Redis, multi-region, Azure pricing |
| — | `external-research.md` | synthesis: FACT vs INFERENCE vs RECOMMENDATION |
| — | `independent-review-2026-09-14.md` | adversarial review by a reviewer with no authorship stake |
| L1–L4 | `latency/` | live hop-by-hop latency, backend and frontend latency traces, low-latency research (2026-09-15) |

## The answer in four sentences

1. `Blockchain → Redis → ClickHouse → API` is not what the code does. Each chain is **one process that decodes, folds, writes ClickHouse directly, publishes to Redis and serves HTTP**. Redis is its bus, its only checkpoint, its money guard and its queue, and each new chain is a private copy of that stack (Robinhood: its own ClickHouse, its own unauthenticated API, on a branch that diverged from prod).
2. The abstraction that scales is `chain adapter (home region, ≥2 providers) → raw spool (object storage) + canonical, fork-aware event log (decoded, deduped, commitment-tagged, identified by chain cursor) → per-chain state builder, confirmed-only ClickHouse sink, bots → replicated read models in one multi-chain market API → regions as a kit that consumes derived frames`. Redis becomes a disposable real-time tier only; leadership moves to Kubernetes Leases, and fencing epochs, control queues and money guards move to Postgres. Postgres is treated as a first-class, already-saturated bottleneck.
3. Normalisation happens **before** the log, not after. Durable storage is **raw spool + ClickHouse**, not a third database. Ingestion is **per chain in a home region**, never per region.
4. It is built **safety floor first** (there are live production gaps today), then the abstraction plus a market read API that survives ingest deploys, then **correctness before durability, durability before distribution**, one responsibility at a time behind parity gates, with each capacity step bound to a measured trigger.

## Read in this order

| # | Document | What it answers |
|---|---|---|
| 1 | [target-architecture.md](target-architecture.md) | **Start here.** The central question proven/disproven; principles; planes; components; canonical event contract; source of truth per layer; scaling units; what not to build; **what changed from rev 1** |
| 2 | [current-state-analysis.md](current-state-analysis.md) | What prod and ft-1 actually are; the 30 questions answered from code; component evaluation table; why it breaks; live risks |
| 3 | [data-flow.md](data-flow.md) | Diagram atlas: current architecture, current flow, target, multi-chain, multi-region, ingestion, lifecycle, query path, failure/recovery, Robinhood migration path |
| 4 | [scaling-and-capacity-model.md](scaling-and-capacity-model.md) | Measured baseline, equations, chain classes, 1/5/12/25+ chain scenarios, what gets multiplied, saturation order, triggers |
| 5 | [multi-chain-architecture.md](multi-chain-architecture.md) | Chain registry, VM-family adapters, venue decoder plugins, what is chain-specific vs agnostic, onboarding checklist |
| 6 | [ingestion-architecture.md](ingestion-architecture.md) | Providers, raw spool, backpressure policy, identity and dedupe, finality tracking, producer spool, leases, resume, backfill |
| 7 | [storage-architecture.md](storage-architecture.md) | Store inventory, data lifecycle, recovery matrix, object storage layout |
| 8 | [clickhouse-architecture.md](clickhouse-architecture.md) | Topology evaluation, schemas, isolation, replication, backups, evolution over time |
| 9 | [query-architecture.md](query-architecture.md) | `st-market`, read models, query-shape catalogue, caching, FE changes |
| 10 | [redis-role-and-migration.md](redis-role-and-migration.md) | Every Redis responsibility: keep / move / delete; failure posture; migration steps |
| 11 | [multi-region-architecture.md](multi-region-architecture.md) | Control vs data plane, home region, edge kit, routing, what crosses regions, failure, cost |
| 12 | [reliability-and-failure-model.md](reliability-and-failure-model.md) | 25 failure scenarios today vs target; retries, idempotency, checkpointing, replay, DLQ, backpressure, reconciliation |
| 13 | [observability.md](observability.md) | SLIs/SLOs per plane, metric names, tracing, alert routing, gates per stage |
| 14 | [security-and-isolation.md](security-and-isolation.md) | Findings to close now, isolation units, identity, data classes, secrets |
| 15 | [migration-plan.md](migration-plan.md) | Stage 0 safety floor → 1 abstraction → 2 durable boundary → 3 split monolith + Redis → 4 storage HA → 5 chains → 6 regions; per stage: change, why, unchanged, validation, rollback, new failure modes |
| 16 | [architecture-decisions.md](architecture-decisions.md) → [adr/](adr/) | ADR-001…017 |
| 16a | [latency-architecture.md](latency-architecture.md) | **Where the milliseconds go today** (live, backend, frontend, competitors), the physical floor, per-view budgets, the two-lane decision, and latency fixes by layer |
| 17 | [architecture-review.md](architecture-review.md) | Independent adversarial review (full text in `research/independent-review-2026-09-14.md`), adjudication of every recommendation, break order to fourth-order bottlenecks, and **things we should not build yet** |

## Headline findings from the inspection (2026-09-14)

- **Prod and Robinhood are different codebases.** `origin/robinhood` diverged from `main` on 09-09 (342 / 309 commits). It lacks the prod resume fix and pins, so deploying it as prod would re-arm the 09-09 outage, and its ClickHouse migration numbers collide. Rev 1 of this package traced the branch as if it were prod.
- **Prod ClickHouse has no running backup, no replica, no Keeper** for 231 GiB of trades. It is **saturated on reads**: 2,476 timeouts/day, one query shape ≈ 1.1 cores continuously, and per-mint scans of 15–30 M rows on a slot-first sort key. Writes are only ~275 KB/s.
- **Prod Redis is at `maxmemory`** (1.96 / 1.95 GB peak, 104 output-buffer disconnects). Ingress is 44.7 MB/s, attributed to bot fan-out (INFERENCE from a truncated sample), including an aggregate channel no prod service consumes. It holds sole copies of checkpoints and a money idempotency guard that fails open.
- **The ingest process is the read API**: every indexer deploy is a 60–90 s market-data outage. Resume is disabled in prod, so every break leaves permanent holes in RAM state.
- **The EVM lane can stall silently** (no timeouts, no probe, no metrics). It never retracts reorged rows, its dedupe key is wrong, and its holder snapshot rewrite writes **392 M rows/day** to store 1.3 M trades.
- **External constraints changed the design.** Jepsen found NATS JetStream loses acknowledged writes by default. Cross-continent Azure transfer is $0.05–0.08/GB. Solana **Alpenglow is scheduled for 2026-09-28**, with 200 ms slots in progress. Helius is at **134 %** of plan.

## Time-sensitive items for the operator (found during research; nothing was changed)

| Item | Evidence | Urgency |
|---|---|---|
| Prod ClickHouse has no running backup | D §6.3, B §4.1 | now |
| Prod Redis at `maxmemory` with `noeviction` (any raise must keep `maxmemory ≤ limit/1.7`) | D §7 | now |
| Postgres (Supabase) already capped st-api scale-out on 2026-08-23 | `k8s/frankfurt/apps/hpa.yaml:42-49` | now |
| ft-1 Solana ClickHouse disk projected full ~2026-09-20 | D §5 | days |
| ft-1 Redis persistence fully disabled | D §3 | days |
| Solana Alpenglow activation 2026-09-28 (commitment/vote semantics) | E §0.3 | 2 weeks |
| Helius at 134 % of plan, prepaid credits nearly exhausted | D §9 | this cycle |
| `ST__SERVER__ENVIRONMENT` absent from prod manifests and secrets (likely Swagger exposed, CORS guard disarmed) | C §1.1 (INFERENCE on effect; absence verified) | now |
| Cloudflare → origin leg is plaintext | C §4 | now |

## Status

Research and design only; nothing here is implemented. `research/prior-work.md` summarises the 2026-09-11 plan of record, which rev 2 keeps in substance for correctness-before-durability, Postgres-first money and bot intents.
