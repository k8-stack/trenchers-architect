# Multi-region architecture (rev 2)

*Rev 2, 2026-09-14, updated after the independent review (`architecture-review.md` §2 rows 6, 8, 10). Decisions of record: [ADR-007](adr/ADR-007-multi-region-strategy.md) (strategy), [ADR-016](adr/ADR-016-control-plane-distribution.md) (configuration distribution), [ADR-002](adr/ADR-002-redis-role.md) (Redis per region), [ADR-004](adr/ADR-004-streaming-architecture.md) (log and geo-replication). Evidence:*
- *`research/code-trace-serving-path.md` (C) §1, §4, §7a;*
- *`research/code-trace-solana-platform-redis-clickhouse.md` (B);*
- *`research/live-measurements-2026-09-14.md` (D) §6.2, §8, §9;*
- *`research/competitors-and-indexers.md` (E) §1.1, §2.9–2.10, §3.9;*
- *`research/infra-building-blocks.md` (F) §1.1, §2.4, §5.*

*Labels: **FACT**, **INFERENCE**, **RECOMMENDATION**, **DERIVED** (arithmetic shown).*

---

## 1. Where we are

- **FACT (C §4, B §1):** one AKS cluster in `germanywestcentral`.
  - One Redis, one ClickHouse, one Supabase primary.
  - No Cloudflare load balancer, no geo steering, no Argo.
  - The frontend has **no region concept**; base URLs are build-time env.
  - `REGION` is a bot-engine shard label that defaults to `us-east` and is unset in prod, so Frankfurt runs as "us-east".
  - The Cloudflare→origin leg is **plaintext HTTP** (Flexible SSL, origins on :80).
- **FACT (D §8):** 34 concurrent WS sessions now, 47 peak (7 d). Egress 3.39 MB/s ≈ 99.6 KB/s per session, against a design target of 7–18 KB/s.

**INFERENCE.** Multi-region is not a capacity need today. It is a latency and availability need that will arrive with users outside Europe, and a design constraint *now*: every component built in Stages 1–5 must already be deployable as a "region kit" without redesign.

---

## 2. Control plane vs data plane

### 2.1 The split

| | Control plane | Data plane |
|---|---|---|
| What | chain registry (`chains.toml`); region registry (`regions.toml`); placement map (chain → home region, ClickHouse cluster, pools, providers); Cloudflare steering pools and health checks; tenancy and quotas; auth issuers, service identities, key material references; feature flags; image SHAs; schema versions | ingest, raw spool, canonical log, `st-state`, `st-sink`, ClickHouse, `redis-rt`/`redis-coord`, st-ws-server, st-market, st-api, Postgres |
| Scope | global, small, slow-changing | per chain × region, large, fast |
| Authority | git (reviewed diffs) + ops dashboard for runtime flags (Postgres, home) | adapter for L1 facts; Postgres for money |
| Distribution | CI validates and publishes a **signed, versioned config bundle** per environment to Blob; services poll ≤ 60 s and keep **last-known-good** (ADR-016) | ordered per chain by chain cursor; at-least-once; idempotent consumers |
| Failure | the data plane keeps running on cached config; changes are refused, not guessed | isolated per chain and per region; degrades to lag / STALE |
| Availability goal | lower (a failed deploy of config is a delay) | higher (users) |

### 2.2 Why it matters here, with evidence

**FACT (A §12, C §2):** today, control-plane facts are compiled into the data plane or baked into frontend builds:
- `ST_EVM_CHAIN` plus `check_chain` serve exactly one chain per process;
- Pons addresses and quote tables are compile-time constants;
- `ST_EVM_CHAIN_ID` is read but never verified;
- the FE holds `HOOD_CHAIN = "robinhood"`, `VITE_HOOD_API_BASE_URL`, and chooses the chain by `isEvmMint` address shape;
- Cloudflare zone rules exist only as dashboard state (C §4);
- `REGION` is overloaded.

**INFERENCE:** every one of these is a data-plane redeploy to change configuration, and a region would multiply that coupling by the region count.

**FACT (F §5.1):**
- AWS "static stability" says data planes should keep serving when the control plane is impaired.
- Envoy xDS keeps the last-known configuration until the connection returns.
- Cloudflare's 2023 control-plane outage left the data plane serving.

**RECOMMENDATION:** a region never makes a synchronous call to another region's control plane on the request path. It boots from its last config bundle and serves.

---

## 3. Home region per chain

**DECISION (ADR-007).** Every chain has exactly one **home region**. The home holds everything that is authoritative or money-bearing for that chain:
- ingest (`st-ingest-{vm}` leader and standby);
- raw spool (Blob);
- canonical log (`evt/ctl/rt.{chain}`, Event Hubs; tier chosen by the Stage 2b bake-off; **Premium is required only when geo-replication for a standby home is used**, or hub/partition quotas demand it);
- `st-state` leader (plus warm standby);
- `st-sink` and the ClickHouse writer cluster;
- backfill jobs;
- execution (bots, signing, submission);
- Postgres (money, users, intents, `bot_commands`, fencing epochs);
- Kubernetes `Lease` objects for leadership in the home cluster (epochs minted from Postgres).

There is no coordination Redis anywhere (ADR-002, post-review). Home and edges both run only a disposable `redis-rt`.

Today every chain's home is Germany West Central. A chain's home may differ later (for example a chain whose sequencer or validator set is concentrated elsewhere), but the review corrected how cheap that is (C19):

- **A non-GWC home is a full home stack**, not a registry value: its own broker namespace, ClickHouse cluster + 3 Keeper, backups and restore drills, raw spool account, `st-state` leaders and on-call coverage.
- **Money and execution stay Germany-West-Central-latency-bound while Supabase is a single primary in GWC.** A chain homed in Asia would ingest near its validators but every intent write and authenticated read would cross 139–166 ms to Frankfurt (F §5.4–5.5). Moving a chain's home therefore buys ingest proximity only, unless Postgres placement is also redesigned.

### 3.1 Ingestion is not regional

**FACT:**
- Helius is at **134 % of plan** this cycle, and LaserStream is 67.9 % of credits at 15.1 TB / 30 d (D §9). Provider cost is the one cost that is linear in chains.
- Solana leader-slot share is EU-weighted: Frankfurt holds 25.9 % of leader slots and the EU ~67 %, and RTT to the validator set is ~72 ms from Frankfurt vs ~140 ms from US-East (memory `multi-region-fanout-plan`, 2026-08-31 measurement).
- A second full provider feed per region would cost ~$472/month vs ~$4.78/month of relayed derived frames (same measurement).
- **FACT (E §2.10, §3.9):** comparable systems run independent regional clusters fed by replay (Fumarole, LaserStream), not by duplicated ingestion. Fumarole's cursors do not replicate across regions.

**INFERENCE:** regional ingestion doubles the linear cost, yields worse data outside the leader geography, and makes derived state multi-writer.

**RECOMMENDATION:** never, unless a provider or region outage longer than 15 min recurs *after* multi-provider failover exists (trigger in `scaling-and-capacity-model.md`).

---

## 4. The edge region kit

An **edge region** is a stateless consumer of derived results. It is a kit applied from `regions.toml`, not a design.

| Component | Role at the edge | Source | Must NOT |
|---|---|---|---|
| `rt-relay` (a mode of `st-market` or a tiny consumer) | consumes `rt.{chain}.v1` for chains the region serves; writes into local `redis-rt` | home Event Hubs over TLS (consumer group per region) | consume `evt.{chain}` or the raw spool |
| `redis-rt` (local, independent) | bus channels + scalar hot state + TTL caches + non-money rate-limit windows | filled by `rt-relay` | replicate from home Redis; hold anything that must survive a restart |
| `st-ws-server` ×N | WS relays with `(epoch,tick)` resume | local `redis-rt` | publish to home |
| `st-market` ×N | per-chain read models, **bootstrapped from the Blob checkpoint mirror** (replicated to the edge region's storage, not a cross-region snapshot RPC to the leader), then `rt` deltas; `X-Tick` monotonic reads; per-chain `read_model_budget_bytes`; history routes proxied home through CDN-cacheable responses | local `redis-rt`, home st-market/chproxy over HTTPS | write ClickHouse; call paid RPC without a budget |
| `st-api` read-only (later, trigger-gated) | read routes (tokens, portfolio GETs, leaderboards) | Postgres read replica + **regional session/auth cache** (so `require_auth` does not cross to the Frankfurt primary per request) | run migrations at boot, leader loops, order executor, reconcilers; accept money routes |
| Config bundle cache | last-known-good registry + region config | Blob bundle | block boot on home reachability |

**Not in the kit:**
- ingest or raw spool;
- log producers;
- `st-state` leader, `st-sink`, the ClickHouse writer, Keeper;
- leader leases, Postgres writer, execution.

```mermaid
flowchart TB
  subgraph CP["GLOBAL CONTROL PLANE (git → CI → signed bundles; ops flags in Postgres)"]
    REG["chains.toml · regions.toml · placement · Cloudflare steering-as-code · flags · image SHAs"]
    BUNDLE[("config bundles (Blob, per environment)")]
    REG --> BUNDLE
  end

  subgraph CF["Cloudflare"]
    GEO["geo steering pools + health checks<br/>market.* / ws.* → nearest healthy region"]
    PIN["api.* (writes) → home only"]
  end

  subgraph HOME["HOME REGION (Germany West Central today; per chain)"]
    direction TB
    ING["st-ingest-{vm} per chain<br/>leader + standby"] --> SPOOL[("raw spool (Blob)")]
    ING --> LOG[["Event Hubs: evt.c · ctl.c · rt.c"]]
    LOG --> ST["st-state per chain"] & SINK["st-sink per chain"]
    SINK --> CH[("ClickHouse 1×2 + Keeper")]
    CH --> PROXY["chproxy"]
    ST --> RT_H[("redis-rt")]
    ST --> LOG
    RT_H --> WS_H["st-ws-server ×N"]
    ST --> MK_H["st-market ×N"]
    PROXY --> MK_H
    API_H["st-api ×N (RW)"] --> PG[("Postgres primary")]
    API_H --> LEASE["Kubernetes Lease (leadership)<br/>epochs minted in Postgres"]
    EXEC["bots / execution"] --> PG
    LOG --> EXEC
  end

  subgraph EDGE["EDGE REGION (kit; trigger-gated)"]
    direction TB
    RELAY["rt-relay (consumer group per region)"] --> RT_E[("redis-rt (independent)")]
    RT_E --> WS_E["st-ws-server ×N"]
    RT_E --> MK_E["st-market read models ×N"]
    API_E["st-api read-only (later)"] --> PGR[("Postgres read replica (later)")]
  end

  subgraph STANDBY["STANDBY HOME (per chain; trigger-gated)"]
    SB_ST["st-state warm (from log)"]
    SB_SP[("raw spool replica")]
    SB_EH[["Event Hubs geo-replica (not readable)"]]
    SB_ING["st-ingest (cold, no provider session)"]
  end

  LOG -. "rt.c only: derived frames ~0.4–1.2 MB/s per Solana-class chain" .-> RELAY
  MK_E -. "history: HTTPS, CDN-cacheable" .-> MK_H
  ST -. "checkpoint mirror (Blob, replicated) for bootstrap" .-> MK_E
  API_E -. "writes proxied home" .-> API_H
  LOG -. "Event Hubs geo-replication" .-> SB_EH
  SPOOL -. "Blob object replication" .-> SB_SP
  BUNDLE -.-> HOME & EDGE & STANDBY
  USERS(["users"]) --> GEO
  USERS --> PIN
  GEO --> WS_H & MK_H & WS_E & MK_E
  PIN --> API_H
```

---

## 5. How users are routed and how requests find regional data

1. **Hostnames (ADR-008).**
   - `market.*` (read API, chain in path);
   - `ws.*` (WS: `/ws` sessions, `/pulse` board plane);
   - `api.*` (st-api: auth, money, bots, user state);
   - `img.*`/CDN (static media).
2. **Steering.**
   - Cloudflare Load Balancing geo steering (country/region steering is available on all plans; PoP steering is Enterprise, F §5.3) with health checks per pool.
   - `market.*` and `ws.*` resolve to the nearest healthy region that **serves the requested chain** (`regions.toml`); pools fail over in order.
   - `api.*` is pinned to home.
3. **Writes are pinned home.**
   - Money, bot, order, auth and admin routes are never served at an edge.
   - Before an edge st-api exists, `api.*` is simply home-only.
   - After it exists, the edge st-api proxies non-GET routes home with explicit `Via`/idempotency-key propagation.
   - **FACT (E §1.1):** Axiom separates regional WS clusters (`cluster-gcp-*`) from a separate write host (`tx.axiomext.net`, bare EC2 in `ap-southeast-1`, no CDN), and region selection changes only the WS hostname.
   - **INFERENCE:** the same split (regional reads/WS, pinned writes) is the category norm.
4. **Live data is regional.**
   - A board or terminal request at an edge is answered from the local `st-market` read model; WS frames come from the local `redis-rt`.
   - Freshness is `home publish lag + rt consumer lag + WAN RTT`, exposed per chain per region (`observability.md`).
5. **History is proxied, then cached.**
   - Candles, trades pages and holder history at an edge are served by edge st-market, which calls home st-market/chproxy over HTTPS.
   - Settled windows carry `s-maxage` so Cloudflare serves repeats from cache.
   - A regional ClickHouse read cluster is trigger-gated (§11).
6. **Resume, not session stickiness.**
   - WS clients reconnect on region failover and resume by `(epoch, tick)` / last sequence, with a snapshot on gap.
   - **FACT (F §5.3):** Cloudflare can drop WebSockets during its own deploys and closes idle connections, so reconnect must already be routine.
   - Per-chain epochs come from the home `st-state`, so an edge read model and a home read model agree on `(epoch, tick)`.
7. **Frontend.** The chain comes from the route (`/{chain}/terminal/{token}`) and `/chains`. The region is invisible to the FE (steering happens at DNS/anycast). No user-selectable region until geo steering is measured insufficient.

---

## 6. What crosses regions, what is authoritative, what never crosses

### 6.1 Authoritative (home only)

| Data | Store | Why it cannot be regional |
|---|---|---|
| Canonical events and height markers | Event Hubs (home) | single minter of identity and finality (ADR-014) |
| Raw spool | Blob (home) | our L0 copy |
| Derived state (leader) | `st-state` (home) | single writer per chain, fenced epoch |
| History (writer) | ClickHouse (home) | Keeper cannot span > ~20 ms RTT (F §1.1) |
| Money, users, intents, bots | Postgres primary (home) | single writer; double-execution otherwise |
| Leadership, fencing epochs, bot command queue | Kubernetes `Lease` (home cluster) + Postgres (home) | epochs must be strictly monotonic; one command writer |

### 6.2 Replicated between regions

| Data | Direction | Mechanism | Consistency |
|---|---|---|---|
| Derived frames (`rt.{chain}`: board ticks/snapshots, room frames, scalar price/state updates) | home → each edge serving the chain | edge consumer group on home Event Hubs over TLS | eventually consistent, ordered per key, gap → snapshot |
| Read-model bootstrap | home → edge | checkpoint mirror in Blob, replicated to the edge region (ADR-011); **bytes per pod boot must be budgeted** (Solana read model size is unmeasured; it is bounded by `read_model_budget_bytes`) | point-in-time + deltas |
| Config bundles | control plane → all | Blob, signed, versioned | eventual, last-known-good |
| Canonical log | home → standby home only | Event Hubs geo-replication (**requires Premium**; async or sync; offsets replicated for Kafka; F §2.4) | secondary not readable until promotion |
| Raw spool | home → standby home only | Blob object replication | async |
| State checkpoints | home → standby home | Blob mirror | hourly |
| Postgres | home → read replica (later) | Supabase read replica | async; **GET-only via REST; Auth, Storage, Realtime stay on the primary** (F §5.4) |
| Static/media | global | Cloudflare CDN | TTL |

### 6.3 Never crosses regions

- **The raw provider firehose.** Solana's subscribed stream is 5.83 MB/s (D §9); replicating it buys nothing (§8).
- **The canonical event log to edges.** Edges consume `rt.{chain}` only.
- **Money writes and coordination:** intents, idempotency, `bot_commands`, leases, epochs, recon budgets (all Postgres or Kubernetes `Lease`, home only).
- **Redis replication of any kind.** Edge `redis-rt` is independent (ADR-002).
- **ClickHouse replication or Keeper membership.**
- **Postgres writes from edges.** Edges proxy to home.
- **Provider credentials or sessions.** Edges hold no provider keys.

---

## 7. Regional failure behaviour

| Event | Users in that region | Users elsewhere | Truth / money | Recovery |
|---|---|---|---|---|
| **Edge region down** | Cloudflare health checks fail over pools to the next region (home); WS reconnects and resumes; RTT rises to home's | unaffected | unaffected | re-steer back after health passes; read models rebuild from snapshot + `rt` |
| **Edge ↔ home partition** | edge health check on `rt` freshness (consumer lag > threshold) marks the pool unhealthy → users steered home; if steering is also impaired, edge serves **STALE-marked** frames (static stability) and history routes 503 | unaffected | unaffected (edges hold none) | on heal, consumer resumes from its committed position; gap → snapshot |
| **Home region down** (no standby) | every region: that chain's live data STALE, writes 503 | same | no double execution (single writer is down); raw spool + log durable in Blob / Event Hubs (AZ-redundant) survive zone failures, not region loss | wait for region; then ingest resumes from providers' replay window + spool; state from checkpoint + log |
| **Home region down** (standby home exists) | **degraded read-only service ≤ 30 min** after promotion starts (live boards from warm `st-state`, history unavailable until ClickHouse restore, which takes hours for ~300 GiB) | same | promotion runbook (§10) with a new Postgres-minted epoch; **trading resumes only after Supabase promotion, whose feasibility and RTO are UNVERIFIED** | fail back is the same runbook in reverse |
| **Control plane down** (GitHub, CI, ops box) | none | none | none | data planes run on last-known-good bundles; config changes wait |
| **Cloudflare incident** | depends on scope; Cloudflare is the single global edge | same | none | out of our control; documented risk (§12) |
| **Clock skew across regions** | none for reads | — | `botcmd` wall-clock `seq` fence breaks under skew (C §6), which is why bot control never runs outside home | — |

---

## 8. Cross-region traffic volumes and cost (DERIVED)

**Inputs (FACT):**
- Board plane out of the indexer: **54.1 KB/s** (D §6.2).
- ft-1 Solana tee copy, per-channel rates from a 10 s sample (D §3; CSV-escaped lengths overstate binary payloads such as msgpack): `pulse:events` ~400 KB/s, `signals:trades` ~670 KB/s, `room:events` ~51 KB/s, `board:pulse` ~56 KB/s, `price:updates` ~19 KB/s.
- `robinhood:pulse:events`: **~34 KB/s** (D §3, ft-1).
- Solana subscribed firehose: **5.83 MB/s** (D §9).
- Azure inter-region transfer (F §5.6): $0.02/GB within Europe or North America, **$0.05/GB from Europe to other continents**, **$0.08/GB from Asia to anywhere**. Inter-AZ is free.
- Internet egress from Europe: $0.087/GB after the first 100 GB.

**Sizing after review (C18).** Rev 2 first sized `rt` at 50–150 KB/s per chain by counting only the board plane. An edge read model also needs card, room, trade-tape, price and signal deltas. Using the ft-1 channel rates, a **Solana-class chain's `rt` payload is ~0.4–1.2 MB/s** (low end: board + rooms + card deltas after conflation; high end: every channel as published today, including CSV inflation). A class-C chain today is ~35 KB/s. `signals:trades` is not needed at edges (bots run at home), which is one reason the low end is realistic. One month is 730 h = 2,628,000 s.

| Stream to one edge region | Rate | GB/month (DERIVED) | EU→EU ($0.02) | EU→US ($0.05) | Asia origin ($0.08) |
|---|---|---|---|---|---|
| `rt.solana`, low | 0.4 MB/s | 0.4 × 2,628,000 / 1,000 = **1,051 GB** | $21 | **$53** | $84 |
| `rt.solana`, high | 1.2 MB/s | **3,154 GB** | $63 | **$158** | **$252** |
| `rt.robinhood` (class C) | 34 KB/s | **89 GB** | $1.79 | $4.47 | $7.15 |
| Read-model bootstrap per edge pod boot | unmeasured; bounded by `read_model_budget_bytes` (e.g. 2 GB) | 2 GB × boots/month (e.g. 60 = 120 GB) | $2 | $6 | $10 |
| **Raw Solana firehose (not done)** | 5.83 MB/s | **15,321 GB** | $306 | **$766** | $1,226 |
| Canonical log to standby home (EU, Event Hubs geo-replication at its $0.09/GB zone-1 meter, F §2.4) | 0.2–0.5 MB/s | 526–1,314 GB | — | — | $47–118 transfer, **plus Premium PUs in both regions (~$975 each)** |
| Raw spool to standby home (EU), compressed | ~157 GB/day (504 GB/day ÷ ~3.2, ADR-013) | 4,710 GB | **$94** | $236 | — |

**Range:** ~**$50–250/month per Solana-class chain per edge region** (DERIVED: 0.4 MB/s × 2.63 M s ≈ 1.05 TB × $0.05 ≈ $53; 1.2 MB/s × 2.63 M s ≈ 3.15 TB × $0.08 ≈ $252), plus a few dollars per class-C chain and per-boot bootstrap bytes. An edge in the US serving Solana plus five class-C chains is ≈ $53–158 + 5 × $4.47 ≈ **$75–180/month**.

**INFERENCE:** the cross-region data cost of an edge is still small relative to its compute. The real costs are:
1. the kit's compute (ws + st-market pods + Redis, a few hundred dollars per month);
2. **client egress, which regions move but do not reduce.** 3.39 MB/s today ≈ 8.9 TB/month ≈ $770/month at $0.087/GB. At 1,000 sessions and today's ~100 KB/s per session it would be ~100 MB/s ≈ 263 TB/month ≈ $22.9 k/month. Per-session bytes and a per-key fan-out index change that slope. A CDN/edge WS fan-out ("broadcast shards") might change it further, but it is **undesigned**. It is now a research item gated at > 10 k concurrent sessions, not a named prerequisite.

---

## 9. Latency (Azure P50 RTT, 30 days to 2026-07-30, F §5.5)

| from \ to | West Europe | East US | East US 2 | Central India | Southeast Asia |
|---|---|---|---|---|---|
| **Germany West Central** | 11 | **94** | 93 | **139** | **166** |
| East US | 83 | — | 8 | 198 | 224 |
| Central India | 139 | 201 | 204 | — | 53 |
| Southeast Asia | 169 | 224 | 228 | 53 | — |

**INFERENCE:**
- An India or Southeast Asia user pays 139–166 ms RTT per round trip to Frankfurt. An edge in Southeast Asia brings WS/board RTT to single-digit to ~50 ms for that population.
- Writes still pay the Frankfurt RTT, and submission proximity matters to the leader or sequencer, not to the user.
- Frankfurt↔US-East at 94 ms is far outside Keeper's ≤ 20 ms guidance (F §1.1), so no stretched ClickHouse is possible.

---

## 10. Standby home (HA; trigger-gated)

**Purpose:** survive the loss of the home region for a chain, not serve users closer.

**Design:**
- **Region:** same continent (e.g. West Europe / North Europe; 11–26 ms from Germany West Central). Same-continent secondaries are Event Hubs' recommendation and keep geo-replication cheap.
- **Kit:** the edge kit **plus**:
  - Event Hubs geo-replica of `evt/ctl/rt.{chain}` (not readable until promotion);
  - Blob object replication of the raw spool;
  - hourly `st-state` checkpoint mirror;
  - `st-ingest-{vm}` deployed **cold** (no provider session, no credits);
  - `st-state` warm from the checkpoint mirror;
  - ClickHouse restore target (backups already in a separate storage account, ADR-005);
  - Supabase failover plan (provider-dependent; **UNVERIFIED** whether Supabase read replicas can be promoted at all; verify before relying on it).
  - A **full home stack** in that region: broker namespace (Premium for geo-replication), ClickHouse cluster + Keeper as restore target, Kubernetes cluster with its own `Lease` objects.
- **RTO is split:** degraded read service (live boards from warm `st-state`, WS, `st-market` read models) ≤ 30 min; history reads after ClickHouse restore (hours for ~300 GiB); **trading RTO = Supabase promotion** (UNVERIFIED).
- **Promotion runbook** (drilled on the testing cluster before it is relied on):
  1. Declare: home unhealthy > N min, confirmed by independent probes (Cloudflare health checks, provider reachability from standby).
  2. **Fence:** acquire Kubernetes `Lease` objects in the standby cluster and mint new epochs from the (promoted) Postgres sequence, recording a handover cursor per chain in `ctl.{chain}`. Old-home producers are fenced even if they come back: consumers discard their lower-epoch events for cursors beyond the handover cursor, per partition. Until Postgres is promoted, the standby runs read-only on its last epochs and does not publish new state.
  3. Promote the Event Hubs secondary (customer-initiated promotion "typically completes in under two minutes", F §2.4). Async mode may lose ≤ max-lag; that loss is recovered from the raw spool replica and provider replay.
  4. Start `st-ingest` with provider sessions; set the resume cursor = max(last replicated canonical cursor, spool high-water mark); close gaps from provider replay (LaserStream ~24 h) and RPC backfill.
  5. `st-state` replays from its mirrored checkpoint to the log head, then takes the publishing lease.
  6. `st-sink` resumes into the restored or standby ClickHouse from its cursor. ClickHouse `ingest_checkpoints` travel with the backup.
  7. Re-point money: Postgres failover confirmed → st-api RW and execution start (intents, idempotency and `bot_commands` come with Postgres; nothing to rebuild in Redis).
  8. Steering: home pool marked down; standby becomes home in `regions.toml` (control-plane change, pushed).
  9. Failback: the same runbook in reverse after the old home is rebuilt from the new home's log and spool.

---

## 11. Prerequisites and triggers

**Prerequisites before any edge region (all must hold):**

| # | Prerequisite | Why | Evidence |
|---|---|---|---|
| 1 | Origin TLS on every public hostname (Full (strict) SSL, origin certs) | the Cloudflare→origin leg carries JWTs, signed transactions and WS frames in plaintext today; longer paths make it worse | C §4, risk 2 |
| 2 | `st-market` (Stage 1.7) replaces st-indexerd HTTP and evm-api; read models bootstrappable from the Blob checkpoint mirror + `rt`, with `X-Tick` monotonic reads and a pod ready-time ≤ 30 s | the singleton indexer HTTP is the blocker for regional reads | C §7a, ADR-008 |
| 3 | `st-state` publishes `rt.{chain}` with per-chain `(epoch,tick)` | edges consume derived frames only | ADR-007 |
| 4 | st-api read/write split: no `run_migrations` on non-home replicas, no leader/background loops, `require_auth` with a **regional** session cache (the home session cache ships in Stage 0.9; today auth hits Postgres on **every** authenticated request) | Supabase replicas are GET-only and auth stays on the primary | C §1.1, §7a; F §5.4 |
| 5 | Per-session egress at target (≤ 18 KB/s) and a per-key fan-out index (CDN/edge WS fan-out is a research item at > 10 k sessions, not a prerequisite) | a region moves egress, it does not reduce it | D §8; `scaling-and-capacity-model.md` §5 |
| 6 | `REGION` renamed to `BOT_SHARD` everywhere | a geographic `REGION` would silently re-route `botcmd:{region}` | C §4 |
| 7 | Steering and cache rules as code; ws Origin checks, per-IP caps and `/metrics` off the public port | the edge multiplies exposure | C §4, §8 |
| 8 | Kit rehearsed on the testing cluster as a fake region: mirror lag, snapshot parity, synthetic RTT, evacuation drill | a kit that has never been applied is a design, not a kit | — |

**Constraints that shaped these choices (FACT):**
- **Azure Front Door is unfit for the WS tier:** connections last at most 2 h, idle timeout 5 min, **3,000 concurrent global connections per profile**, and config changes take up to 15 min to propagate (F §5.3). Cloudflare stays the global edge.
- **Supabase read replicas** serve only REST `GET` and replicate asynchronously; Auth, Storage and Realtime cannot use them (F §5.4).
- **Cloudflare WebSockets** can be terminated during Cloudflare deploys (F §5.3). Resume is mandatory.
- **Event Hubs geo-replication secondaries are not readable** (F §2.4). They are for DR, not for edge fan-out; edges read the home namespace.

**Triggers (from `scaling-and-capacity-model.md` §9):**

| Step | Trigger |
|---|---|
| First edge region | prerequisites 1–8 met **and** non-EU p75 time-to-first-board > 300 ms sustained 7 d, **or** a non-EU cohort exceeds ~25 % of sessions |
| Read-only st-api at an edge | edge region live **and** p75 of authenticated read routes from that region > 400 ms |
| Regional ClickHouse read cluster (independent, own sink consumer group) | edge history routes > 30 % of that region's st-market latency budget after CDN caching, **or** proxy traffic > 1 MB/s sustained |
| Standby home for a chain | any home-region incident > 30 min, **or** a business SLO requiring RTO < 1 h for that chain |
| Move a chain's home | the chain's sequencer or validator geography gives ≥ 50 ms better ingest RTT elsewhere **and** its user base is there |
| Regional ingestion | provider/region outage > 15 min recurs **after** multi-provider failover exists |

---

## 12. Competitor and industry patterns

| Source | FACT | INFERENCE for us |
|---|---|---|
| Axiom (E §1.1) | `api.axiom.trade` serves `uWebSockets/20`; 9 `cluster-gcp-*` WS regions; `tx.axiomext.net` is bare EC2 in `ap-southeast-1` with no CDN; per-chain fleets including `robinhood-api1..4`; the job post names Rust, Postgres, Redis, Kafka and ClickHouse, Geyser/gRPC ingest, WS fan-out | regional WS plus a pinned write path is the category model; our technology set matches theirs; the difference is operating model, not stack |
| GMGN (E §1.2) | claims "multi-region deployment, millisecond response"; Envoy ingress behind Cloudflare | no primary architecture disclosure; do not copy |
| Triton Fumarole (E §2.10) | "independent regional clusters" (Amsterdam, New York); slot offsets "do not replicate across regions" | regions are independent; failover resumes by chain cursor, not by broker offset (ADR-014) |
| Helius LaserStream (E §2.9) | 9 regional endpoints; replay by slot | ingest from the endpoint nearest the chain's leaders, not the user |
| Chainlink Data Streams (E §2.12) | "active-active multi-site deployment" behind a global load balancer; WebSockets reconnect, REST retries | client resume is part of the contract, not an exception |
| Cross-cutting (E §3.9) | multi-region = region-local stateful clusters + client-side failover; no cross-region consensus | matches ADR-007 |

---

## 13. Deployment management

- **Region kit is generated, never hand-written.** `regions.toml` declares regions (Azure region, cluster, pools), which chains each region serves, steering pool membership, and capacity (replica floors). CI renders manifests per region from the same templates as home, differing only in values. A drift check (the `k8s-drift-check.yml` pattern) runs per region and fails on hand edits.
- **One image, all regions.** Regions deploy the same SHAs; rollouts go canary (testing cluster fake region) → edge regions → home, because edges are stateless and fail over to home.
- **Configuration propagation (ADR-016).**
  - Bundle version is visible as a metric per pod.
  - Chain facts that change data semantics (decoders, finality depth) apply only on restart with a recorded version.
  - Runtime flags propagate from home Postgres via a pushed read-through cache; edges never need Postgres to boot.
- **Secrets.** Per region, workload identity to Key Vault. Edges receive only: `rt` consumer credentials (read-only, per region), JWT verification material, CDN/Blob read credentials. No provider keys, no Postgres writer credentials, no `redis-coord` credentials.
- **Observability per region:** freshness per chain per region (`home publish → rt consumer → ws frame`), consumer lag in time, steering health, egress per session (`observability.md`).

---

## 14. Adding a region: the repeatable checklist

1. Add the region to `regions.toml` (Azure region, cluster, served chains, steering pool, capacity floors); CI validates.
2. Provision the cluster from the same IaC module (node pools: app; no data pools).
3. Create per-region identities: `rt` consumer group per served chain (read-only SAS/Entra), Key Vault access, Blob read on config bundles and checkpoint mirror.
4. CI renders and applies the kit: `rt-relay`, `redis-rt`, `st-ws-server`, `st-market` (+ read-only `st-api` only if its trigger fired).
5. Warm-up gate: for every served chain, `rt` consumer lag < 1 s, read-model snapshot parity against home (`(epoch,tick)` equal within N ticks), synthetic WS resume and history-proxy checks pass.
6. Add the pool to Cloudflare steering (as code) at weight 0; run synthetic RTT from target countries.
7. Ramp steering weight; watch freshness SLO per chain per region, error rate, egress per session.
8. Evacuation drill: mark the pool down; confirm users land on the next region with resume and no error spike.
9. Record in the region runbook: owner, SLOs, drill date.

If any step needs a code change rather than a registry value or a template parameter, that is a platform defect to fix before the region ships.
