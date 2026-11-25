# Robinhood Chain EVM indexer: code audit (reference for requirements, not a spec)

Scope: the EVM INDEXER only (ingest, derive, push). The HTTP API (`http_server.rs`, `read.rs`, `candles.rs`, `coalesce.rs`, `tape.rs`, `bin/evm_api.rs`) is another agent's job; here it appears only as a consumer.

Source: git objects at `d45e154138` on the `robinhood` branch of solana-terminal. Read-only, no checkout, no cargo, no cluster. Every `file:line` below is at that commit.

Path shorthand used in this file:

| Short | Full path |
|---|---|
| `ix/` | `crates/st-indexerd-evm/src/` |
| `core/` | `crates/st-evm-core/src/` |
| `doc/` | `docs/architecture/` |
| `yaml` | `k8s/testing/evm/evm-lane.yaml` |
| `mig/` | `migrations/clickhouse/` |

Labels: INFERRED means I derived it from code or docs and could not see it run. "No consumer found" means I searched the repo at this commit and found none.

---

## 0. What actually runs (read this first)

1. The deployed ingest workload is the `evm-indexer` binary (`ix/bin/evm_indexer.rs`, 1,628 lines). It is the only process that writes `pulse_evm` besides migrations. The deploy builds exactly two images, `evm-indexer` (which also carries the `evm-probe` diagnostic) and `evm-api` (`docker/Dockerfile:106-111, 247-266`; `.github/workflows/deploy-ft-1st.yml:497-522`).
2. The "Hood v2" skeleton (`ix/main.rs`, roles `ingest | read | enrich | audit`, plus `ix/heal`, `ix/hot`, `ix/fold`, `ix/enrich`, `ix/audit`, `ix/read/mod.rs`) is stubs that log "stub, nothing to run yet" and return (`ix/heal/mod.rs:5-10`, same shape in the other five). No Docker target builds the `st-indexerd-evm` binary (the builder lists `--bin evm-probe --bin evm-indexer --bin evm-api`, `docker/Dockerfile:108-110`).
3. Most of `st-evm-core` is also not on the running path. The indexer imports only `launchpads`, `registry::{POOL_MANAGER, MEME_HOOK}`, `abi::flap`, `abi::uniswap_v4`, `abi::{erc20, long_xyz, Fields}`, `RawLog`, `Side`, `Fail`/`RejectReason` (grep of `st_evm_core::` in `ix/`). `normalize`, `proof` (`prove_block`), `bloom`, `fold` (candles, stats), `pons_math`, `v4_fill`, `abi::pons_v2`, `abi::stonkbrokers`, `abi::doppler` (decode), `abi::uniswap_v2`, `universal_router`, `permit2`, `v4_quoter` are not called by the indexer. `ix/venues/uniswap_v4.rs:7-14` says so in words ("Why not `st_evm_core::normalize`").
4. `doc/hood-v2.md` is a design of record (HashRing reorg detector, FinalityTracker, block_ledger, truth/fold roles). None of it is in the running indexer. The running design is the older "walk is truth, socket is latency" lane (`doc/st-indexerd-evm.md`).
5. Three decoders feed storage: Pons V2 curve (`ix/venues/pons.rs`), Flap Portal (`ix/venues/flap.rs` over `core/abi/flap.rs`), and Uniswap v4 PoolManager `Initialize` and `Swap` for every pool on the chain (`ix/venues/uniswap_v4.rs`, run by the pool lane `ix/pool_lane.rs`). Everything else in `launchpads.rs` is a NAME table (slug lookup), not a decoder.
6. Observability is `println!`/`eprintln!` only. There is no metrics endpoint, no signal handler, and no health probe on `evm-indexer` (no `signal`, `ctrl_c`, `prometheus` in `ix/bin/evm_indexer.rs`; no probes on the indexer container in `yaml:240-320`).

---

## 1. Process map

### 1.1 Binaries and roles

| Binary | File | In an image? | Role | Writes | Notes |
|---|---|---|---|---|---|
| `evm-indexer` | `ix/bin/evm_indexer.rs:241` | yes, `evm-indexer` image, `CMD ["evm-indexer"]` (`docker/Dockerfile:255-266`) | The daemon. Walk + socket + pool lane + derived jobs + push. One tokio runtime, one main task that owns the `Indexer`, plus detached tasks. | ClickHouse `pulse_evm`, Redis pub/sub, Azure blob (images) | `replicas: 1`, `strategy: Recreate` (`yaml:228-230`). No leader lease. |
| `evm-api` | `ix/bin/evm_api.rs:20` | yes, `evm-api` image | Read API (other agent). Also runs a quote-rate refresher and a quote-asset reload loop (see 1.3). | Redis ZSET (wanted set) | Only reads ClickHouse. |
| `evm-probe` | `ix/bin/evm_probe.rs` (1,005 lines) | yes, in the `evm-indexer` image | Read-only diagnostic and local soak. Can write `trades` if `ST_EVM_CH_URL` is set. | optionally `trades`, `tokens`, `watermark` | `yaml:127-138` and README: "DO NOT run evm-probe against this ClickHouse while the daemon is up", it advances the watermark from socket sight. Deploy deletes `deployment/evm-probe` (`deploy-ft-1st.yml:736`). |
| `st-indexerd-evm` | `ix/main.rs:34` | no | Hood v2 skeleton, 4 roles, all stubs. Binds `/healthz` on `ST_INDEXERD_EVM_HEALTH_ADDR` (default `0.0.0.0:8080`) and idles. | nothing | `ix/main.rs:62-76`. |

### 1.2 `evm-indexer`: every loop and task

Boot order is `ix/bin/evm_indexer.rs:248-612`, then the main loop at `:719`.

| # | Name | File:line | Started by | Interval or trigger | Reads | Writes | Stop / retry rule |
|---|---|---|---|---|---|---|---|
| L0 | Boot sequence | `bin/evm_indexer.rs:248-612` | process start | once | env; CH: `watermark` (`read_cursors`), `max(ver)` of `tokens`+`trades`, `trades` keys above watermark, `quote_assets`, `tokens` media, `watermark` coverage, `image_mirror`, `tokens` launches (seed); RPC `eth_blockNumber` | none | Missing `ST_EVM_WSS_URL`/`ST_EVM_HTTP_URL`: exit 2 (`:254-260`). Cannot read `watermark`: exit 3 (`:314-330`). Cannot read max ver: exit 3 (`:339-348`). Cannot seed the insert-once set: exit 4 (`:385-393`). Media, quote-asset, coverage, mirror and launch-seed read failures are non-fatal and retried in the loop. |
| L1 | Main loop (the "walk") | `bin/evm_indexer.rs:719-1211` | `main` | one iteration per `ST_EVM_POLL_SECS` (2 s) only when idle; when behind it `continue`s with no sleep (`:1075`) | RPC `eth_blockNumber`, `eth_getLogs` (curve topics, Transfer), `eth_getBlockByNumber`, `eth_call`; CH reads below | `trades`, `tokens`, `holders`, `token_holders`, `wallet_cohorts`, `watermark`, Redis | Errors are logged and the same span is retried next iteration (`:1049-1052`, `:1036-1046` sleep `poll`). Holds, see 2.5. |
| L2 | Forward walk step | `bin/evm_indexer.rs:927-1076` | L1 | each iteration while `watermark < head - safe_depth` | `eth_blockNumber`; `eth_getLogs` over `[watermark+1, min(head-8, +max_span-1)]` | via `commit_scan` | `next_scan_span` `ix/indexer.rs:428-449`. |
| L3 | Transfer walk | `bin/evm_indexer.rs:971`, `ix/indexer.rs:1506` | L2, after `scan` | same range as L2 | `eth_getLogs` topic `Transfer`, address filter = tracked tokens in chunks of 100 | in-RAM `HolderLedger` | Failure is logged and never holds the trade watermark (`:963-973`); ledger records coverage only on success; backlog up to `MAX_TRANSFER_BACKLOG_SPANS=20` spans re-read (`ix/indexer.rs:411`). |
| L4 | Metadata, price and media resolvers | `bin/evm_indexer.rs:947-954, 1080-1082` | L2 and idle | each walk step and each idle tick, batch `METADATA_BATCH=64` tokens | `eth_call` (decimals, name, symbol, totalSupply, `getReserves`, Pons media selectors) | in-RAM registry, then `tokens` on commit | A failed request leaves the token pending and is retried next pass; an answer (revert) is final (`ix/http_rpc.rs:26-43`). Note `resolve_media` is called twice per walk step (`:949` and `:954`). |
| L5 | Commit (scan) | `ix/indexer.rs:3858-4004` | L2 | after each walk step | flush, then CH | `trades`, `tokens`, `holders`, `token_holders`, `wallet_cohorts`, `watermark` | See 2.5 for the exact order and the three holds. |
| L6 | Holder catch-up | `bin/evm_indexer.rs:1068-1070, 1102`, `ix/indexer/catch_up.rs:192` | L1 | every 4th walk (`CATCHUP_EVERY_N_WALKS`, `:179`) and every idle tick | `eth_getLogs` (Pons buys for sniper rebuild, `Transfer` for replay), CH `holders` | shadow ledger, then adopted into the live ledger; snapshot rows | Up to `CATCHUP_SPANS_PER_STEP=8` spans per step. Failure retried on a later tick (`:231-236`). |
| L7 | Idle commit | `bin/evm_indexer.rs:1083-1092` | L1 when caught up | each idle tick | CH | `trades`, `tokens` (no watermark) | `commit_live`, `ix/indexer.rs:4024`. |
| L8 | Backward backfill | `bin/evm_indexer.rs:1106-1171` | L1 when caught up and `ST_EVM_BACKFILL` on | one span per idle tick, `continue` after | `eth_getLogs` curve topics downward from `backfill_cursor` to `backfill_target` | `trades`, `tokens`, `watermark.backfill_floor` | OFF in `yaml:218` (`ST_EVM_BACKFILL=0`). Code default is ON. |
| L9 | Socket task (WSS) | `bin/evm_indexer.rs:638-706` | `tokio::spawn` if `ST_EVM_LIVE_SOCKET` on | one session up to 3,600 s, reconnect with `backoff_delay` (1,2,4,8,16,32 s) (`ix/transport.rs:96`) | WSS `eth_subscribe` logs (curve topics), `newHeads`, logs (Transfer for newest tracked tokens, resubscribed on set change) | `mpsc` channel (65,536) to L1 | Never advances the watermark. A full channel drops the frame and counts it (`:671-673`). Every session end sets `SOCKET_RECONNECTED` (`:703`). |
| L10 | Socket drain and fast path | `bin/evm_indexer.rs:874-883, 1317-1365` | L1 | top of each tick, and during the wait between ticks | channel | in-RAM pending, then `trades` via `commit_live_fast` | After a first frame it waits `LIVE_SETTLE=150 ms`, applies the burst, then flushes (`:1308, 1347`). |
| L11 | Pool lane | `ix/pool_lane.rs:2497 (run), 2588 (spawn_if_enabled)` | `tokio::spawn` from `bin/evm_indexer.rs:612-623`, gated by `ST_EVM_POOL_LANE` (default ON) | `TICK=2 s` (`pool_lane.rs:88`) | RPC `eth_blockNumber`, `eth_getLogs` on PoolManager (Initialize, Swap), `eth_getBlockByNumber(full)`, `eth_getTransactionReceipt`, `eth_call` (decimals, name, symbol); CH `lane_cursors`, `pools`, `tokens`, `trades` keys | `pools`, `tokens`, `trades`, `trades_secondary`, `lane_cursors`; channel to L1; tape frames via shared publisher | Own HttpRpc and own EvmWriter. A failed step leaves the cursor and retries next tick (`:2540-2585`). Boot failure retried every 2 s (`:2509-2516`). Detached, no graceful stop (`:2582-2587`). |
| L12 | Quote-rate refresher | `ix/quote_usd.rs:343 (start)`, spawned by `bin/evm_indexer.rs:410-411` | only if publishing is on and a Redis URL exists | every 30 s (`REFRESH_EVERY`, `quote_usd.rs:81`) under `spawn_supervised` (`ix/supervise.rs`) | RPC `eth_getLogs` (Uniswap V3 `Swap`, 400-block window), `eth_call` (token0, token1, fee, getPool, slot0), HTTPS `api.coinbase.com/v2/prices/ETH-USD/spot` | in-RAM rates only | 12 s budget for the on-chain step (`ONCHAIN_REFRESH_BUDGET`); a failed refresh keeps old rates until `MAX_AGE` 300 s. |
| L13 | Publisher bridge | `ix/publisher.rs:502, 839-880` | `Publisher::start` from `bin/evm_indexer.rs:412` | per frame, batches of up to 128 | in-process queue (4,096) | Redis `PUBLISH robinhood:pulse:events` | Queue full or no connection: frame dropped and a `resync` frame owed (`publisher.rs:63-67, 872`). Reconnect backoff 0.5 to 30 s. Never blocks ingest. |
| L14 | Image mirror worker and recorder | `ix/image_mirror.rs:348 (start), 822 (run_recorder)`, wired at `bin/evm_indexer.rs:461-517` | only if `ST_IMAGE_STORE_PUT_BASE` and `ST_IMAGE_STORE_SAS` set | worker wakes every 1 s (`TICK`), 4 at once, 6 attempts per token per process life, backoff from 30 s to 8 min | HTTPS image URI (IPFS gateways hedged), `image_mirror` table | Azure blob PUT (`img.trenchers.ai`), CH `image_mirror` batches (linger 5 s, retry 30 s, backlog cap 10,000) | Inert without the SAS (`bin/evm_indexer.rs:511-516`); `yaml:212-216` sets the base, SAS optional from `evm-secrets`. |
| L15 | Wanted-set reader | `bin/evm_indexer.rs:432-450, 721-751`, `ix/wanted.rs:297-330` | L1 | every 10th tick (`WANTED_REFRESH_TICKS`) | Redis `ZREVRANGEBYSCORE robinhood:holders:wanted` | in-RAM `wanted` | Connects on demand; a snapshot that outlives the TTL (1,800 s) without a successful read is cleared (`:735-748`). |
| L16 | Live pushes on the tick | `bin/evm_indexer.rs:897-923` | L1 | every tick, before the walk | RAM | Redis frames: `cohort_update`, `stats`, `bar`, `metadata_update` (board cards, 1 per token per second), `status` | Pure RAM and Redis. |
| L17 | Read-back retries | `bin/evm_indexer.rs:807-858` | L1 | `media` each tick until it succeeds; cohorts every 30 ticks; launch seed backoff 5 s doubling to 300 s; mirror seed 60 s | CH | RAM | See 6.3. |

`yaml` sizes: indexer requests 1,000m CPU / 3 Gi, limits 2 CPU / 5 Gi (`yaml:318-320`). ClickHouse: 6 GB server cap, 8 Gi limit, 64 Gi PVC, `max_execution_time 60` (`yaml:62-145`).

### 1.3 `evm-api` background tasks (listed because they hit the same RPC and Redis)

| Task | File:line | Cadence | Does |
|---|---|---|---|
| Quote-rate refresher | `ix/bin/evm_api.rs:33-35` (`quote_usd.start()`) | every 30 s | Same as L12, a second copy of it, needs `ST_EVM_HTTP_URL` (`yaml:392-397`). |
| Quote-asset symbol reload | `ix/bin/evm_api.rs:46-66` | every 60 s | `SELECT` from `quote_assets` through `EvmReader::quote_assets`. |
| Wanted publisher | `ix/wanted.rs:240-290` | throttled 1 want per token per 60 s (`WANT_THROTTLE`), queue 4,096, sweep every 32 batches | Redis `ZADD robinhood:holders:wanted` and `ZREMRANGEBYSCORE`. Fed by `/pulse`, `/board`, `/terminal/{token}/overview`. |
| RPC passthroughs (API routes) | `ix/http_server.rs:1183, 1332, 1526` | per request | `alchemy_getAssetTransfers` (deployer funding), `eth_getBalance` batch, `eth_call balanceOf` batch. Not indexer work. |

### 1.4 Env flags and values set in `evm-lane.yaml`

Flag policy: every flag defaults ON; only `0|false|off|no` turns one off (`ix/config.rs:3-38`). Credentials are the real gate (`config.rs:14-17`).

| Variable | Default (code) | Where read | Value in `yaml` (indexer container) | Meaning |
|---|---|---|---|---|
| `ST_EVM_LANE` | on | `config.rs:146` | not set (on) | Master switch. |
| `ST_EVM_WSS_URL`, `ST_EVM_HTTP_URL` | none | `config.rs:152` | from Secret `evm-secrets` (optional, `yaml:249-257`) | Alchemy Robinhood mainnet. Absent: process exits 2 and is restarted. |
| `ST_EVM_CHAIN` | `robinhood` | `config.rs:159` | `robinhood` | Chain string on every row. |
| `ST_EVM_CHAIN_ID` | 4663 | `config.rs:160` | not set | Not used for filtering. |
| `ST_EVM_START_BLOCK` | 0 | `config.rs:163` | not set | If >0, the backfill target (`bin/evm_indexer.rs:366`). |
| `ST_EVM_SAFE_DEPTH` | 8 blocks | `config.rs:164, 200` | not set (8) | Walk never reads within 8 blocks of head (~0.8 s). |
| `ST_EVM_GETLOGS_MAX_RANGE` | 500 | `config.rs:165, 202` | `10` (`yaml:208`, comment: Alchemy free tier, TRE-9049) | Max block span per `eth_getLogs` in the walk, transfer walk, quote refresh. |
| `ST_EVM_POLL_SECS` | 2 | `bin/evm_indexer.rs:264` | `2` | Idle tick. |
| `ST_EVM_COLD_LOOKBACK` | 20,000 | `:265` | `20000` | Cold start begins this many blocks behind head if no watermark. |
| `ST_EVM_BACKFILL` | on | `:290` | `0` (off, TRE-9025, 2026-11-06) | Backward history walk. |
| `ST_EVM_BACKFILL_DEPTH` | 1,000,000 | `:266` | `1000000` | Depth of the backfill when on (~28 h). |
| `ST_EVM_BACKFILL_SPAN` | 0 (= `max_span`) | `:288` | not set | Span for the backward walk. |
| `ST_EVM_LIVE_SOCKET` | on | `:289` | not set (on) | WSS task. |
| `ST_EVM_POOL_LANE` | on | `pool_lane.rs:79, 2595` | not set (on) | v4 lane. |
| `ST_EVM_POOL_LANE_WALK_FROM / _WALK_SPAN / _TAIL_SPAN / _META_BUDGET`, `ST_EVM_POOL_NAME_BACKFILL_DAYS` | 0 / 1,000,000 / 5,000 / 8 / 7 | `pool_lane.rs:196-216` | not set | See 1.2 L11. |
| `ST_EVM_PUBLISH` | on | `bin/evm_indexer.rs:400` | not set (on) | Redis push. |
| `REDIS_URL` / `ST_EVM_REDIS_URL` | none | `:404` | `REDIS_URL` from `trenchers-secrets` | Push and wanted-set Redis (the tenant's, same one `st-ws-server` relays from). |
| `ST_EVM_SEED_TOKENS` | 5,000 | `:94, 589` | not set | Newest launches read back at boot. |
| `ST_EVM_HOLDER_MAX_TOKENS` | 500 | `config.rs:166, 207` | not set | Tracked-token budget for the holder ledger. |
| `ST_EVM_LIVE_TRANSFER_TOKENS` | 200 | `config.rs:168, 213` | not set | Newest tracked tokens named in the live Transfer subscription. |
| `ST_EVM_HOLDER_WANTED_MAX` | 500 | `config.rs:172, 218` | not set | Wanted tokens tracked beside the budget. |
| `ST_EVM_HOLDER_WANTED_TTL_SECS` | 1,800 | `config.rs:174, 224` | `1800` (both containers) | |
| `ST_EVM_HOLDER_ADDR_CHUNK` | 100 | `config.rs:175, 243` | not set | Addresses per Transfer `eth_getLogs`. |
| `ST_EVM_HOLDER_TOP_N` | 100 | `config.rs:177, 248` | not set | Holder rows stored per token. |
| `ST_EVM_SNIPER_WINDOW_BLOCKS` | 20 | `config.rs:179, 251` | not set | |
| `ST_EVM_BUNDLE_MIN_TXS` | 4 (min 2) | `config.rs:178, 253` | not set | |
| `ST_EVM_QUOTES_MAX_CHUNKS` | covers window | `onchain_quotes.rs:107` | not set | |
| `ST_EVM_CH_URL`, `_CH_USER`, `_CH_PASSWORD` | none | `bin/evm_indexer.rs:293`, `ix/ch_auth.rs` | `http://clickhouse-evm:8123`, from Secret `evm-clickhouse` | Without a URL the indexer runs writer-less (no state, no watermark). |
| `ST_IMAGE_STORE_PUT_BASE`, `ST_IMAGE_STORE_SAS` | none | `bin/evm_indexer.rs:461-517` | base set; SAS optional from `evm-secrets` | |
| `ST_EVM_WRITER_EPOCH` | n/a | probe only | not set | Daemon picks it itself (`yaml:150-165`). |

---

## 2. Ingestion in detail

### 2.1 Data sources and methods

Provider: Alchemy, one key for Robinhood mainnet chain 4663, both `wss://robinhood-mainnet.g.alchemy.com/v2/KEY` and `https://...` (`ix/config.rs:339-340` test fixture; `k8s/testing/evm/README.md` "Credentials"; `doc/st-indexerd-evm.md:59-94`). The docs and fixtures also use the public RPC `https://rpc.mainnet.chain.robinhood.com` for chain research (`doc/hood-v2-facts.md:3`), not for the running indexer. No other RPC provider and no fallback endpoint exists in the code: one URL in, one URL out.

| Method / subscription | Caller | File:line | Filter | Batch / range |
|---|---|---|---|---|
| `eth_blockNumber` | main loop each iteration; pool lane each 2 s tick | `ix/http_rpc.rs:381`, `bin/evm_indexer.rs:927` | none | 1 call |
| `eth_getLogs` curve walk | `Indexer::scan` | `ix/indexer.rs:1378-1394`, `ix/http_rpc.rs:456` | **no address**, topic0 OR-set of 11 topics (below) | span = `ST_EVM_GETLOGS_MAX_RANGE` (10 on yaml, 500 default); bisects on `RangeTooLarge`, single block refused = error, never skipped |
| `eth_getLogs` Transfer walk | `scan_transfers` | `ix/indexer.rs:1570-1579`, `ix/http_rpc.rs:518` | topic0 = ERC-20 `Transfer` (`0xddf252ad...3ef`), address = tracked tokens, 100 per call | span as above, one walk per address chunk |
| `eth_getLogs` PoolManager Initialize | pool lane | `ix/pool_lane.rs:1420` | address = PoolManager, topic0 = Initialize | tail span 5,000 halved on refusal; walk span 1,000,000; naming backfill span 50,000 |
| `eth_getLogs` PoolManager Swap | pool lane | `ix/pool_lane.rs:1433` | address = PoolManager, topic0 = Swap | the piece covered by the Initialize read |
| `eth_getLogs` Uniswap V3 `Swap` | quote refresher | `ix/onchain_quotes.rs:79, 99` | topic0 `0xc42079f9...ca67`, no address (emitter then verified against the V3 factory) | 400-block window newest first, chunk = max range, stop after 200 swaps incl. one WETH/USDG |
| `eth_getBlockByNumber(n, false)` | `BlockTimes` | `ix/http_rpc.rs:792` | header only | one per distinct block lacking a cached time, 8 concurrent (`block_time.rs:51`) |
| `eth_getBlockByNumber(n, true)` | pool lane Swap path | `ix/http_rpc.rs:428` | full txs, for `tx.from` and time | one per block that has a v4 Swap, 8 concurrent (`pool_lane.rs:102`) |
| `eth_getTransactionReceipt` | pool lane per Initialize | `ix/http_rpc.rs:444`, `pool_lane.rs:1971-2000` | by tx hash | 8 concurrent; used to name the pool and find the deployer |
| `eth_call` | resolvers | `ix/http_rpc.rs:572` | see 3.7 | one call per field per token |
| `eth_subscribe logs` (curve topics) | socket | `ix/transport.rs:189`, `bin/evm_indexer.rs:643-682` | topics only, no address | one subscription |
| `eth_subscribe newHeads` | socket | `ix/transport.rs:235` | none | one frame per block (~10/s); only `number` and `timestamp` are read |
| `eth_subscribe logs` (Transfer) | socket | `ix/transport.rs:214` | `address: [newest <=200 tracked tokens]`, topic Transfer | resubscribed whenever the set changes |
| `alchemy_getAssetTransfers`, `eth_getBalance`, `eth_call balanceOf` | API only | `ix/http_rpc.rs:239, 282, 594` | | not an indexer call |

Not used anywhere: `eth_getBlockReceipts`, trace or debug methods, multicall. The docs say traces are deliberately not called and "many providers do not serve" them (`doc/st-indexerd-evm.md:2020-2024`). `txpool_*` returns -32601 on this chain (`doc/st-indexerd-evm.md:84-87`).

The 11 curve topics (one `eth_getLogs` OR-set and one socket subscription, built by `venues::curve_topics()`, `ix/venues/mod.rs:83-92`):

| Venue | Topic | Event | File:line |
|---|---|---|---|
| pons-v2 | `0xec36bf57...c455` | `CurveBuy` | `ix/venues/pons.rs:57` |
| pons-v2 | `0x8113d738...59df` | `CurveSell` | `pons.rs:60` |
| pons-v2 | `0x8d4aad49...9607` | `TokenLaunched` (factory only) | `pons.rs:48` |
| pons-v2 | `0x0a44ef75...c259` | `PoolGraduated` (factory only) | `pons.rs:51` |
| flap | `0x504e7f36...9603` | `TokenCreated` | `ix/venues/flap.rs:40` |
| flap | `0x3ceb902d...7a8c` | `TokenQuoteSet` | `flap.rs:42` |
| flap | `0xa800a203...8ff7` | `TokenBought` | `flap.rs:44` |
| flap | `0x03a4693e...861a` | `TokenSold` | `flap.rs:46` |
| flap | `0x6e4f4763...ff7d` | `LaunchedToDEX` | `flap.rs:48` |
| flap | `0xb4aa5d6b...b7bd` | `TaxCharged` | `flap.rs:50` |
| flap | `0x4c35e20d...742d` | `FlapTokenProgressChanged` | `flap.rs:52` |

Limits and budgets found in the code and docs:

- Rate limits: HTTP 429 or "rate limit" is `RateLimited`; "capacity limit" (monthly plan out) is also `RateLimited` and is not split (`ix/rpc.rs:204-236`). Retry policy: 4 attempts, transport base 150 ms + jitter up to 100 ms; throttle base 2 s + jitter up to 1 s, `Retry-After` wins, max wait 30 s (`ix/retry.rs:39-57`). A JSON-RPC error object is an answer and not retried (`ix/http_rpc.rs:26-43`).
- Credits: no credit counter or budget exists in code. Only knobs: `getlogs_max_range`, `METADATA_BATCH=64`, `CATCHUP_SPANS_PER_STEP=8`, `MAX_DIRECT_READS=12`, `MAX_NEW_POOLS_PER_REFRESH=24` (`onchain_quotes.rs:236, 246`), `ST_EVM_POOL_LANE_META_BUDGET=8`. "Free-tier RPC CAP (TRE-9049): Alchemy free refuses an eth_getLogs wider than 10 blocks" (`yaml:203-207`); "Remove it ... once the RPC plan is upgraded".
- Fallbacks: none for RPC. Block time falls back from newHeads cache to `eth_getBlockByNumber` (`bin/evm_indexer.rs:1281-1301`). USD: Coinbase spot is the fallback for ETH only (`quote_usd.rs:358-361`).

### 2.2 Head following, block time, "soft / safe / finalized"

- Head: `eth_blockNumber` once per main-loop iteration (`bin/evm_indexer.rs:927`). The WSS `newHeads` frames are NOT used as the head; they only fill the timestamp cache (`bin/evm_indexer.rs:1296-1299`, `ix/indexer.rs:1416`).
- Block time assumption: ~10 blocks per second. Measured 9.91 (`ix/indexer.rs:67`), 10.2 (`config.rs:131`), 9.76 and 9.86 (`doc/hood-v2-facts.md:F1`), 820,605 blocks/day (`pool_lane.rs:139`). "about 100 ms" (`onchain_quotes.rs:93`). Header timestamps are whole seconds, so about ten blocks share one timestamp; logs' own `blockTimestamp` is `0x0` (`doc/hood-v2-facts.md:F1`), so time always comes from a header.
- Confirmation depth in the running code: one constant, `safe_depth = 8` blocks (`config.rs:200`). "This is NOT inherited from an L1 number. Robinhood Chain runs a centralized first-come-first-served sequencer with no public mempool, so it has no competing forks; its reorg exposure is a sequencer restart or an L1 batch reorg, which is a different shape from L1 finality. The honest default is small, and the real value comes from measuring the observed reorg depth once detection is running." (`config.rs:83-91`). `next_scan_span` repeats it: "On an Orbit L2 with a centralised sequencer a reorg is rare, but 'rare' is not 'impossible'" (`ix/indexer.rs:435-438`).
- soft / safe / finalized in the running code: these terms do not exist. grep for `finalized`, `"safe"` tag, `confirm` finds nothing in `ix/` except unrelated words. There is no `eth_getBlockByNumber("safe"|"finalized")` call. The words appear only in the design doc: soft = newest from the sequencer, safe = posted to Ethereum in a batch (lags ~8 to 9.5 min), finalized = that batch final (~14 to 16 min) (`doc/hood-v2.md:15`, `:184-190`). `doc/hood-v2-facts.md:339` lists "Finality tags (`safe`, `finalized`) and reorg depth on this chain" as UNVERIFIED: "This lane did not test them."
- Chain facts the docs state: Arbitrum Orbit L2 settling to Ethereum, chainId 4663 (testnet 46630), ETH gas, centralized FCFS sequencer (`doc/st-indexerd-evm.md:8-10`); `web3_clientVersion` reports `nitro/v3.11.4-rc.3` (`:88`); the public node is not an archive node (state horizon 2 to 17 min, `doc/hood-v2-facts.md:F2`); `eth_getLogs` caps on the public RPC: one address and one topic value up to 10,000,000 blocks, address list up to 100,000 blocks, no address filter 30,000 blocks, 10,000 logs per call (`F2`). Those are public-RPC limits, not Alchemy's.

### 2.3 Reorg handling (what the running code does)

Detection:
- No parent-hash check, no `block_ledger`, no hash ring. `newHeads` carries `parentHash` but the classifier reads only `number` and `timestamp` (`ix/transport.rs:300-312`). `doc/st-indexerd-evm.md:69` says newHeads is "for block hashes / reorg detection": that is not what the code does. DISAGREEMENT, docs vs code.
- The only reorg signal consumed is the provider's `removed: true` flag on a socket log. `Indexer::observe` returns early for such a log (`ix/indexer.rs:1235-1237`), so a removed frame is ignored, not retracted. A walk never sets `removed`.
- `build_tombstone` exists (`ix/row.rs:185`) and is called only from tests (grep). No code writes `is_deleted = 1` for a trade. `trades.is_deleted` is always 0 on written rows (`row.rs:168-171`, `pool_lane.rs`).
- Socket timestamps: when a socket session ends, header timestamps within `safe_depth` of head are dropped from the cache and re-learned (`ix/indexer.rs:1405-1408`, `bin/evm_indexer.rs:786-801`).
- Re-walk depth: none. The walk stops 8 blocks below head and never re-reads below the watermark. Socket rows (written at head via the fast path, `commit_live_fast`, `ix/indexer.rs:3571`) can sit inside the 8-block unsafe zone and are never retracted if that block is replaced (INFERRED from the two facts above). A trade moved to a different block would also land as a new row because the sort key contains `block_number` (`mig/0051:278`, `ORDER BY (chain, token, block_number, tx_hash, log_index)`), leaving the old row (INFERRED).
- Tombstones for holder rows exist, but for eviction, not reorgs (4.2).
- What is rewritten after a reorg: nothing.
- The pool lane stores `block_hash` of the Initialize block on `pools.block_hash` "so PR5 can drop pools from a reorged block" (`ix/writer.rs:949-951`); PR5 is not present in code.

### 2.4 Cursors, watermarks, checkpoints

| Cursor | Where stored | Written by | Advanced when | Atomic with data? | Crash behaviour |
|---|---|---|---|---|---|
| `watermark.last_block` (forward walk) | CH `watermark`, `ReplacingMergeTree(updated_at) ORDER BY chain` (`mig/0051:293-308`) | `commit_watermark` `ix/writer.rs:2021-2076` via `commit_scan` `ix/indexer.rs:3987` | after `flush_for_scan` of the span AND the holder snapshot AND the dimension write; ceiling = `scanned_to` (`writer.rs:920`) | No transaction. Order is rows first, cursor last. | Resume at `last_block + 1`. Rows from the interrupted span may exist above the cursor; the insert-once set re-seeded from storage (`writer.rs:1352-1372`) stops a double insert. |
| `watermark.backfill_floor` | same row | `commit_backfill_floor` `writer.rs:1998` | each backfill span after `commit_live` | no | Read-modify-write path carries the other fields (`writer.rs:1989-2013`). `0` means "never ran", not "reached 0" (`bin/evm_indexer.rs:364-374`). OFF in yaml. |
| `watermark.heal_from / heal_to` | same row | `commit_watermark(..., None)` always | never non-zero | n/a | Always `(0,0)`. The heal range is vestigial: the docs say heal walks "turned out to be unnecessary rather than unbuilt" (`doc/st-indexerd-evm.md:649-652`). |
| `lane_cursors` `v4` (pool tail) | CH `lane_cursors` `ReplacingMergeTree(updated_at)` (`mig/0193:64-76`) | `write_lane_cursor` `writer.rs:2157` | after pools and swap rows acked | no | Reads same range again; stored trade keys deduped (`pool_lane.rs:2358`). First boot writes the cursor at once (`pool_lane.rs:1789`). |
| `lane_cursors` `v4_pools_walk` | same | same | after each Initialize walk chunk | no | One-off walk from `ST_EVM_POOL_LANE_WALK_FROM` (0) to the tail cursor at first boot. |
| `lane_cursors` `v4_names_backfill` | same | same | after each naming chunk | no | Re-reads the last 7 days (`DEFAULT_NAME_BACKFILL_DAYS`) of Initialize logs below the boot tail to name pools and register launches. |
| `image_mirror` rows | CH | recorder | after each landed PUT | no | A restart reads them back and does not PUT again. |
| Holder ledger frontier (`covered`) | RAM only | `HolderLedger::fold` | after a Transfer walk succeeds | n/a | Lost on restart: the ledger is rebuilt by catch-up (6.3). Deliberately never seeded from storage (`bin/evm_indexer.rs:519-533`). |

Cold start: `watermark` absent: begin `head - ST_EVM_COLD_LOOKBACK` (20,000 blocks, ~34 min) (`bin/evm_indexer.rs:361-362`). The pool lane cold start begins at `head - safe_depth` for the tail and at block 0 for the one-off Initialize walk (`pool_lane.rs:92, 232-236`).

### 2.5 The commit path and the three holds

`commit_scan(scanned_to)` (`ix/indexer.rs:3858-4004`), in order:

1. If the media read-back has not succeeded: return held, stage nothing (`:3872-3881`).
2. `build_rows` (resolve held trades, fetch missing block times, build rows, stage, publish) (`:3883`).
3. `finalize_bundles(scanned_to)` judges bundler blocks (`:3888`).
4. If `holders_dirty`: `write_holders()` (holders, then summary, then cohorts); failure only withholds the watermark (`:3915-3928`).
5. `write_token_dimension()` (changed `tokens` rows) (`:3929`).
6. `flush_for_scan(scanned_to)` (one INSERT of all pending trades) (`:3955`).
7. If the holder write failed: return `held_for_holders` (`:3963-3972`).
8. `watermark_for(scanned_to, lowest_unresolved)`: a block whose header never resolved caps the watermark below itself (`ix/indexer.rs:471-479`).
9. `commit_watermark`, `forget_inserted_below(mark)` (`:3987-3991`).

The caller backs off `poll` (2 s) on holds or errors (`bin/evm_indexer.rs:990-1045`). An unresolvable header wedges the lane loudly instead of losing trades (`ix/indexer.rs:3196-3224`, `doc/st-indexerd-evm.md:1593-1603`).

### 2.6 Backfill and history

- Direction: forward walk from the watermark; separate backward walk from `backfill_cursor` down to `backfill_target = start_block or head - backfill_depth` (`bin/evm_indexer.rs:366-374`). Not per token: global, curve topics only, no address filter. It folds no transfers (a running sum cannot take older transfers under newer ones, `:1129-1135`).
- History per token for holders is rebuilt FORWARD from the token's launch by the catch-up (4.2).
- Pool history: one-off Initialize walk from block 0 (`pool_lane.rs:92`), and a 7-day naming backfill. Swap history before the lane's first boot cursor (`head - safe_depth`) is not read by any code (the tail starts at the safe head, `tail_start`, `pool_lane.rs:232-236`; the walk reads Initialize logs only).
- `backfill_floor` means: the lowest block the backward walk has fully read, durable, so a restart resumes. Per-chain, not per-token. Used by the API's `/status` verdict as `have_from` (`ix/indexer.rs:581-585`, `1094-1105`).
- Backfill is OFF on yaml (`ST_EVM_BACKFILL=0`). Consequence (INFERRED): history below the cold-start floor is not being extended; history that exists is what earlier runs left. The factory deploy block is 26,841,846 (`doc/hood-v2-facts.md:F3`, "A full backfill must start at 26841846"); head was ~118.3M on 2026-11-19 (`doc/st-evm-core.md` Flap section; `pool_lane.rs:139`: 820,605 blocks per day measured). The code comment prices two months of history at about 106,000 `eth_getLogs` calls at span 500 (`bin/evm_indexer.rs:275-281`); at the manifest's span of 10 the same walk would be about 5.3 million calls (INFERRED arithmetic: 52.9M blocks / 10).

### 2.7 Gap and heal logic, restart behaviour

- There is no heal walk. Completeness comes from the walk, because "the watermark moves only on the walk" (`bin/evm_indexer.rs:34-37`). Socket outage costs latency. `doc/st-indexerd-evm.md:1511-1560`.
- Restart: reads watermark and backfill floor; picks a new writer epoch; seeds the insert-once set from `trades` above the watermark; seeds up to 5,000 newest launches; reads back media, quote assets, wallet cohorts, coverage, image-mirror markers. Registry knowledge before the seed is gone; a trade on an unknown curve asks storage per curve (`look_up_unknown_curves`, `ix/indexer.rs:3089`). Holder coverage is zero until the catch-up replays (6.3).
- A graduation event for a token not in the registry is dropped (`registry.on_graduated` returns false, `ix/registry.rs:240-250`; `ix/indexer.rs:1293-1296` counts it anyway). INFERRED: a token older than the newest 5,000 seeded launches that is not adopted from storage first (it is adopted only when a trade names its curve, `:3089`) can graduate without the `tokens.graduated` flag being set.

### 2.8 Writer epochs and `ver`

- `ver = (writer_epoch << 40) | seq`; epoch 24 bits, seq 40 bits (`ix/ver.rs:33-65`). `ver = 0` is refused (CHECK `ver_stamped`).
- Epoch chosen at boot: `max(minutes_since_2026-01-01, highest stored ver epoch + 1)` (`ix/ver.rs:90-100`, `bin/evm_indexer.rs:170-174, 339-353`). Highest ver read with `SELECT max(v) FROM (SELECT max(ver) ... tokens UNION ALL ... trades)` (5.2, Q9).
- Four independent sequencers in one process, all on that epoch, each starting at `seq=0`: `seq` (trades, `ix/indexer.rs:679`), `token_seq` (tokens and quote_assets, `:689`), `holder_seq` (holders, token_holders, wallet_cohorts, `:726`). Per-process, created once at construction (`:920-935`). They share the epoch, so cross-table comparison of `ver` is meaningless.
- The pool lane does NOT use this: its `ver` is `now_ver()`, milliseconds since 1970, and its `writer_epoch` column is its start time in ms (`pool_lane.rs:1743`, `now_ver` at `:1360`). Unpacked, that is epoch 1, "below every main-lane version, so a row the main lane writes for the same token always wins the merge" (`pool_lane.rs:1060-1064`). Rows written by the pool lane to `tokens` therefore lose to any main-lane row for the same token.
- Consequence for dedup: `trades` is `ReplacingMergeTree(ver)`; the same log re-inserted would win by higher `ver`; the writer's insert-once set exists because candle MVs fold every insert (2.9).

### 2.9 Idempotency model (dedup)

- Insert-once set `inserted: BTreeSet<(block_number, log_index)>` in the main writer (`ix/writer.rs:1174`). `stage()` refuses a key already inserted or pending (`:1297-1319`). Keys below the durable watermark are pruned (`:1338`). Boot re-seed: `SELECT block_number, log_index FROM trades WHERE chain = ? AND block_number > ?` (Q1). Reason stated in the code: "the candle materialized views ... fold every insert block", so a second copy double-counts candles and trader rollups (`:1156-1170`).
- The key `(block_number, log_index)` omits `tx_hash`. Unique per chain by definition of a log index within a block (`doc/hood-v2-facts.md:F1`).
- Pool lane: dedups primary rows against storage by `(tx_hash, log_index)` in the block range of each tail piece before inserting (`pool_lane.rs:2337-2366`, Q19), because it shares `trades` with the main writer and the RAM sets cannot see each other (`writer.rs:2196-2200`).
- Dimension rows: an in-RAM digest of every field but `ver` suppresses unchanged rewrites (`ix/indexer.rs:355-388, 3824-3828`). Measured reason: "about 1,400 tokens inserts per five minutes of about 1,800 rows each, some 8,400 rows a second" before the digest (`:3814-3823`).
- Inserts are plain synchronous HTTP INSERTs (no `async_insert`, grep). The `clickhouse` client call returns after the server ack.

---

## 3. Decoding: venues, events and facts

### 3.1 Which venues are decoded and which are only named

`st_evm_core::launchpads` is a name table: 63 slugs in `LAUNCHPADS` (`core/launchpads.rs:166-345`) and 46 identifier rows in `IDENTIFIERS` (`:359-~830`), each address tagged hook, factory, launcher or locker. Used to name pools from a hook or the creating tx. `core/launchpads.rs:11-14` says `classify_v4_launch` is "not called yet" by the pool lane, but `pool_lane.rs:494-509 (name_pool)` does call `launchpads::classify_v4_launch`. DISAGREEMENT, comment stale.

What the indexer actually decodes into rows:

| Venue (slug) | Contract(s) | Kind | Decoder | Rows produced |
|---|---|---|---|---|
| `pons-v2` curve | Factory `0x7ed598bcef8bd9edd8c97a195c6d13f40801ec7e` (launch, graduation); per-token curve contracts (trades), emitter not verified as source | OwnCurve (`core/launchpads.rs` row L9 36) | `ix/venues/pons.rs` | `trades`, `tokens` |
| `flap` | Portal `0x26605f322f7ff986f381bb9a6e3f5dab0beaeb09` | OwnCurve | `ix/venues/flap.rs` over `core/abi/flap.rs` | `trades`, `tokens`, progress on `tokens` |
| Any Uniswap v4 pool on PoolManager (incl. graduated Pons V2 behind MemeHook `0xe5e702641ea86f4ae6cc3cdaed2b886f976be044`, Doppler, Long.xyz, Pools Instant, Pools CCA, bare Uniswap) | `POOL_MANAGER` (`core/registry.rs`) | v4 | `ix/venues/uniswap_v4.rs` run by `ix/pool_lane.rs` | `pools`, `trades` (primary), `trades_secondary`, `tokens` (first-sighting and launch rows) |
| Uniswap V3 pools | V3 factory `0x1f7d7550b1b028f7571e69a784071f0205fd2efa` | v3 | `ix/onchain_quotes.rs` (swap `sqrtPriceX96` only, for USD) | none stored |

Named but NOT decoded by the indexer (no trades, no launches stored from them except via the generic v4 path): Pons V1 (locker row only), Noxa, Bow, StonkLauncher, StonkBrokers (decoder exists in `core/abi/stonkbrokers.rs`, not wired), Doppler (Airlock `Create` decoder in `core/abi/doppler.rs`, used for naming only), Long.xyz (the `LaunchCreated` decoder is used only to read the creator, `pool_lane.rs:512-526 (long_xyz_creator)`), Pair, Letscash, Lunch, Bags, Bankr, Clanker, Klik, Dyor, Based.bid, Coinbarrel, Hood, Robinfun, Black Market, Goo, Standard Reserve, Pangea, Up, Ramses, PancakeSwap, and every "Unknown" label. Uniswap V2 pairs (Flap's graduated pair) are not decoded (`abi::uniswap_v2` unused).

Full launchpad table entries (slug, kind, status) are in `core/launchpads.rs:166-345`; identifier addresses are in `:359-~830`; the v4 launch classifier is `classify_v4_launch` at `:837`. They are not duplicated here. Only Pons V2 and Flap have both a launch detector and a trade decoder in the indexer.

### 3.2 Pons V2 curve (venue `pons-v2`)

Events decoded (`ix/venues/pons.rs`):

| Event | topic0 | Emitter check | Indexed | Non-indexed words | Source |
|---|---|---|---|---|---|
| `TokenLaunched(address indexed token, address indexed curve, address indexed deployer, address pairToken, uint256 launchConfigId, uint256 graduationThreshold)` | `0x8d4aad49...9607` | must equal factory `0x7ed598...ec7e` (`:205-212`) | token, curve, deployer | w0 pairToken, w1 launchConfigId, w2 graduationThreshold (`:310-321`) | Factory is source-verified on Blockscout (`:15-21`) |
| `PoolGraduated(address indexed token, uint256 positionId, uint256 tokenAmount, uint256 pairTokenAmount)` | `0x0a44ef75...c259` | factory only | token | positionId, tokenAmount, pairTokenAmount (`:323-330`) | |
| `CurveBuy(address payer, address recipient, uint256 quoteIn, uint256 tokensOut, uint256 fee, uint256 w3)` | `0xec36bf57...c455` | NONE (any emitter), then trade is held until its curve resolves to a launch | 2 indexed addresses | exactly 4 words, else rejected (`:339-348`) | Curve is NOT source-verified; word meanings inferred (`:15-21`) |
| `CurveSell(address seller, address recipient, uint256 tokensIn, uint256 quoteOut, uint256 fee, uint256 w3)` | `0x8113d738...59df` | NONE | 2 indexed | exactly 4 words | same |

Fields and derivations:

- `side`: from topic0 (buy or sell).
- `quote_amount_raw`, `token_amount_raw`: buy `(w0, w1)`, sell `(w1, w0)` (`:372-376`). Raw `u128`, rejected not clamped.
- `fee_raw` = w2, kept only if `fee <= quote_amount_raw` (else zeroed and `fee_known = 0`) (`ix/row.rs:146-159`). The fee is "NOT a fixed 1%": 100 bps on 3,911 of 4,101 buys, also 119, 718 and 9,700 to 9,900 bps (`pons.rs:109-120`); `doc/hood-v2-facts.md:F6` says the snipe tax is included in `fee`.
- w3 is stored nowhere. Two docs disagree on what it is: `pons.rs:361` and the struct call it "trailing_word, meaning not established"; `doc/st-indexerd-evm.md:~215` ("Pons V2 curve decoder") names it `creatorTax` and shows it as 1.5% to 2% of the quote leg. DISAGREEMENT. The indexer drops it either way.
- Gross vs net: `doc/hood-v2-facts.md:F5` rule is gross = net + fee + tax, buy `quoteIn` is gross, sell `quoteOut` is NET. The Pons path stores `quote_gross = w0` for a buy and `quote_gross = w1 = quoteOut` for a sell, with no reconstruction (`pons.rs:289-308`; compare Flap which reconstructs the sell gross). So Pons `quote_amount_raw` is gross on buys and net on sells (INFERRED from F5 and the code).
- `trader`: the FIRST INDEXED ADDRESS of the curve log (`payer` on a buy, `seller` on a sell) (`pons.rs:354-358`; `ix/indexer.rs:296 trader: &p.trade.payer`). The second indexed address (`recipient`) is decoded and dropped (`pons.rs:292-295`, never stored). It is NOT `tx.from`. For router and forwarder trades the buyer topic is the contract: `doc/hood-v2-facts.md:F10` shows `CurveBuy.buyer == forwarder` and `recipient == tx.from` in 6 of 6 forwarder launches; its glossary says "The curve sees the router as the buyer" (`hood-v2-facts.md` glossary, row "router"). The curve's `payer == recipient` holds for 3,636 of 4,101 sampled logs (`pons.rs` golden test comment). So for roughly 11% of curve trades (and for every forwarder or router trade) `trades.trader` is a contract, not the person (INFERRED from those numbers).
- `pool` = the curve address (the log emitter) (`ix/indexer.rs:299`).
- `token`: from the registry via the curve index, never from the log. A trade whose curve is unknown is held `ORPHAN_RETAIN_CYCLES = 3` full cycles, asking storage by curve first (`ix/indexer.rs:232, 3089-3131`), then dropped and counted as `orphans_dropped`. Never written under a guessed token.
- Quote asset: the launch's `pairToken` (zero address = native ETH). Not named in the trade. 44.1% of trades are native, 30.5% quoted in USDG, NVDA or SPCX (`ix/row.rs:25-31, 129-132`); 57 distinct quote assets measured (`quote_usd.rs:4-10`).
- Quote decimals: `18` for the zero address (`ix/indexer.rs:2928`), else `eth_call decimals()` on the quote asset (`:2931`). Unknown stays unknown with `quote_decimals_known = 0`.
- Token decimals: `eth_call decimals()` (`0x313ce567`) on the token (`http_rpc.rs:655`), per token, once, retried while unknown. Never assumed 18 (`ix/price.rs` header, "no DEFAULT_EVM_DECIMALS"). Unknown means the row has `decimals_known = 0` and is unpriceable and excluded from the candle and trader MVs.
- Price: not stored on the trade. `price_quote = (quote_raw / token_raw) * 10^(token_dec - quote_dec)` computed in the MV (`mig/0059`) and at push time (`ix/price.rs:80-97`).
- Market cap, progress, graduation threshold: `tokens.graduation_threshold` = raw quote units from `TokenLaunched.graduationThreshold`. `total_supply` from `eth_call totalSupply()` (`0x18160ddd`). `curve_price_quote` from `eth_call getReserves()` (`0x0902f1ac`) once per token (`ix/indexer.rs:2986-3015`, `ix/curve.rs`). Market cap and progress percentage are computed at READ time; progress is "approximate" (`doc/st-indexerd-evm.md:859-870`).
- Graduation: `PoolGraduated` only sets `tokens.graduated = 1` on a registry token (`registry.rs:240-248`). `graduated_block` and `position_id` are written as `0` by every writer (`ix/indexer.rs:3808-3809`, `bin/evm_probe.rs:778-779`, `pool_lane.rs:653-654, 1096-1097`, `indexer/pool_launch.rs:299-300`). The graduation block, time and position id are not stored anywhere. Consumer hazard: `st-api` reads `argMax(graduated_block, ver) > 0 AS graduated` (`crates/st-api/src/hood/adapters.rs:42-46`), which can never be true for rows from this indexer (INFERRED).

### 3.3 Flap (venue `flap`)

Decoder `core/abi/flap.rs`, translated by `ix/venues/flap.rs:76-135`. Only the Portal emitter is accepted (`:79-81`).

| Event | Layout | Output |
|---|---|---|
| `TokenCreated(uint256 ts, address creator, uint256 nonce, address token, string name, string symbol, string meta)` | 1 topic, head words + string tails | `LaunchHeader` (token). `creator` is the Portal's caller, a `...6666` router on every observed launch, so `deployer = None` (`flap.rs:17-19, 104-110`). name, symbol, meta are decoded by core and not stored. |
| `TokenQuoteSet(address token, address quoteToken)` | 2 words | `LaunchQuote`. Joined to the header by `(tx, token)` and log order into a `LaunchEvent` (`ix/venues/curve.rs:240-262`); an unpaired half is counted `launch_halves_unpaired`. |
| `TokenBought` / `TokenSold(uint256 ts, address token, address trader, uint256 tokenAmount, uint256 quoteAmount, uint256 fee, uint256 postPrice)` | 7 words, 1 topic | trade: token, `payer = recipient = trader` word, `quote` as gross (buy) or net (sell), tokenAmount, fee. `postPrice` and `ts` are dropped. |
| `TaxCharged(address indexed token, uint256 amount)` (name is ours) | 2 topics, 1 word | `TradeTax`, joined to the next trade of the same tx and token (`curve.rs:271-319`). |
| `FlapTokenProgressChanged(address token, uint256 newProgress)` | 2 words | `ProgressEvent`, stored as `progress_bps` (0 to 10,000, 1e18 = 100%) with its `(block, log_index)` (`registry.rs:253-265`, `writer.rs:240-245`). |
| `LaunchedToDEX(address token, address pool, uint256 amount, uint256 eth)` | 4 words | `GraduationEvent` (flag only; pool and amounts dropped). |
| `FlapTokenCirculatingSupplyChanged` | | not followed (`flap.rs:55-57`). |

Facts:

- `trader` is the Portal's event word, "On router trades this is the router, not the EOA" (`core/abi/flap.rs:101-102`). No `tx.from` lookup. `recipient` is set equal to it.
- Tax join: none before the trade means tax 0; exactly one means that amount; more than one means ambiguous and the trade is dropped on a sell and unknown on a buy (`curve.rs:285-319`). Counted as `tax_join_dropped`. Sell gross = `net + fee + tax` with checked arithmetic.
- `quote_net` and `tax` are computed in memory and not stored. Only `quote_gross` is stored as `quote_amount_raw`.
- Fee: `floor(quote/100)` on buys, i.e. 1% (`doc/st-evm-core.md` proof table). Taxes 1% to 10% of gross, 9% on 718 of 751 buys.
- `pool` = the emitting Portal address (`indexer.rs:299`). All Flap trades have the same `pool`.
- `graduation_target`: not in any log the lane reads, stored as `graduation_threshold = 0` with `progress_kind = quote_threshold` (`writer.rs:290-296`). Progress comes from the venue's progress event.
- Deployer: unknown; `tokens.deployer = ''`. No dev, insider or sniper figures can be computed (`publisher.rs:376 cohort_figures_known`).
- Quote asset from `TokenQuoteSet` (zero on 618 of 622 launches).
- Flap token holder exclusions: the Portal is treated as the "curve" for dev-sale logic via `token_inventory` (`ix/indexer.rs:1277-1282, 1350-1354`).

### 3.4 Uniswap v4 (every pool, venue named per pool)

Decoder `ix/venues/uniswap_v4.rs`, emitter must be the PoolManager (`uniswap_v4.rs:190-204`).

| Event | Fields kept in memory | Row |
|---|---|---|
| `Initialize(bytes32 indexed id, address indexed currency0, address indexed currency1, uint24 fee, int24 tickSpacing, address hooks, uint160 sqrtPriceX96, int24 tick)` (`:206-237`) | pool_id (recomputed keccak of the PoolKey and rejected if different, `:223-230`), key, sqrt price, tick | `pools` row |
| `Swap(bytes32 indexed id, address indexed sender, int128 amount0, int128 amount1, uint160 sqrtPriceX96, uint128 liquidity, int24 tick, uint24 fee)` (`:239-256`) | all | `trades` or `trades_secondary` row |

`pools` columns written (`writer.rs:934-957`): chain, pool_id, kind `v4`, token (the non-quote side when exactly one side is a verified quote, else empty), currency0, currency1, fee, tick_spacing, hooks, sqrt_price_x96 (decimal string), tick, init_block, init_tx, init_time, block_hash, ver, is_deleted, venue (named, see below).

Swap row derivation (`pool_lane.rs:898-1005`):

- Which side is the quote: by ADDRESS membership in `verified_quotes.rs` (`uniswap_v4.rs:261-273`). Exactly one verified quote: token is the other side; neither or both: no token can be named.
- `side`: the swapper's deltas, `d_token > 0 && d_quote < 0` is buy, reverse is sell, anything else is an error (`uniswap_v4.rs:276-286`). Amounts are `abs(int128 delta)` as `u128`.
- `trader` = `tx.from`, read from `eth_getBlockByNumber(block, true)` (`pool_lane.rs:2298`). The Swap `sender` is a router ("0 of 30 matched tx.from on chain", `uniswap_v4.rs:30-31`) and is dropped.
- `pool` = the pool id (`bytes32` as `0x` hex).
- Quote pinning: one quote per token, pinned on first sight, RAM only (`pool_lane.rs:831-837`); a restart can re-pin to another pool. The pinned quote's swaps go to `trades`; other quotes to `trades_secondary` with reason `other_quote`; no verified quote `no_quote`; both `two_quotes` (`writer.rs:1054-1070`). For a secondary row with no quote, the token columns hold currency0 and the quote columns hold currency1, "in PoolKey order" (`pool_lane.rs:~870-880`).
- Fee: `fee_raw = 0`, `fee_known = 0` for every v4 row, although `swap.fee` (the LP fee) is decoded (`pool_lane.rs:985-986`). Hook fees (e.g. MemeHook 1% of output) are not read.
- Decimals: `token_decimals = 0`, `decimals_known = 0` on every v4 trade row. `quote_decimals = 18, known` only for native ETH, else `0, 0` (`pool_lane.rs:~970-991`). The code states the consequence: "keeps these rows out of every fold (`0059`)" (`pool_lane.rs:~870-880`). Together with the MV filters `decimals_known = 1 AND quote_decimals_known = 1` (`mig/0059`, `mig/0063`) this means v4 primary rows never reach `candles_1s`, `candles_1m` or `trader_daily` (INFERRED, direct reading of both). Token decimals ARE resolved for the matching `tokens` row (PR7, `pool_lane.rs:2400-2480`), just not copied onto trade rows.
- `value_usd_e6 = 0, quote_usd_e6 = 0, quote_usd_source = ''` (`pool_lane.rs:992-994`).
- Dropped: `sqrtPriceX96`, `liquidity`, `tick`, `fee` of each swap; Swap `sender`; hook deltas.
- `venue` of a primary row: `launchpads::by_hook`, else `uniswap` for a hookless pool, else `unknown` (`pool_lane.rs:861-871`); for a pool named at creation by `classify_v4_launch` it is that slug (`PoolBook::venue_of`). Secondary rows carry `uniswap_v4` (`uniswap_v4.rs:~40`, `pool_lane.rs:~955`).
- Launch registration from a pool: a pool whose creating tx minted the token (a `Transfer` from the zero address emitted by the token, `pool_lane.rs:529-536`) and whose venue is a launchpad that is not a shared DEX (`:542-544`) registers a `tokens` row with `launchpad = venue`, `launch_block = Initialize block`, deployer proven only for Long.xyz via `LaunchCreated.creator` ("Doppler: `tx.from` is a bundler or router in 34 of 46 launches" so left empty, `pool_lane.rs:155-165`), `progress_kind = none` (`:614-659`).
- First-sighting row (PR7): any token seen trading on its pinned quote without a `tokens` row gets one with `launch_block` = first swap block seen. `curve` and `deployer` empty (`pool_lane.rs:1065-1100`).

### 3.5 Facts produced, summary table

| Fact | Row table | Fields written |
|---|---|---|
| Trade | `trades` | `chain, block_time (ms), block_number, tx_hash, log_index, token, trader, pool, side, quote_amount_raw (u128), token_amount_raw (u128), fee_raw, fee_known, quote_token, quote_decimals, quote_decimals_known, token_decimals, decimals_known, value_usd_e6, quote_usd_e6, quote_usd_source, venue, ver, is_deleted, writer_epoch` (`writer.rs:46-73`) |
| Secondary trade | `trades_secondary` | all trade columns plus `pool_id`, `reason` (`writer.rs:1086-1116`) |
| Token (launch / dimension) | `tokens` | `chain, token, curve, deployer, name, symbol, image_uri, description, socials[], socials_known, total_supply, supply_known, quote_token, quote_decimals(+known), token_decimals(+known), graduation_threshold, curve_price_quote, curve_price_known, launch_block, launch_time, graduated, graduated_block, position_id, ver, is_deleted, writer_epoch, launchpad, progress_kind, graduation_target_raw, progress_bps, progress_block, progress_log_index` (`writer.rs:327-366`) |
| Pool | `pools` | see 3.4 |
| Holder balance (top N) | `holders` | `chain, token, holder, balance_raw, rank, ver, is_deleted, writer_epoch` (`writer.rs:439-448`) |
| Holder summary | `token_holders` | `holder_count, top10_raw, top10_holders, supply_raw, insider_count, insider_raw, sniper_count, sniper_raw, bundler_count, bundler_raw, ledger_complete, incomplete_reason, walked_floor, ver, is_deleted, writer_epoch` (`writer.rs:452-478`) |
| Wallet cohort | `wallet_cohorts` | `chain, token, wallet, is_sniper, is_bundler, is_insider, is_dev, ver, is_deleted, writer_epoch` (`writer.rs:484-495`) |
| Quote asset | `quote_assets` | `chain, address, symbol, name, decimals, decimals_known, ver, is_deleted` (`writer.rs:417-426`) |
| CDN marker | `image_mirror` | `chain, token, key, content_type, bytes, mirrored_at, ver, source_uri` (`writer.rs:512-528`) |
| Cursors | `watermark`, `lane_cursors` | see 2.4 |

Not produced as a stored fact: transfers (kept in RAM, only the balance result is stored), liquidity add/remove, LP positions, fees as separate events, pool state over time, graduation block or amounts, deployer funding, creator tax, snipe tax as separate event, pool swap fee, `HookFeeCollected`, `LaunchSwept`, `SnipeTaxCharged`, `CurveCompleted`, `CurveBuyRefunded`, `PoolRegistered`. Several of these are listed as known chain events in `doc/hood-v2-facts.md:F13` and are not followed by the topic list.

### 3.6 Market cap, progress, graduation threshold (what is stored vs derived at read)

| Quantity | Stored by indexer | Derived at read |
|---|---|---|
| `graduation_threshold` | raw quote units (Pons) or 0 (Flap, v4) | `% = reserves or quote ... / threshold` (API) |
| `progress` | Flap: `progress_bps` + position; Pons: none (derived from threshold) | API `progress_approx`, named approximate (`doc/st-indexerd-evm.md:859-870`) |
| `total_supply` | raw `u128` + known flag | market cap = price * supply / 10^dec |
| `curve_price_quote` | spot from `getReserves` in displayed quote units, once per token | floor under last-trade price |
| USD | never stored (always 0) | `quote_usd.rs` at read and push |

### 3.7 What logs alone cannot say, and where it is fetched

| Needed fact | Source | Where |
|---|---|---|
| Block timestamp | `newHeads` frame, else `eth_getBlockByNumber(false)`; log `blockTimestamp` is 0 | `ix/block_time.rs`, `indexer.rs:1416` |
| `tx.from` (v4 trader) | `eth_getBlockByNumber(true)` | `pool_lane.rs:2298`; NOT fetched for Pons or Flap |
| Token decimals, quote decimals | `eth_call decimals()` | `indexer.rs:2923-2932`; v4: `pool_lane.rs:1448` |
| name, symbol | `eth_call name()` (`0x06fdde03`), `symbol()` (`0x95d89b41`), sanitised, 64-char cap | `http_rpc.rs:678-703, 826` |
| totalSupply | `eth_call 0x18160ddd` | `indexer.rs:2961` |
| Curve reserves/price | `eth_call 0x0902f1ac` | `http_rpc.rs:611` |
| Image URI, description, socials | Pons-only `eth_call` selectors `0xfb7f21eb`, `0x7284e416`, `0x53cd512a` (names unknown, found from bytecode) | `http_rpc.rs:705-778` |
| Pool name / launcher / deployer | receipt of the Initialize tx | `pool_lane.rs:1971-2020` |
| Deployer's native funding | `alchemy_getAssetTransfers` (native sends emit no log) | API only |
| Native balances, ERC-20 `balanceOf` | `eth_getBalance`, `eth_call` batch | API only |
| USD prices | Coinbase ETH spot, V3 pool mid price, USDG peg | `quote_usd.rs`, `onchain_quotes.rs` |
| Anyone who funded a wallet | not knowable from logs; not computed | `doc/st-indexerd-evm.md:2012-2024` |

---

## 4. Derived state and background jobs

For each: trigger, cadence, inputs, outputs, cost drivers, consumer.

### 4.1 Token dimension (`tokens` rewrite)

- Trigger and cadence: `write_token_dimension` in every `commit_scan` (each walk step) and every `commit_live` (idle tick) (`ix/indexer.rs:3583, 3929, 4026`). Not on the socket fast path (`:3571-3577`).
- Inputs: registry (launch, graduation, decimals, name, symbol, supply, curve price, media, progress), stored media (so a restart cannot blank images, `:3747-3781`), block times.
- Output: one `tokens` row per CHANGED registry token (digest compare), `ver` from `token_seq`. A Flap row is written "tagged" with launchpad `flap` and progress (`:3600-3625`); everything else goes untagged with launchpad derived from the curve (`writer.rs:316-322`: a curve row is `pons-v2`).
- Hold: refuses entirely until the media read-back has succeeded (`:3593`).
- Cost: many rows early in a process life, near zero in steady state; Flap tokens read the stored progress per token before the first write (`:3608-3614`, Q7).
- Consumer: API `/pulse`, `/board`, `/tokens/{t}`, `/terminal/{t}/overview`, search, dev-tokens (`read.rs` fns `pulse_sql_with`, `board_sql_for`, `token`, `search_sql`, `dev_tokens`, `token_facts`); `st-api` trade guards (`crates/st-api/src/hood/adapters.rs:36-52`); the indexer's own boot seed.

### 4.2 Holder ledger, top-10 %, dev holdings

- What it computes: per-wallet balances by REPLAYING ERC-20 `Transfer` logs from the token's launch block, in RAM (`ix/holder_ledger.rs`). Not `balanceOf` (the API uses `balanceOf` for a single wallet only, not the indexer). Zero address is never a holder; mint = from zero, burn = to zero (`holder_ledger.rs:56-62`).
- Scope: ONLY tracked tokens: the newest `holder_max_tokens` (500) by launch block, then up to `holder_wanted_max` (500) "wanted" tokens appended (`ix/indexer.rs:1455-1487`). Ties broken by address. Everything else has no ledger and every figure is withheld ("A token outside the set is not approximated", `config.rs:96-107`). Wanted means served by the API in the last 1,800 s (`wanted.rs:1-76`). Tokens must be in the registry or a seeded `launch_block` map to be tracked. Live subscription names the newest 200.
- Completeness: a ledger is vouched for only if every block from the launch (where the mint is) to now was walked FOR THAT TOKEN, and arithmetic never contradicts (`holder_ledger.rs:5-55, 140-176`). Reasons stored: 1 history not walked, 2 arithmetic contradiction, 3 overflow. After a restart nothing is publishable until the catch-up re-replays (coverage is never seeded from storage, `bin/evm_indexer.rs:519-533`).
- Cadence and cost: Transfer walk per walk step with `ceil(tracked/100)` address chunks (up to ~10 calls per span on 1,000 tokens), plus catch-up steps every 4th walk (8 spans max each), plus the live Transfer subscription for the newest 200. `MAX_TRANSFER_BACKLOG_SPANS = 20`.
- Snapshot writes: `build_holder_rows` (`indexer.rs:2183-2481`) emits, for EVERY token in the ledger, up to `holder_top_n` (100) holder rows, the deployer row at rank 0 if ever held, tombstones for wallets that left the top N, and one summary row. It is written whenever `holders_dirty`, at each `commit_scan` (so potentially once per walk step). The code itself says "the snapshot is the most expensive persistence this loop does: every tracked token, not only the one that moved" (`bin/evm_indexer.rs:978-984`). Order: holders, then summary, then cohorts; the summary is minted last so its `ver` outranks its holders' (`indexer.rs:2427-2432`).
- Retirement: a token evicted from the tracked set gets all its holder rows tombstoned and a summary row with `ledger_complete = 0, incomplete_reason = 1` (`indexer.rs:2192-2267`).
- `top10_raw/top10_holders`: sum of the 10 largest balances excluding pool holders (`PoolManager`, hooks, the Flap Portal, `pool_not_holders`) (`indexer.rs:2309-2321`); `holder_count` excludes those too.
- Dev holdings: the deployer's balance, stored as `holders` rank 0 whenever they hold now or ever held (`indexer.rs:2378-2404`). Deployer comes from `TokenLaunched.deployer` (Pons only with a known deployer).
- Live overlay: socket Transfers for blocks the walk has not folded yet are applied as an OVERLAY on top of the ledger for the stored and pushed figures and dropped as the walk covers the block (`indexer.rs:1637-1900`). `removed` frames take an overlay entry back.
- Consumer: API `/pulse` (holders, top10_pct, dev_pct, `cohort_reason`), `/terminal/{t}/holders`, `/terminal/{t}/status`, top traders (wallet_cohorts join) (`read.rs` fns `holders`, `pulse_sql_with`, CTE `WALLET_COHORTS_CTE` `read.rs:105`); the push `cohort_update` frames (`publisher.rs:709`). Holders from `stored_holder_sets_sql` are read back by the catch-up (`catch_up.rs:418`).

### 4.3 Cohorts: snipers, bundlers, insiders, dev

All are Pons-only in practice (`publisher.cohort_figures_known`, `publisher.rs:376`; `doc/st-indexerd-evm.md:2031-2075`: "KNOWN only for a `pons-v2` token with a deployer"). Flap and v4 tokens read NULL.

| Cohort | Rule | Code | Ported from Solana? |
|---|---|---|---|
| Sniper | wallet whose buy lands in `[launch_block, launch_block + 20]` and is not the deployer; set only grows | `is_snipe` `indexer.rs:178-180`, recorded in `build_rows_with` `:3230-3255` | Rule ported, window re-expressed by time: Solana `COHORT_SNIPER_SLOTS = 5` slots (~2 s) became 20 blocks (~2 s at 10.2 blk/s) (`config.rs:124-135`). |
| Bundler | every buyer in a block where at least 4 DISTINCT buy transactions for one token landed; judged only after the walk closes the block; deployer excluded | `is_bundle`, `finalize_bundles` `indexer.rs:160-162, 2155-2181` | "Axiom's decoded threshold of 4", the Solana LIVE rule ported as-is (`config.rs:136-140`). Solana's shared-funder graph cannot exist here (native sends emit no log). |
| Insider | wallet the deployer sent the TOKEN to directly (one hop), excluding mint, burn, the curve and self | `is_insider_edge` `indexer.rs:195-206`, `note_insider_edge` | EVM analogue, NOT a port. Solana resolves first native funders. (`doc/st-indexerd-evm.md:2012-2024`) |
| Dev | the deployer's held share | `token_deployer` map, `holders` rank 0 | Same concept. |
| T10 | share of the 10 largest holders | `top10_raw` | Same concept. |

Only wallets whose FIRST relevant buy is in the window are snipers (set insertion). A sniper who sold keeps the flag and holds 0; `sniper_raw` is what they hold now. Bundles judged from `Pons` buys only (`catch_up.rs:~398`, rebuilds snipers with `PonsEvent`). Trader identity for sniper/bundler is the same `payer` described in 3.2, so a router-bought launch can book the router as sniper or bundler (INFERRED).

Per-wallet membership is also stored (`wallet_cohorts`, only on flag change; tombstoned on retirement), read back at boot in one chain-wide aggregate (Q4) and retried every 30 ticks on failure. Consumer: top traders, holders and tape reads LEFT JOIN it (`read.rs:101-120`).

### 4.4 Token metadata and image fetch and mirroring

- Metadata resolver (`resolve_metadata`, `indexer.rs:2909-2966`): per token in a 64-token batch per pass: `decimals()` of the token, `decimals()` of the quote asset (18 for native), name, symbol, `totalSupply` (and once per asset the quote's `symbol()/name()` into `quote_assets`). 4 to 7 `eth_call`s per token. Runs after every walk step and every idle tick.
- Media resolver (`resolve_media`, `:2862-2900`): Pons-only selectors for image URI, description, socials; marked attempted only when the call returned an answer, so a throttled call is retried (`http_rpc.rs:769-778`). Tokens whose stored media is complete are skipped. A token with no image is a real answer and is not retried.
- Curve price resolver (`resolve_curve_prices`, `:2986-3015`): `getReserves()` once per curve, round-robin so one failing curve cannot hold the budget.
- Image mirror (`image_mirror.rs`): every resolved image URI (verbatim `ipfs://` or https) is fetched through `st_common::image_fetch` (hedged across IPFS gateways, public internet only, 160 px thumbnail), PUT to Azure blob `trenchersimg/token-images` as `<lowercase 0x>.webp`, and a marker row written to `image_mirror`. Boot: every stored image is re-offered and markers drop the ones done. Idempotent per `(token, source_uri)`.
- Consumer: frontend CDN `img.trenchers.ai/<token>.webp` (the lane's whole reason, `image_mirror.rs:1-20`); API reads `image_mirror` to flag mirrored tokens (`read.rs` `pulse_sql_with`, `board_sql_for`, `token`); push frames carry `image_uri`.
- Cost drivers: RPC `eth_call`s (the dominant per-token cost), IPFS fetches (4 concurrent), blob PUTs.

### 4.5 USD pricing

- Stored: nothing. `value_usd_e6`, `quote_usd_e6` are `0` and `quote_usd_source` is `''` on every row from every writer (`ix/row.rs:168-170`, `pool_lane.rs:992-994`). ClickHouse schema has the columns; `doc/st-indexerd-evm.md:1202-1247` explains USD is converted at READ time and at push time on purpose.
- Computed, in the indexer: only for the Redis push (`TradeFrame`, `StatsFrame` carry a USD view through the shared `QuoteUsd`, `publisher.rs:571-668`), refreshed by L12 every 30 s.
- Sources: (1) USDG pegged to 1.00 (`quote_usd.rs:56`, source `peg`); (2) every other verified quote asset from this chain's own Uniswap V3 swaps, median of mid prices from `sqrtPriceX96`, anchored to USDG, or WETH then WETH/USDG (source `onchain`); pools admitted only if the real V3 factory names the emitter back (`onchain_quotes.rs:341-360`); a "quiet tail" is priced from `slot0()` directly (up to 12 direct reads per refresh); (3) native ETH falls back to Coinbase spot `https://api.coinbase.com/v2/prices/ETH-USD/spot` (source `coinbase-spot`). A rate older than 300 s or outside 1e-9..1e9 is refused (`quote_usd.rs:73-134`).
- The verified table (`ix/verified_quotes.rs:90-~160`) lists native ETH, WETH, USDG (peg), cbBTC, TAO and about 55 tokenized equities and ETFs by ADDRESS (the code comments say 57 distinct quote assets were measured; I did not count the final rows). Most are `Onchain`, a few are `Peg` or `NoFeed`. The tokenized equities share one issuer beacon. A quote asset not in the table is unpriced.
- Known open bug: a Q128 fixed-point value (`3.4e40`) once reached the board as a USD price; the root cause "is still open", bounded by a plausibility filter (`quote_usd.rs:94-127`).
- Consumer: API USD fields (`quote_usd_source` on rows), push frames. No stored consumer.

### 4.6 Candles

- Code vs MV: the indexer does NOT compute candles. They are ClickHouse materialized views on `trades` inserts: `candles_1s_mv` (`mig/0059`) into `candles_1s` (AggregatingMergeTree, TTL 30 days), `candles_1m_mv` (`mig/0061`) cascading from `candles_1s`, plus `trader_daily_mv` (`mig/0063`, TTL 90 days). The views are NOT created by the ordinary migration run; they require an operator pass `EVM_MV_PASS=1 migrate.sh` that stops the indexer, truncates, repopulates and writes the `derived_populated` marker (`k8s/testing/evm/migrate.sh`, README "The MV pass"). Whether production has them applied is not knowable from code. Without the marker the API aggregates deduped `trades` per request.
- MV inputs and filters: `is_deleted = 0 AND decimals_known = 1 AND quote_decimals_known = 1 AND token_amount_raw > 0` (`mig/0059`). Price per trade = `(quote/token) * 10^(token_dec - quote_dec)`; `open/close` by `(block_number, log_index)`; resolutions 1 s and 1 m only; other resolutions are query-time (`ix/candles.rs`, API).
- The indexer also folds a one-minute bar in RAM for the push (`vitals.rs`, `BAR_SECS = 60`, 5-minute strip `WINDOW_MS`, `RECENT_CAP = 4,000`, forgotten after 10 min idle), published as `stats` and `bar` frames (`indexer.rs:2014-2075`, `publisher.rs:625-686`). Not stored.
- Consumer: API `/terminal/{t}/candles` (`candles.rs`, other agent), `/top-traders` (`trader_daily`).

### 4.7 Trader daily stats

`trader_daily` is an MV (above). The indexer produces only the underlying `trades.trader`. Because `trader` is the curve `payer` (Pons), the router (Flap), or `tx.from` (v4, but v4 rows are excluded by `decimals_known = 0`), the rollup keys on those (INFERRED). Consumer: `/terminal/{t}/top-traders` (`read.rs` `trader_agg_rollup_sql`, `trader_agg_trades_sql`, `populated`).

### 4.8 "Pulse" board computation

Not in the indexer. The board and pulse are SQL in the API (`read.rs` `pulse_sql_with`, `board_sql_for`; `coalesce.rs` single-flights them). The indexer's contribution is (a) the `tokens`, `token_holders`, `holders`, `wallet_cohorts`, `image_mirror` rows they join, and (b) the pushed board cards: at most one `metadata_update` per token per second after a trade, built from the registry plus vitals (`ix/board_cards.rs`, `indexer.rs:3487-3560`, `CARD_WINDOW_MS = 1000`).

### 4.9 Progress and graduation tracking

Flap: venue-reported `progress_bps` stored sticky by chain position (`registry.rs:253-278`, `writer.rs:240-285`, Q7). Pons: only the graduated flag; progress derived from `curve_price` or threshold at read. v4 launches: `progress_kind = none`. Consumer: API progress fields.

### 4.10 Pool lane (jobs)

See 1.2 L11 and 3.4. Outputs: `pools`, primary and secondary trade rows, tokens (launch and first-sighting), tape frames for new primary rows above the publish floor (`pool_lane/tape.rs`), launches handed to the main indexer's tracked set over a channel (`LAUNCH_CHANNEL = 8,192`, `pool_launch.rs`). The hand-over lets the holder ledger track a v4 token from its pool creation (when the tx minted it) and excludes the PoolManager and hook as holders.

### 4.11 Quote assets registry

`resolve_metadata` writes one `quote_assets` row per quote asset (symbol, name, decimals) once all of it is known (`indexer.rs:1013-1052`, native recorded as `ETH`/`Ether`). Read back at boot so a restart does not re-ask. Consumer: API symbol table (reload every 60 s) used for display and the verified-table cross-check (`quote_usd.rs:set_symbols/plan`).

### 4.12 Deployer funding and `known_funders`

Not an indexer job. `alchemy_getAssetTransfers` is called per request by the API (`http_server.rs:1183`). `ix/known_funders.rs` is intentionally empty (labels would be guesses).

### 4.13 Wanted set loop

API writes Redis `robinhood:holders:wanted`, the indexer reads it and widens the tracked set (4.2). A closed loop between the two processes through Redis.

---

## 5. Every ClickHouse statement the indexer issues

Client: `clickhouse` Rust crate over HTTP, database `pulse_evm`, user from `ST_EVM_CH_USER`. Two clients per writer: an insert client with no execution bounds and a `read_client` carrying `READ_OPTIONS` as URL params: `max_execution_time=10`, `max_memory_usage=3e9`, `max_bytes_before_external_group_by=1.5e9`, `max_rows_to_read=2e8`, `max_threads=4` (`read.rs:67-95`). Reads carry no `SETTINGS` clause by design (`read.rs:97-99`). The indexer builds three writers: main (`bin/evm_indexer.rs:297`), image recorder (`:478`), pool lane (`:620`).

### 5.1 INSERTs

| Table | Columns | Caller | Batch size | Cadence | Dedup / idempotency |
|---|---|---|---|---|---|
| `trades` | `TradeRowWire` (3.5) | `EvmWriter::flush_inner` `writer.rs:1394-1423` | all pending in one INSERT (unbounded by code) | per walk step (`commit_scan`), per idle tick (`commit_live`), per socket burst (`commit_live_fast`, after a 150 ms settle) | insert-once RAM set + boot re-seed; `ReplacingMergeTree(ver)` |
| `trades` (pool lane primary) | same | `insert_trades_primary` `writer.rs:2201` | chunks of 2,000 (`pool_lane.rs:118`) | per 2 s tail tick that has swaps | storage probe on `(tx_hash, log_index)` first (Q19) |
| `trades_secondary` | trade columns + `pool_id`, `reason` | `insert_trades_secondary` `writer.rs:2179` | chunks of 2,000 | same | none beyond ReplacingMergeTree key `(chain, pool_id, block_number, tx_hash, log_index)` (`mig/0193:117`); a held range is rewritten by key |
| `tokens` | `TokenInsertRow` 34 columns | `write_tokens`, `write_tokens_tagged[_with_progress]` `writer.rs:1430-1486` | only changed rows | per commit | content digest in RAM; `ver` from `token_seq` |
| `pools` | `PoolInsertRow` (18) | `insert_pools` `writer.rs:2094` | one row per Initialize in the range | per tail tick with Initialize logs; walk and naming chunks | key `(chain, pool_id)`, rewritten by key on retry |
| `holders` | `HolderRowWire` | `write_holders` `writer.rs:1527` | whole snapshot: up to `tracked x (top_n + 1 + tombstones)` | whenever `holders_dirty`, inside each `commit_scan`, idle tick, or catch-up hand-over | tombstones; `ver` from `holder_seq` |
| `token_holders` | `TokenHolderRowWire` | `write_token_holders` `writer.rs:1547` | one row per tracked token | with the snapshot, after holders | summary `ver` outranks its holders |
| `wallet_cohorts` | `WalletCohortRowWire` | `write_wallet_cohorts` `writer.rs:1563` | only wallets whose flags changed, plus retirement tombstones | with the snapshot, only after the read-back succeeded | in-RAM `written_cohorts` map |
| `quote_assets` | `QuoteAssetRowWire` | `write_quote_assets` `writer.rs:1489` | 1 row | once per quote asset | `quote_assets_known` set |
| `image_mirror` | `ImageMirrorRowWire` | `write_image_mirror` `writer.rs:1779` | batched, linger 5 s | per landed PUT | boot read-back |
| `watermark` | `WatermarkWire` (6 cols) | `write_cursor_row` `writer.rs:1989` | 1 row | per walk step (forward), per backfill span | `ReplacingMergeTree(updated_at)`, read-modify-write |
| `lane_cursors` | 5 cols | `write_lane_cursor` `writer.rs:2157` | 1 row | per pool-lane step, three lanes | same |

### 5.2 SELECTs (verbatim)

Mark: B = bookkeeping that exists only to support the indexer itself (read-before-write, dedup probe, boot replay). All go through `read_client` (bounded) except Q8 and Q9, which use the insert `client`.

**Q1 B, insert-once seed.** Caller `seed_inserted_from_storage` `writer.rs:1352`, boot, once. Reads every `trades` row above the watermark, including pool-lane rows.
```sql
SELECT block_number, log_index
                 FROM trades
                 WHERE chain = ? AND block_number > ?
```

**Q2 B, quote assets read-back.** `read_quote_assets` `writer.rs:1504`, boot.
```sql
SELECT
                     address,
                     argMax(symbol, ver)         AS sym,
                     argMax(decimals, ver)       AS dec,
                     argMax(decimals_known, ver) AS dec_known
                 FROM quote_assets
                 WHERE chain = ?
                 GROUP BY chain, address
                 HAVING argMax(is_deleted, ver) = 0
```
(The API runs the same projection every 60 s.)

**Q3 B, media read-back.** `read_token_media` `writer.rs:1626`, boot, retried every tick until it succeeds. Gates ALL `tokens` writes.
```sql
SELECT
                 token,
                 argMax(image_uri, ver)     AS media_image,
                 argMax(description, ver)   AS media_description,
                 argMax(socials, ver)       AS media_socials,
                 argMax(socials_known, ver) AS media_socials_known
             FROM tokens
             WHERE chain = ?
             GROUP BY chain, token
             HAVING argMax(is_deleted, ver) = 0
                AND (media_image != '' OR media_description != '' OR media_socials_known = 1)
```

**Q4 B, wallet cohort membership read-back.** `read_wallet_cohorts` `writer.rs:1588`, boot, retried every 30 ticks. Chain-wide aggregate.
```sql
SELECT
                     token,
                     wallet,
                     argMax(is_sniper, ver)  AS sn,
                     argMax(is_bundler, ver) AS bd,
                     argMax(is_insider, ver) AS ins,
                     argMax(is_dev, ver)     AS dv
                 FROM wallet_cohorts
                 WHERE chain = ?
                 GROUP BY chain, token, wallet
                 HAVING argMax(is_deleted, ver) = 0
```

**Q5 B, launch seed, newest N.** `stored_launches_sql` `writer.rs:769`, `LIMIT = ST_EVM_SEED_TOKENS (5,000)`, boot with backoff retry; binds chain, chain, limit. The select list is the macro at `writer.rs:632-658`:
```sql
SELECT
         token,
         argMax(curve, ver)                               AS launch_curve,
         argMax(deployer, ver)                            AS launch_deployer,
         argMax(quote_token, ver)                         AS launch_quote_token,
         argMax(launch_block, ver)                        AS launch_block_v,
         toUnixTimestamp64Milli(argMax(launch_time, ver)) AS launch_time_ms_v,
         argMax(name, ver)                                AS launch_name,
         argMax(symbol, ver)                              AS launch_symbol,
         argMax(total_supply, ver)                        AS launch_total_supply,
         argMax(supply_known, ver)                        AS launch_supply_known,
         argMax(token_decimals, ver)                      AS launch_token_decimals,
         argMax(decimals_known, ver)                      AS launch_decimals_known,
         argMax(quote_decimals, ver)                      AS launch_quote_decimals,
         argMax(quote_decimals_known, ver)                AS launch_quote_decimals_known,
         argMax(graduation_threshold, ver)                AS launch_graduation_threshold,
         argMax(graduated, ver)                           AS launch_graduated,
         argMaxIf(launchpad, ver, launchpad != '')        AS launch_launchpad,
         argMax(progress_kind, ver)                       AS launch_progress_kind,
         argMax(graduation_target_raw, ver)               AS launch_graduation_target_raw,
         max(progress_block)                              AS launch_progress_block,
         argMax(progress_log_index, (progress_block, progress_log_index, ver)) AS launch_progress_log_index,
         argMax(progress_bps, (progress_block, progress_log_index, ver)) AS launch_progress_bps
     FROM tokens
     WHERE chain = ? AND token IN (
         SELECT token
         FROM tokens
         WHERE chain = ?
         GROUP BY token
         HAVING argMax(is_deleted, ver) = 0
            AND (argMax(curve, ver) != '' OR argMaxIf(launchpad, ver, launchpad != '') != '')
         ORDER BY max(launch_block) DESC, token ASC
         LIMIT ?
     )
     GROUP BY chain, token
     HAVING argMax(is_deleted, ver) = 0
     ORDER BY launch_block_v DESC, token ASC
```

**Q6 B, held-trade curve lookup.** `stored_launches_by_curve_sql` `writer.rs:795`, `read_launches_by_curve` `:1753`, per full commit cycle for up to 200 unknown curves, 3 s timeout (`indexer.rs:238-249`). Same select list as Q5, then:
```sql
     FROM tokens
     WHERE chain = ? AND curve IN ?
     GROUP BY chain, token
     HAVING argMax(is_deleted, ver) = 0
     LIMIT ?
```

**Q7 B, stored venue progress.** `stored_progress_sql` `writer.rs:258`, `read_stored_progress` `:1722`, before the first write of each Flap token (chunks of 1,000).
```sql
SELECT
         token,
         max(progress_block)                                                   AS p_block,
         argMax(progress_log_index, (progress_block, progress_log_index, ver)) AS p_log_index,
         argMax(progress_bps, (progress_block, progress_log_index, ver))       AS p_bps
     FROM tokens
     WHERE chain = ? AND token IN ?
     GROUP BY token
     HAVING p_block > 0
```

**Q8 B, image mirror markers.** `read_image_mirrored` `writer.rs:1801`, boot and 60 s retry.
```sql
SELECT token, argMax(source_uri, ver) AS source_uri
                 FROM image_mirror
                 WHERE chain = ?
                 GROUP BY token
```

**Q9 B, highest durable ver.** `read_max_ver` `writer.rs:1915`, boot (insert client, unbounded).
```sql
SELECT max(v) FROM ( SELECT max(ver) AS v FROM tokens WHERE chain = ? UNION ALL SELECT max(ver) AS v FROM trades WHERE chain = ? )
```

**Q10 B, cursors.** `read_cursors` `writer.rs:1933`, boot and inside every cursor write (read-modify-write, so two statements per watermark advance).
```sql
SELECT last_block, heal_from, heal_to, backfill_floor FROM watermark WHERE chain = ? ORDER BY updated_at DESC LIMIT 1
```

**Q11 B, watermark only.** `read_watermark` `writer.rs:2080` (no caller on the daemon path found).
```sql
SELECT last_block FROM watermark WHERE chain = ? ORDER BY updated_at DESC LIMIT 1
```

**Q12 B, wanted tokens' launches.** `launches_of_tokens_sql` `writer.rs:664`, `learn_wanted_launches` `indexer.rs:1117`, each tick for wanted tokens the process has not seen launch, refreshed every 30 ticks until graduated.
```sql
SELECT token, argMax(launch_block, ver) AS launch_block, argMax(graduated, ver) AS graduated
     FROM tokens
     WHERE chain = ? AND token IN ?
     GROUP BY token
     HAVING argMax(is_deleted, ver) = 0 AND argMax(curve, ver) != ''
```

**Q13 B, tokens with any row.** `tokens_with_rows_sql` `writer.rs:674`, pool lane before listing a token.
```sql
SELECT token
     FROM tokens
     WHERE chain = ? AND token IN ?
     GROUP BY token
     HAVING argMax(is_deleted, ver) = 0
```

**Q14 B, tokens with a launch row.** `tokens_with_launches_sql` `writer.rs:689`, pool lane `register_launches`.
```sql
SELECT token, toUInt8(argMax(curve, ver) != '') AS has_curve
     FROM tokens
     WHERE chain = ? AND token IN ?
     GROUP BY token
     HAVING argMax(is_deleted, ver) = 0
        AND (argMax(curve, ver) != '' OR argMaxIf(launchpad, ver, launchpad != '') != '')
```

**Q15 B, pool launches at boot.** `pool_launches_sql` `writer.rs:710`, pool lane `reseed_launches`, once per run.
```sql
SELECT t.token AS token, t.dep AS deployer, t.lb AS launch_block, t.lt AS launch_time_ms,
            groupUniqArray(p.hooks) AS hook_list
     FROM (
         SELECT token, argMax(deployer, ver) AS dep, argMax(launch_block, ver) AS lb,
                toUnixTimestamp64Milli(argMax(launch_time, ver)) AS lt
         FROM tokens
         WHERE chain = ?
         GROUP BY token
         HAVING argMax(is_deleted, ver) = 0 AND argMax(curve, ver) = ''
            AND argMaxIf(launchpad, ver, launchpad != '') != ''
         ORDER BY max(launch_block) DESC, token ASC
         LIMIT ?
     ) AS t
     INNER JOIN (SELECT token, hooks, init_block FROM pools WHERE chain = ? AND is_deleted = 0) AS p
         ON p.token = t.token AND p.init_block = t.lb
     GROUP BY t.token, t.dep, t.lb, t.lt
     ORDER BY t.lb DESC, t.token ASC
```

**Q16 B, stored holder sets.** `stored_holder_sets_sql` `writer.rs:812`, `read_holder_sets` `:1961`, at each catch-up hand-over (so the first snapshot tombstones wallets the previous process wrote).
```sql
SELECT token, holder
     FROM holders
     WHERE chain = ? AND token IN ?
     GROUP BY chain, token, holder
     HAVING argMax(is_deleted, ver) = 0
```

**Q17 B, pool key by id.** `read_pool` `writer.rs:2109`, pool lane on a pool-book miss (per Swap whose pool is not in the 16,384-entry LRU).
```sql
SELECT pool_id, currency0, currency1, fee, tick_spacing, hooks, is_deleted, venue
                 FROM pools
                 WHERE chain = ? AND pool_id = ?
                 ORDER BY ver DESC
                 LIMIT 1
```

**Q18 B, lane cursor.** `read_lane_cursor` `writer.rs:2133`, pool lane boot (3 lanes).
```sql
SELECT block, block_hash
                 FROM lane_cursors
                 WHERE chain = ? AND lane = ?
                 ORDER BY updated_at DESC
                 LIMIT 1
```

**Q19 B, stored trade keys.** `stored_trade_keys` `writer.rs:2217`, pool lane before each primary insert (the block range of the rows).
```sql
SELECT tx_hash, log_index
                 FROM trades
                 WHERE chain = ? AND block_number BETWEEN ? AND ?
```

All of Q1 to Q19 are bookkeeping for the indexer itself. The indexer issues no ClickHouse read that serves a product feature. There is also no `SELECT` against `candles_*`, `trader_daily`, `derived_populated`, `trades_secondary` from the indexer.

Statements run by operators, not the indexer, via `k8s/testing/evm/migrate.sh`: `INSERT INTO candles_1s SELECT ...` and `INSERT INTO trader_daily SELECT ...` per day from deduped `trades`, `TRUNCATE` of the derived stores, `INSERT INTO derived_populated` markers, `DROP system.metric_log` (README and script).

### 5.3 Redis

| Key / channel | Direction | Process | Cadence | Content |
|---|---|---|---|---|
| `robinhood:pulse:events` (`st_common::redis_keys::pulse_events("robinhood")`, base `pulse:events`, `st-common/src/redis_keys.rs:161, 186`) | PUBLISH | indexer | per event, pipelined, batches of 128 | `mint|{json}` frames: `new`, `metadata_update`, `terminal_trade`, `stats`, `bar`, `cohort_update`, `status`, `resync` (`publisher.rs`) |
| `robinhood:holders:wanted` (`redis_keys::holders_wanted`, base `holders:wanted`, `:169, 208`) | ZADD / ZREMRANGEBYSCORE by API; ZREVRANGEBYSCORE by indexer | api writes, indexer reads | read every ~20 s (10 ticks) | sorted set of token addresses scored by unix seconds |
| Room channel (`room:events`) | none | | | The indexer publishes only on the pulse channel; `terminal_trade` is routed there too. |

Consumers of the pulse channel: the tenant's `st-ws-server` relays it to browser sessions (README "Push"); no other subscriber found in this repo.

### 5.4 Postgres

None. `crates/st-indexerd-evm/Cargo.toml` has no `sqlx`/postgres dependency. The Hood trade routes in `st-api` use Postgres (`evm_orders` etc., `migrations/20261122210001_evm_trading.sql`) and read `pulse_evm.tokens` and `pulse_evm.pools` (`crates/st-api/src/hood/adapters.rs:36-70`); that is a separate service.

### 5.5 Other outbound calls from the indexer process

| Target | Purpose | Cadence |
|---|---|---|
| Alchemy HTTPS and WSS | everything in 2.1 | continuous |
| `api.coinbase.com` | ETH spot fallback | every 30 s when no on-chain ETH price |
| IPFS gateways and token image hosts | image fetch | per new image, 4 at once |
| Azure blob `trenchersimg.blob.core.windows.net/token-images` | image PUT | per image |
| Redis | 5.3 | continuous |

---

## 6. In-memory state

All in `Indexer` (`ix/indexer.rs:667-902`) unless noted. Single task owner, no locks except the publisher and mirror handles.

| State | Type / key | Bound | Lost on restart? | Rebuilt by |
|---|---|---|---|---|
| `registry` | token to `TokenInfo` (curve, deployer, quote, name, symbol, supply, decimals, price, media, graduated, progress) plus curve index | no eviction. Grows with launches observed + 5,000 seed + curves adopted (INFERRED unbounded over uptime) | yes | Q5 seed (newest 5,000), Q6 per-curve lookup for held trades, live launch events |
| `launch_block`, `token_launch_block` | token to block | same, no eviction | yes | Q5 seed |
| `block_times` | block to unix secs, plus `unresolved` set | `forget_above(head - safe_depth)` on reconnect only; otherwise no eviction (INFERRED unbounded over uptime) | yes | newHeads, `eth_getBlockByNumber`, launch times from Q5 |
| `pending` | `(block, log_index)` to held trade | held `ORPHAN_RETAIN_CYCLES = 3` cycles | yes | next walk re-observes |
| `ledger` (`HolderLedger`) | token to balances map (every holder) + coverage range | tracked set only: newest 500 + wanted <= 500 | yes, deliberately not rebuilt from storage | catch-up replays from launch (8 spans per step) |
| `snipers`, `bundlers`, `insiders`, `dev_seen`, `token_deployer`, `token_curve`, `token_inventory`, `token_launchpad` | per token sets | pruned against the tracked set (`indexer.rs:1527-1553`) except deployer/curve/launchpad maps | yes | seed (deployer, curve, launchpad), catch-up (snipers, insiders), forward walk |
| `block_buys` | `(token, block)` to tx-hash to buyer | until the block closes | yes | walk |
| `live_overlay`, `live_marks`, `live_dirty` | socket Transfers ahead of the walk | per tracked token | yes | socket |
| `written_holders`, `written_cohorts`, `retiring`, `cohort_tombstones_owed` | what storage holds | | yes | Q16 (at hand-over), Q4 (boot) |
| `stored_media` | token to image/description/socials | all tokens with media (no cap) | yes | Q3 |
| `dimension_written` | token to digest | all registry tokens | yes | none: first commit rewrites every token row once |
| `quote_assets_known` | set | | yes | Q2 |
| `vitals` | token to 5-minute window, bar | 4,000 trades per token, forgotten after 10 min idle | yes | live trades only |
| `board_cards` throttle, `published_cards`, `last_cohort`, `last_status` | push de-dup state | | yes | |
| `wanted`, `known_launches` | Redis snapshot, learned launches | 500 | yes | Redis, Q12 |
| `curve_misses` | curve to time | TTL 600 s | yes | |
| `companions` | Flap half-launches and taxes | `JOIN_CAP = 4,096` per map (`curve.rs:230`) | yes | |
| writer `inserted` | `(block, log)` set | from watermark upward | yes | Q1 |
| writer `launch_columns` | token to launchpad columns | curve-less named launches | yes | Q5/Q6 |
| `PoolBook` | pool id to PoolKey, venue | LRU 16,384 | yes | Q17 per miss |
| pool lane `pins` | token to pinned quote | none | yes | re-pinned from first swap seen after restart (can differ, `pool_lane.rs:831-837`) |
| pool lane `listed`, `launched`, `meta_pending` | sets, queue | `LISTED_CAP 65,536`, `META_PENDING_CAP 16,384` | yes | Q13, Q14 |
| `QuoteUsd` rates | address to USD | verified table (57) | yes | next refresh <=30 s |
| `OnchainQuotes` pool and decimals caches | | | yes | |
| image mirror `wanted`, `mirrored` | | | yes | Q8 |
| Redis publisher `seq`, `epoch` | counters | | yes | new epoch tells clients a restart from a gap |

Restart read storm (in order): Q9, Q10, Q1, Q2, Q3, Q8, Q5 (limit 5,000), Q4, Q15/Q17/Q18/Q19 (pool lane), then Q6/Q7/Q12/Q16 on demand. Memory request 3 Gi, limit 5 Gi (`yaml:318-320`).

---

## 7. Solana inheritance

| Concept / name | Where | EVM meaning? | Verdict |
|---|---|---|---|
| Self-rejecting per-venue parsers, "reject, never clamp", normalise addresses at the boundary | `ix/lib.rs`, `venues/mod.rs:1-8`, `abi.rs` | design pattern | pattern port, valid |
| "mint" (Solana word) | frames use `mint|{json}` envelope and the arg name `mint` (`publisher.rs:709`) | the EVM token address | label leftover; the Redis envelope is shared with the Solana relay |
| "slot" | not used; EVM uses `block_number`, `log_index` | | EVM-native |
| "signature" | not used; `tx_hash` | | EVM-native |
| `sol_amount` | explicitly NOT used; amounts are `quote_amount_raw` in the launch's quote asset (`publisher.rs` header) | | EVM-native (a deliberate divergence) |
| Candle ladder 1 s and 1 m with query-time fallback | `mig/0058-0061`, `candles.rs` | real, multi-quote | port of `st-indexer/src/terminal/candles.rs` (14 resolutions, TradingView strings), re-denominated in quote asset |
| Candle MV precondition "insert at most once" | `writer.rs:1156-1170` | real | same debt the Solana replay path pays with a pre-existence probe |
| `watermark` + stream is latency / ledger is truth | `bin/evm_indexer.rs:13-37` | real | Solana lane's shape in EVM vocabulary |
| Writer epoch in `ver` | `ver.rs` | real, but no leader lease exists to use it | partial: the epoch exists, the lease does not (`doc/st-indexerd-evm.md:649-651`) |
| Sniper window | `config.rs:124-135` | real (time-based), different units | port with conversion; SNP pills meant to be comparable |
| Bundler rule (>= 4 distinct buy txs in a block) | `config.rs:136-140` | real but see below | port; Solana's funding-graph classifier not ported |
| Insider via first funder | not ported; replaced by deployer token handouts | | EVM analogue |
| Dev % / dev holdings | `holders` rank 0 | real | port of the concept |
| Top-10 holders | `token_holders.top10_raw` | real | port of the concept |
| Launchpad progress (bonding-curve completion) | `progress_kind`, `graduation_threshold`, `progress_bps` | real for Flap and Pons, `none` for v4 launchpads | partially real; v4 launchpads have no curve |
| `graduated` / migrated | `tokens.graduated` | real flag, but block/amount absent | partial |
| Image mirror to `img.trenchers.ai` using `st_common::image_fetch`/`image_push` | `image_mirror.rs` | real | shared code with Solana lane |
| `quote_usd_e6` / `value_usd_e6` columns | `trades` | columns exist, always 0 | leftover shape, USD moved to read time |
| `decimals 0 = unknown, fall back to 6 or 9` | not ported | | explicitly refused (`lib.rs`, `price.rs`) |
| Mayhem, cashback, wash dust, 1-second candles as a product concept | grep finds no "mayhem", "cashback", "wash" in `ix/` or `core/` | n/a | not ported |
| Redis `pulse:events` envelope, `seq` and boot `epoch`, `resync` | `publisher.rs` | real | shared with the Solana relay, chain-prefixed channel `robinhood:pulse:events` |
| `holders:wanted` Redis zset | `wanted.rs` | real | EVM-specific mechanism |
| Per-token room id `chain:token` for non-Solana chains | `doc/st-indexerd-evm.md:~650-660` | real | |
| Trade-row `pool` column | curve address, Flap Portal, or v4 pool id | real but three meanings | EVM-native, heterogeneous |
| `trader_daily`, top traders rollup | `mig/0062-0063` | real | port of "top traders" |
| "deployer funding tree" (`known_funders.rs`) | empty file | placeholder for a Solana concept | leftover, empty |

The bundler rule has a non-obvious EVM wrinkle: it is "distinct buy TRANSACTIONS in one block per token" and uses `trader` = curve `payer`, so one router address buying 4 times in a block would flag the router (INFERRED).

---

## 8. Known gaps and TODOs (code and docs)

Verified from code unless marked.

| # | Item | Evidence |
|---|---|---|
| 1 | `value_usd_e6`, `quote_usd_e6` always 0, `quote_usd_source` always empty on every stored row | `ix/row.rs:168-170`, `pool_lane.rs:992-994`; design says USD at read time `quote_usd.rs:11-18` |
| 2 | Holders and cohorts only for newest 500 + wanted <= 500 tokens; no ledger for others | `config.rs:96-111, 207, 218`, `indexer.rs:1455-1487`; observed: "4,191 of 96,692 tokens had a complete ledger" (`wanted.rs:6-9`) |
| 3 | No holder history table. `holders` and `token_holders` are current-state ReplacingMergeTree keyed `(chain, token, holder)` / `(chain, token)`; older versions exist only until merges (`mig/0055:84-89`, `0056:127-129`) | |
| 4 | Migrations 0190 to 0194 collide in number with differently named files on `origin/dev` and `origin/main`: dev has `0190_candle_repair_queue_finished_ms`, `0191_creates_mint_genesis`, `0192_candle_drain_sell_prices`, `0193_signals_frames_quote_mint`, `0194_liquidity_events`; the robinhood branch has `0190_pulse_evm_v2_truth` .. `0194_pulse_evm_trades_secondary_pinned_quote`, and also holds the Solana `0190_candle_repair_queue_finished_ms` and `0191_creates_mint_genesis` beside the EVM ones (`git ls-tree` of `origin/dev`, `d45e154138`). The handoff said 0193/0194; the collision is wider. |
| 5 | `migrate.sh` does not apply `0190`, `0191`, `0192` (v2 truth, serving, roles). So `block_ledger`, `reorg_log`, `transfers`, `protocol_events`, `candles`, `token_stats`, `native_usd_1m`, `token_meta`, `wallet_funding`, `audit_findings` are not created by the deploy and no indexer code writes them | `k8s/testing/evm/migrate.sh` file list; grep of table names in `ix/` finds none |
| 6 | No reorg detection or retraction (2.3). `build_tombstone` unused. | `ix/row.rs:185` |
| 7 | `heal_from/heal_to` always 0; heal logic never built | `writer.rs:2059`, doc 649-652 |
| 8 | Backfill OFF in the deployed manifest (TRE-9025); history only from first cold start | `yaml:218` |
| 9 | Free-tier RPC cap: `ST_EVM_GETLOGS_MAX_RANGE=10` (TRE-9049). INFERRED consequence: the main walk reads 10 blocks per step and the pool lane (which halves from 5,000 until accepted, `pool_lane.rs:284 fetch_split`) covers about 10 blocks per 2 s tick against ~20 blocks produced per tick; neither may keep up. Not measured. | `yaml:203-207`, `pool_lane.rs:88, 98` |
| 10 | Pool lane: unknown pool on a Swap is skipped, cursor moves: "hold and alert are a later PR" | `pool_lane.rs:~2330-2340` |
| 11 | Pool lane quote pin is RAM only; "Durable pinning is a later PR"; a restart can move a token's rows between `trades` and `trades_secondary` | `pool_lane.rs:831-837` |
| 12 | v4 trade rows have `fee_known = 0`, `decimals_known = 0`, so they are outside candles and trader rollups; "resolved by a later PR" | `pool_lane.rs:~870-880, 985-991`; MV filters `mig/0059`, `0063` |
| 13 | Flap `graduation_threshold = 0`; Flap `deployer` unknown | `writer.rs:290-296`, `flap.rs:17-19` |
| 14 | `graduated_block`, `position_id` always 0 for every writer | grep in 3.2 |
| 15 | Pons curve ABI not source-verified; word 3 meaning disputed (creatorTax per docs, "unknown" per code) | `pons.rs:15-21, 361`; `doc/st-indexerd-evm.md` pons_v2 section |
| 16 | `trader` is the buyer topic (Pons), the Portal's trader word (Flap, a router on router trades), `tx.from` (v4 only) | 3.2 to 3.4; `doc/hood-v2-facts.md:F10` |
| 17 | Pons sell `quote_amount_raw` is net of fee and creator tax; buy is gross; Flap reconstructs gross | 3.2, 3.3 (INFERRED from F5) |
| 18 | `forwarder_verified = false`: the "creator = tx sender when deployer is the forwarder" rule is off in core and the indexer uses the event deployer | `doc/st-evm-core.md:~201-203`; F10 says not needed |
| 19 | `LaunchSwept`, `SnipeTaxCharged`, `CurveCompleted`, `CurveBuyRefunded`, `HookFeeCollected`, `PoolRegistered`, per-launch config events are not followed | topic list 2.1; `doc/hood-v2-facts.md:F13` |
| 20 | StonkBrokers, Doppler, Long.xyz own launch and trade decoders exist in core but are not wired; their pools are seen only as generic v4 pools | 3.1 |
| 21 | Quote USD: Q128 `3.4e40` bug root cause "still open", filtered only | `quote_usd.rs:94-127` |
| 22 | `known_funders.rs` EMPTY on purpose | `known_funders.rs` |
| 23 | Docs stale: `doc/st-indexerd-evm.md:1-6` says "Reorg repair, the candle ladder and every serving surface are NOT built. No production binary links this crate" while the same doc, yaml and workflow deploy it and the candle ladder is built; `launchpads.rs:11-14` says `classify_v4_launch` is not wired but `pool_lane.rs:496` calls it; `doc/st-indexerd-evm.md:69` says newHeads is for reorg detection |
| 24 | `resolve_media` is called twice per walk step | `bin/evm_indexer.rs:949, 954` |
| 25 | No metrics, no readiness probe, no graceful shutdown on `evm-indexer`; observability is logs | 0.6 |
| 26 | A trade on an unlaunched or unknown curve is dropped after 3 cycles and counted, never written | `indexer.rs:232, 3188-3192` |
| 27 | Token older than the 5,000 seed that graduates before any of its trades is observed: flag not set (INFERRED) | 2.7 |
| 28 | `block_times` and `registry` maps have no eviction (INFERRED) | 6 |
| 29 | `tokens.launch_block` for a v4-only first-sighting row is the first swap seen, not birth; birth readers skip rows without a curve | `pool_lane.rs:1065-1100`, `writer.rs:664` comment |
| 30 | Candle MVs and trader MV need an operator pass; their presence in production is unknown | README "The MV pass" |
| 31 | `bootstrap.sh` and `secrets.example.yaml` are listed under `k8s/testing/evm/` but are not in the files I read; secrets are `evm-secrets` (`ST_EVM_WSS_URL`, `ST_EVM_HTTP_URL`, optional `ST_IMAGE_STORE_SAS`) and `evm-clickhouse` | README |
| 32 | Graduated Pons pool trades: rows from the pool lane carry venue `pons-v2` via the MemeHook slug, the same as curve rows, told apart only by `pool` (curve address vs pool id) | `pool_lane.rs:855-860`, `doc/st-indexerd-evm.md` "Venue-neutral curve events" |

---

## 9. Inventory table

Flag column: which flag or credential gates it. "EVM" = EVM-native design, "SOL" = ported from Solana, "SOL-adapted" = ported with changes.

| Component | Purpose | Data in | Data out | Queries / calls | Cadence | Consumer of its output | Notes (EVM or Solana port; gate) |
|---|---|---|---|---|---|---|---|
| Boot sequence (`bin/evm_indexer.rs:248-612`) | Choose cursors and epoch, seed state | env, CH | RAM state | Q9, Q10, Q1, Q2, Q3, Q8, Q5, Q4 | once per process | the indexer itself | EVM; needs `ST_EVM_WSS_URL`/`HTTP_URL`, `ST_EVM_CH_URL` |
| Forward walk (`Indexer::scan`) | Complete curve-venue facts in order | `eth_getLogs` | pending trades, launches, graduations | `eth_getLogs`, `eth_blockNumber` | per iteration, no sleep when behind | commit path | EVM; SOL-adapted ("stream latency, ledger truth") |
| Socket task | Low-latency logs and heads | WSS | channel | 3 subscriptions | continuous, reconnect backoff 1 to 32 s | main loop | EVM; `ST_EVM_LIVE_SOCKET` |
| Socket fast path | Flush socket trades within ~150 ms | channel | `trades`, frames | INSERT | per burst | tape and board (push), later the walk confirms | EVM; same flag |
| Commit scan | Make rows durable then claim blocks | pending | `trades`, `tokens`, `holders`, `token_holders`, `wallet_cohorts`, `watermark` | INSERTs, Q10 | per walk step | every reader | EVM; holds on media, holders, block time |
| Registry and resolvers | Identity, decimals, name, symbol, supply, price, media | logs, `eth_call` | `tokens` | 4 to 7 `eth_call`/token | each step/tick, 64 tokens per pass | API pulse/board/token, st-api guards | EVM (Pons selectors venue-specific) |
| Token dimension writer | Persist launch and graduation dimension | registry | `tokens` | INSERT, Q7 | per commit, changed rows | API, st-api, boot seed | EVM; SOL-like dimension idea |
| Trade row builder (`row.rs`) | One validated row per trade | decoded event + registry | `trades` row | none | per trade | `trades` readers, candle MVs, trader MV | EVM; USD fields always 0 |
| Pons V2 decoder | Launch, graduation, curve trades | logs | events | none | per log | registry, pending | EVM; curve ABI unverified |
| Flap decoder + `CompanionJoin` | Launch halves, tax join, progress | logs | events | none | per log | registry, pending | EVM; no deployer |
| Uniswap v4 decoder | Initialize, Swap | logs | pool and swap rows | none | per log | pool lane | EVM |
| Pool lane | v4 pools, swaps, named launches | PoolManager logs, full blocks, receipts | `pools`, `trades`, `trades_secondary`, `tokens`, `lane_cursors`, push tape, launches to main | `eth_getLogs` x2, `eth_getBlockByNumber(true)`/block with a swap, receipts, `eth_call` x3 per token, Q13 to Q19 | every 2 s; walk and naming backfill beside it | API trades/tape/board/search; st-api (`pools`, `tokens`) | EVM; `ST_EVM_POOL_LANE`; shares `trades` with the main writer |
| Block time cache | Event time | newHeads, `eth_getBlockByNumber` | RAM | up to 8 concurrent | per block needed | row builder | EVM; no eviction |
| Holder ledger + Transfer walk | Balances by replaying Transfers | `eth_getLogs` Transfer by address chunks | RAM balances | ~`ceil(tracked/100)` calls per span | each walk step | snapshot writer | EVM; tracked <= 500+500 |
| Holder catch-up (`catch_up.rs`) | Replay tokens launched before the process saw | Transfers, Pons buys, Q16 | adopted ledgers | up to 8 spans per step | every 4th walk and idle | snapshot writer | EVM; reaction to restarts |
| Snapshot writer (`write_holders`) | Persist top-N holders, summary, membership | ledger | `holders`, `token_holders`, `wallet_cohorts` | 3 INSERTs | when dirty, up to once per walk step | API holders, pulse cohorts, top traders, push | EVM; the heaviest insert |
| Cohorts (sniper, bundler, insider, dev) | Launch-cohort pills | trades, transfers | in `token_holders`, `wallet_cohorts`, push | none extra | with snapshot | API pulse, push `cohort_update` | SOL-adapted (sniper, bundler), EVM analogue (insider); Pons-only |
| Live overlay | Socket head start on balances | socket Transfers | pushed and stored figures | WSS subscription (200 tokens) | continuous | push + snapshot | EVM |
| Wanted set (reader) | Track what people look at | Redis zset | tracked set | Redis ZREVRANGEBYSCORE | every 10 ticks | holder ledger | EVM |
| Vitals (`vitals.rs`) | Live ticker, 5-min strip, 1-min bar | accepted trades | push frames | none | per trade, tick | frontend via ws relay | SOL-like (`stats`, `bar` room frames) |
| Board cards (`board_cards.rs`) | Per-token refreshed card, 1/s | registry + vitals | `metadata_update` frames | none | per tick | board room via relay | EVM |
| Publisher | Realtime push to Redis | frames | `robinhood:pulse:events` | PUBLISH pipelines | per frame | `st-ws-server` relay -> browsers | SOL-shared envelope; `ST_EVM_PUBLISH`, `REDIS_URL` |
| Status push | Coverage verdict per wanted token | cursors | `status` frames | none | when verdict changes | chart coverage watcher | EVM |
| Image mirror | Make token images CDN-served | image URIs | blob objects, `image_mirror` | HTTP fetch, PUT, INSERT, Q8 | per new image, 4 parallel | frontend CDN, API flag | shared code with Solana; SAS needed |
| Quote asset registry | Record quote symbol/decimals | `eth_call` | `quote_assets` | 2 to 3 `eth_call` once | once per asset | API symbol table, USD cross-check | EVM |
| Quote USD refresher | Rates for push (and API) | V3 swaps, slot0, Coinbase | RAM rates | `eth_getLogs` window, `eth_call`, HTTPS | every 30 s | publisher frames (indexer), API fields | EVM; Coinbase fallback; needs `HTTP_URL` |
| Candle MVs | OHLCV | `trades` inserts | `candles_1s`, `candles_1m` | in-database | per insert | API candles, chart | SOL-adapted; operator pass; requires insert-once |
| `trader_daily` MV | per-trader rollup | `trades` inserts | `trader_daily` | in-database | per insert | API top-traders | SOL-adapted; operator pass |
| `derived_populated` marker | tells API the MV is trustworthy | migrate.sh | marker rows | INSERT by script | on MV pass | API | EVM ops artefact |
| Insert-once writer set | Avoid double fold | `trades` | RAM set | Q1 | boot | candle MVs | EVM-specific debt |
| `ver` and writer epoch | Version tie-break across restarts | storage | `ver` on rows | Q9 | boot | ReplacingMergeTree merges, tombstone reads | SOL-adapted |
| Watermark / cursors | Resume points | CH | `watermark`, `lane_cursors` | Q10, INSERT | per step | indexer, API `/status` | EVM |
| Retry policy (`retry.rs`) | 4 attempts, jitter, throttle waits | | | | per call | all RPC | EVM house rule |
| `evm-probe` | Diagnostic | WSS | stdout, optional rows | | manual | developers | not for production writes |
| Hood v2 stubs (`main.rs`, heal/hot/fold/enrich/audit/read) | Planned roles | none | none | none | idle | none | NOT RUNNING; no image target |
| st-evm-core `normalize`, `proof`, `bloom`, `fold`, `pons_math`, `v4_fill` | Block proof and fold pipeline (v2 design) | | | | | none in the indexer (used by `st-evm-exec` for trading, not for ingest) | NOT ON INDEXER PATH |

---

## 10. Could not determine

1. Whether ClickHouse in the live environment has the candle and trader MVs (`0059`, `0061`, `0063`) and the `derived_populated` markers: depends on an operator running `EVM_MV_PASS=1`; the deploy workflow does not.
2. The current RPC plan tier in the running tenant. The manifest says Alchemy free tier cap of 10 blocks per `eth_getLogs` and "remove once the plan is upgraded"; whether it was upgraded is outside the repo.
3. Whether the walk and the pool lane actually keep up under the 10-block cap (needs live lag numbers; `evm-indexer` prints `behind=` and the pool lane prints `swaps range=...`, but no metric is exported).
4. Which consumers read `trades_secondary`: none found in this repo (`read.rs`, `http_server.rs`, st-api); only `migrate.sh` and the pool lane mention it.
5. Whether anything subscribes to `robinhood:pulse:events` beyond the tenant `st-ws-server` relay (the relay itself is outside the crates I read).
6. What word 3 of `CurveBuy` / `CurveSell` is (creatorTax per docs, unknown per decoder); the on-chain curve ABI is not verified.
7. Real reorg depth and the behaviour of `safe` / `finalized` tags on chain 4663: `doc/hood-v2-facts.md:339` says untested; no code reads them.
8. Whether any production (non-`testing`, non-`ft`) deployment of `evm-indexer` exists: the only manifest is `k8s/testing/evm/`.
9. Contents of `evm-secrets` beyond the documented URLs and SAS (the Secret is operator-supplied).
10. The exact number of rows per holder snapshot in steady state (depends on tracked set size and top-N, up to ~100k rows for 1,000 tokens by arithmetic; not measured).
11. The `bootstrap.sh` and `secrets.example.yaml` files were listed by `ls-tree` under `k8s/testing/evm/` but I did not read them.
12. How `st-ws-server` frames `terminal_trade` into rooms (outside scope).
13. Whether tokens that graduate while outside the registry are later corrected (the API or a later row could set `graduated`; I found no writer that does).
