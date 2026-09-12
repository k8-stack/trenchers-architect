# Target architecture

*The architecture we can live with at 10–100× today's size. Derived from `current-state-analysis.md` (what exists), `scaling-and-capacity-model.md` (what saturates first), and `research/` (what the industry and the vendors actually say). Decisions are recorded as ADRs in `adr/`; this document is the shape, the boundaries, and the reasoning.*

---

## 1. The central question, answered

> Is `Blockchain → Redis → ClickHouse → API` the wrong abstraction for the scale we want?

**The premise is inaccurate and the conclusion is right for a different reason.** Redis is not between the chain and ClickHouse today (`current-state-analysis.md` §0). The actual abstraction is `Provider → one process that does everything → {Redis bus + Redis checkpoint, direct ClickHouse writes, its own HTTP}`. That abstraction fails at scale not because Redis is in it but because:

1. there is **no durable, replayable boundary** between "we decoded this" and "someone consumed it" — every consumer is coupled to the indexer's process lifetime, and a second consumer type or a second region has no fact stream to attach to;
2. **derived state is persisted only as a Redis hash**, so Redis *has* become an accidental database for the one thing (the fold) that most needs to be rebuildable;
3. **each chain is a private vertical stack** (indexer + ClickHouse + read API + FE base URL), so N chains = N pipelines, not N instances of one.

So the answer to "do we need some variation of `Chain → regional/chain-specific ingestion → durable log → processing → durable storage → analytical storage → query layer → regional APIs`" is **yes, with three corrections** that the code and the research force:

- **Correctness before durability.** The log must sit at the *decoder*, after dedupe and with per-height finality markers, not after the fold. Making today's Solana stream durable as-is would record duplicates and forks permanently (`research/prior-work.md` §verified facts 1–3; `research/code-trace-solana-lane.md` §4–§5).
- **"Durable storage" and "analytical storage" are one thing here, not two.** ClickHouse *is* the durable historical store for facts; the log is 7 days of replay, not an archive. A separate object-storage "raw lake" is optional and late (§7).
- **Ingestion is per chain in that chain's home region, not "regional".** A region does not ingest; it consumes derived frames. Regional ingestion duplicates provider feeds for worse data (`research/streaming-redis-multiregion-ingestion.md` §C, and the 2026-08-31 measurement: a remote region needs ~37 KB/s, not a firehose).

The rest of this document is that corrected shape.

---

## 2. Principles (the ones that decide trade-offs, in priority order)

1. **Correctness** — a fact is never made durable, folded, or acted on twice, and a fact that the chain later discards is visibly retracted.
2. **Money safety** — Postgres owns money; the bus, Redis and derived state never do.
3. **Durability** — every decoded fact survives any single process, node, broker or store failure without re-walking the chain.
4. **Recovery** — every derived thing is rebuildable from the log (+ backfill) with a bounded, tested procedure.
5. **Isolation** — one chain, one consumer, one tenant, one region cannot take another down; failure is a lag or a stale marker, never a cascade.
6. **Latency** — provisional data reaches state builders and bots at provider latency; confirmed data reaches storage ≤ 1–2 s later.
7. **Throughput** — sized by measurement and gated by triggers, never by intuition.
8. **Cost** — providers are linear in chains and cannot be engineered away; everything else must be sub-linear.

And two operating principles: **adding a chain is a registry row plus instances of existing binaries**, and **adding a region is a kit, not a design**. Anything that violates either is a defect to fix, not a special case to document.

---

## 3. The shape

### 3.1 Planes

| Plane | What it holds | Owner | Where it runs | Scales by |
|---|---|---|---|---|
| **Control plane** | chain registry (`chains.toml` → `/chains`), workload/placement map (chain → home region, ClickHouse cluster, node pool), routing config (Cloudflare hostnames, geo steering), auth/tenancy (JWT secrets, service tokens, allow-lists), deployment metadata (images per SHA, env per tenant), feature flags | repo + ops dashboard | global (Cloudflare + GitHub + ops box); small, static, replicated everywhere as config | not at all — it is tiny |
| **Ingest plane** (per chain) | provider transports, chain adapter, durable event log, sink, state builder, backfill jobs | home region of the chain | one home region per chain | one adapter + one builder + one sink **per chain**; brokers per region |
| **Storage plane** (per home region) | ClickHouse cluster(s), Blob warm/cold, Postgres (global money ledger, one) | home region | ClickHouse per home region; Postgres single | ClickHouse: replica first, then cluster per chain group |
| **Real-time plane** (per region) | Redis pub/sub leaf for derived frames, ws relays, per-region state cache | region | home + each edge | relays by sessions; Redis per plane per region |
| **Serving plane** | `/{chain}/…` gateway shape, st-serve per chain (board/snapshot/terminal), st-api (reads regional, mutations home) | region | home + each edge | pods; read replicas |
| **Execution plane** (out of scope here) | bots, signing, submission rails | home region, near the leader/sequencer | home | bot shards |

### 3.2 The per-chain pipeline (data plane)

```
provider(s) ─► adapter-{vm} CHAIN=c ─► evt.{c}.v1 (durable, 7 d, keyed by token, ordered per key)
                                        ├─► ch-sink-{c}      (confirmed view)  ─► ClickHouse db per VM family, chain in every key
                                        ├─► st-state-{c}     (provisional view) ─► RAM + checkpoint ─► board/room frames ─► Redis leaf ─► relays
                                        ├─► st-botd-{live|paper} (provisional)  ─► order intents (Postgres) ─► execution
                                        └─► wallet writer / notifications / analytics (confirmed view)
```

Five responsibilities that today live in one process become five processes with one contract between them. The contract is the canonical event (`ingestion-architecture.md` §3) and the per-consumer `SlotGate` view.

### 3.3 What is chain-specific, chain-agnostic, workload-specific, globally shared

| Chain-specific (in the adapter, config-driven) | Chain-agnostic (platform, keyed by `chain`) | Workload-specific | Globally shared |
|---|---|---|---|
| provider transports and credentials; reconnect/replay/walk logic; venue decoders and their addresses/topics; finality tracking (slot status vs parent-hash vs `safe`/`finalized` polls); `event_id` minting; units/decimals discovery; quote-asset detection; venue pricing function; execution signer/rails | event envelope; log topics and partitioning; `SlotGate`; dedupe by `event_key`; state builder (cards, boards, rooms, windows, holders); sink; ClickHouse family DB + MV ladder; Redis channel naming (`{chain}:base`); serving routes `/{chain}/…`; FE chain registry | per bot shard: interest index, lanes; per tenant: allow-list, secrets, quota; per environment: tee/ingest source | chain registry; placement map; Cloudflare routing; JWT/service-token secrets (per environment); Postgres money ledger; observability stack; image registry; deployment workflows |

The test for "is this in the right column": if adding Base requires touching it, it must be in column 1 or be a registry row.

---

## 4. Components

### 4.1 Chain adapter (`st-adapter-svm`, `st-adapter-evm`)

One binary per VM family, one **process per chain** (`CHAIN=` from the registry). It owns: the provider socket(s), a byte-bounded ring that never blocks the socket (ring full ⇒ `CoverageGap` on the control topic + backfill job; never a provider disconnect), decoders, `event_id` + `event_key` minting, a dedupe window, finality tracking, and the producer to the log. It **does not** fold state, write ClickHouse, serve HTTP or publish to Redis. Solana's adapter is today's `st-indexerd` minus the registry, the CH writer, the HTTP server and the snapshot; the EVM adapter is today's `evm-indexer` minus the writer, with the sequencer feed added as the hot path and `UndoRange` on parent-hash mismatch. Details: `ingestion-architecture.md`.

### 4.2 Durable event log (`evt.{chain}.v1`, `ctl.{chain}.v1`, `evt.{chain}.backfill.v1`)

Per chain, per home region, 7-day retention, keyed by token, ordered per key, at-least-once, consumed by independent cursors. Behind an `EventLog` trait in `st-events` so the broker is a capacity decision. **Chosen broker: NATS JetStream R3** (ADR-004) — three small pods co-locatable on existing nodes, official pure-Rust client with byte-bounded pull consumers, native leaf/mirror for edge regions; Kafka-protocol brokers (Redpanda, Event Hubs Premium) are the documented alternative if per-partition consumer-group parallelism or licence-free tiering is ever needed. Why not Redis Streams: RAM-bound retention and ≤1 s durability with lossy failover (`research/streaming-redis-multiregion-ingestion.md` §A.4).

### 4.3 Sink (`ch-sink-{chain}`)

Consumes the **confirmed** view, batches ≤ 50 k rows / ≤ 5 s per table, writes synchronously with `insert_deduplication_token = "{topic}:{partition}:{first}-{last}"` and `deduplicate_blocks_in_dependent_materialized_views=1`, commits its cursor after the ClickHouse ack. ClickHouse down = lag, not loss. Backfill comes through the same sink from the backfill topic with the existing R12 pre-existence probe so no re-insert path double-folds an additive MV. Solana never receives a provisional row, so it needs no tombstones; EVM keeps `ver`+`is_deleted` for `UndoRange`s deeper than the confirmed depth.

### 4.4 State builder (`st-state-{chain}`)

One per chain, single writer, leader + warm standby fenced by producer epoch. Consumes the **provisional** view; applies by field class (latest-wins immediately; additive/monotone at confirmed; structural provisionally with eviction on `DEAD`). Checkpoints to a local PVC (redb) every 60 s with per-partition offsets **and the dedupe window**; boot = checkpoint + replay ≤ 1 min. Publishes board ticks and room frames to the in-region Redis leaf and writes the scalar `state:{chain}:{token}` hash. **`registry:snapshot` is deleted** once this exists. Solana's builder is today's `TokenRegistry` + `BoardPublisher` + room/candle rings, moved out of the ingest process and wrapped as a consumer; the EVM builder is new, built on the same wire types (`board_contract`, `room_contract`), and takes over the candle/holder logic that the EVM lane ported privately.

### 4.5 Serving (`st-serve-{chain}` + gateway shape)

The snapshot/board/terminal HTTP surface today served by the indexer moves to `st-serve-{chain}`, a stateless process that reads the builder's snapshot (RAM copy fed by the leaf, or the builder's read runtime) and ClickHouse through a query proxy. It answers `/{chain}/pulse/*`, `/{chain}/terminal/{address}/*`, `/{chain}/search`, with `/pulse/*` and `/terminal/{mint}/*` kept as Solana aliases. `evm-api` merges into it (its `/pulse` chain-wide query is replaced by the builder's board). st-api keeps users, money, bots; its read routes become regionalizable behind a read replica and a local state cache. One gateway shape, chain in the path, chain registry from `/chains`. Details: `query-architecture.md`.

### 4.6 Redis

In-region **leaf** only: pub/sub for derived frames (`board:{chain}`, `{chain}:room:events`, `bots:events:{user}`, scalar channels), the `state:{chain}:{token}` hash, fenced locks and money headroom (fail **closed** on error), the `botcmd:{shard}` control stream, rate limits and caches. Not the fold's persistence, not a transport for durable consumers, not cross-region. Bounded push consumers everywhere (the OOM class). Details and the migration of each current key: `redis-role-and-migration.md`.

### 4.7 ClickHouse

One cluster per home region. **Database per VM family** (`pulse` SVM, `pulse_evm` EVM) with `chain` first in every sort key (Solana's `trades_v2` re-key is where `chain` enters `pulse`). **Chain is the unit of placement**: a chain→cluster map in the registry; a chain moves cluster by `BACKUP`/`RESTORE` or re-index from the log, never a reshard, never a `Distributed` table. Replica + 3 dedicated Keeper pods on trigger (read/write split, HA); never a stretched cluster across regions. Tiering hot SSD → Blob-backed warm volume → Parquet cold + `DROP PARTITION`. Backups verified by drill before anything else. ft-1's `clickhouse-evm` is a test fixture; production `pulse_evm` lives on the shared home cluster until the chain-group trigger fires. Details: `clickhouse-architecture.md`, `storage-architecture.md`.

### 4.8 Edge region kit (trigger-gated)

`{ JetStream leaf/mirror of rt.{chain}.* derived frames → independent local Redis → st-ws-server ×N → st-api read-only (+ CH read replica later) }` + Cloudflare geo steering. No adapter, no log, no state builder, no money, no Postgres writer at the edge. Adding a region is applying the kit. Before the first edge: bytes-per-session, per-key fan-out index, CDN broadcast shards — because egress, not RTT, is what breaks first (`scaling-and-capacity-model.md` §5). Details: `multi-region-architecture.md`.

---

## 5. Source of truth, per layer (ADR-001)

| Layer | Truth | Durability | Replay | Correction |
|---|---|---|---|---|
| L0 raw observation | the provider / the chain | provider replay (LaserStream ~24 h, fork-true ~20 min; EVM `eth_getLogs` any archive) | `from_slot` / `eth_getLogs` | re-fetch |
| **L1 canonical event** | **the adapter** (sole minter of `event_id` and height markers) | log 7 d; ClickHouse forever (confirmed view) | by offset | never mutated; a height's death is a new marker |
| L2 gated view | pure function of L1 (`SlotGate`) | recomputable | = L1 | = L1 |
| L3 derived state | state builder, one per chain | checkpoint + cursor | checkpoint + replay | next canonical event; dead-height eviction |
| L4 user-facing frames | derived from L3 | none by contract | ring + snapshot | next tick; `corrected` flag |
| L5 money | **Postgres** + the chain for our own signatures | Postgres | n/a | resolver from chain state |

**Redis appears in no row.** That is the definition of "Redis is not an accidental database".

---

## 6. Scaling units (what gets multiplied)

| Growth | Multiply | Not multiplied |
|---|---|---|
| +1 chain | 1 adapter process, 1 state builder (+ standby), 1 sink, 3 topics, 1 FE registry row, 1–2 provider contracts, Redis channel namespace, a database row (`chain`) | brokers, ClickHouse cluster, relays, st-api, Postgres, regions |
| +block rate on one chain | adapter lanes (config), builder CPU (vertical), sink batch size | anything else |
| +tokens on one chain | builder RAM (vertical; shard by partition range > 3 M cards), ClickHouse hot bytes | anything else |
| +users | relay pods, per-key index, CDN shards, read replicas, st-api pods | ingest plane |
| +data volume | ClickHouse vertical → replica → cluster per chain group; Blob tiers | ingest plane, relays |
| +region | one edge kit | ingest plane, storage plane, money |

---

## 7. What we deliberately do not build (and when we would)

| Not built | Why not now | Trigger to build |
|---|---|---|
| Multi-region anything (edge kit, CH replica in another region) | 47 peak sessions; egress and RTT are dominated by per-session bytes and the Cloudflare/terminal-snapshot fixes | CDN shards deployed **and** non-EU p75 time-to-first-board > 300 ms |
| ClickHouse sharding / `Distributed` tables | write path has ~200× headroom; chain is a natural placement key | never for sharding; a second *cluster* when merge CPU > 60 % 6 h, parts > 50 % of throw, insert p99 > 2 s, or disk > 70 % |
| Cluster-per-chain ClickHouse | 25 Keeper ensembles and backup jobs for chains that are rounding errors | a chain group whose combined load fires the cluster trigger |
| Kafka/Redpanda instead of JetStream | 3 dedicated NVMe nodes and a licence for tiering the design does not use | a consumer group needs partition-parallel instances (a Solana-class chain at ~10×), or licence-free tiering beyond 7 d |
| Raw-frame data lake (object storage of provider bytes) | LaserStream replays 24 h; ClickHouse holds facts forever; Parquet export of facts exists | a decoder bug that needs re-decoding > 24 h of raw frames more than once a quarter |
| Flink / stream processor between log and sinks | the state builder *is* the processor, in Rust | never at this team size |
| Bot cursor replay | discovery events expire in seconds; intents make replay unnecessary | never |
| Global "current chain" in the FE, chain-tagged Postgres everywhere | needed for two chains in one session, not for one EVM chain in a test namespace | before the first production EVM chain (P1) |
| `/ws` per-key subscriber index | 47 sessions | > 300 sessions on any pod or fan-out CPU > 30 % |
| Service mesh, global consensus, second Postgres, per-chain Redis clusters | no measured need | — |

---

## 8. Answers to the review's acceptance questions

- **Can the durable stream contain a duplicate or forked trade?** The raw log can (provisional events from heights that later die, at-least-once duplicates); the **confirmed view cannot**, except a confirmed-slot rollback or an EVM reorg deeper than the configured depth, both handled by a `CorrectionRange` runbook. No consumer can act twice: every consumer dedupes by `event_key`; money is keyed by intent.
- **Can every consumer replay without the indexer?** Yes: sink and builder from their offsets (7 d) and the backfill topic; bots resume at the live edge by design; relays from ring + snapshot.
- **Can we add a chain without changing every downstream service?** Yes: registry row, decoders, topics, instances of existing binaries with `CHAIN=`, rows in the family database, an FE registry row. Anything else is a defect.
- **Can a region disappear without affecting truth?** Edge regions hold only derived frames and a cache. A chain's home region dying takes that chain down visibly (STALE) and nothing else.
- **Can ClickHouse go down without losing events?** After the sink exists: yes, lag only, ≤ 7 d. Until then: today's behaviour (retries, drop-to-healer).
- **Can Redis go down without losing data?** After the checkpoint exists: yes — staleness and paused money paths (fail closed), never data. Until then: the indexer exits and the registry's only persistence is at risk.
- **Where does it break first at 12+ chains, hundreds of workers, multiple regions, high query volume?** `architecture-review.md` §2 walks it: operator surface (control plane) → relay subscriptions per chain → ClickHouse parts/merge on one node → egress. None needs a redesign; each has a trigger and a next step.

---

## 9. The diagram

```mermaid
flowchart TB
  subgraph CP["GLOBAL CONTROL PLANE (static, replicated as config)"]
    REG["chains.toml → /chains<br/>placement map: chain → home region, CH cluster, pools<br/>Cloudflare hostnames + geo steering<br/>secrets per environment · feature flags · image SHAs"]
  end

  subgraph HOME["HOME REGION (per chain; Solana + Robinhood = Frankfurt today)"]
    direction TB
    subgraph ING["Ingest plane — one set per chain"]
      AD["st-adapter-{vm} CHAIN=c"] --> LOG[["evt.c.v1 · ctl.c.v1 · evt.c.backfill.v1<br/>JetStream R3 (EventLog trait)"]]
      LOG --> SINK["ch-sink-c (confirmed)"]
      LOG --> STB["st-state-c leader+standby (provisional)<br/>redb checkpoint"]
      LOG --> BOTS["st-botd live | paper (provisional)"]
    end
    subgraph STO["Storage plane"]
      CH[("ClickHouse per home region<br/>db per VM family · chain in every key<br/>replica + Keeper on trigger")]
      BLOB[("Blob warm → Parquet cold")]
      PG[("Postgres: money, users, intents")]
    end
    subgraph RT["Real-time plane"]
      RL[("Redis leaf: board:{c} · {c}:room:events · state:{c}:{t} · locks · botcmd")]
      WS["st-ws-server ×N"]
    end
    subgraph SV["Serving plane"]
      GW["/{chain}/… gateway shape"]
      SRV["st-serve-c"]; API["st-api ×N"]
    end
    SINK --> CH --> BLOB
    BOTS --> PG
    STB --> RL --> WS
    STB --> SRV
    CH --> SRV & API
    GW --> SRV & API & WS
  end

  subgraph EDGE["EDGE REGION (kit, trigger-gated)"]
    MIR["JetStream leaf: rt.{c}.* derived frames"] --> ERL[("local Redis")] --> EWS["st-ws-server ×N"]
    ERL --> EAPI["st-api read-only"]
    ECH[("CH read replica, later")] --> EAPI
  end
  RL -.->|"derived frames only, ~40–100 KB/s"| MIR
  CH -.->|"replica on trigger"| ECH
  CP -.-> HOME & EDGE
  USERS(["users via Cloudflare geo steering"]) --> GW & EWS & EAPI
```
