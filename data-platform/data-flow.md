# Data flow — current and target

*Diagrams first, prose second. Every "current" diagram is derived from code at `origin/robinhood` @ `6661c87d5` (see `research/code-trace-*.md`); every "target" diagram is the design in `target-architecture.md`. Component names are the real binary/table/channel names.*

---

## 1. Current: Solana lane, end to end

```mermaid
flowchart TB
  subgraph CHAIN["Solana mainnet"]
    SOL[("15 venue programs + CPMM fee receiver + Pyth SOL/USD")]
  end
  SOL -->|"Yellowstone gRPC · processed · UNCOMPRESSED · one tx filter"| HEL["Helius LaserStream (fra)<br/>SDK replay: from_slot = tracked − 31 on reconnect"]
  HEL -.->|"3 short runs ⇒ rotate"| ALT["LASERSTREAM_FALLBACK_* (2nd provider)"]

  subgraph IDX["st-indexerd — SINGLETON (replicas 1, Recreate, indexer:leader lock)"]
    RECV["socket recv"] --> TAP["tee tap<br/>broadcast 16384 · drop"]
    RECV --> RTR["router<br/>BlockMeta→all lanes · tx→hash(mint)"]
    RTR --> Q["4 bounded lanes ×4096<br/>full ⇒ BLOCK socket"]
    Q --> H["handler: venue parsers, dust filter"]
    H --> REG["TokenRegistry (RAM)<br/>600k cards · no trade dedupe · no fork un-apply"]
    REG --> PB["broadcast PulseEvent 16384 · drop"]
    REG --> SB["broadcast SignalsEvent 4096 · drop"]
    REG --> BP["BoardPublisher<br/>100 ms · (epoch,tick) · ack-gated"]
    REG --> HTTP["axum :8082<br/>/pulse /terminal /search"]
    H --> CHW["CH writer mpsc 100k<br/>try_send ⇒ DROP · 5000 rows / 1 s · dedup token"]
    REG --> SNAP["snapshot 1 s<br/>dirty cards · gzip · Lua-fenced"]
  end

  subgraph REDIS["Redis (single, AOF off, noeviction)"]
    RPULSE(["pulse:events"]); RBOARD(["board:pulse"]); RROOM(["room:events"]); RSIG(["signals:trades"])
    RSNAP[["registry:snapshot 1.5 GB<br/>registry:ledger/meta"]]
    RLOCK[["indexer:leader SET NX PX 30s"]]
    RPOOL[["pumpswap:pools · meteora:pools"]]
    RPRICE[["price:SOL_USD"]]
  end
  PB -->|Lua fence| RPULSE
  SB --> RSIG
  BP --> RBOARD
  REG --> RROOM
  SNAP --> RSNAP
  H --> RPOOL
  IDX --- RLOCK
  IDX --> RPRICE

  subgraph CH["ClickHouse pulse.* (1 node, no replica, no Keeper)"]
    T[("trades RMT(block_time)<br/>ORDER BY (slot, signature, event_index)<br/>60 d SSD → Blob cold")]
    MV["6 additive MVs<br/>candles_1s/1m · trade_rollup_5m<br/>mint_daily · mint_price_summary · trader_pnl_daily"]
    LEDGER[("slot_expected · ingest_breaks (J1/J7)")]
  end
  CHW --> T --> MV
  CHW --> LEDGER

  subgraph SERVE["Serving"]
    WS["st-ws-server ×N<br/>relays board/pulse/room/scalar planes"]
    API["st-api ×N<br/>HMGET registry:snapshot · direct SQL · Postgres"]
    ENG["st-engine router<br/>HGET pool books"]
    BOT["st-botd / st-sniper"]
    FE(["browser"])
  end
  RBOARD & RPULSE & RROOM --> WS --> FE
  RSNAP & RPRICE --> API --> FE
  T --> API
  T --> HTTP
  HTTP -->|"pulse.trenchers.ai (Azure LB, CF grey)"| FE
  RPOOL --> ENG
  RSIG --> BOT

  subgraph TEE["gRPC tee :50052 — raw SubscribeUpdate bytes · plaintext · no auth · no replay"]
    STG["staging st-indexerd (re-serves)"] --> FT1["ft-1 st-indexerd (re-serves)"] --> FT23["ft-2 / ft-3"]
  end
  TAP --> STG
```

What to notice:

- **Redis is not between the chain and ClickHouse.** It is beside the indexer: a bus, a checkpoint, a lock, and a set of caches.
- **One process is five roles**: ingester, decoder, state builder, ClickHouse writer, HTTP server (plus tee source). Every restart is a serving blackout; every failure mode is coupled.
- **Backpressure has four policies** on this one path: block (lanes), drop-with-counter (CH writer, broadcast, tee), drop-at-client-buffer (Redis pub/sub), conflate (relays).
- **Duplicates and forks enter the fold**: no dedupe in `handle_trade`; commitment `processed`; ClickHouse absorbs re-delivered rows but the additive MVs never unfold and the RAM counters double-count.

## 2. Current: Robinhood (EVM) lane, end to end

```mermaid
flowchart TB
  subgraph RHC["Robinhood Chain 4663 (Arbitrum Orbit)"]
    SEQ[("sequencer · ~10 blocks/s")]
  end
  SEQ -->|"wss eth_subscribe logs(4 topic0) + newHeads"| WSS["Alchemy WSS (latency path)"]
  SEQ -->|"https eth_blockNumber / eth_getLogs ≤500 blocks / eth_getBlockByNumber ×8 / eth_call latest"| HTTP["Alchemy HTTP (truth path)"]
  SEQ -.->|"NOT USED: wss://feed.mainnet.chain.robinhood.com"| FEED["official sequencer feed"]

  subgraph EI["evm-indexer — 1 replica, Recreate, NO leader lock, NO metrics"]
    SOCK["transport · try_send 65536 · drop+count"] --> OBS
    WALK["walk from watermark to head−8 every 2 s<br/>bisect on RangeTooLarge"] --> OBS["observe (one decode path)<br/>skips removed=true · never compares block_hash"]
    OBS --> PONS["venues::pons<br/>TokenLaunched · PoolGraduated · LaunchSwept · CurveBuy · CurveSell<br/>(post-graduation v4 hook NOT subscribed)"]
    PONS --> REGE["CurveRegistry (RAM, seeded ≤5000 from CH)"]
    REGE --> ROW["build_trade_row · ver = epoch<<40 | seq"]
    ROW --> W["EvmWriter<br/>insert-once set (RAM, seeded from CH, exit 4 if not)<br/>ONE insert per walk cycle · retained on failure<br/>FlushToken gates watermark"]
    WALK --> HL["holder_ledger + catch_up (Transfer logs)"]
    W --> PUB["Publisher · bounded · try_send · resync debt"]
  end
  WSS --> SOCK
  HTTP --> WALK

  subgraph CHE["clickhouse-evm — own StatefulSet, 6 GB cap, db pulse_evm"]
    ET[("trades RMT(ver) + is_deleted<br/>ORDER BY (chain, token, block, tx, log)<br/>daily partitions · NO TTL")]
    WM[("watermark: last_block · backfill_floor")]
    TK[("tokens · holders · token_holders · quote_assets · image_mirror")]
    EMV["candles_1s_mv → candles_1s (30 d) → candles_1m_mv → candles_1m (30 d)<br/>trader_daily_mv → trader_daily (90 d)"]
  end
  W --> ET --> EMV
  W --> WM
  HL --> TK
  PUB -->|"robinhood:pulse:events (mint|json)"| REDIS[("tenant Redis")]
  REDIS --> WSR["st-ws-server (WS_CHAINS=robinhood)"] --> FE(["browser: VITE_HOOD_API_BASE_URL · HOOD_CHAIN const"])

  subgraph EA["evm-api — stateless, 1 replica"]
    CO["Coalesced /pulse /board · 2 s single-flight"]
    RD["EvmReader · FROM trades FINAL WHERE chain=? AND is_deleted=0<br/>7-day window · GROUP BY ALL tokens · uniqExact(trader)<br/>+ unbounded tokens/holders joins ⇒ ~7.1 M rows / ~9.9 s vs 10 s cap"]
    QU["quote_usd · Uniswap V3 swaps every 30 s (own RPC calls)"]
    RT["/healthz · /{chain}/board|pulse|tokens|terminal/* · check_chain ⇒ one chain per process"]
  end
  ET & TK & EMV --> RD --> CO --> RT
  QU --> RT
  RT -->|"t-hood-ft-1.trenchers.ai"| FE
```

What to notice:

- The EVM lane has a **better ingestion contract** than Solana (walk = truth, socket = latency, watermark only advances on durable flush) and a **worse everything else**: no leader lease, no metrics, no retraction of orphaned rows (`build_tombstone` has zero callers), one chain per process, and a board that is recomputed chain-wide on every poll.
- It repeats the Solana shape (private ClickHouse, private read API, private candle/holder logic) rather than sharing a platform. That is the trajectory this package exists to stop.

## 3. Current: ft-1 topology

```mermaid
flowchart LR
  subgraph AKS["AKS 'staging' · rg trenchers-testing · GWC"]
    subgraph SYS["apptest (System, D2ps_v6)"]
      NGX["ingress-nginx 48.201.225.136"]
      FEEDNS["feed ns: hub redis + pulse-fanout (pt tenants only)"]
      JAN["testing-system: tenant-janitor"]
    end
    subgraph FT1APP["ft1app (D2ps_v6, taint ft-1-app)"]
      API1["st-api"]; WS1["st-ws-server"]; BOT1["st-botd"]; AI1["st-ai"]; PG1[("postgres 8Gi")]
    end
    subgraph FT1DATA["ft1data (D4ps_v6, taint ft-1-data)"]
      IDX1["st-indexerd (tee consumer + re-server)"]; CH1[("clickhouse 64Gi · 55% full")]; RD1[("redis 4Gi")]
    end
    subgraph FT1EVM["ft1evm (D4ps_v6, taint ft-1-evm)"]
      EI1["evm-indexer"]; EA1["evm-api"]; CHE1[("clickhouse-evm 64Gi")]
    end
    subgraph FT2["ft2app / ft2data"]
      IDX2["st-indexerd (tee ← ft-1)"]; RD2[("redis")]; APP2["api/ws/botd/ai/pg"]
    end
    subgraph FT3["ft3app / ft3data"]
      IDX3["st-indexerd"]; RD3[("redis")]; APP3["…"]
    end
  end
  STG["staging tee (internal LB, prod VNet peering)"] -->|raw gRPC| IDX1
  IDX1 -->|"re-served tee"| IDX2 & IDX3
  IDX2 & IDX3 -.->|"CH_READ_ONLY SELECT-only user"| CH1
  ALCH["Alchemy (Robinhood)"] --> EI1
  NGX --> API1 & WS1 & IDX1 & EA1
  CF["Cloudflare: t-api/t-ws/t-pulse/t-hood-ft-1"] --> NGX
  IDX1 --> CH1 & RD1
  EI1 --> CHE1 & RD1
  RD1 --> WS1
```

Single points of failure in this picture: `ft1data` (indexer + ClickHouse + Redis on one node; ft-2/ft-3 borrow that ClickHouse), the staging tee (no replay), and every pod (all `replicas: 1`).

## 4. Current: production topology (Frankfurt)

```mermaid
flowchart LR
  subgraph PROD["AKS franktrench-production · GWC"]
    subgraph APPARM["apparm ×2 (D4pls_v6, System)"]
      API["st-api ×2 (HPA 1–4)"]; WS["st-ws-server ×2 (HPA 1–3)"]; AI["st-ai"]
    end
    subgraph BOTDF["botdf (F2als_v6 x86, taint botd)"]
      BOTD["st-botd ×1 (458 tasks, 407 paper)"]
    end
    subgraph DATAARM8["dataarm8 (D8ps_v6, taint data)"]
      IDX["st-indexerd ×1 · 1.7 cores · 9.4 GB"]; RD[("redis ×1 · 1.5 GB · AOF off")]
    end
    subgraph CHPOOL["chpoole4 (E4ps_v6)"]
      CH[("clickhouse ×1 · 24 GB · P20 512 GiB<br/>no replica · no Keeper · backup sidecar unverified")]
      BLOB[("Azure Blob ch-cold · blob_cached 45 Gi")]
    end
    subgraph OBS["obsd4"]
      MON["Prometheus · Loki · Tempo · Grafana · GlitchTip · Phoenix · Chatwoot"]
    end
  end
  HEL["Helius LaserStream fra"] --> IDX
  IDX --> CH --> BLOB
  IDX --> RD --> WS & API & BOTD
  SUPA[("Supabase Postgres eu-central-1")] --- API & BOTD & AI
  CF["Cloudflare (Pro)"] --> API & WS
  CF -.->|grey| IDX
  IDX -->|"tee (ClusterIP)"| STG["staging"]
```

Same shape as ft-1 with two more app replicas: one indexer, one Redis, one ClickHouse, one region, one provider subscription.

---

## 5. Target: end-to-end data flow

```mermaid
flowchart TB
  subgraph PROVIDERS["Chain providers (per chain, home region)"]
    P_SOL["Solana: LaserStream (fra) + fallback"]
    P_RH["Robinhood: sequencer feed (hot) + Alchemy RPC (walk/reconcile)"]
    P_N["Chain N: provider per chains.toml row"]
  end

  subgraph ADAPTERS["Chain adapters — one process per chain, one per VM family binary"]
    A_SVM["st-adapter-svm CHAIN=solana<br/>byte ring · slot tracker · decoders<br/>event_id (sig, ix_path) · dedupe window<br/>HeightStatus CONFIRMED/DEAD/FINAL"]
    A_EVM["st-adapter-evm CHAIN=robinhood | base | …<br/>sequencer/newHeads hot · getLogs walk = truth<br/>event_id (tx, log_index) · parent-hash tracker · UndoRange"]
  end
  P_SOL --> A_SVM
  P_RH --> A_EVM
  P_N --> A_EVM

  subgraph LOG["Durable per-chain event log (home region) — JetStream R3 behind the EventLog trait"]
    L_SOL[["evt.solana.v1 (key: mint)"]]
    L_RH[["evt.robinhood.v1 (key: token)"]]
    L_CTL[["ctl.{chain}.v1 · evt.{chain}.backfill.v1"]]
  end
  A_SVM --> L_SOL & L_CTL
  A_EVM --> L_RH & L_CTL

  subgraph CONSUMERS["Consumers — independent cursors, SlotGate view per consumer"]
    SINK["ch-sink-{chain}<br/>confirmed view · batches ≤50k/≤5 s<br/>insert_deduplication_token per batch range"]
    STATE["st-state-{chain} (leader + standby)<br/>provisional view · field-class apply<br/>redb checkpoint on PVC + log cursor"]
    BOTS["st-botd-live / st-botd-paper<br/>provisional view · interest index · order intents in Postgres"]
    WALLET["wallet writer (tracked wallets)<br/>confirmed view"]
  end
  L_SOL & L_RH --> SINK & STATE & BOTS & WALLET

  subgraph STORES["Stores (home region)"]
    CH[("ClickHouse cluster (per home region)<br/>db pulse (SVM) · db pulse_evm (EVM) · chain first in every key<br/>replica on trigger · Keeper ×3 · backups verified")]
    COLD[("Blob warm volume → Parquet cold + DROP PARTITION")]
    PG[("Postgres (Supabase): money, users, order intents")]
    REDIS[("Redis (home): pub/sub leaf · state:{chain}:{token} hash · fenced locks · botcmd · rate limits")]
  end
  SINK --> CH --> COLD
  BOTS --> PG
  STATE -->|"board:{chain} · {chain}:room:events · state hash"| REDIS

  subgraph SERVE["Serving (home; edge kit repeats this without the stores)"]
    GW["gateway shape /{chain}/… (Cloudflare → ingress)"]
    SRV["st-serve-{chain}: board/snapshot from state builder · terminal reads via chproxy → CH"]
    API["st-api ×N (reads regional; mutations home)"]
    WSR["st-ws-server ×N (relays; per-chain subscriptions)"]
  end
  STATE --> SRV
  CH --> SRV & API
  REDIS --> WSR & API
  GW --> SRV & API & WSR --> FE(["browser: chain registry from /chains"])

  subgraph EDGE["Edge region (trigger-gated, repeatable kit)"]
    MIRROR["JetStream leaf/mirror: rt.{chain}.* derived frames only (≈40–100 KB/s)"]
    EREDIS[("independent local Redis")]
    EWS["st-ws-server ×N"]; EAPI["st-api read-only (+ CH read replica later)"]
  end
  REDIS -.->|"relay of derived frames"| MIRROR --> EREDIS --> EWS & EAPI --> FE
```

The change in one sentence: **decode once, make it durable once, consume many times** — and never let a consumer's process lifetime, a Redis instance, or a region be the thing that decides whether a fact survives.

## 6. Target: ingestion pipeline (per chain)

```mermaid
flowchart LR
  PROV["provider stream(s)"] --> RING["byte ring (bounded)<br/>full ⇒ CoverageGap on ctl, never block"]
  RING --> DEC["decoders (venue registry from chains.toml)"]
  DEC --> ID["event_id + event_key<br/>dedupe window (512 heights)"]
  ID --> FIN["finality tracker<br/>SVM: slot status → CONFIRMED/DEAD<br/>EVM: parent-hash + safe/finalized polls → CONFIRMED / UndoRange"]
  FIN --> PROD["producer: acks=all · byte-bounded · disk spool when log unavailable"]
  PROD --> LOG[["evt.{chain}.v1"]]
  WALK["EVM: getLogs walk (truth) / SVM: from_slot resume + finalized replay"] --> DEC
  BF["backfill job (aligned block ranges, FINAL only)"] --> LOGB[["evt.{chain}.backfill.v1"]]
```

## 7. Target: data lifecycle

```mermaid
flowchart LR
  E["event on log (7 d)"] -->|confirmed| HOT[("ClickHouse hot: SSD 30–60 d")]
  HOT -->|"TTL TO VOLUME (perform_ttl_move_on_insert=false)"| WARM[("Blob-backed volume + cache disk<br/>queryable, op-cost dominated")]
  WARM -->|"nightly export"| COLD[("Parquet on Blob + DROP PARTITION<br/>queryable via s3()/Iceberg, out of Keeper")]
  E -->|provisional| STATE["state builder RAM + checkpoint (60 s)"]
  STATE --> SNAP["snapshot endpoints · board ticks · room frames (derived, lossy by contract)"]
  E -->|provisional| BOTSX["bots → order intents (Postgres, forever)"]
  DER[("derived tables: candles 30 d · rollups 90 d — DELETE, rebuildable from facts")]
  HOT --> DER
```

## 8. Target: query path

```mermaid
sequenceDiagram
  participant B as browser
  participant CF as Cloudflare (geo-steer)
  participant G as ingress / gateway (/{chain}/…)
  participant S as st-serve-{chain}
  participant ST as st-state-{chain}
  participant X as chproxy
  participant CH as ClickHouse (home) / replica (edge)
  B->>CF: GET /solana/terminal/{mint}/candles
  CF->>G: nearest region with the chain served
  G->>S: route by chain
  S->>ST: snapshot / candle ring (RAM, ≤ 250 ms old)
  alt history beyond the ring
    S->>X: bounded SQL (user quota, KILL on overrun)
    X->>CH: replica for reads; writer replica never sees user reads
  end
  S-->>B: response (+ freshness header: epoch, tick, height, age)
```

## 9. Target: failure / recovery path

```mermaid
flowchart TB
  F1["adapter dies"] --> R1["standby takes lease (fenced epoch) → resubscribes from last height → dedupe window drops overlap · 0 loss"]
  F2["log broker lost (1 of 3)"] --> R2["Raft re-elects; producers retry · 0 loss"]
  F3["ClickHouse down"] --> R3["sink lags on its cursor · resumes ≤ 7 d · 0 loss"]
  F4["Redis down (home)"] --> R4["adapter/log/sink/state continue · publishing pauses · relays STALE → snapshot on return · money paths fail CLOSED"]
  F5["state builder dies"] --> R5["standby promotes from checkpoint + cursor ≤ 10 s · board epoch++ · clients resnapshot"]
  F6["reorg / DEAD height"] --> R6["confirmed view never released it · state builder restores last_confirmed / evicts provisional · clients see corrected"]
  F7["edge region dies"] --> R7["Cloudflare re-steers · clients resume by cursor · truth untouched"]
  F8["home region of chain X dies"] --> R8["chain X STALE visibly · bots halt (intents settle on return) · other chains unaffected"]
```

## 10. Target: Robinhood migration path

```mermaid
flowchart LR
  C0["today: evm-indexer → CH direct + Redis pub/sub · evm-api private"] --> C1["freeze private downstream · add metrics · retraction · finality polling · sequencer feed hot path"]
  C1 --> C2["adapter emits ChainEvent to evt.robinhood.v1 (dual-emit, shadow)"]
  C2 --> C3["ch-sink-robinhood writes pulse_evm from the log · parity vs direct writer 7 d · CH_WRITER=log"]
  C3 --> C4["st-state-evm consumes the log: board/rooms/candle ring · st-serve-robinhood replaces evm-api /pulse (no chain-wide query)"]
  C4 --> C5["pulse_evm moves to the shared home cluster (BACKUP/RESTORE) · ft-1's clickhouse-evm stays a test fixture"]
  C5 --> C6["second EVM chain = chains.toml row + CHAIN=base instances"]
```

Each arrow is a step in `migration-plan.md` with its validation gate and rollback.
