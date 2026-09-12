# Architecture review: where it breaks next

*An adversarial second pass over `target-architecture.md`. The question: at 12+ chains, hundreds of ingestion workers, multiple regions, very high query volume and much larger datasets, where does this design break first, then next, then next? Followed by the list of things we must not build yet.*

---

## 1. Assumptions the design leans on (and how each could be wrong)

| Assumption | Evidence | If wrong |
|---|---|---|
| No product query joins across chains | every board/terminal/search query is chain-scoped; portfolio is Postgres | if a cross-chain leaderboard or "same token on two chains" view is required, it is a Postgres/serve-side merge of per-chain results, not a ClickHouse join — acceptable; a `Distributed` table is never the answer |
| A single state builder per chain can hold the chain | Solana: 600 k cards, 1.7 cores, 9.4 GB in one process today | a chain > ~3 M cards or > 1 core of apply work shards the builder by partition range (the log is already partitioned by token); board merge across shards is a serve-side merge |
| JetStream's manual partition assignment is acceptable | consumers are one-per-chain by design | if a Solana-class chain at 10× needs partition-parallel sinks/builders, the `EventLog` trait swaps to a Kafka-protocol broker (Redpanda/Event Hubs) with automatic groups; the trait is the reversibility |
| 7-day log retention is enough | ClickHouse holds facts forever; Parquet cold export exists | a consumer bug older than 7 d needs the backfill path (provider/archive/Parquet); this is a runbook, not a gap |
| Confirmed-view ClickHouse costs nothing users notice | confirmation is 1–2 slots (0.4–0.8 s) vs ingest lag p50 1.55 s; the chart's live edge comes from the builder's ring | if a product requires processed-level history rows, add a provisional table with tombstones for that consumer only |
| Solana fork-out rate is small | Solana docs: "roughly 5 % of blocks don't end up being finalized"; unmeasured for our venues (J7 miscalibrated) | provisional-card flicker is the visible cost; the design is correct either way; Stage 1 measures it |
| Alpenglow ships roughly as designed | activation targeted Oct 2026 | markers still work at the old cadence; nothing depends on the fast path |
| Egress dominates over compute on the serving side | 34 sessions = 4 MB/s measured | if per-session bytes hit the rev-5 target and egress is still the top line, CDN shards are the answer, and they are gated |

## 2. Where it breaks, in order

### 2.1 First: operator surface (control plane)

At 12 chains the platform runs ~12 adapters, ~12 builders (+ standbys), ~12 sinks, ~12 serves, 36 topics, 12–24 provider contracts, 12 decoder sets, 12 dashboard rows. Nothing here is a capacity problem; it is a **consistency** problem: image versions, registry drift, secrets rotation, per-chain flags. The design answers with the registry + templated deployment, but the failure mode is real: a chain deployed from a stale registry, a decoder version mismatch, a provider key rotated in one environment and not another.

Mitigation already in the design: registry validated at boot; a chain refuses to start on mismatch; deploy workflow templated per chain from the registry (the tenant `spawn.sh` mechanics). **Next bottleneck after fixing this**: human review bandwidth on decoders — each chain's launchpad changes; golden-vector CI per venue is what keeps that from being a weekly incident.

### 2.2 Second: relays subscribe to everything

Each ws relay pod subscribes to every chain's channels it serves. At 12 chains with per-chain board ticks (~67 KB/s each for a Solana-class chain, less for others) a relay ingests ~0.2–0.5 MB/s and re-encodes per session. The design mandates per-chain subscriptions (relays subscribe only to chains with sessions) and the per-key index at 300 sessions/pod. **Next**: fan-out CPU per frame at 10 k sessions — the index makes it O(interested); after that, egress (§2.5).

### 2.3 Third: ClickHouse parts and merge CPU on one node

12 chains × 2 families × (facts + derived tables) × monthly partitions is fine (hundreds of partitions). What is not fine is *daily* partitions (the current `pulse_evm` shape) × chains × tables, which is why the design moves to monthly and keeps `chain` out of the partition key. The first ClickHouse gate to fire will be **merge CPU** (Solana at 10× or several class-B chains), not insert rate. **Next** after graduating the elephant chain to its own cluster: cold-tier operation cost — Blob operations scale with merges/moves; the July 2026 lesson ×N; the answer is Parquet + `DROP PARTITION` earlier for the long tail.

### 2.4 Fourth: the state builder for the elephant chain

Solana at 10× is ~6 k events/s, ~6 M cards. The builder's per-trade work is O(1) after the fixed-bucket windows and incremental holder classes, but RAM is ~45 GB and apply lag will cross 1 s. Shard by partition range (the log is keyed by token): N builders each owning a token range, a serve-side merge of board pages. This is the one place "more instances" needs code (the merge), and it is gated on cards > 3 M or apply p99 > 1 s. **Next**: hot rooms (one token, 50 k viewers) — CDN shards.

### 2.5 Fifth: egress

100 k concurrent sessions at even the rev-5 target (7–18 KB/s) is 0.7–1.8 GB/s from the origin — not viable, and a second region does not change the slope. CDN broadcast shards (one stream per board group / hot room fanned out inside Cloudflare) make origin egress O(shards). **Next**: nothing structural — at that point the platform is provider contracts, ClickHouse clusters per chain group, and CDN shards, all capacity steps.

### 2.6 What does *not* break

- The log: 25 chains at today's rates is 0.6 MB/s; 10× is 6 MB/s; a 3-node JetStream cluster handles it. Disk retention is the only sizing.
- The write path to ClickHouse: 2.4 k rows/s at 25 chains, 24 k at 10× — single-node published throughput is ~4 M rows/s.
- Redis: leaf memory is buffers + scalar state; per-region; sharded by chain only past 100 k msg/s.
- Money: single writer, Postgres, unchanged by any of this.

## 3. Second-order risks of the design itself

| Risk | Why it is real | Mitigation |
|---|---|---|
| **Building the log before the fold is correct** | it makes duplicates and forks permanent; rev 1 made exactly this mistake | Stage 1 before Stage 2; the parity gates are the enforcement |
| **Dual paths that never get retired** | every stage keeps the old path "one release"; organisations forget | each stage's exit criterion includes deleting the old path; the review checklist tracks it |
| **JetStream operational unfamiliarity** | the team runs Redis and ClickHouse, not NATS | Helm chart, 3 pods, `nats` CLI; the `EventLog` trait keeps the exit open; run it in the testing cluster for a month first |
| **The serve-side merge for sharded builders is unwritten** | it is the one piece of new distributed logic | not needed until the elephant chain trigger; design it when the trigger is within 3× |
| **Registry becomes a second source of truth for deployments** | manifests and registry can drift | manifests are generated from the registry (templated), never hand-edited per chain |
| **Edge kit drift** | each region accumulates hand fixes | regions are applied from one kit with `REGION=`; a drift check like `k8s-drift-check.yml` per region |
| **Provider ToS** | Helius forbids use "for the benefit of third party"; mirrors to other environments/regions must be ours | written clarification before any partner-operated edge (open question carried forward) |
| **Robinhood chain finality is undocumented** | Orbit generic semantics assumed | measure: the head tracker's reorg counter in Stage 0; depth is registry config |

## 4. Things we should NOT build yet

### Required now (Stage 0–1)
Bounded Redis consumers; AOF on home Redis; money fail-closed; card-fold dedupe; verified backups + drill; LaserStream compression; EVM metrics/lease/retraction/finality; interim EVM board rollup; chain registry; `st-events` contract with an in-process log; in-process slot tracking and field-class apply; `(chain, address)` identity; `chain` on every metric.

### Required before a production multi-chain UI (Stage 2–4)
JetStream + sinks; log mirrors for tenants; builders and serves out of the ingest process; Redis demoted to a leaf; `st-serve-{chain}` replacing `evm-api`; FE on `/chains`.

### Required before multi-region (Stage 5–6 prerequisites)
Replica + Keeper + chproxy; per-session bytes at target; per-key fan-out index; CDN broadcast shards; `rt.*` derived subjects; the edge kit applied to the testing cluster as a rehearsal; Cloudflare steering as code; Redis ACLs.

### Required at high scale (trigger-gated)
Second ClickHouse cluster for the elephant chain; sharded builder + serve-side merge; edge read replicas (Postgres, ClickHouse); standby home region per chain; Kafka-protocol broker swap if partition-parallel consumers are needed.

### Unnecessary premature complexity (do not build)
- ClickHouse sharding / `Distributed` tables / a sharding key.
- Cross-region ClickHouse or Keeper; Redis replicas across regions; Redis Enterprise Active-Active.
- Regional ingestion (a second provider feed per region).
- A raw-frame data lake; Flink/stream processor; Kafka Connect/ClickPipes.
- A durable bot-events topic; bot cursor replay; a wallet topic; `rt.*` mirror topics before an edge exists; notify/analytics/PostHog consumer groups before a consumer exists.
- A service mesh; global consensus; a second Postgres; per-chain Redis clusters; per-chain ClickHouse clusters by default.
- User-selectable regions in the product (Axiom's model) before geo steering has been measured insufficient.
- A unified gateway *service* (a new Rust binary) — path routing at Cloudflare/nginx is enough; the three origins already share a query grammar.

## 5. The one-paragraph verdict

The design converts a per-chain vertical monolith with a Redis checkpoint into per-chain instances of four small processes joined by a durable, replayable, fork-aware event log, with ClickHouse as a proxied, replicated, chain-placed history store and Redis as an in-region leaf. It is correct before it is durable, durable before it is distributed, and distributed only where measured triggers say so. Its first breaking points at 12+ chains are operational (registry consistency, decoder maintenance), then relay subscriptions, then one node's merge budget, then the elephant chain's builder, then egress — each with a named trigger and a next step that is capacity, not redesign. The two things most likely to go wrong are organisational: building Stage 2 before Stage 1's parity holds, and leaving dual paths in place. Both are gates, not architecture.
