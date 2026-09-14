# Data flow — diagram atlas (rev 2)

*Revision 2, 2026-09-14. All ten required diagrams live in this one file. Topical documents embed their own copies.*

| # | Diagram | Section |
|---|---|---|
| 1 | Current architecture | `current-state-analysis.md` §1.3, reproduced as §1 here |
| 2 | Current end-to-end data flow | §2 |
| 3 | Target architecture | §3 |
| 4 | Multi-chain | §4 |
| 5 | Multi-region | §5 |
| 6 | Ingestion pipeline | §6 |
| 7 | Data lifecycle | §7 |
| 8 | Query path | §8 |
| 9 | Failure and recovery | §9 |
| 10 | Robinhood migration path | §10 |

Current-state diagrams (1–2) cite research files A–D. Target diagrams (3–10) follow `target-architecture.md` and `adr/`. Migration stages follow `migration-plan.md`.

---

## 1. Current architecture

See `current-state-analysis.md` §1.3. In brief:
- **Production:** one Frankfurt AKS cluster.
  - The singleton indexer and Redis share the `dataarm8` node.
  - ClickHouse is a single node with no backups.
  - st-api and st-ws-server run on `apparm`.
  - Cloudflare connects to the origins over plaintext.
- **ft-1:** a Solana copy fed by the prod→staging tee, plus a separate EVM stack (evm-indexer, evm-api, clickhouse-evm) on one node.
  - Both lanes share the tenant Redis and st-ws-server.
  - The image is built from the **robinhood branch**, which has diverged from prod.

---

## 2. Current end-to-end data flow

**Caption:** how a trade travels from the chain to a browser today, on Solana (prod `[main]`) and Robinhood (ft-1 `[rh]`). Every edge carries the function that performs it and what it does under pressure: **BLOCK** stalls upstream, **DROP** loses silently or counted, **RETAIN** buffers without bound, **HANG** waits forever for lack of a timeout.

```mermaid
flowchart TB
  subgraph SOL["Solana · prod main"]
    LS["Helius LaserStream fra<br/>processed · uncompressed"]
    RSO["laser::run_stream_once<br/>SDK hides ~20 min retries"]
    TAP["TeeBroadcast::tap<br/>broadcast 16,384 · overwrite"]
    LANES["RouterSink::route_update → 4 lanes<br/>mpsc 4,096 · BLOCK socket"]
    HND["make_stream_a_handler<br/>parse_* 15 venues"]
    REG["TokenRegistry::handle_trade<br/>RAM · no dedupe · no un-apply"]
    CHQ["ch_tx.try_send<br/>mpsc 100,000 · DROP → watermark regress"]
    WL["writer_loop ×1 · 22 kinds<br/>5,000 rows/1 s · retry 1/4/16 s then DROP → gap_heal"]
    PCH[("pulse.trades RMT<br/>ORDER BY slot,signature,event_index<br/>+ additive MVs")]
    RB["redis_bridge ≤128<br/>publish error → batch DROP"]
    BP["BoardPublisher 100 ms<br/>Lua fence · PG epoch"]
    RMB["RoomManager → room_bridge<br/>egress 8,192 try_send DROP"]
    SIG["signals_bridge<br/>broadcast 4,096 Lagged DROP"]
    SNAP["snapshot task 1 s<br/>HSET registry:snapshot"]
    HTTP["axum :8082 · 26 routes<br/>binds after lock+hydrate+DDL"]
    TEE["tee :50052 → staging → ft-*<br/>plaintext · no replay · per-sink DROP"]
  end

  subgraph RH["Robinhood · ft-1 robinhood branch"]
    ALC["Alchemy one key<br/>WSS logs+heads+Transfer · HTTP getLogs"]
    SOCK["transport socket task<br/>mpsc 65,536 · DROP newest"]
    WALK["Indexer::scan getLogs @head-8<br/>HANG no timeout · block_hash dropped"]
    OBS["observe → parse_pons_log<br/>removed:true ignored"]
    STAGE["EvmWriter::stage<br/>insert-once key block,log_index"]
    CMT["commit_scan / commit_live_fast<br/>buffer RETAIN unbounded"]
    ECH[("pulse_evm.* RMT ver<br/>holders 392 M rows/day")]
    PUB["Publisher mpsc 4,096 DROP<br/>→ bridge ≤128"]
    WANTR["WantedReader ZREVRANGEBYSCORE<br/>inline on main loop · HANG"]
    EAPI["evm-api 17 routes<br/>CORS Any · no auth · ZADD wanted"]
  end

  subgraph BUS["Redis · single instance per environment"]
    C1(["pulse:events"])
    C2(["board:pulse"])
    C3(["room:events"])
    C4(["signals:trades"])
    K1[["registry:snapshot 820 MB<br/>+ ledger 239 MB"]]
    C5(["robinhood:pulse:events"])
    Z1[["robinhood:holders:wanted"]]
  end

  subgraph CONS["Consumers"]
    WS["st-ws-server<br/>ring 15 s · client buffer 256 · slow → 4008"]
    API["st-api<br/>price_publisher · HMGET snapshot · CH reads"]
    BOT["st-botd<br/>signals → broadcast 4,096"]
    FE(["Browser"])
  end

  LS --> RSO --> TAP --> TEE
  RSO --> LANES --> HND --> REG
  HND --> CHQ --> WL --> PCH
  REG --> RB --> C1
  REG --> BP --> C2
  REG --> RMB --> C3
  REG --> SIG --> C4
  REG --> SNAP --> K1
  REG --> HTTP
  PCH --> HTTP
  C1 & C2 & C3 --> WS
  C1 --> API
  K1 --> API
  PCH --> API
  C4 --> BOT

  ALC --> SOCK --> OBS
  ALC --> WALK --> OBS --> STAGE --> CMT --> ECH
  STAGE --> PUB --> C5 --> WS
  Z1 --> WANTR --> WALK
  EAPI --> Z1
  ECH --> EAPI

  WS --> FE
  HTTP -- "VITE_PULSE_HTTP_URL" --> FE
  EAPI -- "VITE_HOOD_API_BASE_URL · chain = 0x address shape" --> FE
  API --> FE
```

**How to read it.**
- **Solana (upper block):** one process owns the whole path from socket to browser. The fold happens **before** anything durable exists. ClickHouse and Redis are side effects of the fold, not stages after a boundary.
- **Robinhood (lower block):** the same shape. It is one sequential task, and three of its awaits have no timeout.
- **Redis:** appears on the path to every live frame and to the fold's checkpoint, but **never on the path to ClickHouse**.
- **Under load:** the first failures are the DROP and HANG edges, not the Redis box.
- **Missing boundary:** no edge in this graph is replayable. Anything lost on a DROP edge is gone from RAM and the bus, and only ClickHouse is healed later by RPC walks (B §5.2).

---

## 3. Target architecture

**Caption:** the architecture of record (`target-architecture.md` §3).
- A global control plane is pushed to regions.
- Each chain has a home region, where ingestion, the raw spool, the canonical log, state, the sink, ClickHouse and money live.
- Edge regions consume derived frames only.

```mermaid
flowchart TB
  subgraph CP["GLOBAL CONTROL PLANE · git + ops · pushed, cached last-known-good"]
    REGY["chains.toml · regions.toml<br/>venues · finality · providers · placement"]
    GEN["CI: validate → generated manifests<br/>signed config bundle per env"]
    FLAGS["runtime flags · tenancy · auth issuers<br/>Cloudflare config as code"]
    REGY --> GEN
  end

  subgraph HOME["HOME REGION · Germany West Central for all chains today"]
    subgraph INGP["Ingest plane · one set per chain"]
      ING["st-ingest-svm / st-ingest-evm CHAIN=c<br/>leader + cold standby · K8s Lease"]
      RAW[("raw spool · Blob<br/>raw/c/… height bundles")]
      LOG[["canonical log · Kafka protocol<br/>Event Hubs · tier by bake-off<br/>evt.c.v1 · ctl.c.v1 · rt.c.v1 · dlq.c.v1"]]
      ING --> RAW
      ING --> LOG
    end
    subgraph PROC["Derivation plane · per chain"]
      ST["st-state c<br/>leader + warm standby<br/>checkpoint PVC + Blob"]
      SK["st-sink c<br/>confirmed view only"]
    end
    subgraph STORE["Storage plane"]
      CH[("ClickHouse home cluster<br/>1 shard × 2 replicas + 3 Keeper<br/>pulse · pulse_evm")]
      CHP["chproxy<br/>per-workload users"]
      PG[("Postgres · Supabase<br/>money · users · intents · control cursors<br/>fencing epochs · bot_commands queue")]
      BK[("Backups · separate Blob account")]
    end
    subgraph RTP["Real-time and serving plane"]
      RRT[("redis-rt · disposable<br/>bus · caches · interest sets")]
      KL["Kubernetes Lease<br/>leadership per component per chain"]
      MK["st-market ×N<br/>replicated read models"]
      WS["st-ws-server ×N"]
      API["st-api ×N<br/>users · money · bots"]
    end
    EXE["execution: bots · signing · submission"]
    LOG --> ST & SK & EXE
    SK --> CH --> BK
    CHP --> CH
    ST --> RRT --> WS
    ST --> MK
    MK --> CHP
    API --> CHP
    API --> PG
    ST -. "lease" .-> KL
    EXE --> PG
  end

  subgraph EDGE["EDGE REGION KIT · trigger-gated"]
    ERT["rt.c consumer"] --> ERRT[("local redis-rt")] --> EWS["st-ws-server ×N"]
    ERT --> EMK["st-market read models<br/>bootstrap from Blob checkpoint mirror"]
    EAPI["st-api read-only · later"]
  end

  LOG -. "rt.c derived frames · ~0.4–1.2 MB/s per Solana-class chain" .-> ERT
  EMK -. "history reads proxied home · CDN cacheable" .-> MK
  EAPI -. "writes proxied home" .-> API
  CP -. "config bundle" .-> HOME & EDGE
  USERS(["Users"]) --> CFLB["Cloudflare · geo steering on read/ws hosts<br/>writes pinned home"]
  CFLB --> MK & WS & API & EWS & EMK
```

**How to read it.**
- Solid arrows are in-region data flow; dotted arrows cross a boundary (region or control plane).
- Only three things cross regions: derived frames, proxied reads and writes, and configuration.
- The canonical log sits **between** ingestion and every consumer. Nothing downstream talks to a provider.
- Redis appears once, as disposable `redis-rt` (bus, caches, interest sets). Leadership is a Kubernetes `Lease`; epochs, intents and bot commands are Postgres rows (ADR-002, post-review).
- ClickHouse receives only the sink's confirmed view.

---

## 4. Multi-chain

**Caption:** how N chains become instances of one platform (ADR-006).
- The registry is the only place a chain is named.
- Each chain gets its own processes and topics.
- Consumers, stores and serving are shared and keyed by `chain`.

```mermaid
flowchart LR
  subgraph REG["Chain registry · chains.toml"]
    RS["solana · SVM · slot finality<br/>venues: 15 · providers: LaserStream + 2nd"]
    RR["robinhood · EVM Orbit · depth + L1 posting<br/>venues: pons · providers: sequencer feed + Alchemy"]
    RB["base · EVM OP Stack · flashblock/L2/L1<br/>venues: … · providers: …"]
    RN["chain N …"]
  end

  subgraph VM["One binary per VM family · one process per chain"]
    ISVM["st-ingest-svm CHAIN=solana<br/>dedicated nodes"]
    IEVM1["st-ingest-evm CHAIN=robinhood<br/>decoder plugin: pons"]
    IEVM2["st-ingest-evm CHAIN=base<br/>decoder plugins: …"]
  end

  subgraph TOPICS["Per-chain topics · same broker"]
    TS[["evt/ctl/rt.solana.v1"]]
    TR[["evt/ctl/rt.robinhood.v1"]]
    TB[["evt/ctl/rt.base.v1"]]
  end

  subgraph AGN["Chain-agnostic binaries · instance per chain"]
    STS["st-state solana"]
    STR["st-state robinhood"]
    STB["st-state base"]
    SKS["st-sink solana"]
    SKR["st-sink robinhood"]
    SKB["st-sink base"]
  end

  subgraph SHARED["Shared, keyed by chain"]
    CHS[("ClickHouse db pulse · chain first in keys")]
    CHE[("ClickHouse db pulse_evm · chain first in keys")]
    RRT[("redis-rt · channels chain:*")]
    MK["st-market · /chain/…"]
    WS["st-ws-server · rooms chain:token"]
    FE(["FE · /chains registry · /terminal/chain/token"])
  end

  RS --> ISVM --> TS
  RR --> IEVM1 --> TR
  RB --> IEVM2 --> TB
  TS --> STS & SKS
  TR --> STR & SKR
  TB --> STB & SKB
  SKS --> CHS
  SKR & SKB --> CHE
  STS & STR & STB --> RRT --> WS --> FE
  STS & STR & STB --> MK --> FE
  MK --> CHS & CHE
```

**How to read it.** Reading left to right:
1. **Registry column:** chain-specific configuration.
2. **VM-family binaries:** chain-specific code lives only in decoder plugins and finality modules.
3. **Topics:** isolation units.
4. **Chain-agnostic binaries:** one instance per chain, so a crash or backlog is contained.
5. **Shared layer:** the stores and servers every chain reuses.

Adding Base is the third row: a registry entry, decoders, and three instances. No other box changes. Solana keeps its own adapter implementation and database but emits the same contract (Coinbase's Solana carve-out, E §2.2).

---

## 5. Multi-region

**Caption:** home versus edge (ADR-007). It shows what crosses regions, what never does, where writes go, and how configuration propagates.

```mermaid
flowchart LR
  subgraph HOME["HOME · Germany West Central"]
    direction TB
    H_ING["ingest · raw spool · canonical log"]
    H_ST["st-state leaders"]
    H_CH[("ClickHouse writer cluster")]
    H_PG[("Postgres primary · money")]
    H_RC["K8s Lease · epochs + bot_commands in Postgres"]
    H_API["st-api RW · execution"]
    H_MK["st-market · st-ws · redis-rt"]
    H_ING --> H_ST --> H_MK
    H_ING --> H_CH
    H_API --> H_PG
    H_RC --> H_PG
  end

  subgraph US["EDGE · e.g. US East"]
    direction TB
    U_RT["rt.chain consumer"] --> U_R[("redis-rt local")] --> U_WS["st-ws-server"]
    U_RT --> U_MK["st-market read models"]
    U_API["st-api read-only · later<br/>PG read replica + regional session cache"]
  end

  subgraph AS["EDGE · e.g. Southeast Asia"]
    direction TB
    A_RT["rt.chain consumer"] --> A_R[("redis-rt local")] --> A_WS["st-ws-server"]
    A_RT --> A_MK["st-market read models"]
  end

  subgraph STBY["STANDBY HOME · trigger-gated"]
    S_ALL["full home stack · warm st-state from log · raw spool replica<br/>Event Hubs Premium geo-replication · promotion runbook<br/>read RTO ≤ 30 min · trading RTO = Supabase promotion"]
  end

  CPL["control plane bundle<br/>chains · regions · flags"] -. "push, last-known-good" .-> HOME & US & AS & STBY

  H_ING -. "rt.chain only · ~0.4–1.2 MB/s per Solana-class chain<br/>~$50–250/month per chain per region" .-> U_RT & A_RT
  U_MK -. "history reads · CDN cacheable" .-> H_MK
  A_MK -. "history reads" .-> H_MK
  U_API -. "all writes proxied" .-> H_API
  H_ING -. "geo-replication + spool copy" .-> S_ALL

  USER_US(["US user"]) --> CF["Cloudflare geo steering<br/>read+ws hosts regional · api-write host home"]
  USER_AS(["Asia user"]) --> CF
  CF --> U_WS & U_MK & A_WS & A_MK
  CF -- "writes, auth, trading" --> H_API
```

**How to read it.**
- **What crosses regions:** derived frames (`rt.{chain}`), history reads that miss the CDN, and every write (always home).
- **Configuration:** pushed from the control plane; regions run on last-known-good if it is unreachable.
- **What never crosses:** the raw firehose (5.8 MB/s for Solana), the canonical event log (to edges), Redis replication, Keeper traffic, leases and money state.
- **Region failure:**
  - An edge region dying is handled by re-steering users.
  - A home region dying takes its chains STALE everywhere until the standby home is promoted; a standby home is a full home stack, and trading returns only when Supabase is promoted (UNVERIFIED).
  - Money has one writer at all times.

---

## 6. Ingestion pipeline inside `st-ingest`

**Caption:** the adapter's internal stages (ADR-003, -009, -013, -014). The raw tap sits before decoding; identity and finality come before production; nothing here folds state.

```mermaid
flowchart TB
  subgraph PROV["Providers · from registry"]
    P1["primary<br/>LaserStream gRPC / sequencer feed / WSS"]
    P2["secondary<br/>other provider / own node"]
  end

  subgraph ADP["st-ingest-{vm} CHAIN=c · K8s Lease ingest-c · PG-minted epoch E"]
    SESS["session manager<br/>race or failover · per-provider budget + circuit breaker<br/>connect/read deadlines · chain-id check at boot"]
    RING["byte-bounded ingress ring<br/>never blocks the socket · overflow → CoverageGap"]
    TAP["raw tap"]
    SPW["spool writer<br/>height bundles · zstd · manifest row"]
    DEC["venue decoders · registry-selected plugins<br/>SVM: 15 venues · EVM: pons, …"]
    IDN["identity<br/>event_id = H chain, sig/txhash, ix_path+ordinal / log position in receipt, kind<br/>account events: pubkey, slot, write_version<br/>cursor = slot,tx_idx,ix_path / block,tx_idx,log_idx"]
    DDP["dedupe window<br/>provider replays · reconnect overlap · racing providers"]
    FIN["finality tracker<br/>SVM slot status / Alpenglow · EVM parent-hash + depth · L2 L1 posting"]
    PRD["producer<br/>idempotent · acks=all · epoch,seq"]
    LSP["local producer spool<br/>bounded disk · drained on broker return"]
  end

  RAWS[("raw spool · Blob")]
  EVT[["evt.c.v1 · key = token"]]
  CTL[["ctl.c.v1 · HeightMarker<br/>Confirmed · Final · Dead · Undo · CoverageGap"]]
  BF["backfill job<br/>provider replay · getBlock · eth_getBlockReceipts<br/>or re-decode from raw spool"]

  P1 & P2 --> SESS --> RING
  RING --> TAP --> SPW --> RAWS
  RING --> DEC --> IDN --> DDP --> FIN --> PRD
  PRD --> EVT & CTL
  PRD -- "broker unavailable" --> LSP -- "replay in order" --> PRD
  RING -- "overflow / provider gap" --> CTL
  CTL -. "CoverageGap triggers" .-> BF
  RAWS -. "re-decode" .-> BF --> DEC
```

**How to read it.**
- **Two independent durable exits:** the raw spool (left branch, written before decoding, best-effort and never blocking) and the canonical log (right branch, after identity, dedupe and finality).
- **Broker unavailability** goes to a local spool, not to the socket.
- **Provider gaps** become explicit `CoverageGap` markers that trigger backfill, which re-enters **before** the decoders. Replayed data therefore gets byte-identical identities.
- **Contrast with today:** the lanes block the socket, the fold happens inline, and gaps are healed into ClickHouse only.

---

## 7. Data lifecycle

**Caption:** where each class of data lives, for how long, and how it moves (ADR-010, -011, -013, -005).

```mermaid
flowchart LR
  subgraph L0["L0' raw spool · per chain"]
    RH[("Blob Hot · 7 d")] --> RC[("Blob Cool · to 30 d")] --> RD["delete<br/>optional Archive for elephant chain"]
  end

  subgraph L1["L1 canonical log"]
    EH[["broker · 7 d"]] --> EX["expire"]
  end

  subgraph L3["L3 derived state · st-state"]
    CK[("PVC checkpoint · every 60 s<br/>state + cursor + dedupe window + epoch,tick")] --> CB[("Blob mirror hourly · 48 h")]
    EV["card eviction · idle N h<br/>rehydrate from ClickHouse on demand"]
  end

  subgraph L5["L5 ClickHouse · confirmed view"]
    SSD[("SSD · facts 30 d<br/>rollups indefinitely")] --> WARM[("Blob-backed volume · to 180 d")] --> PQ[("Parquet · Blob Cool<br/>monthly export")]
    PQ --> DROP["DROP PARTITION"]
    SYS["system logs · TTL 3–7 d"]
    BKP[("backups · separate account<br/>daily ×7 · weekly ×4 · monthly ×3<br/>hourly incremental ×48 h")]
  end

  subgraph L6["L6 Postgres"]
    PITR[("managed PITR")]
  end

  ING["st-ingest"] --> RH
  ING --> EH
  EH --> CK
  EH --> SSD
  SSD -. "backup" .-> BKP
  RH -. "re-decode / replay beyond 7 d" .-> ING
  CB -. "bootstrap new node / region" .-> CK
  BKP -. "restore drill monthly" .-> SSD
  EH --> MONEY["bots → order intents"] --> PITR
```

**How to read it.**
- Each column is one layer of `target-architecture.md` §5.
- Solid arrows are the normal flow; dotted arrows are recovery paths.
- Recovery depth increases right to left:
  - a consumer bug inside 7 days replays from the log;
  - older than 7 days, it re-decodes from the raw spool;
  - older than 30 days, it restores ClickHouse from backup or reads Parquet.
- Derived state is always rebuilt from checkpoint plus replay, never from Redis.

---

## 8. Query path

**Caption:** how a browser request reaches data in the target (ADR-008). It covers the CDN, per-chain bulkheads, read models, the query proxy and the read replica.

```mermaid
flowchart LR
  B(["Browser<br/>URLs from /chains"]) --> CF["Cloudflare<br/>geo steering · WAF · rate limits<br/>cache rules as code · origin TLS"]

  CF -- "GET /chain/pulse · /chain/terminal/token/* · /chain/search" --> MK
  CF -- "wss /ws · /pulse" --> WS
  CF -- "api · auth · portfolio · trade" --> API

  subgraph REGION["Region · home or edge"]
    MK["st-market ×N<br/>timeouts · load-shed 429/503<br/>per-chain bulkheads · CHAINS= pools"]
    RM[("per-chain read model · byte budget<br/>snapshot + rt deltas<br/>X-Tick monotonic reads")]
    CACHE[("in-process + redis-rt caches<br/>single-flight per key")]
    WS["st-ws-server ×N<br/>Origin + per-IP limits<br/>rooms chain:token validated vs registry"]
    RRT[("redis-rt")]
    API["st-api ×N<br/>users · money · bots"]
    PGR[("Postgres primary<br/>edge: read replica + session cache")]
    KV[("point lookups<br/>tx by signature · wallet history<br/>Postgres / KV index")]
  end

  subgraph HOMEDATA["Home storage"]
    CHP["chproxy<br/>users: market · api · ai · backfill · sink<br/>concurrency + queue + byte limits"]
    CHB[("ClickHouse replica B · reads")]
    CHA[("ClickHouse replica A · sink writes<br/>read fallback")]
  end

  MK --> RM
  MK --> CACHE
  MK -- "history: rollups · projections · bounded windows only" --> CHP
  MK --> KV
  WS --> RRT
  API --> PGR
  API --> CHP
  API --> KV
  CHP --> CHB
  CHP -. "fallback" .-> CHA
  MK -- "Cache-Control s-maxage on settled candles · metadata · images · /chains" --> CF
```

**How to read it.**
- **Live and current values** come from the read model; ClickHouse is not in that path.
- **History** goes through chproxy to the read replica, and only as pre-shaped queries (rollups, projections, bounded windows). Uncached raw scans are not allowed on public routes.
- **Point lookups** go to Postgres or a KV index, never to ClickHouse scans (Helius's lesson, E §2.9).
- **Money and auth** stay on st-api; at an edge they are proxied home.
- **Contrast with today:** one ClickHouse user shared with ingest, no proxy, per-call clients, and uncached Helius calls on public routes.

---

## 9. Failure and recovery paths

**Caption:** what happens, and how the system converges, for six failure classes in the target (`reliability-and-failure-model.md`).

```mermaid
flowchart TB
  subgraph F1["Ingest process crash"]
    A1["leader dies"] --> A2["K8s Lease expires ≤ 10–30 s<br/>standby acquires · mints epoch from PG · records handover cursor"]
    A2 --> A3["resume from last produced cursor<br/>provider replay covers overlap"]
    A3 --> A4["dedupe window drops duplicates<br/>gaps → CoverageGap → backfill from raw spool/provider"]
    A4 --> A5["consumers drop lower-epoch events only past handover cursor per partition<br/>short lag · no data loss"]
  end

  subgraph F2["Broker outage"]
    B1["produce fails"] --> B2["producer local spool fills · socket unaffected<br/>raw spool keeps writing"]
    B2 --> B3["st-state / sink / edges: STALE lag"]
    B3 --> B4["broker returns → spool drains in order<br/>if spool overflowed → re-decode range from raw spool"]
    B4 --> B5["consumers catch up by cursor · idempotent apply"]
  end

  subgraph F3["ClickHouse outage"]
    C1["sink insert fails"] --> C2["sink holds cursor · retries with backoff<br/>live UI unaffected · history routes degrade"]
    C2 --> C3["replica A down → chproxy routes reads to B<br/>both down → history 503 with reason"]
    C3 --> C4["return → sink replays from cursor ≤ 7 d<br/>beyond → re-sink from raw spool<br/>PV loss → restore backup + re-sink gap"]
  end

  subgraph F4["redis-rt loss"]
    D1["bus down"] --> D2["ws planes STALE · clients keep last frame<br/>trading unaffected · rate limits go local"]
    D2 --> D3["st-state keeps folding · st-market read models<br/>fall back to snapshot polling"]
    D3 --> D4["return → snapshot + resume epoch,tick · no data loss"]
  end

  subgraph F5["Region loss"]
    E1["edge region down"] --> E2["Cloudflare health check re-steers<br/>clients reconnect + resume"]
    E3["home region down"] --> E4["its chains STALE everywhere<br/>trading halts · no double execution"]
    E4 --> E5["standby promoted by runbook: K8s Leases + PG epochs<br/>replay log/raw spool · read ≤ 30 min · trading after Supabase promotion"]
  end

  subgraph F6["Deep reorg / confirmed rollback"]
    G1["finality tracker detects parent-hash break<br/>or confirmed-slot rollback beyond depth"] --> G2["ctl: Undo from_height · alert"]
    G2 --> G3["st-state evicts/unfolds provisional · corrected frames"]
    G3 --> G4["range-rewrite runbook: re-decode range from raw spool<br/>new deterministic versions · is_deleted with old sort key<br/>rebuild rollup partitions"]
    G4 --> G5["reconciliation: ctl marker counts vs sink_batches ledger = 0 diff"]
  end
```

**How to read it.**
- Each column is one failure and runs top to bottom from detection to convergence.
- **One invariant runs through all of them:** every failure resolves by replay from a cursor, against idempotent consumers, from a durable source we own (log, raw spool, backup). No failure depends on a provider's retention window or on Redis holding state.
- **Contrast with today:**
  - an ingest crash is a 60–90 s outage plus permanent RAM holes;
  - a Redis loss loses control commands and intents and stops the indexer;
  - a ClickHouse PV loss is unrecoverable history;
  - a deep EVM reorg leaves orphan rows forever.

---

## 10. Robinhood migration path

**Caption:** what the Robinhood lane looks like after each migration stage (`migration-plan.md`). Robinhood keeps serving ft-1 throughout; every change runs beside the old path behind a flag until parity holds.

```mermaid
flowchart TB
  S0["NOW · ft-1 robinhood branch<br/>evm-indexer monolith · evm-api · clickhouse-evm<br/>Redis pub/sub + wanted ZSET · FE HOOD_* + 0x detection<br/>no timeouts · no metrics · no reorg retraction"]

  S0 --> ST0["STAGE 0 · safety floor + convergence<br/>branch reconciled onto main · migrations renumbered + CI guard<br/>RPC/CH/Redis timeouts · liveness probe · Prometheus metrics<br/>dedupe key with tx_hash · eth_chainId check<br/>holder rewrite cut to deltas/top-N · system-log TTLs<br/>platform: 0.9 Supabase compute + session cache · 0.10 Alpenglow readiness · 0.11 Prometheus in testing cluster"]

  ST0 --> ST1["STAGE 1 · abstraction in-process + st-market<br/>robinhood entry in chains.toml as generated ConfigMap · Pons as VenueDecoder plugin<br/>emits ChainEvent + HeightMarker in-process · parent-hash tracker<br/>1.7 st-market serves /robinhood/* from snapshot RPC + existing bus · evm-api retired after parity<br/>FE: /chains + /terminal/robinhood/token · chain label on metrics"]

  ST1 --> ST2["STAGE 2 · durable boundary<br/>raw spool of sequencer feed + receipts<br/>dual-emit evt/ctl.robinhood.v1 on Event Hubs · Standard vs Premium bake-off<br/>st-sink robinhood shadow → pulse_evm on home cluster · parity → cutover<br/>socket rows no longer written to ClickHouse"]

  ST2 --> ST3["STAGE 3 · split monolith + Redis disposable<br/>st-state robinhood: holders, cohorts, vitals, candle ring · checkpoint<br/>st-market read models fed by st-state · K8s Lease + PG epochs<br/>wanted set on redis-rt as interest set · rooms fed by st-state"]

  ST3 --> ST4["STAGE 4 · storage HA<br/>pulse_evm on replicated home cluster · chproxy users<br/>tiering + backups · clickhouse-evm retired as test fixture"]

  ST4 --> ST5["STAGE 5 · additional chains<br/>Robinhood prod-grade: 2 providers, sequencer feed hot path, SLOs<br/>Base / BSC onboarded by checklist with no code outside decoders + registry"]

  ST5 --> ST6["STAGE 6 · regions<br/>rt.robinhood consumed by edge kit when trigger fires<br/>standby home via geo-replication + spool on trigger"]
```

**How to read it.**
- Each box is the lane's state at the **end** of the stage.
- Stage 0 changes nothing structural, but makes the lane safe, observable, and on the same trunk as production.
- Stage 1 changes code shape without new infrastructure, and moves the read API out of the lane (`st-market`, fed by a snapshot RPC and the existing Redis bus).
- Stage 2 is the first new infrastructure (Blob prefix plus broker topics) and runs in shadow.
- Stage 3 is when Robinhood stops being a private stack: its state and leadership become instances of shared components, and Redis holds nothing durable.
- From Stage 4 on, Robinhood is a registry entry on a replicated platform, and Base or BSC is a new row in diagram 4.
- At no stage is the lane rewritten from scratch. It is decomposed one responsibility at a time, each behind a flag with a parity gate.
