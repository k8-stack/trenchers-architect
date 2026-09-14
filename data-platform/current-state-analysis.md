# Current-state analysis (rev 2)

*Revision 2, 2026-09-14. This is what `ft-1`, the Robinhood lane and the shared production platform actually are. It is derived from code in two **separate** trees, `origin/main` @ `3f057dbae` (production, cited `[main]`) and `origin/robinhood` @ `379403d60` (the ft-1 image, cited `[rh]`), and from the live clusters measured 2026-09-14 08:29–08:42 UTC.*

*Evidence letters:*

| Letter | File | Contents |
|---|---|---|
| A | `research/code-trace-evm-lane.md` | EVM lane trace |
| B | `research/code-trace-solana-platform-redis-clickhouse.md` | Solana, Redis and ClickHouse trace |
| C | `research/code-trace-serving-path.md` | Serving tier trace |
| D | `research/live-measurements-2026-09-14.md` | Live measurements |

*Every claim below is labelled:*
- **FACT**: code or measurement.
- **INFERENCE**: reasoning on facts.
- **UNVERIFIED**: could not be confirmed in code or data.

---

## 0. Read this first: there are two codebases, not one

**FACT (B preface; C preface).** `origin/robinhood` is **not** a newer version of production. The branches split at `232a2f0c2` on 2026-09-09. Since then `[main]` has 342 commits `[rh]` lacks, and `[rh]` has 309 `[main]` lacks.

| Consequence | Evidence |
|---|---|
| **`[rh]` is missing production fixes.** It lacks the resume `HeadUnknown` fallback, later `gap_heal` and ClickHouse writer fixes, the prod pins `ST_RESUME_FROM_SLOT=0` and `ST_API_BOT_EVENTS_CHANNEL=critical`, and holder-stream and botd control fixes. **Shipping `[rh]` as prod would re-arm the 2026-09-09 resume outage** (a 3.3 M-slot-stale watermark was refused by Helius, and ingest stopped for ~36 min). | B §1.2 |
| **ClickHouse migration numbers collide.** `[rh]` uses 0051–0072 for `pulse_evm`; `[main]` already uses 0051/0052/0053/0055 for other files. `0052_fee_claims.sql` and `0052_pulse_evm_tokens.sql` coexist on `[rh]`. | B preface; A §12 #18 |
| **Every multi-chain serving feature is branch-only.** That covers `channel_for`, `WS_CHAINS`, `set_pulse_chains`, chain rooms, `{chain}:board`, `evm-api` and the Hood frontend. The frontend's Hood code lives on `trenchers_fe` `origin/ft-1`, 401 commits behind `dev`, and in neither `main` nor `dev`. **Prod st-ws-server is Solana-only.** | C §0, §3, §10; B §8 |
| **The rev-1 package traced `[rh]` @ `6661c87d5` and described it as the platform.** Its chain-namespacing and "prod already relays Robinhood" claims are wrong for production (§9). | B delta table; C §10 |

---

## 1. Topology

### 1.1 Production (`franktrench-production`, AKS germanywestcentral, single cluster, single region)

FACT (D §6.1, §8; B §1; C §4):

| Node pool (VM) | Workloads | Replicas | Measured usage |
|---|---|---|---|
| `dataarm8` (D8ps_v6) | **st-indexerd** (6–7 CPU / 26 Gi) **and redis-0** on the same node | 1 each; indexer `Recreate`, no PDB | indexer 1,766 m / 12.4 GiB (7 d peak 2.2–2.7 cores); Redis 85 m / 1.6 GiB |
| `chpoole4` (E4ps_v6) | clickhouse-0, 24.8.14.39, 4 CPU / 24 Gi, 512 Gi PVC | 1, **no replica, no Keeper, no backup** | 1,342 m / 21.2 GiB; peak 3.37 cores, **24.97 GB working set ≈ 24 Gi limit** |
| `apparm` ×2 (D4pls_v6) | st-api (HPA 2–3), st-ws-server (HPA 2–3), st-ai | 2 / 2 / 1 | st-api 0.10–0.15 core each; ws ~0.1 core |
| `botdf4` (F4als_v6) | st-botd | 1, `Recreate` | 1,737 m (peak 3.35) |
| `stagingarm`, `stgdata` | staging namespace (same cluster) | — | — |
| `obsd4` | observability | — | — |

Edge (C §4):
- Cloudflare → three Azure LoadBalancers (st-api :8080, st-ws-server :8081, st-indexerd :8082), source-restricted to Cloudflare IPv4 CIDRs.
- There is **no Ingress object in prod**.
- The Cloudflare→origin leg is **plaintext HTTP** (Flexible SSL).
- The Cloudflare zone configuration is in no repository.

### 1.2 Testing cluster, tenant `ft-1` (`trenchers-testing`, AKS `staging`)

FACT (D §1):

| Pool (VM) | Pod | Lane | Req → Lim CPU / Mem | Usage | Storage |
|---|---|---|---|---|---|
| ft1data (D4ps_v6) | st-indexerd | Solana copy | 1200 m / 3.5 Gi → 2.5 / 5 Gi | 875 m / 4.67 GiB | — |
| ft1data | clickhouse-0 (Altinity 25.3.8) | Solana copy | 1 / 7 Gi → 2 / 8 Gi | 205 m / 3.5 GiB | 64 Gi PVC, **70.3 % used** |
| ft1data | redis-0 (7.4.11) | **shared by both lanes** | 100 m / 1 Gi → 500 m / 2 Gi | 38 m / 1.04 GiB | 4 Gi PVC, **persistence off** |
| ft1app (D2ps_v6) | st-api, st-ws-server, st-botd, st-ai, postgres-0 | Solana app tier (ws relays both chains) | small | ≤ 62 m each | pg 8 Gi |
| **ft1evm** (D4ps_v6, single node, no autoscaler) | **clickhouse-evm-0** (25.3.8) | EVM | 1500 m / 6 Gi → 3 / 8 Gi | **928 m / 3.83 GiB** | 64 Gi PVC, 17.4 % |
| ft1evm | **evm-indexer** | EVM | 1 / 3 Gi → 2 / 5 Gi | 123 m / 381 MiB | none |
| ft1evm | **evm-api** | EVM | 250 m / 512 Mi → 1 / 1 Gi | 3 m / 20 MiB | none |

- ResourceQuota: requests 5,450 / 6,750 m CPU and 23.1 / 25.5 GiB memory.
- All images are at `379403d6`.
- The testing cluster has **no Prometheus in the ops MCP**, so ft-1 numbers come from kubectl, ClickHouse `system.*` tables, Redis INFO and logs.

**Where ft-1's data comes from (FACT, B §1.4; A §2):**
- **Solana:** not from Helius. ft-1's indexer is a **tee consumer**. The chain is prod LaserStream (fra) → prod st-indexerd tee :50052 (ClusterIP) → staging indexer (re-serves through an internal LB) → ft tenants.
  - The tee carries raw prost `SubscribeUpdate` bytes, plaintext, unauthenticated, **with no replay**.
  - ft-1 stores 4–10 % fewer trades per day than prod for the same days (D §5 vs §6.3; cause UNVERIFIED).
- **Robinhood Chain (id 4663):** directly from **one Alchemy key** over WSS and HTTP. Nothing tees it.

### 1.3 Diagram 1 — current architecture

```mermaid
flowchart TB
  subgraph EXT["External"]
    HEL["Helius LaserStream fra<br/>processed · uncompressed · single key"]
    ALC["Alchemy Robinhood mainnet<br/>one key · no failover"]
    CF["Cloudflare<br/>plaintext to origin"]
    SUPA[("Supabase Postgres<br/>money · users · bots")]
    FE(["Browser SPA on Vercel<br/>4-5 first-party base URLs"])
  end

  subgraph PROD["franktrench-production · germanywestcentral · one region"]
    subgraph DA8["node dataarm8 · correlated SPOF"]
      IDX["st-indexerd ×1 Recreate<br/>ingest + fold + CH writer + Redis publisher<br/>+ tee :50052 + HTTP :8082"]
      RED[("redis-0 ×1<br/>AOF off · RDB 15 min · no auth<br/>1.46 GB used · peak = maxmemory")]
    end
    subgraph CHP["node chpoole4"]
      CH[("clickhouse-0 ×1 24.8<br/>no replica · no Keeper · NO BACKUP<br/>SSD 40 d → Azure Blob")]
    end
    subgraph APP["apparm ×2"]
      API["st-api ×2-3"]
      WS["st-ws-server ×2-3<br/>Solana-only on main"]
      AI["st-ai ×1"]
    end
    BOTD["st-botd ×1 Recreate"]
    STG["staging indexer<br/>tee consumer, re-serves"]
  end

  subgraph TEST["trenchers-testing · ns ft-1 · image 379403d6 robinhood branch"]
    subgraph FTD["ft1data"]
      FIDX["st-indexerd copy<br/>tee consumer"]
      FCH[("clickhouse-0 25.3<br/>70 % disk")]
      FRED[("redis-0 shared both lanes<br/>persistence OFF")]
    end
    subgraph FTE["ft1evm single node"]
      EIDX["evm-indexer ×1<br/>no probe · no lease · no metrics"]
      EAPI["evm-api ×1<br/>no auth · CORS Any"]
      ECH[("clickhouse-evm 25.3<br/>pulse_evm · no backup")]
    end
    FAPP["st-api · st-ws-server relays Solana + robinhood · st-botd · postgres"]
  end

  HEL --> IDX
  IDX --> CH
  IDX <--> RED
  IDX -- "tee raw bytes, no replay" --> STG -- "internal LB" --> FIDX
  RED --> WS & API & BOTD
  API --> CH
  API --> SUPA
  BOTD --> SUPA
  API --> AI
  FE --> CF --> API & WS & IDX

  FIDX --> FCH
  FIDX <--> FRED
  ALC --> EIDX --> ECH
  EIDX -- "robinhood:pulse:events" --> FRED
  EAPI -- "ZADD robinhood:holders:wanted" --> FRED
  FRED --> FAPP
  EAPI --> ECH
  FE -. "t-hood-ft-1 · t-api/t-ws/t-pulse" .-> EAPI & FAPP & FIDX
```

---

## 2. The end-to-end graphs the code actually implements

### 2.1 Solana, production `[main]` (B §Q2)

```
Helius LaserStream (fra, commitment=processed, NO compression negotiated, single provider; fallback code not armed)
  │  SDK: 240 × 5 s reconnect (~20 min) hides outages; 31-slot replay ONLY on clean EOF/connect-retry
  ▼
st-indexerd ── run_stream_once ──► TeeBroadcast::tap (broadcast 16,384, overwrite) ──► tee :50052 ──► staging ──► ft-*
  │                                                                                     (plaintext, no replay)
  ├─► RouterSink::route_update ─► 4 lanes (mpsc 4,096 each; FULL ⇒ await ⇒ socket stalls)
  │       └─► make_stream_a_handler: parse_* for 15 venues; dust → trades_unpriced
  │               └─► TokenRegistry::handle_trade / create / migration      (RAM, 857,558 cards, NO signature dedupe, NO reorg un-apply)
  │                       ├─► broadcast<PulseEvent> 16,384 ─► redis_bridge (≤128/batch, keyframer, Lua fence) ─► PUBLISH pulse:events
  │                       │                                                        (publish error ⇒ batch dropped, no resync owed)
  │                       ├─► BoardPublisher 100 ms (Lua fence, PG epoch) ─► PUBLISH board:pulse
  │                       ├─► RoomManager (mailbox 1,024 → egress 8,192 try_send drop) ─► room_bridge ─► PUBLISH room:events
  │                       ├─► broadcast<SignalsEvent> 4,096 ─► signals_bridge ─► PUBLISH signals:trades
  │                       └─► snapshot task 1 s ─► HSET registry:snapshot / registry:ledger / registry:meta
  │               └─► ch_tx.try_send (mpsc 100,000; FULL ⇒ DROP + frontier regress)
  │                       └─► ONE writer_loop for 22 kinds: batch 5,000 / 1 s; retries 1/4/16 s (+≤60 s saturation); then handed to gap_heal
  │                               └─► INSERT pulse.trades RMT ORDER BY (slot, signature, event_index) → additive MVs (candles, mint_daily, trader_pnl_daily, …)
  ├─► wallet pub (mpsc 4,096 try_send drop) ─► PUBLISH grpc:wallet:* / grpc:botwallet:*
  └─► axum :8082 — 26 routes (/pulse, /discover, /search, /terminal/*, /img) — binds ONLY after lock + hydrate + CH DDL
          reads RAM, ClickHouse (per-call clients, no concurrency limit), Helius RPC per request on /holders, /top-traders

Redis consumers: st-ws-server (pulse:events → broadcast_pulse_raw; board:pulse → PulseRelay; room:events; scalars; bots:events:{user})
                 st-api (price_publisher on pulse:events → price:updates; wallet_tracker / copytrade on grpc:wallet:*; HMGET registry:snapshot)
                 st-botd (signals:trades → broadcast 4,096; grpc:botwallet:*)
Browser: VITE_WS_URL (/ws, /pulse), VITE_API_BASE_URL (st-api), VITE_PULSE_HTTP_URL (the indexer directly)
```

### 2.2 Robinhood, ft-1 `[rh]` (A §3)

```
Alchemy (one key) ─ WSS: logs(4 Pons topic0) + newHeads + logs(Transfer, ≤200 tracked tokens)
                  ─ HTTP: eth_blockNumber, eth_getLogs (500-block spans @ head−8), eth_getBlockByNumber, eth_call@latest,
                          batched eth_getBalance (api), alchemy_getAssetTransfers (api) — NO timeouts, NO rate limiter, chain id never verified
  │
  ▼
evm-indexer (ONE sequential main task; no probe; no lease; no metrics)
  ├─ socket task ─► mpsc LiveMsg 65,536 (try_send drop-newest) ─► apply_live
  ├─ Indexer::scan (eth_getLogs walk = the only thing that advances the watermark)
  │     └─► observe (removed:true → ignored) ─► pons::parse_pons_log ─► pending BTreeMap keyed (block, log_index)   [block_hash DROPPED]
  ├─ scan_transfers ─► HolderLedger::fold ; catch_up_step every 4 walks ; live Transfer overlay (the only reorg-aware retraction, RAM only)
  ├─ build_rows ─► EvmWriter::stage (insert-once set keyed (block, log_index) — no tx_hash)
  │     ├─► INSERT pulse_evm.trades RMT(ver)        (commit_live_fast for socket rows — never retracted)
  │     └─► Publisher mpsc 4,096 try_send drop ─► bridge ≤128 PUBLISH robinhood:pulse:events (8 kinds: terminal_trade, new, metadata_update,
  │                                                                                                  cohort_update, stats, status, bar, resync)
  ├─ commit_scan: holders → token_holders → wallet_cohorts → tokens → trades → watermark (read-modify-write, one row per chain)
  │     └─► 392 M holder rows/day written to maintain 1.78 M live rows (D §2.3)
  └─ every 10 ticks: ZREVRANGEBYSCORE robinhood:holders:wanted  (awaited inline on the main loop, no timeout)

clickhouse-evm (pulse_evm: 12 tables; MVs absent on the running pod; candles computed from trades at read time — D §2.2)
  ▲
evm-api (17 routes + /healthz constant "ok"; CORS Any; no auth; no rate limit; per-process caches; writes ZADD robinhood:holders:wanted)
  ▲                                            st-ws-server [rh] (WS_CHAINS=robinhood ─► rooms robinhood:{token}, robinhood:board)
  │                                                    ▲
Browser (trenchers_fe origin/ft-1): chain = address shape (0x + 40 hex); HOOD_API_BASE_URL; board = 4 s HTTP poll + /ws rooms (signed-in only)
```

---

## 3. The thirty questions, answered from code and measurement

| # | Question | Answer |
|---|---|---|
| 1 | How does `ft-1` work? | It is a full copy of the production Solana stack in one namespace, fed second-hand through the prod→staging→ft tee, plus a sibling EVM stack (evm-indexer, evm-api, clickhouse-evm) on a dedicated single node. It shares the tenant Redis and st-ws-server with the Solana copy. It is deployed by `deploy-ft-1st.yml` from the **robinhood branch**, which is not prod code (§0; D §1; A §1). |
| 2 | How is Robinhood implemented? | Crate `st-indexerd-evm`: 37.3 k lines, ~40 % tests, 22,488 production lines. It has three binaries: `evm-indexer` (walk + socket + Pons decode + holder ledger + ClickHouse writer + Redis publisher + image mirror), `evm-api` (17 routes over `pulse_evm`) and `evm-probe` (diagnostic). **Production code: ~36 % generic EVM, ~11 % Robinhood/Pons-specific, ~49 % generic mechanics interleaved with launchpad semantics** (A §1, §12, §15). |
| 3 | Where does the blockchain data originate? | **Solana `[main]`:** Helius LaserStream gRPC, region `fra`, one `transactions` filter over 15 venue programs + `blocks_meta` + one Pyth account, commitment `processed`, **no compression negotiated** (SDK `ChannelOptions::default()`), no fallback provider armed. A second LaserStream connection carries holder token accounts (≤ 800 mints) (B §1.1, §1.3). **Robinhood `[rh]`:** one Alchemy key (WSS + HTTP). The official sequencer feed `wss://feed.mainnet.chain.robinhood.com` is unused (A §2; E §2.13). **ft-1 Solana:** the tee (§1.2). |
| 4 | How are blocks, transactions and events obtained? | **Solana:** streamed transactions, not blocks. `blocks_meta` supplies slot→time. `getBlock`/`getBlocks` appear only in `gap_heal`. **EVM:** topic-filtered `eth_getLogs` in 500-block spans at head−8 (bisecting on range errors), `newHeads` for timestamps with `eth_getBlockByNumber` fallback (8 in flight), address-filtered Transfer `eth_getLogs` for tracked tokens, a whole-chain V3 `Swap` scan every 30 s for USD rates (run by **both** binaries), and sequential `eth_call`s for metadata. `eth_getBlockReceipts`, traces and Multicall are not used (A §2.2–2.3). |
| 5 | How does data flow through the system? | §2.1 and §2.2; diagram 2 in `data-flow.md`. In short: one process per chain decodes, folds in RAM, writes ClickHouse directly, publishes to Redis and (Solana) serves HTTP. |
| 6 | Where is Redis involved? | **`[main]`:** the only live bus (~18 live channels, 11 dead ones still subscribed); leader locks (indexer, Lua-fenced, plus 6 unfenced st-api locks); `botcmd:{region}` stream; `swap:idem` and `swap:intent:*`; the registry checkpoint; `price:SOL_USD`, `chain:blockhash` and pool books for the router; rate limits; caches; sole-copy checkpoints and leaderboards (B §B1, §B2). **`[rh]` adds** `robinhood:pulse:events` (pub/sub) and `robinhood:holders:wanted` (ZSET written by evm-api, read by evm-indexer) (A §4). |
| 7 | Why is Redis used? | Each use was locally reasonable and Redis was already there. Pub/sub carried the board before `board:pulse` existed. The registry needed a warm restart (a snapshot every 1 s). `SET NX` was the cheapest lock and idempotency guard. The EVM wanted set needed a cross-process signal and the tenant Redis was at hand (A §3b; B §B1). INFERENCE: no ADR ever chose Redis for durability; durability arrived by accretion. |
| 8 | What exactly is stored in Redis? | **Prod (D §7):** 174,476 keys; `registry:snapshot` 600,037 fields / 819.6 MB; `registry:ledger` 239.1 MB; `pumpswap:pools` 16.6 MB; `meteora:pools` 13.7 MB; 42 channels (~20 `bots:events:<uuid>` subscribed, ~230 per-bot channels published). **ft-1 (D §3):** 68,678 keys, of which 68,603 are `wallet:created:*` zsets; `registry:snapshot` 616,719 fields / 779 MB; `registry:ledger` 127.8 MB; `robinhood:holders:wanted` 569 members; stream `botcmd:us-east` XLEN 41. Also sole-copy `backfill7d:*`, `heal:*`, `backfill:trade_pending`, `registry:closed_mints`, `registry:cpmm_watch` and period `leaderboard:*` (B §B1). |
| 9 | Is Redis a cache, state store, queue, primary data source, sync mechanism, buffer, or something else? | **All of them, simultaneously.** Cache (`supply:*`, wallet balances, `price:SOL_USD`). **State store** (`registry:*`, the fold's only persisted form). **Queue** (`botcmd:{region}` Stream with a PEL; `backfill:trade_pending`). **Primary data** (`swap:intent:*` sole copy, heal/backfill checkpoints, period leaderboards, `wallet:created:*`, pool books the router reads). **Sync** (`indexer:leader` + Lua fence, 6 st-api locks, `swap:idem`, `coord:adm`, EVM wanted set). **Buffer/bus** (pub/sub, at-most-once). **Money guard** (`swap:idem` fails open) (B §B2 §2, risk 3; C §6). |
| 10 | How does data eventually reach ClickHouse? | Directly from the ingest process over HTTP; Redis is never on this path. **Solana:** `try_send` into mpsc 100,000 → **one serial `writer_loop`** for 22 write kinds → batches of 5,000 rows / 1 s with a content-hash dedup token → retries 1/4/16 s → then dropped and handed to `gap_heal` (B §Q2 hop 8, §Q6 #11–12). Prod writes ~145 M rows/day, ~23 GiB uncompressed (D §6.3). **EVM:** `EvmWriter` inserts per commit, retains the buffer (unbounded) and retries forever; no dedup token; the watermark moves only after trades + tokens + holder snapshot land (A §3a, §6, §9.4 #14). **st-api is a second writer** (`wt.fills`, `wt.token_identity`, `pulse.ingest_breaks`) (B delta #6). |
| 11 | Why does Robinhood have its own ClickHouse? | A **deployment choice, not a code constraint**. The manifest says "the Solana ClickHouse is the single hottest pod in the tenant … the lane can be sized, restarted and wiped without touching the Solana charts" (founder checkpoint F5). Only the database name `pulse_evm` is a literal; the server URL is free configuration (A §1, §5c). INFERENCE: the database separation is what the schema needs (different numeric domains in MV bodies); the server separation is a testing-cluster capacity convenience. |
| 12 | How do queries reach ClickHouse? | Directly, with no proxy, router or read replica. The ClickHouse users are the shared `trenchers` user (56-per-user concurrency cap), `st_ai_ro` for AI SQL, and admin `evm` for both evm binaries. **st-indexerd HTTP** uses a shared client for candles and **a new client per call** for trades, traders, search, dev-tokens and holder_book. **st-api** uses reqwest with a 150 s timeout. **evm-api** runs `FINAL`/`argMax` reads at 10 s / 3 GB. Interactive/background priority profiles are defined and **selected by nothing** (C §5; B §4.6). |
| 13 | How do user-facing servers communicate with the backend? | The browser holds 4–5 first-party base URLs (`VITE_API_BASE_URL`, `VITE_WS_URL`, `VITE_PULSE_WS_URL`, `VITE_PULSE_HTTP_URL`, plus `VITE_HOOD_API_BASE_URL` on ft-1 or `VITE_ARENA_API_BASE_URL` on main), i.e. 4 hosts. st-api calls only st-ai over internal HTTP; it couples to the indexer and botd **only through Redis and ClickHouse**. st-ws-server reads Redis pub/sub and calls the indexer in-cluster for search and candle lanes. st-botd is reached only via Redis (`botcmd`, `botd:status`, `bots:events`) (C §1–§2). |
| 14 | Which components are stateful? | **Persistent:** ClickHouse ×1 (prod), ×2 (ft-1); Redis (prod RDB 15 min; ft-1 none); Postgres/Supabase. **In-RAM, significant:** st-indexerd (857,558 cards, 12–14 GB, `(epoch, tick)`, candle rings, image cache lost per deploy); evm-indexer (insert-once set, holder ledgers, cohorts, snipers, bundlers, vitals, curve registry, unbounded block-time cache); st-botd (bot tasks, contention state). **Per replica:** st-api (OrderManager, DashMaps, SniperEngine spend limit), st-ws-server sessions and rings, evm-api caches (B §11.1; A §10, §14; C §8). |
| 15 | Where are the single points of failure? | 1. **The `dataarm8` node** (indexer + Redis, non-zonal PV). 2. **The st-indexerd singleton** (ingest + persistence + tee + all market-data HTTP). 3. **Redis ×1** (bus, locks, money guards, snapshot). 4. **ClickHouse ×1** with no backups; the indexer crash-loops at boot without it. 5. **Supabase primary** (auth checks Postgres per request; a failed epoch mint silently disables the board publisher for the term). 6. **st-botd ×1**, no lease. 7. **st-ai ×1**. 8. **One LaserStream key**; **one Alchemy key**. 9. **The tee chain** for every non-prod environment. 10. **One region**. 11. **ft1evm single node** for the entire EVM lane (B §11.3; C §8; A §14). |
| 16 | Which components can currently be horizontally scaled? | st-api (HPA 2–3, bounded by Supabase; maxReplicas was cut 6→3 when Supabase saturated) and st-ws-server (HPA 2–3; memory-bound, ~2–2.5 k `/pulse` sessions per pod). evm-api in principle (stateless), but each replica multiplies Alchemy calls and ClickHouse load under one 4 GB user cap (C §8; A §10). |
| 17 | Which cannot? | **st-indexerd** (single subscriber, RAM registry, per-process clock; standby manifests exist but are unapplied). **evm-indexer** (no lease; two writers would double-fold MVs, oscillate the read-modify-write watermark and double-publish). **ClickHouse** (no replication or Keeper). **Redis** (single, no replica). **st-botd** (refuses multi-replica). **st-ai** (singleton). **st-api background writers** (leader-gated; SniperEngine unguarded per replica) (B §7; A §10; C §1.1). |
| 18 | How are chain reorganizations handled? | **Solana:** not at all on the apply path. Commitment is `processed`; there is no un-apply in the registry and no `ver`/`is_deleted` on `pulse.trades`. J7 recount measures phantom rows (11,879 in 7 d, D §6.2) but nothing purges them. `SlotGate` exists only in design documents (B §5.5–5.6). **EVM:** avoidance by lag only (safe depth 8 blocks ≈ 0.8 s). `block_hash` is parsed then dropped; nothing compares hashes; `removed:true` Pons logs are ignored; `build_tombstone` has zero callers. **A socket-seen trade in an orphaned block stays in `trades`, in the candle and `trader_daily` MVs, and in pushed frames forever.** The only retraction is the RAM live Transfer overlay (A §7). |
| 19 | How are duplicate events handled? | **Solana:** ClickHouse RMT collapses raw rows at merge; a content-hash dedup token protects identical retried batches only; an R12 probe protects armed boot bands; **the RAM registry has no signature dedupe**. Three paths double-fold additive MVs permanently: the SDK 31-slot replay with no band armed, venue trades inside a resume band, and `gap_heal` re-inserting a mostly committed range unfiltered (B §5.3–5.4; UNVERIFIED in data). **EVM:** `pending` map + insert-once set keyed `(block_number, log_index)` **without `tx_hash`** (so after a same-index reorg the canonical trade is refused); RMT(ver) sort key includes `tx_hash`; no dedup token; backfill re-walks after a failed floor commit re-insert and double-fold MVs (A §8, §6). |
| 20 | How do retries work? | **Solana:** LaserStream supervisor 1→30 s backoff, SDK 240×5 s hidden retries; ClickHouse 3 retries (1/4/16 s) + ≤ 60 s saturation back-off, then drop → `gap_heal`; publish errors drop the batch (B §1.1, §Q6). **EVM:** RPC 4 attempts 150 ms doubling (a hung request never returns because there is no timeout); WSS reconnect 1–32 s; ClickHouse commit retried every 2 s with the retained buffer; publisher Redis reconnect 0.5–30 s (A §9.1–9.2). **st-api:** Redis calls have no response timeout; `swap:idem` fails open on error (C §6; B §3.4). |
| 21 | What happens when downstream services are unavailable? | **ClickHouse slow:** the Solana writer's serial loop stops draining, the 100 k channel fills, live rows drop and the watermark regresses into heal re-inserts (risk of MV double-fold). The EVM main loop blocks on inserts with no timeout and ingest freezes. **st-ws down:** EVM frames `PUBLISH` to no subscriber, counted as success and never resynced. **Postgres down:** st-api/botd cannot boot (migrations at boot), and a new indexer leadership term cannot mint its epoch, so the board publishes nothing (B §11.2; A §9.3). |
| 22 | What happens when Redis goes down? | **Redis dead:** st-api, st-ws-server and st-botd **cannot start**. Running st-ws sockets stay up but every plane goes silent with no replay. `/trade/swap/prepare` fails; **`swap:idem` and rate limits fail open**; manual bot buys/sells are lost; **bots receive no signals and do not buy**. The indexer's publishes are fenced and dropped (`LockVacant`) until it re-acquires. The sub-traces disagree on whether lease loss exits the process (code 70) or keeps sticky leadership — UNVERIFIED which path dominates. **Redis empty:** `botcmd` group recreated at `$` (unconsumed commands silently lost), in-flight `swap:intent` lost (a landed trade is never recorded), leaderboards gone permanently, `wallet:created` gone, registry cold if the indexer restarts. **Redis black-holed:** no timeouts, so requests **hang for minutes** and fail-open/closed postures never fire; possible st-api double leaders without fencing (B §3.1–3.4, §11.2). **EVM:** a dead Redis only drops frames; a **black-holed** Redis freezes evm-indexer on its inline wanted-set read (A §9.3). |
| 23 | What happens when ClickHouse goes down? | **Prod Solana:** RAM-first routes keep serving; history, candles and holders fail; live rows drop after retries and are healed later; **an indexer restart while ClickHouse is down crash-loops** (`ensure_clickhouse_schema_from_env` has no retry), taking the board, pulse HTTP and all live data down. **Data loss is unrecoverable** beyond what can be re-walked from the chain, because prod has no backup of any kind (D §6.3). **EVM:** every evm-api route fails (no RAM read model); ingest holds the watermark and resumes safely; the socket-row buffer grows without bound (B §11.2; A §9.3–9.4). |
| 24 | What happens when an indexing worker dies? | **st-indexerd:** kubelet restart → wait ≤ 30 s for the unreleased lock → hydrate from `registry:snapshot` → `ensure_schema` + CH backfill → then bind HTTP: a **60–90 s outage** of board, terminal, search and images. Ingest resubscribes at the **live edge** (resume disabled), so the hole is healed into ClickHouse only, never into RAM or tee consumers. st-botd sees no signals meanwhile. 15 rollouts in 7 days (D §6.1) means 15 such gaps. **evm-indexer:** RAM ledgers, cohorts, snipers and pending `block_buys` are lost; cohort figures are refused until catch-up replays; blocks above the durable watermark are re-walked. **A hung evm-indexer is never restarted**, because it has no liveness probe (B §11.2; A §6, §9.2). |
| 25 | What happens when a server or region disappears? | **st-api / st-ws pod:** the other replica serves. **dataarm8 node:** indexer + Redis together, cold registry, lost locks, no bus; recovery = node replacement + PV reattach + RDB (≤ 15 min stale). **Region:** everything is gone. Staging lives in the same cluster and consumes the prod tee, so it is not a DR site. The FE on Vercel stays up talking to nothing. Precedent: the 2026-08-02 Azure live-migration froze the only serving node for 13 min (memory `azure-live-migration-outage`) (B §11.2). |
| 26 | How is historical data handled? | **Solana:** `pulse.trades` 1.46 B rows / 231 GiB. 40 days are on local SSD (92.5 GiB; the TTL move looks lagged against 30/60-day settings) and 870 M rows / 138 GiB are in Azure Blob with 1,365 parts. Rollups include `candles_1s` (196 M rows), `mint_daily` and `trader_pnl_daily`. `gap_heal` walks `getBlock(s)` for holes; backfill/to-genesis walkers exist. **No backups** (D §6.3; B §4). **EVM:** a downward backfill cursor to head−1,000,000 blocks (~28 h at 10 blocks/s, DERIVED 1,000,000 ÷ 9.86 ÷ 3,600 ≈ 28 h). No cold tier, no TTL. A holder catch-up replays transfer history per token (A §6). |
| 27 | How is real-time data handled? | **Solana:** RAM registry → `board:pulse` at ≤ 10 Hz (54 KB/s measured, D §6.2), `pulse:events` per-card frames, `room:events` msgpack, `signals:trades` to bots; st-ws-server relays with a ≤ 15 s ring and conflation; clients resume by `(epoch, tick)`. **EVM:** `robinhood:pulse:events` (49 msg/s, ~34 KB/s in ft-1, D §3) → st-ws rooms `robinhood:{token}` / `robinhood:board`; the FE board is still a **4 s HTTP poll** plus rooms, and signed-out users get polling only (C §2–§3). |
| 28 | How is data freshness measured? | **Solana (Prometheus):** `st_indexer_ingest_lag_ms` (p50 1.57 s, p99 2.49 s), `st_indexer_publish_lag_ms` (p99 620 ms), `st_indexer_ch_last_insert_timestamp_seconds` (3.5 s), `st_indexer_watermark_age_secs` (59 s), `ws_pulse_age_seconds`, `botd_control_consume_lag_seconds`. There is no ClickHouse insert-latency metric (B §Q10; D §10). **EVM:** **no metrics at all.** Freshness is a stdout `behind=` line (constant 8 = safe depth) and a per-token `/status`. Measured block→ClickHouse is p50 2.44 s, p99 3.54 s (D §2.6; A §11). |
| 29 | How does the system handle backpressure? | Five incompatible policies with no end-to-end contract. **Block the provider socket** (Solana lanes; 0 saturations and max depth 192 of 4,096 in 7 d, D §6.2). **Drop and count** (CH channel, tee sinks, room egress, wallet pub, EVM socket channel, EVM publisher). **Drop silently** (Redis publish errors, Redis server output-buffer limits: 104 disconnects in prod). **Retain unboundedly** (EVM writer buffer; **redis-rs pub/sub consumer buffers**, the OOM class). **Hang** (every call without a timeout). Conflation per session exists only at the ws relay (B §Q6; A §9.4–9.5). |
| 30 | What assumptions are hard-coded around a single chain or workload? | **`[main]`:** `TokenMint`/`WalletAddress` wrap `solana_sdk::Pubkey`; `lamports` appears 1,791× in st-api and 1,243× in st-db; no `chain` in Redis keys or WS frames; `pulse.trades`, `creates` and candles have no `chain` column (only `token_card` and `wt.*` do); ws resync lane accepts base58 only; Postgres has no chain columns; `REGION` means bot shard and defaults to "us-east" (B §8.5; C §4). **`[rh]`:** Pons venue addresses and topics compiled in, a test pinning exactly 4 topics, a Robinhood-only verified quote table (other chains price nothing), WETH/USDG/V3 constants, `check_chain` = one chain per process (CI asserts `/base/pulse` 404), `ST_EVM_CHAIN_ID` never verified, Alchemy-only method, `WS_CHAINS` defaulting to `robinhood`, `HOOD_*` FE constants and **address-shape chain detection** that cannot tell Base from Robinhood (A §12; C §2, §7b). |

---

## 4. Component evaluation

| Component | Current role | Scaling problem (workload → bottleneck → dimension) | Failure mode | Future role (`target-architecture.md`) |
|---|---|---|---|---|
| **Redis** | Only live bus (pub/sub); only checkpoint of derived state (`registry:snapshot` 820 MB + ledger 239 MB); leader locks (1 fenced + 6 unfenced); money guards (`swap:idem` fail-open, `swap:intent` sole copy); `botcmd` control stream; sole-copy checkpoints and leaderboards; caches; EVM wanted set | **Not CPU** (0.16 cores). **Memory:** snapshot size ∝ cards (857 k, +43 % in two days) + bot fan-out buffers → at `maxmemory` today (peak 1.96 G / 1.95 G) → scales with **cards × chains** if each chain's fold checkpoints here. **Ingress:** 44.7 MB/s in vs 6.0 MB/s out, dominated by bot-event fan-out (aggregate `bots:events` to zero consumers + ~230 per-bot channels) → O(publishes × subscribers) and 104 output-buffer disconnects → scales with **bots and sessions**. **Client:** unbounded redis-rs buffers → consumer RSS → scales with **message rate × slow consumers**. **Topology:** every relay subscribes to every channel → scales with **chains × relay pods** (D §7; B §Q6) | Down: three services cannot boot; bus silent; bots blind; `swap:idem` fails open. Empty: control commands, intents and leaderboards lost. Black-holed: minutes-long hangs, possible double leaders. `noeviction` at full: snapshot writes and lock refresh refused | Split by durability class: disposable in-region `redis-rt` (bus, caches, interest sets) and persistent home-only `redis-coord` (fenced leases, money rate limits, short intents, control stream; fail closed). No checkpoints, no sole copies, no aggregate bot fan-out (ADR-002) |
| **ClickHouse** | Durable history and rollups for both lanes, written directly by ingest (and by st-api); read directly by the indexer, st-api and evm-api; single node per lane; no replication, Keeper or backup | **Reads, not writes.** 1.08 M SELECTs/day = 2.28 concurrent on 4 vCPU; per-mint queries read 15–30 M rows because the sort key is `(slot, signature, event_index)` while serving filters by `mint`; one bundle-detection shape uses ~1.1 cores continuously → **query count × bytes scanned**, which grows with **users × tokens viewed**, not chains. Write path ~275 KB/s uncompressed. **EVM write amplification:** holder snapshot rewrites of 392 M rows/day for 1.3 M trades/day → 142 GiB/day of merges → scales with **tracked tokens × holders × walk cadence**, not chain activity (D §6.3, §2.3) | 2,476 60 s timeouts/day (0.23 %), 1,089 row-limit and 336 byte-limit rejections, memory at limit; reads and inserts share one user; indexer boot crash-loops when ClickHouse is down; disk or PV loss is unrecoverable (no backup); ft-1 Solana disk full in ~6–7 days | One cluster per home region, 1 shard × 2 replicas + 3 Keeper; database per VM family, `chain` first in keys, chain = placement unit; **query-shaped tables and rollups first**, backups immediately; confirmed view only; chproxy with per-workload users; no point lookups at scale (ADR-005) |
| **Indexer — Solana** | Ingest + 15-venue decode + RAM fold + ClickHouse writer + Redis publisher + tee source + 26-route public HTTP API, in one leader-locked process | Vertical only. RAM ∝ cards (~16 KB/card all-in, 12–14 GB) → grows with **tokens alive**; CPU 1.8–2.7 cores; serving QPS lands on the ingest process (terminal HTTP doubled to 3.8 req/s) → **users**; one process means read capacity cannot scale separately | Every deploy or crash is a 60–90 s outage of all market data (15 rollouts / 7 d); resume disabled → permanent RAM holes; ClickHouse down at boot → crash loop; lock not released on shutdown adds ≤ 30 s | Split into `st-ingest-svm` (provider → raw spool + canonical events), `st-state` (fold, checkpointed by cursor), `st-sink` (confirmed view → ClickHouse) and `st-market` (replicated read model) (ADR-003, -008, -011) |
| **Indexer — EVM (Robinhood)** | Walk-as-truth ingest + socket head start + Pons decode + holder ledger + cohorts + ClickHouse writer + Redis publisher + image mirror in **one sequential task**; evm-api reads ClickHouse per request | Single task means any hung await (RPC, insert, Redis — none have timeouts) freezes everything → a **per-process ceiling, not a per-chain unit**. Per-walk RPC cost grows with **tracked tokens** (≤ 1,000 → ≤ 10 Transfer `getLogs` per walk) and on-chain metadata queues, against one key with no budget. At ~10 blocks/s the loop never idles, so idle-only work (live commit, backfill) starves (A §2.3, §9.2). Adding chain #2 = second deployment + venue code (~11 k "mixed" lines assume Pons) | Silent stall with no probe; orphaned socket trades persisted forever; wrong dedupe key refuses canonical trades after reorgs; backfill floor failure double-folds MVs; unbounded block-time cache and launch maps | `st-ingest-evm` (per-chain process, sequencer feed / receipts, parent-hash finality tracker, ≥ 2 providers, deadlines everywhere) + Pons as a venue decoder plugin; holder and cohort state in `st-state`; evm-api replaced by `st-market` (ADR-006, -009) |
| **API / serving** | Four surfaces with different contracts: st-api (HPA 2–3), st-indexerd HTTP (singleton), evm-api (per chain, unauthenticated), st-ws-server (relays); FE holds 4–5 base URLs; chain by address shape | Every chain adds a host and FE constant; market reads bound to the ingest singleton; st-api checks Postgres on every authenticated request → **Supabase connection budget × replicas** (HPA cut 6→3); no timeouts or load-shedding → slow dependencies turn into queued requests; paid Helius RPC per public request on `/holders`, `/top-traders` → **provider credits × anonymous traffic** | Deploy outage of market data; Cloudflare 504s under dependency slowness; anonymous WS with no Origin/per-IP limits; plaintext origin leg; `ST__SERVER__ENVIRONMENT` unset (prod likely runs "development": Swagger exposed, CORS-`*` assert disarmed) | One multi-chain `st-market` (read models + chproxy + CDN cache contract), st-ws-server validating chains against the registry, st-api for users/money with timeouts and fail-closed guards; chain in path; origin TLS (ADR-008) |
| **RPC / providers** | Solana: one LaserStream subscription (fra) + Helius RPC (25 req/s); Robinhood: one Alchemy key; non-prod: the tee | Credits: **Helius 134 % of plan** this cycle; LaserStream is 68 % of credits at 504 GB/day uncompressed on the wire (whether billing is on compressed bytes is an open question). Cost is **linear in chains and in filter breadth**. EVM: no client-side budget, two duplicate whole-chain rate scans every 30 s (D §9; A §2.3) | Provider outage = chain dark until manual action (SDK hides ~20 min of retries); fallback not armed; chain id not verified on EVM (a wrong URL indexes another chain under `robinhood`) | ≥ 2 providers per chain in the chain's home region, raced or failover, per-chain budgets and circuit breakers; sequencer feed for Orbit chains; raw spool reduces replay dependence (ADR-006, -013) |
| **Queue / stream** | None between decode and consumers: in-process `broadcast`/`mpsc`, Redis pub/sub between processes (at-most-once), the raw-bytes tee between environments (no replay), `botcmd` Redis Stream for control | Every consumer is bound to one process's lifetime; a new consumer type (second region, notifications, a state builder elsewhere) has nowhere durable to attach; replay = re-walk the chain via RPC (credits, rate limits) | Loss is silent except for counters; non-prod copies drift (4–10 % short); deploy gaps permanent in RAM | Canonical per-chain event log (`evt`, `ctl`, `rt` topics) on a managed Kafka-protocol broker, identity by chain cursor; raw spool behind it (ADR-003, -004, -014) |
| **Storage (object / cold)** | Azure Blob cold tier for Solana `trades`/`transfers` (1,365 and 1,141 parts); nightly Parquet export code; image CDN in Blob; **no ClickHouse backups**; EVM no tier and no TTL | Blob cost is operation-dominated (merges, moves) × chains; system logs occupy as much disk as data on test clusters (~18 GiB ft-1 Solana CH, ~9 GiB clickhouse-evm) | Loss of the ClickHouse PV = loss of all history older than re-walkable; ft-1 disk exhaustion ~2026-09-20 | Raw spool (7 d hot, 30 d cool); ClickHouse SSD 30 d → Blob 180 d → Parquet; backups in a separate storage account with drills; system-log TTLs (ADR-010, -013) |

---

## 5. Why this breaks at multi-chain, multi-region, high scale

The mechanisms below are concrete. "Redis won't scale" is not one of them; Redis uses 0.16 cores.

1. **A chain is a fork of the stack, so N chains means N stacks drifting apart.**
   - Robinhood needed its own crate (37.3 k lines), ClickHouse, API binary, ingress host, FE base URL and constant, and a WS relay feature that exists only on a diverged branch.
   - Chain #2 with a different launchpad hits the ~11 k lines where generic mechanics and Pons semantics are interleaved (A §12). It also needs a second deployment, because `check_chain` serves one chain per process.
   - Every correctness fix (dedupe key, reorg handling, timeouts) must then be applied N times, in N codebases that are already 300+ commits apart.
   - **Scaling dimension:** engineering and operational surface, linear in chains.
2. **No boundary exists where a fact becomes durable and replayable, so every new consumer or region re-couples to the singleton.**
   - A second region, a standby, a notification writer or a testing environment can only attach to lossy Redis channels or the no-replay tee, or re-read ClickHouse.
   - Resume is disabled in prod, so the gap each deploy opens is never replayed into RAM.
   - Non-prod copies are already 4–10 % short of prod.
   - **Scaling dimension:** consumers × environments × regions.
3. **Derived state is checkpointed into a shared, memory-bounded Redis.**
   - At 857 k cards and 1.06 GB of snapshot + ledger, one chain already fills Redis alongside bot fan-out.
   - A second Solana-class fold, or holder/cohort state for EVM chains checkpointed the same way, adds GBs per chain on the one Redis that also holds money guards and locks.
   - When the snapshot fails, the recovery is a cold registry; ft tenants copy another environment's hash.
   - **Scaling dimension:** cards × chains, in a store with the wrong durability contract.
4. **Serving reads come from the ingest singleton, so read capacity and deploy safety cannot scale.**
   - Terminal HTTP doubled in two days, and all of it lands on one pod that also ingests.
   - A region cannot serve `/pulse` or `/terminal` without either proxying to Frankfurt or running a second full indexer, which means a second provider feed.
   - **Scaling dimension:** users × regions.
5. **ClickHouse cost is driven by query shape and write amplification, not by chain throughput.**
   - Per-mint reads scan tens of millions of rows because the sort key does not match access.
   - EVM holder state is rewritten wholesale into ClickHouse at ~300× trade volume.
   - Both grow with **tokens viewed and tracked**, not with blocks, so adding chains or users multiplies a cost that no replica removes.
   - All readers share one user with the writer, so reads kill writes, which was observed on ft-1 as Code 241 insert failures (A §9.5).
6. **Correctness errors become permanent the moment anything is made durable.**
   - Double-folded MVs, orphaned socket trades and a dedupe key that refuses canonical data cannot be fixed by replay today, because replay passes through the same code paths.
   - With more chains and faster chains (Solana moving to 200 ms slots and Alpenglow finality on 2026-09-28; Robinhood at 101.5 ms blocks), the number of height transitions per second rises, and so does the rate of these errors.
   - **Scaling dimension:** heights per second × chains.
7. **Money and coordination assume one Redis and one region.**
   - `swap:idem` (SET NX, fail-open), `swap:intent`, six unfenced leader locks, rate limits and the wall-clock `seq` fence on bot commands all break under a per-region Redis split: double execution, double leaders, per-region rate budgets.
   - Every authenticated st-api request hits the Postgres primary.
   - Multi-region therefore requires an explicit home-only coordination plane, not a copy of today's Redis.
8. **Backpressure is five incompatible policies with unbounded buffers and missing timeouts.**
   - Under a 10× burst, the first policy to trip is not a designed one. It is an unbounded redis-rs consumer buffer (OOM), an EVM task hung on a black-holed call (silent freeze), or the ClickHouse writer turning slowness into drops and then into double-folds.
   - More chains mean more such processes; more regions mean more black-hole-prone links.
9. **Observability stops at Solana.**
   - The EVM lane exports zero metrics and has no liveness probe; the testing cluster has no Prometheus.
   - A platform that adds chains by deployment must add per-chain metrics by the same deployment, or the first signal of a dead chain is a user.
10. **Provider cost is already the binding linear cost.**
    - Helius is at 134 % of plan with one chain.
    - Duplicating feeds per region, or keeping duplicate whole-chain scans per EVM binary, multiplies the one line item that cannot be engineered away.

---

## 6. What is already right and must be kept

- **The tee's topology idea** (one provider subscription, many derived consumers) is right. Its transport (raw bytes, plaintext, no replay, no identity) is wrong; the raw spool plus canonical log replace it.
- **The rev-5 board protocol** is the right real-time contract: indexer-owned `(epoch, tick)` diffs, snapshot-at-tick, stateless relays and client resume. `st-state` keeps it per chain.
- **"Walk is truth, socket is latency" on EVM** is a better ingestion contract than Solana's "socket is truth". It becomes the confirmed/provisional tier split in the canonical contract, provided socket rows stop going to ClickHouse.
- **`pulse_evm` puts `chain` first in every sort key, with a CHECK constraint.** A database per VM family is the right storage isolation; only the separate *server* is incidental (A §5c, §12).
- **`st_common::redis_keys::channel_for(chain, base)`** (`[rh]`) and chain-scoped rooms (`{chain}:{token}`, `{chain}:board`) are the right naming; they must land on `main` behind a registry.
- **The Solana slot ledger (J1) and finalized recount (J7)** are the right measurement primitives for fork awareness. Recalibrate them; do not replace them.
- **Lua write fencing plus a Postgres epoch** on the indexer publisher is a correct fencing pattern to reuse for `st-state` and `st-ingest` leases. The hidden dependency (a failed epoch mint silently disables publishing) must become an alert.
- **Deadline-bounded enrichment and single-flight caches in evm-api**, and the measured spill/kill rule (spill ≥ 2× peak, kill ≥ 2× spill), are good local practice to carry into `st-market`.
- **Testing tenancy** (`spawn.sh`, per-tenant pools, quotas, janitor, ops Testing Controller) is already a repeatable deployment pattern; the same mechanics extend to "a chain" and "an edge region".
- **Cloudflare-only origin source ranges** and Cloudflare as the edge are right; the plaintext leg is the defect.

---

## 7. Live operational risks found during the inspection

These are not architecture, but they are true today and several are time-bound. They belong to migration Stage 0.

| Risk | Evidence | Urgency |
|---|---|---|
| **Prod ClickHouse has no backup of any kind** (231 GiB trades): `system.backups` empty, no CronJob, no volume snapshots, no sidecar on the running pod | D §6.3 | immediate |
| **Prod Redis at `maxmemory`**: peak 1.96 G vs 1.95 G, `noeviction`, 104 output-buffer disconnects; aggregate `bots:events` still published to zero consumers | D §7; B delta #9 | immediate |
| **ft-1 Solana ClickHouse disk ~full around 2026-09-20**: 70.3 % used; 30-day TTL needs ~73 GiB on a 64 Gi PVC; system logs ~18 GiB | D §5 | days |
| **ft-1 Redis persistence fully off** (`save ""`; was `save 900 1` on 09-12) | D §3 | days |
| **`ST__SERVER__ENVIRONMENT` set nowhere** (manifests, `config/default.toml`, SOPS key names). INFERENCE: prod runs as "development", with Swagger/OpenAPI exposed and the CORS-`*` production assert disarmed | C §1.1; verified by grep on `[main]` | high |
| **Plaintext Cloudflare→origin leg** carrying JWTs, swap payloads and WS frames | C §4 | high |
| **Solana Alpenglow scheduled 2026-09-28** (~150 ms finality, no vote transactions), slot time moving 400→200 ms (measured ~316 ms), tx v1 layout. Decoders and commitment logic hard-code today's semantics | E §0.3 | 2 weeks |
| Prod and test ClickHouse versions differ (24.8.14 vs 25.3.8), so test results do not transfer 1:1 | D §6.3 | medium |
| `pulse_evm` MVs absent on the running ft-1 pod (candles computed from trades at read time); intent unconfirmed | D §2.2 | medium |
| Helius at 134 % of plan; prepaid credits nearly exhausted at cycle end | D §9 | cycle |
| evm-indexer can freeze silently (no timeouts, no probe) | A §9.2 | testing |
| Robinhood branch would re-arm the 09-09 resume outage if deployed to prod | B §1.2 | before any merge |

---

## 8. Documentation drift worth knowing about

| Source | Says | Reality |
|---|---|---|
| Prod Redis manifest header | no durable money state in Redis | `botcmd` stream, `swap:intent`, `swap:idem` (B delta #11) |
| `k8s/staging/apps/services.yaml` tee comment | nothing consumes the tee | staging and ft tenants consume it (B delta #12) |
| Rev-1 package / memory notes | LaserStream SDK defaults to gzip+zstd | `ChannelOptions` derives `Default` ⇒ no compression requested (B §1.1); whether Helius bills compressed bytes is an **open question** |
| `bootstrap.sh`, `migrate.sh` headers | migrations 0051–0053 / 0051–0066; workflow `deploy-ft-evm.yml` | 0051–0072; the workflow is `deploy-ft-1st.yml` (A §1) |
| `st-api.yaml` comment | HPA min 1 max 4 | min 2 max 3 (C §1.1) |
| Service hostnames in repo docs | `api.`, `ws.`, `pulse.`, `-staging` | unreliable; the Cloudflare audit reports `*-production` names (C §2, OUT-OF-REPO) |
| ADRs and rev 1 | `SlotGate` | not in either codebase (B §5.6) |

---

## 9. Rev-1 claims corrected by this revision

| Rev-1 claim (2026-09-12) | Correct as of 2026-09-14 | Evidence |
|---|---|---|
| Evidence base `origin/robinhood` @ `6661c87d5` describes the platform | robinhood is a diverged branch; prod is `main` @ `3f057dbae` | B preface |
| Prod st-ws-server already relays `robinhood:pulse:events`; chain namespacing is platform code | Prod ws-server is Solana-only; `channel_for`, `WS_CHAINS`, chain rooms are `[rh]`-only | C §10; B delta #1 |
| EVM lane uses Redis for pub/sub only; evm-api never touches Redis | Two names: pub/sub **plus** the `robinhood:holders:wanted` ZSET written by evm-api and read inline by evm-indexer | A §4 |
| 11 evm-api routes; 4 frame kinds | 17 routes + `/healthz`; 8 frame kinds | A delta |
| `/robinhood/pulse` reads 7.1 M rows in 9.9 s vs a 10 s cap | Fixed: avg 2.8 s, max 6.8 s, reads 12.2 M rows; no timeouts since 09-12 18:43 | D §2.4–2.5 |
| clickhouse-evm 212 m CPU | 928 m (4.4×), driven by holder snapshot rewrites (392 M rows/day) | D §2.3 |
| `registry:snapshot` is 1.5 GB | 819.6 MB (+ 239 MB ledger); 1.5 GB was the whole database | D §7 |
| 600 k cards, ~7.5 KB/card | 857,558 cards; ~16 KB/card all-in (DERIVED 14.1 GB ÷ 857 k) | D §6.2 |
| Prod ClickHouse backup sidecar exists but unverified | No backup of any kind | D §6.3 |
| One writer task per ClickHouse table | One serial `writer_loop` for 22 kinds | B delta #4 |
| st-api only reads ClickHouse | st-api also writes `wt.fills`, `wt.token_identity`, `pulse.ingest_breaks` | B delta #6 |
| Seven st-api leader locks | Six Redis locks | B delta #7; C §1.1 |
| ws-server subscribes aggregate `bots:events` | Per-user subscriptions; aggregate still published to zero prod consumers | B delta #9 |
| Robinhood block time / finality undocumented | Arbitrum Orbit L2 (L2BEAT), measured 101.5 ms blocks, ~750 logs/s, public sequencer feed | E §2.13 |
| WS egress 118 KB/s per session | ~100 KB/s per session (3.39 MB/s at 34 sessions; 7 d peak 5.7 MB/s) | D §8 |
| Helius ~106 % of plan | 134 % | D §9 |
| ft-1 Redis RDB `save 900 1` | Persistence off | D §3 |
