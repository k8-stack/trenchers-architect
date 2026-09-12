# Current-state analysis

*What `ft-1` and the Robinhood lane actually are, derived from code (`origin/robinhood` @ `6661c87d5`, `origin/main` behaviour where the two agree) and from the live cluster on 2026-09-12. Evidence lives in `research/code-trace-evm-lane.md`, `research/code-trace-solana-lane.md`, and the live measurements in `scaling-and-capacity-model.md` §1. Every claim below is CODE (file:line), LIVE (kubectl/ClickHouse/Prometheus on the day), or INFERENCE (labelled).*

---

## 0. The one-paragraph answer

The mental model `Blockchain → Redis → ClickHouse → API` is **not what the code does**, and correcting that is the first result of this analysis. On both lanes the pipeline is `Provider → one in-process indexer (decode + fold in RAM + direct batched ClickHouse writes + its own HTTP API) → Redis as a fan-out bus and, on Solana, as the fold's restart snapshot → st-ws-server relays → browser`. Redis is never on the path to ClickHouse. What Redis *is* on the path to is (a) every live frame a browser sees, (b) the Solana registry's only persisted form (`registry:snapshot`, 1.5 GB in prod, 849 MB in ft-1), (c) leadership, fencing and money-side coordination, and (d) the pool address books the swap router reads. The architectural problem is therefore not "Redis as a pipeline stage"; it is that **each chain is a private vertical stack** (its own indexer process that is simultaneously ingester, state builder, historical writer and serving API; its own ClickHouse; its own read API; its own FE base URL), with **no durable, replayable boundary between decoding and everything downstream**, and with **derived state persisted nowhere except a Redis hash**. That shape works for one Solana lane and one small EVM lane in a test namespace. It does not turn into N chains × M regions by configuration, because every one of those four couplings has to be re-done per chain.

---

## 1. What ft-1 is

### 1.1 Topology (LIVE 2026-09-12)

AKS cluster `staging` in resource group `trenchers-testing` (Germany West Central), Free-tier control plane, k8s 1.34.10. Kubectl context `trenchers-testing`. Tenants `ft-1`, `ft-2`, `ft-3`, each on its own tainted `ft<N>app` (D2ps_v6) and `ft<N>data` (D2/D4ps_v6) pools; ft-1 additionally owns `ft1evm` (D4ps_v6, taint `workload=ft-1-evm`). Shared: `apptest` (System pool: ingress-nginx, `feed` namespace, `testing-system` janitor). Ingress-nginx LB `48.201.225.136`; hostnames `t-{api,ws,pulse,hood}-ft-1.trenchers.ai`, Cloudflare-proxied with a flexible-SSL rule (`k8s/testing/docs/README.md:147-167`).

| Pod (ft-1) | Kind | Node | Image | CPU / RSS (LIVE) | Role |
|---|---|---|---|---|---|
| `st-indexerd` | Deployment ×1, `Recreate` | ft1data | `st-indexerd:6661c87` | 915 m / 4.0 GB | Solana ingest (tee consumer) + registry + CH writer + `/pulse`,`/terminal` HTTP + re-serves the tee |
| `clickhouse-0` | StatefulSet ×1, 64 Gi PVC | ft1data | altinity 25.3.8 | 283 m / 6.0 GB | `pulse.*` (92.5 M trades, 34 G disk, 55 %) |
| `redis-0` | StatefulSet ×1, 4 Gi PVC | ft1data | redis:7-alpine | 39 m / 883 MB | bus + snapshot + locks (52 k keys, 22 channels, AOF off) |
| `postgres-0` | StatefulSet ×1, 8 Gi PVC | ft1app | timescaledb pg17 | 8 m / 188 MB | users, bots, money |
| `st-api` | Deployment ×1 | ft1app | `st-api:6661c87` | 65 m / 49 MB | REST, auth, money paths |
| `st-ws-server` | Deployment ×1 | ft1app | `st-ws-server:6661c87` | 30 m / 17 MB | WS relays (Solana + `robinhood:pulse:events`) |
| `st-botd` | Deployment ×1 | ft1app | `st-botd:6661c87` | 32 m / 20 MB | bots |
| `st-ai` | Deployment ×1 | ft1app | `st-ai:6661c87` | 2 m / 139 MB | AI service |
| `clickhouse-evm-0` | StatefulSet ×1, 64 Gi PVC | ft1evm | altinity 25.3.8 | 212 m / 3.1 GB | `pulse_evm.*` only (3.85 M trades, 10 G disk) |
| `evm-indexer` | Deployment ×1, `Recreate` | ft1evm | `evm-indexer:6661c87` | 93 m / 267 MB | Robinhood ingest + CH writer + Redis publisher |
| `evm-api` | Deployment ×1 | ft1evm | `evm-api:6661c87` | 2 m / 26 MB | Robinhood read API (`t-hood-ft-1`) |

ResourceQuota `tenant-budget`: requests 5,450 m / 6,750 m CPU, 23.1 / 25.5 GiB memory used. No Prometheus, no Loki, no alerts in this cluster (`k8s/testing/docs/README.md:188-192`). Deploys: `deploy-ft-1st.yml` builds seven arm64 images on a 16-core runner, rolls the app tier, rolls `st-indexerd`, then applies the EVM lane only if a `workload=ft-1-evm` node is Ready (`.github/workflows/deploy-ft-1st.yml:592-661`). Last four deploys were all from branch `robinhood`.

### 1.2 Where ft-1's data comes from

- **Solana:** not from Helius. ft-1's `st-indexerd` is a **tee consumer**: `ST_INGEST_SOURCE` and `ST_TEE_ENDPOINT` come from the `indexer-ingest` ConfigMap (`k8s/testing/tenant/ft-extras.yaml:360-372`), pointing at staging's internal-LB tee, which is itself a consumer of production's tee. Chain of record: **prod Frankfurt (Helius LaserStream, region `fra`) → staging (re-serves) → ft-1 (re-serves) → ft-2/ft-3**. The tee forwards **raw prost-encoded Yellowstone `SubscribeUpdate` bytes** at 100 % sampling (`ST_TEE_SAMPLE_BPS=10000`), plaintext, no auth, no replay on reconnect (`research/code-trace-solana-lane.md` §6). ft-1's registry is *seeded from staging's `registry:snapshot`* by an initContainer before the daemon boots (`ft-extras.yaml:298-322`) — a tenant literally copies another environment's Redis hash to have a board.
- **Robinhood Chain:** directly from Alchemy (`ST_EVM_WSS_URL` / `ST_EVM_HTTP_URL` in `evm-secrets`), chain id 4663. Nothing tees it; ft-2/ft-3 have no EVM lane.

---

## 2. The thirty questions, answered from code

| # | Question | Answer |
|---|---|---|
| 1 | How does ft-1 work | §1 above: a full copy of the production stack in one namespace, fed second-hand, plus a sibling EVM stack on its own node. |
| 2 | How is Robinhood implemented | Crate `st-indexerd-evm` (26.6 k lines, three binaries). `evm-indexer` walks `eth_getLogs` from the ClickHouse watermark to `head − 8` every 2 s (walk = truth), holds a WSS `logs`+`newHeads` subscription for latency only, decodes one venue (Pons launchpad: `TokenLaunched`/`PoolGraduated`/`LaunchSwept`/`CurveBuy`/`CurveSell`), writes `pulse_evm.*` directly, publishes `robinhood:pulse:events` to Redis. `evm-api` serves 11 routes from ClickHouse with a 2 s single-flight cache. CODE: `research/code-trace-evm-lane.md` §1–§7. |
| 3 | Where does blockchain data originate | Solana: Helius LaserStream gRPC (Yellowstone), one `transactions` filter over 15 venue programs + `blocks_meta` + one Pyth account, commitment `processed`, **uncompressed** (`laser.rs:717`, SDK `ChannelOptions::default()`). Robinhood: Alchemy JSON-RPC/WSS. The officially documented Robinhood **sequencer feed** (`wss://feed.mainnet.chain.robinhood.com`) is not used anywhere (grep: zero hits). |
| 4 | How are blocks/events/txs obtained | Solana: streamed transactions (not blocks) + `blocks_meta` for slot→time; no `getBlock` on the live path (only in `gap_heal`). EVM: `eth_getLogs` by topic0 in ≤500-block ranges with bisection on `RangeTooLarge`; `eth_getBlockByNumber` for timestamps (8 in flight); a second `eth_getLogs` for ERC-20 transfers of tracked tokens; a third for Uniswap V3 `Swap` (USD rates). |
| 5 | How does data flow | `data-flow.md` §1–§2. Solana: socket → tee tap → router → 4 bounded lanes → handler → registry (RAM) → {broadcast→Redis `pulse:events`/`signals:trades`, BoardPublisher→`board:pulse`, CH writer mpsc→`pulse.trades`+MVs, snapshot task→`registry:snapshot`}. EVM: WSS+walk → `observe` → Pons decoder → `EvmWriter` → `pulse_evm.trades` (+MVs) and `Publisher` → Redis. |
| 6 | Where is Redis involved | Solana: pub/sub bus (8 channels), `registry:snapshot/ledger/meta` persistence, `indexer:leader` lock + Lua write fence, pool address books (`pumpswap:pools`, `meteora:pools`) read by the swap router, `price:SOL_USD`, `wallet:created:*`, `backfill:trade_pending` queue, `heal:*` gates. EVM: **pub/sub only** (`robinhood:pulse:events`); `evm-api` never touches Redis. Platform-wide (st-api/botd): `botcmd:{region}` stream, `swap:idem`, wallet ledgers, rate limits (see `redis-role-and-migration.md`). |
| 7 | Why is Redis used | Historically: the board was pushed via `pulse:events` before `board:pulse` existed; the registry needed a warm restart (`target.md` §Persistence: "Snapshot to Redis every 1s"); one Redis was already there for sessions/locks. Each use was locally reasonable. |
| 8 | What exactly is stored | LIVE ft-1: 52,215 keys of which 52,154 are `wallet:created:<creator>` zsets (avg 3.5 members); hash `registry:snapshot` 541,799 fields (gzip JSON per card); stream `botcmd:us-east` (41 entries); strings `kols:pnl:day:*` (444 KB); 22 pub/sub channels. 849 MB used, AOF off, RDB `save 900 1` only. |
| 9 | Redis is acting as… | **cache** (`price:SOL_USD`, KOL pages), **state store** (`registry:*` — the only persisted form of derived state), **queue** (`botcmd:*` Redis Stream with PEL; `backfill:trade_pending` SET), **primary data source** (pool address books for the router; `chain:blockhash` when enabled), **synchronization** (`indexer:leader` SET NX + Lua fence; `swap:idem`; wallet-ledger Lua), **temporary buffer/bus** (pub/sub). All six. |
| 10 | How does data reach ClickHouse | Directly from the indexer process over HTTP :8123. Solana: `mpsc` 100 k → batches of 5,000 rows / 1,000 ms, content-hash `insert_deduplication_token`, MVs fold at insert. EVM: one INSERT per walk cycle (no size bound), retained-on-failure buffer, watermark advances only after the insert lands. No queue, no broker, no second writer. |
| 11 | Why does Robinhood have its own ClickHouse | Stated rationale (`k8s/testing/evm/evm-lane.yaml:11-15`, `0051_pulse_evm_init.sql:28-52`): the Solana CH is the hottest pod on the tenant; `parts_to_throw_insert` is per table so a jammed EVM backfill partition would throw Solana inserts *if they shared a table* (a separate database already avoids that); per-day `DROP PARTITION` repair; per-chain numeraire in MV bodies; "a second chain cannot land on the saturated 4 CPU/24 GiB pod anyway". The **node** isolation is the real reason in testing; the **database** isolation is what the schema needs. Migration 0051's own header says one `pulse_evm` database is meant for all EVM chains and was written for a dedicated node *or* a replicated cluster, "do not translate by hand". |
| 12 | How do queries reach ClickHouse | Three separate readers, all direct: `st-indexerd` HTTP (`/terminal/*` candles/trades/holders/top-traders, with RAM candle ring, singleflight, 2-permit semaphore); `evm-api` (`EvmReader`, `FROM trades FINAL`, client-side `max_execution_time=10`); `st-api` (`clickhouse_trades.rs`, `wallet_ledger/ch.rs`, `wallet_scan.rs`, `consistency_parity.rs`). No proxy, no router, no read replica. |
| 13 | How do user-facing servers talk to the backend | The FE holds **four base URLs at build time**: `VITE_API_BASE_URL` (st-api), `VITE_WS_URL` (st-ws-server), `VITE_PULSE_HTTP_URL` (st-indexerd directly), and on the unmerged `feat/hood-*` branches `VITE_HOOD_API_BASE_URL` (evm-api) with `HOOD_CHAIN = "robinhood"` as a constant (`trenchers_fe` `src/lib/hood-api.ts:48`). st-api reads `registry:snapshot` by `HMGET` and ClickHouse directly; it does not call the indexer. |
| 14 | Which components are stateful | Truly stateful: ClickHouse ×2 (PVC), Postgres (PVC), Redis (PVC but only RDB), **st-indexerd** (RAM registry 600 k cards, `(epoch, tick)` clock, candle rings, keyframer state; leadership), **evm-indexer** (in-RAM insert-once set seeded from CH, curve registry, holder ledger, rate cache; no leader lock). Stateless: st-api, st-ws-server (ring buffers only), evm-api (2 s cache), st-ai. |
| 15 | Single points of failure | Per tenant: every pod above is 1 replica. Structural SPOFs: **st-indexerd** (only server of `/pulse`, `/terminal`, the board and the tee — a restart is a 60–90 s serving blackout); **Redis** (indexer exits `70` on lease loss; WS dark; bot inputs gone); **ClickHouse-solana** (charts blank for ft-1 *and* ft-2/ft-3 which borrow it read-only); **the tee chain** (prod → staging → ft-1: a staging restart blanks every tenant, and there is no replay); **one Alchemy key** for the EVM lane; the ft1data **node** (indexer + CH + Redis co-located). In prod: the same shape — `dataarm8` holds indexer + Redis; `chpoole4` holds the only ClickHouse; one LaserStream subscription. |
| 16 | Horizontally scalable today | st-api (HPA 1–4 in prod), st-ws-server (HPA 1–3), evm-api (stateless, `replicas: 1` by convention). Nothing else. |
| 17 | Not scalable | st-indexerd (single-subscriber invariant, RAM registry, per-process clock); evm-indexer (no leader lease; two replicas would oscillate the watermark and double-fold MVs); ClickHouse (no replication, no Keeper, no sharding); Redis (single, no replica); st-botd (deliberately 1 per region shard). |
| 18 | Reorg handling | Solana: **none** on the apply path at `processed`; no `SLOT_DEAD` consumption; `pulse.trades` has no `ver`/`is_deleted`, so a forked-out row is "a unique wrong row that RMT cannot collapse" (`recount.rs:38-47`); J7 measures phantoms daily but never removes them; only `chain:blockhash` walks ancestry. EVM: `safe_depth = 8` keeps the walk off the head; `removed:true` logs skipped on arrival; `block_hash` parsed but **never compared**; `build_tombstone` has **zero non-test callers**, so an orphaned socket row is never retracted; candle MVs cannot unfold anyway. |
| 19 | Duplicate handling | Solana: ClickHouse dedups (content-token per batch + RMT key at merge + R12 probe during a resume band); **the registry does not** (`handle_trade` has no seen-set; `bin/st-indexerd.rs:8931` says so), so the SDK's 31-slot rewind on reconnect and every deploy's resume band inflate card volumes/counts. EVM: `Pending` keyed `(block, log_index)`, an in-RAM insert-once set seeded from storage (exit 4 if it cannot be seeded), RMT `(chain, token, block, tx, log)`; no `insert_deduplication_token`. |
| 20 | Retries | Solana: LaserStream supervisor 1→30 s backoff, SDK cap 240 attempts, provider failover after 3 short runs; CH batches 3 retries (1/4/16 s) then **dropped** with a counter and a `PersistFrontier` mark for `gap_heal`. EVM: transport 3 retries 150 ms doubling; CH buffer **retained** and re-walked forever; WSS reconnect with backoff. |
| 21 | Downstream unavailable | Solana → CH down: live rows dropped after retries, healed later from `pulse.watermark`; registry keeps serving. Redis down: see 22. EVM → CH down: walk stalls at the watermark, nothing lost, catch-up at request speed. |
| 22 | Redis down | Solana indexer **loses the lease and exits 70** (`leader.rs`); every WS plane goes dark; st-api's price/identity reads fail; `swap:idem` and rate limits **fail open**; bot inputs (`signals:trades`) stop; ft tenants' registries lose their only persistence — a wipe means a cold registry rebuilt from live traffic (hours to a full board) or a re-seed from another environment's Redis. EVM indexer: publisher drops frames, counts them, repays with one `resync` on reconnect; ingest and CH writes unaffected. |
| 23 | ClickHouse down | Solana: 30-day history, candles, holders, top-traders blank; board keeps running from RAM; live rows dropped after retries and healed later; **ft-2/ft-3 go blank too**. EVM: board and every route 502 (there is no RAM state to serve from); ingest pauses safely. Prod: no tested backup (backup sidecar in the manifest, verified absent from the running pod on 2026-09-11). |
| 24 | Indexing worker dies | Solana: `Recreate` → ~37 s boot (hydrate 7.8 s + 24 h window backfill 29 s) + scheduling ≈ 60–90 s with `pulse.trenchers.ai` down; PR-06b resumes from `max(CH watermark, last socket slot)`; `gap_heal` covers ingest holes; **card folds double-count the resume band**. EVM: time-to-first-row ≈ one walk step; RAM-only state (holder coverage, cohorts, sniper sets) is lost and rebuilt by a per-token catch-up. |
| 25 | Server/region disappears | Everything is one region (GWC for testing, Frankfurt for prod) and one node per data tier. There is no failover: prod's 2026-08-02 Azure live-migration froze the only `servearm` node for 13 minutes and took the product down. |
| 26 | Historical data | Solana: `pulse.trades` 30 d SSD → Azure Blob cold (immutable parts, `TTL TO VOLUME`), nightly Parquet export (`cold_export.rs`), backfills (`trade_backfill`, `seven_day`, to-genesis walker) all off on tenants; `gap_heal` walks `getBlocks` for holes > 1,500 slots. EVM: a downward backfill cursor (`backfill_floor`) to `head − 1,000,000` blocks (~28 h); no cold tier; `trades` has no TTL. |
| 27 | Real-time data | Solana: registry RAM → `board:pulse` ticks at ≤10 Hz (100 ms window, ack-gated `(epoch, tick)`), `pulse:events` per-card frames (trades downsampled ~85 % to `price_update`), `room:events` per-token msgpack frames; relays hold a ≤15 s ring. EVM: `robinhood:pulse:events` (`new`/`metadata_update`/`terminal_trade`/`resync`) with per-process `(seq, epoch)`; the board itself is **polled** from ClickHouse via the 2 s cache. |
| 28 | Freshness measurement | Solana: `st_indexer_ingest_lag_ms` (p50 1.55 s / p99 2.48 s), `watermark_age_secs`, `board_epoch/tick`, `ws_pulse_age_seconds`, `ws_pulse_cursor_lag_ticks`, a `diag` frame on `/pulse`; the client compares `(epoch, tick)`. EVM: `behind=` in a log line and `/status` `following_trades`; **no metrics endpoint at all** (zero Prometheus registrations). |
| 29 | Backpressure | Solana: bounded lanes that **block the provider socket** when full (measured 0 saturations / 7 d, max depth 192/4,096); broadcast channels **drop** + `resync`; CH writer `try_send` **drops**; relays conflate per session. EVM: 65,536-frame socket channel drops newest + counts; the walk is naturally pull-based. Tee: per-sink 8,192 drop. Fanout: per-tenant 2,000 drop. So: four different policies, none metered end-to-end. |
| 30 | Single-chain / single-workload assumptions | `TokenState` is Solana (`mint`, `slot`, `price_sol`, `*_lamports`, `bonding_curve_pct`, `virtual_sol_reserves`, venue enum); `st-common` depends on `solana-sdk`; the WS envelope is `mint\|{json}` split on the first `\|`; Postgres has no `chain` column on positions/trades/watchlists; the FE terminal route is `/terminal/{mint}`; `check_chain` in `evm-api` serves exactly one chain per process; Pons addresses, verified quote table, Uniswap factory and fee tiers are compile-time constants; `DEFAULT_SNIPER_WINDOW_BLOCKS` is derived from Robinhood's block rate. The one real chain abstraction is `st_common::redis_keys::channel_for(chain, base)` (Solana unprefixed, others `chain:base`) — built, in use, and the reason one ws-server relays both chains today. |

---

## 3. The end-to-end graph the code actually implements

```
                     SOLANA                                              ROBINHOOD CHAIN
Helius LaserStream (fra, processed, uncompressed)          Alchemy JSON-RPC + WSS (latest)
        │  raw SubscribeUpdate                                    │ eth_getLogs walk (truth) + logs/newHeads (latency)
        ▼                                                         ▼
 st-indexerd (singleton, leader-locked)                     evm-indexer (singleton, no lock)
   ├─ tee tap → :50052 (raw bytes, plaintext) → staging → ft-*   ├─ observe → Pons decoder → EvmWriter
   ├─ router → 4 lanes → handler → TokenRegistry (RAM)           ├─ insert-once set (RAM, seeded from CH)
   ├─ CH writer (mpsc 100k, batch 5k/1s) ─────────┐              ├─ INSERT per walk cycle ───────────┐
   ├─ snapshot 1 s ──────────────┐                │              └─ Publisher ────────────┐          │
   ├─ BoardPublisher (epoch,tick)│                │                                       │          │
   ├─ pulse/signals/room bridges │                │                                       │          │
   └─ axum :8082 /pulse /terminal│                ▼                                       ▼          ▼
                                 ▼          ClickHouse pulse.*                       Redis        ClickHouse pulse_evm.*
                        Redis (single)      (trades RMT + 8 additive MVs,        robinhood:      (trades RMT ver/is_deleted,
                        registry:snapshot   30 d SSD → Blob cold)                pulse:events    candles MVs, no TTL)
                        indexer:leader                 ▲                              │               ▲
                        board:pulse, pulse:events,     │                              │               │
                        room:events, signals:trades,   │ direct SQL                   │               │ direct SQL
                        pumpswap:pools, price:SOL_USD  │                              │               │
                                 │                     │                              │               │
            ┌────────────────────┼─────────────────────┤                              │               │
            ▼                    ▼                     ▼                              ▼               ▼
      st-ws-server ×N       st-api ×N (HMGET snapshot,  st-indexerd HTTP         st-ws-server     evm-api (FINAL, 2 s cache)
      /pulse /ws            direct CH, Postgres)        pulse.trenchers.ai       (WS_CHAINS)      t-hood-ft-1
            └──────────────────────┬────────────────────────┘                           └───────┬───────┘
                                   ▼                                                            ▼
                     browser (VITE_WS_URL, VITE_API_BASE_URL, VITE_PULSE_HTTP_URL)   browser (VITE_HOOD_API_BASE_URL, HOOD_CHAIN const)
```

Mermaid versions with exact component names are in `data-flow.md`.

---

## 4. Component-by-component evaluation

| Component | Current role | Scaling problem | Failure mode | Future role (see `target-architecture.md`) |
|---|---|---|---|---|
| **Redis** | Fan-out bus (pub/sub, at-most-once); the fold's only persistence (`registry:snapshot`); leader lock + Lua fence; pool address books for the router; `botcmd` stream; `swap:idem`; wallet-ledger Lua; caches | Not throughput (0.13 cores at 25.8 k cmd/s). The problems are *role* problems: (a) snapshot memory grows with cards × chains (1.5 GB for one chain; `maxmemory` + `denyoom` already lost 465,945 cards once, 2026-08-11); (b) every relay pod subscribes to every chain's channels, so relay ingest = Σ chains × pods; (c) pub/sub is O(subscribers) per publish and slow subscribers are disconnected at 32 MB / 8 MB-60 s; (d) redis-rs consumers are unbounded (two OOM incidents) | Down → indexer exits 70, WS dark, `swap:idem`/rate limits fail open, bots blind. Wiped → registry cold; hours to a full board; ft tenants re-seed from another environment | In-region pub/sub leaf for **derived frames only**; scalar current-state hash; fenced locks and money headroom (fail closed); `botcmd`. **Never** the fold's persistence, never an event transport for durable consumers, never cross-region. `redis-role-and-migration.md` |
| **ClickHouse** | Historical facts + derived rollups for both lanes, written directly by the indexers; read directly by three services; one node per lane, no replication, no Keeper, no backup verified in prod | Write side has ~200× headroom (4 M rows/s single-node published; 700 rows/s here). Read side is where it hurts: `FINAL` over unbounded dimension tables (`pulse_evm.tokens`, `holders`), a board query at the 10 s cap, no read replica so heavy reads kill inserts on the same 6 GB cap (603 inserts killed in 40 min on 2026-09-10). Per-chain StatefulSets multiply Keeper/backup/ops linearly | Down → charts blank (Solana), everything 502 (EVM), inserts dropped after retries (Solana) or paused (EVM); prod has no tested restore | One cluster per **home region**, database per VM family with `chain` first in every key, **chain as the placement unit** (a chain moves cluster by `BACKUP/RESTORE` or re-index, never reshard), a replica for read/write split on trigger, sink-written from the confirmed view. `clickhouse-architecture.md` |
| **Indexer (Solana)** | Ingester + decoder + state builder + historical writer + serving API + tee source, in one process, one replica | Vertical only. Everything scales with cards × trades in one process; one restart = one serving blackout; one subscription per provider token; `(epoch, tick)` is per process | Restart → 60–90 s `pulse.trenchers.ai` down + card double-count; lease loss → exit; lane full → socket blocked → provider disconnect (dormant at 20× headroom) | Split into **adapter** (provider → canonical events, per chain), **state builder** (one per chain, checkpointed), **sink** (log → ClickHouse), and a **serving API** that reads the builder's snapshot + ClickHouse. `ingestion-architecture.md` |
| **Indexer (EVM)** | Same monolith shape, smaller, no lock, no metrics, direct writes, private candle/holder downstream ported from Solana | Adds a chain = a new venue module + constants + a full new deployment; one process serves exactly one chain; no observability | RPC down → stalls safely; socket drop → latency only; orphaned socket rows never retracted; graduated tokens' post-graduation trades not indexed (`PONS_MEME_HOOK` never subscribed) | Becomes `st-adapter-evm` with `CHAIN=` config, sequencer-feed hot path, `UndoRange` on parent-hash mismatch, emitting `ChainEvent`; its candle/holder logic moves to the shared EVM state builder |
| **API (st-api / st-indexerd HTTP / evm-api)** | Three serving surfaces with different auth, CORS, caching and hosts; FE holds four base URLs | Each chain adds a host and an FE constant; terminal reads go to the singleton indexer; no regional read path; st-api pinned to home Redis/Postgres by locks, `swap:idem`, rate limits, migrations at boot | Indexer restart takes `/pulse` and `/terminal` down; evm-api 502s whenever its single CH is slow | One gateway shape `/{chain}/…` in front of per-chain serving APIs; read routes regionalizable behind a read replica + local state cache; mutations always proxied home. `query-architecture.md` |
| **RPC / providers** | One LaserStream subscription (fra) + Alchemy fallback for Solana; one Alchemy key for Robinhood; tee fan-out for non-prod | Credits: Helius at ~106 % of plan; the tee makes every extra environment free but every extra *chain* is a new contract; uncompressed LaserStream wire costs ~29 % of the bill | Provider outage = chain dark until failover (28 min on 2026-09-02); one key leaked in chat for Robinhood | One subscription per chain per home region, a second provider per chain for failover, never per region; derived-frame relays instead of feeds for non-home regions |
| **Queue / stream** | None between decode and consumers. `tokio::broadcast` in-process (drop on lag), Redis pub/sub between processes (drop on slow), the raw-bytes tee between environments (drop, no replay), `botcmd` Redis Stream for control | Every consumer is coupled to the indexer's process lifetime; a ClickHouse stall becomes drops; a second consumer type (e.g. a second state builder or a notification writer) has nowhere to attach without another Redis channel; replay = re-walk the chain | Loss is silent except for counters; a bad deploy can emit malformed frames to every consumer at once | A **durable per-chain event log** (`evt.{chain}.v1`) at the decoder boundary, consumed by sink, state builder, bots with independent cursors; Redis pub/sub stays for derived frames. `ingestion-architecture.md`, ADR-003/004 |
| **Storage (object / cold)** | Azure Blob cold tier for Solana `trades`/`transfers` (30 d), nightly Parquet export, no EVM cold tier, no CH backup in prod | Cold-tier cost is operation-dominated (merges/moves), ×N chains; EVM `trades` has no TTL and no tiering | Data loss on the single CH disk is unrecoverable for anything older than what the chain can be re-walked for | Hot (SSD, 30–60 d) → warm (Blob-backed volume, cache disk, zero-copy off) → cold (Parquet + `DROP PARTITION`), per chain family; log retention 7 d; raw-frame spool optional. `storage-architecture.md` |

---

## 5. Why this breaks when it becomes multi-chain and multi-region

Concretely, per workload:

1. **Adding a chain today is a fork, not a config row.** Robinhood shows the cost: 26.6 k lines, its own ClickHouse StatefulSet, its own read API binary, its own ingress host, its own FE base URL and a constant `HOOD_CHAIN`, ported copies of Solana's candle and holder logic (`candles.rs`, `holder_ledger.rs`, migrations 0058–0063), and constants for one venue baked into the crate. The second EVM chain needs a new venue module, a new verified-quote table, new Uniswap constants and **a second full deployment**, because `check_chain` serves one chain per process. At 12 chains this is 12 pipelines to keep in sync; every cross-cutting fix (a dedupe rule, a metric, a reorg policy) is applied 12 times.

2. **There is no boundary where a fact becomes durable and replayable.** The only durable record of a Solana trade is the ClickHouse row, written by the same process that decoded it, after it has already been folded into RAM and pushed to browsers. If the writer drops a batch (321 times / 30 d), the fact is gone until `gap_heal` re-walks the chain. A new consumer (a per-chain state builder in another process, a notification writer, a second region) cannot subscribe to "every trade since offset X"; it can only subscribe to a lossy Redis channel or re-read ClickHouse. Multi-region *needs* exactly that boundary: a remote region must be able to rebuild its state without a second provider feed.

3. **Derived state lives in RAM with a Redis hash as its only checkpoint.** The board, search index, windows and sorted indexes are per-process RAM; the snapshot is a 1.5 GB gzip-per-card hash flushed every second. At N chains that is N × (RAM + Redis) and N × the 2026-08-11 failure mode; at two regions the hash cannot be replicated without shipping the whole stream; at one restart it is a 60–90 s blackout because the same process also serves HTTP. The fix is not "a bigger Redis": it is that derived state must be rebuildable from the durable log plus a local checkpoint, and served by something that is not the thing ingesting.

4. **Correctness is not established before durability.** Solana folds at `processed` with no dedupe and no fork un-apply; EVM never retracts orphaned rows and never compares block hashes. Making either stream durable *as is* would make the errors permanent. Any multi-chain event contract must carry commitment and per-height status, and consumers must be able to dedupe by a height-independent identity. This is the finding the prior review established and it stands.

5. **Every serving surface reads the singleton.** `/pulse`, `/terminal/*` and `/search` are served by the indexer itself; st-api reads the indexer's Redis snapshot; evm-api reads its ClickHouse directly with a 10 s cap that a 7-day window of 1 M trades/day already reaches. Users in another region pay a Frankfurt RTT for first paint, and a second region cannot serve these routes without either a full indexer (a duplicated provider feed) or a durable stream + local state.

6. **Egress is linear in sessions and per-session bytes are 7–17× the design.** 34 sessions produce 4 MB/s (LIVE). Regions do not fix this; they move it. The order of work is bytes-per-session → per-key fan-out index → CDN/edge shards → regions, and the capacity model (`scaling-and-capacity-model.md` §5) shows why.

7. **Redis is the only coordination substrate, and it is per-region by nature.** Leadership, `swap:idem`, wallet headroom, rate limits and the `botcmd` stream all assume one Redis. Split it per region naively and money paths double-execute; replicate it and you ship the entire bus. The decision has to be explicit: money and coordination stay home; regions get an *independent* Redis filled by a relay of derived frames only.

8. **ClickHouse-per-chain is the wrong isolation unit at scale, and ClickHouse-shared-with-no-isolation is the wrong one now.** Per chain: 25 Keeper ensembles, 25 backup jobs, 25 users.d. Shared today: reads on the same 6 GB cap as inserts kill inserts (measured), and nothing separates a chain's `parts` budget from another's. The published guidance is unambiguous (`research/clickhouse-distributed-patterns.md` §1, §6): replicate before sharding, database-per-tenant scales to tens of tenants, chain is a natural placement key with no cross-chain queries. So: chain groups, not chain-per-cluster, with the chain as the unit of placement.

9. **Backpressure has four different policies and no end-to-end contract.** Blocking the provider socket (lanes), dropping with a counter (CH writer, broadcast, tee, fanout), dropping silently at the Redis client-output-buffer limit, and conflating per session (relays). Under a 10× burst the observable behaviour is whichever policy hits first, and today that is the unbounded redis-rs consumer buffer (OOM), not any of the designed ones.

10. **Observability stops at the Solana lane.** The EVM lane exports nothing; the testing cluster scrapes nothing. A platform that adds chains by deployment must add per-chain metrics by the same deployment, or the first sign of a failed chain is a support ticket.

---

## 6. What is already right (and must be kept)

- The tee is the correct *idea* for non-home consumers: one provider subscription, N derived consumers, ~$5/mo per extra environment instead of a duplicated feed. Its transport (raw bytes, no replay, no auth) is wrong; the topology is right.
- `channel_for(chain, base)` and the `pulse_evm` database with `chain` first in every sort key are the two real chain abstractions in the codebase and the EVM lane proves they work: one ws-server relays both chains with one subscriber shape.
- The rev-5 board protocol — indexer-owned `(epoch, tick)` net diffs, snapshot-at-tick invariant, relays as stateless byte forwarders — is the right real-time plane and is unaffected by any of this.
- The EVM lane's "walk is truth, socket is latency" is a better ingestion contract than Solana's "socket is truth"; the target adopts it for every EVM chain.
- The Solana slot ledger (J1) and finalized recount (J7) are the right *measurement* primitives for a fork-aware pipeline; they need recalibration, not replacement.
- Testing tenancy (`spawn.sh`, per-tenant pools, quota, janitor, ops Testing Controller) is already a repeatable deployment pattern for an *environment*; the same mechanics extend to "a chain" and "a region" once the unit of deployment is a chain adapter rather than a copy of the whole stack.

---

## 7. Documentation drift found on the way (so the next reader does not trust the wrong file)

| Doc | Says | Code |
|---|---|---|
| `docs/architecture/st-indexerd-evm.md:3-6` | read path soaked, candle ladder/serving not built, no production binary | 11 routes, migrations 0058–0068, deployed in ft tenants |
| `st-indexerd-evm.md:280-282` | `RowError::NonNativeQuoteUnsupported` refuses non-native quotes | variant does not exist; non-native quotes are indexed |
| `st-indexerd-evm.md:869-874` | probe loop, heal ranges recorded | daemon; heal ranges never written (`indexer.rs:2204` passes `None`) |
| `st-indexerd.md:11748` | main subscription never sets `from_slot` | PR-06b resume does (`resume.rs`) |
| `st-indexerd.md:7654` | leader refresh 10 s, fencing "future work" | 5 s; Lua fence + Postgres epoch shipped |
| `st-indexerd.md:7817-7825` | boot hydrate `HGETALL`, HSCAN planned | HSCAN paging shipped |
| `realtime-delivery.md:38-52` | board via `pulse:events` per session | `board:pulse` is the only board path since 2026-09-05 |
| `terminal.md:33` | "no materialized views" | `candles_1s_mv`/`candles_1m_mv` + `TERMINAL_CANDLE_MV` routing |
| `tee/README.md:119` | tee source region `ewr` | `fra` |
| SDK `config.rs:59` comment | compression defaults `["gzip","zstd"]` | `ChannelOptions::default()` ⇒ none; the wire is uncompressed |
| `k8s/testing/README.md` and memory notes | tenants `testing`/`ft-probe`/`ft-2nd` | `ft-1`/`ft-2`/`ft-3` |
