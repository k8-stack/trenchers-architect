# Target architecture (rev 2)

*Revision 2, 2026-09-14, amended the same day after an independent adversarial review (`architecture-review.md`). Supersedes rev 1 (2026-09-12, git `64682fc`). Rev 2 re-derived every load-bearing fact against current code — `origin/main` @ `3f057dbae` (production) and `origin/robinhood` @ `379403d60` (ft-1) — the live systems measured on 2026-09-14, and fresh primary-source research. Rev 1 had traced the robinhood branch and treated it as prod; the two branches have diverged (342 / 309 commits since `232a2f0c2`), and several rev-1 decisions do not survive the new evidence. §10 lists every change and why.*

Evidence: `research/code-trace-evm-lane.md` (A), `research/code-trace-solana-platform-redis-clickhouse.md` (B), `research/code-trace-serving-path.md` (C), `research/live-measurements-2026-09-14.md` (D), `research/competitors-and-indexers.md` (E), `research/infra-building-blocks.md` (F), synthesised in `research/external-research.md`. Labels: **FACT** (code, measurement or primary source), **INFERENCE**, **DECISION**.

---

## 1. The central question, answered

> Is `Blockchain → Redis → ClickHouse → API` the wrong abstraction for the scale we want? Do we instead need `Chain → chain-specific ingestion → durable log → processing → durable storage → analytical storage → query layer → regional APIs`?

### 1.1 The premise is factually wrong

FACT: Redis is not between the chain and ClickHouse on either lane. Both indexers write ClickHouse directly over HTTP (B §Q2 hop 8; A §3a). What the code actually implements, per chain, is:

```
provider ──► ONE process per chain: decode + in-RAM fold + ClickHouse writer + Redis publisher + public HTTP API (+ tee)
                   │                        │                 │                     │
                   │                        ▼                 ▼                     ▼
                   │                   ClickHouse       Redis pub/sub          browsers (direct)
                   ▼                                    + Redis as checkpoint,
             Redis snapshot (Solana)                    locks, money guards, queue
```

Redis is on the path to **every live frame a user sees**, is the **only checkpoint of derived state** (`registry:snapshot` 820 MB + `registry:ledger` 239 MB in prod, D §7), and holds **money and coordination state** (`swap:idem` fails open, `swap:intent` sole copy, `botcmd` stream, six unfenced leader locks; B risk 3, C §6). It is at its memory ceiling (peak 1.96 GB vs `maxmemory` 1.95 GB, `noeviction`, 104 output-buffer disconnects; D §7).

### 1.2 The conclusion is still right — for different, concrete reasons

The code-level shape fails at 10–100× for five reasons, each measured or verified today:

| # | Failure of today's shape | Evidence | What it forces |
|---|---|---|---|
| 1 | **No durable, replayable boundary between "decoded" and "consumed."** Every consumer is bound to one process's lifetime. Prod runs with resume *disabled* (`ST_RESUME_FROM_SLOT=0`, after the 09-09 outage), so every deploy or stream break leaves a **permanent hole in RAM state** that only ClickHouse is healed for. The ClickHouse writer reports 8,696 flush errors in 7 d; after three retries a failed batch is dropped and left to `gap_heal` (B §Q2 hop 8). Testing environments consume a plaintext, no-replay tee and store **4–10 % fewer trades/day** than prod. | B §1.2, risk 4, risk 6; D §6.2, §5 | A durable per-chain event stream with replay by chain cursor, and a raw archive behind it |
| 2 | **Each chain is a private vertical stack, not an instance of a platform.** Robinhood = 37.3 k lines, its own ClickHouse, its own unauthenticated API, its own FE base URL and address-shape chain detection, one chain per process, Pons semantics interleaved through ~49 % of its production code (a judgement-based split, A §12); the multi-chain WS work lives only on a diverged branch. | A §12, §15; C §2, §7b; B §8 | A chain registry, a canonical event contract, chain-agnostic consumers, one serving surface |
| 3 | **The ingest process is also the read API.** `/pulse`, `/terminal`, `/search` are served by the singleton indexer; every deploy is a 60–90 s market-data outage; terminal HTTP doubled in two days (1.8 → 3.8 req/s). | B risk 2; C §1.3, risk 1; D §8 | Serving separated from ingestion; read models replicated |
| 4 | **ClickHouse is saturated on reads, not writes, on a data model that does not match its queries.** 1.08 M SELECTs/day, 2,476 60 s timeouts/day (0.23 %), one bundle-detection query shape burning ~1.1 cores 24/7, per-mint lookups reading 15–30 M rows because `pulse.trades` is ordered `(slot, signature, …)`; memory peaks at the 24 Gi limit; **no replica, no Keeper, and no running backup** for 231 GiB of trades (a `clickhouse-backup` sidecar is defined in the manifest, targeting the same storage account as the cold tier, but is absent from the running pod; B §4.1, D §6.3). On the EVM lane a holder snapshot rewrite writes **392 M rows/day** to store 1.3 M trades/day. | D §6.3, §2.3; B §4.7 | Query-shaped storage, derived state out of the analytical store, replication and backups before scale-out |
| 5 | **Correctness is not established.** No signature dedupe in the Solana fold; three paths double-fold additive MVs; no reorg retraction on either lane; the EVM dedupe key omits `tx_hash`; EVM `block_hash` is parsed and dropped. | B §5.4–5.6; A §7–§8 | Commitment-aware canonical events and idempotent consumers *before* anything is made durable |

### 1.3 So: the proposed pipeline, proven and corrected

The generic pipeline in the brief is right in shape and wrong in four specifics. The corrected form, and why each correction is forced:

| Brief's stage | Verdict | Correction and reason |
|---|---|---|
| Regional / chain-specific ingestion | **Half wrong** | Chain-specific **yes**; regional **no**. A chain is ingested once, in its **home region**, from ≥ 2 providers. Regions consume derived frames. A second provider feed per region doubles the only cost that is linear in chains (Helius is at **134 % of plan**, D §9) and yields worse data (Solana leader geography is EU-weighted; `multi-region-fanout-plan` memory). Every serious multi-region data vendor runs region-local clusters fed by replay, not duplicated ingestion (E §3.9). |
| Durable streaming / log | **Right, but not alone** | Two durable layers, not one: a **raw spool** of provider frames in object storage (days–weeks, re-decodable) and a **canonical event log** in a broker (hours–days, live tip). This is the recurring pattern across Firehose, Coinbase ChainStorage, Old Faithful and Goldsky (E §3.1); the broker must not be sized or trusted for backfill. |
| Processing / normalization **after** the log | **Wrong order** | Normalisation (decode, dedupe, commitment tagging, event identity) happens **at the adapter, before the log**. A log after a broken fold makes the corruption permanent; a log of raw frames pushes chain-specific decoding into every consumer. The log carries **canonical, fork-aware, idempotently-identified events**; "processing" after the log is *derivation* (state, aggregates), which is chain-agnostic. |
| Durable storage **then** analytical storage | **Collapsed** | There is no third "normalised database". Durable history = raw spool (re-decodable) + ClickHouse (confirmed canonical facts and rollups, replicated and backed up). Postgres holds money and user state. A separate warehouse/lake layer is not justified at any scenario in `scaling-and-capacity-model.md`. |
| Query layer → regional APIs | **Right, with one addition** | Add a **replicated read model** between state and API: serving reads a copy of the per-chain state fed by the state builder, plus ClickHouse through a query proxy. That is what makes read capacity and regions a pod count rather than a singleton. |

**DECISION (the abstraction of record):**

```
chain (N providers)
  └─► ingest-{chain}           one per chain, home region, lease + standby
        ├─► raw spool          object storage, per chain, height-bundled, re-decodable         (L0 truth we own)
        └─► canonical log      evt.{chain} + ctl.{chain}: decoded, deduped, commitment-tagged   (L1 truth)
              ├─► state-{chain}      derived state (cards, boards, rooms, holders, windows) ──► in-region real-time bus ──► ws relays
              │                                                              └──────────────► read-model replicas in st-market
              ├─► sink-{chain}       confirmed view only ──► ClickHouse (per home region, replicated) ──► query proxy ──► st-market / st-api
              ├─► bots (execution)   provisional view ──► order intents in Postgres ──► submission
              └─► rt.{chain}         derived frames only ──► edge regions (kit)
```

---

## 2. Principles (in priority order; they decide trade-offs)

1. **Correctness.** A fact is never folded, stored or acted on twice; a fact the chain later discards is visibly retracted or never stored.
2. **Money safety.** Postgres owns money and intents. No bus, cache or derived store is on the money path's truth; every money guard fails **closed**.
3. **Replayability.** Every derived thing is rebuildable from a durable source we control, with a tested, bounded procedure. Provider replay windows are a latency optimisation, not a recovery plan (LaserStream fork-true window ≈ 20 min, replay ≈ 24 h; E §2.9).
4. **Isolation.** One chain, one consumer, one workload, one region cannot take another down. Failure shows up as lag or a `STALE` marker, not a cascade.
5. **Static stability.** Data planes keep running on last-known-good configuration when the control plane, a broker, or another region is impaired (AWS static stability, Cloudflare 2023 post-mortem; F §5.1).
6. **Operational economy.** Every component we add must remove more operational risk than it introduces, at our team size. Prefer managed services where they are fit; prefer one binary with configuration over one binary per chain; prefer capacity triggers over pre-built scale.
7. **Latency.** Display and trading paths never go through the broker (ADR-017 hot lane). Our server hops stay in single-digit milliseconds, and focused data is sent immediately rather than on timers. Budgets and fixes: `latency-architecture.md`. Confirmed data reaches ClickHouse within seconds.
8. **Cost.** Provider contracts are linear in chains and are the dominant variable cost; everything else must be sub-linear in chains.

Two operating rules follow: **adding a chain is a registry entry, a venue decoder set, and instances of existing binaries**; **adding a region is applying a kit**. Anything that violates either is a platform defect.

---

## 3. Planes and components

### 3.1 Control plane vs data plane

| Plane | Contains | Authority | Consistency | Failure behaviour |
|---|---|---|---|---|
| **Control plane** (global, small, slow-changing) | chain registry; venue/decoder registry per chain; placement map (chain → home region, ClickHouse cluster, node pool, providers); region registry and Cloudflare steering; tenancy (environments, testing tenants, quotas); auth issuers and service identities; feature flags; image SHAs per environment; schema versions | git (`chains.toml`, `regions.toml`, manifests generated from them) + ops dashboard for runtime flags | eventually consistent, versioned, **pushed** to each region and cached last-known-good | data plane continues on cached config; changes are refused, not guessed |
| **Data plane** (per chain × region) | ingest, raw spool, canonical log, state builders, sinks, ClickHouse, real-time bus, ws relays, st-market, st-api, Postgres (home) | the adapter for L1 facts; Postgres for money | per-chain ordered by chain cursor; at-least-once with idempotent consumers | isolated per chain and per region; degrades to lag/STALE |

Why the split matters here specifically: today the control-plane facts (which chains exist, which venue addresses, which regions) are **compiled constants and FE build-time env** (`HOOD_CHAIN`, `ST_EVM_CHAIN`, `check_chain`, `isEvmMint`; A §12, C §2). Every one of those is a redeploy of the data plane to change configuration, which is exactly the coupling that turns "add a chain" into "fork the stack."

### 3.2 Data-plane components

| # | Component | Scope | Replicas / state | Responsibility (and what it must **not** do) |
|---|---|---|---|---|
| 1 | **`st-ingest-svm`, `st-ingest-evm`** (one binary per VM family; `CHAIN=` selects registry entry) | one process per chain, home region | leader + cold standby; leadership via Kubernetes `Lease`, fencing epoch minted in Postgres (cold = no provider sessions open, so no double credits; class-A chains may run a warm standby on the secondary provider); state = dedupe window + head tracker, rebuildable from log tail | provider sessions (≥ 2 providers per chain, raced or failover), raw spool writer, venue decoders, event identity, dedupe, commitment/finality tracking, producer spool when the broker rejects. **Not** fold, not ClickHouse, not HTTP, not Redis. |
| 2 | **Raw spool** | per chain, home region object storage | Blob; immutable height-bundled objects + manifest | L0 re-decode and backfill source; replaces the tee for non-prod environments. Written by the ingest process from its socket tap (the tee tap point exists today, B §1.4). |
| 3 | **Canonical event log** | per home region; topics per chain | managed Kafka-protocol broker, tier by bake-off (ADR-004) | `evt.{chain}.v1` (keyed by token, salted for hot tokens; partitions A = 8 / B = 4 / C = 2), `ctl.{chain}.v1` (height markers with per-partition event counts, coverage gaps, epoch changes), `rt.{chain}.v1` (derived frames for edges), `dlq.{chain}.v1`. Retention 7 d default. **Not** the archive, not the backfill path. |
| 4 | **`st-state`** (one binary; `CHAIN=`) | one per chain, home region | leader + warm standby (Kubernetes `Lease` + Postgres epoch); checkpoint (local PVC, mirrored to Blob) keyed by chain cursor; cross-token outputs advance only over complete heights | cards, boards, rooms, windows, holders, cohorts, candles ring, search index; publishes to the real-time bus and `rt.{chain}`; serves snapshots to st-market. Owns all *derived current state* — including EVM holder state, which today is rewritten into ClickHouse at 4.5 k rows/s. |
| 5 | **`st-sink`** (one binary; `CHAIN=`) | one consumer group per chain per ClickHouse cluster | stateless; `sink_batches` ledger (pending/committed) in ClickHouse | writes the **confirmed / safe** view only, in batches cut at complete heights, with deterministic row versions; rollup partition rebuild for any non-live insert; retries; DLQ. **Not** provisional rows. |
| 6 | **ClickHouse** | one cluster per home region | 1 shard × 2 replicas + 3 Keeper (ADR-005) | confirmed canonical facts, rollups, analytics; tiered to Blob; backed up to a separate storage account. **Not** random-key point lookups at scale (tx by signature, wallet history), **not** current state. |
| 7 | **Query proxy** (chproxy) | per cluster | stateless ×2 | per-workload users, concurrency and queue limits, routing reads to the read replica, killing runaway queries |
| 8 | **`st-market`** (one multi-chain binary) | per region | stateless ×N; in-memory read model per served chain within a registry byte budget; Solana in its own pool | replaces st-indexerd HTTP and evm-api (ships in Stage 1, fed by an indexer snapshot RPC + the existing bus): `/{chain}/pulse`, `/{chain}/terminal/{token}/*`, `/{chain}/search`, `/chains`; later read model from the `st-state` Blob checkpoint + `rt.{chain}` deltas; `X-Tick` monotonic reads; history via query proxy; CDN-cacheable settled responses; per-chain bulkheads |
| 9 | **st-ws-server** | per region | stateless ×N | relays; subscribes per chain on demand; validates chains/rooms against the registry |
| 10 | **st-api** | home region (writes); read routes regionalizable later | stateless ×N | users, money, bots, portfolio; unchanged in role, hardened (timeouts, load-shedding, a session/auth cache so authentication stops querying Postgres per request, no boot migrations on non-home replicas) |
| 11 | **Redis (`redis-rt`)** (ADR-002) | per region | disposable, no persistence | pub/sub bus for derived frames, scalar hot caches, interest sets, non-money rate-limit counters. **Not** leadership, fencing, money guards, control queues, checkpoints, or sole copies of anything; loss = STALE + resync, never a trading halt. |
| 12 | **Postgres (Supabase)** | home region, single writer | managed; **already the measured user-axis bottleneck** (st-api HPA cut 6 → 3 on 2026-08-23 for Supabase query throughput, `k8s/frankfurt/apps/hpa.yaml:42-49`) | money, users, bots, order intents and swap idempotency, fencing epochs, the `botcmd` queue, low-volume control cursors and award logs currently stored only in Redis. On the capacity model with trigger T18; compute step + session cache in Stage 0. |
| 13 | **Edge region kit** | per edge region, trigger-gated | stateless + local `redis-rt` | `rt.{chain}` consumer → local `redis-rt` → ws relays + st-market read models (+ read-only st-api later). No ingest, no log writes, no money, no ClickHouse writer. |

Execution (bots, signing, submission) is a consumer of this platform and is out of scope except where its inputs and guards touch the data plane.

### 3.3 The per-chain pipeline

```mermaid
flowchart LR
  subgraph PROV["providers (≥2 per chain)"]
    P1["primary: LaserStream / sequencer feed / WSS"]
    P2["secondary: other provider or own node"]
  end
  subgraph ING["st-ingest-{vm} CHAIN=c (leader + cold standby)"]
    SESS["sessions + race/failover"] --> TAP["raw tap"]
    SESS --> DEC["venue decoders (registry-selected)"]
    DEC --> ID["event identity + dedupe window"]
    ID --> FIN["commitment / finality tracker<br/>(slot status · parent hash · L1 posting)"]
    FIN --> PROD["producer + local spool"]
  end
  TAP --> RAW[("raw spool<br/>Blob raw/{c}/… height bundles")]
  PROD --> EVT[["evt.c.v1 (key = token)"]]
  PROD --> CTL[["ctl.c.v1 (height markers)"]]
  PROD -- "hot lane (sequenced stream)" --> ST["st-state c<br/>(provisional view)"]
  EVT & CTL -. "gap fill / replay" .-> ST
  EVT & CTL --> SK["st-sink c<br/>(confirmed view)"]
  PROD -- "hot lane" --> BOT["bots (provisional)<br/>→ order intents (PG)"]
  FIN -. "optional pre-execution fast lane" .-> RTB
  ST --> RTB[("redis-rt (in-region)")]
  ST --> RT[["rt.c.v1 (derived frames)"]]
  ST --> MK["st-market read models"]
  SK --> CH[("ClickHouse home cluster")]
  RAW -. "backfill / re-decode" .-> ING
```

### 3.4 Chain-specific vs chain-agnostic vs workload-specific vs global

| Chain-specific (config + adapter code) | VM-family-specific (one implementation per family) | Chain-agnostic (platform, keyed by `chain`) | Workload-specific | Globally shared |
|---|---|---|---|---|
| registry entry (id, VM family, block/slot time, finality model and depth, native unit + decimals, quote assets, home region, providers, ClickHouse placement); venue decoders + addresses/topics; launchpad lifecycle semantics (curve → graduation); provider credentials and budgets | provider transports (Yellowstone gRPC; JSON-RPC/WSS/sequencer feed); finality tracker (slot status vs parent-hash + depth vs L1 posting); raw frame format; address type; ClickHouse database (`pulse` SVM, `pulse_evm` EVM) | canonical event envelope and identity; log topics and partitioning; finality gate library; dedupe; state builder (cards, boards, rooms, windows, holders, cohorts); sink; ClickHouse table families and rollups; real-time channel naming `{chain}:*`; st-market routes `/{chain}/…`; ws rooms `{chain}:{token}`; FE chain registry; metrics with `chain` label | bot shards and lanes; paper vs live; per-tenant quotas and allow-lists; AI query class; backfill jobs | chain + region registries; auth and service identities; Postgres money ledger; observability stack; image registry; deployment workflows; Cloudflare zone |

Test for placement: if adding Base requires touching it, it must be in column 1 or be a registry value. **Solana is allowed its own adapter implementation and its own ClickHouse database** — Coinbase carved Solana out of its 60-chain generic system because the lowest-common-denominator design could not keep up (E §2.2) — but it must emit the same canonical contract.

---

## 4. The canonical event contract

This is the architectural decision that makes everything else swappable (ADR-003, ADR-009, ADR-014).

```
ChainEvent {
  chain:        ChainId           // registry id, e.g. "solana", "robinhood", "base"
  cursor:       ChainCursor       // SVM: (slot, tx_index, ix_path, ordinal); EVM: (block_number, tx_index, log_position, ordinal)
  height_hash:  Bytes             // SVM: blockhash of slot when known; EVM: block hash (never dropped)
  parent_hash:  Bytes?            // EVM: required; SVM: optional
  event_id:     Bytes32           // tx events: hash(chain, signature|tx hash, ix_path|log position in receipt, ordinal, kind)
                                  // account events: hash(chain, pubkey, slot|block, write_version|tx_index, kind) — height-independent
  kind:         Trade | Create | Graduate | Transfer | Balance | PoolState | FeeClaim | OraclePrice | TokenDecimals | TokenMeta | DecodeFailure | …
  commitment:   Processed | Confirmed | Final
  payload:      typed per kind, addresses as (chain-typed bytes), amounts as (u128 raw, decimals); Trade carries price_quote/price_usd computed at the adapter from logged oracle/decimals events
  producer:     { epoch, seq }    // fencing + gap detection
  observed_at:  ingest timestamp  // freshness SLI
}
HeightMarker (ctl.{chain}) {
  chain, height, height_hash,
  status: Confirmed{events_per_partition[], event_id_xor} | Final | Dead | Undo{from_height} | CoverageGap{from,to}
}
```

Rules:

1. **Identity is the chain cursor + `event_id`, never the broker offset.** Checkpoints of every consumer are chain cursors. The broker is replaceable, and replay from the raw spool yields byte-identical identities.
2. **Commitment is a tier in the stream, not a global setting** (Codex exposes `Preprocessed/Processed/Confirmed`; Moralis delivers twice; Base publishes four finality stages; E §3.3). Consumers choose a view through a shared **FinalityGate** library: state and bots take provisional; sink, notifications and PnL take confirmed; accounting may take final.
3. **Reorgs are append-only corrections** (`Dead`/`Undo` markers), never in-place mutation (Firehose NEW/UNDO/FINAL, ChainStorage +/- with sequence; E §3.2). The sink never writes provisional rows, so corrections below confirmation depth never reach ClickHouse; deeper corrections use a range-rewrite runbook.
4. **Dedupe happens twice**: in the adapter (window over provider re-deliveries, reconnect replays, racing providers) and in every consumer by `event_id` (at-least-once delivery, idempotent application).
5. **Completeness across partitions** (ADR-014): per-token folds apply on arrival; cross-token outputs (boards, cohorts, digests) and sink batches advance only over heights proven complete by `events_per_partition` and `event_id_xor`. Consumers discard lower-epoch events only for cursors after the handover cursor, per partition.
6. **Enrichment is data, not lookup**: oracle price, decimals and metadata are logged events, so replay and re-decode are deterministic; subscription filter changes are recorded in the spool manifest.
7. **EVM identity never uses block-scoped positions.** `log_index` is block-scoped and changes when a transaction is re-included in another block, and the same `(block, log_index)` can carry a different trade after a reorg (the exact bug in today's insert-once key, A risk 2). `event_id` therefore uses `(tx_hash, position of the log inside the transaction's receipt)`: a re-included transaction keeps its id (consumers update its height and hash, latest confirmed placement wins), a dropped transaction is retracted by `Undo`, and a different transaction can never collide. `block_hash` travels in the envelope for finality gating, not in the identity.

Chain-specific finality inputs (registry values, measured or published; E §2.4, §2.12–2.13, §4):

| Chain | Provisional | Confirmed (sink) | Final | Notes |
|---|---|---|---|---|
| Solana | processed (~400 ms today) | confirmed (1 slot per Allium) | finalized (~12–15 s) | **Alpenglow scheduled 2026-09-28**: ~150 ms finality target, vote transactions leave the ledger; slot time moving 400 → 200 ms (measured ~316 ms). Tier model must not hard-code 400 ms or vote semantics. |
| Robinhood (Arbitrum Orbit) | sequencer feed message | block at safe depth (today 8 blocks ≈ 0.8 s; **unmeasured** — a 72 h reorg-depth histogram is required before prod) | posted to Ethereum L1 | measured 101.5 ms blocks, ~750 logs/s; public sequencer feed unused today |
| Base (OP Stack) | Flashblock (~200 ms) | L2 block (~2 s) | L1 final (~20 min) | Allium waits 15 blocks |
| BSC | block (0.45 s) | ~15 blocks (~7 s) | fast finality | |

---

## 5. Source of truth per layer (ADR-001)

| Layer | Truth | Durability | Recovery | Owner |
|---|---|---|---|---|
| L0 chain / provider | the chain | providers (LaserStream replay ≈ 24 h, fork-true ≈ 20 min; EVM archive RPC unbounded) | provider replay | external |
| **L0' raw spool** | **our copy of provider frames** for every subscription held (transactions, holder accounts, oracle, EVM feed/receipts) | Blob, per chain, 7 d hot + to 30 d cool | re-decode → identical canonical events, given logged enrichment and recorded filter versions | ingest |
| **L1 canonical events** | **the adapter** (sole minter of `event_id` and height markers) | log 7 d; ClickHouse forever for the confirmed view | replay from log by cursor, else re-decode from raw spool, else provider | ingest |
| L2 gated view | pure function of L1 (FinalityGate) | recomputable | = L1 | library |
| L3 derived state | `st-state` per chain | checkpoint (PVC + Blob mirror) + cursor | checkpoint + replay | state |
| L4 read models / frames | derived from L3 | none by contract | snapshot + deltas; clients resync | st-market, ws |
| L5 analytics / history | ClickHouse (confirmed view + rollups) | 2 replicas + backups + Blob tier | restore, or re-sink from log/raw spool | sink |
| L6 money, users, intents | **Postgres** (+ the chain for our own signatures) | managed PITR | resolver against the chain | st-api / botd |
| Coordination | Kubernetes `Lease` (leadership), Postgres (fencing epochs, `botcmd` queue, intents) | etcd / managed PITR | leases expire; epochs monotonic | owners |

**Redis appears in no row.** It is a disposable real-time tier. That is the operational definition of "Redis is not an accidental database."

---

## 6. Multi-region shape (ADR-007)

- **Home region per chain** holds ingest, raw spool, log, state (leader), sink, ClickHouse writer, execution and money. Today every chain's home is Germany West Central.
- **Edge region = kit**: consume `rt.{chain}` (derived frames, not the event log, not the firehose) → local `redis-rt` → ws relays + st-market read models; history reads proxied home through CDN-cacheable st-market routes; read-only st-api later behind a Postgres read replica and a session cache (Supabase replicas serve REST `GET` only and every authenticated st-api request checks Postgres today; C §1.1, F §5.4).
- **Routing**: Cloudflare geo steering on read and ws hostnames; writes on a home-pinned hostname (Axiom separates its write host from its regional ws clusters; E §1.1). Azure Front Door is unfit for the ws tier (2 h connection cap, 3,000 concurrent connections/profile; F §5.3).
- **Cross-region bytes**: derived frames only — 0.4–1.2 MB/s for a Solana-class chain (board, cards, rooms, tape, prices; D §3) and far less for class C — at $0.05/GB EU→US or $0.08/GB Asia (F §5.6) that is ~$50–250/month per chain per region, plus snapshot-bootstrap bytes per edge pod boot. Replicating the raw firehose (5.8 MB/s for Solana) would be ~$750–1,200/month per region and buys nothing.
- **A home outside Germany West Central is a full home stack** (broker namespace, ClickHouse cluster + Keeper, backups), and money/execution stay bound to the Supabase primary's latency while Postgres is single-primary.
- **Before the first edge**: origin TLS (the Cloudflare→origin leg is plaintext today, C §4), per-session egress at target (100 KB/s/session measured vs 7–18 KB/s design), per-key fan-out index, `st-market` out of the singleton, regional session cache for st-api. A region moves egress; it does not reduce it. CDN/edge WebSocket fan-out is a research item at > 10 k sessions, not a designed step.
- **Failure**: an edge region dying re-steers users; a home region dying takes its chains to `STALE` everywhere until a standby home (trigger-gated) is promoted by replaying the raw spool/log into it; degraded read RTO ≤ 30 min, trading RTO = Supabase promotion (UNVERIFIED).

## 7. Scaling units (what gets multiplied)

| Growth | What is multiplied | What is not |
|---|---|---|
| +1 chain | 1 ingest process (+ standby), 1 state builder (+ standby), 1 sink consumer, 4 topics (≈ 12–16 partitions for class A/B, 6 for class C; broker quotas per T6), raw spool prefix, registry entry, venue decoders, 1–2 provider contracts, dashboards from template | ClickHouse cluster, st-market, ws relays, st-api, Postgres, regions (broker namespaces/PUs step on object quotas) |
| + block/event rate on a chain | adapter decode lanes (config), topic partitions, state builder CPU (vertical, then partition-range shards), sink batch size | other chains |
| + tokens/cards on a chain | state builder RAM = live cards × heap/card + holders × heap/holder (heap-profiled; ~16 KB/card RSS ÷ cards is only an upper bound, D §6.2) → eviction SLO → sharded folds + aggregator (ADR-011) | ClickHouse |
| + history volume | ClickHouse disk → Blob tier → replica disks; later a second cluster for the elephant chain | ingest, log |
| + query traffic | st-market pods, query-proxy limits, read replica, rollups/projections, CDN cache rules | ingest, sink |
| + concurrent users | **Postgres (auth cache → compute step → read offload)**, ws relay pods, per-key index, egress, provider load from interest sets (T19) | ingest, storage |
| + region | one edge kit + steering entry | ingest, log, ClickHouse writer, money |

## 8. What we deliberately do not build (and when we would)

| Not built | Why not | Trigger |
|---|---|---|
| Sharded ClickHouse / `Distributed` tables | write path ~275 KB/s uncompressed with vendor guidance "vertical, then replicas, shard last" (F §1.2); reads are saturated by data-model mismatch, not node size | a single chain's hot set does not fit the largest node **after** its own cluster |
| Cluster-per-chain ClickHouse by default | N Keeper ensembles and backup pipelines for chains that are rounding errors | a chain group fires merge/parts/disk/insert-latency triggers |
| Stretched ClickHouse or Keeper across regions | Frankfurt↔US-East 94 ms vs ≤ 20 ms Keeper guidance (F §1.1) | never |
| Regional ingestion | duplicates the linear cost for worse data | a provider/region outage > 15 min recurs *after* multi-provider failover exists |
| Self-hosted broker cluster | ops surface at our size; JetStream defaults lose acknowledged writes (Jepsen 2025-12, F §2.3) | managed-broker p99 or cost fails the ADR-004 gates |
| Stream processor framework (Flink, Kafka Streams) | the state builder is the processor; Rust, per chain | never at this team size |
| Data lake / warehouse (Iceberg, Delta, Trino) | ClickHouse + raw spool cover analytics and replay | an analytics consumer needs > 1 year of multi-chain history joins that ClickHouse cold tier cannot serve |
| Edge regions | 34 concurrent sessions (47 peak, D §8); egress per session 5–14× target | per-session egress at target and fan-out index shipped **and** non-EU p75 time-to-first-board > 300 ms |
| A persistent coordination Redis | async replication cannot back fencing tokens; failovers would halt trading (review C4, A7) | never; Kubernetes `Lease` + Postgres cover it |
| Signed config bundle distribution | one region today | region #2 (ADR-016) |
| Service mesh, global consensus, multi-writer Postgres, Redis Cluster, Redis across regions | no measured need; money must stay single-writer | — |
| Unified gateway *service* | Cloudflare/nginx path routing + one st-market binary suffice | — |

## 9. Acceptance questions

| Question | Answer in this architecture |
|---|---|
| Can a durable stream contain a duplicate or forked trade? | The provisional log can (by design, tagged); the confirmed view cannot, except below-depth reorgs and confirmed rollbacks handled by `Undo` markers and the range-rewrite runbook. Every consumer dedupes by `event_id`; money is keyed by intent. |
| Can every consumer replay without the ingest process? | Yes: log (7 d) by cursor; beyond that raw spool → re-decode; beyond that provider archive. |
| Can we add a chain without changing downstream services? | Yes: registry entry + venue decoders + instances. Test: onboarding checklist in `multi-chain-architecture.md` completes with no diff outside `chains.toml`, decoders and generated manifests. |
| Can Redis go down without losing data? | Yes: `redis-rt` loss = STALE frames and resync; leadership, fencing, money guards and control queues do not use Redis; no derived state or facts lost; trading continues. |
| Can ClickHouse go down without losing events? | Yes: sink lags ≤ log retention, then re-sinks from raw spool. |
| Can an ingest worker die without data loss? | Yes: standby takes the lease, resumes from the last produced cursor, dedupe window absorbs overlap, gaps are closed from raw spool/provider replay. |
| Can a region disappear without affecting truth? | Edge: yes. Home: its chains go STALE until promotion; no money double-execution because money has one writer. |
| Where does it break first at 12+ chains, hundreds of workers, multiple regions? | `architecture-review.md` §3: first Postgres, WS egress and interest-driven provider load (user axis) → st-market bootstrap/consistency, ClickHouse history QPS, broker object quotas → elephant `st-state`, hot partitions, two elephants on one ClickHouse, provider spend → operator surface. |

---

## 10. What changed from rev 1, and why

| # | Rev 1 (2026-09-12) | Rev 2 | Evidence that forced it |
|---|---|---|---|
| 1 | Evidence base `origin/robinhood` @ `6661c87d5`, described as current | Prod `origin/main` @ `3f057dbae` **and** `origin/robinhood` @ `379403d60`, kept separate | Branches diverged 342/309 commits; rh lacks the resume fix and prod pins; migration numbers 0051–0055 collide (B preface) |
| 2 | Broker: **NATS JetStream R3**, self-hosted | **Kafka protocol on Azure Event Hubs** in the home region, tier (Standard vs Premium) chosen by a latency/bot-lane/cost/quota bake-off, behind the `EventLog` trait, with self-hosted Redpanda as the fallback | Jepsen NATS 2.12.1: default fsync every 2 min with immediate ack lost 131 k of 930 k acked writes; persistent split-brain open; Synadia keeps the default (F §2.3). Event Hubs Premium now documents geo-replication with consumer offsets (F §2.4). Kafka protocol is what the category uses (Axiom's own job post; E §1.1). |
| 3 | No raw archive ("optional and late") | **Raw spool in Blob is required**, before the broker | Universal pattern (E §3.1); prod resume disabled; LaserStream fork-true window ≈ 20 min; tee copies 4–10 % short; parser-drift work needs re-decode; cost ≈ tens of $/month (§scaling) |
| 4 | Log identity implied broker offsets | **Chain cursor + `event_id` is the identity**; broker offsets are a transport detail | Needed for broker swap, raw-spool replay parity, cross-region consumers (Fumarole cursors do not replicate across regions; E §2.10) |
| 5 | EVM kept `ver`/`is_deleted` tombstones for socket rows | **ClickHouse receives only the confirmed/safe view on every chain**; socket rows go to state and bus only | Removes retraction from MVs entirely; ClickHouse dedup tokens cover only 1 h / 10 k blocks (F §1.3); the EVM lane's orphan and dedupe-key bugs (A §7–8) |
| 6 | ClickHouse: replica first | **Query-shaped storage first** (mint-first key, rollups, bundle detection and holder state moved to the state builder), **backups immediately**, replica + Keeper next | Measured read saturation from key mismatch; 392 M holder rows/day; zero backups (D §6.3, §2.3) |
| 7 | Serving: `st-serve-{chain}` per chain | **One multi-chain `st-market`** with replicated per-chain read models | Avoids N deployments; per-chain isolation already exists on ingest; bulkheads suffice on reads |
| 8 | Redis: one in-region leaf | **Redis is disposable only (`redis-rt`)**; leadership → Kubernetes `Lease`, fencing epochs and `botcmd` → Postgres; plus immediate removal of the aggregate `bots:events` publish | Prod Redis at maxmemory; 44.7 MB/s ingress dominated by bot fan-out to channels with zero consumers; sole-copy checkpoints found beyond rev 1's list (B §B1) |
| 9 | Point lookups not discussed | **Wallet history and tx-by-signature do not go to ClickHouse at scale** (Postgres/KV index, bounded CH queries only) | Helius replaced ClickHouse with RocksDB for exactly this access pattern (E §2.9) |
| 10 | Solana commitment model fixed at SlotGate semantics | **FinalityGate per chain from registry**; Alpenglow, 200 ms slots and tx v1 are scheduled changes, not hypotheticals | E §0.3 |
| 11 | Multi-region costs at $0.02/GB | $0.05/GB EU→other continents, $0.08/GB Asia; inter-AZ free | F §5.6 |
| 12 | Stage 0 assumed one codebase | **Stage 0 includes branch reconciliation** and the safety items found live today (no backups, Redis at cap, ft-1 Solana CH disk ~full by ~09-20, ft-1 Redis persistence off, `ST__SERVER__ENVIRONMENT` unset, plaintext origin leg) | B, C, D |

Decisions kept from rev 1 because the new evidence supports them: correctness before durability; home region per chain with no regional ingestion; one ClickHouse cluster per home region with chain as placement unit and no sharding; database per VM family with `chain` first in sort keys; Postgres-first money; bots resume at the live edge; edge region as a kit gated on egress work; scale by trigger.
| 13 | (not in rev 1) Postgres out of scope | **Postgres is a first-class bottleneck** with trigger T18, a Stage 0 compute step and session cache | st-api HPA cut for Supabase saturation (`hpa.yaml:42-49`); per-request auth lookups (C §1.1); independent review §1 |
| 14 | (not in rev 1) completeness implicit | **Per-height, per-partition completeness markers**; cross-token outputs and sink batches only over complete heights; per-partition epoch rule | independent review C1–C3 |
| 15 | st-market after the broker (rev 2 draft) | **st-market in Stage 1**, fed by an indexer snapshot RPC + existing bus | deploy outages are the top user-visible pain (15 rollouts in 7 d, D §6.1); needs no broker |
| 16 | Event contract covered transactions only | **Account-derived identity, ordinals, enrichment as logged events, spool taps every subscription** | independent review C11–C12 |
| 17 | Broker between ingest and every consumer; bot lane via the log pending a bake-off | **Two lanes**: an in-cluster sequenced hot lane from ingest to state, bots and edges; the log is the durable lane for sink, replay and recovery | Latency investigation 2026-09-15: our server hops < 5 ms, physical floor ~10–25 ms, the 1.57 s lag is mostly a timestamp artifact (`latency-architecture.md`, ADR-017) |
