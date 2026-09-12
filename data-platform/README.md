# Data platform architecture package

*2026-09-12. An end-to-end redesign and research exercise for the blockchain data infrastructure: from the `ft-1` / Robinhood testing environment to a multi-chain, multi-region platform that scales by adding chains, workers, storage, query capacity and regions — without Redis, one ClickHouse, one API server or one geography becoming the next bottleneck.*

**Evidence base**: code at `origin/robinhood` @ `6661c87d5` (four independent code traces, file:line cited), the live `ft-1` tenant and production Frankfurt cluster measured on the day (kubectl, ClickHouse `system.*`, Redis `INFO`, Prometheus), and three primary-source research reports (vendor docs, engineering blogs, CT logs, the Azure retail price API). FACT / INFERENCE / RECOMMENDATION are labelled throughout.

## The answer in three sentences

1. The mental model `Blockchain → Redis → ClickHouse → API` is not what the code does; the real shape is one process per chain doing everything, writing ClickHouse directly, with Redis as its fan-out bus, its only checkpoint, its locks and a money ledger — and each chain is a private copy of that stack.
2. The abstraction that scales is `chain adapter → durable, fork-aware per-chain event log → independent consumers (sink, state builder, bots) → ClickHouse per home region with chain as the placement unit → stateless per-chain serving → edge regions that consume derived frames only`, with Redis demoted to an in-region leaf.
3. It is built correctness-first (the fold must be right before its output is durable), one responsibility at a time behind parity gates, and every capacity step is bound to a measured trigger — so the testing environment does not become a premature hyperscale system.

## Read in this order

| # | Document | What it answers |
|---|---|---|
| 1 | [current-state-analysis.md](current-state-analysis.md) | What ft-1 and Robinhood actually are; the thirty questions answered from code; component table; why it breaks |
| 2 | [data-flow.md](data-flow.md) | Diagrams: current Solana and EVM paths, ft-1 and prod topology; target end-to-end, ingestion, lifecycle, query, failure, migration |
| 3 | [scaling-and-capacity-model.md](scaling-and-capacity-model.md) | Measured baseline, equations, chain classes, 1/5/12/25-chain scenarios, the user axis, what saturates first, triggers |
| 4 | [target-architecture.md](target-architecture.md) | The shape: planes, components, source of truth per layer, scaling units, what not to build |
| 5 | [multi-chain-architecture.md](multi-chain-architecture.md) | The chain registry, adapters per VM family, chain-agnostic consumers, onboarding checklist |
| 6 | [ingestion-architecture.md](ingestion-architecture.md) | Adapter contract (SVM, EVM), canonical event, `SlotGate`, the log, backfill, backpressure, providers |
| 7 | [storage-architecture.md](storage-architecture.md) | Inventory of durable state, lifecycle, hot/warm/cold, recovery matrix, backups |
| 8 | [clickhouse-architecture.md](clickhouse-architecture.md) | Topology decisions, isolation, write/read paths, tiering, backups, topology over time |
| 9 | [query-architecture.md](query-architecture.md) | Gateway shape, serving out of the ingest process, chproxy, freshness, caching, chain-neutral wire |
| 10 | [redis-role-and-migration.md](redis-role-and-migration.md) | Every Redis responsibility: keep / harden / move, failure posture, migration steps |
| 11 | [multi-region-architecture.md](multi-region-architecture.md) | Control vs data plane, home region per chain, the edge kit, routing, failure, cost, triggers |
| 12 | [reliability-and-failure-model.md](reliability-and-failure-model.md) | 25 failure scenarios today vs target; retries, idempotency, checkpointing, replay, DLQ, reconciliation |
| 13 | [observability.md](observability.md) | Metrics per plane, freshness SLOs, gates per migration stage |
| 14 | [security-and-isolation.md](security-and-isolation.md) | Findings to close now, isolation units, network, data classes, secrets |
| 15 | [migration-plan.md](migration-plan.md) | Stage 0 safety floor → 1 abstraction → 2 durable boundary → 3 Redis → 4 processing → 5 storage → 6 regions → 7 chains; per stage: change, why, unchanged, validation, rollback, new failure modes |
| 16 | [architecture-decisions.md](architecture-decisions.md) → [adr/](adr/) | ADR-001…012 |
| 17 | [architecture-review.md](architecture-review.md) | Adversarial second pass: assumptions, where it breaks first/second/third, second-order risks, **things we should not build yet** |
| — | [research/](research/) | `external-research.md` (synthesis), the three research reports, four code traces, `prior-work.md` |

## Headline findings from the inspection

- **Redis is not on the ClickHouse path.** Both indexers write ClickHouse directly. Redis is the bus (29 channels), the Solana fold's only persistence (`registry:snapshot`, 1.5 GB), leadership + Lua fence, pool books for the swap router, a control stream, a money ledger, and the sole copy of unsigned swaps — with AOF off everywhere and no auth.
- **Each chain is a fork, not an instance.** Robinhood = 26.6 k lines, its own ClickHouse, read API, ingress host, FE base URL and constant; one chain per process; venue constants compiled in; no chain registry anywhere; the FE discriminates chains by address shape.
- **Correctness precedes everything.** Solana folds at `processed` with no dedupe and no fork un-apply (card counters double-count every deploy); EVM never retracts orphaned rows (`build_tombstone` has no caller) and never compares block hashes. A durable log placed after either fold would make those errors permanent.
- **The EVM board is at its ceiling now**: a chain-wide 7-day aggregate per poll, 7.1 M rows in 9.9 s against a 10 s cap, on a chain adding ~1 M trades/day.
- **The write path is not the bottleneck** (~200× headroom at 25 chains); the operator surface, relay subscriptions, one node's merge budget, the elephant chain's builder, and **egress** (34 sessions already produce 4 MB/s, 7–17× the design target) are, in that order.
- **Three surfaces, four base URLs, one singleton**: `/pulse` and `/terminal` are served by the ingest process and go dark for 60–90 s on every deploy; evm-api has no auth, no rate limit and `CORS: Any`.

## Decisions that differ from the previous plan of record

The 2026-09-11 architecture of record (see `research/prior-work.md`) is kept in substance (correctness before durability, `SlotGate`, Postgres-first money, one builder per chain). This package re-opens and decides: the broker (**JetStream** over Redpanda, on licence/ops/multi-region grounds — ADR-004), ClickHouse placement (**chain as the placement unit** with replica-first and no sharding — ADR-005), the edge model (**a kit** with explicit control/data plane split — ADR-007), serving (**out of the ingest process** — ADR-008), and the migration (**seven stages** with a non-optional safety floor — `migration-plan.md`).

## Status

Research and design only; nothing here is implemented. The prior multi-chain documents are deleted in the working tree of this repo but present at git `HEAD`; they are cited, not restored.
