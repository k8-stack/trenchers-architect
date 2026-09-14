# Architecture review (rev 2): independent adversarial review, adjudication, break order, and what not to build yet

*2026-09-14. The full independent review is in `research/independent-review-2026-09-14.md`. It was written by a reviewer with no authorship stake, working from the package, the raw evidence (A–F), the code at both SHAs and targeted primary sources. This document records what we accepted, what we changed and why, and the final break order and build classification after adjudication. Accepted changes have been applied to the package; §6 lists where.*

---

## 1. Verdict

**The shape is right.** The reviewer confirmed each of these:

- canonical, commitment-tagged events behind a replayable log at the decoder;
- ingest, state, sink and serving split;
- money in Postgres;
- a home region per chain, with read-only edges;
- scaling by trigger.

The reviewer also agreed with rev 2's corrections to rev 1: NATS durability, the branch confusion, and data model before replica.

**The review found three classes of real defect.** All three are now fixed in the package.

1. **The component the design leans on hardest was out of scope.** Postgres receives intents, idempotency keys, control cursors, award logs and notifications, yet `scaling-and-capacity-model.md` excluded it. It is already the measured bottleneck on the user axis: the st-api HPA cap was cut from 6 to 3 on 2026-08-23 because Supabase Micro query throughput saturated (`k8s/frankfurt/apps/hpa.yaml:42-49`), and `require_auth` queries Postgres on every authenticated request (C §1.1).
2. **Correctness protocols were stated as intent, not as protocol.** Several docs contradicted each other:
   - No cross-partition completeness rule existed, so the ClickHouse dedup token could silently drop a real batch.
   - Standby state could diverge from the leader.
   - The epoch rule could discard legitimate pre-handover events.
   - Fencing epochs were stored in an async-replicated Redis.
   - ClickHouse sort keys and warm-tier merges broke "replays collapse".
   - Rollups double-counted on redrives.
   - Account-derived events and enrichment had no deterministic identity.
3. **Migration realism.** Specifically:
   - no effort sizing or owners;
   - Stage 0 exit criteria that could not be met (Redis headroom while the snapshot is still in Redis);
   - AOF enabled on an instance rewriting an 820 MB hash every second;
   - Alpenglow readiness filed in Stage 1 when activation is in two weeks;
   - the most user-visible pain (deploy outages) scheduled after the broker.

---

## 2. Adjudication of the top 10 recommendations

| # | Recommendation | Decision | What we changed (and any deviation from the reviewer) |
|---|---|---|---|
| 1 | Put Postgres into the plan as a first-class bottleneck | **Accepted** | Capacity model adds a Postgres baseline and trigger **T18**. Stage 0 adds **0.9** "Supabase compute step + st-api session/auth cache" (pulled forward from 6.0). Every new Postgres table carries a row-rate estimate. Spool manifest moves to a Blob index. Existing Postgres hardening work (memory: `postgres-prod-hardening-plan`, `pg-hardening-execution`, `free-balance-cost-lamports-gap` ≈ 47 % of DB time) is referenced as a Stage 0 dependency. |
| 2 | Cross-partition completeness and deterministic apply | **Accepted, refined** | `HeightMarker{Confirmed}` carries `events_per_partition[]` and `event_id_xor`. **Per-token folds** apply on arrival (per-partition order is sufficient for a single token). **Cross-token outputs** (boards, cohorts, bundles, digests) and **sink batches** are cut only at *complete-height* boundaries. Fencing rule becomes "discard lower epoch only for cursor > handover cursor, per partition". Deviation: we did not make every consumer wait for complete heights; that would couple per-token latency to the slowest partition. |
| 3 | Close the ClickHouse replay holes | **Accepted, one deviation** | (a) Warm tier receives no plain inserts: corrections and re-sinks older than the hot window go through a staging table + `REPLACE PARTITION`. (b) Rollup partition rebuild is **mandatory for any non-live insert** (replay beyond the dedup window, DLQ redrive, `decoder_version` bump). (c) EVM `pulse_evm.trades` drops `block_number, log_index` from its key. (d) **Deviation:** keep `ORDER BY (chain, token, block_time, event_id)` for scan performance on hot tokens rather than `(chain, token, event_id)`. The runbook must emit `is_deleted` rows **with the old key** for every re-placed event, and the sink records placement per `event_id` in a `sink_batches` ledger. This is safe because the sink is confirmed-only, so re-placement happens only on deep corrections. (e) A `sink_batches` ledger (per batch: cursor range, per-kind counts, `event_id_xor`) replaces the scanning probe and the scanning reconciliation, instead of a height projection. (f) Reliability, ADR-014 and ADR-005 aligned: no VersionedCollapsing for facts; pending/committed checkpoint protocol, not "same batch". |
| 4 | Complete the event contract | **Accepted** | Account-derived kinds use identity `(chain, pubkey, slot, write_version)`. `ordinal` is added within `ix_path`. Oracle price, decimals and token metadata become **logged events**, and `Trade` carries `price_quote`/`price_usd` computed at the adapter. The raw spool taps stream B (holder accounts) and oracle frames, and records subscription filter changes in the manifest. Stage 2c defines `legacy_event_id` for copied history plus a **no-replay boundary cursor**. Truncated logs emit `DecodeFailure` markers. |
| 5 | Re-decide broker tier and partition plan with quotas | **Accepted, refined** | ADR-004: the bake-off covers **Standard and Premium**, with the **bot lane p99** in the gate. Topic plan: `evt` partitions A = 8, B = 4, C = 2; `rt` 1–2; `ctl` 1; **one DLQ topic per chain**. Quotas are modelled: Standard allows 10 hubs per namespace, so ≥ 4 chains on Standard needs multiple namespaces; Premium allows 100 hubs and 200 partitions per PU. Premium becomes required when hub/partition quotas or geo-replication demand it. Hot-key salting (`token#k` plus per-token sequence) is added to ingestion backpressure. |
| 6 | Remove `redis-coord` | **Accepted, with a cross-region caveat** | Redis = `redis-rt` only, disposable, per region. Leadership uses **Kubernetes `Lease`** (etcd, linearizable within a cluster). **Fencing epochs are minted by a Postgres sequence** at lease acquisition, so they stay monotonic across a standby-home promotion in another cluster. Today's board epoch mint already uses Postgres; its failure mode (board silently unfenced, B risk 15) becomes a hard refuse-to-publish with an alert. `botcmd` moves to a Postgres queue (`FOR UPDATE SKIP LOCKED`; ~41 entries today, D §3). Money rate limits degrade to an in-process limiter on Redis error. `swap:idem` and intents are already in Postgres. AOF is no longer needed anywhere. |
| 7 | Fix Stage 0, migration order, staffing | **Accepted, with a correction to the reviewer** | **AOF-now removed.** **`maxmemory` raise corrected:** the repo invariant is `maxmemory ≤ container limit / 1.7` (RDB-fork copy-on-write must never trip the OOM killer; `k8s/frankfurt/data/redis.yaml` comments and the `RedisLimitMaxmemoryDrift` alert). The reviewer's "raise to ~2.8 GB inside 3.5 Gi" breaks it, so 0.2 raises the **limit to 5 Gi and `maxmemory` to 2.9 GB together, with the alert-rule constant in the same PR**; dataarm8 has ~17 GiB free (D §6.1). New items: 0.10 Alpenglow / 200 ms-slot readiness (activation 2026-09-28), 0.11 Prometheus in the testing cluster. `st-market` moves into Stage 1 (fed by an indexer snapshot RPC plus the existing Redis bus; needs no broker). Every stage gets an effort range and an owner column (owners to be named by the team), plus a WIP cap of two concurrent stages. |
| 8 | Make `st-market` genuinely stateless-scalable | **Accepted** | Registry `read_model_budget_bytes` per chain; `CHAINS=solana` pool from day one; bootstrap from the Blob checkpoint mirror (not leader RPC) once Stage 3 exists; `X-Tick: epoch.tick` header with monotonic-read enforcement (sticky routing by client id, or reject older ticks); pod ready ≤ 30 s gate. |
| 9 | Replace the state RAM model | **Accepted** | `state_ram = live_cards × heap_per_card + holders × heap_per_holder + fixed`, with `heap_per_card` from a heap profile, not RSS ÷ cards. Card growth is **eviction-policy-driven** (`memory_budget` tiered eviction exists; `redis.yaml` 07-31 note). Eviction SLO added. ADR-011 gains a sketch of the T7 design: per-token folds sharded by key range, cross-token aggregates in a single aggregator consuming shard deltas. New triggers: wanted-set size vs stream-B cap (800 mints), and provider credits driven by user reads. |
| 10 | Correct multi-region claims; fill user-axis gap | **Accepted** | `rt` sized at 0.4–1.2 MB/s per Solana-class chain (not 50–150 KB/s), ~$50–250/month per chain per region (DERIVED: 0.4 MB/s × 2.63 M s = 1.05 TB × $0.05 ≈ $53; 1.2 MB/s × 2.63 M s = 3.16 TB × $0.08 ≈ $253), plus snapshot-bootstrap bytes per edge pod boot. A non-GWC home is a **full home stack**, and money/execution stay GWC-latency-bound while Supabase is single-primary. Standby-home RTO is split: degraded read ≤ 30 min; trading RTO = Supabase promotion (UNVERIFIED). **"CDN broadcast shards" dropped as a named step** (it was undesigned); it is now a research item gated at > 10 k concurrent sessions, and the edge gate uses per-session egress plus the per-key fan-out index. |

**Other review items accepted:**
- ADR-016 simplified to git-generated ConfigMaps until region #2; the signed Blob bundle is deferred.
- Reconciliation trimmed to `log↔ClickHouse` and `state↔ClickHouse` before multi-chain.
- Drills trimmed to three now (ClickHouse restore, Redis-rt loss, ingest leader failover).
- ADR-010 Event Hubs retention corrected: ~44 d fits 1 TB at the S1 rate, not 90 d.
- ADR-013 bundles become byte-driven (≤ 64 MB), not slot-count-driven.
- Solana failed transactions are excluded from our-bot fee analytics.
- ERC-20 non-log balance changes are declared unsupported per venue, with a budgeted `balanceOf` reconciliation.
- The immutable log and spool must never carry user-linked data (account-deletion contract).
- Tenant log credentials are read-only, per tenant, and rotated.

**Open decisions assigned to the product/platform owner, not decided here:**
- **Counter display tier** (C22). Buy counts and volume can be shown provisionally with corrections (the Codex model), or only once confirmed. Helius describes Solana confirmed as "a few seconds" (E §2.9); Allium lists "1 slot" (E §2.4). The default proposed is **provisional with correction frames**, since Alpenglow is expected to make confirmation fast.
- **Bot lane routing** (C23). Decided by the bake-off rule in ADR-004. If log-path p99 for bots exceeds 25 ms at peak, the direct in-region lane is built for provisional signals and the log remains authoritative.

**Rejected:** none outright. Two reviewer suggestions were modified for stated reasons: the sort key choice (row 3d) and the `maxmemory` arithmetic (row 7).

---

## 3. Where it breaks first, then next, then next (after adjudication)

Scenario:
- 12+ chains, including a second elephant-class chain (BSC or Base under launch-mania load);
- hundreds of ingestion workers;
- 3+ regions;
- 100 k concurrent WS users and 10 k+ HTTP req/s;
- 10–100× data.

Each tier assumes the previous one was fixed.

### First order: the user axis breaks before the chain axis

| Break | Mechanism | Signal | Named step now |
|---|---|---|---|
| **Postgres primary** | per-request auth lookups, intents and notifications on one Supabase primary; replicas cannot serve auth | Supabase CPU/IO wait, pooler wait p99, st-api 5xx on authenticated routes, `pg_stat_statements` mean time | **T18**; Stage 0.9 session cache + compute step; later read offload, then a dedicated money DB vs user/session DB split |
| **WS fan-out and client egress** | 100 k × even 18 KB/s = 1.8 GB/s from origin | `ws_egress_bytes_total`, fan-out CPU, 4008 disconnects | per-session bytes target, per-key fan-out index (T10), edge relays; CDN/edge fan-out is a **research item** at > 10 k sessions |
| **Interest-driven provider load** | user views drive the wanted set, stream B (cap 800 mints) and RPC enrichment | wanted-set size vs cap, stream-B credits, holder freshness | **T19** (new) |

### Second order

| Break | Mechanism | Signal | Named step |
|---|---|---|---|
| **st-market bootstrap and consistency** | pod scale-out pulls per-chain snapshots; replicas answer at different ticks | pod ready time, snapshot bytes, non-monotonic tick per client | read-model budget, Blob bootstrap, `X-Tick` monotonic reads, `CHAINS=` pools |
| **ClickHouse history read QPS** | cache misses at 10 k req/s | chproxy queue rejects, p99 per user | T1/T5 + regional read cluster; settled candle chunks served as immutable CDN objects |
| **Broker object quotas** | topics and partitions by chain count hit hub/partition limits | hubs/partitions per namespace vs quota | partition plan A = 8 / B = 4 / C = 2, one DLQ; **T6** extended to object counts |
| **Edge–home coupling** | writes proxied home at 94–166 ms; auth needs a regional cache | cross-region write p95, edge auth-miss rate | Stage 6.0 prerequisites |

### Third order: data 10–100×, second elephant

| Break | Mechanism | Signal | Named step |
|---|---|---|---|
| **Elephant `st-state`** | RAM from cards + holder ledgers; checkpoint size; standby doubles RAM; boot time | apply lag, RSS/node, checkpoint duration, boot time | **T7** with the sharded-fold + aggregator design (ADR-011) |
| **Hot partition in a mania** | one token exceeds per-partition ingress | per-partition throttling, producer spool bytes, per-partition lag | hot-key salting (**T20**) |
| **Home ClickHouse with two elephants** | merges, parts, Keeper ops per insert block | parts/partition, merge backlog, Keeper latency, disk | T4 → elephant cluster by chain placement |
| **Provider spend** | ≥ 2 providers × chains + user-driven RPC | credits vs plan per chain | T3 + per-chain spend kill-switch |

### Fourth order: organisational

| Break | Mechanism | Named step |
|---|---|---|
| **Operator surface** | ~75 processes at 25 chains, ~20 triggers, runbooks and drills, per-venue decoder drift | generated manifests from the registry; ownership map and on-call model (§5 open item); drills limited to three until high scale; golden per-venue fixtures in CI |

**What does not break in any tier:**
- the ClickHouse write path (~275 KB/s today, vendor guidance for far more on one node);
- the canonical log's byte throughput (0.26 MB/s today, ~1.5 MB/s at 25 chains before 10×);
- Redis CPU (0.16 cores).

---

## 4. Things we should NOT build yet (final classification)

### Required now (Stage 0; production risk exists today)
- ClickHouse backups to a separate storage account + restore drill; system-log TTLs; ft-1 disk relief.
- Redis:
  - delete the aggregate `bots:events` publish;
  - client timeouts and byte-bounded consumers;
  - limit 5 Gi with `maxmemory` 2.9 GB, preserving the 1.7× invariant;
  - `swap:idem` fail-closed until it moves to Postgres.
- Supabase compute step + st-api session/auth cache; the existing Postgres hardening work.
- ClickHouse read-path fixes, chproxy, per-workload users.
- Codebase convergence (ADR-015).
- EVM lane hygiene; serving hygiene (origin TLS, `ST__SERVER__ENVIRONMENT`, timeouts, load-shedding).
- Provider floor (fallback armed, compression A/B on billed credits); order intents in Postgres.
- Alpenglow / 200 ms-slot readiness.
- Prometheus in the testing cluster.

### Required before a production multi-chain UI
- Chain registry as generated ConfigMaps; `st-events` contract (identity, ordinal, account-event identity, enrichment as events, completeness markers); FinalityGate.
- Solana adapter correctness in-process; safe resume by cursor; EVM adapter emitting canonical events with parent-hash tracking.
- `(chain, address)` identity across WS, FE and Postgres.
- `st-market` with read models and monotonic ticks.
- Raw spool as a best-effort tap with manifest and gap records.
- Canonical log (tier by bake-off).
- `st-sink` confirmed-only with the replay protocol; `trades_v2`.
- `st-state` out of process with checkpoint; Kubernetes Lease + Postgres epochs; `botcmd` on Postgres.
- ClickHouse 2 replicas + Keeper.
- Reconciliation `log↔ClickHouse` and `state↔ClickHouse`.

### Required before multi-region
- Per-session egress at target; per-key fan-out index; st-api read/write split, no boot migrations off-home, regional session cache.
- `rt.{chain}` topics; edge kit rehearsed in the testing cluster; Cloudflare steering as code.
- Region registry and last-known-good config distribution (signed bundle or GitOps pull).
- Premium-tier broker if geo-replication is needed for a standby home.

### Required at high scale (trigger-gated)
- Elephant ClickHouse cluster; sharded `st-state` with aggregator; hot-key salting.
- Regional ClickHouse read cluster; edge Postgres read replica; standby home region.
- Point lookups on a KV/Postgres index; Parquet cold tier and `DROP PARTITION` beyond 180 d.
- Raw spool 99.99 % completeness SLO with automated gap-fill.
- WarpStream or self-hosted broker if > 4 PUs.
- CDN/edge WS fan-out (after it has been designed).

### Unnecessary premature complexity (do not build)
- ClickHouse sharding, `Distributed` tables, stretched ClickHouse/Keeper, zero-copy replication, lightweight updates for reorgs.
- Regional ingestion or duplicate provider feeds per region.
- Self-hosted Kafka/Strimzi; NATS JetStream as the system-of-record log; stream-processing frameworks (Flink, Kafka Streams).
- Data lake or warehouse; raw full-chain archive.
- A persistent coordination Redis (`redis-coord`), Redis Cluster, or Redis across regions.
- Multi-writer Postgres; user-selectable regions; service mesh; a unified gateway service.
- Per-chain ClickHouse clusters or per-chain serving services by default.
- Three DLQ topics per chain; quarterly drills for every runbook; a signed config bundle before region #2.

---

## 5. Open items the review raised that remain open

| Item | Why open | Owner / next step |
|---|---|---|
| Effort and owners per stage | rough reviewer estimate ~60–90 engineer-weeks total (INFERENCE); ownership is a team decision | platform lead names owners; WIP cap of two stages |
| On-call model and ownership map for triggers and runbooks | organisational | platform lead |
| Supabase promotion semantics for a standby home | UNVERIFIED whether read replicas can be promoted | verify with Supabase before Stage 6.3 |
| Historical backfill beyond spool retention (cost of Solana `getBlock` / EVM archive per venue onboarding) | not costed | Stage 5 onboarding template |
| `ChainEvent` schema evolution (buf breaking checks, `v2` topic dual-produce policy) | specified at principle level only | Stage 1 deliverable |
| Vendor exit plans (Helius, Supabase, Cloudflare) | beyond this package's scope | platform lead |
| Event Hubs latency | vendor benchmark only (~10 ms e2e at 1 MB/s on Premium; review §5.1) | Stage 2 bake-off |

---

## 6. Where the accepted changes were applied

| Change | Documents updated |
|---|---|
| Postgres baseline, T18, Stage 0.9 | `scaling-and-capacity-model.md`, `migration-plan.md`, `target-architecture.md`, `storage-architecture.md` |
| Completeness markers, apply rules, epoch rule | `target-architecture.md` §4, `adr/ADR-014`, `ingestion-architecture.md`, `reliability-and-failure-model.md`, `clickhouse-architecture.md` |
| ClickHouse replay holes | `adr/ADR-005`, `adr/ADR-009`, `clickhouse-architecture.md`, `reliability-and-failure-model.md` |
| Event contract completion | `target-architecture.md` §4, `adr/ADR-013`, `adr/ADR-014`, `ingestion-architecture.md`, `multi-chain-architecture.md`, `migration-plan.md` |
| Broker tier and partition plan | `adr/ADR-004`, `multi-chain-architecture.md`, `scaling-and-capacity-model.md`, `ingestion-architecture.md` |
| `redis-coord` removed | `adr/ADR-002`, `adr/ADR-011`, `target-architecture.md`, `redis-role-and-migration.md`, `reliability-and-failure-model.md`, `multi-region-architecture.md`, `security-and-isolation.md`, `migration-plan.md` |
| Stage 0 fixes, order, effort | `migration-plan.md`, `observability.md` |
| st-market statelessness | `adr/ADR-008`, `query-architecture.md` |
| State RAM model, T7 design, T19 | `adr/ADR-011`, `scaling-and-capacity-model.md` |
| Multi-region corrections, CDN shards dropped | `adr/ADR-007`, `multi-region-architecture.md`, `target-architecture.md` §6 |
| Smaller items | `adr/ADR-010`, `adr/ADR-013`, `adr/ADR-016`, `observability.md`, `reliability-and-failure-model.md`, `security-and-isolation.md` |
