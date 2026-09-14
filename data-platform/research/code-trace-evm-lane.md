# Code trace A: the Robinhood Chain (EVM, chain 4663) data lane as deployed in `ft-1`

- **Tree:** `origin/robinhood` @ `379403d609ff4aca72fd1ac7e4ca8babc0a02468`, a detached worktree at `scratchpad/st-robinhood`.
- **Citations:** every citation is `path:line` relative to that tree. `src/` means `crates/st-indexerd-evm/src/`.
- **Library defaults:** third-party defaults (reqwest 0.12.28, clickhouse 0.13.3, redis 0.27.6) were checked against the local cargo registry sources at the `Cargo.lock` versions.
- **Scope:** read-only trace, traced 2026-09-14. Nothing was built, run, deployed or modified.
- **Previous trace:** `architect/data-platform/research/code-trace-evm-lane.md` @ `6661c87d5`, 106 commits older. It was used as a map only. Every claim below was re-verified at the new SHA; see "Delta vs old trace".
- **UNVERIFIED:** anything not checkable from code (live cluster values, frontend behaviour, ClickHouse planner behaviour) is marked UNVERIFIED.

---

## 0. Executive summary

1. **Processes.** The lane is two processes plus one ClickHouse, all on one dedicated single-node pool:
   - `evm-indexer`: 1 replica, `Recreate`, no probes, no lease.
   - `evm-api`: 1 replica, stateless apart from per-process caches.
   - `clickhouse-evm`: a StatefulSet with 1 replica, a 64Gi PVC and no backups.

   There are no Prometheus metrics anywhere in the lane.
2. **Data origin.** One Alchemy key.
   - WSS subscriptions: `logs` (4 Pons topic0s), `newHeads`, and, new, address-filtered ERC-20 `Transfer`.
   - HTTP calls: `eth_getLogs`, `eth_blockNumber`, `eth_getBlockByNumber`, `eth_call@latest` and a batched `eth_getBalance`.
   - Alchemy-proprietary: `alchemy_getAssetTransfers`, called from evm-api.
   - Not used: traces, Multicall, `safe`/`finalized` tags, `eth_chainId`.
3. **Walk-as-truth.** The `eth_getLogs` walk at `head-8` is the only thing allowed to advance `pulse_evm.watermark.last_block`. Socket rows are a latency head start written to the same tables.
   - The watermark now also waits for the three-insert holder snapshot.
   - Heal ranges are still dead.
   - Backfill walks downward via `backfill_floor`.
   - Holder history is replayed by a budgeted catch-up that runs every 4 walks.
4. **Reorgs.** The only defence is reading 8 blocks behind head. `block_hash` is parsed and then dropped. Nothing compares hashes.
   - `removed` Pons logs are ignored, and `build_tombstone` has zero callers.
   - A socket trade from an orphaned block stays forever in `trades`, in the candle and `trader_daily` MVs, and in pushed frames.
   - The only reorg-aware retraction is the new in-RAM live Transfer overlay.
5. **Idempotency.** It depends on an in-RAM insert-once set keyed `(block_number, log_index)`, with no `tx_hash`, plus `ReplacingMergeTree(ver)` and a 1000-block dedup window.
   - There is no `async_insert` and no `insert_deduplication_token`.
   - MV double-fold is possible after a crash during backfill, on a failed floor commit, or with two writers.
6. **Redis is now two names, not one.**
   - `robinhood:pulse:events` is a pub/sub bus: indexer → st-ws-server, 8 frame kinds.
   - `robinhood:holders:wanted` is a ZSET sync signal: evm-api writes what users view, the indexer reads it inline on its main loop.
   - No locks, streams, caches or checkpoints live in Redis. The only data that exists only in Redis is the soft "wanted" set. The `stats`/`bar`/`cohort_update`/`status` figures exist only on the wire.
7. **Hang risk.** reqwest RPC, ClickHouse inserts and Redis all run with no timeouts, and the indexer is a single sequential task with no liveness probe. One black-holed dependency freezes ingest silently.
8. **ClickHouse.** 12 tables and 3 MVs across 21 migrations (0051-0072, no 0065).
   - evm-api serves 17 routes plus `/healthz` (the old trace said 11), with 9 in-process caches and single-flight gates.
   - Chain-wide unbounded CTEs over `tokens`, `token_holders`, `holders FINAL` and `image_mirror` remain.
   - Reader and writer share one CH user under a 4 GB per-user cap, against a 3 GB per-query kill point.
9. **Why its own ClickHouse.** Deployment and design choice (hot-pod isolation, founder checkpoint F5), not forced by code. Only the `pulse_evm` DB name is literal; the server is `ST_EVM_CH_URL`.
10. **Chain #2.** Chain identity is config and the schema is chain-generic. Venue, quote tables, pricing constants, one-chain-per-process `check_chain`, the Alchemy method and the unchecked chain id are code.
    - Estimated share of production code: ~36% generic, ~11% Robinhood/Pons-specific, ~49% generic mechanics interleaved with Pons launchpad semantics.


---

## 1. Processes, binaries and deployment

### Binaries
`crates/st-indexerd-evm/Cargo.toml:42-54` declares three bins:

| Bin | Source | Role |
|---|---|---|
| `evm-indexer` | `src/bin/evm_indexer.rs` | The ingest daemon. It does the getLogs walk plus the WSS fast path, Pons decode, and writes to `pulse_evm`. It also runs the holder ledger, backfill, image mirror and Redis publisher. The comment calls it "what a deployment runs" (`Cargo.toml:50-51`). |
| `evm-api` | `src/bin/evm_api.rs` | The read API over `pulse_evm`, using the axum router at `src/http_server.rs:2838-2862`. It also runs a quote-rate supervisor, a 60 s symbol reload (`evm_api.rs:53-76`) and a Redis wanted-set publisher (`evm_api.rs:45`). |
| `evm-probe` | `src/bin/evm_probe.rs` | A read-only diagnostic. It ships inside the `evm-indexer` image (`docker/Dockerfile:174-180`). The manifest warns never to run it against a live CH, because it moves the watermark from socket-only data (`k8s/testing/evm/evm-lane.yaml:219-221`). |

Docker targets: `evm-api` at `docker/Dockerfile:161-164` and `evm-indexer` at `docker/Dockerfile:177-180`. Both build from the shared builder stage (`--bin evm-probe --bin evm-indexer --bin evm-api`, `Dockerfile:93-95`).

Crate dependencies: only one workspace crate, `st-common`, used for `redis_keys` plus `image_fetch`/`image_push` (`Cargo.toml:4-11,37`). The crate also pulls `redis`, `clickhouse`, `axum`, `tokio-tungstenite` and `reqwest` (`Cargo.toml:19-40`).

Exit codes in `evm-indexer`:
- **2**: lane disabled or no endpoint (`evm_indexer.rs:257`).
- **3**: cursor or max-ver read failed (`:325`, `:342`).
- **4**: insert-once seed failed (`:389`).

### Kubernetes (`k8s/testing/evm/evm-lane.yaml`, 435 lines)
Everything is on one dedicated node pool, `<ns>evm` (Standard_D4ps_v6, 4 vCPU / 16 GB, arm64). It is labelled and tainted `workload=<ns>-evm` (`evm-lane.yaml:4-9`). `bootstrap.sh:36-37,54-57` creates it with `--node-count 1 --max-pods 30 --node-osdisk-size 128`, and there is **no autoscaler**, so it is a single node.

| Object | Kind | Replicas / strategy | Placement | Resources (req -> lim) | Storage | Probes |
|---|---|---|---|---|---|---|
| `clickhouse-evm-config` | ConfigMap (`:36-99`) | – | – | – | – | – |
| `clickhouse-evm` | StatefulSet (`:120-187`) | 1 (`:128`), default RollingUpdate | nodeSelector `workload=__NS__-evm` with **no arch selector** (`:141`), plus a toleration (`:142-143`) | 1500m/6Gi -> 3/8Gi (`:159-161`) | PVC template `ch-data`, RWO, `managed-csi`, **64Gi** (`:179-187`) | readiness and liveness on `/ping:8123` (`:167-175`) |
| `clickhouse-evm` | headless Service (`:189-200`) | – | – | – | – | – |
| `evm-indexer` | Deployment (`:237-332`) | 1, **Recreate** (`:244-245`) | `workload` + `kubernetes.io/arch: arm64` (`:252-254`) | 1000m/3Gi -> 2/5Gi (`:330-332`) | none (all state is in RAM or CH) | **none**. Only an init container that polls `nc -z clickhouse-evm 8123` for 5 min (`:258-271`) |
| `evm-api` | Deployment (`:334-402`) | 1 (`:341`), default RollingUpdate | same as the indexer (`:348-350`) | 250m/512Mi -> 1/1Gi (`:391-393`) | none | readiness and liveness on `/healthz:8791` (`:394-402`). `/healthz` is the constant `"ok"` (`src/http_server.rs:2814-2816`) and checks neither CH nor Redis. |
| `evm-api` | Service :80 -> 8791 (`:404-413`) | – | – | – | – | – |
| `evm-api` | Ingress, nginx (`:418-435`) | – | host `t-hood-__NS__.trenchers.ai` (`:427`) | – | – | no TLS block, no rate-limit or auth annotations |

ClickHouse config (all in `evm-lane.yaml`):
- Image: `altinity/clickhouse-server:25.3.8.10042.altinitystable` (`:147`).
- `CLICKHOUSE_DB=pulse_evm`, and user and password come from secret `evm-clickhouse` (`:151-158`).
- `max_server_memory_usage` 6 GB, `background_pool_size` 4, merges soft limit 2.4 GB (`:43-53`).
- The default user profile has `max_memory_usage` 2 GB, `max_memory_usage_for_user` 4 GB, **`max_execution_time` 60**, `max_threads` 4 (`:89-99`).
- `metric_log remove="1"`, and system logs are capped at 3/7-day TTLs (`:73-88`).
- A config-bump annotation `evm-lane/clickhouse-config: "logs-v1"` must be edited by hand to roll the pod (`:134-139`).

Why a separate ClickHouse: the rationale is given in the manifest, not enforced by code. "The Solana ClickHouse is the single hottest pod in the tenant … the lane can be sized, restarted and wiped without touching the Solana charts" (`evm-lane.yaml:11-15`). In code, only the database name `pulse_evm` is a literal (`src/bin/evm_api.rs:37`, `src/bin/evm_indexer.rs:297,476`). The CH URL is a free env var (`ST_EVM_CH_URL`).

Sizing rule: the sum of memory limits is 14Gi against ~14.8Gi allocatable (`evm-lane.yaml:20-34`). `bootstrap.sh:76-93` raises the tenant ResourceQuota by exactly +2750m / +6000m CPU and +9.5Gi / +14Gi memory. It marks this with the annotation `testing.trenchers.ai/evm-lane=added` so the change is applied only once.

### Environment variables (every one read by the two deployed bins)

| Var | Default in code | Set in manifest | Read at |
|---|---|---|---|
| `ST_EVM_LANE` | ON (opt-out) | – | `src/config.rs:146` |
| `ST_EVM_WSS_URL`, `ST_EVM_HTTP_URL` | **none** (lane is inert without them) | `envFrom evm-secrets` optional (`evm-lane.yaml:283`). The API takes only `ST_EVM_HTTP_URL` (`:387-389`). | `config.rs:152-156`, `http_server.rs:226`, `onchain_quotes.rs:376` |
| `ST_EVM_CHAIN` | `robinhood` | `robinhood` (`:285`, `:359`) | `config.rs:159`, `evm_api.rs:20-21` |
| `ST_EVM_CHAIN_ID` | 4663 | – | `config.rs:160`. **Only printed** (`evm_indexer.rs:303`) and never checked against the node (there is no `eth_chainId` call anywhere in `src/`). |
| `ST_EVM_START_BLOCK` | 0 | – | `config.rs:163` |
| `ST_EVM_SAFE_DEPTH` | 8 | – | `config.rs:164,200` |
| `ST_EVM_GETLOGS_MAX_RANGE` | 500 | – | `config.rs:165,202` |
| `ST_EVM_HOLDER_MAX_TOKENS` | 500 | – | `config.rs:166,207` |
| `ST_EVM_LIVE_TRANSFER_TOKENS` | 200 | – | `config.rs:168-171,213` |
| `ST_EVM_HOLDER_WANTED_MAX` | 500 | – | `config.rs:172,218` |
| `ST_EVM_HOLDER_WANTED_TTL_SECS` | 1800 | `"1800"` on **both** containers, which must match (`:307`, `:378`) | `config.rs:174,224-238` |
| `ST_EVM_HOLDER_ADDR_CHUNK` | 100 | – | `config.rs:175,243` |
| `ST_EVM_HOLDER_TOP_N` | 100 | – | `config.rs:177,248` |
| `ST_EVM_BUNDLE_MIN_TXS` | 4 (min 2) | – | `config.rs:178,253` |
| `ST_EVM_SNIPER_WINDOW_BLOCKS` | 20 | – | `config.rs:179-182,251` |
| `ST_EVM_POLL_SECS` | 2 | `"2"` (`:304`) | `evm_indexer.rs:80,262` |
| `ST_EVM_COLD_LOOKBACK` | 20000 | `"20000"` (`:310`) | `evm_indexer.rs:83,263` |
| `ST_EVM_BACKFILL_DEPTH` | 1000000 | `"1000000"` (`:316`) | `evm_indexer.rs:90,264` |
| `ST_EVM_BACKFILL_SPAN` | 0 (same as walk) | – | `evm_indexer.rs:286` |
| `ST_EVM_LIVE_SOCKET` | ON | – | `evm_indexer.rs:287` |
| `ST_EVM_BACKFILL` | ON | – | `evm_indexer.rs:288` |
| `ST_EVM_SEED_TOKENS` | 5000 | – | `evm_indexer.rs:101,587` |
| `ST_EVM_PUBLISH` | ON | – | `evm_indexer.rs:398` |
| `ST_EVM_REDIS_URL` then `REDIS_URL` | none | `REDIS_URL` from `trenchers-secrets`: required on the indexer (`:298-300`), optional on the API (`:372-374`) | `evm_indexer.rs:402`, `wanted.rs:127` |
| `ST_EVM_CH_URL` | indexer: none (no writer). API: `http://localhost:8123` | `http://clickhouse-evm:8123` (`:286`, `:360`) | `evm_indexer.rs:291`, `evm_api.rs:19` |
| `ST_EVM_CH_USER`, `ST_EVM_CH_PASSWORD` | anonymous | from `evm-clickhouse` (`:287-292`, `:361-366`) | `src/ch_auth.rs:49-50` |
| `ST_EVM_API_PORT` | 8791 | `"8791"` (`:367`) | `evm_api.rs:22-25` |
| `ST_EVM_CANDLE_1M_READ` | ON | – | `src/candles.rs:206` |
| `ST_IMAGE_STORE_PUT_BASE` | – | literal blob URL (`:325`) | `evm_indexer.rs:513` |
| `ST_IMAGE_STORE_SAS` | – | optional from `evm-secrets` (`:326-328`) | `evm_indexer.rs:513` |
| `RUST_LOG` | – | `info` (`:329`, `:390`). It has no effect because no tracing subscriber is installed (see §11). | – |

The flag policy is "default ON, opt-out" (`config.rs:3-17`). There are two slightly different parsers: `config.rs:26-34` and `evm_indexer.rs:152-160`. They agree on the off values.

Secrets (names only):
- `evm-secrets` holds `ST_EVM_WSS_URL`, `ST_EVM_HTTP_URL` and `ST_IMAGE_STORE_SAS`. It is operator-supplied and optional (`bootstrap.sh:115-126`, `secrets.example.yaml`).
- `evm-clickhouse` holds `CH_USER=evm` and a generated `CH_PASSWORD`. It is mandatory, and both `bootstrap.sh:103-112` and `deploy-ft-1st.yml:623-632` generate it if absent.
- `trenchers-secrets` provides `REDIS_URL`.
- `ghcr-pull-secret`.

Provider: the README and bootstrap example use Alchemy URLs (`k8s/testing/evm/README.md:14,26-27`). The code also calls the **Alchemy-proprietary** `alchemy_getAssetTransfers` (`src/http_rpc.rs:357-379`) from `/terminal/{token}/funding` (`src/http_server.rs:960`), so this route is tied to Alchemy.

### bootstrap.sh (189 lines, one-time per tenant, idempotent)
1. Refuses the production context (`:42`) and requires an `ft` tenant (`:43-45`).
2. Creates the node pool (`:50-63`).
3. Raises the ResourceQuota (`:70-94`).
4. Creates `evm-clickhouse` (`:103-112`) and `evm-secrets` (`:115-126`).
5. Adds the Cloudflare A record `t-hood-<ns>` -> ingress LB IP, **proxied** (`:131-148`).
6. Applies the data tier (or everything except Deployments when no sha is given) (`:155-175`).
7. Runs `migrate.sh` (`:179`), then the app tier (`:182-184`).

Stale header: it says "migrations 0051 + 0052 + 0053" and names a workflow `deploy-ft-evm.yml` that does not exist (`bootstrap.sh:18-21`, `:174`). The real one is `deploy-ft-1st.yml`.

### migrate.sh (257 lines)
- Pings CH through `kubectl exec` (`:24-31`).
- Applies **18** non-MV files, 0051-0058, 0060, 0062, 0064, 0066-0072, all `IF NOT EXISTS` (`:36-51`).
- MVs 0059/0061/0063 are applied **only** under `EVM_MV_PASS=1` (`:99-227`). That pass does the following:
  - scales `evm-indexer` to 0 and refuses if the pod is still present (`:129-142`);
  - invalidates the `derived_populated` markers and sleeps 65 s for API caches to expire (`:151-158`);
  - truncates `candles_1m`, `candles_1s` and `trader_daily` (`:160-163`);
  - repopulates day by day with argMax-dedup SQL (`:165-209`);
  - writes the 0064 markers (`:214-221`);
  - resumes the indexer through a `trap` (`:130-137,222-223`).
- **Nothing in CI sets `EVM_MV_PASS`** (grep across `*.yml/*.yaml/*.sh` finds it only in `migrate.sh`), so the MV pass is a manual operator step.
- Drops `system.metric_log` only if the running pod has `logs.xml` (`:249-257`).
- Stale header: "0051 to 0064, and 0066" (`:2`).

### Deploy workflow (`.github/workflows/deploy-ft-1st.yml`)
- **Build.** The `evm-api` and `evm-indexer` images are always built, arm64, `ghcr.io/.../{evm-api,evm-indexer}:$TAG` (`:466-492`). The image verify step covers seven images including both EVM ones (`:507-515`).
- **Gating.** "Detect the EVM lane" checks `kubectl get nodes -l workload=${NS}-evm | grep ' Ready'` and sets `has=1/0` (`:592-601`). It only warns when `evm-secrets` is missing (`:600-601`).
- **Apply order** ("Deploy the EVM lane", `:609-661`):
  1. ensure `evm-clickhouse` (`:623-632`);
  2. apply `-l evm-lane-tier=data` (`:645-646`);
  3. `rollout status statefulset/clickhouse-evm` (`:647`);
  4. `migrate.sh` (`:648`);
  5. apply `-l evm-lane-tier=app` (`:650-651`);
  6. `delete deployment evm-probe --ignore-not-found` (`:659`);
  7. roll out `evm-api` then `evm-indexer` (`:660-661`).
- **Smoke** runs from inside the evm-api pod (`:667-676`): `/healthz`, `/robinhood/pulse?limit=2`, and `/base/pulse` must return **404**.
- The summary prints `VITE_HOOD_API_BASE_URL=https://t-hood-${NS}.trenchers.ai` and a rollback recipe that re-applies the whole manifest at the previous sha (`:737-749`).
- Workflow header: `ft-evm D4ps_v6 … (OPTIONAL)` (`:10-19`).


## 2. Where the blockchain data comes from

### 2.1 Provider and endpoints

- **Alchemy, one account, one key, no failover.** The example secret names Alchemy's Robinhood mainnet endpoints: `wss://robinhood-mainnet.g.alchemy.com/v2/...` and `https://robinhood-mainnet.g.alchemy.com/v2/...` (`k8s/testing/evm/secrets.example.yaml:29-30`). The code never names a provider for the standard methods. It does call one **Alchemy-only** method, `alchemy_getAssetTransfers` (`src/http_rpc.rs:364-379`), so the API's `/funding` feature is tied to Alchemy.
- `ST_EVM_WSS_URL` and `ST_EVM_HTTP_URL` have no defaults. Without them the indexer exits with code 2 (`src/config.rs:153-154`, `src/bin/evm_indexer.rs:252-258`). Each variable holds **one URL**. `HttpRpc` is `{client, url}` (`src/http_rpc.rs:43-53`). There is no list of fallback endpoints, no hedging and no second provider.
- **The chain id is never checked against the endpoint.** `ST_EVM_CHAIN_ID` (default 4663, `src/config.rs:160`) is read, but the code never calls `eth_chainId` (a repo-wide grep of JSON-RPC method strings finds none, see 2.2). A mis-set URL would index another chain's logs under `chain='robinhood'`.
- **evm-indexer** uses both URLs (`src/bin/evm_indexer.rs:290, 609`). **evm-api** uses only the HTTP URL: `ApiState::rpc_from_env` (`src/http_server.rs:225-229`), and the rate refresher's `OnchainQuotes::from_env` (`src/onchain_quotes.rs:378`). The manifest gives evm-api only that one key (`k8s/testing/evm/evm-lane.yaml:389`).

### 2.2 JSON-RPC methods, complete set at this SHA

| Method | Transport | Caller(s) | Site |
|---|---|---|---|
| `eth_subscribe("logs", {topics:[[4 Pons topic0s]]})` | WSS | indexer socket task | `src/transport.rs:189-198, 396-400` |
| `eth_subscribe("newHeads")` | WSS | indexer socket task | `src/transport.rs:235-243, 411-419` |
| **NEW** `eth_subscribe("logs", {address:[set], topics:[[Transfer]]})` | WSS | indexer, live ERC-20 Transfer overlay | `src/transport.rs:214-222, 423-437, 447-478` |
| **NEW** `eth_unsubscribe` | WSS | re-subscribes when the tracked set changes, or when a stale ack arrives | `src/transport.rs:225-233, 450-455, 517-524` |
| `eth_blockNumber` | HTTP | indexer head (`src/indexer.rs:1112`); on-chain rates (`src/onchain_quotes.rs:504`) | `src/http_rpc.rs:190-196` |
| `eth_getLogs`, topic0 only, no address filter | HTTP | Pons walk (`src/indexer.rs:1190-1194`); **V3 `Swap` over the whole chain, last 400 blocks** (`src/onchain_quotes.rs:510-513`) | `src/http_rpc.rs:199-217, 226-267` |
| `eth_getLogs`, address-filtered, chunked | HTTP | transfer walk (`src/indexer.rs:1378-1387`); holder catch-up (`src/indexer/catch_up.rs:303-312`); **NEW** sniper replay of `CurveBuy` for each batch's curves (`src/indexer/catch_up.rs:364-373`) | `src/http_rpc.rs:288-339` |
| `eth_getBlockByNumber(n, false)` | HTTP | header timestamps not covered by `newHeads` | `src/http_rpc.rs:562-575`, `src/block_time.rs:155, 226` |
| `eth_call` at `"latest"` | HTTP | ERC-20 `decimals/name/symbol/totalSupply`, Pons `getReserves` (`0x0902f1ac`), Pons image (`0xfb7f21eb`), description (`0x7284e416`), **NEW** socials (`0x53cd512a`); V3 `slot0`, `fee`, factory `getPool` | `src/http_rpc.rs:342-350, 381-593`; `src/onchain_quotes.rs:397-414, 646` |
| **NEW** `eth_getBalance` at `latest`, as a **JSON-RPC batch** (one POST, N entries) | HTTP | evm-api holder/trader enrichment | `src/http_rpc.rs:116-188`; `src/http_server.rs:1072` |
| **NEW** `alchemy_getAssetTransfers` (`category:["external"]`, `fromBlock 0x0`, `maxCount 5`) | HTTP | evm-api `/terminal/{token}/funding` and funder labels on top-traders | `src/http_rpc.rs:364-379`; `src/http_server.rs:960, 1131, 2475` |

Not used anywhere: `debug_*`, `trace_*`, `eth_getBlockReceipts`, `eth_getTransactionReceipt`, Multicall3 (every `eth_call` is its own request), `safe` or `finalized` block tags. The only JSON-RPC batch request is `eth_getBalance`.

The one non-chain HTTP source is Coinbase spot `ETH-USD`, the fallback rate (`src/quote_usd.rs:485`), with a 5 s client timeout (`src/quote_usd.rs:498-500`).

### 2.3 Cadence, spans and batch sizes

| Knob | Default | Site |
|---|---|---|
| Poll when caught up (`ST_EVM_POLL_SECS`) | 2 s | `src/bin/evm_indexer.rs:80, 262`; manifest `evm-lane.yaml` sets `"2"` |
| Safe depth (`ST_EVM_SAFE_DEPTH`) | 8 blocks | `src/config.rs:200` |
| `eth_getLogs` span (`ST_EVM_GETLOGS_MAX_RANGE`) | 500 blocks | `src/config.rs:202` |
| Backfill span (`ST_EVM_BACKFILL_SPAN`, 0 = same as live) | 0 | `src/bin/evm_indexer.rs:286` |
| Backfill depth | 1,000,000 blocks | `src/bin/evm_indexer.rs:90, 264` |
| Cold-start lookback | 20,000 blocks | `src/bin/evm_indexer.rs:83, 263` |
| Holder budget (newest launches tracked) | 500 | `src/config.rs:207` |
| **NEW** wanted tokens tracked on top of the budget | 500, TTL 1,800 s | `src/config.rs:218, 224` |
| **NEW** tokens named in the live Transfer subscription | 200 | `src/config.rs:213` |
| Address chunk per `eth_getLogs` | 100 | `src/config.rs:243` |
| **NEW** catch-up: one step every 4 walks, ≤8 spans per step, batch cut at 200,000 blocks | | `src/bin/evm_indexer.rs:177, 1014-1017`; `src/indexer/catch_up.rs:65, 74` |
| Transfer-walk backlog before a hole is accepted | 20 spans | `src/indexer.rs:362` |
| Metadata / curve-price / media resolution per pass | 64 each (media runs **twice** per walk) | `src/indexer.rs:347`; `src/bin/evm_indexer.rs:893-900` |
| Header fetch concurrency | 8 (`buffer_unordered`) | `src/block_time.rs:51, 226-230` |
| Wanted-set read | every 10 loop iterations | `src/bin/evm_indexer.rs:111, 687` |
| Socket session budget (forced reconnect) | 3,600 s | `src/bin/evm_indexer.rs:622` |
| On-chain USD rates | every 30 s, 400-block window, 12 s budget, ≤24 new pools, ≤12 `slot0` reads | `src/quote_usd.rs:81, 85`; `src/onchain_quotes.rs:91, 109, 119` |

**Loop shape.** The main loop (`src/bin/evm_indexer.rs:685-1155`) walks again **immediately** after a successful span, with no sleep (`:1021`). It sleeps only when the watermark is within `safe_depth` of the head. On this chain (about 9 to 10 blocks/s) the loop almost never idles (`:839-850, 1000-1013`). The consequence is that `commit_live`, the backfill and the idle status lines (`:1024-1148`) practically never run in steady state.

**Per-walk RPC cost (estimate from code, not measured).**
- 1 `eth_blockNumber`.
- `ceil(span/500)` Pons `eth_getLogs`.
- `ceil(tracked/100)` Transfer `eth_getLogs`. `tracked` is at most 500 + 500, so up to 10 calls.
- Header calls only for blocks `newHeads` missed.
- Metadata work, up to about 64×5 + 128×3 + 64 **sequential** `eth_call`s when the resolution queues are full (`src/indexer.rs:2615-2760`).
- A catch-up step every 4th walk: ≤8 spans × address chunks.

**Rate limiting.** There is **no client-side rate limiter or CU budget** on the indexer. The only concurrency bound is the header fan-out of 8. Every other call is sequential on the single main task. evm-api caps provider calls at **8 in flight per process** with a semaphore (`src/http_server.rs:118-126, 200`), taken after a per-key single-flight gate (`src/http_server.rs:132-168, 903-913`). The `Retry-After` header is never read.

**Two rate refreshers against one key.** Both evm-api (`src/bin/evm_api.rs:32-33`) and evm-indexer, when publishing (`src/bin/evm_indexer.rs:408-409`), run `QuoteUsd::start`. Each does a whole-chain, unfiltered V3 `Swap` `eth_getLogs` every 30 s.

---


## 3. End-to-end data path

Below: the consolidated graph, then the ClickHouse write half (3a) and the Redis/push half (3b) in detail. Every edge is labelled with the function that performs it. Citations for each hop are in 3a and 3b.

```mermaid
flowchart TB
  subgraph RPC["Alchemy Robinhood mainnet (one key, no failover)"]
    WSS["WSS: eth_subscribe logs(4 Pons topic0) + newHeads + logs(Transfer, addr set ≤200)"]
    HTTP["HTTP: eth_blockNumber, eth_getLogs, eth_getBlockByNumber, eth_call@latest"]
    HTTPAPI["HTTP (evm-api): eth_call getReserves, batched eth_getBalance, alchemy_getAssetTransfers, V3 Swap getLogs"]
  end

  subgraph IDX["evm-indexer (1 replica, Recreate, single main task, no probe, no metrics)"]
    SOCK["transport::run_once_with_heads_and_transfers<br/>try_send → mpsc LiveMsg(65,536) drop-newest"]
    DRAIN["main loop: rx.try_recv drain ≤32,768 / wait_for_tick_or_socket → apply_live"]
    WANTR["WantedReader::read ZREVRANGEBYSCORE (every 10 ticks, awaited inline, no timeout)"]
    SCAN["Indexer::scan → HttpRpc::get_logs_walked (500-block spans, split_range bisect) → JsonLog::into_raw_log (block_hash dropped)"]
    OBS["Indexer::observe (removed → return) → pons::parse_pons_log<br/>Launched→registry.on_launch + publish_launch('new')<br/>Trade→pending BTreeMap keyed (block,log_index) or_insert"]
    LTR["Indexer::observe_live_transfer → live_overlay (RAM; removed-aware)"]
    RES["resolve_metadata / resolve_curve_prices / resolve_media (sequential eth_call)<br/>record_quote_asset → INSERT quote_assets"]
    TW["Indexer::scan_transfers → HolderLedger::fold → drop_overlay_below"]
    CU["catch_up_step every 4 walks (shadow ledger, ≤8 spans) → adopt_batch"]
    BR["build_rows_with: look_up_unknown_curves(3s) → BlockTimes::resolve_all(8 in flight) → VerSequencer::next_ver → row::build_trade_row"]
    STG["EvmWriter::stage (insert-once gate) — accepted ⇒ Publisher::terminal_trade + vitals fold → 'bar'"]
    CS["Indexer::commit_scan(to): media gate → finalize_bundles → write_holders(holders→token_holders→wallet_cohorts) → publish_cohorts → write_token_dimension(INSERT tokens, 'metadata_update') → flush_for_scan(INSERT trades) → watermark_for → commit_watermark(None) → forget_inserted_below"]
    LIVE["commit_live_fast (socket, 150 ms settle) / commit_live (idle, backfill) → INSERT trades, tokens (no watermark)"]
    BF["backfill (idle only): scan downward → commit_live → commit_backfill_floor (failure only logged)"]
    PUBQ["Publisher mpsc(4,096) try_send, drop+ResyncDebt"]
    BRIDGE["publisher::bridge_loop batch ≤128 pipelined PUBLISH"]
    MIR["image_mirror worker (4 permits) → st_common::image_push(512 jobs/64MiB) → CDN; run_recorder mpsc(256) → INSERT image_mirror"]
    PERTICK["per tick: publish_live_cohorts / publish_live_vitals('stats','bar') / learn_wanted_launches / publish_status('status')"]
  end

  subgraph CH["clickhouse-evm-0 (db pulse_evm, 6 GB server cap, 64Gi PVC, no backup)"]
    TR["trades RMT(ver)"]
    TK["tokens RMT(ver)"]
    HO["holders / token_holders / wallet_cohorts RMT(ver)"]
    WM["watermark RMT(updated_at) ORDER BY chain"]
    QA["quote_assets / image_mirror / derived_populated"]
    MV["candles_1s_mv → candles_1s → candles_1m_mv → candles_1m ; trader_daily_mv → trader_daily (fold at insert, no retraction)"]
  end

  subgraph RD["tenant Redis (shared with Solana stack)"]
    CHAN["PUBSUB robinhood:pulse:events (mint|json)"]
    ZS["ZSET robinhood:holders:wanted (score=unix s, TTL 1800 by score)"]
  end

  subgraph API["evm-api (1 replica, 17 routes, CORS Any, no auth, no rate limit)"]
    RT["axum router → check_chain (one chain) → handler"]
    CACHE["Coalesced 2s (/pulse,/board) + TtlCache+KeyedGate (search, holders, marks, windows, reserve, funding, balances)"]
    RDR["read::EvmReader (READ_OPTIONS: 10s, 3GB kill, 1.5GB spill, 2e8 rows, 4 threads) → DEDUPED_CTE trades FINAL"]
    QU["QuoteUsd::start (30s, on-chain V3 + Coinbase fallback)"]
    WANTW["WantedPublisher::want → mpsc(4,096) → publish_loop ZADD / ZREMRANGEBYSCORE"]
  end

  subgraph WS["st-ws-server (tenant, WS_CHAINS default robinhood)"]
    SUB["redis_bridge::start_pulse_events_channel_for_chain (1–30s resubscribe, no resync)"]
    MGR["WsManager::broadcast_pulse_raw_for_chain: pulse_chains gate → room gate (robinhood:TOKEN / robinhood:board) → conflation key → session mpsc(256) + latest backlog(4,096 keys) → kick"]
  end

  CLIENT["Browser (VITE_HOOD_API_BASE_URL = https://t-hood-ft-1.trenchers.ai; WS via tenant t-ws host)"]

  WSS --> SOCK --> DRAIN
  DRAIN -->|Log Pons| OBS
  DRAIN -->|Log Transfer| LTR
  DRAIN -->|Head → note_block_time| BR
  HTTP --> SCAN --> OBS
  HTTP --> RES
  HTTP --> TW
  HTTP --> CU
  HTTP --> BR
  OBS --> BR --> STG --> CS
  STG --> LIVE
  TW --> CS
  CU --> CS
  LTR --> CS
  BF --> LIVE
  RES --> QA
  CS --> TR & TK & HO & WM
  LIVE --> TR & TK
  MIR --> QA
  TR --> MV
  STG --> PUBQ
  CS --> PUBQ
  PERTICK --> PUBQ
  OBS --> PUBQ
  PUBQ --> BRIDGE --> CHAN --> SUB --> MGR --> CLIENT
  WANTR --> ZS
  CLIENT -->|REST GET| RT --> CACHE --> RDR
  RDR --> TR & TK & HO & WM & QA & MV
  RT --> WANTW --> ZS
  RT --> HTTPAPI
  QU --> HTTPAPI
```

In the diagram, `WANTR --> ZS` means "reads from". The key ordering facts:

1. A `terminal_trade` frame is enqueued at `stage()` acceptance, **before** the `trades` INSERT (`src/indexer.rs:3040-3087`).
2. `cohort_update` is published only after the holder snapshot insert.
3. The watermark is the last write of `commit_scan` (`src/indexer.rs:3492`).
4. MVs fold every inserted block, and nothing retracts them.


### 3a. Write path

#### Who writes to ClickHouse
- **Only `evm-indexer` writes ClickHouse.** Every insert in the crate goes through `EvmWriter` (`src/writer.rs:749,781,794,832,855,873,1048,1196`). `EvmWriter` is built in exactly two places, both in `src/bin/evm_indexer.rs`: the main writer (`:295-297`) and a second, separate writer for image-mirror markers (`:476`). There is no insert in `http_server.rs`, `read.rs` or `bin/evm_api.rs`. The only thing `evm-api` writes is the Redis wanted set (`src/bin/evm_api.rs:45`, `src/wanted.rs:106-120`).
- Database is hard-coded `"pulse_evm"` at both construction sites (`src/bin/evm_indexer.rs:297,476`).
- **Client and settings:** the `clickhouse` crate's HTTP `Client`, `insert::<Row>(table)` → `write()` per row → `end()`. Every insert is one synchronous HTTP INSERT (RowBinary) per call. **No `async_insert`, no `wait_for_async_insert`, no `insert_deduplication_token`** anywhere in the crate, the pulse_evm migrations or `k8s/testing/evm` (grep returned nothing). The insert client has no read bounds. A second `read_client` carries `READ_OPTIONS`, so a 10 s `max_execution_time` cannot fail large batches (`src/writer.rs:587-593,615-627`).
- Engine-level dedup is `non_replicated_deduplication_window = 1000` on `trades`, `tokens`, `holders`, `token_holders`, `wallet_cohorts` and `image_mirror` (`migrations/clickhouse/0051_pulse_evm_init.sql:280`, `0052_pulse_evm_tokens.sql:133`, `0055_pulse_evm_holders.sql:91`, `0056_pulse_evm_token_holders.sql:131`, `0070_pulse_evm_wallet_cohorts.sql:43`, `0066_pulse_evm_image_mirror.sql:71`). It is not set on `watermark`, `quote_assets` or `derived_populated` (`0051:306-308`, `0067:45-46`, `0064:63-64`).

#### Table → writer function → trigger → batch policy

| Table (engine, key) | Writer fn | Called from | Batch / cadence | On failure |
|---|---|---|---|---|
| `trades` RMT(ver), `ORDER BY (chain, token, block_number, tx_hash, log_index)`, `PARTITION toYYYYMMDD(block_time)`, no TTL (`0051:272-280`) | `EvmWriter::flush_inner` (`writer.rs:741-770`) through `flush` (`:727`) or `flush_for_scan` (`:737`) | `commit_scan` (`indexer.rs:3460`), `commit_live` (`:3542`), `commit_live_fast` (`:3172`) | The whole `pending: Vec<TradeRowWire>` goes in one INSERT per commit. There is no size cap. Cadence: every forward walk step (roughly continuous at ~10 blocks/s), the socket fast path (150 ms settle, `bin/evm_indexer.rs:1252,1282-1291`), idle live commits and backfill commits (`:1029,1085`) | The buffer is **retained** and the same rows retry. Keys are marked inserted only after `end()` returns Ok (`writer.rs:756-762`) |
| `tokens` RMT(ver), `ORDER BY (chain, token)` (`0052:126-133`; columns added by 0057/0068/0071) | `write_tokens` (`writer.rs:777-787`) | `write_token_dimension` (`indexer.rs:3179-3201`), from `commit_scan` (`:3434`) and `commit_live` (`:3531`) | Only rows whose content digest changed since this process last wrote them (`dimension_digest` `indexer.rs:306-339`, check at `:3305-3309`). `ver` comes from the process-lived `token_seq` (`:3308`). Gated on `media_loaded` (`:3189`) | Error propagates (`?`). Digests are recorded only after success (`:3199`), so the rows are rebuilt and resent |
| `quote_assets` RMT(ver), `ORDER BY (chain, address)` (`0067:45-46`) | `write_quote_assets` (`writer.rs:790-800`) | `record_quote_asset` (`indexer.rs:917-956`), from `resolve_metadata` (`:2699-2711`) | One row per asset, once, and only when symbol and decimals are both known | Logged. The asset stays pending and is asked again |
| `holders` RMT(ver), `ORDER BY (chain, token, holder)` (`0055:84-91`) | `write_holders` (`writer.rs:828-838`) | `Indexer::write_holders` (`indexer.rs:2285-2332`) | A full snapshot of every tracked token: top-N plus the deployer row (rank 0) plus tombstones for wallets that left the top-N plus retirement tombstones (`build_holder_rows` `:1984-2282`). One INSERT | `?` returns and `holders_dirty` stays set. `written_holders` is committed right after this insert (`:2307`) |
| `token_holders` RMT(ver), `ORDER BY (chain, token)` (`0056:127-131`; bundler columns from 0069) | `write_token_holders` (`writer.rs:848-861`) | Same, second insert (`indexer.rs:2308`) | One summary per ledger token plus retired summaries with `ledger_complete=0`. Minted last so its `ver` outranks its own batch (`:2228-2233`) | `?`, dirty stays set |
| `wallet_cohorts` RMT(ver), `ORDER BY (chain, token, wallet)` (`0070:39-43`) | `write_wallet_cohorts` (`writer.rs:864-879`) | Same, third insert (`indexer.rs:2313`) | Only wallets whose packed flags differ from `written_cohorts`, plus tombstones on retirement. Nothing is written until the read-back `cohorts_loaded` (`:2145`) | `?`, dirty stays set |
| `watermark` RMT(updated_at), `ORDER BY chain` (`0051:306-308`, `backfill_floor` from `0053:63`) | `write_cursor_row` (`writer.rs:1195-1200`) through `commit_watermark` (`:1227-1282`) or `commit_backfill_floor` (`:1204-1219`) | `commit_scan` (`indexer.rs:3492`), `Indexer::commit_backfill_floor` (`:3516-3522`, bin `:1097`) | One row, read-modify-write (`read_cursors` then insert) | Watermark: `?`, not advanced. Backfill floor: **logged only** (`bin/evm_indexer.rs:1097-1099`) while the RAM `backfill_cursor` has already moved (`:1087`) |
| `image_mirror` RMT(ver = landed ms), `ORDER BY (chain, token)` (`0066:67-71`, `source_uri` from 0072) | `write_image_mirror` (`writer.rs:1041-1054`) | `run_recorder` task (`image_mirror.rs:822-878`) over its own `EvmWriter` (`bin/evm_indexer.rs:476-482`) | Gathers for 5 s after the first marker, then one INSERT. On failure retries every 30 s. Backlog capped at 10,000, oldest dropped (`image_mirror.rs:785-791,862-876`) | Rows kept. The oldest are dropped past the cap, which costs one re-PUT after a restart |
| `candles_1s`/`candles_1m`/`trader_daily` (AggregatingMergeTree via MVs 0059/0061/0063) | Not written directly. Folded at insert time from `trades` (`0059:57`, `0063:34` filter `is_deleted = 0`) | Every `trades` insert | Same as `trades` | An MV folds every inserted block, which is why the insert-once set exists |

`derived_populated` (0064) is written only by `k8s/testing/evm/migrate.sh` on the MV pass, never by the daemon (no writer function exists for it).

#### Hop-by-hop write path (ASCII-graph ready)

```
[WSS logs+newHeads+Transfer sub]                     [HTTP eth_getLogs]
 transport::run_once_with_heads_and_transfers         Indexer::scan (indexer.rs:1190)
  (bin/evm_indexer.rs:619)                             -> HttpRpc::get_logs_walked
   try_send LiveMsg -> mpsc(65_536) (bin:604,637-645)   -> JsonLog::into_raw_log (rpc.rs:92)
        |                                                     |
 rx.try_recv drain (bin:828-837) / wait_for_tick_or_socket (bin:1261-1305)
        |                                                     |
 apply_live (bin:1230) ------------------------------+        |
   Head  -> Indexer::note_block_time -> BlockTimes    |        |
   Log   -> observe_live_transfer (indexer.rs:1445)   |        |
              -> live_overlay / live_marks (RAM only) |        |
            else Indexer::observe (indexer.rs:1128) <-+--------+
              removed? -> return (1131)
              pons::parse_pons_log
                Launched  -> launch_block, token_launch_block, ledger.note_launch,
                             token_deployer, token_curve, registry.on_launch,
                             publish_launch (Redis 'new', if > publish_floor)
                Graduated -> registry.on_graduated
                Trade     -> pending: BTreeMap<(block, log_index), Pending> (or_insert, 1173)
        |
 resolve_metadata / resolve_curve_prices / resolve_media (eth_call; RAM registry)
 Indexer::scan_transfers (indexer.rs:1314) -> HolderLedger::fold (holder_ledger.rs:414)
        -> drop_overlay_below (1626)            [forward walk only]
        |
 Indexer::commit_scan(to) (indexer.rs:3363)       | commit_live (3529) | commit_live_fast (3167)
   media_loaded gate (3377)                        |  (idle / backfill)  |  (socket, no lookup)
   build_rows -> build_rows_with (2896)
     look_up_unknown_curves (2842, 3 s timeout, <=200 curves) -> read_launches_by_curve
     BlockTimes::resolve_all (eth_getBlockByNumber, 8 in flight)
     per pending: registry.resolve -> snipers/block_buys -> VerSequencer::next_ver
        -> row::build_trade_row -> EvmWriter::stage (writer.rs:644)   [insert-once gate]
             accepted && block > publish_floor -> Publisher::terminal_trade + fold_live_trade -> bar
   finalize_bundles(to) (1956)                         [scan only]
   write_holders (2285) if holders_dirty:              [scan only; else idle/backfill/adopt]
        build_holder_rows -> INSERT holders -> INSERT token_holders -> INSERT wallet_cohorts
        -> publish_cohorts (Redis cohort_update, after storage)
   write_token_dimension (3179) -> build_token_rows (digest filter; metadata_update push)
        -> INSERT tokens
   EvmWriter::flush_for_scan(to) (writer.rs:737) -> INSERT trades (one block)
        -> mints FlushToken{rows, highest_block, scanned_to}
   holders not durable? -> return held_for_holders (no watermark)
   watermark_for(to, BlockTimes::lowest_unresolved) (indexer.rs:422)
   EvmWriter::commit_watermark(chain, mark, &token, None) (writer.rs:1227)
        -> read_cursors -> INSERT watermark{last_block, heal 0/0, backfill_floor carried}
   forget_inserted_below(mark) (writer.rs:685)
        |
 [ClickHouse pulse_evm.trades] --MV--> candles_1s --MV--> candles_1m ; trades --MV--> trader_daily
```

Side writers: `record_quote_asset` → `quote_assets`; `run_recorder` → `image_mirror`; backfill → `commit_live` + `commit_backfill_floor` → `watermark`.

#### Notable write-path facts
- **The trade frame is pushed before the row is durable.** `terminal_trade` fires on `stage()` acceptance, before `flush` (`indexer.rs:3041-3087`). A failed flush retains the rows, but a crash between push and flush means the client saw a trade that only reaches storage when the forward walk re-reads it.
- **`stage()` checks for duplicates with a linear scan over `pending`** (`writer.rs:651-655`). Each stage is O(pending), so a large held batch costs O(n²).
- **The dimension digest cache is RAM-only** (`indexer.rs:780`). After every restart the first commit rewrites every datable token row once with a new `ver`. `graduated_block` is always written as `0` (`indexer.rs:3289`).
- **A holder snapshot is three non-atomic inserts** in the order holders → summary → cohorts. Readers can land between them (`indexer.rs:2290-2298`). Coherence is kept by version ordering, with the summary minted last (`:2228-2233`).
- **Graduated-token trades are still not ingested.** `TOPICS` is four Pons topics (`indexer.rs:214-219`), a test pins `TOPICS.len() == 4` (`:6667`), and `PONS_MEME_HOOK` is still declared and unused (`src/venues/pons.rs:37`, `http_server.rs:2079`).

---


### 3b. Redis/push path

#### Producer: `evm-indexer` → Redis pub/sub

- **Enabling it.** `ST_EVM_PUBLISH` is on by default. The Redis URL is `ST_EVM_REDIS_URL`, else `REDIS_URL` (`crates/st-indexerd-evm/src/bin/evm_indexer.rs:398-421`). Without a URL the indexer logs "nothing is published; the board and the terminal poll" (`:419`).
  - The manifest injects the tenant's `REDIS_URL` from `trenchers-secrets`. On the indexer that secret key is **mandatory** (`k8s/testing/evm/evm-lane.yaml:298-300`), so a missing key fails container creation. On the API it is optional (`:372-374`).
- **Publish floor.** `publish_floor = max(seed_above, head - cold_lookback)`, where `seed_above = watermark.unwrap_or(cold_floor)` (`bin/evm_indexer.rs:382, 1219-1221`). Frames are only emitted for blocks above the floor (`src/indexer.rs:1157, 3048`). The floor is also the insert-once seed boundary.
  - Consequence: after a restart, trades already durable above the watermark are refused by `stage` and so are not re-published.
  - Trades that were buffered but not flushed are re-published under a new `epoch`.
- **Handle.** `Publisher::start` (`src/publisher.rs:384-395`) builds:
  - `mpsc::channel(PUBLISH_QUEUE_CAP = 4096)` (`:63, 385`)
  - channel name `st_common::redis_keys::pulse_events(chain)` = `robinhood:pulse:events` (`:387`; test `:788`)
  - `epoch` = boot unix ms (`:416`); `seq` = a per-process `AtomicU64` (`:435-437`)
- **Enqueue.** `send()` serialises to JSON and calls `try_send(envelope(mint, json))`. It never awaits. A full or closed channel increments `stats.dropped` (`:608-618`). The envelope is `mint|{json}` (`:623-629`).
- **Bridge.** `bridge_loop` (`:672-744`):
  1. Takes the first frame plus up to `PUBLISH_BATCH_MAX = 128` more via `try_recv` (`:65, 681-688`).
  2. Connects lazily (`redis::aio::ConnectionManager::new`, `:746-749`). On connect failure the batch is dropped and counted, with 0.5 s→30 s exponential backoff (`:66-67, 692-711`).
  3. Prepends one `resync` frame when `ResyncDebt::owed > 0` (`:713-717`). The resync has an empty routing key and body `{"kind":"resync","reason":"bridge_lag","skipped":N}` (`:631-637`).
  4. Pipelines `PUBLISH channel frame` per frame (`:718-721`).
  5. On an Ok reply, settles the debt (`:723-732`). On an error, drops the batch, counts it, and resets the connection (`:733-741`).
- **No timeouts.** redis-rs is 0.27.6 (`Cargo.lock:4564-4565`). `ConnectionManager::new` uses the default config, where `DEFAULT_RESPONSE_TIMEOUT = None` and `DEFAULT_CONNECTION_TIMEOUT = None` (`~/.cargo/registry/.../redis-0.27.6/src/aio/connection_manager.rs:73-74`). A hung Redis therefore stalls the bridge task, the 4096 queue fills, and frames drop. The ingest path is unaffected.
- **Ack semantics.** `PUBLISH` returning Ok means Redis accepted the frame, not that any subscriber received it. Frames published while st-ws-server's subscriber is reconnecting are lost and **no resync is owed** (UNVERIFIED that the FE detects this through a seq gap; see risks).

#### Frame vocabulary (the `kind` tag, `src/publisher.rs:343-368`)

Every frame body carries `chain`, `mint`, `seq` and `epoch`; `resync` is the exception. The envelope routing key is `mint`, or empty for `resync`.

| kind | Emitted from | Body | Delivered by st-ws to |
|---|---|---|---|
| `new` | `Indexer::publish_launch` (`indexer.rs:3127-3161`), socket or walk launch log above the floor (`:1157-1158`) | `CardBody{chain,mint,state:TokenCard,seq,epoch,published_at_ms}` (`publisher.rs:329-337`). `TokenCard` fields are at `:89-138`: token, curve, deployer, quote_token, name, symbol, image_uri, description, socials+links, total_supply, decimals (+known), graduation_threshold, curve_price_quote, launch_block, launch_time_ms, graduated, stage | every session holding the chain (global) |
| `metadata_update` | `indexer.rs:3349`. Sent only when the whole card changed (`publisher.rs:125-128`) | same `CardBody` | every chain session |
| `terminal_trade` | stage-accept path `indexer.rs:3048-3062`. Sent **before the CH flush** (`:3040-3047`) | `TradeBody` (`publisher.rs:239-272`): side, trader, quote_token, quote/token amounts (scaled + raw strings), price_quote, quote_usd(+source), price_usd, market_cap_quote/usd, ts, block_time_ms, block_number, log_index, tx_hash, is_dev/sniper/bundler/insider, fee_quote | sessions in room `robinhood:<token>` OR room `robinhood:board` |
| `stats` | `Indexer::publish_live_vitals` → `pb.live_stats` (`indexer.rs:1829-1860`), per tick (`bin/evm_indexer.rs:858-860`) | `StatsBody` (`publisher.rs:203-218`): price_quote/usd, market_cap_quote/usd, quote_usd, last_ts_ms, `w5m` strip (quote + USD volumes), published_at_ms | room `robinhood:<token>` only |
| `bar` | per trade: open bar (`indexer.rs:3109-3114`); closed on tick (`:1852`) | `BarBody{res_secs:60, bar:{t,o,h,l,c,v,n}, closed, quote_usd}` (`publisher.rs:225-235`, `vitals.rs:47-55`) | room `robinhood:<token>` only |
| `cohort_update` | `publish_cohorts` diff vs last push (`indexer.rs:2340-2350`), from the tick drain (`bin/evm_indexer.rs:851`) and fast path (`:1298`) | `CohortBody{state:CohortState}` (`publisher.rs:290-315`): holders, top10_pct, dev_pct, dev_ever_held, insiders(+pct), snipers(+pct), bundlers(+pct), cohort_reason | every chain session (global) |
| `status` | `publish_status` for **wanted** tokens whose verdict changed (`indexer.rs:1076-1106`), per tick (`bin/evm_indexer.rs:867`) | `StatusBody{state: http_server::StatusResponse}` (`publisher.rs:319-327`, `http_server.rs:2085+`) | room `robinhood:<token>` only |
| `resync` | bridge debt (`publisher.rs:631-637`) | `{kind:"resync",reason:"bridge_lag",skipped}`, no seq/epoch | every chain session (empty mint = global) |

The manifest README still lists only four kinds (`k8s/testing/evm/README.md:16`). There are eight.

#### Relay: Redis → `st-ws-server` → browser

1. **Subscribers.** `main.rs:301-305` starts one subscriber per chain in `WS_CHAINS`. `extra_chains_from_env` treats unset as `robinhood`, an explicit empty value as off, and drops `solana` (`crates/st-ws-server/src/redis_bridge.rs:667-684`).
2. **Subscription loop.** `start_pulse_events_channel_for_chain` (`redis_bridge.rs:696-825`) subscribes to `robinhood:pulse:events` on a dedicated pub/sub connection (`connect_channel`, `:37-50`). It reconnects forever with 1 s→30 s backoff (`:29-34, 821-822`) and counts `ws_redis_sub_reconnects_total` (`:708-710`). A reconnect sends **no resync** to sessions.
3. **Parsing.** `split_pulse_frame` (`:618-627`) → `ws.broadcast_pulse_raw_for_chain(chain, mint, body)` (`:735-737`). Legacy bare JSON and malformed-prefix recovery paths are at `:738-813`.
4. **`WsManager::broadcast_pulse_raw_for_chain`** (`crates/st-ws/src/manager.rs:3291-3560+`):
   - Wraps the body verbatim as `{"type":"event","data":{"type":"pulse_event","mint":…,"payload":<body>}}` (`manager.rs:784-793`). The body is parsed once for `kind`, plus a msgpack/deflate encode when binary sessions exist (`:3300-3316, 3432-3466`).
   - **Chain gate:** `session.pulse_chains.contains(chain)` (`:3484-3486`). This is set by client message `set_pulse_chains` (`:2762-2791`) with cap `MAX_PULSE_CHAINS_PER_SESSION = 8` (`:62`). The default is `{solana}` (`:1079`).
   - **Room key:** `chain:mint` for non-Solana chains (`:3373-3378`). Board room: `chain_board_room(chain)` = `robinhood:board` (`:43-45, 3383`).
   - **`terminal_trade` scope:** with `WS_SCOPE_TERMINAL_TRADE` (default on, `st-ws-server/src/main.rs:219-226`), delivered only when the session holds `robinhood:<token>` or `robinhood:board` (`manager.rs:3504-3524`).
   - **Room-only kinds** `stats|bar|status`: delivered only to `robinhood:<token>` holders (`:3365-3367, 3525-3527`).
   - **Room subscribe cap:** `subscribe_room` is limited to `MAX_ROOMS_PER_SESSION = 5`, and the board room counts toward it (`:28, 2671-2690`). There is **no validation** of the room string and **no auth check** on subscribe.
   - **Conflation key** `(BK_PULSE, "{chain}:{kind}:{mint}")` (`:3409-3413`), refined as follows:
     - per trade `…:{tx_hash}:{log_index}` when delivered through the board room, so board folds are not conflated away (`:3384-3398, 3545-3549`)
     - per bar start `…:{bar.t}` for `bar` (`:3399-3408`)
     - a terminal room's `terminal_trade` keeps the per-token key: a slow terminal sees only the latest trade, by design (`:3390-3392`)
   - **Backpressure:** per-session `mpsc(CLIENT_BUFFER_SIZE = 256)` (`st-ws-server/src/main.rs:83`, `manager.rs:2446`). On full, the frame parks in the `latest` backlog map (supersede by key). Past `LATEST_BACKLOG_MAX_KEYS = 4096`, the oldest key is evicted and a resync is marked if the frame was structural. Eviction streaks lead to a kick (`manager.rs:218, 1881-2010`). `is_card_structural_pulse_kind` treats everything except `trade|price_update|terminal_trade|discover_top|stats|bar|status` as structural (`:822-827`). For Hood, that means `new`, `metadata_update`, `cohort_update` and `resync` are structural.
   - **Lifecycle replay ring** (`WS_LIFECYCLE_REPLAY`, default **off**, cap 16,384; `st-ws-server/src/main.rs:209-211, 227-230`):
     - `ring_push` **clears the ring whenever the epoch changes** (`manager.rs:1494-1520`).
     - The ring and the per-session `lifecycle_cursor` are **not chain-scoped**. Hood structural frames carry the EVM indexer's boot-ms epoch, which differs from the Solana indexer's epoch.
     - With replay on, interleaved Solana and Hood structural frames would clear the ring on nearly every push, and cursors would read as `cursor_outside_ring` → `SnapshotRequired`.
     - Replay is set in staging secrets (`k8s/staging/secrets/secrets.enc.yaml:73`, value encrypted). ft-1's value is UNVERIFIED.

```
Pons log (wss/getLogs) → Indexer::observe → EvmWriter::stage(accepted)
   → Publisher::terminal_trade/new_token/... → try_send mpsc(4096)
   → bridge_loop (batch ≤128, pipeline PUBLISH) → Redis channel robinhood:pulse:events
   → st-ws-server start_pulse_events_channel_for_chain (per WS_CHAINS entry)
   → WsManager::broadcast_pulse_raw_for_chain (chain gate, room gate, conflation)
   → session mpsc(256) / latest-backlog(4096 keys) → WebSocket (json | msgpack | deflate)
```

#### Reverse channel: `evm-api` → Redis → `evm-indexer` (the wanted set)

1. **Write side.** `evm-api` builds `WantedPublisher::from_env(chain)` (`src/bin/evm_api.rs:42-45`, `src/wanted.rs:126-132`).
   - It is called from `/pulse` (`http_server.rs:1165`), `/board` (`:519`) and `overview_core` (`:799`, shared by `/overview` and `/open`).
   - The per-token throttle is `WANT_THROTTLE = 60 s` (`wanted.rs:67`), with a throttle map capped by pruning past 4,096 entries (`:73, 219-226`).
   - `try_send` goes into `mpsc(WANT_QUEUE = 4096)`; a full queue means the want is not recorded, so it retries on the next poll (`:69, 167-191`).
2. **Writer task.** `publish_loop` (`:233-274`) pipelines `ZADD <chain>:holders:wanted <now> <token>` per token. Every 32nd batch it also runs `ZREMRANGEBYSCORE key -inf now-ttl` (`:71, 256-267`). Connect failure: drop the batch and sleep 5 s (`:242-253`). Write failure: reset the connection (`:269-272`).
3. **Read side.** `WantedReader::read` runs `ZREVRANGEBYSCORE key +inf now-ttl LIMIT 0 max` (`wanted.rs:306-326`).
   - It is called **inline and awaited on the indexer's main loop** every `WANTED_REFRESH_TICKS = 10` ticks (`bin/evm_indexer.rs:111, 687-716`). There is no timeout, because redis-rs has none by default.
   - Parsed members feed `Indexer::set_wanted` (`indexer.rs:1299-1303`), then `tracked_tokens` for the transfer walk and `learn_wanted_launches` (a CH read per tick; `indexer.rs:1013-1030`, `bin/evm_indexer.rs:864`).
   - On read failure, once the last successful read is older than the TTL the set is cleared (`bin/evm_indexer.rs:701-714`, `wanted.rs:94-96`).
4. **Defaults.** TTL is `ST_EVM_HOLDER_WANTED_TTL_SECS` = 1800 (`config.rs:224`; manifest literal on both containers `evm-lane.yaml:306, 378`). Max is `ST_EVM_HOLDER_WANTED_MAX` = 500 (`config.rs:172, 218`).


## 4. Redis inventory

The EVM lane uses exactly **two** Redis names. Both come from `st_common::redis_keys` (`crates/st-common/src/redis_keys.rs:130-172`). A repo-wide grep for `pulse_events(`, `holders_wanted(` and related helpers finds callers only in `st-indexerd-evm` and `st-ws-server` (`redis_bridge.rs:702`).

The lane has **no** Redis locks, leases, streams, hashes, Lua scripts, checkpoints, caches, or `SETEX`/`EXPIRE` calls (grep of `crates/st-indexerd-evm/src` for `redis` hits only `publisher.rs`, `wanted.rs`, `bin/evm_indexer.rs`, `bin/evm_api.rs`, `http_server.rs`). `image_push` (st-common) uses no Redis. The `<chain>:room:events`, `<chain>:board:pulse`, `<chain>:signals:trades`, `<chain>:trenches:row_update*` and `<chain>:wallet:created:*` helpers exist (`redis_keys.rs:161-210`) but have **no EVM writer or reader**. `robinhood:room:events` is explicitly not relayed yet (`docs/architecture/st-ws-server.md:151`).

| Name | Type | Writer | Reader(s) | TTL / bound | Class | Only in Redis? | Redis down | Redis restarted empty | Redis slow |
|---|---|---|---|---|---|---|---|---|---|
| `robinhood:pulse:events` (`redis_keys::pulse_events`, `redis_keys.rs:161-163`; `publisher.rs:387`) | PUB/SUB channel, envelope `mint\|{json}` | `evm-indexer` `Publisher::bridge_loop` (`publisher.rs:672-744`), batched pipelined `PUBLISH` ≤128 | `st-ws-server` `start_pulse_events_channel_for_chain` (`redis_bridge.rs:696-825`), one connection per pod per chain | No retention (pub/sub). In-process bounds: indexer queue 4096 (`publisher.rs:63`); ws session buffer 256 plus 4096-key backlog (`st-ws-server/src/main.rs:83`, `manager.rs:218`). Throughput is roughly one frame per trade plus per-tick stats/bar/cohort/status (at the measured ~10 trades/s the frame rate is higher; UNVERIFIED exact) | **pub/sub bus** (ephemeral) | Nothing is only here: trades/tokens are in CH (the frame is sent *before* the CH flush, `indexer.rs:3040-3047`, but the buffer is retried). `stats`/`bar`/`cohort_update`/`status` values are computed in indexer RAM and **exist only on the wire**; REST recomputes equivalents from CH (UNVERIFIED equivalence for cohorts vs `/pulse`) | Indexer: frames dropped and counted, resync owed, ingest unaffected. ws-server: resubscribe loop, sessions get no frames and **no resync**, FE falls back to polling `evm-api` (UNVERIFIED FE behaviour) | Channel state is nil, so nothing is lost beyond the in-flight window. Subscribers reconnect in 1-30 s; frames published during that gap are delivered to nobody and the indexer does not know (PUBLISH OK) | No response timeout (redis-rs 0.27.6 default) → bridge task blocks, queue 4096 fills, frames drop with a resync later. Ingest unaffected. ws-server subscriber lag is bounded by redis-rs pub/sub buffering (UNVERIFIED bound) |
| `robinhood:holders:wanted` (`redis_keys::holders_wanted`, `redis_keys.rs:172-174`) | Sorted set, member = lowercase `0x` token, score = unix sec of last want | `evm-api` `WantedPublisher::publish_loop` `ZADD` + periodic `ZREMRANGEBYSCORE` (`wanted.rs:233-274`) | `evm-indexer` `WantedReader::read` `ZREVRANGEBYSCORE … LIMIT 0 500` (`wanted.rs:306-326`), every 10 ticks, awaited inline in the main loop (`bin/evm_indexer.rs:687-716`) | No key TTL. Members swept only every 32 API batches (`wanted.rs:71, 261-266`); the reader filters by score regardless. Size ≈ distinct tokens served in the last ~TTL plus sweep lag; the read is capped at 500 | **sync mechanism / ephemeral state** (cross-process control signal: API tells indexer what is looked at) | Yes, this is the only record of "what users are viewing", but it is soft state. Loss means cohorts for older tokens blank until re-wanted (≤60 s throttle + ≤10 ticks) | API: batch dropped, 5 s sleep, next poll re-wants. Indexer: read error logged; snapshot kept up to TTL (30 min) then cleared → tracked set = newest 500 launches only; ledgers of older tokens retired and cohort pills go NULL | Indexer next read returns empty → `set_wanted([])` immediately (a successful empty read, not an error) → older ledgers retired; they are re-filled within ~60 s of the next API poll, then the holder catch-up replays from launch (cost UNVERIFIED) | **Indexer main loop stalls** on the awaited read (no timeout), blocking walk/commit for the duration of a hang. API: writer task blocks, queue 4096 fills, wants dropped (request path unaffected) |

Things that are **not** in Redis:
- **Watermark/cursors:** in CH `pulse_evm.watermark` (other forks cover this).
- **Leadership:** none.
- **Dedupe:** in-process insert-once set.
- **st-ws replay ring and conflation backlog:** st-ws process RAM (`manager.rs:1494-1520, 1881+`).


## 5. ClickHouse: tables, MVs, read path, and why a dedicated server


### 5a. Tables & MVs

Database `pulse_evm` (created `migrations/clickhouse/0051_pulse_evm_init.sql:124`). 21 migration files touch it: 0051-0064, 0066-0072 (no 0065 file exists; `ls migrations/clickhouse`). Note version **0052 is shared** by `0052_fee_claims.sql` (Solana `pulse.fee_claims`, boot-applied via `crates/st-indexer/src/persistence/clickhouse.rs:3855`) and `0052_pulse_evm_tokens.sql` (MANUAL).

No `ReplacingMergeTree(ver, is_deleted)` form is used anywhere: `is_deleted` is an ordinary column filtered at read time. No projections exist on any pulse_evm table (grep for `PROJECTION` over 0051-0072 returns nothing). No `async_insert`, no `insert_deduplication_token` in the crate (grep over `src/` returns zero hits).

| Table (created in) | Engine | ORDER BY | PARTITION BY | TTL | Skip idx / constraints / settings | Later ALTERs |
|---|---|---|---|---|---|---|
| `trades` (0051:129-280) | `ReplacingMergeTree(ver)` (0051:272) | `(chain, token, block_number, tx_hash, log_index)` (0051:278) | `toYYYYMMDD(block_time)` (0051:273) | **none** | `idx_block` minmax GRAN 4 (0051:246), `idx_trader` bloom_filter(0.01) GRAN 4 (0051:250); CHECKs `venue_stamped`, `chain_stamped`, `ver_stamped`, `quote_token_stamped` (0051:255-270); `non_replicated_deduplication_window = 1000` (0051:279-280) | `fee_raw UInt128`, `fee_known UInt8` (0054:62) |
| `watermark` (0051:293-308) | `ReplacingMergeTree(updated_at)` (0051:306) | `chain` (0051:308) | `tuple()` (0051:307) | none | CHECK `chain_stamped` (0051:304) | `backfill_floor UInt64` (0053:63) |
| `tokens` (0052_pulse_evm_tokens:65-133) | `ReplacingMergeTree(ver)` (:126) | `(chain, token)` (:131) | `tuple()` (:130) | none | CHECKs chain/token/quote_token/ver (:121-124); dedup window 1000 (:132) | `image_uri`, `description` (0057:53); `curve_price_quote`, `curve_price_known` (0068:20); `socials Array(String)`, `socials_known` (0071:35) |
| `holders` (0055:63-91) | `ReplacingMergeTree(ver)` (0055:84) | `(chain, token, holder)` (0055:89) | `tuple()` (0055:88) | none | CHECKs chain/token/holder/ver (0055:79-82) | - |
| `token_holders` (0056:67-131) | `ReplacingMergeTree(ver)` (0056:127) | `(chain, token)` (0056:129) | `tuple()` (0056:128) | none | CHECKs incl. `top10_holders_bounded CHECK top10_holders <= 10` (0056:122-125) | `bundler_count`, `bundler_raw` (0069:16) |
| `candles_1s` (0058:72-91) | `AggregatingMergeTree` (0058:87) | `(chain, token, ts)` (0058:89) | `toYYYYMMDD(ts)` (0058:88) | `ts + 30 DAY DELETE` (0058:90) | `ttl_only_drop_parts = 1` (0058:91) | - |
| `candles_1m` (0060:13-32) | `AggregatingMergeTree` (0060:28) | `(chain, token, ts)` (0060:30) | `toYYYYMMDD(ts)` (0060:29) | `ts + 30 DAY DELETE` (0060:31) | `ttl_only_drop_parts = 1` (0060:32) | - |
| `trader_daily` (0062:46-67) | `AggregatingMergeTree` (0062:63) | `(chain, token, trader, day)` (0062:65) | `toYYYYMM(day)` (0062:64) | `day + 90 DAY DELETE` (0062:66) | `ttl_only_drop_parts = 1` (0062:67) | - |
| `derived_populated` (0064:54-64) | `ReplacingMergeTree(ver)` (0064:63) | `(chain, target)` (0064:64) | none | none | - | - |
| `image_mirror` (0066:53-71) | `ReplacingMergeTree(ver)` (0066:67) | `(chain, token)` (0066:69) | `tuple()` (0066:68) | none | CHECKs chain/token/key/ver (0066:62-65) | `source_uri String` (0072:30) |
| `quote_assets` (0067:34-46) | `ReplacingMergeTree(ver)` (0067:45) | `(chain, address)` (0067:46) | none | none | - | - |
| **`wallet_cohorts`** (0070:21-43) **NEW** | `ReplacingMergeTree(ver)` (0070:39) | `(chain, token, wallet)` (0070:41) | `tuple()` (0070:40) | none | CHECKs chain/token/wallet/ver (0070:34-37); columns `is_sniper/is_bundler/is_insider/is_dev`, `writer_epoch`, `is_deleted` (0070:23-33); dedup window 1000 (0070:42-43) | - |

Materialized views (all three applied only on the explicit `EVM_MV_PASS=1` pass, `k8s/testing/evm/migrate.sh:99-113`):

| MV | Source -> target | Body |
|---|---|---|
| `candles_1s_mv` (0059:27-28) | `trades` -> `candles_1s` | `GROUP BY chain, token, toStartOfInterval(block_time, 1 SECOND)`; `argMinState/argMaxState(price_quote, (block_number, log_index))`, `max/min`, `sum(vol)`, `count/countIf`; filter `is_deleted = 0 AND decimals_known = 1 AND quote_decimals_known = 1 AND token_amount_raw > 0` and `isFinite(price_quote) AND price_quote > 0` (0059 body). Folds at insert time: raw inserts (not deduped) are folded, and a later tombstone cannot un-fold. |
| `candles_1m_mv` (0061:20-21) | `candles_1s` -> `candles_1m` | cascade `FROM pulse_evm.candles_1s ... GROUP BY chain, token, bucket` (0061:36-45) |
| `trader_daily_mv` (0063:15-16) | `trades` -> `trader_daily` | `WHERE is_deleted = 0 ... GROUP BY chain, token, trader, day` (0063:33-38) |

Apply mechanics:
- Main loop applies 18 files: 0051-0058, 0060, 0062, 0064, 0066-0072 (`migrate.sh:36-51`), each via `kubectl exec clickhouse-evm-0 -- clickhouse-client --multiquery` with creds read from the pod env (`migrate.sh:24-25, 48-50`). Script header still says "0051 to 0064, and 0066" (`migrate.sh:2`), stale.
- MV pass: scale indexer to 0, create views, truncate derived stores, repopulate day-by-day from deduped trades, write 0064 marker, scale back; invalidates markers first and waits out the 60 s reader cache (`migrate.sh:53-103`).
- All pulse_evm files are in the st-indexer test's `MANUAL` list (`crates/st-indexer/src/persistence/clickhouse.rs:10507-10570`); `0051_pulse_evm_init.sql` appears a second time at `:10627` (harmless duplicate); a test forbids wiring 0051 into `ensure_schema` (`:10878-10890`). None are BOOT.

Indexer-side reads (for completeness; writes/flush policy are F1b scope): writer uses a plain insert client plus a separate `read_client` built `with_read_bounds` (`src/writer.rs:591-593, 620-622`). Reads: stored launches from `tokens` (`src/writer.rs:390-405`), holder sets (`:449-455`), insert-once seed `SELECT block_number, log_index FROM trades WHERE chain = ? AND block_number > ?` (`:705-710`, not token-scoped: a scan of every part above the watermark by `idx_block`), `quote_assets` (`:809-816`), chain-wide `wallet_cohorts` aggregate (`:893-905`), media from `tokens` (`:960-975`), `image_mirror` markers (`:1068-1076`), `max(ver)` over `tokens` and `trades` (`:1126-1128`), `watermark` (`:1143`, `:1290`).


### 5b. Read path by route

`evm-api` now has **17 routes** (old trace: 11), router at `src/http_server.rs:2838-2863`. Every handler first calls `check_chain` (single `state.chain`, 404 otherwise, `src/http_server.rs:455-465`). Global facts for every row below:

- **Server-side bounds** are client URL options on one `clickhouse::Client` (`src/read.rs:1209-1220`): `max_execution_time=10`, `max_memory_usage=3e9`, `max_bytes_before_external_group_by=1.5e9`, `max_rows_to_read=2e8`, `max_threads=4` (`src/read.rs:67-87`). The "spill point" 1.5 GB and "kill point" 3 GB are documented at `src/read.rs:69-82` (measured peak 670 MiB; the previous 500 MB spill made `/pulse` go 2.1 s -> 12.7 s and 502 for 20 h). `READ_BOUNDS = ""`; tests forbid in-SQL `SETTINGS` (`src/read.rs:97-99, 2739`), because clickhouse-rs POSTs >8 KiB with `readonly=1` (`src/read.rs:51-66`). Exception: `search_sql` and `search_by_address_sql` DO embed `SETTINGS max_execution_time = 2` (`src/read.rs:936, 956`); safe only while those queries stay under 8 KiB.
- **No HTTP-level timeout, concurrency limit or load shedding** on the axum server: no `TimeoutLayer`/`ConcurrencyLimit` in `src/http_server.rs` or `src/bin/evm_api.rs` (grep); `axum::serve` bare (`src/bin/evm_api.rs:93`). The only deadline on a CH read is the server's `max_execution_time`. Client-side HTTP timeout of clickhouse-rs: UNVERIFIED (no explicit setting found).
- **No HTTP cache headers** (grep for `Cache-Control` returns nothing), so no edge caching.
- **Caches** are in-process per replica: `Coalesced` single-flight (2 s TTL, shared outcome, failures not memoised; `src/coalesce.rs:10`, `src/http_server.rs:182-183`), and `TtlCache` (cap 2,000 entries, evicts oldest; `src/http_server.rs:289, 294-340`) paired with a per-key `KeyedGate` tokio mutex for single-flight (`src/http_server.rs:152-161`). TTLs: reserve 5 s, funding 600 s, windows 2 s, search 2 s, holders 5 s, marks 10 s, balance 30 s (cap 20,000) (`src/http_server.rs:233-258`). Population marker cached 60 s per chain (`src/read.rs:1200, 1820-1854`).
- **`DEDUPED_CTE`** = `FROM trades FINAL WHERE chain = ? AND is_deleted = 0` (`src/read.rs:153-177`). Board-wide reads splice `AND trades.block_time >= now() - INTERVAL 7 DAY` (`src/read.rs:42, 182-194`). Several single-token reads put the `token = ?` predicate OUTSIDE the CTE (`src/read.rs:330, 841, 1261, 2640`), relying on ClickHouse predicate pushdown through `FINAL` into the CTE subquery; whether it is pushed down on this server version is UNVERIFIED (no measurement in code comments). `token_windows_sql`, `pulse_token_sql`, `pulse_tokens_sql` inject the token into the CTE textually (`src/read.rs:576-577, 699, 707`).
- **Upstream (non-CH) calls in API**: `HttpRpc` (`ST_EVM_HTTP_URL`) for curve reserves `eth_call getReserves` (`src/http_rpc.rs:385`), `alchemy_getAssetTransfers` (Alchemy-proprietary, `src/http_rpc.rs:370-377`), `eth_getBalance` batches (`src/http_server.rs:1072`), bounded by `PROVIDER_MAX_IN_FLIGHT = 8` (`src/http_server.rs:126`) and `ENRICH_DEADLINE = 1.5 s` (`src/http_server.rs:274`). Quote USD rates: on-chain V3 + Coinbase fallback, 30 s refresh, 5 min max age (`src/quote_usd.rs:46-51, 79-81`); the Pyth mention at `src/read.rs:1275-1276` is stale (`src/quote_usd.rs:51` says Pyth was replaced).
- Handlers `board`/`pulse` also call `state.want(...)` (the Redis wanted set, `src/http_server.rs:519, 1165`; F2 scope).

| Route | Handler | Reader fn(s) (queries) | Tables | Bounded? | FINAL | Cache / single-flight | Limits |
|---|---|---|---|---|---|---|---|
| `GET /healthz` | `healthz` (`:2814`) | none | - | - | - | - | returns "ok"; no CH/Redis check |
| `GET /{chain}/board` | `board` (`:501-521`) | `board` -> `board_sql` (`read.rs:1223-1237, 2662-2708`) | `trades`, `tokens`, `image_mirror` | trades 7-day partition prune; **`tok_lite` = whole `tokens` dimension GROUP BY argMax (unbounded)**; `mir` whole `image_mirror` GROUP BY (unbounded) | trades yes | `Coalesced` 2 s, fetched once at cap 500 and sliced (`:511-516`) | `limit` default 50, max 500 (`:173, 507`) |
| `GET /{chain}/pulse` | `pulse` (`:1143-1170`) | `pulse` -> `pulse_sql` (`read.rs:2114-2145, 2149-2505`) | `trades`, `tokens`, `token_holders`, `holders` (x2), `image_mirror` | trades 7-day prune; `tok` whole `tokens` (unbounded, `read.rs:1152-1180`); `th` whole `token_holders` (unbounded, `:2199-2230`); `hold` = **`holders FINAL` whole table** (no TTL, no partition; `:2234-2268`); `seen` restricted to `(token, deployer) IN tok` (`:2299-2305`); `mir` whole table; per-stage `row_number()` capped at limit (`:2470-2502`) | trades + holders | `Coalesced` 2 s at cap 500 (`:1154`); USD view per request (`:1159-1160`) | default 100, max 500 (`:174, 1149`); 6 chain binds (`read.rs:2118-2129`) |
| `GET /{chain}/search?q=` | `search` (`:1640-1670`) | `search_cached` (`:1707-1733`) -> `search` (`read.rs:1608-1636`) -> `search_sql` / `search_by_address_sql` (`read.rs:917-957`) | `tokens` | prefix: whole-dimension GROUP BY argMax then `startsWith` (unbounded in rows; measured 119k rows, 55-70 ms, `read.rs:1605-1607`); address: PK lookup | no | `TtlCache` 2 s + `search_gate` per query key | limit default 20, clamp 1..50 (`:1647`); prefix <= 64 chars (`read.rs:890`); in-SQL `max_execution_time = 2` |
| `GET /{chain}/terminal/{token}/marks` | `marks` (`:2003-2050`) | `token_facts` (`read.rs:1296-1324`) then `marks_cached` (`:1906-1957`) -> `marks_groups` -> `marks_sql` (`read.rs:821-861, 1574-1602`) | `tokens`, `trades`, `wallet_cohorts` | token PK + `block_time` range; range clamped to <= 1,000 buckets and <= 32 days (`:1877-1890`); window aggregates then `LIMIT ? BY bucket, kind` + row cap `3 x kinds x 1000` (`:1766-1778`) | trades | `TtlCache` 10 s + `marks_gate` keyed by aligned window | as left |
| `GET /{chain}/tokens/{token}` | `token` (`:523-535`) -> `token_core` (`:537-546`) | `token` (`read.rs:2594-2660`) | `trades`, `tokens`, `image_mirror` | trades: **unwindowed** CTE, `d.token = ?` outside the CTE (pushdown-dependent); **`tok_lite` and `mir` are chain-wide, not token-filtered** (unbounded on every call) | trades | none | 404 when no trades |
| `GET /{chain}/tokens/{token}/trades` | `trades` (`:548-560`) | `trades` (`read.rs:1240-1272`) | `trades` | token PK (pushdown-dependent), whole token life, `LIMIT` | yes | none | default 100, max 1000 (`:556`) |
| `GET /{chain}/terminal/{token}/candles` | `candles` (`:1220-1260`) | `candles` (`read.rs:1963-2012`), `quote_token_of` (`read.rs:1934-1954`) | `derived_populated`; `candles_1m` or `candles_1s`; fallback `trades`; `tokens` | ladder: token PK + ts range; fallback: token PK + `block_time` range with `GROUP BY <5-col key> argMax` (hash, not FINAL; `candles.rs:259-315`); params clamped to 2,000 bars and 32-day span (`candles.rs:22, 29, 319-334`) | no (argMax) | populated marker 60 s; ladder only if marker set and `from` within 28-day floor (`candles.rs:37`); empty ladder falls through to trades (`read.rs:1996-2003`); `ST_EVM_CANDLE_1M_READ=0` opts out of 1m rung (`candles.rs:196-214`) | 2,000 bars. Comment claims `max_result_rows` is enforced server-side (`candles.rs:20-21`) but no `max_result_rows` option exists in the crate (grep): **claim false** |
| `GET /{chain}/terminal/{token}/holders` | `holders` (`:1367-1376`) -> `holders_core` (`:1380-1535`) | `holders_cached` (`:1673-1705`) -> `holders` (`read.rs:1368-1568`, 1 query + optional summary-only query); `token_facts`; `pulse_token` (`read.rs:2022-2046`) | `token_holders`, `holders`, `wallet_cohorts`, `trades` (GROUP BY 5-col key argMax per token), `tokens`, `image_mirror` | all token-PK bounded; trades part whole token life; `pulse_token` = full `pulse_sql` shape for one token, whole life | `pulse_token`: trades + holders FINAL | `TtlCache` 5 s + `holders_gate` for the holders read only; `token_facts`/`pulse_token` uncached; RPC balances 30 s cache, 1.5 s deadline (`:1000-1030`) | default 50, max 100 (`:1375`); `BALANCES_MAX = 200` (`:260`) |
| `GET /{chain}/terminal/{token}/dev-tokens` | `dev_tokens` (`:1538-1600`) | `dev_tokens` (`read.rs:1645-1725`: 3 queries), `pulse_tokens` (`read.rs:2093-2112`) | `tokens` (x3), then `pulse_tokens_sql` over `trades`, `tokens`, `token_holders`, `holders`, `image_mirror` | deployer lookup PK; **list and count each scan the whole `tokens` dimension** GROUP BY argMax then filter `dep = ?` (`read.rs:1668-1719`, "a few hundred thousand rows and bounded"); pulse_tokens `token IN ?` <= 100 tokens, whole life | pulse_tokens: trades + holders | none | default 30, max 100 (`:1547`); `DEV_TOKENS_BATCH_MAX = 100` (`read.rs:120`) |
| `GET /{chain}/terminal/{token}/status` | `status` (`:2195-2205`) -> `status_core` (`:2207-2295`) | `status` (`read.rs:1733-1790`: 2 queries) | `tokens`, `watermark` | PK / single chain row | no | none | - |
| `GET /{chain}/terminal/{token}/top-traders` | `top_traders` (`:2345-2358`) -> `top_traders_core` (`:2360-2575`) | `top_traders` (`read.rs:1856-1928`: age query, `populated`, rollup and/or trades agg), `quote_token_of`, **`dev_tokens(..,1)`** (3 queries incl. 2 whole-dimension scans, used only to get the deployer, `:2381-2387`), `pulse_token` | `tokens`, `derived_populated`, `trader_daily` or `trades` (GROUP BY 5-col argMax per token), `wallet_cohorts`, + pulse_token tables | token-PK bounded; rollup only if token age within 90-day retention and marker set (`read.rs:1878-1915`) | pulse_token only | populated 60 s; RPC funder 600 s cache + balances 30 s, both under 1.5 s deadline (`:2471-2481`); no response cache | default 50, max 200 (`:2353`); `TRADER_FUNDING_MAX = 10` (`:264`) |
| `GET /{chain}/terminal/{token}/trades` | `terminal_trades` (`:2629-2657`) -> `terminal_trades_core` (`:2659-2760`) | `token_facts`, `terminal_trades` (`read.rs:1331-1358` via `terminal_trades_sql` `read.rs:297-334`) | `tokens`, `trades`, `wallet_cohorts` | token predicate outside CTE (pushdown-dependent); keyset cursor `(block_number, log_index) < (?, ?)`; optional `trader = ?` | trades | none | default 50, max 200, max 1000 when filtered by wallet (`src/tape.rs:40-53`); fetches limit+1 |
| `GET /{chain}/terminal/{token}/overview` | `overview` (`:781-791`) -> `overview_core` (`:793-860`) | `pulse_token` + `token_windows_cached` (`:864-888`) -> `token_windows` (`read.rs:2052-2066`, `token_windows_sql` `:557-598`) | pulse_token tables; `trades` | `pulse_token` whole token life; windows: token + 8-day partition prune (`read.rs:536, 576-577`) | yes | windows `TtlCache` 2 s + `windows_gate`; curve reserve RPC 5 s + `reserve_gate` (`:890-930`); pulse_token uncached | - |
| `GET /{chain}/terminal/{token}/open` | `open` (`:2783-2811`) | `tokio::join!` of `token_core`, `overview_core`, `status_core`, `terminal_trades_core`, `holders_core`, `top_traders_core` | union of the above | as components | as components | as components; partial failures reported in `errors` instead of failing the whole response (`src/http_server.rs:2765-2781, 2800-2809`) | Cold, one `/open` issues roughly 17-20 CH queries including **3 separate `pulse_token` reads** (overview, holders, top-traders), 3 chain-wide `tokens` scans (token's `tok_lite`, dev_tokens list + count) and 1 chain-wide `image_mirror` scan; count derived by reading the call graph above, not measured |
| `GET /{chain}/terminal/{token}/funding` | `funding` (`:1109-1140`) | `token_deployer` (`read.rs:2068-2087`), then RPC `alchemy_getAssetTransfers` | `tokens` | PK | no | funding 600 s + `funding_gate` (`:934-970`) | `FUNDING_TRANSFERS = 5` (`:292`); 503 without RPC (`:1115-1119`) |

Background reads in evm-api: `quote_assets` every 60 s (`src/bin/evm_api.rs:50-74`, `read.rs:1277-1290`), unbounded GROUP BY over a tiny table.

Credentials: evm-api and evm-indexer use the **same** ClickHouse user from secret `evm-clickhouse` key `CH_USER` (`k8s/testing/evm/evm-lane.yaml:287-289, 361-363`); there is no read-only user, so the read API is DDL/DML-capable at the server level (it only gets `readonly=1` implicitly on the >8 KiB POST path).


### 5c. Why a dedicated ClickHouse

Stated reasons, from the artifacts:

1. **Hot-pod isolation (deployment reason).** `k8s/testing/evm/evm-lane.yaml:11-15`: "Why a second ClickHouse instead of a second database on the tenant's existing one: the Solana ClickHouse is the single hottest pod in the tenant (full-firehose decode + write on the data node), and migration 0051 is written for a DEDICATED node on purpose. Mirroring that here means the lane can be sized, restarted and wiped without touching the Solana charts." Placed on its own `<ns>-evm` D4ps_v6 pool (`evm-lane.yaml:4-7`), server cap 6 GB (`evm-lane.yaml:45`), PVC 64Gi managed-csi (`evm-lane.yaml:179-187`).
2. **Founder checkpoint F5, the "EVM hardware gate" (design reason).** `0051_pulse_evm_init.sql:7, 14-19`: pulse_evm lands only after either a dedicated ClickHouse node or the 2-replica Altinity cluster; the DDL is written for the dedicated-node fork (non-replicated engines, `non_replicated_deduplication_window`). `docs/architecture/pulse-evm-schema.md:373-386`: "The current single 4CPU/24GiB pod is the constraint that already shapes every other decision... a dark canary on a saturated pod proves nothing about a second chain's write load." Same rationale in the st-indexer MANUAL registry (`crates/st-indexer/src/persistence/clickhouse.rs:10618-10627, 10874-10877`).
3. **Separate database vs shared tables (not a separate server by itself).** `0051:28-46`: per-table `parts_to_throw_insert` means a jammed EVM partition would throw Solana money-path inserts; `DROP PARTITION` repair would be cross-chain destructive; numeraire in per-DB MV bodies; "a separate database moves cleanly to its own node".
4. **Measured memory contention on the lane's own server** reinforces isolation in practice: `system.metric_log` merges failing Code 241 8,646 times in 3 h and killing pulse_evm inserts (`k8s/testing/evm/README.md:19`, `evm-lane.yaml:53-60`); 246 indexer commits failed `MEMORY_LIMIT_EXCEEDED` at a 5.59 GiB cap (`docs/architecture/st-indexerd-evm.md:3128`). The indexer and evm-api share this one 6 GB server, so reads and writes already contend with each other.

**Forced by code or just deployment? Deployment/design, not code.**
- The server is a URL: `ST_EVM_CH_URL` (`src/bin/evm_api.rs:19`, `src/bin/evm_indexer.rs:291`), defaulting to `http://localhost:8123`; manifests set `http://clickhouse-evm:8123` (`evm-lane.yaml:286, 360`). Nothing in the crate checks server identity, so both binaries could point at the tenant's Solana ClickHouse.
- What IS hard-coded: the database name `"pulse_evm"` literal (`src/bin/evm_api.rs:37`, `src/bin/evm_indexer.rs:297, 476`), and unqualified table names in every query. Non-replicated engine names in the DDL (`0051:14-19`) would need a rewrite for a replicated cluster, not for a co-located single server.
- `migrate.sh` targets pod `clickhouse-evm-0` by name (`migrate.sh:24, 48, 104-105`), and the deploy workflow gates the whole lane on an EVM node existing (F4 scope), so the separation is enforced by tooling and manifests, not by the binaries.


## 6. Checkpointing, watermarks, restart/resume, heal, catch-up, backfill

### Cursors
- Durable state is a single ClickHouse row per chain in `pulse_evm.watermark`: `last_block` (forward), `heal_from/heal_to`, `backfill_floor` (backward), `updated_at` (`writer.rs:458-477,1139-1150`). Nothing is checkpointed in Redis or on disk.
- It is read with `ORDER BY updated_at DESC LIMIT 1` and no `FINAL` (`writer.rs:1143-1144`). Every write is a read-modify-write, because an insert replaces the whole row (`writer.rs:1184-1200,1209,1268-1272`).
- **The watermark advances only in `commit_scan`** (`indexer.rs:3492`). It needs a `FlushToken` that only `flush_*` can mint (`writer.rs:516-526`), and it may not exceed `scanned_to.or(highest_block)` (`writer.rs:557-559,1234-1242`).
- Five gates must pass before it moves:
  1. media read-back done (`indexer.rs:3377-3386`)
  2. token dimension insert OK (`:3434`, `?`)
  3. trades flush OK (`:3460`, `?`)
  4. holder snapshot durable, **new** (`:3420-3433,3468-3477`)
  5. no unresolved block timestamp at or below it (`watermark_for` `:422-430`, `:3479-3481`)
- `commit_live` and `commit_live_fast` never touch it (`indexer.rs:3529-3551,3167-3173`).

### Walk policy
- Forward span: `next_scan_span(watermark, head, safe_depth=8, max_span=500, cold_floor)` → `(wm+1 .. min(head-8, from+499))` (`indexer.rs:379-400`, `config.rs:200,202`).
- The forward branch `continue`s immediately while behind, so a backlog drains at request speed (`bin/evm_indexer.rs:1018-1021`). It sleeps `poll` (2 s) only on errors or holds (`:936-997`).
- Cold start with no stored watermark begins at `head - ST_EVM_COLD_LOOKBACK` (default 20,000) (`bin/evm_indexer.rs:83,359-360`).

### Restart sequence (`bin/evm_indexer.rs`)
1. `read_cursors`. Failure → **exit 3**, with a message naming migration 0053 (`:312-329`).
2. `read_max_ver` over `tokens ∪ trades`. Failure → **exit 3** (`:337-346`, `writer.rs:1121-1135`). Then epoch = `next_writer_epoch(minutes since 2026-01-01, highest)` (`:347`, `ver.rs:90-100`).
3. `Indexer::new`, then `head()` (`:353-354`).
4. `seed_inserted_from_storage(watermark or cold_floor)` reads `SELECT block_number, log_index FROM trades WHERE chain=? AND block_number > ?` through the bounded read client. Failure → **exit 4** (`:382-391`, `writer.rs:699-719`).
5. Publisher install with `publish_floor = max(seed_above, head - cold_lookback)` (`:406-422,1219-1221`). Wanted reader setup (`:430-446`).
6. Image mirror plus recorder task (`:459-515`).
7. Non-fatal read-backs, each retried in the loop until it succeeds:
   - `load_quote_assets` (`:548-551`)
   - `load_stored_media`, which gates dimension writes and the watermark (`:552-559`, retry `:773-781`)
   - `load_coverage` (`:563-571`)
   - `load_image_mirror` (`:576-583`, retry every 60 s `:815-824`)
   - `seed_launches_from_storage(5,000)` with 5 s→300 s backoff (`:587-591,804-810,1182-1207`)
   - `load_written_cohorts`, retried every 30 ticks (`:787-794`)
8. **Holder-ledger coverage is not seeded, on purpose** (`:517-540`). After a restart every cohort figure stays refused (`cohort_reason=1`) until the catch-up replays it.

What does not survive a restart:
- RAM state: pending trades, curve registry beyond the seed, snipers, bundlers, `block_buys`, insiders, `dev_seen`, live overlay, vitals, `dimension_written`, `published_cards`, `last_cohort`, `last_status`, `curve_misses`.
- `snipers`, `bundlers` and `insiders` are rebuilt only through the catch-up (`catch_up.rs:29-40,350-400,430-471`). **`block_buys` awaiting judgement is lost.** It is only drained into `bundlers` at `commit_scan`. Because the watermark is held until the holder snapshot lands, any block above the durable watermark is re-walked after a restart, so its buys are re-booked (`indexer.rs:3394-3419`).

### Heal ranges: still dead in the daemon
- The only daemon call is `commit_watermark(..., None)` (`indexer.rs:3492`). Right after it, RAM coverage is set to `heal = None` (`:3500`).
- The only non-test caller passing a heal range is `evm-probe` (`bin/evm_probe.rs:847-854`).
- `heal_range_for` survives as a pure function in `writer.rs:500-514`.
- The heal columns are still read by `/status` (`read.rs:1765-1788`) and by the pushed `status` verdict (`indexer.rs:561-584,990-997`).
- Consequence: a legacy heal range left by an old probe run is overwritten with 0/0 on the first daemon watermark commit.

### Backfill (historical path)
- Runs only on an idle tick (forward walk caught up), after the live commit and one holder catch-up step (`bin/evm_indexer.rs:1024-1117`).
- Span: `next_backfill_span(cursor, target, span)` walks downward. Target is `ST_EVM_START_BLOCK` or `head - 1,000,000` (`indexer.rs:406-413`, `bin:90,364-368`). Span is `ST_EVM_BACKFILL_SPAN` (0 means 500) (`bin:286,1053-1064`).
- Per span: `scan` → resolvers → `commit_live` (trades plus dimension, no watermark) → optional `write_holders` if dirty → `commit_backfill_floor(from)` (`bin:1065-1112`).
- **No transfer walk on backfill.** A running sum cannot fold older history (`bin:1075-1081`, `holder_ledger.rs:411-413`).
- Backfill rows are below `publish_floor`, so they are never pushed (`indexer.rs:3048`).
- **Hole:** `commit_backfill_floor` failure is only logged while RAM `backfill_cursor` has advanced (`bin:1087,1097-1099`). If the pod restarts before a later floor lands, the same spans are re-walked. Their keys are **not** in the insert-once set, which is seeded only above the watermark and forgets below it (`writer.rs:685-690,699-719`). They are re-inserted with a new `ver`: harmless to RMT reads, but **double-folded by the candle and trader_daily MVs**. The same applies to any crash between a backfill `flush` and its floor commit.

### Holder catch-up (historical path for balances)
- `catch_up_step` (`indexer/catch_up.rs:187-225`) handles tracked tokens whose own coverage does not reach their launch (`needs_catch_up` `:163-184`; the token needs a known curve and deployer).
- A batch is at most `holder_addr_chunk` (100) tokens, cut at 200,000 blocks from the newest launch (`:74-89`).
- It replays forward from the batch's oldest launch into a **shadow `HolderLedger`**:
  - sniper launch-window ranges first, then `Transfer` spans
  - at most `CATCHUP_SPANS_PER_STEP = 8` requests per step (`:65,269-344,350-400`)
- At the frontier it reads stored holder sets, then `adopt_batch` moves balances, range, snipers, insiders, `dev_seen` and stored holders into the live ledger and sets `holders_dirty` (`:204-218,430-471`, `holder_ledger.rs:538-566`).
- **New scheduling:** a step runs every 4 forward walks inside the walk branch (`bin/evm_indexer.rs:174-177,1000-1017`), plus once per idle tick (`:1048-1050`). The old version ran it only on idle ticks, which never occur at ~10 blocks/s (measured "three catch-up steps in five hours", `:1000-1009`).
- Transfer-walk backlog: `fold_start` re-reads up to 20 × 500 blocks missed by a failed transfer walk. Past that the hole is accepted and ranges restart (`indexer.rs:349-362,1373-1376`, `holder_ledger.rs:493-506`).

### Real-time vs historical summary

| Path | Source | Writes | Watermark | Push |
|---|---|---|---|---|
| Socket fast path | WSS logs/heads/Transfer | trades (`commit_live_fast`) | never | trade/bar/cohort (live overlay) |
| Forward walk | `eth_getLogs` head-8 | trades, tokens, holders*, token_holders*, wallet_cohorts*, watermark | **yes** | trade (if first seen), cohort, metadata_update |
| Idle live commit | pending | trades, tokens | never | as above |
| Backfill | `eth_getLogs` downward | trades, tokens, (holders if dirty), watermark.backfill_floor | backward cursor only | none (below floor) |
| Holder catch-up | `eth_getLogs` Transfer + CurveBuy by address | via next snapshot | no (but holds watermark if snapshot fails) | cohort after snapshot |

---


## 7. Reorg handling

**Verdict: avoidance by lag, plus partial retraction of RAM overlays only. There is no detection and no repair for durable trade rows.**

- **Finality level.** Every range read is numeric `from..to` with `to = head - safe_depth` (8 blocks, ≈0.8 s at ~10 bl/s) (`indexer.rs:379-400`). `eth_call` uses `"latest"` (`http_rpc.rs:346`). Nothing requests `safe` or `finalized`. An 8-block lag on an L2 is a sequencer-reorg guard, not L1 finality.
- **Block hash / parent hash.** `JsonLog.block_hash` is parsed "so reorg detection can compare hashes" (`rpc.rs:80-82`) but **is not carried into `RawLog`** (`rpc.rs:92-118`, `abi.rs:117-127` has no hash field) and is compared nowhere. `parentHash` is used only to recognise a `newHeads` frame (`transport.rs:300`). No stored block-hash table exists.
- **`removed: true` logs:**
  - Pons trades and launches: `observe` returns early (`indexer.rs:1129-1133`). **It does not remove an already-pending entry, retract a staged or flushed row, or retract a pushed frame.**
  - Transfers via the walk and catch-up are skipped (`indexer.rs:1392-1394`, `catch_up.rs:317,376`). `eth_getLogs` never sets the flag.
  - Live Transfers (new): a `removed` frame deletes the matching `(block, log_index, tx_hash)` overlay entry, re-derives the live-owned insider/dev marks (`settle_live_marks`) and sets `holders_dirty` and `live_dirty` (`indexer.rs:1455-1482,1544-1594`). This is the one place a reorg is actually retracted, and only in RAM overlays and pushed or stored cohort figures.
  - Overlay entries the walk did not find in canonical logs are treated as removed ("what the walk did not find never happened", `drop_overlay_below` `indexer.rs:1618-1673`).
  - A contradicted overlay (spend without funding) is discarded whole (`indexer.rs:1711-1721`).
- **Tombstones.** `row::build_tombstone` (`row.rs:185-198`) **still has zero non-test callers** (grep: only `row.rs:442,469,486`, all tests). Trades are never tombstoned. Tombstones *are* produced for:
  - `holders`: rows leaving the top-N and retired tokens (`indexer.rs:1996-2022,2207-2227`)
  - `wallet_cohorts`: retirement and owed tombstones (`:2023-2043,2070-2098`)
  - `token_holders`: retired summaries are kept with `ledger_complete=0`, not tombstoned (`:2044-2067`)

  None of these tombstones are reorg-driven.
- **Timestamps.** When a socket session ends, `forget_unsettled_block_times(head)` drops cached header times above `head - safe_depth` (`bin/evm_indexer.rs:752-767`, `indexer.rs:1213-1216`, `block_time.rs:109-120`). Within a live session, a re-sent header for the same number overwrites the cache (`block_time.rs:122-124`). A trade row already built with the orphan timestamp is not corrected.
- **Push frames.** There is no retraction frame kind. `PulseFrame` has `terminal_trade`, `new`, `metadata_update`, `cohort_update`, `stats`, `status`, `bar` and `resync` (`publisher.rs:343-367`). `resync` covers only lost frames between indexer and Redis (`publisher.rs:631-740`), not reorgs. A cohort figure is superseded by a later `cohort_update`.

### Concrete orphan scenarios (derived from code)
1. **Socket trade in a block later orphaned.** The log reaches `pending` and passes `stage`. `commit_live_fast` flushes it to `trades`, the candle and trader MVs fold it, and a `terminal_trade` frame is pushed. The removed frame is ignored; the walk at head-8 simply does not see it. **The row, the candles and the frame stay forever.**
2. **Reorg replaces a different log at the same `(block_number, log_index)`.** `pending.entry(..).or_insert` keeps the first-seen, orphaned version (`indexer.rs:1173-1179`). `stage` refuses the canonical one because `(block, log_index)` is already pending or inserted (`writer.rs:644-659`). The dedup key omits `tx_hash` and token, so **the canonical trade is never written** even though the table's ORDER BY includes `tx_hash`.
3. **Reorg deeper than 8 blocks after the walk passed.** Undetected. The watermark never regresses.
4. **Launch observed on socket then orphaned.** `registry.on_launch`, the maps and the `new` push all stay (`indexer.rs:1135-1160`). The dimension row is written once datable.

### What "walk-as-truth" means now
The forward `eth_getLogs` walk at `head - 8` is the only thing allowed to claim coverage (advance `watermark.last_block`). Socket data is a latency head start written to the same tables. `(block, log_index)` identity collapses the overlap (`indexer.rs:29-62`, `bin/evm_indexer.rs:34-37`).

Additions since the old trace:
- The walk also owns durable cohort membership. The watermark is held until the holder snapshot lands (`indexer.rs:3394-3419,3463-3477`).
- The walk "owns" the marks of the live Transfer entries it folds (`hand_mark_to_walk` `:1678-1694`).
- Anything the walk does not find is taken back from the live overlay (`:1626-1673`).

It is truth about **presence**, not about **absence**. A socket row that the walk contradicts is not deleted from `trades`.

---


## 8. Duplicate handling and idempotency

Layers, in order:

1. **`Pending` map keyed `(block_number, log_index)`.** `or_insert` means socket plus walk, and re-scans, give one entry. The retry count is not reset (`indexer.rs:500-516,1170-1179`).
2. **Insert-once set.** `EvmWriter.inserted: BTreeSet<(u64, u32)>` (`writer.rs:582`).
   - `stage` refuses keys already inserted or already in `pending` and counts `deduped_at_stage` (`:644-666`).
   - Keys are recorded only after the INSERT lands (`:756-762`).
   - Pruned below the durable watermark (`:685-690`, called at `indexer.rs:3496`).
   - Seeded above the watermark at boot; seed failure is exit 4 (`writer.rs:699-719`, `bin:382-391`).
   - **The publish decision rides the same verdict** (`indexer.rs:3037-3048`), so a trade frame is not pushed twice within a process.
   - Gaps: not seeded for backfill ranges (see §6), and the key lacks `tx_hash` (see §7 scenario 2).
3. **Engine.** `ReplacingMergeTree(ver)` on `trades`, whose sort key `(chain, token, block_number, tx_hash, log_index)` is the trade identity (`0051:272-278`). Every read either uses `FINAL` or `argMax(..., ver)`. Plus `non_replicated_deduplication_window = 1000` (identical-block dedup on retry).
   - UNVERIFIED: whether an ambiguous insert failure (server committed, client saw an error) followed by a retry with **more** rows appended to the retained buffer would bypass the block-hash dedup window and double-fold the MVs. By construction it would: the retained buffer grows between retries via `stage`, so the retried block's bytes differ.
4. **`ver` packing.** `ver = (writer_epoch << 40) | seq` (`ver.rs:14-21,53-66`). The epoch is `max(clock_minutes, highest_stored_epoch + 1)` (`ver.rs:90-100`, `bin/evm_indexer.rs:331-351`), read from `max(ver)` over `tokens ∪ trades` only (`writer.rs:1121-1135`).
   - Four process-lived sequencers share the epoch: `seq` (trades, `indexer.rs:618,830`), `token_seq` (tokens and quote_assets, `:628,831,950`), `holder_seq` (holders, token_holders, wallet_cohorts, `:665,845`).
   - `image_mirror` uses landed-ms as `ver` (`image_mirror.rs:795-801`).
   - The epoch bound ignores `holders`, `token_holders`, `wallet_cohorts` and `quote_assets`. It is safe only because every sequencer shares the epoch that is floored above the trades/tokens max and the wall clock.
   - A `writer_epoch` column is stored beside `ver` on trades, tokens, holders, token_holders and wallet_cohorts (`writer.rs` wire structs, e.g. `indexer.rs:2020,2041,2158`).
   - `ST_EVM_WRITER_EPOCH` is still read only by `evm-probe` (`bin/evm_probe.rs:485`, per the old trace; the daemon never reads it, as grep of `bin/evm_indexer.rs` confirms).
5. **Dimension idempotency.** A content digest suppresses unchanged token rows (`indexer.rs:3295-3309`). `on_launch` and `on_stored_launch` are idempotent and never clobber learned facts (`registry.rs:141-203`). `seed_launches` uses `or_insert` everywhere (`indexer.rs:2510-2600`).
6. **Holder fold idempotency.** `HolderLedger::fold` applies each token's transfers only above its covered high, so a re-walk applies nothing (`holder_ledger.rs:395-470`). `scan_transfers` starts at the frontier, so a repeated range costs no request (`indexer.rs:1367-1376`). Live overlay entries are keyed by `(block, log_index, tx_hash)` (`indexer.rs:1452-1454,1490-1496`). `block_buys` is keyed by tx hash, so a re-observed log is a no-op (`indexer.rs:713-721,3007-3010`).
7. **Cohort membership.** Only changed flags are written, against `written_cohorts` read back at boot (`indexer.rs:2139-2163,1781-1810`).
8. **Push dedup.** `last_cohort` (`indexer.rs:2340-2356`), `last_status` (`:1076-1109`), `published_cards` (`:3314-3351`). The Redis consumer side (seq/epoch per frame, `publisher.rs:330-337`) is in another fork's scope.
   - Across a restart, the boot seed marks every stored row above the watermark as inserted. `stage` then returns `false`, so no frame is re-pushed for a row that was already durable.
   - A trade that was pushed but never flushed before the crash **is** pushed again when the walk re-reads it (it is above `publish_floor`). The client has to dedup that by `(block, log_index)`.
   - `new` and `metadata_update` are not re-sent for pre-boot tokens (`published_cards` is empty and `publish_launch` only fires on an observed launch above the floor).

No `insert_deduplication_token` and no idempotent writer lease exist anywhere.

---


## 9. Retries, deadlines, backoff, failure behaviour, queues and backpressure

### 9.1 Retry and backoff policies

| Policy | Shape | Site |
|---|---|---|
| `TRANSPORT_RETRY` (every `HttpRpc` call and the balance batch) | 4 attempts, 150 ms base doubling, ≤100 ms jitter from `rand`. Total wait is about 1.05 s plus jitter before giving up | `src/retry.rs:39-43, 48-59`; `src/http_rpc.rs:62-71, 132-135` |
| What counts as transient | HTTP error, undecodable body, or JSON-RPC `RateLimited` (code 429 or "rate limit" text). Every other RPC error is an answer: `RangeTooLarge` goes to bisection, unknown errors are `Fatal` | `src/http_rpc.rs:35-40`; `src/rpc.rs:204-227` |
| Range bisection | `split_range` halves the range. A single block the provider refuses escalates as `Fatal` | `src/http_rpc.rs:245-260, 314-331`; `src/rpc.rs:235-241` |
| `looks_truncated` | **Dead code**: no non-test caller (grep finds only `src/rpc.rs:250` and its tests) | `src/rpc.rs:250-255` |
| WS reconnect | `1,2,4,8,16,32 s` cap, no jitter. Reset to attempt 0 after a session returns `Ok` (every clean hourly rollover) | `src/transport.rs:96-99`; `src/bin/evm_indexer.rs:649-670` |
| Main-loop failure backoff | Sleep `poll` (2 s) after a failed head read, failed walk, failed commit, or a commit held for media or holders | `src/bin/evm_indexer.rs:873-879, 936-964, 982-998` |
| Start-up read retry gate (launch seed) | 5 s doubling to 300 s | `src/bin/evm_indexer.rs:1180-1207, 804-810` |
| Cohort read-back retry | every 30 loop iterations | `src/bin/evm_indexer.rs:115, 787` |
| Image-mirror read-back retry | every 60 s | `src/image_mirror.rs:134`; `src/bin/evm_indexer.rs:815` |
| Publisher Redis reconnect | 0.5 s doubling to 30 s | `src/publisher.rs:66-67, 699-709` |
| Wanted writer (evm-api) Redis reconnect | fixed 5 s, and the batch is dropped | `src/wanted.rs:243-252` |
| Supervised background loops (rate refresh, evm-api quote-asset reload) | restart after panic or return, 1 s doubling to 60 s, reset after a 60 s healthy run | `src/supervise.rs:20-24, 45-73`; `src/quote_usd.rs:356-366`; `src/bin/evm_api.rs:37-61` |
| Coinbase | 4 attempts, 200 ms base, 5 s per request | `src/quote_usd.rs:446-450, 498-502` |
| Image mirror | 6 attempts, 30 s base, 10 s fetch timeout, 60 s ack timeout | `src/image_mirror.rs:112-129` |

### 9.2 Deadlines: what is bounded, and what is **not**

Bounded:
- On-chain rate refresh: 12 s (`src/quote_usd.rs:395`).
- Curve lookup against CH for held trades: 3 s (`src/indexer.rs:246, 2852-2856`).
- Enrichment on evm-api holder/trader pages: one 1.5 s deadline per page (`src/http_server.rs:274, 1015, 2475`).
- CH reads: server-side `max_execution_time=10`, passed as client options (`src/read.rs:67-68, 88-94`). The writer's own reads go through the same options on a second client (`src/writer.rs:587-593, 620-622`).
- Image fetch and ack (`src/image_mirror.rs:124-129, 740`).
- The socket's overall session budget (`src/transport.rs:438-483`).

**Unbounded, verified against library defaults:**
1. **HTTP JSON-RPC has no request timeout.** `HttpRpc::new` uses `reqwest::Client::new()` (`src/http_rpc.rs:49-53`). reqwest 0.12.28 defaults `timeout`, `connect_timeout` and `read_timeout` to `None` (`reqwest-0.12.28/src/async_impl/client.rs:299-314`). A provider that accepts the TCP connection and never answers blocks the awaiting call indefinitely. The 4-attempt retry never fires because the first attempt never returns.
2. **ClickHouse inserts have no timeout.** `client.insert(...)` is used with no `with_timeouts` (`src/writer.rs:749-753, 781-785, 832-836, 855-859, 871-877, 1048-1052, 1196-1197`). clickhouse 0.13.3 defaults `send_timeout` and `end_timeout` to `None` (`clickhouse-0.13.3/src/insert.rs:142-143, 152, 158`). The insert client also carries no `max_execution_time` on purpose (`src/writer.rs:587-593`).
3. **Redis has no timeout.** Every connection is `redis::aio::ConnectionManager::new(client)` (`src/publisher.rs:746-749`, `src/wanted.rs:228-231`). redis 0.27.6 defaults `response_timeout` and `connection_timeout` to `None` (`redis-0.27.6/src/aio/connection_manager.rs:72-74, 162-165, 246-250`).
4. **The WS socket has no idle or heartbeat timeout.** The read waits `timeout(remaining, ws.next())`, where `remaining` is whatever is left of the 3,600 s budget (`src/transport.rs:441-483`). The client never sends a ping. A half-open TCP session goes undetected for up to an hour. That costs latency only, because the walk still covers the blocks.

**Why this matters: the indexer is ONE task.** Walk, decode, commit, holder snapshot, catch-up, wanted-set read (`src/bin/evm_indexer.rs:689`), status/vitals/cohort publishing (`:851-870`) and the socket drain all run sequentially on `main`'s loop. The socket task and the mirror worker are the only exceptions. One hung `await` from items 1-3 therefore **freezes ingestion entirely**, with no error line. **evm-indexer has no liveness probe** (the container spec at `k8s/testing/evm/evm-lane.yaml:273-334` defines none, and the process has no HTTP server), so Kubernetes will not restart it. This is inferred from code, not observed.

The same applies in evm-api:
- `/terminal/{token}/overview` calls `curve_reserve` with no deadline (`src/http_server.rs:835, 890-931`).
- `/funding` calls `funding_transfers_cached` with no deadline (`src/http_server.rs:1131, 934-971`).

Each holds one of the 8 `provider_permits` while waiting. Eight hung provider calls starve every other RPC-backed read, including the deadline-bounded enrichment, which then returns null fields.

### 9.3 Behaviour when a dependency is down or slow

| Dependency | Down (fails fast) | Slow or black-holed | Sites |
|---|---|---|---|
| **RPC (HTTP)** | Head failure: log, sleep 2 s, retry. Walk failure: log, sleep, same span again; the watermark does not move. Transfer-walk failure: logged, trades move on, ledger backlog up to 20 spans, then the hole is accepted and affected tokens need a replay from launch. Metadata/media/price reads leave items pending (never stored as "none"). A header that won't resolve holds the watermark below that block. Catch-up failure: batch kept, retried later | Main loop stalls (no timeout, 9.2 #1). No liveness probe | `src/bin/evm_indexer.rs:873-879, 917-919, 995-998`; `src/indexer.rs:350-362, 1374-1387`; `src/block_time.rs:155-170`; `src/bin/evm_indexer.rs:229-234` |
| **RPC (WSS)** | Session error: reconnect with backoff; `SOCKET_RECONNECTED` makes the loop drop cached header times within 8 blocks of head. Logs subscription refused, or never acked: session is an error. A malformed frame ends the session through `classify_frame(..)?` | Undetected up to 3,600 s; latency only | `src/bin/evm_indexer.rs:649-670, 752-767`; `src/transport.rs:508, 544-550, 576-580` |
| **Redis (publish)** | Frames counted as dropped. The bridge sleeps its backoff **while holding the next batch**, so the 4,096 queue fills and `try_send` drops more. After Redis ACKs, a single `resync{skipped}` is sent. The ingest path never waits | A slow `PUBLISH` pipeline blocks only the bridge task; the queue fills and frames drop (bounded) | `src/publisher.rs:608-618, 672-744` |
| **Redis (wanted read, indexer)** | Read error logged. The snapshot is cleared after TTL (1,800 s) without a good read, falling back to "newest launches only". No hard dependency | **Awaited inline on the main loop with no timeout** (9.2 #3). A black-holed Redis stalls ingestion | `src/bin/evm_indexer.rs:687-717`; `src/wanted.rs:306-326` |
| **Redis (wanted write, evm-api)** | Batch dropped; token not marked sent, so the next poll re-wants it. `want()` never blocks the request | Writer task blocks; queue of 4,096 fills; wants dropped | `src/wanted.rs:160-173, 233-274` |
| **ClickHouse (indexer)** | Commit error: sleep 2 s, same span; writer `pending` is kept and re-sent. Media read-back failure: all staging and dimension writes held (`held_for_media`). Holder snapshot failure: watermark held (`held_for_holders`). Boot: cursors or max-ver unreadable → exit 3; insert-once seed fails → exit 4. Launch seed, cohort read-back and mirror read-back are retried with gates | Stalls the main loop on inserts (9.2 #2). Reads are killed at 10 s server-side | `src/bin/evm_indexer.rs:312-346, 383-391, 931-993`; `src/indexer.rs:3363-3440`; `src/writer.rs:741-770` |
| **ClickHouse (mirror recorder)** | Markers kept, retried every 30 s; past 10,000 pending the oldest are dropped. While it sleeps it doesn't drain its 256-slot channel, so mirror jobs **block** on `records.send().await` while holding their semaphore permits, and the mirror pauses | same | `src/image_mirror.rs:647, 787-791, 825-870` |
| **st-ws** | Not a dependency of either binary. `PUBLISH` to a channel with no subscriber succeeds and **is not counted as a drop**. A frame lost while st-ws is down or reconnecting is never resynced by the indexer; recovery depends on the client polling or rehydrating (other forks cover st-ws). Redis's pub/sub output-buffer limits on a slow st-ws subscriber also lose frames silently from the indexer's point of view | | `src/publisher.rs:718-732` |
| **Coinbase** | ETH rate ages out after `MAX_AGE` 300 s, then USD fields become `None` | 5 s × 4 | `src/quote_usd.rs:79, 409-415, 496-503` |

### 9.4 Every channel, queue and in-memory buffer in `crates/st-indexerd-evm`

| # | Primitive | Capacity | Producer → consumer | When full | Site |
|---|---|---|---|---|---|
| 1 | `mpsc<LiveMsg>` (boxed log or header) | **65,536** | socket task → main loop | `try_send` fails: **drop the newest**, counted in `DROPPED_LOGS` / `DROPPED_HEADS` (process statics, printed only in session-end lines). Drain bounded to 32,768 per tick | `src/bin/evm_indexer.rs:108, 122-125, 140-141, 604, 637-644, 828-837` |
| 2 | `watch<Vec<String>>` (live Transfer token set) | 1 (latest value) | main loop → socket task | Overwrite; `send_if_modified` | `src/bin/evm_indexer.rs:607, 721-728`; `src/transport.rs:187, 363-371` |
| 3 | `mpsc<String>` (publisher envelopes `mint\|json`) | **4,096**; pipeline batch 128 | indexer → Redis bridge task | `try_send` fails: **drop**, counted in `stats.dropped`; repaid with one `resync` | `src/publisher.rs:63-65, 385, 608-618, 681-688` |
| 4 | `mpsc<Vec<String>>` (evm-api wanted batches) | **4,096 batches** | request handlers → Redis ZADD task | `try_send` fails: drop; token not recorded as sent | `src/wanted.rs:69, 108, 167-172` |
| 5 | `mpsc<Mirrored>` (landed CDN images) | **256** | mirror job tasks → `run_recorder` | **`send().await` blocks** the job while it holds its semaphore permit | `src/image_mirror.rs:146, 355, 647` |
| 6 | `Semaphore` (image mirror jobs) | 4 | worker loop | `try_acquire` fails: wait for wake or tick | `src/image_mirror.rs:109, 611, 626-629` |
| 7 | `st_common::image_push` upload queue (shared crate) | 512 jobs **and** 64 MiB | mirror → uploader | `try_send` refused → transient failure, retried with mirror backoff | `crates/st-common/src/image_push.rs:82, 94, 238, 327-338`; `src/image_mirror.rs:734-736` |
| 8 | `oneshot` push ack | 1 | uploader → job | 60 s `ACK_TIMEOUT` | `crates/st-common/src/image_push.rs:283`; `src/image_mirror.rs:740` |
| 9 | `buffer_unordered(8)` header fan-out | 8 in flight | block-time resolver | Awaits | `src/block_time.rs:51, 226-230` |
| 10 | `tokio::Semaphore provider_permits` (evm-api) | 8 | reserve / funding / balance reads | **Awaits with no deadline** on `/overview` and `/funding` | `src/http_server.rs:122, 126, 200, 911, 953` |
| 11 | `Coalesced` single-flight (`watch` per flight), `/pulse` and `/board` | 1 flight, TTL 2 s | handlers | Joiners wait on the leader; failures not memoised | `src/coalesce.rs:52, 60-160` |
| 12 | `KeyedGate` per-key `tokio::Mutex` maps (reserve, funding, windows, search, holders, marks, balance) | map capped at 2,000; idle gates evicted | handlers | Waiters queue per key | `src/http_server.rs:132-168, 289` |
| 13 | `TtlCache`s | 2,000 each (balances 20,000) | evm-api | Oldest evicted | `src/http_server.rs:180-201, 233-289` |
| 14 | `EvmWriter.pending: Vec<TradeRowWire>` | **unbounded** | stage → one `insert` per flush | Kept on insert failure. Walk re-observations are deduped at stage, but **socket rows keep accumulating** for the whole CH outage and are then sent as one large insert | `src/writer.rs:594, 644, 741-770` |
| 15 | `Indexer.pending: BTreeMap<(block,log),Pending>` | bounded by unresolved-curve retention (3 cycles) and header resolution | observe → build_rows | Unknown-curve trades dropped after `ORPHAN_RETAIN_CYCLES` | `src/indexer.rs:229, 629, 2921-2970` |
| 16 | `EvmWriter.inserted: BTreeSet<(u64,u32)>` | trimmed below each committed watermark | | **Grows without limit while the watermark is stuck** (e.g. `held_for_holders`) | `src/writer.rs:582, 685-686`; `src/indexer.rs:3434` |
| 17 | `BlockTimes.by_block: HashMap<u64,u64>` | **unbounded**: never evicted below head. `forget_above` is the only removal and scans every key | every `newHeads` frame (about 10/s) plus header fetches | Grows about 860k entries/day (estimate). Slow leak, reset only by restarts | `src/block_time.rs:60, 109-124`; `src/bin/evm_indexer.rs:1240-1242` |
| 18 | Registry, `launch_block`, `token_launch_block`, `dimension_written` maps | **unbounded** (every launch this process learns; about 540/h per `src/wanted.rs:7`). `build_token_rows` iterates all curves every commit | | Linear growth | `src/indexer.rs:616, 636, 780, 3195-3200` |
| 19 | `vitals` per token | `RECENT_CAP` 4,000 trades; idle eviction after 10 min | | Oldest dropped | `src/vitals.rs:23-31, 100` |
| 20 | wanted throttle map (evm-api) | pruned once past 4,096 | | Stale entries pruned | `src/wanted.rs:73, 219-226` |
| 21 | mirror recorder `pending` | 10,000 | | Oldest markers dropped | `src/image_mirror.rs:787-791, 860-866` |

No `broadcast` channel and no `unbounded_channel` exist in the crate. The grep for `broadcast::` and `unbounded` finds only comments.

### 9.5 The "spill point" and "kill point"

These are ClickHouse read guardrails, not in-process backpressure. `READ_OPTIONS` are applied as client/URL options on every `EvmReader` and on the writer's `read_client` (`src/read.rs:66-94`; `src/writer.rs:620-622`):
- **spill point** `max_bytes_before_external_group_by = 1,500,000,000`: the GROUP BY moves to disk.
- **kill point** `max_memory_usage = 3,000,000,000`: the query is killed.
- plus `max_execution_time=10`, `max_rows_to_read=2e8`, `max_threads=4`.

The rationale in the source (`src/read.rs:69-82`) comes from ft-1 on 2026-09-12. The `/pulse` peak was 670 MiB. The old 500 MB spill threshold pushed its GROUP BY to disk, taking the query from 2.1 s to 12.7 s, past the 10 s deadline, so `/pulse` returned 502 for 20 hours. The rule since then is **spill ≥ 2× the measured peak, and kill ≥ 2× spill**, enforced by a test (`src/read.rs:3219-3235`). The same comment says the durable fix is "per-token aggregates fed at insert time, not a bigger threshold".

**Interaction with server limits** (`k8s/testing/evm/evm-lane.yaml:45, 91-98`):
- Server cap `max_server_memory_usage=6e9`.
- Profile default `max_memory_usage=2e9`, which the client option raises to 3e9 per query.
- **`max_memory_usage_for_user=4e9`**, shared by reader and writer because both use the same `CH_USER` (`evm-lane.yaml:289, 363`).

One 3 GB `/pulse` read plus the indexer's inserts or holder snapshot can therefore hit the per-user 4 GB cap, and **inserts** fail with Code 241 exactly as recorded in the docs. The old trace's figures (1e9 / 5e8) are superseded.

In-process backpressure policy, in short:
- **Drop-newest and count**: live socket channel, publisher, wanted writer.
- **Block**: mirror marker channel; provider permits in evm-api.
- **Retain and retry (unbounded)**: writer `pending`.
- **Hold the watermark**: CH or holder failure, unresolved header.
- **Exit**: boot reads, codes 3 and 4.

No spill-to-disk and no load shedding exist in the indexer.

---


## 10. Leadership, singletons, locks, scaling

- **No lock, lease, leader election, Redis `SET NX` or advisory lock anywhere.** A grep for `lease|leader|"SET"|"NX"` over `src/` finds only the single-flight "leader" in `coalesce.rs` and prose in `ver.rs:6-12`, which describes a lease the scheme *assumes* but that does not exist. The transport comment also assumes a future lease: "When this runs multi-replica behind a leader lease, add jitter" (`src/transport.rs:92-95`).
- **evm-indexer is a de facto singleton**, enforced only by the manifest: `replicas: 1`, `strategy: Recreate` (`k8s/testing/evm/evm-lane.yaml:244-245`), `terminationGracePeriodSeconds: 60` (`:257`). The deploy deletes any leftover `deployment/evm-probe` (`.github/workflows/deploy-ft-1st.yml:659`). `Recreate` only orders rollouts. A node partition (pod evicted from a NotReady node while still running there) could briefly run two writers; this is reasoning about Kubernetes semantics, UNVERIFIED on this cluster. What two writers would do:
  - `ver` would not collide: each takes an epoch above the durable max (`src/bin/evm_indexer.rs:337-351`, `src/ver.rs`).
  - Each keeps its own insert-once set (`src/writer.rs:582`), so candle and trader MVs **double-fold**.
  - Both write the single-row-per-chain `watermark` through read-modify-write, so the cursor **oscillates**.
  - Both run holder snapshots and tombstones from different in-RAM ledgers, so cohort rows **flap**.
  - Both `PUBLISH` every frame with different `epoch`/`seq` (`src/publisher.rs:413-416`), so clients receive **duplicates**.
  - Both hold a WSS subscription and double RPC spend.
- **The indexer holds a lot of state only in RAM.** Holder ledger, live overlay, cohort books, vitals windows, curve registry, header cache, rate cache, mirror state and publish diff state are all rebuilt after restart (`src/bin/evm_indexer.rs:517-540`). That rules out hot-standby failover without a state handoff.
- **evm-api can scale horizontally.** It has no writes to CH, no locks, and no cross-request state beyond per-process caches (items 10-13 in 9.4). It uses the default RollingUpdate strategy (`evm-lane.yaml:341`, no `strategy`) and runs `replicas: 1`. What N replicas multiply:
  - provider calls: 8 × N permits against one Alchemy key;
  - `QuoteUsd` whole-chain Swap scans every 30 s;
  - CH read load under the **shared 4 GB per-user cap**;
  - wanted-set ZADDs (harmless, idempotent).
  Coalescing and caching are per replica, so a 2 s cache hit rate falls as N grows. Nothing needs session affinity; WS push goes through st-ws, not evm-api.
- **ClickHouse** is one StatefulSet replica (`evm-lane.yaml:121-128`): a single point of failure for both binaries.

---


## 11. Metrics and freshness

**There are no Prometheus metrics.**
- Grepping `crates/st-indexerd-evm/src` for `prometheus|/metrics|register_counter|st_obs|metrics::|IntCounter|opentelemetry|tracing_subscriber` returns **0 hits**.
- `k8s/testing/evm/` has no `ServiceMonitor`, `PodMonitor` or scrape annotations.
- There is no `/metrics` route among the 17 routes (`src/http_server.rs:2840-2860`).
- The crate depends on `tracing` (`Cargo.toml:27`) but has **0** `tracing::info/warn/error` call sites. Observability is 124 `println!/eprintln!` lines outside `evm_probe`, 72 of them in `evm_indexer.rs`.

In-process counters exist but are only printed:
- `DROPPED_LOGS`, `DROPPED_HEADS` and `SOCKET_RECONNECTED` statics (`evm_indexer.rs:139-141`).
- Publisher `published/dropped/failures` atomics, printed every 30 ticks (`evm_indexer.rs:1146-1154`, `src/publisher.rs:413`).
- Coalescer `fetches/shared` (`src/coalesce.rs:91-92`).
- `indexer.counts()`: launches, buys, sells, grads, `orphans_dropped`, `no_block_time` (`evm_indexer.rs:1119-1140`).

How freshness and lag are measured today:
1. **Log line per walk step:** `walk {from}..{to} … watermark=… behind={head - to}` (`evm_indexer.rs:972-980`).
2. **Idle line every 30 ticks** (~60 s at poll=2): `idle at head=… watermark=… curves= pending= …` (`evm_indexer.rs:1119-1133`).
3. **Per-token `/{chain}/terminal/{token}/status`** (`http_server.rs:2195-2236`). It reads `tokens` and `watermark` (`src/read.rs:1748-1786`) and returns `have_from/have_to/heal_from/heal_to/complete/reached_birth/following_trades`, where `following_trades = !graduated`. There is **no chain-level lag endpoint** and no head-vs-watermark gauge.
4. **`vitals.rs`** is not a metrics module. It builds per-token 5-minute live stats and 1-minute bars pushed as `stats` and `bar` frames (`src/vitals.rs:1-31`).

As a result, alerting on indexer stall, RPC failure, CH insert failure or publisher drops is impossible without log scraping. The indexer also has no liveness probe (`evm-lane.yaml:272-332`), so a hung loop is never restarted.


## 12. Hard-coded single-chain and single-workload assumptions

Chain identity is parameterized: `ST_EVM_CHAIN` and `ST_EVM_CHAIN_ID` (`config.rs:159-160`), with constants `CHAIN_ROBINHOOD="robinhood"` and `ROBINHOOD_CHAIN_ID=4663` (`src/lib.rs:70,73`). The chain contents are not parameterized.

| # | Hard-code | Evidence | Chain #2 needs |
|---|---|---|---|
| 1 | Pons venue: factory, graduation executor, meme hook, 5 topic0s | `src/venues/pons.rs:33-53`. `venues/mod.rs` is 11 lines, one venue. | New venue module (code) |
| 2 | Subscription/walk topic set is exactly the 4 Pons topics, with a test pinning `len()==4` | `src/indexer.rs:214`, `:6667-6669`. Walk call at `:1193`. | Code |
| 3 | Pons decode is entangled with the core indexer | `pons::` referenced 19× in `indexer.rs`, 4× in `indexer/catch_up.rs`, plus `registry.rs`, `row.rs`, `writer.rs`. Literal `venue: "pons"` at `indexer.rs:3018`. `pons|graduat|curve` appears 347× in indexer.rs, 105× in http_server.rs, 66× in read.rs, 61× in catch_up.rs. | Refactor to a venue trait |
| 4 | Curve maths reverse-engineered from one Pons curve | `src/curve.rs:1-12` | Per-venue |
| 5 | Curve -> token registry built from Pons `TokenLaunched` | `src/registry.rs:1-12` | Per-venue |
| 6 | Verified quote table exists only for Robinhood (57 rows). Any other chain gets `&[]` and prices nothing. | `src/verified_quotes.rs:152-157,172-176` | New table (code) |
| 7 | On-chain USD pricing: V3 `Swap` topic, WETH, USDG, V3 factory, fee tiers, window 400 blocks | `src/onchain_quotes.rs:75-126` | Constants (code) |
| 8 | `NATIVE`, `USDG`, Coinbase `ETH-USD` fallback | `src/quote_usd.rs:72-74,446`. `QuoteUsd::default` is Robinhood (`:222`). | Code |
| 9 | Sniper window derived from Robinhood's 10.2 blocks/s | `config.rs:250-251` | Env var (ok) |
| 10 | Known funders (empty) and Pons social selector `0x53cd512a` | `src/known_funders.rs:22`, `src/socials.rs:3-5` | Code |
| 11 | Database name `pulse_evm` is a literal in both bins | `evm_api.rs:37`, `evm_indexer.rs:297,476` | Code (trivial) |
| 12 | One process serves one chain: `check_chain` compares against the single `state.chain` | `http_server.rs:455-464`. CI asserts `/base/pulse` is 404 (`deploy-ft-1st.yml:674-676`). | Second deployment, or code |
| 13 | `ST_EVM_CHAIN_ID` is never verified against the endpoint, so a wrong URL silently indexes another chain under the `robinhood` label | Only use is a print at `evm_indexer.rs:303`. There is no `eth_chainId` call. | Code (safety) |
| 14 | Alchemy-only RPC method `alchemy_getAssetTransfers` | `http_rpc.rs:357-379`, used at `http_server.rs:960` | Provider abstraction |
| 15 | Manifest pins `ST_EVM_CHAIN=robinhood`, host `t-hood-*`, FE var `VITE_HOOD_API_BASE_URL` | `evm-lane.yaml:285,359,415-427`, `deploy-ft-1st.yml:738-739` | Manifest templating |
| 16 | st-ws-server `WS_CHAINS` default is `robinhood`, so every Solana ws-server relays Hood by default | `crates/st-ws-server/src/redis_bridge.rs:669-674`, `crates/st-ws-server/src/main.rs:295-303` | Config (ok) |
| 17 | pulse_evm migrations are on the MANUAL list inside the Solana crate `st-indexer`, and tests in that crate pin the 0051 DDL | `crates/st-indexer/src/persistence/clickhouse.rs:10508-10570,10618-10627,10673-10850`. `0051` is listed twice. | Coupling |
| 18 | Migration number collision: `0052_fee_claims.sql` and `0052_pulse_evm_tokens.sql` both exist | `ls migrations/clickhouse` | Hygiene |

The storage schema itself is chain-generic: `chain` is a column with a CHECK in every table (the old trace confirmed this; F3 has the details). `st-common` channel names are chain-scoped: `pulse_events(chain)` -> `<chain>:pulse:events`, `holders_wanted(chain)` (`crates/st-common/src/redis_keys.rs:137-163,212-214,245`).

### Generic vs Robinhood-specific share
Production LOC, excluding each file's `mod tests` tail (see §15). Total production LOC is 22,488.

| Class | Files (prod LOC) | LOC | Share |
|---|---|---|---|
| **Chain-generic EVM infrastructure** | abi 229, block_time 256, rpc 256, http_rpc 846, transport 585, retry 89, ver 142, row 200, writer 1298, coalesce 213, ch_auth 85, supervise 83, tape 72, vitals 211, price 157, candles 368, wanted 339, publisher 750, image_mirror 877, holder_ledger 680, config 262, lib 73, evm_api 117, venues/mod 11 | ~8,200 | ~36% |
| **Robinhood / Pons-specific** | venues/pons 303, curve 244, registry 416, socials 88, verified_quotes 179, onchain_quotes 706, quote_usd 504, known_funders 23 | ~2,460 | ~11% |
| **Mixed: generic mechanics with bonding-curve launchpad semantics (launch, curve, graduation, migrate columns) woven in** | indexer.rs 3553, indexer/catch_up 524, read.rs 2713, http_server 2864, bin/evm_indexer 1306 | ~10,960 | ~49% |
| Diagnostic (Pons) | bin/evm_probe 865 | 865 | ~4% |

This estimate is judgment-based by file, not line-level. The practical conclusion: a second EVM chain running the **same venue type** is mostly configuration plus quote tables, with 1-2k LOC of code in quotes and pricing. A chain with a **different venue** (for example Base with Uniswap or Aerodrome) hits the ~11k "mixed" block, because decode, registry, graduation and board semantics assume Pons.


## 13. How clients reach the lane

- **REST base URL.** Ingress `t-hood-__NS__.trenchers.ai` → Service `evm-api:80` → pod port 8791 (`k8s/testing/evm/evm-lane.yaml:403-440`). For ft-1 that is `https://t-hood-ft-1.trenchers.ai`.
  - The FE reads `VITE_HOOD_API_BASE_URL` (`evm-lane.yaml:416`, `bootstrap.sh:189`, `.github/workflows/deploy-ft-1st.yml:738-739`).
  - The DNS record is created by `bootstrap.sh` via Cloudflare (`bootstrap.sh:15, 131`).
  - The Ingress manifest has no `tls:` block and **no annotations** (`evm-lane.yaml:419-440`). TLS termination is presumably at Cloudflare (UNVERIFIED).
- **Routes.** 17 GET routes plus `/healthz` (`crates/st-indexerd-evm/src/http_server.rs:2838-2863`): board, pulse, search, marks, tokens/{token}, tokens/{token}/trades, and terminal/{token}/{candles, holders, dev-tokens, status, top-traders, trades, overview, open, funding}. `check_chain` 404s any other chain (per the old trace; not re-verified by F2).
- **CORS.** `CorsLayer` allows `Any` origin, methods and headers (`http_server.rs:2818-2836`). The comment says this is acceptable only because the data is public and credential-less.
- **Auth.** None on `evm-api`: no auth layer in the router (`:2838-2863`) and no auth annotations on the ingress.
- **Rate limiting.** None at the app: grep for rate-limit/concurrency/timeout layers in `http_server.rs`/`evm_api.rs` finds only internal `timeout_at` deadlines for RPC enrichment (`:1015, 2475`). None at the ingress either (no nginx annotations). Load protection is the 2 s single-flight coalescer on `/pulse` and `/board` (`:505-520, 1155-1168`) and CH read options (other fork).
- **Side effect of reads.** Serving `/pulse`, `/board`, `/overview` or `/open` writes to Redis (the wanted set). Any anonymous client can therefore steer which tokens the indexer tracks. The throttle is per token, not per client; the indexer caps the read at 500, so the effect is bounded but can be spammed (e.g. `/open` on 500 arbitrary tokens).
- **WebSocket.** No new pod and no EVM-specific WS host; it rides the tenant's existing `st-ws-server` (t-ws host) (`k8s/testing/evm/README.md:16`).
  - `st-ws-server` requires `JWT_SECRET` at boot (`st-ws-server/src/main.rs:185`). Whether guest (unauthenticated) sessions may connect and receive pulse frames is UNVERIFIED from F2's scope.
  - Client protocol for Hood:
    1. `{"type":"set_pulse_chains","chains":["solana","robinhood"]}` (`manager.rs:6036-6039`, handler `:2762-2791`).
    2. `subscribe_room` with `robinhood:board` for the board, or `robinhood:<0xtoken>` for a terminal (`manager.rs:43-45, 2671-2690`). The FE builds the board key via `hoodBoardRoomKey` (`manager.rs:37`, cited in the comment).
  - Frames arrive as `pulse_event` events. Encoding is JSON text, msgpack or deflate-msgpack, per session.
  - Delivery rules (chain gate, room-only kinds, per-trade board keys) are in 3b above.
  - The Hood `new` kind is excluded from the Solana default-viewport seeding (`manager.rs:3319-3326`).


## 14. Stateful components, SPOFs, horizontal scale

| Component | State | SPOF? | Scales horizontally? |
|---|---|---|---|
| `clickhouse-evm-0` | **Primary data**: all pulse_evm tables plus cursors (`watermark`). Single replica on one 64Gi RWO `managed-csi` PVC (`evm-lane.yaml:128,179-187`). No backup, no replica, no Keeper. | **Yes.** Loss of the PVC means re-ingesting from chain (`README.md:99-104` treats a wipe as "one probe pass"; the real cost is ≤1M-block backfill depth, `evm-lane.yaml:316`). | No |
| Node `<ns>evm` | A single D4ps_v6 node hosts all three pods (`bootstrap.sh:54-57`) | **Yes.** A node loss or Azure live-migration takes down ingest, API and storage together. | No |
| `evm-indexer` | RAM: insert-once set, curve registry, holder ledgers, vitals, wanted-set reads, image-mirror backoff, publisher queue (details in other parts). `replicas: 1`, `Recreate` (`evm-lane.yaml:244-245`). No leader lease or lock. | **Yes.** No liveness probe (`:272-332`), so a hung loop is undetected. | **No.** Two replicas would double-write `watermark` (ORDER BY chain) and double-fold MVs. The deploy deletes `evm-probe` to prevent a second writer (`deploy-ft-1st.yml:652-659`). |
| `evm-api` | Per-process TTL caches and single-flight gates: pulse, board, reserve, funding, windows, search, holders, marks (`http_server.rs:43-103`). Quote-rate cache and symbol table (`evm_api.rs:31-76`). | Replicas 1 today, so yes in practice | **Yes in principle.** Caches are local and nothing is leader-bound. Each replica would multiply RPC calls (rates every 30 s, `eth_call` reserves, `alchemy_getAssetTransfers`) and CH load, because the coalescer is per process. The wanted-set writes go to Redis and are idempotent. |
| Tenant Redis (`trenchers-secrets/REDIS_URL`) | Pub/sub bus plus the wanted ZSET (F2) | Shared with the Solana stack. Loss degrades push and wanted tracking, not ingest. | n/a |
| RPC (Alchemy, one key, one HTTP and one WSS URL) | – | **Yes.** No second provider or URL list (`config.rs:152-156`). | n/a |
| Ingress / Cloudflare | proxied A record (`bootstrap.sh:138`) | Shared tenant ingress-nginx | yes |
| Schema changes | `migrate.sh` via `kubectl exec`, plus a manual MV pass that stops ingest (`migrate.sh:99-227`) | Operator step | – |


## 15. Sizes

`crates/st-indexerd-evm`: **37,347 lines of Rust in 38 `.rs` files**, plus Cargo.toml (58), for 37,405 in total. Production vs test split is by each file's `#[cfg(test)] mod tests` line:

| File | Total | Test | Prod |
|---|---:|---:|---:|
| indexer.rs | 7170 | 3617 | 3553 |
| read.rs | 4988 | 2275 | 2713 |
| http_server.rs | 4159 | 1295 | 2864 |
| writer.rs | 1829 | 531 | 1298 |
| image_mirror.rs | 1576 | 699 | 877 |
| bin/evm_indexer.rs | 1536 | 230 | 1306 |
| holder_ledger.rs | 1426 | 746 | 680 |
| http_rpc.rs | 1152 | 306 | 846 |
| publisher.rs | 1132 | 382 | 750 |
| indexer/catch_up.rs | 1084 | 560 | 524 |
| onchain_quotes.rs | 1019 | 312 | 707 |
| bin/evm_probe.rs | 1004 | 139 | 865 |
| transport.rs | 873 | 288 | 585 |
| registry.rs | 803 | 387 | 416 |
| quote_usd.rs | 794 | 290 | 504 |
| venues/pons.rs | 675 | 372 | 303 |
| candles.rs | 582 | 214 | 368 |
| wanted.rs (new) | 489 | 150 | 339 |
| row.rs | 488 | 288 | 200 |
| rpc.rs | 486 | 230 | 256 |
| coalesce.rs | 403 | 190 | 213 |
| config.rs | 396 | 134 | 262 |
| curve.rs | 386 | 142 | 244 |
| vitals.rs (new) | 382 | 171 | 211 |
| block_time.rs | 350 | 94 | 256 |
| abi.rs | 345 | 116 | 229 |
| price.rs | 280 | 123 | 157 |
| verified_quotes.rs | 273 | 94 | 179 |
| ver.rs | 271 | 129 | 142 |
| retry.rs | 177 | 88 | 89 |
| bin/evm_api.rs | 155 | 38 | 117 |
| supervise.rs | 147 | 64 | 83 |
| socials.rs (new) | 141 | 53 | 88 |
| ch_auth.rs | 132 | 47 | 85 |
| tape.rs | 120 | 48 | 72 |
| lib.rs | 73 | 0 | 73 |
| known_funders.rs (new) | 40 | 17 | 23 |
| venues/mod.rs | 11 | 0 | 11 |
| **Total** | **37,347** | **~14,860 (40%)** | **~22,490 (60%)** |

Growth since `6661c87d5`: +11,071 / −299 lines across 21 files in the crate and EVM manifests (`git diff --stat`). The largest additions are `indexer.rs` +3,116, `http_server.rs` +2,866 and `read.rs` +1,794. The four new modules are `wanted.rs`, `vitals.rs`, `socials.rs` and `known_funders.rs`.

Other EVM-related code outside the crate:
- `crates/st-ws/src/manager.rs` +310 lines since the old SHA (chain board room). It has 86 lines matching `robinhood|hood|evm|chain_board|pulse_chains` out of 7,716 total.
- `crates/st-common/src/redis_keys.rs` +18 (284 total).
- `crates/st-ws-server/src/redis_bridge.rs`: per-chain relay `start_pulse_events_channel_for_chain` and `extra_chains_from_env` (~100 lines around `:590-720`, UNVERIFIED exact count).
- `crates/st-common/src/image_fetch.rs` (1012) and `image_push.rs` (750) are shared with Solana.

Infra and docs:
- `k8s/testing/evm/`: 1,067 lines (evm-lane.yaml 435, bootstrap.sh 189, migrate.sh 257, README 130, secrets.example 56).
- `docs/architecture/st-indexerd-evm.md` 4,634 lines (was 3,608) and `pulse-evm-schema.md` 413.

ClickHouse migrations for the lane: **21 files** (0051-0072, no 0065), 1,514 SQL lines in total, of which 0051 is 308. 18 are applied by the normal pass and 3 MVs (0059/0061/0063) only by the manual pass. Four are new since the old trace: 0069 bundlers, 0070 wallet cohorts, 0071 token socials, 0072 image mirror source.

Docs headline accuracy: `docs/architecture/st-indexerd-evm.md:3-6` still says "Reorg repair, the candle ladder and every serving surface are NOT built. No production binary links this crate". It is **still stale** (17 routes are served, the ladder exists, it runs in ft-1). `:282` still cites the non-existent `NonNativeQuoteUnsupported`. `:306-308` still lists the candle ladder as not built. `:854-856` still cite the retired `t-hood-api-testing` and "no password". `k8s/testing/evm/README.md:6` says the lane touches no "Redis or the WebSocket server", which is now wrong: the indexer publishes and the API writes the wanted set. `bootstrap.sh:18-21` names a non-existent `deploy-ft-evm.yml`.


---

## Delta vs old trace (`6661c87d5` → `379403d60`)

This section summarises what is DIFFERENT or WRONG in `architect/data-platform/research/code-trace-evm-lane.md`. Per-area detail, with citations, follows the list.

**Wrong now (the old trace is factually contradicted by the new code):**
1. **"evm-api: Redis is not used at all."** WRONG.
   - evm-api writes the ZSET `robinhood:holders:wanted` from `/pulse`, `/board`, `/overview` and `/open` (`src/bin/evm_api.rs:42-45`, `src/wanted.rs:233-274`).
2. **"evm-indexer: Redis is used for pub/sub only."** WRONG.
   - The indexer also reads the wanted set, inline on its main loop (`src/bin/evm_indexer.rs:687-716`).
   - Redis is now also a cross-process sync mechanism.
3. **"No provider string is hard-coded" and the "complete set" of 6 JSON-RPC methods.** WRONG.
   - `alchemy_getAssetTransfers` (Alchemy-proprietary) was added (`src/http_rpc.rs:364-379`).
   - Also new: batched `eth_getBalance`, an address-filtered Transfer `eth_subscribe` plus `eth_unsubscribe`, the socials selector, and `CurveBuy` sniper replays.
   - evm-api now calls RPC for reserves, balances and funding.
4. **Frame kinds `new|metadata_update|terminal_trade|resync`.** WRONG: there are now 8.
   - Added: `cohort_update`, `stats`, `bar`, `status` (`src/publisher.rs:343-368`).
5. **"11 routes."** WRONG: 17 routes plus `/healthz`.
   - Added: `/search`, `/terminal/{t}/marks`, `/overview`, `/open`, `/funding` (`src/http_server.rs:2838-2862`).
6. **"Only `/pulse` and `/board` are coalesced."** WRONG.
   - Seven more `TtlCache` + `KeyedGate` single-flight caches were added (`src/http_server.rs:182-258`).
7. **READ_OPTIONS `max_memory_usage=1e9`, `max_bytes_before_external_group_by=5e8`.** WRONG.
   - Now 3e9 (the kill point) and 1.5e9 (the spill point), with a kill ≥ 2×spill ≥ 2×peak test (`src/read.rs:67-87, 3219-3235`).
   - `search_sql` embeds `SETTINGS max_execution_time = 2`, contradicting the "no SETTINGS anywhere" rule (`src/read.rs:936, 956`).
8. **Old §2 tick order ("… transfer walk → holder write → commit_scan").** WRONG.
   - `commit_scan` owns the single holder snapshot, after `finalize_bundles`, and **the watermark is held until that snapshot lands** (`held_for_holders`, `src/indexer.rs:3394-3477`).
9. **"`JsonLog.block_hash` is parsed and carried."** WRONG.
   - It is dropped in `into_raw_log` and never reaches decode (`src/rpc.rs:80-118`).
10. **"Holder catch-up runs on idle ticks."** Superseded.
    - It now runs every 4 walks inside the walk branch (`src/bin/evm_indexer.rs:174-177, 1000-1017`).
    - The code notes idle-only scheduling ran "3 steps in 5 hours".
11. **Old §6 table list.** Incomplete.
    - Missing the new table `wallet_cohorts` (0070).
    - Missing columns `token_holders.bundler_*` (0069), `tokens.socials*` (0071), `image_mirror.source_uri` (0072).
    - pulse_evm migrations: 17 → 21. `migrate.sh` now applies 18 files, not 14.
12. **Old §7 "`hold` and `seen` unbounded GROUP BY".** Changed.
    - `hold` is now `holders FINAL` streamed (still whole-table).
    - `seen` is now restricted to `(token, deployer) IN tok`.
13. **"Crate ~26.6k lines / 34 files."** Now 37,347 lines in 38 `.rs` files, +11k lines.
    - New modules: `wanted`, `vitals`, `socials`, `known_funders`.
14. **Every file:line citation in the old trace is stale.** Examples:
    - `commit_watermark` call: `indexer.rs:2204` → `:3492`
    - main loop: `bin:563-926` → `:685-1155`
    - router: `http_server.rs:945-960` → `:2838-2862`
    - `check_chain`: `:160-169` → `:455-464`

**New since the old trace (not wrong, just absent):**
- **Chain board room in st-ws.** `robinhood:board`. `terminal_trade` is scoped to the token room or the board room, and `stats|bar|status` are token-room-only.
- **New conflation keys in st-ws.** Per-trade keys through the board room and per-bar-start keys (`crates/st-ws/src/manager.rs:30-45, 3355-3413`).
- **Live ERC-20 Transfer overlay.** The only `removed`-aware retraction path, RAM plus cohort figures only (`src/indexer.rs:1445-1694`).
- **Bundler cohort.** `block_buys` are judged at `finalize_bundles` (`src/indexer.rs:1956-1982`).
- **Trader enrichment.** Gas balances and funders under a 1.5 s page deadline and an 8-permit provider semaphore (`src/http_server.rs:118-126, 274, 1000-1100`).
- **Terminal open.** `/terminal/{t}/open` joins 6 cores; a cold open is ~17-20 CH queries, derived from the call graph, not measured.
- **Search.** Over the token dimension, cached, single-flighted, with a 2 s deadline.
- **Marks.** Dev, sniper and bundler bubbles.
- **Supervised background loops.** `src/supervise.rs`.
- **Socials.** Selector `0x53cd512a`.
- **Image mirroring refinements.** `source_uri`, re-mirror on change, `image_mirrored` on rows.
- **Daemon zeroes legacy heal ranges.** The first watermark commit overwrites any old probe heal range with 0/0.

**Still true from the old trace (re-verified):**
- The walk alone advances the watermark.
- Heal ranges are dead in the daemon.
- Exit codes 3 and 4.
- The writer epoch is computed; `ST_EVM_WRITER_EPOCH` is a no-op on the daemon.
- `build_tombstone` has zero non-test callers.
- `removed` Pons logs are ignored.
- Commitment is `latest` everywhere.
- No `async_insert` or `insert_deduplication_token`.
- `trades` engine, key, partition and no-TTL.
- The three MVs are applied only via the manual `EVM_MV_PASS=1`.
- Graduated-token trades are not ingested (4-topic `TOPICS` with a `len()==4` test, `src/indexer.rs:214, 6667`).
- No metrics (still 0 hits).
- `replicas: 1` / `Recreate`, no lease.
- Ingress `t-hood-<ns>.trenchers.ai`.
- CI smoke asserts `/base/pulse` returns 404.
- Doc headline `docs/architecture/st-indexerd-evm.md:3-6` is still stale.

**Missed by the old trace, but already true at the old SHA or independent of it:**
- No request timeout on reqwest RPC, CH inserts or Redis (library defaults `None`).
- `evm-indexer` has no liveness or readiness probe.
- `/healthz` is the constant `"ok"`.
- `ST_EVM_CHAIN_ID` is never checked (no `eth_chainId`).
- `looks_truncated` is dead code.
- `BlockTimes.by_block` is never evicted.
- The insert-once key omits `tx_hash`.
- Backfill ranges are outside the insert-once set after a restart.
- evm-api and evm-indexer share one CH user under `max_memory_usage_for_user=4e9`.
- The CH profile default is `max_execution_time=60`.
- `bootstrap.sh` names a non-existent `deploy-ft-evm.yml`.
- Both evm-api and evm-indexer run a whole-chain V3 Swap refresher every 30 s against the same key.

Per-area delta detail follows.


### Delta detail, F1a: RPC, retries, leadership

1. **Method list grew.** New: the live ERC-20 `Transfer` `eth_subscribe` with an address set plus `eth_unsubscribe` churn (`src/transport.rs:214-233`); batched `eth_getBalance` (`src/http_rpc.rs:116`); Alchemy-proprietary `alchemy_getAssetTransfers` (`src/http_rpc.rs:377`); Pons socials selector `0x53cd512a` (`src/http_rpc.rs:520`); `CurveBuy` address-filtered replays for snipers (`src/indexer/catch_up.rs:364`). The old claim that "no provider string is hard-coded" is now **wrong**: the lane depends on an Alchemy-specific method.
2. **evm-api now makes RPC and Redis calls.** The old trace said "evm-api: Redis is not used at all" and listed RPC only for rates. evm-api now writes the Redis wanted ZSET (`src/wanted.rs:233-274`, `src/bin/evm_api.rs:45`) and makes provider calls for reserves, balances and funding under an 8-permit semaphore.
3. **The indexer reads Redis.** The old trace said "pub/sub only, no cache". The indexer now reads the wanted set with `ZREVRANGEBYSCORE` inline on the main loop (`src/bin/evm_indexer.rs:687-717`), with no timeout.
4. **New channels and queues:** the transfer-set `watch`; wanted mpsc 4,096; mirror records mpsc 256; image_push 512/64 MiB; the provider semaphore. The old trace listed only the 65,536 socket channel and the publisher.
5. **Publisher frame kinds grew** from `new|metadata_update|terminal_trade|resync` to add `cohort_update`, `stats`, `status` and `bar` (`src/publisher.rs:345-368`). The queue stays at 4,096 with batch 128.
6. **Read guardrails changed**: `max_memory_usage` 1e9 → **3e9**, `max_bytes_before_external_group_by` 5e8 → **1.5e9** (`src/read.rs:83-84`), with the spill/kill 2× rule and its test.
7. **The catch-up now runs inside the walk branch** every 4 walks (`src/bin/evm_indexer.rs:1000-1017`). The old trace described it as idle-only; the code says idle-only ran "3 steps in 5 hours".
8. **Main-loop start-up** now also loads coverage cursors, wanted launches and cohort read-back (0070), and publishes live cohorts, vitals and status before each walk (`src/bin/evm_indexer.rs:563-571, 787-794, 851-870`).
9. **Supervisors** (`src/supervise.rs`) now wrap the rate refresh and the evm-api symbol reload. The old trace had none.
10. **Socket session budget is 3,600 s** and reconnect is attempt-based with backoff reset on `Ok`. This was not captured before.
11. Not new, but **missed by the old trace**: no request timeout on RPC, CH inserts or Redis; no liveness probe on evm-indexer; `looks_truncated` has no caller; the header cache is never evicted; `ST_EVM_CHAIN_ID` is never checked against the node.


### Delta detail, F1b: write path, checkpoints, reorg, dedup

Line references in the old trace are all stale (for example `commit_watermark` `indexer.rs:2204` → `:3492`; `observe` removed check `:738-742` → `:1129-1133`; `writer.rs` insert-once `:525/587-609/700-704/628-633/642-662` → `:582/644-666/756-762/685-690/699-719`; bin exits `:241-254/:311-319` → `:312-346/:382-391`; `LIVE_SETTLE :1019` → `:1252`; main loop `:563-926` → `:685-1155`; `next_scan_span :328-349` → `:379-400`; `watermark_for :371-379` → `:422-430`; media hold `:2153-2161` → `:3377-3386`). Substantive changes:

1. **Tick order (old §2) is WRONG now.** The bin no longer writes holders before `commit_scan` (the old bin did at `bin:716`). `commit_scan` owns the one holder snapshot, after `finalize_bundles` (`indexer.rs:3388-3433`, `bin:920-931`). New per-tick steps:
   - wanted-set read every 10 ticks (`bin:687-717`)
   - live Transfer subscription set via `watch` (`:718-728`)
   - `publish_live_cohorts`, `publish_live_vitals`, `learn_wanted_launches`, `publish_status` (`:851-870`)
   - catch-up every 4 walks inside the walk branch (`:1014-1017`)
   - cohort read-back retry (`:787-794`)
2. **New watermark gate:** `held_for_holders`. The watermark waits for the holder, summary and cohort inserts (`indexer.rs:473-478,3420-3433,3468-3477`, `bin:950-964`). A failed commit now always backs off `poll` (`bin:982-992`).
3. **New write tables:** `wallet_cohorts` (0070) with boot read-back and tombstones. `token_holders.bundler_count/bundler_raw` (0069). `tokens.socials/socials_known` (0071). `image_mirror.source_uri` (0072). Old §6 table list lacks `wallet_cohorts` and these columns.
4. **Bundler cohort (new):** `block_buys` booked in `build_rows_with`, judged at `finalize_bundles` only on the walk (`indexer.rs:1956-1982,3001-3011`).
5. **Live ERC-20 transfer overlay (new):** a third WS subscription feeds a RAM overlay that is stored into holder snapshots and pushed. It is the only reorg-aware (`removed`) retraction path (`indexer.rs:1445-1694`).
6. **Old §3 "Holder rows are tombstoned" is incomplete.** Holders are tombstoned on top-N exit and retirement, wallet_cohorts on retirement. Still none for trades. `build_tombstone` still has zero callers (confirmed).
7. **Old §3 "block_hash parsed and carried".** It is parsed into `JsonLog` but **dropped** at `into_raw_log`, so it is not "carried" to decode.
8. **Old §2 "Heal ranges dead" is still correct.** Additionally the daemon now actively zeroes any legacy heal range on the first commit, and pushes coverage verdicts (`indexer.rs:3497-3500`, `publish_status`).
9. **Catch-up scheduling changed:** it is budgeted in the walk branch. The old version was idle-only and effectively never ran. `CATCHUP_BATCH_SPAN_BLOCKS = 200_000` batch cut is new (`catch_up.rs:66-89`). The catch-up now carries `dev_seen` and live-mark ownership (`catch_up.rs:100-105,453-462`).
10. **Wanted set (new):** tracked tokens = newest 500 + up to 500 wanted from Redis ZSET `robinhood:holders:wanted`, TTL 1800 s (`indexer.rs:1263-1295`, `config.rs:207-224`, `wanted.rs`). This expands the holder write volume and catch-up load to up to 1,000 tokens per snapshot.
11. **Old §6 "No fixed batch size; one insert per cycle" still holds for trades.** Holder snapshots are still full every time for all ledger tokens when dirty (`indexer.rs:2100-2273`), though dirtiness is now change-driven (`:1409-1421`).
12. **Old §4 dedup layers are still correct.** Newly identified: the insert-once key omits `tx_hash` (reorg-at-same-index hazard), and backfill ranges are not covered after a restart.
13. **Old §6 "`commit_scan` refuses to stage while media read-back not succeeded" is still correct,** now joined by the holder hold.
14. **Unknown-curve lookup** (`look_up_unknown_curves`, 200 curves, 3 s timeout, 600 s miss TTL, `indexer.rs:231-273,2842-2884`) existed at the old SHA but is not in the old trace. Old §6 "held for ORPHAN_RETAIN_CYCLES = 3 rather than dropped" is now qualified: a failed or timed-out lookup spends no retention.


### Delta detail, F2: Redis, push, client access

1. **Wrong: "evm-api: Redis is not used at all."** `evm-api` now writes the `robinhood:holders:wanted` sorted set (`bin/evm_api.rs:42-45`, `wanted.rs:233-274`, `http_server.rs:519, 799, 1165`), with `REDIS_URL` wired optionally in the manifest (`evm-lane.yaml:368-378`).
2. **Wrong: "evm-indexer: Redis is used for pub/sub only."** The indexer also **reads** the wanted sorted set, awaited on its main loop (`bin/evm_indexer.rs:687-716`). Redis is now a cross-process sync mechanism, not only a bus.
3. **Frame kinds.** The old trace listed `new`, `metadata_update`, `terminal_trade`, `resync`. There are now **eight**; `cohort_update`, `stats`, `bar` and `status` were added (`publisher.rs:343-368`). The frame bodies were extended with cohort flags (`is_bundler`, `is_insider`), `fee_quote`, `market_cap_*`, `curve_price_quote` and socials (`publisher.rs:89-138, 239-272`).
4. **Stale citations.** The Publisher cites moved: bounded channel `publisher.rs:63`, bridge `:672-744`, env `bin/evm_indexer.rs:393-421` (old: `:326-349`, `publisher.rs:231-244, 400-480`).
5. **st-ws integration is new.** The old trace said only "st-ws-server WS_CHAINS, room chain:token". It now has:
   - the chain board room `robinhood:board` (`manager.rs:30-45, 3379-3398`)
   - room-only kinds `stats|bar|status` (`:3355-3367`)
   - per-trade conflation keys through the board room (`:3384-3398`) and per-bar-start keys (`:3399-3408`)
   - chain-qualified conflation scope (`:3409-3413`)
   - a `pulse_chains` cap of 8 (`:62`)
6. **Routes.** 17 routes + healthz, versus the old trace's 11. New: `/search`, `/marks`, `/overview`, `/open`, `/funding` (`http_server.rs:2838-2863`).
7. **The README header is now false.** `k8s/testing/evm/README.md:5-6` ("Nothing here touches … Redis or the WebSocket server") contradicts its own `:16` and the code.
8. **`redis_keys.rs:126` comment** names `hood:pulse:events`; the real channel is `robinhood:pulse:events` (test at `:245`).
9. **Manifest comment is misleading.** `evm-lane.yaml:296` says "The same key st-ai reads". This means the `REDIS_URL` secret key, not the channel: no st-ai/st-api code references robinhood channels (grep empty).


### Delta detail, F3: ClickHouse schema and read path

1. **Routes 11 -> 17.** New: `/search`, `/terminal/{token}/marks`, `/overview`, `/open`, `/funding` (old list at old-trace §7). `/open` fans out six cores with partial-failure `errors` (`src/http_server.rs:2783-2811`).
2. **READ_OPTIONS changed**: `max_memory_usage` 1e9 -> **3e9**, `max_bytes_before_external_group_by` 5e8 -> **1.5e9** (`src/read.rs:83-84`), after the 20-hour `/pulse` 502 caused by spilling (`src/read.rs:69-82`). Old trace's values are wrong.
3. **Old trace "cached only /pulse and /board" is wrong now.** Seven more per-key TTL caches with keyed single-flight gates (windows, search, holders, marks, reserve, funding, balances) (`src/http_server.rs:182-197, 233-258`).
4. **Old trace said `hold` and `seen` are unbounded GROUP BYs.** `hold` is now `holders FINAL` streamed (still whole table), `seen` is restricted to `(token, deployer) IN tok` (`src/read.rs:2234-2305`). `tok` and `th` remain unbounded.
5. **New table `wallet_cohorts` (0070)** plus ALTERs 0068 (curve price), 0069 (bundlers), 0071 (socials), 0072 (image source URI). Old §6 table lacks all of them. `WALLET_COHORTS_CTE` is LEFT JOINed into tape, holders, top-traders and marks (`src/read.rs:105-116`).
6. **Pulse query shape grew**: cohort (bundlers), `high_price_quote`, curve-price fallback for unpriced tokens, `image_mirrored`, description/socials; board rows also carry description/socials/image_mirrored (`src/read.rs:2149-2505, 2662-2708`).
7. **New read-side RPC dependencies in evm-api**: `alchemy_getAssetTransfers` (Alchemy-only method), `eth_getBalance` batches, curve `getReserves` (`src/http_rpc.rs:370-385`, `src/http_server.rs:890-1100`). The old trace's method list (6 methods) is incomplete.
8. **`migrate.sh` applies 18 files** (adds 0067-0072) vs old "14" (`migrate.sh:36-46`); MANUAL list extended to 0072 (`clickhouse.rs:10507-10570`).
9. **Search embeds `SETTINGS max_execution_time = 2`** in SQL (`src/read.rs:936, 956`), contradicting the "no SETTINGS clause anywhere" rule the old trace reported as universal.
10. The old trace's claim that `evm-api` never touches Redis is now wrong (`WantedPublisher`, `src/bin/evm_api.rs:44`; F2 scope).
11. Old trace said 17 pulse_evm migrations; now 21 files (0051-0064, 0066-0072).
12. Old §6/§7 table facts that still hold: `trades` engine/key/partition/no TTL, `watermark` keying, candle and trader_daily TTLs, 7-day board window, 28-day ladder floor, 2 s coalesce TTL, 60 s marker cache.


### Delta detail, F4: deploy, metrics, hard-codes, sizes
1. **Routes: 11 -> 17.** Added `/{chain}/search`, `/terminal/{token}/marks`, `/overview`, `/open`, `/funding` (and the count now includes `/healthz`). Router moved from `http_server.rs:945-960` to `:2838-2862`. CORS moved from `:938-943` to `:2831-2836` and is still `Any`.
2. **evm-api now uses Redis.** The old §5 said "evm-api: Redis is not used at all". It now takes optional `REDIS_URL` (`evm-lane.yaml:372-374`) and `WantedPublisher::from_env` (`evm_api.rs:45`, `wanted.rs:127`). The README line "nothing here touches Redis" is wrong for the same reason.
3. **evm-api now calls an Alchemy-proprietary method** (`alchemy_getAssetTransfers`, `http_rpc.rs:377`) and `eth_getBalance` batches (`http_rpc.rs:128`). The old §1 "complete set" of JSON-RPC methods is incomplete (F1 has the full list).
4. **New env vars not in the old trace:** `ST_EVM_HOLDER_WANTED_TTL_SECS` (both containers, must match), `ST_EVM_HOLDER_WANTED_MAX`, `ST_EVM_LIVE_TRANSFER_TOKENS`, `ST_EVM_BUNDLE_MIN_TXS`, `ST_EVM_BACKFILL_DEPTH` (set to 1,000,000 in the manifest), `ST_EVM_LIVE_SOCKET`, `ST_EVM_BACKFILL`, `ST_EVM_CH_USER/PASSWORD` names. Old default citations moved: `DEFAULT_SAFE_DEPTH`/`GETLOGS_MAX_RANGE` are now `config.rs:200,202`, not `:182,184`. `DEFAULT_SNIPER_WINDOW_BLOCKS` is `:251`, not `:201-202`.
5. **Manifest line shifts:** evm-api replicas `:341` (was `:338`), probes `:394-402` (was `:380-388`), ingress host `:427` (was `:413`), `ST_EVM_CHAIN` `:285,359` (was `:285,356`), API `ST_EVM_HTTP_URL` secretKeyRef `:387-389` (was `:373-375`). Ingress is now `:418-435`.
6. **`check_chain`** moved from `http_server.rs:160-169` to `:455-464`. Same one-chain-per-process behaviour.
7. **migrate.sh applies 18 files, not 14.** 0069-0072 were added (`migrate.sh:36-46`). The old trace's list stopped at 0068.
8. **Migrations: 17 -> 21 pulse_evm files.** The old trace's "All 17 pulse_evm migrations are on the MANUAL list" is now 21 plus a duplicate 0051 (`clickhouse.rs:10513,10627`).
9. **Crate size: 26.6k / 34 files -> 37.3k / 38 `.rs` files.** Four new modules.
10. **Metrics: still none**, confirmed at the new SHA. The old "crate depends on tracing but installs no subscriber" still holds, and there are now 0 tracing call sites. New: `vitals.rs` exists but is a push-frame builder, not metrics.
11. **Old §8 item list:**
    - `verified_quotes.rs` gating is now at `:152` and `:173`; the old cite `:162` is the index fn.
    - `quote_usd.rs:72-74` is unchanged.
    - `onchain_quotes.rs:75-127` is unchanged.
    - Newly hard-coded: `known_funders.rs`, the Pons social selector in `socials.rs`, the literal `"pulse_evm"` in the bins, the `WS_CHAINS` default `robinhood` in the shared st-ws-server, and Alchemy lock-in on `/funding`.
    - New finding: `ST_EVM_CHAIN_ID` is never validated.
12. **Old §9** said evm-api state is "2 s coalescer slot, 60 s populated map, rate/symbol maps". It now also has TTL caches with keyed gates for reserve, funding, windows, search, holders and marks (`http_server.rs:43-103`), plus the wanted publisher. It is still horizontally scalable, but RPC cost multiplies per replica.
13. **Old §11 deployment facts still correct:** node gating, apply order, smoke with `/base/pulse` 404, secrets split, D4ps_v6 sizing numbers. Workflow line numbers are within ±1 of the old trace. The old trace did not mention:
    - the manual `EVM_MV_PASS` is never set by CI;
    - `evm-indexer` has no liveness or readiness probe;
    - `/healthz` is a constant;
    - the CH user profile `max_execution_time=60`;
    - `bootstrap.sh` names a non-existent workflow.
14. **Graduated-token gap still open.** `TOPICS` is still 4 entries with a test pinning it (`indexer.rs:214,6667`). `following_trades = !graduated` is at `http_server.rs:2231-2234`.
15. **Doc disagreements 1-10 from the old trace:** items 1, 2, 3, 5 and 6 still hold verbatim at the new SHA (`st-indexerd-evm.md:3-6,282,306-308,854-856`). The doc grew by ~1,000 lines but the headline was not rewritten.


---

## Top 15 architectural risks, ranked

Ranking is by blast radius × likelihood × how much a redesign must address it. Per-area risk lists with further detail are in the appendix.

1. **Reorg correctness does not exist for durable trade data.**
   - Finality is `latest − 8` (`src/indexer.rs:379-400`).
   - Nothing compares block or parent hashes; `block_hash` is dropped at `src/rpc.rs:92-118`.
   - `removed` Pons logs are ignored (`src/indexer.rs:1129-1133`).
   - `build_tombstone` has no caller (`src/row.rs:185`).
   - Result: a socket-observed trade in an orphaned block stays forever in `trades`, is folded into `candles_1s/1m` and `trader_daily` (MVs cannot un-fold), and has already been pushed as `terminal_trade`/`bar`. No retraction frame kind exists.
2. **The dedup identity is wrong under reorg.**
   - `Pending` and the insert-once set key on `(block_number, log_index)` with no `tx_hash` (`src/indexer.rs:1173`, `src/writer.rs:644-659`).
   - If a same-index replacement follows a reorg, the orphan is kept and the canonical trade is silently refused, even though the table's ORDER BY includes `tx_hash`.
3. **Silent total ingest stall.**
   - No timeouts: reqwest `Client::new()` (`src/http_rpc.rs:49-53`), clickhouse inserts without `with_timeouts` (`src/writer.rs:749-753`), redis `ConnectionManager::new` (`src/publisher.rs:748`, `src/wanted.rs:230`).
   - The indexer is one sequential task, and the wanted-set Redis read is awaited inline (`src/bin/evm_indexer.rs:687-716`).
   - There is no liveness probe (`k8s/testing/evm/evm-lane.yaml:237-332`) and zero metrics.
   - One black-holed dependency freezes the board with no signal and no restart.
4. **At-most-once folding depends on process RAM.**
   - The only guard against MV double-counting is the in-memory insert-once set, seeded at boot above the watermark (exit 4 on failure).
   - Known holes:
     - backfill re-walk after a crash or failed `commit_backfill_floor`, which is only logged (`src/bin/evm_indexer.rs:1085-1099`);
     - an ambiguous insert failure retried with a grown buffer, which bypasses the 1000-block dedup window (UNVERIFIED on a live server);
     - any second writer.
   - There is no `insert_deduplication_token` and no idempotent sink.
5. **The singleton is enforced only by `replicas: 1` / `Recreate`.**
   - No lease, lock or fencing anywhere; `ver.rs:6-12` assumes a lease that was never built.
   - The watermark is a read-modify-write single row per chain with no CAS (`src/writer.rs:1204-1282`).
   - Split-brain (a node partition, or a stray probe) causes a watermark that oscillates, double-folded MVs, flapping cohorts, and duplicate frames under different epochs.
6. **Everything stateful sits on one node with no backup.**
   - One D4ps_v6 node carries ClickHouse (1 replica, 64Gi RWO PVC), the indexer and the API (`bootstrap.sh:54-57`, `evm-lane.yaml:120-187`).
   - There is no CH backup or replica, so one Azure node event takes the whole lane down.
   - Schema changes are a manual `kubectl exec` script, and the MV pass stops ingest and is never run by CI (`k8s/testing/evm/migrate.sh:99-227`).
7. **Reads can kill writes.**
   - evm-api and evm-indexer use the same CH user under `max_memory_usage_for_user=4e9` on a 6 GB server (`evm-lane.yaml:45, 94, 287-289, 361-363`).
   - The per-query kill point is 3 GB (`src/read.rs:83-84`).
   - One heavy `/pulse` plus a holder snapshot hits Code 241 on inserts (documented in `docs/architecture/st-indexerd-evm.md`).
   - evm-api has no HTTP timeout, concurrency limit or load shedding, and its read user can run DDL.
8. **Unbounded chain-wide read shapes on the hot path.**
   - `tokens` (`tok`/`tok_lite`), `token_holders` (`th`), `holders FINAL` (`hold`) and `image_mirror` (`mir`) have no time predicate, partition or TTL, and grow with every launch.
   - `/tokens/{t}` and `/open` scan the whole `tokens` dimension even for one token; `dev_tokens` scans it twice, and top-traders calls `dev_tokens` just to find the deployer (`src/read.rs:1668-1719, 2598-2618`, `src/http_server.rs:2381-2387`).
   - Per-replica caches mean scaling evm-api multiplies CH load linearly.
   - Several single-token reads depend on predicate pushdown through `FINAL` (UNVERIFIED).
9. **Heavy derived state lives only in RAM, some of it only on the wire.**
   - RAM only: holder ledgers, snipers, bundlers, insiders, live overlay, `block_buys`, vitals windows, dimension digests.
   - Every restart means a full catch-up replay (RPC cost), a full token-dimension rewrite, and cohort pills NULL until replayed (`src/bin/evm_indexer.rs:517-540`).
   - `stats`, `bar` and `status` frame values are computed in indexer RAM and never stored; `cohort_update` figures are stored only in their snapshot form.
10. **The push path is lossy and not tied to durability.**
    - Frames are enqueued before the CH flush (`src/indexer.rs:3040-3087`).
    - The resync debt covers only indexer→Redis loss.
    - `PUBLISH` succeeds with zero subscribers while st-ws-server resubscribes (1-30 s), and st-ws sends no resync (`crates/st-ws-server/src/redis_bridge.rs:696-825`).
    - The st-ws lifecycle replay ring is not chain-scoped and is cleared on every epoch change (`crates/st-ws/src/manager.rs:1494-1520`), so it thrashes if enabled with mixed chains (ft-1 value UNVERIFIED).
11. **Upstream is one Alchemy key with no failover and no budget.**
    - No URL list, no hedging, no client-side CU limiter; `Retry-After` is ignored; retries give up after ~1 s (`src/retry.rs:39-43`).
    - Load on the one key: two whole-chain V3 Swap refreshers every 30 s (indexer and API), sequential per-walk `eth_call` storms (up to ~700), and public-traffic enrichment.
    - `/funding` is tied to the Alchemy-proprietary method.
    - `ST_EVM_CHAIN_ID` is never checked, so a wrong URL silently indexes another chain under `robinhood`.
12. **Chain #2 is a code project, not a config row.**
    - Code-level assumptions:
      - The Pons venue is interleaved through ~11k LOC of core indexer, read and API code, with the 4-topic set pinned by a test (`src/indexer.rs:214, 6667`).
      - Quote tables, pricing constants and the Coinbase fallback are Robinhood-only (`src/verified_quotes.rs:152-176`, `src/onchain_quotes.rs:75-126`, `src/quote_usd.rs:72-74`).
      - `check_chain` means one chain per process (`src/http_server.rs:455-464`).
      - The `pulse_evm` literal (`src/bin/evm_api.rs:37`, `src/bin/evm_indexer.rs:297, 476`).
    - Schema and deployment coupling:
      - `PARTITION BY toYYYYMMDD(block_time)` is chain-blind, so partition repair is cross-chain destructive.
      - pulse_evm migrations live on the Solana crate's MANUAL list (`crates/st-indexer/src/persistence/clickhouse.rs:10507-10627`).
    - Today's pattern is N chains = N indexers + N APIs + likely N ClickHouse instances.
13. **Graduated tokens silently stop trading in the data.**
    - The Uniswap v4 hook `PONS_MEME_HOOK` is declared but never subscribed (`src/venues/pons.rs:37`).
    - Trade count, price and market cap freeze at graduation while coverage advances.
    - The only signal is `following_trades = !graduated` on `/status` (`src/http_server.rs:2231-2234`).
14. **Anonymous clients steer indexer work.**
    - evm-api is public, unauthenticated, CORS `Any` and not rate-limited at the app or the ingress (`src/http_server.rs:2818-2836`, `evm-lane.yaml:419-435`).
    - Its reads write the wanted set, so any client can pick up to 500 extra tokens that the indexer tracks, snapshots and replays holders for at RPC cost (`src/wanted.rs:167`, `src/indexer.rs:1263-1295`).
    - The lane also shares the Solana tenant's Redis with no isolation, and the indexer's `REDIS_URL` is a mandatory secret ref (`evm-lane.yaml:298-300`).
15. **Unbounded in-process growth and quadratic paths.**
    - `BlockTimes.by_block` gets an entry per head and is never evicted (~860k/day estimate; `src/block_time.rs:60, 109-124`).
    - `Indexer.published_cards` is never pruned (`src/indexer.rs:811, 3160, 3350`).
    - Registry and launch maps grow with every launch.
    - `EvmWriter.pending` is unbounded during a CH outage; the `inserted` set grows while the watermark is held.
    - `stage()` does a linear scan per row, O(n²) under a backlog (`src/writer.rs:651-655`).
    - The 5Gi limit plus `Recreate` means an OOM also discards all RAM-only derived state (risk 9).


---

## Appendix: per-area risk lists


### Risks: RPC, retries, leadership

1. **A silent total stall of ingestion from one hung await.** Nothing has a timeout on reqwest RPC, CH insert or Redis, all work runs on one task, and there is no liveness probe. Nothing alerts or restarts; the board simply freezes.
2. **One provider, one key, no failover**, and an Alchemy-proprietary method in the API. Rate limits are shared across indexer walks, two `QuoteUsd` refreshers doing whole-chain Swap scans, and public-traffic enrichment. There is no client-side CU budget and `Retry-After` is ignored. Retries give up after about 1 s.
3. **The shared CH user memory cap (4 GB)** against a 3 GB per-query kill point: a heavy read can make the indexer's inserts fail (Code 241). The mitigation is retry, which piles more pending rows.
4. **Unbounded RAM growth**: `BlockTimes.by_block` (every head, never evicted), registry and launch maps, `writer.pending` during CH outages, `inserted` while the watermark is held. The indexer's 5 Gi limit plus Recreate means an OOM costs every in-RAM ledger and cohort replay.
5. **No singleton enforcement beyond `replicas:1`**. A split-brain double-folds MVs, makes the watermark oscillate and duplicates push frames. The epoch scheme presumes a lease that was never built.
6. **Push-frame loss is invisible** when st-ws isn't subscribed or Redis drops a slow subscriber (PUBLISH still succeeds). A resync is sent only for bridge-side drops.
7. **Chain identity is never verified** (`eth_chainId` never called): one mis-pasted URL writes another chain's data under `robinhood`.
8. **Sequential metadata, media and price `eth_call`s** (up to about 700 per walk when queues are full) run on the main loop with no timeout. This is latency amplification for trades on a chain producing about 10 blocks/s. `resolve_media` runs twice per walk.
9. **The half-open WSS goes undetected for up to 3,600 s** (no ping, no idle timeout). Live latency degrades to walk latency (at least safe_depth ≈ 0.8 s plus walk time) without any signal.
10. **evm-api provider permits have no deadline** on `/overview` and `/funding`. Eight stuck calls starve all RPC-backed enrichment for every user.

### Risks: write path, reorg, dedup

1. **Orphaned socket trades are permanent.** Rows, candle/trader MV aggregates and pushed frames are never retracted. `removed` is ignored for Pons logs and `build_tombstone` is unused (`indexer.rs:1129-1133`, `row.rs:185`).
2. **Dedup key `(block_number, log_index)` lacks `tx_hash`.** A same-index reorg replacement keeps the orphan and silently refuses the canonical trade (`indexer.rs:1173`, `writer.rs:645-659`).
3. **No block-hash or parent-hash verification; finality is `latest - 8`.** Deeper reorgs are undetectable, and the watermark never regresses (`indexer.rs:379-400`, `rpc.rs:80-118`).
4. **Backfill re-walk after a crash, or after a failed `commit_backfill_floor`, re-inserts rows** outside the insert-once set, which double-folds `candles_*` and `trader_daily` (`bin:1085-1099`, `writer.rs:685-719`).
5. **Ambiguous insert failure plus a grown retained buffer** can bypass the `non_replicated_deduplication_window` and double-fold the MVs (UNVERIFIED against a live server) (`writer.rs:741-770`).
6. **The watermark is gated behind four independent writes** (media read-back, tokens, trades, the three-insert holder snapshot). Any persistent ClickHouse issue on the largest write (holder snapshot for up to ~1,000 tokens) stalls chain-wide coverage, even though trades are durable (`indexer.rs:3420-3477`).
7. **The boot seed read is unbounded in rows** (all trades above the watermark). After a long outage it can exceed `max_rows_to_read`/`max_execution_time` → exit 4 → crash loop (`writer.rs:699-719`, `bin:383-391`).
8. **Lots of RAM-only state that is expensive to rebuild** (snipers, bundlers, insiders, overlay, `block_buys`, dimension digests). Every restart triggers a full catch-up (RPC cost), a full token-dimension rewrite and cohort pills null until replayed (`bin:517-540`).
9. **The watermark row is read-modify-write with no CAS.** Two writers (a second replica, or a leftover probe) would clobber `last_block` or `backfill_floor`. There is no lease (`writer.rs:1204-1282`).
10. **Frames are pushed before flush.** Clients can see trades not yet durable, and a crash causes re-push on re-walk (`indexer.rs:3041-3087`).
11. **Graduated tokens stop receiving trades** (v4 hook never subscribed) while coverage claims `complete` (`venues/pons.rs:37`, `indexer.rs:214-219,6667`).
12. **`stage()` is O(pending) per call.** Quadratic under a large held backlog (`writer.rs:651-655`).
13. **Holder snapshot inserts are not atomic** (holders → summary → cohorts). Readers can observe mixed batches; this is mitigated only by ver-ordering checks on read (`indexer.rs:2290-2316`).

### Risks: Redis, push, clients

1. **Redis stall stalls ingest.** `WantedReader::read` is awaited inline in the indexer main loop, and redis-rs 0.27.6 `ConnectionManager` has no response or connection timeout by default (`bin/evm_indexer.rs:689`; `connection_manager.rs:73-74`). A hung (not refused) Redis freezes the walk, watermark and commits.
2. **Silent loss across the Redis→ws hop.** The resync debt covers only indexer→Redis. `PUBLISH` succeeds with zero subscribers during a ws-server resubscribe (1-30 s backoff), and ws-server emits no resync on reconnect (`redis_bridge.rs:696-825`). Boards that fold trades additively run short until a REST re-base.
3. **Push-only figures.** `stats`, `bar`, `cohort_update` and `status` derive from indexer RAM, are published before the CH flush, and have no retraction frames on reorg. The wire can show trades or bars that CH later lacks (orphaned) or that are re-sent under a new epoch after a crash (`indexer.rs:3040-3047`).
4. **Lifecycle replay ring is not chain-scoped.** It is cleared on every epoch change (`manager.rs:1494-1520`), and Solana and Hood indexers carry different epochs. Enabling `WS_LIFECYCLE_REPLAY` with `WS_CHAINS=robinhood` would thrash the ring and send spurious `SnapshotRequired` to Solana sessions. It is off by default; the staging value is encrypted, so impact is UNVERIFIED.
5. **Anonymous clients can steer indexer work.** Public, unauthenticated, CORS-`Any`, unrate-limited `evm-api` routes write the wanted set, so any client can pick which ≤500 extra tokens the indexer tracks and replays (holder catch-up RPC cost) (`http_server.rs:799`, `wanted.rs:167`). There is no rate limit at the ingress or app.
6. **Shared tenant Redis.** The lane shares Redis with the whole Solana stack, and the indexer's `REDIS_URL` secretKeyRef is non-optional (`evm-lane.yaml:298-300`). A Hood burst (`bar` per trade, `stats` per tick) adds pub/sub load to the Solana Redis. No isolation or quota.
7. **`Indexer.published_cards` grows without bound.** It is inserted at `indexer.rs:3160, 3350` and never removed (grep shows only insert/get). At ~540 launches/h (`wanted.rs:7-8`) it grows by ~13k cards/day for the process lifetime.
8. **Board room latency under load.** Board-room delivery keys every trade uniquely. At sustained load a slow session fills 4096 backlog keys, gets evicted, and is then kicked (`manager.rs:3384-3398, 1978+`). The documented recovery is a reconnect plus REST re-fetch, which amplifies `evm-api`/CH load during incidents.
9. **Single-chain ws-server assumptions.** One subscriber connection per chain per pod. Adding chain #2 needs a `WS_CHAINS` change on the Solana tenant's ws-server and a redeploy. `robinhood:room:events` is unused, so terminal rooms for EVM ride `pulse:events` rather than the binary room plane.

### Risks: ClickHouse

1. **Chain-wide unbounded CTEs on hot paths**: `tokens` (`tok`, `tok_lite`), `token_holders` (`th`), `holders FINAL` (`hold`) and `image_mirror` (`mir`) have no time predicate and no TTL; they grow with every launch forever. `/tokens/{token}` and `/open` pay a whole-`tokens` scan even for one token (`src/read.rs:2598-2618`), and `dev_tokens` pays two (`src/read.rs:1675-1719`), also invoked from top-traders just to get a deployer (`src/http_server.rs:2381-2387`).
2. **Per-token whole-life reads repeated uncached**: `/open` runs `pulse_token` three times; `pulse_token`, `token`, `/tokens/{t}/trades`, holders' trade aggregate and the top-traders trades fallback all read a token's whole history. Fine for launchpad tokens, costly for any long-lived busy token.
3. **No API-level deadline, concurrency cap or load shedding**; protection is only the 10 s server-side `max_execution_time` plus in-process caches. A burst of distinct tokens bypasses every cache (keys differ) and lands on the same 6 GB server the indexer writes to.
4. **Reads and writes share one small ClickHouse server** (6 GB cap) with documented Code 241 incidents killing inserts; read spill/kill points (1.5 GB / 3 GB per query) are large relative to the server cap, so two concurrent heavy reads can exhaust it.
5. **MVs fold raw inserts and cannot retract**: `candles_1s_mv`/`trader_daily_mv` filter `is_deleted = 0` at insert time only; any future tombstone (reorg) leaves candles and trader rollups wrong. Correctness depends on the indexer's in-memory insert-once set and on the manual `EVM_MV_PASS` ceremony (writer paused).
6. **Predicate pushdown dependency**: several single-token reads filter `token` outside a `FINAL` CTE; if pushdown is disabled or not applied, each becomes a chain-wide `FINAL` scan (UNVERIFIED either way).
7. **Positional `clickhouse::Row` binding and positional `?` binds** across 20+ column projections; guarded by source-scanning tests, but a past column-order slip took `/pulse` down (st#2149, `src/read.rs:455-458`).
8. **No read-only ClickHouse user**: evm-api holds DDL-capable credentials (`evm-lane.yaml:287-289, 361-363`).
9. **Candles comment claims `max_result_rows`**, not actually set (`src/candles.rs:20-21`); bar cap is enforced only by parameter clamping.
10. **Hard-coded `pulse_evm` DB name and dedicated-node DDL**: moving to a replicated cluster requires DDL rewrite (0051:14-19); per-chain isolation inside the DB is only a `chain` column, and `PARTITION BY toYYYYMMDD(block_time)` is chain-blind (`pulse-evm-schema.md:390-396`), so a second chain in the same DB makes `DROP PARTITION` repair cross-chain destructive.
11. **Migration version 0052 collision** (`0052_fee_claims.sql` vs `0052_pulse_evm_tokens.sql`) and missing 0065; harmless today because the two live in separate apply paths, but fragile for any version-keyed migrator.
12. **In-process caches are per replica** (no shared cache), so horizontal scaling of evm-api multiplies CH and RPC load roughly linearly and yields inconsistent 2 s views across replicas.

### Risks: deploy, metrics, hard-codes
1. **No metrics, no alerting surface, no indexer liveness probe.** An ingest stall, RPC or CH failure, or publisher drop is visible only in stdout. A hung indexer is never restarted (`evm-lane.yaml:272-332`, 0 metric hits in `src/`).
2. **Single node, single CH replica, single PVC, no backups.** Storage, ingest and API share one D4ps_v6 node (`bootstrap.sh:54-57`, `evm-lane.yaml:128,179-187`). One Azure node event takes out the whole lane.
3. **The Pons venue is woven through ~11k "mixed" LOC.** A second chain with a different venue is a refactor, not configuration (`indexer.rs:214`, 347 venue-term hits).
4. **One chain per process and per deployment.** `check_chain` (`http_server.rs:455-464`), literal `pulse_evm`, and a manifest pinned to `robinhood` mean N chains require N indexers, N APIs and likely N CH instances under today's pattern.
5. **`ST_EVM_CHAIN_ID` is never checked against the RPC.** A misconfigured URL would silently write another chain's logs under `robinhood` (`evm_indexer.rs:303` is its only use).
6. **Single RPC provider, and Alchemy-proprietary API use.** There is no failover URL list (`config.rs:152-156`) and `/funding` depends on `alchemy_getAssetTransfers` (`http_rpc.rs:377`).
7. **Schema operations are manual and pause ingest.** The MV pass stops the indexer and is never run by CI (`migrate.sh:99-227`). Password rotation means a PVC wipe (`README.md:99-102`). The migrations live in the Solana crate's MANUAL list (`clickhouse.rs:10508-10627`), which couples the two lanes' release trains.
8. **`/healthz` is a constant "ok".** evm-api readiness does not reflect CH reachability (`http_server.rs:2814-2816`), so a CH outage keeps the pod Ready while it serves 502s.
9. **Two TTL literals must match across containers** (`ST_EVM_HOLDER_WANTED_TTL_SECS`, `evm-lane.yaml:307,378`). Drift silently changes what gets tracked.
10. **Doc and header drift** (`st-indexerd-evm.md:3-6`, `README.md:6`, `bootstrap.sh:18-21`, `migrate.sh:2`) misleads operators about Redis/WS coupling and which workflow deploys.
