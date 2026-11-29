# Mission brief (as given, 2026-10-29)

Verbatim brief from Anand. Everything in this folder answers this document.
Phase numbers in the other files refer to the phases below.

---

# TrenchersAI: First-Principles Infrastructure Audit and Multi-Chain Architecture Redesign

## Mission

Perform the deepest practical, evidence-driven infrastructure audit of TrenchersAI and design a production-grade, multi-chain market-data and trading platform.

We currently support Solana. We plan to integrate Robinhood as our first additional chain/environment and eventually support multiple chains, potentially operating at the scale of platforms such as Axiom and GMGN.

Our objective is to build infrastructure that can ingest, process, persist, distribute, and serve extremely large volumes of real-time market data with minimum latency, strong correctness guarantees, predictable costs, and graceful failure handling.

**Start with the indexer and work outward through the entire system until the final update reaches the user's browser and trading bots.**

This is an investigation and architecture-design task first, not an implementation task.

Do not change production systems, source code, deployment manifests, database schemas, feature flags, infrastructure configuration, or runtime state. Do not execute migrations, restarts, load tests, backfills, repair jobs, or destructive commands. All initial investigation must be read-only.

Document all findings, evidence, architecture alternatives, and recommendations under the existing `architect/` directory, following its conventions.

---

## 1. Non-negotiable engineering principles

### 1.1 No architectural bias

Do not assume that our current architecture is correct simply because it already exists.

Do not assume that a complete rewrite is necessary either.

Evaluate the current design against alternatives from first principles. Keep a component if it is demonstrably appropriate. Refactor it if that offers a better trade-off. Replace it only when the evidence supports replacement.

Consider improvements ranging from small optimizations to fundamental architectural changes.

### 1.2 Evidence over assumptions

Inspect the actual code, production manifests, runtime configuration, database schemas, queries, Redis key/channel patterns, dashboards, Prometheus metrics, logs, and traces.

For every significant conclusion, distinguish between:

- **Verified:** Directly established from source code, live read-only telemetry, or authoritative configuration.
- **Strongly inferred:** Supported by multiple pieces of evidence but not completely traced.
- **Hypothesis:** Plausible explanation that requires additional evidence.
- **Unknown:** Insufficient evidence to reach a conclusion.

Cite repository paths, symbols, configuration locations, metric names, dashboard links, query examples, time windows, and relevant commit SHAs wherever available.

Never invent measurements, production behavior, benchmarks, or successful verification.

### 1.3 Measure before designing

Establish the current production baseline before recommending changes.

Use Prometheus and every other available observability source, including Grafana if present, Azure Monitor, Kubernetes metrics, application metrics, Redis metrics, ClickHouse system tables, database statistics, logs, and distributed traces.

Do not rely solely on dashboards prepared for this audit. Inspect raw metrics, queries, labels, scrape intervals, aggregation logic, and known blind spots.

If a measurement is unavailable, specify exactly how to collect it safely. Do not substitute an estimate without labeling it.

### 1.4 Correctness is mandatory

Never trade away trade correctness, event ordering, accounting accuracy, position integrity, or bot execution safety merely to reduce latency, storage, or infrastructure cost.

Define explicit correctness invariants for every critical stage.

### 1.5 Separate investigation from implementation

This phase produces an evidence-backed audit and proposed target architecture.

Do not start implementing the proposed design during the investigation. A later, separately approved implementation plan must define migration sequencing, validation, rollback, and ownership.

---

# PHASE 0 — Discover the real system

Before proposing architecture, establish what actually exists.

Inspect the repositories, branches, relevant commits, `architect/` documentation, Rust services, frontend, production Kubernetes/AKS manifests, Helm or Kustomize configuration, Dockerfiles, CI/CD, Cloudflare configuration, Vercel configuration, Redis, ClickHouse, PostgreSQL/Supabase, Helius integration, and all relevant supporting services.

Identify and map at least:

- `st-indexerd`
- `st-api`
- `st-ws-server`
- `st-botd`
- `st-ai`
- `wallet-tracker`
- `mcpd`
- `labd`
- `solana-terminal`
- `trenchers_fe`
- All other discovered workers, schedulers, consumers, publishers, and data stores.

Verify actual replica counts, resource requests and limits, autoscaling behavior, regions, networking, connection pools, queues, concurrency limits, and service dependencies.

Identify which services share infrastructure and which are isolated.

Determine whether the architecture documentation matches the deployed system.

**Deliverable:** A verified inventory of services, their responsibilities, dependencies, deployment locations, resource limits, and operational constraints.

# PHASE 1 — Trace the complete data lifecycle, beginning with the indexer

Follow an actual market event through every stage:

Solana / provider stream → ingestion → parsing → normalization → in-memory state → token registry and per-token tasks → persistence → Redis publication → API/WebSocket/bot consumers → frontend rendering or bot decision → any resulting trade.

Do not stop at the first architectural diagram. Trace actual functions, call sites, queues, channels, schemas, and consumer behavior.

For every stage, document:

1. Input and output formats.
2. Event identity and deduplication strategy.
3. Ordering and concurrency guarantees.
4. Batching and buffering.
5. CPU, memory, allocation, locking, and disk/network I/O costs.
6. Queue depth, throughput, backpressure, and retry behavior.
7. Failure handling, restart recovery, and replay capabilities.
8. Data freshness and end-to-end latency.
9. Correctness invariants.
10. Observability coverage and missing measurements.

Draw separate diagrams for the control plane, ingestion pipeline, persistence pipeline, live-distribution pipeline, and trading-execution pipeline.

## 1A. Helius ingestion

Inspect the primary and fallback provider connections, stream subscriptions, reconnect logic, heartbeat behavior, provider limits, and data completeness guarantees.

Determine:

- How events are received, buffered, decoded, and acknowledged.
- Whether reconnects can produce duplicates or gaps.
- Whether fallback streams overlap, diverge, or omit events.
- Whether there is a durable recovery mechanism after disconnection.
- Whether the system can detect missing sequence ranges or incomplete transaction processing.
- Whether provider lag, parsing lag, and downstream lag are distinguishable.
- What happens during provider throttling, network partitions, malformed messages, and prolonged outages.

Verify the precise guarantees offered by the actual provider interface. Do not assume a stream is lossless or replayable without evidence.

## 1B. Indexer internals — the highest-priority investigation

Inspect the indexer in detail, including its:

- Registry and token lifecycle.
- Per-token task creation and scheduling.
- In-memory state and folding logic.
- Event parsing and normalization.
- Candle generation and aggregation.
- Token statistics, holders, trader PnL, ATH, and counters.
- Signal generation and room state.
- Database writers and batching.
- Redis publishers.
- Background jobs and historical lookups.
- Concurrency model, locks, channels, task cancellation, and shutdown.
- Memory allocation, retained state, and cleanup.
- Restart and recovery procedures.

Do not accept the registry-plus-one-task-per-token model as the default design. Investigate whether it is appropriate under realistic token counts and bursty workloads.

Compare viable alternatives, including:

- Current per-token tasks.
- Fixed worker pools.
- Sharded event-processing workers.
- Partitioned queues.
- Actor-style processing.
- Event-loop or stream-processing designs.
- Hybrid designs separating ingestion, state computation, persistence, and publication.

These are candidates to evaluate, not predetermined recommendations.

For each viable design, compare:

- Scheduling and allocation overhead.
- Memory usage per active token.
- Tail latency and fairness.
- Hot-token behavior.
- Ordering guarantees.
- State isolation.
- Backpressure and overload handling.
- Cancellation and shutdown semantics.
- Recovery and replay.
- Horizontal scaling complexity.
- Operational complexity and cost.

Determine whether a single overloaded token, a burst of newly launched tokens, or a large number of inactive token states can degrade the entire indexer.

Investigate slow consumers, unbounded queues, lock contention, blocking I/O, task leaks, repeated lookups, duplicate calculations, excessive database round trips, and hidden work amplification.

## 1C. Build a measured performance profile

Use production telemetry to establish:

- Events received per second and per minute.
- Events parsed, rejected, deduplicated, and processed.
- CPU time per event or event class, where measurable.
- Parse and processing latency at p50, p95, and p99.
- Queue depth and queue waiting time.
- Active tokens, tasks, workers, and state entries.
- Memory and memory growth over time.
- Allocation rate and garbage or allocator behavior where applicable.
- Database writes per second, rows per write, and bytes per write.
- Redis operations per second, payload sizes, and bytes published.
- Event counts and bytes at every downstream hop.
- Peak traffic, burst duration, backlog growth, and recovery time.
- CPU throttling, OOM events, restarts, and saturation.

Separate provider event rate from parsed event rate, unique business-event rate, persistence rate, and publication rate.

Where possible, measure by event type and chain.

Do not infer the indexer's actual capacity from its current traffic alone. Estimate sustainable capacity only from existing controlled evidence or safe, separately approved benchmarks.

# PHASE 2 — Establish the real production workload

Use multiple representative windows, including ordinary activity, peak activity, deployment periods, incidents, and recovery periods where historical data is available.

Prefer at least 24–72 hours of telemetry when retention permits, plus longer-term trends for storage growth and recurring workloads.

Record the exact time window, UTC timestamps, scrape resolution, metric labels, and any gaps in observability.

Create a workload baseline covering:

- Inbound events and network bytes.
- Parsed events and CPU cost.
- Indexer processing throughput.
- Active token count and token churn.
- Database writes, reads, and storage growth.
- Redis commands, publications, payload sizes, and network egress.
- WebSocket connections, messages, bytes, and fan-out.
- Browser update frequency and rendering behavior.
- Bot event consumption and command generation.
- API traffic and expensive endpoints.
- Infrastructure costs and the major cost drivers.

Calculate rates and totals independently where possible and reconcile them against source metrics.

Explicitly identify counter resets, missing scrapes, inconsistent time windows, duplicate counting, unit mismatches, and metric-cardinality problems.

Do not compare measurements with different time windows or incompatible definitions.

# PHASE 3 — Redis: inspect the complete design

Treat Redis as a major architectural component, not simply a fast message bus.

Inventory every key family, channel, stream, consumer group, publisher, subscriber, TTL, snapshot, cache, command queue, and state structure.

Trace the exact behavior of every important Redis data path.

Measure or establish:

- Command rate by command and key family.
- Publication rate and payload bytes.
- Network ingress and egress.
- Memory consumption, key count, eviction, expiration, and fragmentation.
- Hot keys and hot channels.
- Subscriber counts and fan-out.
- Stream lengths, pending entries, consumer lag, and retention.
- Slow commands and blocked clients.
- Connection count, pool sizing, and client-side buffering.
- Snapshot creation, update, retrieval, and recovery.
- Pub/Sub delivery limitations and reconnect behavior.
- Whether any consumer assumes messages cannot be lost.
- Whether keys or channels collide across tokens, users, or chains.
- Whether one chain can exhaust shared resources and degrade another.

Investigate every existing namespace, including relevant patterns such as `pulse:events`, `price:*`, `room:{mint}`, `signals:*`, `bots:events`, and `botcmd`. Discover the actual patterns rather than assuming this list is complete.

Determine whether the current Redis deployment combines workloads with fundamentally different requirements.

Evaluate alternatives such as:

- Redis for ephemeral state and caching only.
- Redis Streams where durable replay is required.
- Partitioned event logs or a dedicated streaming platform.
- Separate Redis deployments for isolation.
- Snapshot plus event-log designs.
- Per-chain resource isolation.
- Hybrid designs with explicit ownership of each state type.

Do not recommend Kafka, Redpanda, or another broker solely because multi-chain support is planned. Quantify the workload, durability requirements, operational overhead, and expected benefit first.

Document exactly what Redis guarantees and what it does not guarantee in the current configuration.

# PHASE 4 — ClickHouse and PostgreSQL

## 4A. ClickHouse

Inventory every database, table, materialized view, projection, dictionary, TTL, partition, sorting key, index, and background job relevant to production.

Use read-only ClickHouse system tables and available metrics to establish:

- Rows and bytes by table.
- Actual disk usage and compression ratios.
- Daily storage growth.
- Insert rate, batch size, and insert latency.
- Query count, query latency, scanned rows, and scanned bytes.
- Memory usage and expensive query patterns.
- Merge, mutation, and part counts.
- Replication health, if applicable.
- Disk I/O saturation and storage pressure.
- Retention and historical backfill behavior.
- Read amplification and repeated historical scans.
- Materialized view behavior and consistency assumptions.
- Connection and query-pool saturation.
- Data duplication, delayed inserts, and failed or retried writes.

Separate application-visible data volume from physical storage consumption and logical bytes processed by queries.

Identify whether data required for real-time trading is unnecessarily coupled to analytical queries, historical backfills, or expensive derived-data computations.

Investigate whether write amplification, repeated aggregation, or excessive query fan-out is consuming resources that could be avoided through incremental computation, appropriate materialization, better batching, or different ownership of derived state.

Preserve exactness for accounting and trading-critical values.

## 4B. PostgreSQL / Supabase

Inspect schema design, indexes, connection pools, transaction duration, lock contention, query volume, connection limits, write amplification, and consistency boundaries.

Pay special attention to long-running transactions, per-row upserts, bot state, positions, wallet ledgers, fees, and correctness-critical records.

Determine which information belongs in PostgreSQL, which belongs in ClickHouse, which can safely be cached, and which should be owned by a dedicated stateful service.

Do not move data between stores merely to simplify the diagram.

# PHASE 5 — WebSocket delivery and frontend freshness

Trace a market event from publication to actual browser rendering.

Inspect `st-ws-server`, room management, subscriptions, snapshots, deltas, serialization, compression, heartbeats, reconnect logic, authentication, rate limits, and frontend update processing.

Determine:

- How clients subscribe and unsubscribe.
- How token rooms are created, retained, evicted, and recovered.
- Whether snapshots represent a consistent state.
- Whether a client can detect a missed update.
- Whether messages are ordered and deduplicated.
- Whether stale updates can overwrite newer state.
- Whether reconnects create subscription storms.
- Whether slow browsers cause buffering or memory growth.
- Whether the same payload is serialized or transmitted repeatedly.
- Whether updates are coalesced or batched.
- Whether the frontend renders every incoming event unnecessarily.
- Whether one user or hot token can degrade other sessions.
- Whether a server restart causes excessive client reconnections.
- Whether the current room cap or other fixed limits create silent coverage loss.

Measure end-to-end latency using compatible timestamps or trace identifiers:

1. Provider event observed.
2. Indexer begins and completes processing.
3. Persistence completes, where required.
4. Redis publication begins and completes.
5. WebSocket server receives the update.
6. Frame is sent to the socket.
7. Browser receives and applies the frame.
8. UI displays the new state.

Distinguish server-side latency from browser-side latency and network delay. Document clock synchronization and measurement uncertainty.

Evaluate alternative delivery models, including:

- Full snapshots and incremental deltas.
- Periodic coalescing of rapidly changing market state.
- Separate delivery classes for critical trade events and replaceable price updates.
- Per-user subscriptions versus shared room subscriptions.
- Shared state publishers versus per-connection processing.
- Regional WebSocket fan-out.
- Recovery from snapshots plus sequence-numbered deltas.

Do not coalesce, drop, or reorder correctness-critical events merely to optimize browser performance. Clearly define which event classes can safely be sampled, aggregated, or replaced by a newer state.

# PHASE 6 — Multi-chain architecture and Robinhood integration

Design the target architecture for multiple chains without assuming every chain behaves like Solana.

First establish what "Robinhood integration" means in the actual product plan: the exact network, assets, provider interfaces, transaction model, and read/write capabilities. Do not assume that a product or asset listing implies access to an independent blockchain data stream.

Identify chain-specific differences such as:

- Block and transaction finality.
- Reorganizations and rollback behavior.
- Event identity and ordering.
- Transaction and receipt semantics.
- Native asset units and token identifiers.
- Provider rate limits and recovery guarantees.
- Token discovery and lifecycle.
- Historical replay requirements.
- Network fees and execution mechanisms.

Evaluate a chain-neutral platform with explicit chain-specific adapters and processing capabilities.

Possible conceptual boundaries include:

1. Provider ingestion adapters.
2. Chain-specific decoding and normalization.
3. Canonical event identity and deduplication.
4. Chain-specific finality and rollback handling.
5. Partitioned processing and state computation.
6. Durable persistence and replay.
7. Derived market state and analytical storage.
8. Real-time publication.
9. Shared APIs and subscription services.
10. Trading execution and chain-specific signing/execution.

Treat these as hypotheses, not an instruction to implement exactly ten services.

Define a chain-aware identity model. A token or account must not be identified by an address alone when that address can exist on multiple chains.

Determine the appropriate partitioning key, event schema, ordering boundary, state ownership, and replay strategy.

Evaluate isolation at several levels: per-chain worker pools, queues, storage, Redis namespaces or deployments, WebSocket capacity, resource limits, and failure domains.

The architecture should permit one chain to be degraded, paused, replayed, or scaled independently without taking down other chains.

Quantify the trade-offs between shared infrastructure and per-chain isolation.

# PHASE 7 — Systematic edge-case and failure analysis

Build a comprehensive failure-mode matrix across the entire system.

At minimum, investigate:

### Ingestion and parsing

- Provider disconnects, silent stalls, and reconnect storms.
- Duplicate, missing, delayed, or out-of-order events.
- Malformed payloads and schema changes.
- Rate limiting and partial provider failures.
- Gaps during failover.
- Chain reorganizations and finality changes where applicable.

### Indexer

- OOM kills and memory leaks.
- Task leaks and unbounded token registries.
- CPU starvation and lock contention.
- Hot-token bursts and mass token creation.
- Poison events that repeatedly crash processing.
- Partial state updates and inconsistent derived data.
- Duplicate processing after retries or restart.
- Shutdown during in-flight work.
- Backpressure propagation and queue exhaustion.

### Persistence

- Database timeouts and partial writes.
- Connection-pool exhaustion.
- Long transactions and lock contention.
- Duplicate inserts and inconsistent materialized state.
- Storage exhaustion, disk I/O saturation, and merge backlogs.
- Delayed writes and restart recovery.
- Incorrect counters or derived aggregates.

### Redis and messaging

- Eviction of critical state.
- Pub/Sub message loss.
- Consumer lag and stream retention problems.
- Slow consumers and blocked clients.
- Hot keys, memory exhaustion, and network saturation.
- Snapshot/delta inconsistencies.
- Duplicate command delivery.
- Cross-chain namespace collisions.

### WebSockets and frontend

- Reconnect storms and stale connections.
- Slow clients and backpressure.
- Lost frames and stale UI state.
- Oversized payloads and excessive fan-out.
- Authentication failures and unauthorized subscriptions.
- Subscription churn and room eviction.
- Duplicate rendering and excessive client CPU use.

### Bots and execution

- Duplicate commands and retry ambiguity.
- Stale prices and delayed signals.
- Process restart with in-memory state.
- Wallet-ledger inconsistencies.
- Failed swaps, timeouts, and ambiguous execution outcomes.
- Insufficient funds for fees.
- Provider outages during execution.
- Cross-chain transaction state mismatches.

### Security and operations

- DDoS and abusive request patterns.
- Resource exhaustion through expensive API endpoints.
- Secret leakage and overprivileged service identities.
- Publicly exposed databases or Redis.
- Missing network isolation.
- Malicious or malformed input.
- Deployment-induced downtime.
- Alert gaps and ineffective recovery procedures.

For every failure mode, document:

- Preconditions and root-cause mechanism.
- Observable symptoms.
- Whether the issue is confirmed, inferred, or hypothetical.
- Detection method and missing telemetry.
- Blast radius.
- Data-loss or correctness implications.
- Recovery behavior.
- Existing mitigation.
- Proposed mitigation.
- A safe validation strategy.

Prioritize by severity, likelihood, blast radius, and detectability.

# PHASE 8 — Observability and data-loss accounting

Build an explicit event-accounting model across the pipeline.

For every event class and chain, identify the counters required at each boundary:

- Received.
- Parsed.
- Rejected, with reason.
- Deduplicated.
- Processed.
- Persisted.
- Published.
- Consumed.
- Delivered.
- Applied by the browser.
- Acknowledged or committed where the underlying system supports it.

Do not simply subtract unrelated counters. Define compatible identities, windows, units, and semantics.

Where possible, use stable event IDs and sequence numbers to identify gaps and duplicates. Where exact event-level tracking is too expensive, propose sampled tracing, aggregate reconciliation, or periodic consistency checks.

Distinguish intentionally filtered events, expected coalescing, provider omissions, processing failures, persistence failures, messaging loss, and browser-side drops.

Identify blind spots caused by missing instrumentation, metric-label cardinality, scrape intervals, process restarts, counter resets, and mismatched event definitions.

Propose a minimum viable observability contract for every chain adapter and processing stage.

# PHASE 9 — Compare genuinely different target architectures

Create at least three materially different architectural options:

**Option A — Incremental evolution:** Preserve the existing core while correcting its proven bottlenecks.

**Option B — Modular, partitioned event processing:** Separate ingestion, state computation, persistence, and publication with explicit worker and backpressure boundaries.

**Option C — Stronger event-log or stream-processing architecture:** Evaluate durable replay, independent consumers, partitioning, and more explicit separation between the ingestion path and downstream projections.

You may introduce a fourth option if the evidence justifies it.

For each option, evaluate:

- End-to-end latency.
- Sustainable throughput and burst tolerance.
- Correctness and ordering guarantees.
- Recovery and replay.
- Horizontal scalability.
- Memory and CPU efficiency.
- Redis and database load.
- Network egress.
- Storage growth.
- Operational complexity.
- Infrastructure cost.
- Migration risk.
- Multi-chain isolation.
- Developer productivity.
- Failure blast radius.

Separate measured facts from modeled estimates. State assumptions and confidence intervals where defensible.

Do not choose a more complex architecture just because it appears more scalable on paper. Identify the simplest architecture that meets the actual and projected requirements.

# PHASE 10 — Capacity planning and quantitative forecasts

Build a workload model using measured per-chain traffic and explicit growth assumptions.

Model at least:

- Current Solana traffic.
- Solana peak traffic.
- Solana plus the first additional chain.
- Several concurrent chains.
- A high-growth scenario.
- A single-chain traffic spike.
- One chain operating in degraded mode.
- Recovery from a backlog after an outage.

For each scenario, estimate or measure:

- Events per second.
- Processing CPU and memory.
- Worker and queue capacity.
- Database reads and writes.
- Redis operations and bandwidth.
- WebSocket messages and egress.
- Storage growth and retention requirements.
- Recovery time after a backlog.
- Cost per chain and total monthly cost.

Expose assumptions for event rate, payload size, duplication, fan-out, retention, compression, and derived computations.

Identify the first bottleneck for each scenario and the point at which the next architectural change becomes justified.

Do not present projections as measured capacity.

# PHASE 11 — Final architecture and implementation roadmap

Recommend a target architecture based on the evidence.

Provide:

1. An end-to-end target architecture diagram.
2. A detailed indexer architecture and its processing boundaries.
3. A chain-adapter interface and normalization model.
4. A data ownership and persistence diagram.
5. A Redis/messaging design with explicit durability semantics.
6. A WebSocket distribution and recovery design.
7. A failure-domain and isolation diagram.
8. A capacity model with assumptions.
9. A cost model and major optimization opportunities.
10. A phased implementation roadmap.

For each proposed change, state:

- The observed problem it solves.
- The supporting evidence.
- Why the alternative is better.
- Expected benefit and uncertainty.
- Cost and complexity.
- Migration dependencies.
- Correctness risks.
- Rollback plan.
- Acceptance criteria.
- How to validate the change in production safely.

Sequence the roadmap by correctness and risk reduction first, followed by measured bottleneck removal, architecture improvements, and multi-chain onboarding.

Do not introduce a new broker, database, service, or abstraction without explaining why the current approach cannot adequately meet the requirement.

---

# Required documentation under architect/

Inspect the existing documentation structure first. Reuse and extend relevant directories rather than creating a competing documentation hierarchy.

Create or update a coherent set of documents covering:

- Executive summary and verified baseline.
- Current-state service inventory.
- End-to-end data-flow diagrams.
- Indexer internals and alternatives.
- Production workload and performance measurements.
- Redis and ClickHouse audits.
- WebSocket and frontend delivery analysis.
- Multi-chain target architecture.
- Failure-mode and edge-case matrix.
- Observability and data-loss accounting.
- Capacity and cost models.
- Architecture decision records.
- Prioritized implementation roadmap.
- Evidence index and unresolved questions.

Keep `00-README.md` or the repository's existing equivalent as the entry point.

Use Mermaid diagrams where appropriate. Every diagram must distinguish verified connections from inferred connections.

Include reproducible, read-only queries and commands for important measurements, with their expected outputs and interpretation.

Never include secret values, credentials, private keys, API keys, wallet seeds, or sensitive production data in documentation. Redact identifiers when necessary.

---

# Definition of done

The audit is complete only when:

1. The complete current-state data path has been traced through actual code and configuration.
2. The major workload figures are grounded in real telemetry or explicitly marked unavailable.
3. Indexer architecture alternatives have been evaluated quantitatively where possible.
4. Redis, ClickHouse, PostgreSQL, WebSockets, and bot consumers have been assessed as one interconnected system.
5. Known data-loss paths, correctness risks, bottlenecks, and observability gaps are documented.
6. The multi-chain design accounts for chain-specific behavior and failure isolation.
7. At least three materially different architectural options have been compared.
8. The recommended design has explicit trade-offs, assumptions, and acceptance criteria.
9. The implementation roadmap is incremental, reversible, and evidence-driven.
10. All artifacts are organized under `architect/`.
11. No source code, production configuration, or runtime state has been modified.

## Final instruction

Be exhaustive, skeptical, and technically rigorous.

Do not rush to the solution. Do not confuse a visually clean diagram with a correct architecture. Do not treat current implementation details as requirements. Do not assume every possible edge case can be proven in a single audit; maintain an explicit list of unresolved risks.

Start with the indexer, establish the facts, follow the data to every consumer, and only then design the multi-chain platform.

**The goal is not to make the existing architecture look better. The goal is to discover the best architecture for TrenchersAI's actual workload, correctness requirements, latency targets, and multi-chain future—with the least unnecessary complexity.**
