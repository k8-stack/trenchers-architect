# Architecture decisions (index)

*Rev 2, 2026-09-14, amended after the independent review (`architecture-review.md`). Each ADR has context, decision, alternatives, rationale, consequences, and revisit triggers. ADRs 001–012 were rewritten against the rev-2 evidence; 013–016 are new.*

| ADR | Decision (one line) | Changed vs rev 1 |
|---|---|---|
| [ADR-001](adr/ADR-001-source-of-truth.md) Source of truth | Raw spool (ours) → canonical events (adapter) → derived state (`st-state`) → ClickHouse confirmed view → Postgres money; Redis holds only expiring or re-derivable coordination | adds raw spool; checkpoints off Redis explicitly |
| [ADR-002](adr/ADR-002-redis-role.md) Redis role | Redis is a disposable per-region real-time tier (`redis-rt`) only; leadership → Kubernetes `Lease`; fencing epochs, `botcmd`, intents → Postgres; snapshots, sole-copy checkpoints and the aggregate `bots:events` publish removed | disposable only (was one leaf; rev-2 draft's `redis-coord` dropped after review) |
| [ADR-003](adr/ADR-003-durable-ingestion-boundary.md) Durable ingestion boundary | At the adapter, after decode/dedupe/finality, before any fold: raw spool + canonical log | adds raw spool |
| [ADR-004](adr/ADR-004-streaming-architecture.md) Broker | Kafka protocol behind `EventLog`; Azure Event Hubs, Standard vs Premium by bake-off (bot lane, latency, cost, quotas); partitions A = 8 / B = 4 / C = 2; Redpanda Community fallback | **reverses NATS JetStream** (Jepsen) |
| [ADR-005](adr/ADR-005-clickhouse-topology.md) ClickHouse | One cluster per home region, 1 shard × 2 replicas + 3 Keeper; DB per VM family, `chain` first in keys; chain = placement unit; query-shaped storage and backups first; chproxy + per-workload users; no point lookups at scale | data-model fixes and backups ahead of replica |
| [ADR-006](adr/ADR-006-multi-chain-isolation.md) Multi-chain | Registry; one binary per VM family, one process per chain; venue decoder plugins; Solana dedicated adapter; `(chain, address)` identity everywhere | Solana carve-out explicit |
| [ADR-007](adr/ADR-007-multi-region-strategy.md) Multi-region | Home region per chain; global control plane pushed last-known-good; edge = kit consuming `rt.{chain}`; Cloudflare steering; writes home; standby home on trigger | corrected costs; Supabase/Front Door constraints |
| [ADR-008](adr/ADR-008-query-routing.md) Serving & query routing | One multi-chain `st-market` with replicated read models; chain in path; chproxy; CDN cache contract; no paid RPC on public paths | **replaces `st-serve-{chain}`** |
| [ADR-009](adr/ADR-009-reorg-handling.md) Reorgs & finality | Adapter emits height markers; FinalityGate views per consumer; ClickHouse confirmed-only on every chain; range-rewrite runbook for deep corrections | confirmed-only for EVM too |
| [ADR-010](adr/ADR-010-data-retention.md) Retention & tiering | Raw spool 7 d hot/30 d cool; log 7 d; CH SSD 30 d → Blob 180 d → Parquet; system logs 3–7 d; backups to separate account | adds spool, system-log TTLs |
| [ADR-011](adr/ADR-011-state-builder-persistence.md) State persistence | PVC checkpoint keyed by chain cursor, Blob mirror, leader + warm standby, explicit card eviction; holder/cohort state in `st-state` not ClickHouse | holder amplification finding |
| [ADR-012](adr/ADR-012-scaling-triggers.md) Scaling triggers | Every scale step bound to metric + threshold + action; three triggers already fired | updated with measured fires |
| [ADR-013](adr/ADR-013-raw-spool.md) Raw spool | Height-bundled provider frames in Blob per chain, written from the socket tap | **new** (rev 1 rejected) |
| [ADR-014](adr/ADR-014-event-identity.md) Event identity & completeness | `event_id` (tx- and account-derived, with ordinals) + chain cursor are identity; per-height per-partition completeness markers; pending/committed checkpoints; per-partition epoch rule | **new** |
| [ADR-015](adr/ADR-015-single-trunk-multi-chain.md) Single trunk | No long-lived chain branches; Robinhood reconciled onto main in Stage 0; migration layout that cannot collide | **new** |
| [ADR-016](adr/ADR-016-control-plane-distribution.md) Control-plane distribution | `chains.toml` in git → generated manifests + ConfigMaps now; signed bundle / GitOps pull with last-known-good from region #2 | **new** |
