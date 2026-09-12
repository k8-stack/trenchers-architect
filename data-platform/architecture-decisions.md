# Architecture decision records

One file per decision in `adr/`. Each has Context, Decision, Alternatives considered, Why, Consequences, Revisit-when.

| ADR | Decision | One line |
|---|---|---|
| [ADR-001](adr/ADR-001-source-of-truth.md) | Source of truth | One owner per layer (provider → adapter/log → gate → builder → frames → Postgres for money); Redis owns none |
| [ADR-002](adr/ADR-002-redis-role.md) | Redis role | In-region leaf: pub/sub of derived frames, scalar state, fenced locks, control stream, caches; never the fold's persistence, never a durable transport, never cross-region; bounded consumers, AOF, ACLs |
| [ADR-003](adr/ADR-003-durable-ingestion-boundary.md) | Durable ingestion boundary | At the decoder, after identity + dedupe, with per-height markers; consumers read through `SlotGate`; correctness before durability |
| [ADR-004](adr/ADR-004-streaming-architecture.md) | Streaming architecture | NATS JetStream R3 behind an `EventLog` trait; Kafka-protocol broker is the documented swap (reverses the prior Redpanda choice on licence, ops and multi-region grounds) |
| [ADR-005](adr/ADR-005-clickhouse-topology.md) | ClickHouse topology | One cluster per home region; DB per VM family; `chain` first in every key, never in the partition; chain as placement unit; replicate + Keeper before anything; no sharding |
| [ADR-006](adr/ADR-006-multi-chain-isolation.md) | Multi-chain isolation | Registry-driven; adapter per VM family, one process per chain; everything downstream chain-agnostic keyed by `chain`; add a chain = registry row + decoders + instances |
| [ADR-007](adr/ADR-007-multi-region-strategy.md) | Multi-region strategy | Home region per chain; edge = a kit of derived-frame consumers; control plane global and static; egress work before the first edge |
| [ADR-008](adr/ADR-008-query-routing.md) | Query routing and serving | `/{chain}/…` gateway shape; `st-serve-{chain}` out of the ingest process; chproxy + workload classes in front of ClickHouse; freshness headers |
| [ADR-009](adr/ADR-009-reorg-handling.md) | Reorg and finality | Registry-configured finality; SVM markers, EVM `UndoRange`; confirmed view for storage, provisional + undo for state and bots; `CorrectionRange` runbook for deep reorgs |
| [ADR-010](adr/ADR-010-data-retention.md) | Retention and tiering | Log 7 d; facts hot → warm → Parquet cold, never deleted; derived deleted; monthly partitions; verified backups |
| [ADR-011](adr/ADR-011-state-builder-persistence.md) | State builder persistence | One builder per chain, out of process, field-class apply, redb checkpoint + cursor, standby; `registry:snapshot` deleted |
| [ADR-012](adr/ADR-012-scaling-triggers.md) | Scale by trigger | Every capacity step bound to an alert rule; only the safety floor, contract, boundary, Redis demotion, process split and replica/proxy/backups are built without one |

Superseded decisions from the prior plan of record are listed in `research/prior-work.md` with the reason each was re-opened.
