# Code trace B: the Solana ingestion lane, shared platform path, and platform-wide Redis/ClickHouse usage

Read-only trace, 2026-09-14.
- `[main]` = `st-main` @ `3f057dbaeb0eaa7d9964ac87a3e02538d0f8c638` (origin/main = prod)
- `[rh]` = `st-robinhood` @ `379403d609ff4aca72fd1ac7e4ca8babc0a02468` (ft-1 testing tenant)

Paths are relative to the worktree root. `[sdk]` citations refer to the vendored crates pinned by `Cargo.lock` (`helius-laserstream 0.4.1`, `redis 0.27.6`) under `~/.cargo/registry/src/index.crates.io-*/`. Anything not confirmed in code is marked UNVERIFIED. Statements about prod runtime state that rest on the **length** of an encrypted secret (not its value) are inferences and are labelled that way.

> **Correction to the task premise: `[rh]` is NOT a superset of `[main]`.** The merge-base is `232a2f0c2` (2026-09-09). `[main]` has 342 commits that `[rh]` lacks, and `[rh]` has 309 that `[main]` lacks.
>
> In the Solana lane, `[rh]` is `[main]` as of 09-09 plus the chain-channel helpers, the ws-server chain relay, `st-indexerd-evm` and `k8s/testing/evm/`. It **lacks** later `[main]` fixes to `resume.rs`, `gap_heal.rs`, `persistence/clickhouse.rs`, `holder_stream.rs`, `st-botd/src/control.rs`, and the prod manifest pins (`ST_RESUME_FROM_SLOT=0`, `ST_API_BOT_EVENTS_CHANNEL=critical`).
>
> ClickHouse migration numbers **collide** across the trees: `[rh]` uses `0051`-`0072` for `pulse_evm`, while `[main]` already uses 0051/0052/0053/0055 for different files.
>
> Every "[rh]" claim below means "on the robinhood branch". It does not mean "a later version of prod".

## How this report is organised

The work was split into five sub-traces, and each one's section is included verbatim below. They are arranged by question:

| Question | Section |
|---|---|
| Q1 origin, Q2 end-to-end path + mermaid | Part A: Q1, Q2 |
| Q3 Redis inventory | Part B1 (indexer + library crates) and Part B2 (st-api / st-ws / st-ws-server / st-botd, plus deployment config and failure semantics) |
| Q4 ClickHouse | Part C: Q4 |
| Q5 checkpoint/dedupe/reorg, Q6 backpressure | Part A: Q5, Q6 |
| Q7 leadership, Q8 chain coupling, Q9 indexer HTTP | Part D: Q7, Q8, Q9 |
| Q10 metrics | Part C: Q10 |
| Q11 SPOFs | Part D: Q11 (plus B1 §6 and B2 §3 for Redis failure matrices) |
| Delta vs prior traces | Consolidated summary below, then each part's detailed delta |
| Top 15 risks | Below, then each part's candidate lists in the appendix |

## Headline facts (details and citations in the parts)

1. **Topology of state in prod** (`k8s/frankfurt`, single AKS cluster in germanywestcentral, no DR):
   - **Indexer and Redis:** one `st-indexerd` (1 replica, Recreate, no PDB) and one Redis (`redis:7-alpine`, 1-replica StatefulSet, AOF off, RDB every 15 min, `maxmemory 2000mb noeviction`, no auth/Sentinel/replica/PDB) share **one `dataarm8` node**.
   - **ClickHouse:** one node (`clickhouse-server:24.8.14.39`, 24Gi/4 CPU, 512Gi disk). No Keeper, no replicas, no shards, no chproxy. Data older than 60 days tiers to Azure Blob.
   - **Backups:** a backup sidecar is defined, but it writes to the same storage account, and whether it runs in prod is UNVERIFIED.
2. **Origin:** a single Helius LaserStream endpoint (`fra`) at `processed` commitment, with no gRPC compression negotiated. There is no fallback provider configured in prod (fallback code exists).
   - **Resume is disabled in prod** (`ST_RESUME_FROM_SLOT=0`). Every stream break and every deploy resubscribes at the live edge, and the hole is healed in ClickHouse only, never in the in-memory registry or the tee consumers.
3. **Path:**
   - **Ingest to registry:** `run_stream_once` → `TeeBroadcast::tap` (broadcast 16,384, lossy) → `RouterSink::route_update` → 4 lanes (mpsc 4,096, awaiting, so backpressure reaches the socket) → `make_stream_a_handler` / `parse_*` → `TokenRegistry::handle_trade`.
   - **ClickHouse write:** a CH mpsc of 100k fed by `try_send`, which drops when full and regresses the watermark. One serial `writer_loop` handles 22 write kinds (batch 5,000 rows or 1s; retries 1/4/16s, then hand-off to gap_heal).
   - **Redis publish:** Lua-fenced `redis_bridge` → `pulse:events`, `board_publisher` → `board:pulse`, `room_bridge` → `room:events`, `signals_bridge` → `signals:trades`.
   - **Consumers:** st-ws-server, st-api `price_publisher`/`wallet_tracker`, and st-botd `spawn_signals_dispatcher`.
4. **Redis is simultaneously:**
   - the realtime pub/sub bus (only transport, no replay);
   - leader election for the indexer and six st-api roles;
   - a money queue (`botcmd:{region}` stream, group `botd`);
   - sole-copy money state (`swap:intent:*`) and a money idempotency guard (`swap:idem`) that fails open;
   - the indexer warm-boot snapshot;
   - sole-copy checkpoints (`backfill7d:*`, `heal:*`, `backfill:trade_pending`, `registry:closed_mints`, `registry:ledger`, `registry:cpmm_watch`) and sole-copy period leaderboards.

   Client is redis-rs 0.27.6 with an **unbounded pub/sub buffer and no response timeout** on any `ConnectionManager`.
5. **Chain abstraction:** none on `[main]`. There is no `chain` in any Redis key or wire frame, and `TokenMint`/`WalletAddress` wrap `solana_sdk::Pubkey` in `st-common`. `chain` sits in the sort key only for `pulse.token_card` and `wt.*`; `pulse.trades`, `creates` and candles have no chain axis.
   - Robinhood (EVM) on `[rh]` is a **sibling stack** (evm-indexer with no lease, evm-api with no auth, its own `clickhouse-evm` / `pulse_evm`). It connects to shared services only through string-keyed Redis channels (`robinhood:pulse:events`, `robinhood:board`) and ws-server `WS_CHAINS`. It does not touch st-api, st-botd, st-db or st-bus.
6. **SlotGate does not exist in code** (ADRs only). There is no reorg retraction anywhere on the Solana plane, and no signature dedupe in the RAM registry. Several paths can double-fold additive MVs (UNVERIFIED in data).

---

## Delta vs prior traces (consolidated)

Prior traces (`code-trace-solana-lane.md`, `code-inventory-redis.md`, `code-audit-clickhouse-schema.md`, `code-trace-serving-path.md`, `code-trace-evm-lane.md`) were taken on the **robinhood branch @ `6661c87d5`**. They must not be read as describing prod.

| # | Prior claim / gap | Now (verified) |
|---|---|---|
| 1 | Chain namespacing (`channel_for`, `CHAIN_SOLANA`, `WS_CHAINS`, `SetPulseChains`) described as platform code; "prod pods already hold an idle Hood subscription" | **[rh]-only.** `[main]` has zero chain code in st-common/redis_keys, st-ws and st-ws-server. Of `[rh]`'s 7 `channel_for` helpers, only `pulse_events` and `holders_wanted` have callers |
| 2 | Implicitly treated rh as ahead of main | Divergent (342/309 commits). rh lacks the resume fix and prod pins, so shipping rh re-arms the 09-09 resume outage |
| 3 | SDK 31-slot replay covers stream errors | On a mid-stream gRPC error the app drops the SDK stream (`laser.rs:2157`), so replay only runs on clean EOF or connect-retry. The SDK retries 240 × 5s (~20 min) before the app sees anything |
| 4 | Writer: one task per CH table | One serial `writer_loop` for 22 write kinds behind a single 100k channel |
| 5 | `TERMINAL_CANDLE_1M_READ`, `CH_MINT_DAILY_READ` off; MV flags not mentioned | `TERMINAL_CANDLE_1M_READ=1`, `CH_MINT_DAILY_READ=1`, `CH_MINT_DAILY_MV=1` and `TRADER_PNL_MV=1` are live in the prod manifest |
| 6 | st-api only reads CH for the KOL leaderboard | st-api reads token identity, KOL, AI market data and consistency checks, and **writes** `wt.fills`, `wt.token_identity` and `pulse.ingest_breaks`. It is a second CH writer |
| 7 | Seven st-api leader locks | Six Redis keys (the tuner rides `st-api:writers:leader`). Two now use Lua renew with step-down |
| 8 | st-indexer produces several `grpc:*`, `pulse:new_listings` and `whale:trades` channels | Those 8 patterns (10 channels) have subscribers but **no producer in either tree**. st-api `SniperEngine` (`grpc:new_tokens`) is idle |
| 9 | ws-server subscribes to aggregate `bots:events`; `start_*` failure fails boot | Per-user subscriptions. st-api reads only `bots:events:critical` on main. Aggregate `bots:events` is still published (~5.8k msg/s) to zero prod consumers |
| 10 | Redis inventory completeness | Prior missed ~11 indexer key families and 8 indexer Lua scripts. It also missed `x:events` / `x:control`. `price:SOL_USD` is now written by st-indexerd (2s cadence, 30s TTL), so st-api has no SOL price while the indexer is down |
| 11 | "No durable money state in Redis" (manifest header) | False: `botcmd` stream, `swap:intent:*`, `swap:idem` |
| 12 | Tee "nothing consumes it" (`services.yaml` comment) | Staging consumes it (runtime-switchable), and `spawn.sh` resolves the staging tee IP for ft tenants |
| 13 | Not covered | Indexer lock not released on shutdown (+≤30s per deploy). HTTP binds only after leadership+hydrate. CH-down crash-loops indexer boot (`ensure_schema`, no retry). A failed Supabase epoch-mint silently disables the board publisher for the term. Swap idempotency fails open. SniperEngine runs per replica with an in-memory spend limit. The LB probe targets main-runtime `/healthz`, not the isolated health plane |
| 14 | Memory note `st-api-multi-replica-blockers` | Partly stale: order executor has an atomic DB claim now. SniperEngine is still unguarded |
| 15 | Line numbers throughout | Almost all shifted (e.g. handler `st-indexerd.rs:1688`, resume wiring `:10595-10690`, router `http_server.rs:5072-5116`); use this report's citations |

---

## Top 15 architectural risks, ranked

Ranking is by blast radius × likelihood × difficulty of detection, for the redesign's purposes.

1. **Correlated SPOF: indexer singleton and Redis on one `dataarm8` node.** A single node loss or live-migration takes down ingest, persistence, the tee, all market-data HTTP (`/pulse`, `/terminal`, `/search`...), the realtime bus, all leader locks and the bot command queue at once. There is no standby (the warm-standby overlay is not applied) and no second region. (Part D §11, B2 §1.1)
2. **The indexer is a monolith: ingest + fold + CH writer + Redis publisher + tee + public HTTP read API in one process.** HTTP binds only after leadership and hydrate, the lock is not released on shutdown, and the strategy is Recreate. Every deploy is therefore a full market-data and ingest blackout, and reads cannot scale independently of the ingest singleton. (D §7.1, §9)
3. **Redis is an unauthenticated, unreplicated, AOF-off SPOF that holds money and coordination state:**
   - `botcmd` stream: an empty restart loses commands; an RDB restore replays up to 15 min;
   - `swap:intent` (sole copy);
   - `swap:idem` (fails open);
   - the leader locks.

   st-api, ws-server, st-botd and st-indexerd all exit if Redis is unreachable at boot. (B2 §2-3, B1 §6)
4. **Resume is disabled in prod, so every stream break or deploy leaves a permanent RAM hole.** The registry cards, counters and the tee consumers (staging/ft) never get those trades back. Only ClickHouse is healed (gap_heal/chain_catchup), so RAM and CH diverge after each incident. (A §1.2, §5.2)
5. **Silent, permanent double-folding into additive MVs.** Sources:
   - the SDK 31-slot replay with no boot band armed;
   - venue trades in a resume band, which are not gated in RAM;
   - `gap_heal` re-inserting a mostly committed range unfiltered after a single dropped row regresses the watermark (`gap_heal.rs:2888`, `:4108`).

   The registry has no signature dedupe. Audits count rows, not MV folds. (A §5.4; UNVERIFIED in data)
6. **CH write path amplifies slowness into loss.** One serial `writer_loop` sits behind a 100k `try_send` channel; retries take up to ~21s, plus ≤60s saturation back-off. The feedback loop runs: dropped rows → watermark regression → heal re-inserts → more CH load and risk 5. There is no CH insert-latency metric. The writer HTTP client has no explicit timeout (library default UNVERIFIED). (A §Q6, C §4.5, §Q10)
7. **ClickHouse is a single node with no replication and unverified backups.** Backups go to the same storage account as cold data. Every workload holds the full read-write `trenchers` credential via shared `trenchers-secrets`. An indexer restart while CH is down crash-loops (`ensure_schema` has no retry, `st-indexerd.rs:7735`), turning a CH outage into a total Solana live-data outage. (C §4.1, D §11.2)
8. **Redis client failure modes: unbounded pub/sub buffering and no response timeouts** (redis-rs 0.27.6 `aio/pubsub.rs`, `DEFAULT_RESPONSE_TIMEOUT: None`).
   - A slow consumer grows RSS without bound; this is the st-api/ws-server OOM class, and every st-api replica still drains the full `pulse:events` firehose.
   - A black-hole partition turns every fail-open/fail-closed posture into multi-minute hangs (rate limits, swap guard, `/prepare`, the single-mutex botcmd publisher).
   - (B2 §2.7, §3.4)
9. **Lossy pub/sub is the only live transport, with no replay or sequence-based resync for most classes.** A pulse publish error drops the batch. `grpc:wallet:*` fills (copy-trade inputs) are `try_send`-dropped. `bots:events:{u}` / `:critical`, notifications and gamification awards are fire-and-forget. (A risk 9, B2 risk 7)
10. **Multi-replica money hazards in st-api/st-botd:**
    - `SniperEngine` starts on every st-api replica with an in-memory spend limit (`main.rs:1328-1343`), so a live config would buy once per replica (whether any exist is UNVERIFIED);
    - `swap:idem` fails open on Redis error (`swap_idempotency.rs:251`);
    - st-api leader locks have no fencing, and `writers:leader` is sticky on error, so a partition gives double leaders;
    - st-botd has no lease at all; only a static `REPLICA_COUNT` boot check and Recreate protect it.
11. **No fork/reorg handling at `processed` commitment.** There is no un-apply in the registry and no `ver`/`is_deleted` on `pulse.trades`. Phantoms are measured (J7) but never retracted from tables or MVs. SlotGate exists only on paper. (A §5.5-5.6)
12. **Single upstream provider with slow failure detection.** There is one LaserStream key and region, with no `LASERSTREAM_FALLBACK_*` in prod. SDK connect retries hide an outage for ~20 min. The wire is uncompressed against byte-driven credit cost. Staging and ft tenants depend on the prod tee, which is plaintext, unauthenticated and has no replay, and they lose frames on every prod restart. (A §1.1, §1.4)
13. **Solana baked into shared contracts, with no chain axis:**
    - `TokenMint`/`WalletAddress` wrap `Pubkey` (`st-common/src/types.rs:47-84`);
    - `lamports` pervades st-api (1,791 occurrences) and st-db (1,243);
    - the ws resync lane accepts only base58;
    - `pulse.trades`, `creates`, `graduations` and candles have no `chain` column;
    - `[main]` Redis keys and frames are chain-less.

    Robinhood's integration lives on a divergent branch, with colliding CH migration numbers and a separate unauthenticated evm-api. Merging it is a non-trivial reconciliation rather than a flag flip. (D §8)
14. **Read path mismatched to storage layout, with unbounded analytical scans in prod:**
    - `pulse.trades` is ordered `(slot, signature, event_index)` while serving filters by `mint`; it relies on a bloom index plus daily partitions, and the mint-first projection (0036) and `trades_v2` are unapplied;
    - pro-trader classifier: 28-day scan, 945-1206s;
    - lifetime per-mint counter rebuilds hit memory-limit failures;
    - `wt.fills` read in st-api has no slot bound;
    - EVM `/pulse` does a 7-day `FINAL` scan.

    The interactive/background CH profiles exist but no code uses them. (C §4.4, §4.7)
15. **Hidden cross-store coupling in the realtime path: Postgres (Supabase) epoch mint gates the board plane.** If the epoch sequence acquire fails or exceeds 5s, the term is unfenced and `board_publisher` publishes nothing for the whole term (`board_publisher.rs:971-987`). The only signal is `st_indexer_board_fallback_term_windows_total`. A second hidden coupling is `price:SOL_USD`, which now depends on the indexer being up. (D §7.1, B1 §7)

Honourable mentions:
- aggregate `bots:events` at ~5.8k msg/s to zero consumers on the shared single-threaded Redis;
- 11 dead subscriptions;
- `wallets:control` subscriber in the indexer never resubscribes;
- staging/testing Redis have no persistence;
- CH version skew (prod 24.8 vs staging/testing Altinity 25.3);
- the EVM crate exports no Prometheus metrics.

---

# Part A (Q1, Q2): Solana data origin and end-to-end path

# Part A — Solana ingest lane: origin, end-to-end path, resume/dedupe/reorg, backpressure

Scope: questions 1, 2, 5, 6. Trees: `[main]` = `origin/main` @ `3f057dbae`, `[rh]` = `robinhood` @ `379403d6`.
SDK citations are against the vendored crates the lockfile pins: `helius-laserstream 0.4.1` (`[main] Cargo.lock:2265-2266`) and `redis 0.27.6` (`[main] Cargo.lock:4564-4565`). They are cited as `[sdk] file:line` under `~/.cargo/registry/src/index.crates.io-*/`.

**Tree relationship (this changes how you read every `[rh]` claim).** `[rh]` is **not** a superset of `[main]`. The merge-base is `232a2f0c2` (2026-09-09). `[main]` has 342 commits `[rh]` lacks, and `[rh]` has 309 that `[main]` lacks (`git log --oneline` both directions). In the Solana lane, `[rh]` is mostly `[main]` as of 09-09 plus the chain-channel helpers and the ws-server chain relay. It **lacks** later `[main]` fixes to `resume.rs`, `gap_heal.rs`, `persistence/clickhouse.rs`, `holder_stream.rs` and the prod indexer manifest. Diff stat from the merge-base: `crates/st-indexer` changed 5 files on `[rh]`. From `[main]` to `[rh]`, 50 files changed with -13,317 lines.

---

## Q1. Solana data origin

### 1.1 Helius LaserStream (stream A, the venue firehose)
- **Transport:** `helius-laserstream = "0.4"` (`[main] Cargo.toml:68`), resolved to 0.4.1.
- **Endpoint:** `https://laserstream-mainnet-<region>.helius-rpc.com` (`[main] crates/st-indexer/src/laser.rs:321-326`). The default region is `fra` (`laser.rs:40`). Prod sets `HELIUS_LASERSTREAM_REGION` through the encrypted Secret (`[main] k8s/frankfurt/secrets/secrets.enc.yaml:62`, value UNVERIFIED).
- **Key sharing:** one `HELIUS_API_KEY` drives both the stream and the RPC URL `https://mainnet.helius-rpc.com/?api-key=` (`laser.rs:331-333`).
- **Request builder:** there is a single canonical builder, `build_stream_a_request` (`laser.rs:877-930`). Its shape:
  - **ONE `transactions` filter** named `pump_fun_txns`, with `vote:false` and `failed:false` (`laser.rs:890-903`). Its `account_include` is the 15 venue programs plus the Raydium CPMM create-pool fee receiver (`laser.rs:739-755`, `:687`). Three dynamic sets are merged into the same filter: CPMM pools (W5), tracked wallets (W4) and bot wallets (`laser.rs:885-888`). Filter updates are full replacement (doc `laser.rs:841-848`).
  - **`blocks_meta`** filter `blocks_meta_all`, unless `minimal_filters` (`laser.rs:910-916`).
  - **`accounts`** filter `pyth_sol_usd`, exactly one account (`PriceUpdateV2`), when the stream oracle is on (`laser.rs:918-929`).
  - **No `accounts_data_slice`** (doc `laser.rs:870-874`).
- **Commitment: `processed`.**
  - The default is `DEFAULT_PUMP_COMMITMENT = Processed` (`laser.rs:717`), overridable via `ST_PUMP_COMMITMENT` (`[main] bin/st-indexerd.rs:10310-10316`).
  - Not set in any prod manifest (grep of `k8s/`), so prod = processed.
- **Compression: none negotiated.**
  - `HeliusConfig::laserstream_config` calls `LaserstreamConfig::new(endpoint, key)` with no channel options (`laser.rs:337-339`; the fallback provider at `:421-423` is the same).
  - `LaserstreamConfig::new` sets `channel_options: ChannelOptions::default()` (`[sdk] helius-laserstream-0.4.1/src/config.rs:94-101`). That type is `#[derive(Default)]` (`config.rs:30`), so `accept_compression`/`send_compression` = `None`. The doc comment "Default: gzip, zstd" at `config.rs:58` is wrong.
  - The client only calls `accept_compressed`/`send_compressed` inside `if let Some` (`[sdk] client.rs:336-354`).
  - No `with_zstd_compression`/`with_gzip_compression` call exists anywhere in `crates/` (grep).
  - **The wire is uncompressed protobuf.**
- **SDK reconnect/replay (precise semantics, re-verified):**
  - `replay: true` by default (`[sdk] config.rs:100`). With replay on, the SDK adds an internal `slots` subscription, tracks `tracked_slot` (`[sdk] client.rs:105-114`, `:193-203`), and on each internal reconnect sets `from_slot = tracked_slot - 31` at PROCESSED, or the exact slot at confirmed/finalized (`[sdk] client.rs:133-140`).
  - The hard cap is `HARD_CAP_RECONNECT_ATTEMPTS = 20*60/5 = 240` attempts at a fixed 5 s (`[sdk] client.rs:22-23`, `:256-274`), about 20 min.
  - **What actually happens depends on how the stream breaks:**
    - **Mid-stream gRPC `Status` error.** The SDK *yields* `Err(Status)` and then would reconnect (`[sdk] client.rs:221-225`). But the app treats any `Some(Err)` as terminal: `run_stream_once` returns `Err(e)` (`[main] laser.rs:2157`), dropping the SDK generator. The supervisor then builds a **fresh** `subscribe()` with `tracked_slot=0`, so the SDK's 31-slot replay is **bypassed**. The new request's `from_slot` comes only from the app resume planner (below). In prod that planner is disabled, so the resubscribe goes to the **live edge** and the hole is left to `gap_heal`/`chain_catchup`.
    - **Clean server EOF.** The SDK breaks its inner loop, sleeps 5 s and reconnects internally with `from_slot = tracked_slot-31` (`[sdk] client.rs:226-230`, `:272-275`). It never yields `None` to the app (so `StreamStop::Ended`, `laser.rs:2158`, is effectively reachable only after max attempts). **These ≤31 replayed slots reach the handler with no boot band armed** (see Q5).
    - **Connect failure** (inside the SDK loop). The SDK retries with the same `tracked_slot-31` replay up to 240 times, then yields `MaxReconnectAttempts`.
- **App supervision:** `supervise_laserstream` (`laser.rs:2222-2390`).
  - It rebuilds the request through a closure on every attempt (`bin/st-indexerd.rs:10622-10690`).
  - Backoff runs 1 s → 30 s (`laser.rs:2170-2176`) and counts `STREAM_RESUBSCRIBES` (`laser.rs:2347`).
  - It calls `observe_stream_start()` so the slot ledger treats a rejoin as mid-slot (`laser.rs:2294`).
- **Provider failover:** the code exists but is **not armed in prod**.
  - Mechanism: `LASERSTREAM_FALLBACK_ENDPOINT` + `LASERSTREAM_FALLBACK_API_KEY` (`laser.rs:552-597`). It rotates after 3 consecutive sub-60 s runs (`laser.rs:434`, `:451`), retries the primary after 15 min (`:443`), and caps fallback runs so the primary stays reachable (`laser.rs:465`, `:2097-2111`).
  - Neither key appears in `k8s/frankfurt/apps/st-indexerd.yaml` or in the key list of `k8s/frankfurt/secrets/secrets.enc.yaml` (grep). The supervisor logs `"stream-A has a SINGLE provider"` in that case (`laser.rs:2265-2268`).
- **Region probe at boot:** DNS+TLS with a 5 s budget, non-fatal (`laser.rs:195-253`).

### 1.2 `from_slot` resume (app level, PR-06b)
- **Planner:**
  - `plan_next` (`[main] resume.rs:353-373`) → `plan_resume` (`resume.rs:250-277`) computes `from = max(ClickHouse watermark, last slot seen on socket)`.
  - It falls back to the live edge for four reasons: `Disabled`, `NoWatermark`, `HeadUnknown` or `WindowExceeded` (guard 200,000 slots, `resume.rs:92`).
  - The request is armed with `with_from_slot` (`laser.rs:974-977`). The boot band is armed **before** the request goes out (`bin/st-indexerd.rs:10659-10675`).
- **Default ON in code**, with `ST_RESUME_FROM_SLOT=0|false|off|no` as the kill switch (`resume.rs:74`, `:139-170`).
- **PROD HAS IT KILLED:** `ST_RESUME_FROM_SLOT: "0"` (`[main] k8s/frankfurt/apps/st-indexerd.yaml:206-207`).
  - The manifest comment (`:193-205`) records the 2026-09-09 outage. A 3.3M-slot-stale watermark was handed to Helius, which refused it; the pod resubscribed into the same rejection and ingested nothing for about 36 min.
  - `[main]` added a `HeadUnknown` fallback (`resume.rs:190-203`, `:269-271`). The manifest still says to un-pin only once the planner also falls back on the provider's refusal and measures against the *real* chain head. `head_estimate` still ages the watermark forward from its `updated_at` (`resume.rs:333-340`, `:359-364`), and the manifest names exactly that as the remaining bug.
- **`[rh]` lacks the `HeadUnknown` fix** (`grep HeadUnknown [rh] resume.rs` → none; last `[rh]` resume commit `2f2d53768`).
  - `[rh]`'s prod manifest also lacks the `ST_RESUME_FROM_SLOT=0` pin (`grep` → none in `[rh] k8s/frankfurt/apps/st-indexerd.yaml`).
  - **Deploying `[rh]` as prod would re-arm the 09-09 failure.**
  - ft tenants consume the tee, where resume is "not applicable" (`bin/st-indexerd.rs:10546-10551`). The risk applies only if an `[rh]` indexer is switched to `ST_INGEST_SOURCE=helius`.
- Tee consumers never plan resume (`bin/st-indexerd.rs:10546-10551`).

### 1.3 Stream B (holders) — a second LaserStream connection
- `holder_stream.rs` subscribes per-mint SPL token accounts with a request-global `accounts_data_slice` 0..72 (`[main] holder_stream.rs:1-8`, `build_stream_b_request` `:873`).
- The mint set is capped at `HOLDER_STREAM_MAX_MINTS`, default 800 (`holder_stream.rs:278`, `:483-487`).
- It is gated by `HOLDER_SOURCE`. The prod value is in the Secret (UNVERIFIED), but the manifest comment says "production already runs" `HOLDER_SOURCE=stream` (`st-indexerd.yaml:272-274`).
- Durable holder book in shadow mode: `HOLDER_DURABLE_TRUST: "shadow"` (`st-indexerd.yaml:275-276`).

### 1.4 The tee (gRPC fan-out to staging / testing)
- **Wire:**
  - Module `crates/st-indexer/src/tee/`, gRPC port 50052. The server bind defaults to `0.0.0.0:50052` (`bin/st-indexerd.rs:10416-10440`) and is enabled in prod (`st-indexerd.yaml:185-186`, `:277-278`).
  - Frames are raw prost-encoded `SubscribeUpdate` bytes plus timing stamps and a source-wide `seq` (`tee/server.rs:124-148`).
- **Tap:** `TeeBroadcast::tap` runs on the socket task **before** routing (`laser.rs:2146-2149`). It is a no-op when `receiver_count()==0` and is an `Arc` refcount, not a clone (`tee/mod.rs:318-332`).
- **Bounds:**
  - Broadcast ring `TEE_CAPACITY=16_384`, overridable via `ST_TEE_CAPACITY` (`tee/mod.rs:51`, `:293`).
  - Per-sink outbound `mpsc` 8,192, overridable via `ST_TEE_OUTBOUND_CHANNEL` (`tee/server.rs:26`, `:106`).
  - A full sink channel drops the frame for that sink only (`try_send`, `tee/server.rs:149-157`). A lagging sink gets `Lagged` (`:159-161`).
- **Sampling:** `consumer_id;sample_bps=N` folded from `ST_TEE_SAMPLE_BPS` (`bin/st-indexerd.rs:10522-10537`).
- **No replay, no TLS, no auth.**
  - The client reconnects 500 ms → 10 s (`tee/client.rs:115-116`, `:141-163`).
  - It detects seq gaps and source restarts and only logs "lost" (`tee/client.rs:250-266`).
  - The consumer handler runs **inline** in the tee recv loop on a single lane (`tee/client.rs:274-281`, `bin/st-indexerd.rs:10567`).
- **Topology (`[main]`):**
  - **Prod tee Service:** ClusterIP in ns `trenchers` (`k8s/frankfurt/apps/services.yaml:171-189`).
  - **Staging indexer** (same AKS cluster, ns `staging`): `ST_INGEST_SOURCE=dynamic`. Its effective source is read from Postgres `runtime_config` at boot, and a 10 s poller reboots the pod when ops flips it (`bin/st-indexerd.rs:10452-10500`, `:1389`). Tee endpoint `http://st-indexerd-tee.trenchers:50052`, sample 10000 bps, and it re-serves (`k8s/staging/apps/st-indexerd.yaml:122`, `:168-179`).
  - **Staging re-serve:** via an internal Azure LB (`k8s/staging/apps/services.yaml:164-211`).
  - **ft tenants** (separate cluster) read `ST_INGEST_SOURCE`/`ST_TEE_ENDPOINT` from the `indexer-ingest` ConfigMap and also re-serve (`k8s/testing/tenant/ft-extras.yaml:360-388`). `spawn.sh` resolves the staging internal-LB IP at spawn time and refuses to spawn otherwise (`k8s/testing/tenant/spawn.sh:149-162`). This makes the "NOTHING CONSUMES THIS SERVICE YET" comment at `k8s/staging/apps/services.yaml:183-193` stale.
  - **Legacy testing indexer:** hardcoded tee to `ft-probe` (`k8s/testing/data/legacy-indexer.yaml:128-137`).
- **Ingest accounting parity:** the tee path calls the same `observe_socket_frame` helper (`laser.rs:1580-1592` doc; `ingest_observe.rs:57-59`).

### 1.5 Other feeds and RPC used by the indexer (not exhaustive platform-wide)
- **Pyth SOL/USD:**
  - Primary source is the stream account filter (`ST_ORACLE_SOURCE` in the Secret, `secrets.enc.yaml:60`; the default is stream per `bin/st-indexerd.rs:7997-7999`).
  - A stream watchdog falls back to Hermes `https://hermes.pyth.network` or on-chain `getAccountInfo` after 60 s staleness (`oracle.rs:80`, `:108`, `:770-930`).
  - It mirrors the price to Redis `price:SOL_USD` via `SET … PXAT` (`oracle.rs:1661`, `:1734-1751`).
- **Helius RPC** (paid, gated by `ST_PAID_RPC`; `HELIUS_RPC_URL` from the Secret, `bin/st-indexerd.rs:8619`). Method strings found in `st-indexer`: `getSignaturesForAddress`, `getTransaction`, `getAccountInfo`, `getTokenSupply`, `getProgramAccounts`(+V2 paginated, `HOLDER_GPA_PAGINATED=1` `st-indexerd.yaml:251-252`), `getMultipleAccounts`, `getTransactionsForAddress`, `getTokenLargestAccounts`, `getTokenAccountsByOwner`, `getTokenAccountBalance`, `getSlot`, `getBlockTime`, `getBlock`/`getBlocks` (gap-heal walk), `getAssetBatch` (DAS). Consumers include gap_heal, chain_catchup, trade_backfill, holder reconciler, recount, cohort/insider backfills and mc_reconciler (grep).
- **DexScreener:**
  - `api.dexscreener.com` metas (`dex_metas.rs:93`).
  - Paid orders `orders/v1/solana` (`registry_dex_paid.rs:32`).
  - Boosts `token-boosts/latest/v1` (`registry_dex_paid.rs:36`).
- **Birdeye:** optional holder seeding when `BIRDEYE_API_KEY` is set (`writer.rs:944-946`), plus a probe bin (`bin/birdeye_probe.rs:70`). The ws-server comment mentions a "Birdeye WS gateway" for pulse/token channels (`[main] st-ws-server/src/main.rs:285`, `:294`).
- **Jupiter:** not used by the indexer. It is used by `st-solana` price lookup `lite-api.jup.ag/price/v3` (`[main] crates/st-solana/src/client.rs:1591-1597`) and by the st-engine router (outside this lane).
- **IPFS gateways** for metadata/images (`st-indexerd.yaml:162-163`). The image CDN write goes to Azure Blob (`st-indexerd.yaml:92-97`).

---

## Q2. End-to-end path (function at every hop)

### 2.1 Hops
1. **Socket.** `run_stream_once` (`laser.rs:2052-2162`) wraps each update in an `Arc` → `TeeBroadcast::tap` (`laser.rs:2148`) → `RouterSink::deliver` (`laser.rs:1565-1631`).
2. **Socket-leg accounting.** `ingest_observe::observe_socket_frame` (`ingest_observe.rs:57`) does two things:
   - calls `resume::note_seen_slot`;
   - updates the slot-ledger leg 1 "expected_txs".
3. **Routing.** `route_update` (`laser.rs:1392-1432`):
   - `BlockMeta` → broadcast to all lanes;
   - `Account` → `fnv1a(pubkey) % lanes`;
   - `Transaction` → `fnv1a(single non-quote mint) % lanes` when `ST_INGEST_TX_ROUTING` is on (the default ON, `laser.rs:1257-1274`);
   - multi-mint and no-mint transactions → lane 0 (`laser.rs:1332-1339`).
4. **Lane queues.** `spawn_ingest_lanes` (`laser.rs:2416`) creates `ST_INGEST_WORKER_LANES` lanes, default 4 and max 8 (`laser.rs:1193-1207`; not set in prod manifests). Each lane has an `mpsc(ST_INGEST_QUEUE_CAP=4096)` (`laser.rs:1032-1043`, `:2431`) and a worker `spawn_ingest_worker_with_drain` (`laser.rs:1684`).
5. **Handler (per lane).** `make_stream_a_handler` (`[main] bin/st-indexerd.rs:1688`, a closure spanning roughly 1688-6300).
   - **BlockMeta arm:** `registry.note_ingest_slot`, slot→block_time cache, boot-band `note_frame` (`:1804-1820`). It feeds the `chain:blockhash` publisher through a bounded `try_send` (`:1837`).
   - **Pyth account arm:** `decode_sol_usd_price_update` gated by `admit_card_edge` + `accept_stream_frame` (`:1920-1926`).
   - **Per-venue decode**, all run on the same tx:
     - pump.fun: `parse_pump_fun_create` / `parse_pump_fun_migrate` / trade events (`:2303`, `:2338`, `:4040-4122`)
     - PumpSwap: `parsers::pump_swap::*` (`:2136-2290`)
     - LaunchLab: `parse_launchlab_tx_with_quotes` (`:2710`)
     - Meteora DBC: `parse_dbc_tx_with_quotes` (`:2877`)
     - `parse_boop_tx` (`:3174`), `parse_sugar_tx` (`:3265`), `parse_send_tx` (`:3351`), `parse_trench_tx` (`:3449`), `parse_moonit_tx` (`:3550`), `parse_heaven_tx` (`:3642`)
     - `parse_damm_v2_tx` (`:3791`), `parse_damm_v1_tx` (`:3859`), `parse_whirlpool_tx` (`:3887`), `parse_cpmm_tx` (`:3913`), `parse_dlmm_tx` (`:3947`)
   - **Quote and dust handling:** `pump_fun_quote_leg` and the dust filter `trade_is_dust` → `unpriced::record` (quarantine to `pulse.trades_unpriced`) (`:4047-4121`).
6. **In-RAM fold.**
   - `TokenRegistry::handle_trade` (`registry/mod.rs:4553`) has no signature dedupe. Also called: `handle_create`, `handle_migration`, `handle_token_balance`, `apply_create_genesis`, `handle_terminal_close`.
   - The registry emits `PulseEvent` via `self.fanout.send` (broadcast, `registry/mod.rs:2984`, `:3451`) and `SignalsEvent` via `signals_tx` (`registry/mod.rs:2843`, `:2896`).
   - Terminal rooms are fed via `RoomManager` (`terminal/rooms.rs:1342`, `:1363`).
7. **ClickHouse enqueue** from the handler:
   - `ch_tx.try_send(WriterEvent::Trade(TradeRecord{..}))` (`bin/st-indexerd.rs:4302`) plus `Create`/`Graduate`/`FeeClaim` etc. (`:2323`, `:2365`, `:2521`);
   - `note_live_trade_send` for slot-ledger leg 2 plus `PersistFrontier::note_dropped` on failure (`bin/st-indexerd.rs:270-282`).
8. **ClickHouse writer.**
   - `persistence::clickhouse::start_from_env` → `start_with_config` (`clickhouse.rs:3179`, `:3198`) creates `mpsc(100_000)` (`:141`, `:3223`) → **one** `writer_loop` task (`:9113`) for all 22 `WriterEvent` kinds.
   - Per-table `Inserter`s: batch 5,000 rows or 1,000 ms, overridable via `CH_WRITER_BATCH_SIZE`/`CH_WRITER_MAX_BATCH_AGE_MS` (`:509-531`, `:9282-9292`). Idle `FORCE_FLUSH` every 5 s (`:9299-9305`).
   - Trades go through `TradeBatchState::flush` → R12 boot-band probe → `insert_trades_with_retry` (`:8599`, `:9040`). Retry schedule: 3 retries at 1 s/4 s/16 s (`CH_WRITER_RETRY_*`, `:553-590`), plus Code-202 saturation retries every 5 s for up to 60 s (`:915-921`).
   - Settings: `max_insert_threads=1`, `max_insert_block_size=100000` (`:2880-2883`), plus the dedup token and `deduplicate_blocks_in_dependent_materialized_views=1` (`:4175-4185`).
   - On commit it calls `PersistFrontier::note_flushed` and `slot_ledger::note_committed_batch` (ledger leg 3) (`:8600-8610`).
   - Tables registered for freshness (`CH_WRITER_TABLES`, 19): trades, creates, graduations, cohorts, coverage, watermark, transfers, wallet_transfers, holder_snapshots, holder_book_meta, holder_state, wallet_links, dex_orders, dex_checked, trades_unpriced, … (`clickhouse.rs:410-440`).
9. **Redis publish:**
   - **`pulse:events`.** `fanout::redis_bridge::start_from_env` subscribes to the registry broadcast (`bin/st-indexerd.rs:8461`) → `bridge_loop`:
     - batches ≤128 events (`redis_bridge.rs:67`);
     - applies the quality floor and `TradeKeyframer` downsampling (keyframe every 10 s, `:72`, `:84-160`);
     - publishes via `LivePublishFence::publish_all` (Lua `GET lock == id` then PUBLISH).
   - **`board:pulse`.** `board_publisher::start` (`bin/st-indexerd.rs:8372`; `board_publisher.rs:1683`) samples registry pages every 100 ms (`:76`) and publishes a Lua-fenced `board_tick`/`board_snapshot` (`board_publisher.rs:1569-1630`). A keepalive tick follows 1 s of silence and a snapshot goes out every 10 s (`:214-221`).
   - **`room:events`.** `fanout::room_bridge::start` drains the single room egress `mpsc(8192)` and publishes msgpack `<mint>|<body>` batches ≤256 (`room_bridge.rs:28`, `:61-80`).
   - **`signals:trades`.** `fanout::signals_bridge` uses the same batched loop on its own connection (`signals_bridge.rs:19`, `:57-62`).
   - **`grpc:wallet:*` / `grpc:botwallet:*`.** `send_wallet_pub` (`bin/st-indexerd.rs:1329`) `try_send`s into `mpsc(WALLET_PUB_CHANNEL_CAP=4096)` (`:1343`, `:9821`). The publisher task is fenced by `LivePublishFence("wallet")` (`:11511-11535`).
   - **`chain:blockhash`.** `chainmeta` feed `mpsc(64)` (`chainmeta.rs:86`, `:382`).
   - **`pumpswap:pools` / `meteora:pools`.** `pool_book` feed `mpsc(1024)` (`pool_book.rs:138`, `:458`).
   - **`registry:snapshot`.** A 1 s dirty-card snapshot task (`persistence/snapshot.rs:69`). Redis key details are owned by Part B.
10. **Consumers:**
    - **st-ws-server:**
      - `start_pulse_events_channel` → `WsManager::broadcast_pulse_raw` (verbatim; `[main] st-ws-server/src/redis_bridge.rs:667-715`, `main.rs:290`)
      - `start_room_events_channel` (`redis_bridge.rs:1160`, `main.rs:293`)
      - `start_board_channel` → `st_ws::pulse_relay::PulseRelay` (`redis_bridge.rs:1353`, `main.rs:350`)
      - `start_blockhash_update_channel`, price/fee/jito/bots, and `grpc:*` via `st_bus` `spawn_channel`/`spawn_pattern` (`redis_bridge.rs:990-1060`, `main.rs:284-330`)
    - **st-api:**
      - `price_publisher` subscribes to `pulse:events` and republishes `price:updates` (`[main] st-api/src/price_publisher.rs:41`, `:77-81`)
      - `wallet_tracker` and the copy-trade engine psubscribe to `grpc:wallet:*` (`st-api/src/wallet_tracker.rs:62`, `:1290`; `st-copytrade/src/engine.rs:40`)
      - it reads `registry:snapshot`/`price:SOL_USD` and ClickHouse directly (Part B/C)
    - **st-botd (st-sniper engine):** `spawn_signals_dispatcher` subscribes to `signals:trades` → `broadcast(4096)` (`[main] st-sniper/src/bot_engine.rs:4773-4830`, `:156`, `:2059`). `wallet_balance_consumer` psubscribes to `grpc:botwallet:*` (`st-sniper/src/wallet_balance_consumer.rs:74`).
    - **FE:** WS from st-ws-server (`/pulse`, rooms, events), plus direct HTTP to the indexer (`/pulse/*`, `/terminal/*`; Part B/Q9).
    - **`[rh]` only:** st-ws-server subscribes to one extra pulse subscriber per `WS_CHAINS` (default `robinhood`) (`[rh] st-ws-server/src/main.rs:295-301`, `redis_bridge.rs:669-674`). Channel names come from `st_common::redis_keys::channel_for` (`[rh] st-common/src/redis_keys.rs:152-177`). **`channel_for` does not exist in `[main]`.**

### 2.2 Mermaid
```mermaid
flowchart TB
  SOL[("Solana mainnet<br/>15 venue programs + CPMM fee rcvr + Pyth acct")] -->|"Yellowstone gRPC · processed · UNCOMPRESSED"| HEL["Helius LaserStream fra<br/>SDK: 240×5s reconnect; replay tracked-31 ONLY on EOF/connect-fail"]
  HEL -.->|"fallback code exists; NOT armed in prod"| ALT["LASERSTREAM_FALLBACK_*"]
  SOL -->|"stream B: token accts slice 0..72, ≤800 mints"| HELB["LaserStream conn #2 (holder_stream)"]

  subgraph IDX["st-indexerd (singleton, dataarm8)"]
    RS["laser::run_stream_once<br/>supervise_laserstream (1s→30s)"]
    TAP["TeeBroadcast::tap<br/>broadcast 16384 · DROP"]
    RT["RouterSink::deliver → route_update<br/>observe_socket_frame (ledger leg1, last_seen)"]
    LQ["4 lanes · mpsc 4096 each<br/>FULL ⇒ await (blocks socket)"]
    H["make_stream_a_handler<br/>parse_* per venue · dust → unpriced"]
    REG["TokenRegistry::handle_trade/create/migration<br/>(no sig dedupe)"]
    PB["broadcast&lt;PulseEvent&gt; 16384"]
    SB["broadcast&lt;SignalsEvent&gt; 4096"]
    RM["RoomManager mailbox 1024 → egress mpsc 8192 (try_send drop)"]
    BP["BoardPublisher 100ms · Lua fence · ack-gated tick"]
    CHQ["CH mpsc 100k · try_send DROP → frontier.note_dropped"]
    W["writer_loop (ONE task, 22 kinds)<br/>batch 5000/1s · retry 1/4/16s · R12 probe in boot band"]
    WP["wallet_pub mpsc 4096 (try_send drop) · fence"]
    GH["gap_heal 30s: small replay ≤1500 slots / getBlock walk<br/>(Live lane unfiltered)"]
    HTTP["axum :8082 /pulse /terminal"]
  end
  RS --> TAP & RT
  RT --> LQ --> H --> REG
  H --> CHQ --> W
  REG --> PB & SB & RM
  REG --> BP
  REG --> HTTP
  H --> WP
  GH --> CHQ

  subgraph R["Redis (pub/sub, lossy)"]
    C1(["pulse:events"]) ; C2(["board:pulse"]) ; C3(["room:events"]) ; C4(["signals:trades"]) ; C5(["grpc:wallet:* / grpc:botwallet:*"]) ; K1[["registry:snapshot · price:SOL_USD · chain:blockhash · pool books"]]
  end
  PB -->|"redis_bridge ≤128/batch · keyframer · fence · publish err ⇒ batch dropped"| C1
  BP --> C2
  RM -->|"room_bridge ≤256"| C3
  SB -->|"signals_bridge"| C4
  WP --> C5
  REG --> K1

  subgraph CH["ClickHouse pulse.*"]
    T[("trades RMT (slot,signature,event_index)")] --> MV["additive MVs: candles_1s/1m · rollup_5m · mint_daily · price_summary · trader_pnl_daily"]
  end
  W --> T

  subgraph TEE["tee :50052 plaintext, no replay"]
    STG["staging indexer (ClusterIP hop, dynamic source, re-serves via internal LB)"] --> FT["ft-* tenants (ConfigMap endpoint, re-serve)"]
  end
  TAP --> STG

  subgraph CONS["consumers"]
    WS["st-ws-server: broadcast_pulse_raw / PulseRelay / rooms<br/>[rh] + robinhood:pulse:events"]
    API["st-api: price_publisher, wallet_tracker, copytrade"]
    BOT["st-botd: spawn_signals_dispatcher → broadcast 4096"]
    FE(["trenchers_fe"])
  end
  C1 & C2 & C3 --> WS --> FE
  C1 & C5 --> API
  C4 & C5 --> BOT
  T --> API
  HTTP --> FE
```

---


---

# Q3: Redis inventory, part B1 (indexer + library crates)

# B1 — Redis inventory: producer/library crates (Q3 part 1 of 2)

Scope: st-indexer, st-indexerd-evm ([rh] only), st-common, st-bus, st-cache, st-config, st-db, st-solana, st-obs, st-engine, st-analysis, st-wallet-tracking, st-copytrade, st-sniper, st-gamification, st-ai, st-support, st-users, st-privacy, st-signing. st-api / st-ws / st-ws-server / st-botd and the Redis manifests are in fork B2; they are named here only as readers/writers of keys that originate in scope.

Trees: `[main]` = `st-main` @ `3f057dbae`, `[rh]` = `st-robinhood` @ `379403d60`. For every file cited below, the Redis surface is byte-identical between the trees unless marked [rh]. I diffed `leader.rs`, `live_fence.rs`, `wallet_index.rs`, `chainmeta.rs`, `oracle.rs`, `backfill.rs`, `history_heal.rs`, `seven_day_backfill.rs`, `kol_reconciler.rs`, `dbc_curve_params.rs` and `cpmm_watch.rs`: 0 changed lines. `snapshot.rs`, `board_publisher.rs` and `pool_book.rs` differ, but not in any Redis key, Lua script or channel. The Redis code in st-sniper, st-bus, st-db, st-gamification, st-copytrade, st-analysis, st-cache and st-engine is identical in both trees.

## 0. Client stack

| Fact | Evidence |
|---|---|
| Library: **redis-rs 0.27.6** (`tokio-comp, aio, connection-manager, streams`). No fred, bb8 or deadpool. | `[main] Cargo.toml:142`, Cargo.lock `redis 0.27.6`; `[rh] Cargo.toml:143` |
| Connections are `redis::aio::ConnectionManager` (one multiplexed, self-reconnecting connection per task). `st_db::redis_kv::RedisConn` is an alias. | `[main] crates/st-db/src/redis_kv.rs:26` |
| **No response timeout is configured anywhere.** `ConnectionManagerConfig` and `set_response_timeout` appear nowhere in the tree. A black-holed Redis stalls any await that is not wrapped in `tokio::time::timeout`. Only `redis_kv::hget_string` builds a deadline into its signature (engine swap path). | grep result is empty; `[main] crates/st-db/src/redis_kv.rs:28-55` |
| Pub/sub uses `client.get_async_pubsub()` + `on_message()`: a dedicated connection per subscription. | `[main] crates/st-bus/src/fanout.rs:104-150`, `crates/st-db/src/live_config.rs:160-170` |
| `st_bus::RedisSubscriber` forwards into a bounded `mpsc` with **`tx.send(event).await`**, so a slow consumer blocks the reader task and the backlog builds in the redis-rs pubsub stream / server output buffer. The library-internal buffer is UNVERIFIED in code; ops memory records it as unbounded in redis-rs. Buffers: st-sniper bot_engine 1024, sniper engine 1024, wallet_balance_consumer 512, copytrade 2048. | `[main] crates/st-bus/src/fanout.rs:146`, `:199`; `crates/st-sniper/src/bot_engine.rs:150`, `engine.rs:41`, `wallet_balance_consumer.rs:75`; `crates/st-copytrade/src/engine.rs:41` |
| **`st_bus::RedisPublisher` is dead code.** No crate outside st-bus constructs it. The indexer publishes BusEvents through its own fenced drain loop. | grep `RedisPublisher` outside st-bus returns only st-ws-server's unrelated `RedisPublisherHook` (`crates/st-ws-server/src/main.rs:49`) |
| **st-cache is dead.** No crate depends on it. | no `st-cache` in any other `Cargo.toml` |
| **st-users** declares `redis` but never uses it. **st-config, st-solana, st-obs, st-wallet-tracking, st-privacy, st-signing** have no Redis calls. `st-solana/priority_fee.rs` and `st-engine/jito.rs` `publish()` calls are in-process single-flight, not Redis. | `crates/st-users/Cargo.toml:19`, no `redis` in `src/` |
| st-ai (Python) and st-support contain no Rust Redis usage. The prior trace said st-ai uses `rl:user:*`; that is out of scope here and not re-verified. | — |
| **st-indexerd boot hard-fails if `REDIS_URL` is set but Redis is unreachable.** The leader-lock `ConnectionManager::new(...).await.context(...)?` is the first Redis touch. With `REDIS_URL` unset the daemon runs single-instance and unfenced. | `[main] crates/st-indexer/src/bin/st-indexerd.rs:7556-7608` |
| Everything after leadership is won (snapshot, chainmeta, pool book, board, bridges, SOL mirror, wallet tracker) runs **only on the leader**. A standby only contends for the lock and runs a hydrate tick. | `[main] st-indexerd.rs:7577-7600`; leader-only tasks start at `:7925` onward |

## 1. Keys (non-pub/sub)

Legend for classification: **C** cache (rebuildable), **E** ephemeral state, **Q** work queue, **L** lock/lease, **K** checkpoint/resume cursor, **M** money/ledger state, **S** sole copy of data, **Y** sync mechanism.

### 1a. st-indexer (Solana, leader-only unless noted)

| Key | Type | Writer (fn, cite) | Reader(s) | TTL / size bound | Persistence expectation | Class | Redis restarts empty |
|---|---|---|---|---|---|---|---|
| `indexer:leader` | string = instance uuid | `try_acquire`: `SET NX PX 30000` (`[main] st-indexer/src/leader.rs:662-681`); `refresh_if_owner` Lua `GET==id → PEXPIRE` every 5s (`:683-712`; TTL 30s, refresh 5s, op timeout 2s at `:555-575`) | Every fence Lua in the indexer (KEYS[1]); `st-bench pulse_replay` (B2 or prior) | 30s | none | **L** + fencing arbiter | Key vanishes. Heartbeat re-acquires on a NEW epoch (`leader.rs:1030-1037`). Meanwhile fenced publishes return `LockVacant` (-2), so the batch is dropped and the loop stays alive (`fanout/live_fence.rs:40-54`). A rival holding the key yields `FencedOut` and the task exits. |
| `indexer:leader:epoch` | string INCR | `mint_epoch` fallback only (`leader.rs:331-345`). **Default term source is the Postgres sequence** (`ST_LEADER_EPOCH_PG` default on; `st-indexerd.rs:1470-1500`). A PG failure degrades to a wall-clock stamp, never to Redis (`leader.rs:256-276`). | leader.rs | none | none | **Y** (fallback) | Resets to 1. Only matters if PG epochs are opted out. |
| `registry:snapshot` | HASH mint → gzip(JSON `TokenStateSnapshot`) | Snapshot task, 1s dirty-only flush, chunked 2000 fields plus 10ms pacing, full rewrite and orphan HDEL sweep hourly, via `HSET_FENCE_LUA` / `HDEL_FENCE_LUA` (`[main] persistence/snapshot.rs:69`, `:84-131`, `:353-371`) | indexer boot/standby `hydrate` via HSCAN (`snapshot.rs:792-1015`); **st-api `wallet_scan.rs:39`** (HGET/HMGET price rung, B2) | no TTL; one field per live registry card, evicted by HDEL-on-evict (≤1s) plus hourly orphan sweep | none (manifest RDB `save 900 1`, per B2) | **C** (rebuildable from live feed + CH), but it is also the warm-failover state | Leader keeps running. After re-acquire the fence re-arms (`snapshot.rs:506-525`, `:1364-1372`), but non-boot ticks are **dirty-only**, so the hash holds only the cards touched since then until the next hourly sweep (`:1389-1400`). For ≤1h st-api's price rung and any standby hydrate see a partial board. |
| `registry:ledger` | HASH mint → holder-ledger book JSON | Snapshot task every 20 ticks (dirty books), hourly full rewrite (`snapshot.rs:75`, `:84-95`), fenced | indexer hydrate | no TTL; bounded by registry mints (orphan sweep) | none | **S-ish checkpoint**: cohort membership that "survives a restart WITHOUT re-walking chain history" (`snapshot.rs:70-75`) | Next indexer restart has to re-walk (gPA + RPC credit spend) to rebuild cohorts. |
| `registry:meta` | HASH `last_snapshot_slot`, `last_snapshot_at` | `META_FENCE_LUA` (`snapshot.rs:78-81`, `:375-380`, `:1911-1935`) | indexer hydrate (resume watermark) | tiny | none | **K** | Hydrate sees no watermark and falls back to a cold boot hydrate. |
| `registry:closed_mints` | SET of mints (terminal-close tombstones) | `SADD`, **unfenced**, 3 retries 0.5/2/8s (`snapshot.rs:762-790`) | `hydrate` `SMEMBERS` before cards (`:804-811`) | **no TTL, no SREM anywhere in tree → grows without bound** | none | **S** (tombstone; code: "a dropped tombstone silently resurrects the mint on the next restart", `:760-761`) | Closed mints resurrect on the next indexer restart. |
| `registry:cpmm_watch` | HASH mint → `{pool,cursor,clocks}` (~150B) | CPMM watch store, fenced HSET/HDEL (`[main] persistence/cpmm_watch.rs:51`, `:250-276`); flag `ST_CPMM_WATCH_PERSIST` default ON | indexer boot `load_cpmm_watch_boot` (`st-indexerd.rs:9361-9381`) | no TTL; bounded by 7-day trench (retire HDELs) | none | **K** | Adopted CPMM natives lose pool address and cursor and fall back to slow reconcilers (`cpmm_watch.rs:5-13`). |
| `chain:blockhash` | HASH `slot, blockhash, block_height, last_valid_block_height, updated_ms…` | chainmeta publisher: `CHAINMETA_FENCE_LUA` (leader fence plus monotonic slot) or `CHAINMETA_MONO_LUA` unfenced; `PEXPIRE 30000`; 6-slot lag (`[main] chainmeta.rs:68-88`, `:303-323`, `:467-490`); flag `ST_CHAINMETA_PUBLISH` default true (`st-indexerd.rs:8018-8034`) | **st-api `chainmeta.rs:38`** and swap-executor `RedisBlockhashProvider` (B2); consumers gate `updated_ms ≤4s` | 30s hygiene TTL | none | **C on money path** | Consumers fall through to direct RPC. Rebuilt in <1s. |
| `pumpswap:pools` | HASH mint → pool | pool_book publisher, `POOL_BOOK_WRITE_LUA` rank-conditional, **unfenced** (immutable facts), 250ms / 512-field flush (`[main] pool_book.rs:100`, `:138-149`, `:170-186`); `ST_POOLBOOK_PUBLISH` default true (`st-indexerd.rs:8145-8168`); one-shot backfill bin `HSETNX` (`bin/pumpswap_pool_backfill.rs:138-154`) | **st-engine `executor.rs:7249`** via `st_db::redis_kv::hget_string` (rescue rung, on-chain re-validated, `st-common/src/redis_keys.rs:11-32`) | **no TTL, no delete → grows with every pool ever seen** | none | **C on swap path** | Wipe-heal: every 240 ticks (~60s) `EXISTS` → requeue the whole in-RAM book (`pool_book.rs:533-549`). |
| `pumpswap:pools:rank` | HASH mint → u64 rank | same Lua (`pool_book.rs:106`) | indexer-private | no TTL, unbounded | none | E | Healed with the book. |
| `meteora:pools` | HASH mint → `dbc:<pool>:<config>` \| `damm_v2:<pool>` | same publisher, `METEORA_BOOK_KEYS` (`pool_book.rs:132`, `st-indexerd.rs:8179-8195`) | **st-engine `executor.rs:10481`, `:10613`** | no TTL, unbounded | none | **C on swap path** | Same heal. Engine v1 error path falls to a ~2.2s gPA scan (prior trace, not re-verified). |
| `meteora:pools:rank` | HASH | same (`pool_book.rs:110`) | private | unbounded | none | E | healed |
| `dbc:curve_params` / `dbc:curve_params:v2` | HASH config → sqrt endpoints / full curve shape | `DbcCurveParams` resolver: write-back `hset` after an RPC resolve, **unfenced** (`[main] dbc_curve_params.rs:52-57`, `:301-303`) | same, `HGETALL` warm at boot (`:255`, `:271`) | no TTL; bounded by distinct DBC configs | none | **C** (RPC-rebuildable) | Re-resolved from RPC on demand (credit cost). |
| `price:SOL_USD` | string decimal | **st-indexerd** `start_sol_usd_redis_mirror`, 2s tick, `SET … PXAT min(quote_ts+PYTH_MAX_STALENESS, now+30s)`, not retried, **not Lua-fenced** (leader-only by process structure) (`[main] oracle.rs:1661-1672`, `:1781`, `:2009-2016`, wired `st-indexerd.rs:8707-8719`) | st-api (portfolio, trade_hooks, sol_usd_minute/hourly, routes/price; B2). st-api's `sol_price_feeder` no longer polls (`st-api/src/providers/sol_price_feeder.rs:63`) | ≤30s absolute | none | **C** (sole live SOL/USD source for st-api) | ≤2s gap. If the indexer is down, st-api has **no SOL price** after 30s (`st-indexerd.rs:8700-8716`). |
| `wallet:created:{creator}` | ZSET mint → create ts | `wallet_index::write_created` pipe `ZADD` + `ZREMRANGEBYRANK 0 -501` + `EXPIRE 30d` (`[main] fanout/wallet_index.rs:33`, `:37`, `:109-117`); flag `WALLET_CREATED_INDEX_ENABLED` default on (`:41`, `:56-64`). st-api `pumpportal_subs.rs:674` is also a writer (B2). | st-api `routes/wallets.rs:214` (Dev-Tokens tab) | 30d, ≤500 members/creator | none | **C without backfill** | Historical creators are gone until they create again. |
| `backfill:trade_pending` | SET of mints | 7-day/anchor walks `SADD` (page-batched, RAM staging cap 65 536) (`[main] backfill.rs:466-472`, `:536`); requeue `SADD` (`:648`) | trade-backfill worker `SPOP key max` (`:601`) | no TTL; bounded only by walk output | none | **Q + S** (the durable trade-backfill queue) | Queued mints are lost until the next walk re-notes them. |
| `backfill7d:{program}:cursor` / `:done` / `:tip` / `:tip_pending` / `:gapcursor` / `:shardplan` / `:shard:{k}:{i}:cursor` / `:shard:{k}:{i}:done` | strings | `kv_set` / `kv_del`, best-effort, errors discarded (`[main] seven_day_backfill.rs:3973-4039`) | same | no TTL; a handful per program | none; code: "absence just means re-run from scratch… idempotent" (`:3967-3969`) | **K** (sole copy of backfill progress) | **Every program's 7-day walk re-runs from scratch** (Helius RPC credit burn; CH writes idempotent). |
| `heal:2026-07-usdq-damm:{seeded,pending,done,cursor}` | string / SET / string / HASH | history_heal via trade_backfill (`[main] history_heal.rs:71-93`, `:277-373`; called at `trade_backfill.rs:5713-5802`) | same | no TTL; `HEAL_MAX_MINTS` default 2000 | none | **K** | `done` lost → the one-shot heal generation re-enumerates and re-walks. |
| `kols:leaderboard:{daily,weekly,monthly}` | string JSON | **st-api** `providers/kolscan.rs:50-51` (B2). The prior trace listed st-indexer as a writer; **wrong**. | st-indexer `kol_reconciler::load_kol_set` `GET` every `KOL_REFRESH_SECS` (30s) (`[main] kol_reconciler.rs:59-60`, `:94-120`, `:33-40`) | writer TTL (B2) | none | **C** | Indexer's KOL set goes empty until st-api rewrites. |

### 1b. st-sniper / st-engine / st-analysis / st-gamification / st-cache / st-db (library code executed inside st-botd / st-api)

| Key | Type | Writer / reader (cite) | Host process | TTL / bound | Class | Active in prod? | Redis restarts empty |
|---|---|---|---|---|---|---|---|
| `walletfree:{user_id}` | string lamports | `RedisWalletLedger` Lua: `RESERVE_LUA :822`, `COMMIT_LUA :852`, `CONFIRM_LUA :901`, `RELEASE_LUA :910`, `CREDIT_LUA :938`, `RESYNC_LUA :1131`; keys `:1306-1320`; SET-NX seed `bot_engine.rs:3400-3412` (`[main] crates/st-sniper/src/wallet_ledger.rs`) | st-botd | no TTL | **M** | **Probably not.** `WALLET_LEDGER_BACKEND` defaults to InMemory for any value other than `redis` (`wallet_ledger_bootguard.rs:61-72`), and the key appears in **no** manifest or sops file under `k8s/` in either tree. UNVERIFIED against the live keyspace. | Missing key reads as 0, so buys fail closed until resync (prior trace; not re-verified). |
| `walletinflight:{user_id}` | HASH res_id → `O:need:ms` \| `C:actual` | same, plus `REAPER_LUA :1166` (alert-only) | st-botd | no TTL | **M + S** | as above | Committed-pending entries lost → resync over-credits headroom. |
| `walletseq:{user_id}` | INCR | same | st-botd | no TTL | Y | as above | ids restart |
| `walletfloor:{user_id}` | HASH bot → lamports | `SET_FLOOR_LUA :1113`; `HVALS :1281` | st-botd | no TTL | **M** | as above | floor becomes 0 |
| `coord:adm:{mint}` | ZSET `bot\|sol\|prio` scored by ms | `ADMIT_LUA` (ZREMRANGEBYSCORE, ZRANGE scan, ZADD, PEXPIRE ttl) (`[main] crates/st-sniper/src/coordinator.rs:295-328`, key `:344`, invoke `:374`); diagnostics ZRANGE/ZREM/ZCARD `:437-490` | st-botd (`crates/st-botd/src/lib.rs:205-209`) | `admission_ttl` | **L** (per-bot buy dedup across nodes) | **Likely yes.** `CONTENTION_BACKEND` defaults to `in_memory`, but prod and staging sops set it, and the ciphertext is 5 bytes (`k8s/frankfurt/secrets/secrets.enc.yaml:26`, base64 `chi9Uzg=`). AES-GCM keeps plaintext length, which fits `redis` and rules out `in_memory` (9). Inference; UNVERIFIED. | Dedup window lost: one duplicate admit is possible. |
| `leaderboard:{""\|manual:\|bots:}{daily:YYYY-MM-DD\|weekly:ISO\|monthly:YYYY-MM\|alltime}` | ZSET user → points | `ZINCRBY` result discarded; `EXPIRE` daily 2d, weekly 14d, monthly 62d, all-time none (`[main] crates/st-gamification/src/leaderboard.rs:87-93`, `:183-210`); read `zrevrange_withscores :243` | st-api (`LeaderboardEngine`, `st-api/src/main.rs:55`) | as listed; all-time unbounded by user count | **S** (no reconciler) | yes | Period rankings are unrecoverable. |
| `security:full:v{N}:{mint}` | string JSON | `SecurityScanner` `GET` then `set_ex 300` (`[main] crates/st-analysis/src/scanner.rs:169`, `:194-198`, `:343`) | st-api, st-botd, st-sniper (all depend on st-analysis) | 300s | **C** | yes | refetch |
| `cache:{prefix}:{key}` | string | `st_cache::Cache` (`[main] crates/st-cache/src/lib.rs:43`, SCAN invalidate `:113-119`) | nobody | — | dead | **no** (no dependents) | — |
| `st-db:test:redis_kv:*` | HASH | test only (`crates/st-db/src/redis_kv.rs:75`, `:101`) | tests | — | test | no | — |

### 1c. [rh] only — st-indexerd-evm

| Key | Type | Writer | Reader | TTL / bound | Class | Redis restarts empty |
|---|---|---|---|---|---|---|
| `robinhood:holders:wanted` (`redis_keys::holders_wanted(chain)`) | ZSET token → unix s of last want | **evm-api** `WantedPublisher`: throttle 60s/token, queue 4096, pipe `ZADD` + every 32 batches `ZREMRANGEBYSCORE -inf now-ttl`; batches dropped on connect failure (`[rh] crates/st-indexerd-evm/src/wanted.rs:67-73`, `:107-131`, `:240-275`) | **evm-indexer** `WantedReader` `ZREVRANGEBYSCORE … LIMIT` (`wanted.rs:312-316`); merged into holder tracking (`bin/evm_indexer.rs:689-692`) | score TTL `ST_EVM_HOLDER_WANTED_TTL_SECS` default 1800s; read cap `ST_EVM_HOLDER_WANTED_MAX` 500 (`config.rs:218`, `:224`, `:234-238`); **no key EXPIRE** | **Y** (API → indexer demand signal) | Wanted tokens are forgotten until the next poll wants them again. A reader snapshot older than the TTL is discarded (`wanted.rs:47-50`, `:94-95`). |

Chain-namespacing helpers exist **only in [rh]**: `channel_for`, `pulse_events`, `room_events`, `signals_trades`, `board_pulse`, `holders_wanted`, `trenches_row_update`, `wallet_created_zset` (`[rh] crates/st-common/src/redis_keys.rs:100-209`). Solana keeps unprefixed names (`:118-124`). `[main] crates/st-common/src/redis_keys.rs` is 99 lines with none of this. In [rh] only `pulse_events` and `holders_wanted` have live callers; `wallet_created_zset`, `room_events`, `signals_trades`, `board_pulse` and `trenches_row_update` have **no callers**, so the Solana indexer still writes `wallet:created:*` and `room:events` unprefixed. [rh] `fanout/redis_bridge.rs:61` and `signals_bridge.rs:19` merely alias the base consts (same bytes).

## 2. Pub/sub channels touched by scope crates

| Channel | Direction in scope | Producer (cite) | Consumers (cite) | Envelope / message classes | Fence / overflow | Class |
|---|---|---|---|---|---|---|
| `pulse:events` | PUB | indexer pulse bridge: greedy batch ≤128 into one pipelined Lua `LIVE_PUBLISH_FENCE_LUA`; trades downsampled to `PriceUpdate` deltas except keyframes every 10s or on phase change (`[main] st-indexer/src/fanout/redis_bridge.rs:61-160`, `:313-540`) | st-ws-server `redis_bridge.rs:668`; st-api `price_publisher.rs:41` (B2) | `mint\|{json}` (`PULSE_ENVELOPE=0` → bare JSON). `PulseEvent` has **9 variants**: New, Trade, PriceUpdate, FinalStretchEntry, Migrated, MetadataUpdate, Evict, TerminalTrade, DiscoverTop (`fanout/broadcast.rs:73`). Plus the **resync frame with EMPTY mint = global rehydrate**, throttled to 2s and owed until acked (`redis_bridge.rs:223`, `:380-440`) | Local `stepped_down()` pre-check plus server Lua fence (`live_fence.rs:56-77`). Broadcast `Lagged` → resync debt. Publish error → frames dropped, warn. | pub/sub bus |
| `room:events` | PUB | room bridge drains `RoomManager` egress → `publish_all` fenced (`[main] fanout/room_bridge.rs:27`, `:59-200`; `st-common/src/room_contract.rs:28`) | st-ws-server `redis_bridge.rs:1161` | `mint\|<msgpack>`; `RoomFrame` **6 variants**: Bar, Trades, Stats, Cohorts, Status, Refresh (`terminal/rooms.rs:736`) | fenced; publish failure drops frames (`room_bridge.rs:168`) | pub/sub bus |
| `signals:trades` | PUB (indexer) / SUB (st-sniper) | `batched_bridge_loop(…, "signals")` fenced (`[main] fanout/signals_bridge.rs:19`, `:46-61`) | st-sniper bot_engine `st_indexer_signals_channel()` (`bot_engine.rs:4846`), runs in st-botd | `SignalsEvent` struct (1 class) (`st-common/src/signals.rs:460`) | fenced; the sniper side re-broadcasts into a tokio broadcast (`let _ = out.send`) | pub/sub bus (trading signal input) |
| `board:pulse` | PUB | board publisher on its own runtime, 100ms coalesce, snapshot every 10s, `PUBLISH_FENCE_LUA` (KEYS[1]=leader, KEYS[2]=channel); reply = subscriber count → `BOARD_SUBSCRIBERS` gauge (`[main] board_publisher.rs:76`, `:216`, `:1574-1630`; `st-common/src/board_contract.rs:37`) | st-ws-server `redis_bridge.rs:1354`; diag bin `bin/board_shadow.rs:315` | `Frame` **2 kinds**: BoardTick, BoardSnapshot; 3 tables × 60 cards (`board_contract.rs:37-43`, `:147`) | Errors treated as ambiguous → tick burnt, checkpoint forced (`board_publisher.rs:1601-1606`) | pub/sub bus with snapshot+tick recovery |
| `blockhash:updates` | PUB | chainmeta publisher, ≤1 frame/s, only after a landed hash write (`[main] chainmeta.rs:95`, `:202-253`, `:273-290`) | st-ws-server `redis_bridge.rs:330` | `TradingEvent::BlockhashUpdate` | inherits hash fence | pub/sub scalar |
| `grpc:wallet:{wallet}` | PUB (indexer) / PSUB `grpc:wallet:*` (st-copytrade) | indexer tracked-wallet arm → `send_wallet_pub` `try_send` into mpsc **4096** (drop and count on full) → one drain task → `LivePublishFence::publish_pairs` (`[main] st-indexerd.rs:1323-1343`, `:11500-11560`). **Also st-api `wallet_stream.rs:490-499`** (B2), so there are two producers. | st-copytrade `engine.rs:40`, `:322` (inside st-api, `st-api/src/main.rs:43`); st-api wallet_tracker / wallet_meta_consumer (B2); st-ws-server | `BusEvent::WalletTransaction` / `WalletMeta` (`st-bus/src/events.rs:222-234`) | fenced; publish error warn-only | pub/sub bus |
| `grpc:botwallet:{pubkey}` | PUB (indexer) / PSUB (st-sniper) | same drain loop (`st-indexerd.rs:7298`, `:11614-11640` doc) | st-sniper `wallet_balance_consumer.rs:74-75`, `:125`, run by st-botd (`st-botd/src/main.rs:362`) | `BusEvent::WalletSolBalance` (integer lamports + slot) | as above | pub/sub bus (balance write-through to PG) |
| `wallets:control` | SUB (indexer) / PUB (st-copytrade) | st-copytrade `publish_control` fire-and-forget (`[main] st-copytrade/src/engine.rs:45`, `:110-125`); st-api wallet_tracker / wallet_stream (B2) | st-indexerd wallet tracker `subscribe` (`st-indexerd.rs:11567-11608`). **No reconnect**: "subscription ended" logs an error and the task ends (`:11608`). The periodic reseed is the heal. | `{"action":"add"\|"remove","wallet"}` | none | **Y** |
| `config:invalidate:*` | PSUB | publisher st-api `routes/admin.rs` (B2) | `st_db::LiveRuntimeConfig::spawn_invalidation_listener`, reconnect every 5s, 5s polling fallback (`[main] st-db/src/live_config.rs:114-180`). **Only st-api (`main.rs:1092`) and st-botd (`main.rs:197`) spawn it.** The prior "every service" claim is wrong. | payload ignored; triggers refresh | reconnect loop | **Y** (kill-switch propagation) |
| `grpc:new_tokens` | SUB | **no producer anywhere in either tree** | st-sniper `SniperEngine` (`engine.rs:40`, `:246`, run inside st-api `main.rs:1328`); st-sniper bot_engine `spawn_redis_dispatcher` (`bot_engine.rs:145`, `:4720-4745`); st-ws-server | `BusEvent::NewToken` | — | **dead** |
| `grpc:pump_trades` | SUB | **no producer** | bot_engine (`:146`); ws-server | `BusEvent::PumpTrade` | — | **dead** |
| `grpc:raydium_pools`, `grpc:account:{pk}`, `grpc:slots` | wire-defined only | no producer (`SlotUpdate` is `should_publish=false`) | ws-server maps raydium_pools | `st-bus/src/events.rs:224-238` | — | **dead** |
| `pulse:new_listings`, `whale:trades`, `pf:state:{new,final_stretch,migrated}` | SUB by st-ws-server only (B2) | **no producer in either tree.** The prior trace listed st-indexer as producer; **wrong**. | `st-ws-server/src/redis_bridge.rs:579-591` | `TradingEvent::PulseNewListing`, `PulseWhaleTrade`, `PfStateUpdate` | — | **dead** |
| `robinhood:pulse:events` [rh] | PUB | `EvmPublisher` `try_send` into mpsc **4096** (drop and count), bridge pipelines ≤128 `PUBLISH`, lazy connect with 0.5-30s backoff, resync owed until acked. **No leader fence** (evm crate has no Redis lock). (`[rh] crates/st-indexerd-evm/src/publisher.rs:63-67`, `:384-424`, `:608-616`, `:674-748`; `bin/evm_indexer.rs:402-419`) | st-ws-server `start_pulse_events_channel_for_chain` via `WS_CHAINS` (`[rh] st-ws-server/src/main.rs:295-301`, `redis_bridge.rs:691-702`) | `mint\|{json}` PulseFrame | drop on full; never blocks boot | pub/sub bus |

## 3. Lua scripts in scope (17)

| Script | Purpose | Cite |
|---|---|---|
| leader refresh (inline) | `GET==id → PEXPIRE` | `[main] st-indexer/src/leader.rs:689-696` |
| `HSET_FENCE_LUA` / `HDEL_FENCE_LUA` | fenced chunked HSET/HDEL (snapshot, ledger, cpmm_watch) | `persistence/snapshot.rs:353-371` |
| `META_FENCE_LUA` | fenced meta write | `snapshot.rs:375-380` |
| `LIVE_PUBLISH_FENCE_LUA` | fenced multi-channel PUBLISH (pulse, room, signals, wallet). Returns -2 on vacant lock, -1 on rival. | `fanout/live_fence.rs:68-77` |
| `PUBLISH_FENCE_LUA` (board) | fenced single PUBLISH. Returns -1 on vacant **or** rival (no LockVacant distinction). | `board_publisher.rs:1574-1577` |
| `CHAINMETA_FENCE_LUA` / `CHAINMETA_MONO_LUA` | fenced plus slot-monotonic hash write + PEXPIRE / unfenced monotonic | `chainmeta.rs:303-323` |
| `POOL_BOOK_WRITE_LUA` | rank-conditional HSET of book + rank | `pool_book.rs:170-186` |
| `ADMIT_LUA` | cross-node per-bot buy admission | `st-sniper/src/coordinator.rs:295-328` |
| wallet ledger ×8: `RESERVE`, `COMMIT`, `CONFIRM`, `RELEASE`, `CREDIT`, `SET_FLOOR`, `RESYNC`, `REAPER` | durable spend ledger | `st-sniper/src/wallet_ledger.rs:822`, `:852`, `:901`, `:910`, `:938`, `:1113`, `:1131`, `:1166` |

Every indexer fence shares one assumption: the lock key and the data sit in **the same single Redis**, so check-and-write is atomic (`snapshot.rs:333-337`). That assumption breaks under Redis Cluster slotting or a per-region split.

## 4. Streams / consumer groups

None in scope. `botcmd:{region}` is defined in `st-common/src/bot_channels.rs:210-231`, but its XADD/XREADGROUP live in st-api/st-botd (B2). st-common also defines `bots:events` (`:41`), `bots:events:{user}` (`:68`, `:205`), `bots:events:critical` (`:93`), `botd:status:{region}` TTL 120s / stale 6s / offline 45s (`:238`, `:459`, `:476`, `:487`), `botd:watching[_doc]:{bot}` TTL 15s (`:252`, `:274`, `:490`), and `ops_view:enabled` / `ops_view:control` (`st-common/src/ops_view.rs:24`, `:33`). The `EventClass` split {Critical, ShedFirst} sits at `bot_channels.rs:121-131`. All read/write sites are in B2.

## 5. Counts (scope crates)

- **Key families: 29.** 28 in [main] (19 in st-indexer, incl. read-only `kols:leaderboard`; 9 in library crates, incl. dead `cache:*` and the probably-dormant wallet ledger ×4) plus 1 [rh]-only (`robinhood:holders:wanted`). Test-only keys are excluded.
- **Pub/sub channels touched: 17 patterns in [main]** (7 published by the indexer: pulse, room, signals, board, blockhash, grpc:wallet, grpc:botwallet; 2 control/sync: wallets:control, config:invalidate:*; **8 subscribed-but-no-producer / wire-only: grpc:new_tokens, grpc:pump_trades, grpc:raydium_pools, grpc:account, grpc:slots, pulse:new_listings, whale:trades, pf:state:\*** (pf:state = 3 channels)) plus **1 [rh]-only** (`robinhood:pulse:events`).
- **Lua scripts: 17. Streams: 0. Leader locks in scope: 1** (`indexer:leader`). Server-fenced writers behind it: snapshot, ledger, meta, cpmm_watch, chain:blockhash, pulse, room, signals, board, grpc:wallet/botwallet. **Unfenced leader-only writers**: `price:SOL_USD`, `registry:closed_mints`, `pumpswap/meteora:pools(+rank)`, `dbc:curve_params*`, `wallet:created:*`, `backfill*`, `heal:*`.
- **Wire message classes:** PulseEvent 9 (+ resync), RoomFrame 6, board Frame 2, SignalsEvent 1, BusEvent 8 (3 live), `TradingEvent` 44 variants (shared ws/bots wire enum, `st-common/src/types.rs:2400`), bot `EventClass` 2.

## 6. Failure semantics for scope processes

| Scenario | st-indexerd (Solana) | st-indexerd-evm [rh] | st-botd-hosted libs (sniper, analysis) | st-api-hosted libs (copytrade, sniper engine, gamification) |
|---|---|---|---|---|
| Redis down at boot | **Exits** (leader-lock connect `?`, `st-indexerd.rs:7558-7561`) | Boots; lazy connect with retry (`publisher.rs:674-712`) | Boot failure is in st-botd main (B2) | `RedisSubscriber::subscribe` returns Err; bot_engine dispatcher retries with backoff (`bot_engine.rs:4720-4760`) |
| Redis dies mid-run | Leader refresh errors → classify / step-down path (`leader.rs:820-875`, `:945-1070`). Fenced publishes error → frames dropped (pub/sub has no replay). Snapshot flush fails → counted; HDELs skipped on a failed flush (2026-08-11 gate, `snapshot.rs:1300-1330`). Wallet mpsc 4096 fills → drops (`st-indexerd.rs:1323-1338`). **No command timeout on ConnectionManager**, so a black-hole stalls each loop until TCP gives up. Only board publish (`publish_timeout`) and SOL mirror (write budget) are bounded. | Drop and owe resync | ADMIT unknown → fail-closed. `security:*` cache miss → refetch. | `wallets:control` publish warn. Leaderboard `ZINCRBY` silently lost. |
| Restarts **empty** | Re-acquires on new epoch; fenced tasks re-arm. **Snapshot hash partial ≤1h; `closed_mints` tombstones lost (resurrection on next restart); `backfill7d:*` and `heal:*` checkpoints lost (full 7-day re-walk = Helius credit burn); `backfill:trade_pending` queue lost; `registry:ledger` lost (cohort re-walk on next restart); `cpmm_watch` cursors lost; pool books self-heal in ~60s; `price:SOL_USD` back in 2s.** The `wallets:control` subscriber task ends if the pubsub stream closes and does not resubscribe (`st-indexerd.rs:11608`). | wanted set forgotten | `coord:adm` window lost; wallet ledger (if enabled) loses inflight | period leaderboards gone for good |
| Partition (split-brain) | Server-side Lua fence prevents a zombie from writing or publishing while the lock key is visible. Leader-only **unfenced** writers (SOL mirror, pool book, closed_mints, dbc params, wallet:created, backfill keys) can double-write during the step-down drain window. Mostly idempotent; the pool book is rank-conditional. | no fence: two evm-indexers would double-publish | ADMIT per partition | — |

## 7. Delta vs `code-inventory-redis.md` (rh @ 6661c87d5)

1. **Chain namespacing is [rh]-only.** The prior trace cited `redis_keys.rs:148-193` as the canonical registry. On main the file is 99 lines (pool-book hashes + 2 scalar channels) with no chain helpers. In [rh] the helpers sit at `:100-209`, and most are uncalled.
2. **`price:SOL_USD` producer changed**: now st-indexerd `oracle.rs:1661`, `:2009` (SET PXAT, 2s cadence, ≤30s TTL), not st-api `sol_price_feeder.rs:31`. The feeder "no longer polls" (`sol_price_feeder.rs:63`). This adds an indexer → st-api hard dependency for USD numbers.
3. **Prior row "room:events, board:pulse, signals:trades, pulse:new_listings, pf:state:{…}, whale:trades, grpc:{new_tokens,pump_trades,raydium_pools} — producer st-indexer" is wrong for 7 of those channels.** Only room / board / signals are produced. `pulse:new_listings`, `pf:state:*` (3), `whale:trades`, `grpc:new_tokens`, `grpc:pump_trades`, `grpc:raydium_pools` have **no producer in either tree**. That leaves the st-sniper `SniperEngine` (in st-api) and bot_engine new-token/pump-trade dispatchers subscribed to silence.
4. **`st_bus::RedisPublisher` is dead.** The prior "`st-bus/src/fanout.rs:36-52` publishes and warns" describes no live path. The indexer's `grpc:wallet:*` / `grpc:botwallet:*` publishes now go through a leader-fenced Lua drain (`st-indexerd.rs:11520-11560`).
5. **Missed indexer keys:** `registry:ledger`, `registry:meta`, `registry:closed_mints` (unbounded, sole copy), `registry:cpmm_watch`, `pumpswap:pools:rank`, `meteora:pools:rank`, `dbc:curve_params` (+`:v2`), `backfill:trade_pending`, the `backfill7d:*` family, `heal:*`, `indexer:leader:epoch`. **Missed Lua:** 8 indexer scripts (fences, chainmeta, pool book, leader refresh).
6. **`kols:leaderboard:*`**: st-indexer `kol_reconciler.rs` only **reads** (GET). The prior trace listed it as a producer.
7. **`config:invalidate:*` consumers are only st-api and st-botd**, not "every service".
8. **`indexer:leader`**: TTL 30s / refresh 5s / 2s op timeout. The term source is now a **Postgres sequence by default** (`ST_LEADER_EPOCH_PG`), and Redis INCR is only an opt-out fallback. Fencing is server-side Lua on every indexer write or publish. The prior "No fencing token" (st-api leader.rs) does not apply to the indexer.
9. **Wallet ledger (`walletfree:` etc.) is likely dormant in prod.** Default InMemory, and `WALLET_LEDGER_BACKEND` is absent from all manifests and sops. The prior trace presented it as the live authoritative ledger. Conversely, `coord:adm` is likely **active**: the prod `CONTENTION_BACKEND` ciphertext length fits `redis`. Both points are inference.
10. `robinhood:holders:wanted` ZSET (evm-api → evm-indexer demand signal) was not in the prior inventory.
11. `chain:blockhash` has a 30s PEXPIRE hygiene TTL and a 6-slot lag. `blockhash:updates` is conflated to 1 Hz and emitted only after a landed write.
12. New systemic facts: **no Redis response timeout anywhere**; **st-indexerd hard-fails boot on Redis unreachable**; the indexer's `wallets:control` subscriber **does not resubscribe** after stream end; and `pumpswap:pools` / `meteora:pools` / `registry:closed_mints` have **no size bound**.
13. Still true: `st-cache` is dead; `st-users` has an unused redis dep; `wallet:created:*` has dual writers (indexer: cap 500, 30d; st-api `pumpportal_subs.rs:674`); `grpc:account:*` and `grpc:slots` are dead.

---

# Q3: Redis inventory, part B2 (serving crates, deployment config, failure semantics)

# B2: Redis inventory (serving side) + Redis deployment config

Scope: Q3 only, for `st-api`, `st-ws`, `st-ws-server`, `st-botd` (plus the libraries they embed and that touch Redis on their behalf: `st-sniper` (runs inside st-botd), `st-gamification` + `st-copytrade` (run inside st-api), `st-bus`, `st-db::live_config` / `st-db::redis_kv`, `st-common::{redis_keys, bot_channels, ops_view, board_contract, room_contract}`). Indexer-owned keys appear only where a serving crate reads or subscribes to them; their writer side belongs to the indexer trace.

Trees:
- `[main]` = `st-main` @ `3f057dbae` (origin/main, 2026-09-13)
- `[rh]` = `st-robinhood` @ `379403d60`

**Correction to the task premise:** `[rh]` is NOT a superset of `[main]`. The merge base is `232a2f0c2` (2026-09-09). main has 342 commits since then and rh has 309 (`git rev-list --count`). rh is missing main-only work that touches Redis: the arena routes, `ai:mint_lock`, the `refreship`/`authuser`/`pubip` rate-limit subjects, `ST_API_BOT_EVENTS_CHANNEL=critical` in the prod manifest, and 75 lines of `st-botd/src/control.rs` (`git diff --stat 3f057dbae 379403d60`). rh adds the chain namespacing in `redis_keys.rs`, `WS_CHAINS` in ws-server, `st-indexerd-evm` and `k8s/testing/evm/`. Tags below: **[rh-only]** means present only in rh; **[main-only]** means added on main after the fork.

Library facts used throughout:
- redis-rs is `0.27.6` in both lockfiles (`[main] Cargo.lock`, `[rh] Cargo.lock`).
- The async PubSub reads frames into an **unbounded** tokio channel (`~/.cargo/registry/.../redis-0.27.6/src/aio/pubsub.rs:23-24,265,395`).
- `ConnectionManager` has **no response timeout by default** (`redis-0.27.6/src/aio/connection_manager.rs:73` `DEFAULT_RESPONSE_TIMEOUT: None`).
- No crate in scope calls `set_response_timeout`. A whole-tree grep for `response_timeout|ConnectionManagerConfig` returns nothing.

---

## 1. Deployment config (manifests)

### 1.1 Prod (`k8s/frankfurt`, namespace `trenchers`)

| Property | Value | Evidence |
|---|---|---|
| Kind / replicas | StatefulSet, **1** | `[main] k8s/frankfurt/data/redis.yaml:17-23` |
| Image | `redis:7-alpine` (floating tag, not pinned) | `:75` |
| AOF | **off** (`--appendonly no`) | `:87-88` |
| RDB | `--save "900 1"`: snapshot every 15 min if ≥1 change | `:94-95` |
| maxmemory / policy | **2000mb / `noeviction`** | `:146-149` |
| Invariant | maxmemory ≤ limit/1.7, enforced by the `RedisLimitMaxmemoryDrift` and `RedisMaxmemoryNotManifest` alerts | `:126-133`; `k8s/frankfurt/monitoring/monitoring-alerts.yaml:1915,1924` |
| Pub/sub output-buffer limit | **not set** ⇒ Redis default `pubsub 32mb 8mb 60` (Redis built-in default; not in repo) | absent from args `:76-149` |
| lazyfree | not set (staging/testing set it) | — |
| Resources | req 250m / 2Gi, limit 1500m / 3.5Gi | `:152-182` |
| Placement | `nodeSelector agentpool: dataarm8`, toleration `workload=data`, co-located with st-indexerd; `safe-to-evict: "false"` | `:36,66-72` |
| Storage | PVC 8Gi `managed-premium` RWO (LRS, non-zonal) | `:221-229`, `:50-52` |
| Service | headless `clusterIP: None`, ports 6379 + 9121 | `:231-246` |
| Auth / ACL | **none** in the manifest (no `requirepass`, no ACL file). Inferred from the secret below: the URL has no password. | `:76-149` |
| Replicas / Sentinel / Cluster | **none** | whole file |
| PDB | none for Redis. `k8s/frankfurt/apps/pdb.yaml` covers only st-api and st-ws-server. | `pdb.yaml:25,36` |
| Probes | `redis-cli ping`, timeout 5s, liveness failureThreshold 5 | `:190-202` |
| Exporter | `oliver006/redis_exporter:v1.86.0` sidecar + ServiceMonitor, 30s scrape | `:208-220,248-264` |
| Alerts | RedisDown, WsRedisReconnectStorm, RedisMemorySpike, RedisOOMRejections, RedisRestarted, RedisLimitMaxmemoryDrift, RedisMaxmemoryNotManifest, RedisEvictions, RedisRejectedConnections, RedisExporterDown, RealtimeRedisPublishSlow, RealtimeRedisPublishErrors, Botd* (status/control/events) | `monitoring-alerts.yaml:428,1451,1876,1887,1903,1915,1924,1950,1957,1964,3877,3902,1582-1725` |
| Operational gotcha | On a redis-0 recreate, clients keep writing to the old pod IP for ~3 min, because there is no RST and dead-peer detection is slow | `redis.yaml:59-65` |

**Manifest header is now inaccurate.** It says *"no durable money state lives here — that's in Postgres"* (`redis.yaml:8-9`), and later lists what is actually in this Redis: the `botcmd:{region}` live-money control stream, `indexer:leader`, and `registry:snapshot` (`:134-137`). It does not mention `swap:intent:*`, which is the sole copy of a prepared client-signed swap (§2.4), or `swap:idem:*`, the money idempotency guard.

**Single Redis for everything.** Every prod workload reads one `REDIS_URL` from the shared `trenchers-secrets`:
- `envFrom: secretRef trenchers-secrets` (`[main] k8s/frankfurt/apps/st-botd.yaml:53-55`)
- `ST_AI_REDIS_URL ← REDIS_URL` (`st-ai.yaml:90-92`)
- `REDIS_URL` in `k8s/frankfurt/secrets/secrets.enc.yaml:45`

No manifest in `k8s/frankfurt/apps/` sets a different Redis host (`grep -i redis k8s/frankfurt/apps/*.yaml`).

The SOPS ciphertext for `REDIS_URL` is 18 bytes (`ByvbdNk10AsibOmK5a0huWgs` base64-decodes to 18). AES-GCM preserves plaintext length, and `redis://redis:6379` is exactly 18 characters. So prod is almost certainly **`redis://redis:6379`: unauthenticated, one instance, shared by st-indexerd, st-api, st-ws-server, st-botd and st-ai.** (INFERRED from ciphertext length; the plaintext was not decrypted.)

The same technique gives:
- Prod `CONTENTION_BACKEND` = 5 bytes ⇒ `redis` (`secrets.enc.yaml:26`), so `coord:adm:{mint}` IS live in prod.
- `WALLET_LEDGER_GROUNDING_MODE` = 20 bytes ⇒ `shared_wallet_native` (`:13`).
- `WALLET_LEDGER_BACKEND` is **absent** from both the secret and `st-botd.yaml`, so it takes the default `in_memory` (`[main] crates/st-botd/src/main.rs:16-21`; `docs/architecture/st-botd.md:312`). The `walletfree:*` / `walletinflight:*` Redis ledger is therefore **not active in prod**. (INFERRED; secret not decrypted.)

Consumers and replica counts on this one Redis:

| Service | Replicas | Evidence |
|---|---|---|
| st-api | HPA min 2 / max 3 | `hpa.yaml:34,50` |
| st-ws-server | HPA min 2 / max 3 | `hpa.yaml:75-76` |
| st-botd | 1, Recreate, not autoscaled | `st-botd.yaml:1-16` |
| st-indexerd | 1 | `st-indexerd.yaml:13` |
| st-ai | 1 | `st-ai.yaml:34` |

Relevant prod env:
- `BOTS_IN_API=false`, so the bot engine runs only in st-botd (`st-api.yaml:256-258`).
- `ST_API_BOT_EVENTS_CHANNEL=critical` on st-api, rolled 2026-09-10 after the OOM loop (`st-api.yaml:156-166`). **[main-only]**: the rh manifest lacks it, though rh code supports it (`[rh] crates/st-api/src/botd_control.rs:1290`).
- `BOTS_PER_USER_CHANNELS=1` on st-botd (`st-botd.yaml:87-88`).

Scale-readiness overlays are not applied:
- `k8s/frankfurt/scale-readiness/README.md:3-12`.
- `2.6-lease-election.yaml:16-25` says the same-Redis Lua fence is currently *stronger* than a Kubernetes Lease, and that a Lease's only advantage is surviving a Redis bounce.

### 1.2 Staging (`k8s/staging`)

**Primary Redis**
- StatefulSet, 1 replica, `redis:7-alpine` (`[main] k8s/staging/data/redis.yaml:21-43`).
- AOF off, `--save ""` (**no persistence at all**), maxmemory 1536mb `noeviction`, lazyfree user/server del (`:53-64`).
- Resources: req 50m/512Mi, limit 500m/3Gi (`:69-94`).
- PVC 8Gi, headless Service, exporter present (`:114-137,149`).
- `nodeSelector workload: staging`.
- No auth, documented as `user default on nopass sanitize-payload ~* &* +@all` (`k8s/staging/apps/redis-seed-replica.yaml:14-16`). `REDIS_URL` ciphertext is 18 bytes (`staging/secrets/secrets.enc.yaml:41`), consistent with the same URL form. `CONTENTION_BACKEND` is 5 bytes ⇒ `redis` (`:23`).

**`redis-seed-replica`**
- Deployment, 1 replica, `--replicaof redis.staging.svc.cluster.local 6379`, `--replica-read-only yes`, no persistence, 2gb `noeviction` (`redis-seed-replica.yaml:39-84`).
- Exposed to the peered testing VNet through an **internal LoadBalancer** `redis-seed-ingress` (`:123-133`).
- Purpose: ft tenants HSCAN staging's `registry:snapshot` (`:5-9,21-25`). It holds a ~1.4GB full keyspace copy (`:28-30`).

### 1.3 Testing cluster (`k8s/testing`)

**Shared `testing` Redis**
- StatefulSet, 1 replica, AOF off, `--save ""`, 384mb `noeviction`, req 50m/256Mi, limit 300m/768Mi, PVC 4Gi, no exporter, no auth (`[main] k8s/testing/data/redis.yaml:17-87`).

**Tenant namespaces**
- Each gets its own in-namespace Redis, and `spawn.sh` hardcodes `REDIS_URL = redis://redis:6379` (`[main] k8s/testing/tenant/spawn.sh:721`).
- `CONTENTION_BACKEND` and `WALLET_LEDGER_GROUNDING_MODE` are copied from the source env (`spawn.sh:656`).

**Feed hub (`feed` namespace)**
- Deployment `redis`, 1 replica, `redis:7.4-alpine` (the only 7.4 pin). `--save "" --appendonly no --maxmemory 192mb`.
- The only Redis in the repo with a pub/sub output-buffer limit (`client-output-buffer-limit "pubsub 32mb 8mb 60"`) and the only one with **`--requirepass`** (`[main] k8s/testing/feed/feed.yaml:49-68`).
- Internal LB `redis-relay-ingress` (`:105-115`).
- Staging pushes once into this hub; the `pulse-fanout` Python relay does `psubscribe("*")` on the hub and republishes into `pt` tenant Redises (`feed.yaml:1-16`; `fanout.py:88,276`).
- Streams are not pub/sub, so `botcmd:*` is never relayed. Every pub/sub control channel is.

**[rh-only]** `k8s/testing/evm/evm-lane.yaml`:
- st-indexerd-evm uses the tenant's `REDIS_URL` with `ST_EVM_CHAIN=robinhood` (`[rh] :285,298-300`).
- A second workload reads `REDIS_URL` with `optional: true` (`:359,372-374`).

### 1.4 Summary: how many Redises?

| Environment | Redis instances |
|---|---|
| Prod | **one** (`trenchers/redis-0`) |
| Staging | one primary + one read-only seed replica |
| Testing | one shared + one per tenant + one feed hub |

Nowhere is there Sentinel, Cluster mode, a promotable replica, AOF, or a PDB. Only the testing feed hub has auth.

---

## 2. Inventory: keys, streams, locks, Lua (serving crates)

Legend for Class: **C** cache, **E** ephemeral state, **Q** queue, **L** lock/lease, **ID** idempotency, **RL** rate limit, **$** money/ledger state, **SOLE** sole copy of data, **SYNC** cross-process sync mechanism.

"Persistence expectation" is what the code assumes. Prod actually gives RDB up to 15 min stale; staging and testing give none.

### 2.1 Bot control plane (st-api ⇄ st-botd)

| Key | Type | Writer | Reader | TTL / bound | Class | Persist expectation | Notes |
|---|---|---|---|---|---|---|---|
| `botcmd:{region}` (prod `botcmd:us-east`) | **Stream**, group `botd` | st-api `BotdControlPublisher`: `XADD … MAXLEN ~ 10000` in a spawned task (`[main] crates/st-api/src/botd_control.rs:52,695-735,811-850`); ordered variant aborts the remainder on failure (`:722-730`) | st-botd `spawn_control_consumer`: `XGROUP CREATE … $ MKSTREAM` (`[main] crates/st-botd/src/control.rs:612-623`), `XAUTOCLAIM` min-idle **0** from `0-0` (`:93,650-658`), `XREADGROUP >` block 5000ms count 64 (`:87-89,682-686`), XACK on Ok **or** Err (`:30-36`) | ~10k entries, no TTL | **Q + $ + SOLE** (in-flight manual buy/sell exist nowhere else) | Expected durable across consumer crash, **not** across Redis loss | Consumer name is `format!("{region}-{}", std::process::id())` (`control.rs:557`). If the container PID is always 1, every pod incarnation shares one consumer name (UNVERIFIED: depends on the image entrypoint). Stale-seq fence `last_applied_seq` is **RAM-only** (`:23-28,358,511,559`). Manual position cmds are dropped if older than 30s (`:107,392-417`). `publish_failure_recovery` states Open/ClosePosition have no healer (`botd_control.rs:858-870`). Publisher holds `Arc<AsyncMutex<ConnectionManager>>` (`:561,568,699,825`), so every XADD serializes behind one mutex and, with no response timeout, a black-holed Redis stalls all queued control publishes. |
| `botd:status:{region}` | string (JSON `BotdStatusDoc`) | st-botd `RedisStatusSink` `SET … EX 120`, every 2s (`[main] crates/st-botd/src/status.rs:105-113,149`; `st-common/src/bot_channels.rs:487`) | st-api `BotdStatusReader::fetch_doc` GET with a 1s in-proc cache (`botd_control.rs:56,942-990`) | TTL 120s; staleness judged at 6s (`bot_channels.rs:459`) | **E + SYNC** (liveness honesty) | none | Missing or stale ⇒ `engine_offline` (`botd_control.rs:1141-1148`). The prior-trace correction (TTL 120, not 10) still holds. |
| `botd:watching:{bot_id}` (legacy array) | string | st-botd, atomic MULTI with doc key; DEL'd in the same MULTI (`status.rs:284-310,325-329`) | st-api `watching()` fallback (`botd_control.rs:1075,1107`) | `EX 15` (`bot_channels.rs:490`) | E | none | — |
| `botd:watching_doc:{bot_id}` | string (JSON `{buys_paused, entries}`) | st-botd (`status.rs:304-309`) | st-api (`botd_control.rs:1089-1105`), gated on status freshness (`:1061-1073`) | `EX 15` | E | none | — |
| `coord:adm:{mint}` | zset, member `bot\|sol\|prio`, **Lua `ADMIT_LUA`** | st-sniper `RedisContentionTracker` inside st-botd (`[main] crates/st-sniper/src/coordinator.rs:344,374-381`), selected by `CONTENTION_BACKEND=redis` (`crates/st-botd/src/lib.rs:205-215`) | same | `PEXPIRE admission_ttl` | **L/SYNC** (per-bot buy dedup across engines) | none | **Live in prod** (inferred `CONTENTION_BACKEND=redis`, §1.1). Fail-closed on an unknown return. Single-replica st-botd means it currently dedups nothing cross-node; it becomes load-bearing only at >1 engine. |
| `walletfree:{u}`, `walletinflight:{u}` (hash), `walletfloor:{u}` (hash), `walletseq:{u}` | string/hash; **Lua** `RESERVE/COMMIT/CONFIRM/RELEASE/CREDIT/SET_FLOOR/REAPER/RESYNC` | st-sniper `RedisWalletLedger` (`[main] crates/st-sniper/src/wallet_ledger.rs:1265,1307-1319,1517,1559,1625,1680,1706,1734`) | same | no TTL | **$ + SOLE** (inflight reservations) | durable | **Dormant in prod.** `WALLET_LEDGER_BACKEND` is unset ⇒ `in_memory` (`st-botd/src/main.rs:16-21`). `BootGuard` refuses >1 replica with the in-memory ledger (`st-botd/src/lib.rs:219-236`). Becomes the hardest multi-region constraint the day it is switched on. |

### 2.2 Bot event bus (pub/sub)

| Channel | Publishers | Subscribers (prod config) | Bound / backpressure | Class |
|---|---|---|---|---|
| `bots:events` (aggregate) | st-botd `spawn_bot_events_publisher`: pipelined batches ≤128, 2 attempts @100ms, then DROP counted (`[main] crates/st-botd/src/events.rs:137-146,381-403,452-461,782-812`). st-api `publish_dual` (`botd_control.rs:1426-1453`). st-api `portfolio_pnl::publish_bots_event` (`portfolio_pnl.rs:259,284`), leader-gated by `portfolio:pnl:leader` | **None in prod.** ws-server hard-codes `bot_per_user = true` and skips the aggregate subscribe (`[main] crates/st-ws-server/src/main.rs:248-249,328-330`). st-api uses `critical` (`st-api.yaml:165-166`). The aggregate path is still compiled (`redis_bridge.rs:494-562`; `botd_control.rs:1409-1413`). | Producer side: bounded mpsc critical 1024 / bulk 4096 with `try_send` drop (`events.rs:124,131,520-521,660-690`). | pub/sub bus; carries ~5.8k msg/s of `bot_watch_update` to zero prod subscribers (`st-api.yaml:157-159`) |
| `bots:events:critical` | st-botd, for `channel_class == Critical` (`events.rs:469-475`); st-api `publish_dual` (`botd_control.rs:1444-1446`) | st-api every replica, `start_bots_events_subscriber` (`botd_control.rs:1272-1340`) → local `event_tx` → notification writer, analytics, gamification, alert tap | Client-side: redis-rs **unbounded** channel; `event_tx.send` is non-blocking broadcast, so the drain is fast but memory is unbounded if the task stalls. Server-side: default 32mb/8mb-60s pubsub limit would disconnect a slow reader. | pub/sub bus, **money-truth notifications** |
| `bots:events:{user_id}` | st-botd, when `BOTS_PER_USER_CHANNELS=1` (`events.rs:476-483`); st-api `publish_dual` (`botd_control.rs:1447-1449`) | st-ws-server `start_bot_user_channels`: one pubsub connection per pod, `SUBSCRIBE`/`UNSUBSCRIBE` per connected user via a hook queue of 8192 `try_send` (`[main] crates/st-ws-server/src/redis_bridge.rs:1496-1640`). **Not** PSUBSCRIBE: the `"bots:events:*"` const is only a metric label (`:1504`). | Hook overflow drops the online/offline signal, so that user gets no bot frames until reconnect (`:1505-1528`). Pub/sub has no replay. | pub/sub bus (routing) |

Event classification: `queue_class` / `channel_class`. `BotWatchUpdate` and `BotPositionTick` (unless `tier_changed`) are `ShedFirst`; everything else is `Critical` (`[main] crates/st-common/src/bot_channels.rs:121-205`).

### 2.3 Leader locks / leases (st-api; st-botd holds none)

| Key | Mechanism | TTL / renew | Gates | Failure posture | Evidence |
|---|---|---|---|---|---|
| `st-api:writers:leader` | `SET NX EX 15`, renew every 5s by plain `SET EX` after GET-compare (not atomic) | 15s / 5s | fee mirror + jito tip mirror (`fee:updates`, `tip:updates`, `fee:recommendation`), sol_price_feeder (`price:SOL_USD`), kolscan + in-house KOL leaderboard, price_publisher (`price:updates`), notification/points/gamification writers | **Sticky**: a Redis error keeps the last state (`leader.rs:104,129,151-152`). No fencing (`:31`). A partition means a double-leader window. The manifest acknowledges a DOUBLE during a Redis fault (`st-api.yaml:107-109`). | `[main] crates/st-api/src/leader.rs:45-51,114-152`; `main.rs:350,372,387,706,734,1987` |
| `portfolio:pnl:leader` | SET NX + **Lua CAS PEXPIRE** | 30s / 10s | `UserPnlTicker` (publishes `bots:events`) | Consecutive refresh errors step down (`portfolio_pnl.rs:1294-1300`) | `portfolio_pnl.rs:97-99,1276,1290-1320` |
| `walletstream:leader` | SET NX + Lua CAS PEXPIRE | 30s / 10s | Atlas `wallet_stream` → `grpc:wallet:*`. Shuts itself down when the LaserStream tracked-wallet lane owns coverage (`st-api.yaml:259-262`). | — | `wallet_stream.rs:69-71,637,648-664` |
| `deposit:ledger:leader` | SET NX EX | — | deposit poller | — | `deposit_ledger.rs:228,805,823` |
| `xtracker:leader` | SET NX EX | — | X poller → `x:events` | — | `providers/x_poller.rs:48,456` |
| `kolscan:warm:leader` | SET NX EX | — | KOL scan warmer | — | `kol_scan_warmer.rs:47,171` |
| `wt:recon:lock:{wallet}` | `SET NX EX 900` + compare-and-delete **EVAL** | 900s | paid wallet-reconcile walk | **Fail closed** | `wallet_ledger/reconcile.rs:1342,1388,1414` |
| `swap:intent:lock:{u}:{intent}` | `SET NX EX` | short | single-settle of `/complete` | refuses rather than double-settles | `client_signing.rs:1457-1465,1587-1588` |
| `ai:mint_lock:{u}` **[main-only]** | SET NX + Lua renew (GET==token → PEXPIRE) + Lua release (GET==token → DEL) | 30s, heartbeated | AI/arena bot mint serialization per user | renewal failure ⇒ holder loses exclusivity | `live_confirm.rs:82,117,560-655` |
| `indexer:leader` (read-only context) | SET NX PX + Lua fence (indexer) | — | st-indexerd singleton | — | `[main] crates/st-indexer/src/leader.rs:10,35,569` |

### 2.4 Trade path: idempotency, intents, rate limits

| Key | Type | Writer/reader | TTL | Class | Failure posture | Evidence |
|---|---|---|---|---|---|---|
| `swap:idem:{scope}{u}:{key}` | string, `SET NX EX 900`, outcome `SET EX 900` | st-api `routes/trades.rs:865-868` → `swap_idempotency::claim` | 900s | **ID ($)** | **Claim fails OPEN** (`swap_idempotency.rs:202-253`). A held-claim read error refuses (`:289-318`). With no response timeout, a black-hole **hangs** instead of failing open. | `swap_idempotency.rs:69,197,221-253,343` |
| `swap:intent:{u}:{intent}` | string (serialized v0 msg + validated payload) | st-api `/trade/swap/prepare` `store_intent` → `/complete` `load_intent` (`router.rs:758-759`) | 900s real / 200s warm | **$ + SOLE** | store failure is fatal to prepare; a lost record means a landed trade is never recorded (PnL wrong) | `client_signing.rs:1109-1133,1454,1491-1530,1548` |
| `swap:intent:open` | zset, score = blockhash expiry | ZADD best-effort; sweeper ZRANGEBYSCORE / ZREM | unbounded, swept | E (anti-silence index) | — | `client_signing.rs:1466,1521-1529,1698-1711` |
| `rl:user:{subject}:{group}` | zset sliding window, atomic MULTI (ZREMRANGEBYSCORE, ZADD, ZCARD, EXPIRE) | st-api `check_rate_limit[_subject]`. Subjects include user uuid, `authip:{ip}`, `pubip:{ip}`, `addr:{pubkey}`, and **[main-only]** `refreship:{ip}`, `authuser:{uid}` | window+1 s | **RL** | Fails OPEN on error (`rate_limit.rs` `decide(None)`); throttled outage log. A black-hole hangs the request (no timeout). Shared with Python st-ai `ai_chat` window (`:134-139`). | `rate_limit.rs:146-235`; `routes/auth.rs:143,556,634-635,673`; `routes/trackers.rs:1724`; `routes/wallets.rs:311` |
| `alert:rl:{u}:{type}` | string | alerts / portfolio_snapshot | TTL'd | RL | best-effort | `alerts.rs:585`; `portfolio_snapshot.rs:641` |
| `wt:recon:budget:{day}`, `wt:recon:user:{day}:{u}`, `wt:prewarm:user:{day}:{caller}` | counters via **EVAL** | st-api reconcile | 172,800s | RL / cost budget | fail closed | `reconcile.rs:1477-1479,1482,1525-1528` |
| `wt:warm:{wallet}` | `SET NX EX` | reconcile | cooldown | ID/dedup | skip | `reconcile.rs:1548` |
| `swallet:nonce:{u}` | string, SET then **GETDEL** | session_wallets | 300s | ID (single-use nonce) | error ⇒ 500 | `session_wallets.rs:144,147,225` |
| `ai:live_confirm:{u}:{tok}`, `ai:live_confirm_ix:{u}`, `ai:spawn_key:{u}:{k}` (also backs `arena-clone:{k}` claims **[main-only]**), `ai:live_spawn_rate:{conv}` | string/zset | st-api `ConfirmStore` | 300s | ID + RL for AI-initiated live bots | mixed | `live_confirm.rs:64-117`; `routes/arena_clone.rs:207-211,270` |
| `tracker:wspub:{wallet}:{sig}:{u}` | SET NX EX pipeline | wallet_tracker cross-replica WS publish claim | 120s | ID | dup frames | `wallet_tracker.rs:598,1985-1996` |
| `tracker:bf:{u}:{wallet}` | SET NX EX 6h / DEL | wallet_tracker backfill one-shot | 6h | ID | — | `wallet_tracker.rs:2027,2061-2074` |
| `tracker:balrefresh:wallet:{w}`, `trackers:balrefresh:{u}` | SET NX debounce | wallet_tracker / trackers route | 30s; 45s or 300s (LaserStream) | dedup | — | `wallet_tracker.rs:1590-1591`; `routes/trackers.rs:102-103,153` |

### 2.5 Caches read or written by serving crates

All are **C** and safe to lose unless noted.

| Key | Writer → reader | TTL | Evidence |
|---|---|---|---|
| `registry:snapshot` (hash mint → gzip card) | indexer → st-api `wallet_scan` HGET/HMGET (first rung of the no-Birdeye price resolver; also the order-executor price poll) | none | `wallet_scan.rs:39,594,617`; `order_executor.rs:14-16` |
| `chain:blockhash` (hash) | indexer → st-api `RedisBlockhashProvider` HMGET, injected into the swap executor and solana_client (money-path cache) | none | `chainmeta.rs:38,63`; `main.rs:944,1161` |
| `pumpswap:pools`, `meteora:pools` (hash) | indexer pool_book → st-engine via `st_db::redis_kv::hget_string` (mandatory deadline) inside st-api and st-botd | none | `st-common/src/redis_keys.rs:11-54`; `st-db/src/redis_kv.rs:25-40`; `st-botd/src/lib.rs:192` |
| `price:SOL_USD` | st-api sol_price_feeder (leader) → many | 30s | `providers/sol_price_feeder.rs:4,31`; `main.rs:697-708` |
| `fee:recommendation` | st-api fee mirror (leader) | 5s | `fee_calculator.rs:48,103` |
| `chain:sol:{w}`, `chain:spl:{w}`, `chain:spl:gen:{w}` | st-api, **Lua SET_IF_NEWER (slot CAS)** and a generation CAS | 15s/30s logical, ×4 physical | `wallet_chain_cache.rs:58-93,295-323,745-770` |
| `portfolio:active` (zset), `portfolio:pnl:dirty` (set, SADD/SPOP) | st-api portfolio_pnl | active 90s prune | `portfolio_pnl.rs:90-93,130,206-235,1121,1242` (E / work set) |
| `portfolio:swaphist:{w}`, `portfolio:transfers[:v2]:{w}` | st-api | 90s (×3 physical), 60s | `routes/portfolio.rs:583-594,692,4015,4064-4065` |
| `trackers:transfers:{u}`, `trackers:transfersw:{a}`, `trackers:monitor:{u}[:fresh\|:backfilled]`, `trackers:scan[:balance]:{u}:{w}`, `trackers:scancore:*`, `trackers:scanw[core]:{a}`, `monitor:tokencreated:{mint}` | st-api | 30–3600s | `routes/trackers.rs:285,423,520,565-581,768,796-822,1237-1627` |
| `supply:{mint}` | st-api | 3600s | `supply_cache.rs:48,51` |
| `das:hit:{mint}` | st-api | 7d | `das_hit.rs:48,57` |
| `das:miss:{mint}` | st-api | 3×backoff | `das_verdict.rs:58,61` |
| `analysis:{mint}`, `traders:{mint}:{limit}`, `migrations:{limit}`, `ai:market:walletwarm:{w}` | st-api internal_ai | — | `routes/internal_ai.rs:1283,1785,2465,3209` |
| `wallets:solbal:{pk}` | st-api | 10s | `routes/wallets.rs:275,302` |
| `tokens:watchlist_count:{mint}` | st-api | 300s | `routes/watchlist.rs:25,120` |
| `x:top_subscriptions` | st-api | 60s | `routes/x.rs:45-46` |
| `rewards:v1:{u}` | st-api | 60s | `routes/rewards.rs:72-75` |
| `kols:leaderboard:{daily\|weekly\|monthly}` | st-api kolscan + in-house (leader); indexer `kol_reconciler` | 7d | `providers/kolscan.rs:45,51`; `providers/kol_leaderboard.rs:96,124` |
| `sol_usd_backfill:complete:{src}` | st-api (E watermark) | none | `sol_usd_backfill.rs:974` |
| `wallet:created:{creator}` (zset) | indexer `fanout/wallet_index.rs` (cap 500, 30d) → st-api `routes/wallets.rs:214` ZREVRANGE. **No backfill.** | 30d | `st-indexer/src/fanout/wallet_index.rs:33,37` |
| `tokens:meta:{mint}` | read by `routes/wallets.rs:226`; only writer is the dead pumpportal_subs | — | see §2.8 |
| `leaderboard:{manual:\|bots:\|}{daily:D\|weekly:W\|monthly:M\|alltime}` (zset ZINCRBY) | st-gamification in st-api, writers-leader gated | 2d / 14d / 62d / **never** | `st-gamification/src/leaderboard.rs:87-93,191-209`. **SOLE** for period rankings: ZINCRBY result discarded (`let _:`) and no rebuild path. |
| `ops_view:enabled` | st-api `SET EX` lease → ws-server GET (`ws_route.rs:221`; `redis_bridge.rs:412`). Absent = off, **fails closed**. | lease | `st-common/src/ops_view.rs:24` (SYNC / kill switch) |

### 2.6 Pub/sub channels consumed or produced by serving crates (main)

| # | Channel | Producer | Subscriber(s) | Payload | Status |
|---|---|---|---|---|---|
| 1 | `pulse:events` | indexer | ws-server `start_pulse_events_channel` (zero-parse envelope `mint\|{json}`, `redis_bridge.rs:667-773`); **st-api `price_publisher` on every replica** (drains the whole firehose; only the leader republishes) (`price_publisher.rs:41,65-104`) | text | live |
| 2 | `room:events` | indexer | ws-server (`redis_bridge.rs:1160-1250`), binary `mint\|msgpack`, seq tracker cap 8192 (`:1267`) | binary | live |
| 3 | `board:pulse` | indexer (fenced) | ws-server `/pulse` relay (`redis_bridge.rs:1353-1480`) | text | live |
| 4 | `signals:trades` | indexer | st-botd bot_engine `spawn_signals_dispatcher` (`st-sniper/src/bot_engine.rs:4773-4846`) | JSON `SignalsEvent` | live, **the bot trigger path** |
| 5 | `blockhash:updates` | indexer chainmeta | ws-server (`redis_bridge.rs:324-334`) | `TradingEvent` | live |
| 6 | `price:updates` | st-api price_publisher (leader) (`main.rs:1987`) | ws-server (`:93-165`); st-api `order_executor` (`:500-504`); st-api `alerts` (`:301-305`) | `PriceUpdateMessage` | live. Stale doc: `order_executor.rs:19-22` still says "no publisher". |
| 7 | `fee:updates` | st-api fee mirror (leader) | ws-server (`:176-235`) | `TradingEvent` | live |
| 8 | `tip:updates` | st-api jito tip mirror (leader) | ws-server (`:342-352`) | `TradingEvent` | live |
| 9 | `bots:events` | botd, st-api | none in prod (§2.2) | `TradingEvent` | published, unconsumed |
| 10 | `bots:events:critical` | botd, st-api | st-api | `TradingEvent` | live |
| 11 | `bots:events:{u}` (family) | botd, st-api | ws-server per user | `TradingEvent` | live |
| 12 | `grpc:wallet:{w}` (family) | indexer (`st-indexerd.rs:435,713,4181,7130,7219`); st-api wallet_stream (leader, usually off) (`wallet_stream.rs:474,491`) | st-api wallet_tracker psub (`:1290`), st-api wallet_meta_consumer psub (`:260`), st-copytrade in st-api psub (`engine.rs:322,365`), ws-server psub (`redis_bridge.rs:83`) | `BusEvent` | live. **4 PSUBSCRIBE `grpc:wallet:*` per st-api replica ×2–3, plus 1 per ws-server pod.** |
| 13 | `grpc:botwallet:{pk}` (family) | indexer | st-botd `wallet_balance_consumer` psub (`st-sniper/src/wallet_balance_consumer.rs:74,125`) | `BusEvent::WalletSolBalance` | live |
| 14 | `wallets:control` | st-api wallet_tracker / xtracker / wallet_stream; st-copytrade | indexer `wallet_source`; st-api wallet_stream (`:242`); copytrade | JSON | live (SYNC) |
| 15 | `x:events` **(new vs prior)** | st-api `x_poller` (leader `xtracker:leader`) (`providers/x_poller.rs:441`) | st-api `XTracker` every replica (`xtracker.rs:232-234`) | JSON | live |
| 16 | `x:control` **(new vs prior)** | st-api route handlers (`xtracker.rs:131-142`) | st-api every replica (`xtracker.rs:272-274`) | JSON | live (SYNC) |
| 17 | `ops_view:control` | st-api (`ops_view.rs:144`) | ws-server (`redis_bridge.rs:382-491`) | text | live (SYNC / kill switch) |
| 18 | `config:invalidate:{ns}` (family) | st-api admin (`routes/admin.rs:434`) | every `LiveRuntimeConfig`: PSUBSCRIBE `config:invalidate:*` (`st-db/src/live_config.rs:115-168`) in st-api (`main.rs:1092`) and st-botd (`st-botd/src/main.rs:197`), with 5s polling fallback | text | live (SYNC) |
| — | `birdeye:sub_ref` | ws-server `RedisPublisherHook` (`main.rs:45-70`) | **nobody** | JSON | dead write |
| — | `token:*` (pattern) | nobody (Birdeye removed) | ws-server (`redis_bridge.rs:780-868`) | — | dead subscribe |
| — | `grpc:new_tokens` | **no producer found anywhere in `crates/`** (no `BusEvent::NewToken {` construction outside tests) | ws-server (`redis_bridge.rs:78`); st-api `SniperEngine` (`st-sniper/src/engine.rs:40,246,295`; `st-api/main.rs:1324-1331`); st-botd bot_engine (`bot_engine.rs:145,2076`) | — | dead |
| — | `grpc:pump_trades` | none | ws-server (`:79`); bot_engine (`:146,2085`) | — | dead |
| — | `grpc:raydium_pools` | none | ws-server (`:80`) | — | dead |
| — | `pulse:new_listings`, `whale:trades`, `pf:state:new`, `pf:state:final_stretch`, `pf:state:migrated` | none (indexer explicitly has "no legacy `pf:state:*`", `st-indexerd.rs:16`) | ws-server `start_pulse_channels` (`redis_bridge.rs:575-595`) | — | dead (5 subscriptions) |
| — | `grpc:account:{pk}`, `grpc:slots` | wire-defined only (`st-bus/src/events.rs:229,231`) | none | — | unpopulated |
| rh | `robinhood:pulse:events` **[rh-only]** | st-indexerd-evm (`[rh] crates/st-indexerd-evm/src/publisher.rs:387,424`) | ws-server `start_pulse_events_channel_for_chain` per `WS_CHAINS` (default `robinhood`) (`[rh] st-ws-server/src/main.rs:294-305`; `redis_bridge.rs:667-705`) | envelope | rh live |
| rh | `robinhood:holders:wanted` (zset) **[rh-only]** | EVM API side | st-indexerd-evm `wanted.rs:109,148,292` | — | rh |
| rh | reserved `{chain}:room:events`, `{chain}:signals:trades`, `{chain}:board:pulse`, `{chain}:trenches:row_update[:col]`, `{chain}:wallet:created:{c}` **[rh-only]** | constructors only | — (ws-server room relay is Solana-only in rh, `[rh] redis_bridge.rs:1209-1217`) | — | reserved |

**Counts [main]:**
- **18 live channel names or families**, 8 of which are pattern families (`bots:events:{u}`, `grpc:wallet:*`, `grpc:botwallet:*`, `config:invalidate:*`, etc.).
- **11 dead**: 1 dead publish (`birdeye:sub_ref`) plus 10 subscribed-but-never-published (`token:*`, 3× `grpc:*`, `pulse:new_listings`, `whale:trades`, 3× `pf:state:*`, and `bots:events` aggregate has publishers but no prod consumer).
- **2 unpopulated** wire-defined channels.
- **1 Stream + 1 consumer group.**
- **Lua scripts:**

| Crate | Scripts |
|---|---|
| st-api (**6**) | portfolio_pnl leader renew; wallet_stream leader renew; wallet_chain_cache SET_IF_NEWER + CAS; wt:recon lock release; wt:recon budget; wt:prewarm |
| st-api **[main-only]** (2) | ai:mint_lock renew + release |
| st-sniper (**9**) | ADMIT; wallet_ledger RESERVE/COMMIT/CONFIRM/RELEASE/CREDIT/SET_FLOOR/REAPER/RESYNC |

- **Leader locks:** 6 st-api locks plus `indexer:leader`. The locks and money-critical SET NX (`swap:idem`, `swap:intent:lock`, `wt:recon:lock`, `ai:mint_lock`, `swallet:nonce` GETDEL, `tracker:*` claims) are listed in §2.3–2.4.

**Message classes (what crosses Redis):**

| Wire type | Members | Evidence |
|---|---|---|
| `TradingEvent` | **44 variants**, same count in main and rh: PriceUpdate, FeeRecommendation, BlockhashUpdate, JitoTipFloor, TradeExecuted, OrderTriggered, OrderFilled, OrderFailed, NewTokenDetected, WalletActivity, TrackedWalletActivity, TrackedWalletPositionUpdate, TrackedWalletBalancesRefreshed, UserPositionTick, UserBalanceUpdate, UserHoldingUpdate, TwitterTweet, TwitterProfileUpdate, AlertTriggered, SystemAlert, BotCreated, BotFunded, BotStarted, BotPaused, BotArchived, BotTradeOpened, BotPositionTick, BotWatchUpdate, BotTradeSubmitted, BotTradeClosed, BotLog, BotError, BotBuyRejected, BotBuyClamped, BotBuysPaused, BotBuysResumed, BotConfigUpdated, PulseNewListing, PulseWhaleTrade, TokenPriceTick, TokenTrade, TokenStats, PfStateUpdate, PulseEvent | `[main] st-common/src/types.rs:2400-3370`; `[rh] :2319-3191` |
| `BusEvent` | **8 variants**: NewToken, PumpTrade, RaydiumPool, WalletTransaction, WalletMeta, AccountUpdate, WalletSolBalance, SlotUpdate. Only WalletTransaction, WalletMeta and WalletSolBalance are produced. | `st-bus/src/events.rs:53-218,224-231` |
| Other wire types | pulse envelope (text), room msgpack (binary), board frame, `SignalsEvent`, `PriceUpdateMessage`, `ControlCommand` (stream), `BotdStatusDoc` / `BotWatchingDoc` (keys), `x:events` / `x:control` JSON, `wallets:control` JSON, ops_view text | — |
| `EventClass` | 2 classes: Critical, ShedFirst | `bot_channels.rs:121-131` |
| WS client-facing enums | `ClientMessage` **13** in main / **14** in rh (+`SetPulseChains`); `ServerMessage` **9** (Connected, Ping, Event, Error, SnapshotRequired, UserResync, Subscribed, Unsubscribed, Response) | `[main] st-ws/src/manager.rs:326-409,464-537`; `[rh] :346-443,498-571` |

`st-ws` (lib) has no Redis connection. Its `price:{mint}`, `room:{mint}`, `token_data:{mint}`, `discover_top:{board}` strings are WS subscription names, not Redis keys (`[main] st-ws/src/manager.rs:2584-2657,3274`).

### 2.7 Pub/sub subscriber implementations and backlog bounds

Three subscriber shapes are in use.

**A. Raw `get_async_pubsub` + `on_message` loop**
- Used by: ws-server (every `start_*`), st-api botd_control, price_publisher, order_executor, alerts, xtracker ×2, wallet_stream control, st-db live_config, bot_engine signals.
- The stream pulls frames off the socket into redis-rs's **unbounded** channel (`redis-0.27.6/src/aio/pubsub.rs:395`). If the loop body is slow, backlog grows in process RAM with no cap.
- The server-side 32mb pubsub output limit never engages, because the client keeps reading the socket.
- This is the mechanism behind the st-api (2026-09-10, 1792Mi ×3 pods on aggregate `bots:events`, `st-api.yaml:156-159`) and st-ws-server OOMs.
- Mitigations in place: move st-api off the aggregate bus (`ST_API_BOT_EVENTS_CHANNEL=critical`); ws-server ingests per-user bot channels only.
- **Remaining unbounded firehose subscribers:** st-api `price_publisher` on every replica drains all of `pulse:events` (`price_publisher.rs:65-104`); ws-server `pulse:events`, `room:events`, `board:pulse`.
- Detection: `ws_event_loop_lagged_total` (`st-common/src/metrics.rs:2055`) and `ws_redis_sub_reconnects_total`.

**B. `st_bus::RedisSubscriber`**
- Adds a bounded `mpsc::channel(buffer)` and forwards with `tx.send(event).await` (`[main] st-bus/src/fanout.rs:101-147,158-204`).
- The await back-pressures the reader task. The redis-rs unbounded channel beneath it still grows, so the bound is illusory for memory.
- Buffers: ws-server `PUBSUB_BUFFER = 1024` (`redis_bridge.rs:20`); st-api wallet_tracker / wallet_meta_consumer / copytrade / sniper / wallet_balance_consumer each `SUBSCRIBER_BUFFER`.

**C. Split sink/stream** (ws-server per-user bot channels, `redis_bridge.rs:1545-1640`): same unbounded underlying stream.

Downstream in-process buffers:

| Service | Buffer | Evidence |
|---|---|---|
| ws-server | `broadcast::channel(4096)` (`BROADCAST_CAPACITY`); per-client buffer 256 (`CLIENT_BUFFER_SIZE`); lifecycle ring 16,384 | `main.rs:82-83,187,226-229` |
| st-botd publisher | critical 1024 / bulk 4096, drop-on-full counted `botd_events_dropped_total{reason}` | `events.rs:124,131,660-690` |

---

## 3. What breaks if Redis dies / restarts empty / restarts from RDB / partitions

Recovery semantics shared by the clients:
- **Boot:** st-api (`main.rs:338-342`), st-ws-server (`main.rs:191-194`) and st-botd (`main.rs:103-107`) each do `ConnectionManager::new(..).await.context(..)?`. **Redis down at boot = process exits** (crash-loop).
- **After boot:** everything else in ws-server is a spawned reconnect-forever loop returning `Ok(())` immediately (`redis_bridge.rs:85,165,235,334,352,491,562,595,773,868`, backoff 1s→30s `:29-35`). The prior trace's claim that "every `start_*().await?` propagates a failed initial subscribe" is **no longer true**; only the ConnectionManager is a boot dependency.
- **st-botd control consumer** builds a fresh ConnectionManager inside its retry loop (`control.rs:557-606`).
- **Health:** st-api `/health` PINGs with a timeout and reports degraded, not dead (`routes/health.rs:12,23,45-54,88`). The manifest moved the probe off `/health` because of Redis-freeze flaps (`st-api.yaml:386-388`).

### 3.1 Redis process dead (connection refused, fast errors)

| Service / function | Effect |
|---|---|
| **st-ws-server** | Sockets stay up; every Redis-fed plane goes silent. Pulse board (`board:pulse`), terminal rooms, pulse events, price/fee/tip/blockhash scalars, per-user bot frames, wallet activity, and the ops-view kill switch (fails closed, `ops_view.rs:110-115`). FE falls back to HTTP polling where it exists. On reconnect there is **no replay**: bot fills published during the gap are lost on the wire (`main.rs:238-247` comment), and rooms/board rely on resync or epoch adoption (`redis_bridge.rs:1267+,1353+`). New pods cannot start. |
| **st-api: trading** | `/trade/swap/prepare` fails (`store_intent` fatal). `/complete` for in-flight intents fails. `swap:idem` claim **fails open**, so retries can double-execute. Rate limits fail open. `chain:blockhash` falls back to RPC. `registry:snapshot` price rung falls back to DexScreener/Jupiter (credits, latency). Pool-book rescue rung declines to Jupiter. |
| **st-api: bots** | `botcmd` XADDs fail. Spawn/stop heal from the DB reconcile; **manual buy/sell from the UI are lost**. Bot status reads show `engine_offline`. `bots:events:critical` subscriber is down, so notifications, points and PostHog for bot fills are missed with no replay. |
| **st-api: leaders** | Sticky, so leaders keep producing. All followers stay followers, i.e. no split-brain on a clean outage. |
| **st-api: other** | `wt:recon` walks refuse (fail closed). Session-wallet nonce handshake 500s. AI live-confirm and spawn fail. Leaderboard ZINCRBY silently drops points for the period boards. Config invalidation falls back to 5s polling. |
| **st-botd** | Existing bots keep trading. `signals:trades` subscriber is down, so **bots receive no new signals and do not buy**. Contention ADMIT fails closed (`coordinator.rs`), which also blocks buys. Status heartbeat stops, so st-api reports offline. `bots:events` publishes drop after 2 attempts (counted). `grpc:botwallet` balance truth stops. Control consumer reconnects. In-memory wallet ledger unaffected (prod). |
| **st-indexerd** (context) | Loses `indexer:leader` renew and exits 70 (`k8s/frankfurt/scale-readiness/README.md`; indexer trace), stopping all ingest-to-bus. |

### 3.2 Redis restarts EMPTY (PVC lost, as on 2026-08-28, `redis.yaml:54-58`; or staging/testing, which have no persistence)

Everything in §3.1 during the outage, plus the following on return:

- **`botcmd:{region}`:** the group is recreated at `$` (`control.rs:616`), so every unconsumed command and the PEL are gone silently.
- **`swap:intent:*`:** any client that signed before the wipe gets "no such intent" on `/complete`, so a **landed trade is never recorded** (`client_signing.rs:1113-1118`). `swap:idem` in-flight claims vanish, so a retry re-executes.
- **`leaderboard:*` period zsets:** gone permanently (no rebuild). All-time is gone too (no reconciler).
- **`wallet:created:*`:** Dev-Tokens tab empty for all historical creators (no backfill).
- **`registry:snapshot`:** gone. The indexer must rehydrate (indexer trace). Until then st-api pricing falls to external providers, and ft tenants seeding from staging get a partial registry.
- **Leader keys:** gone, so a brief multi-leader window while replicas race. Sticky flags mean an old leader stays leader until another replica wins SET NX.
- **Coordination:** `coord:adm:*` admission windows reset (a double-admit is possible, but st-botd is single-replica so the impact is nil today). `rl:*` windows reset. `wt:recon:budget` resets, allowing one extra day of paid provider spend.
- **Ops view:** `ops_view:enabled` absent ⇒ off (fails closed, correct).
- **Wallet ledger** (if ever enabled): `walletinflight` loss means the first resync over-credits headroom (prior finding, still valid in code).

### 3.3 Redis restarts FROM RDB (prod default: snapshot up to ~15 min old)

This is not analysed anywhere in the repo.
- **`botcmd` stream:** the group's `last-delivered-id` rewinds to the snapshot. `XREADGROUP >` re-delivers every command entered after it; the PEL is restored as of the snapshot and `XAUTOCLAIM` min-idle 0 re-claims it (`control.rs:650-658`).
  - Spawn/stop replays are dropped by the RAM seq fence *if st-botd did not also restart*, else re-applied and then corrected by the DB reconcile.
  - Manual Open/ClosePosition are protected **only** by the 30s age gate (`control.rs:107,392-417`), which does its job here.
- **Leader keys:** resurrect only if unexpired at load. Expired TTLs are discarded on load.
- **`registry:snapshot`:** resurrects ≤15 min stale. The indexer must overwrite it (indexer trace; see the 2026-08-11 durable-corruption note `redis.yaml:116-125`).
- **`swap:idem` / `swap:intent`:** keys from ≤15 min ago resurrect. That is harmless: an idem outcome replays correctly, and an intent may still be completable.

### 3.4 Partition / black-hole (packets dropped; pod IP vanished; the node live-migration class of incident)

- **No response timeouts anywhere** in the serving crates (§0), except:
  - `st_db::redis_kv::hget_string` (mandatory deadline, `redis_kv.rs:31-38`)
  - st-api `/health` PING (`health.rs:47`)
- Every other Redis call **hangs until TCP gives up (minutes)**. The manifest observed ~3 min on a pod recreate (`redis.yaml:59-65`).
- Consequences:
  - **The fail-open / fail-closed postures above do not fire.** Rate-limited routes, `/trade/swap/prepare`, `swap:idem` claim and `wt:recon` all **hang** rather than error. Every st-api request touching Redis stalls, which ties up Axum tasks and DB pool connections held across those awaits (UNVERIFIED which handlers hold a DB conn across the Redis await).
  - `BotdControlPublisher`'s single `AsyncMutex<ConnectionManager>` means all XADD tasks queue behind the first hung one (`botd_control.rs:561,699,825`), piling up spawned tasks.
  - st-api leaders are sticky, so no failover happens on the leader side. Once the lock expires server-side (15–30s), a replica that *can* reach Redis would take over while the partitioned one still believes it leads: **double leader**, no fencing (`leader.rs:31`).
  - st-botd status keys expire (120s TTL). st-api on the healthy side marks the engine offline while it may still be trading.
  - Pub/sub subscribers see no data and no error, so they do not reconnect until TCP keepalive/timeout. The WS appears connected but silent; `WsRedisReconnectStorm` fires only after the socket errors.
- **Region partition** (hypothetical multi-region, one central Redis): every `SET NX` / Lua / leader key above assumes one Redis. Splitting Redis per region breaks `swap:idem`, `swap:intent:lock`, `coord:adm`, the (future) wallet ledger, all 6 st-api leader locks, `rl:*` and `wt:recon:budget`. `botcmd:{region}` is the only structure already region-sharded (`bot_channels.rs:227`).

---

## 4. Delta vs prior trace (`code-inventory-redis.md` @ robinhood `6661c87d5`)

| # | Prior claim | Now (`[main]` 3f057dbae unless noted) |
|---|---|---|
| 1 | "Chain-namespacing at `redis_keys.rs:148-193`" presented as the shared contract | **[rh-only].** `[main] st-common/src/redis_keys.rs` is 99 lines: pool-book hashes plus two scalar channels, no `channel_for`/`CHAIN_SOLANA`. rh adds 185 lines (`[rh] :100-284`). |
| 2 | "st-ws-server `redis_bridge.rs:498` subscribes `bots:events`" | Code exists but is **not started**: `bot_per_user = true` is hard-coded (`main.rs:248-249,328-330`). ws-server consumes only `bots:events:{u}`. |
| 3 | "Every st-api replica subscribes and deserialises the whole bus" | **Fixed in prod** by `ST_API_BOT_EVENTS_CHANNEL=critical` (`st-api.yaml:156-166`, 2026-09-10). Aggregate `bots:events` now has **no prod subscriber** but is still published at full rate. |
| 4 | "st-ws-server boot: every `start_*().await?` propagates a failed initial subscribe" | **Wrong now.** All `start_*` spawn reconnect loops and return `Ok(())`. Only `ConnectionManager::new` (`main.rs:192-194`) is a boot dependency. |
| 5 | Prod Redis "AUTH none" | Still true in the manifest. **New evidence:** the SOPS ciphertext length of `REDIS_URL` (18 bytes = `redis://redis:6379`) indicates no password in the URL (INFERRED). |
| 6 | "`coord:adm:{mint}` may not be active (default in_memory)" | Prod and staging `CONTENTION_BACKEND` ciphertext is 5 bytes ⇒ `redis` ⇒ **active** (INFERRED). |
| 7 | `walletfree:`/`walletinflight:` framed as "authoritative live-money state" | Code accurate, but **dormant in prod**: `WALLET_LEDGER_BACKEND` unset ⇒ `in_memory` (`st-botd/src/main.rs:16-21`); st-botd single replica (`st-botd.yaml:15-17`). |
| 8 | `pumpportal_subs` keys (`tokens:meta/new/about_to_migrate/migrated`, st-api writer of `wallet:created`) listed as live caches | **Dead**: `pumpportal_subs disabled` (`st-api/src/main.rs:762-767`). Also unlisted before: `tokens:vol:*`, `tokens:txs:*`, `tokens:last_column:*`. `routes/wallets.rs:226` still reads `tokens:meta:{mint}`, which has no live writer, so that hydration is a no-op. |
| 9 | Dead channels: `birdeye:sub_ref`, `whale:trades`, `grpc:pump_trades` | Dead set is larger: add `grpc:new_tokens` (no `BusEvent::NewToken` constructed anywhere, so st-api's `SniperEngine` and bot_engine NEW_TOKENS listener are idle), `grpc:raydium_pools`, `pulse:new_listings`, `pf:state:{new,final_stretch,migrated}` (indexer says "no legacy pf:state", `st-indexerd.rs:16`), `token:*` pattern. |
| 10 | Channel count "29 pub/sub channels" | [main]: 18 live names/families + 11 dead + 2 unpopulated (§2.6). |
| 11 | Not listed | New keys/channels: `x:events`, `x:control` (st-api xtracker, `xtracker.rs:36-38`); `tracker:bf:*`, `tracker:balrefresh:wallet:*`, `trackers:balrefresh:*`, `trackers:scan*`, `trackers:monitor:*`, `portfolio:swaphist:*`, `portfolio:transfers[:v2]:*`, `tokens:watchlist_count:*`. **[main-only]:** `ai:mint_lock:{u}` with 2 Lua scripts, `arena-clone:{k}` claims, rate-limit subjects `refreship:`, `authuser:`, `pubip:`, `addr:`. |
| 12 | "`authip:{ip}` string key, rate limit" | Not a key of its own: it is a *subject* inside `rl:user:{subject}:{group}` (`rate_limit.rs:204`; `routes/auth.rs:143`). |
| 13 | Leader list "6 st-api locks, sticky" | Still 6, but only `st-api:writers:leader` is sticky SET-EX renew. `portfolio:pnl:leader` and `walletstream:leader` use Lua CAS PEXPIRE and **step down on consecutive refresh errors** (`portfolio_pnl.rs:1290-1300`; `wallet_stream.rs:648-664`). |
| 14 | "`price:updates` … order_executor falls back to polling" | Producer is st-api `price_publisher` (leader, `main.rs:1987`), which subscribes to the **entire `pulse:events` firehose on every st-api replica** (`price_publisher.rs:65-104`). That is an unbounded-pubsub OOM surface the prior trace did not flag. The `order_executor.rs:19-22` doc still claims there is no publisher. |
| 15 | Not analysed | redis-rs has **no response timeout** by default, and no serving crate sets one, so a partition hangs rather than fails open or closed (§3.4). Pubsub is **unbounded** client-side (`pubsub.rs:395`). Server `client-output-buffer-limit` pubsub not overridden in prod (default 32mb/8mb/60s). |
| 16 | Not analysed | RDB-restore replays `botcmd` entries after the snapshot's last-delivered-id (§3.3). The botd consumer name uses PID, possibly always 1 (UNVERIFIED). `BotdControlPublisher` serializes all XADDs behind one `AsyncMutex` (`botd_control.rs:561`). |
| 17 | "Prod Redis on dataarm (redis.yaml)" and resource figures | Unchanged except placement is `dataarm8`, co-located with indexer (`redis.yaml:49-52,66-67`). Manifest header still claims "no durable money state lives here" (`:8-9`), contradicted by its own `:134-137` and by `swap:intent`. |
| 18 | Prior feed/testing table | Still accurate. Feed hub is the only Redis with `requirepass` and a pubsub buffer cap (`feed.yaml:64-68`). **[rh-only]** `k8s/testing/evm/evm-lane.yaml` wires st-indexerd-evm to the tenant Redis. |
| 19 | rh described as the superset tree | rh diverged at `232a2f0c2` (09-09): main is 342 commits ahead, rh 309. rh's prod manifest lacks the critical-channel switch. |

---


---

# Part C (Q4): ClickHouse

# Part C: ClickHouse (Q4) and freshness/volume metrics (Q10)

Trees: `[main]` = st-main @ 3f057dbae (origin/main, prod). `[rh]` = st-robinhood @ 379403d60.
Read-only trace, 2026-09-14. Line numbers verified at those SHAs.

**Branch-topology fact that changes how to read everything below:** `[rh]` is NOT a superset of `[main]`. `git merge-base --is-ancestor main rh` is false; 342 commits are on main and not on rh, and 309 are on rh and not on main (merge-base 232a2f0c2). So main has ClickHouse migrations that rh lacks (0053_candles_1m_year_retention, 0055_token_boosts), and the migration numbers collide between the two trees (see 4.3).

---

## Q4. ClickHouse

### 4.1 Prod deployment topology (`k8s/frankfurt/data/clickhouse.yaml`)

| Aspect | Value | Evidence |
|---|---|---|
| Kind / replicas | StatefulSet `clickhouse`, **replicas: 1** | [main] k8s/frankfurt/data/clickhouse.yaml:1353-1359 |
| Image | `clickhouse/clickhouse-server:24.8.14.39` | :1397 |
| Replication / Keeper / shards | **None.** No `<zookeeper>`, `<keeper>`, `<remote_servers>` or `<macros>` in either tree's k8s. No `Replicated*` engine in any migration (grep of `migrations/clickhouse/*.sql` outside comments finds nothing). No chproxy anywhere in k8s. | grep of both trees |
| Node | Dedicated pool via `nodeSelector workload: clickhouse` + NoSchedule toleration (chpoole4, E4ps_v6 ARM, 4 vCPU / 32 GB per the header comment) | :1383-1390, header :1344-1350 |
| Resources | requests cpu 2 / mem 24Gi; limits cpu 4 / mem 24Gi | :1453-1459 |
| Server memory | `max_server_memory_usage` 20 GB, `mark_cache_size` 2 GiB | :16-17 |
| Eviction | `cluster-autoscaler.kubernetes.io/safe-to-evict: "false"`, PDB `minAvailable: 1`, terminationGracePeriod 300s, 10s preStop, startupProbe budget 600s | :1373, :1776-1785, :1380, :1500-1503, :1481-1486 |
| Data disk | VolumeClaimTemplate `managed-premium` **512Gi** RWO (one Azure Premium SSD, zonal) | :1738-1746 |
| Storage policy `hot_cold` | volume `default` = local disk; volume `cold` = `blob_cached` (a `cache` disk over `azure_blob_storage`, account `trenchchcold`, container `ch-cold`); `move_factor 0.10`; cold volume `perform_ttl_move_on_insert=false`, `prefer_not_to_merge=true` | :144-151, :152-257, :259-320 (`:146`, `:290`, `:316`, `:319`) |
| Blob cache | `max_size 45Gi`, `cache_on_write_operations 1`, `cache_policy SLRU`, `slru_size_ratio 0.7` | :190-191, :252-253 |
| Ports | 8123 HTTP, 9000 native, 9363 Prometheus; headless Service | :1399-1401, :1786-1805 |
| Prometheus | server-native `/metrics` on 9363 (metrics, events, asynchronous_metrics, errors); ServiceMonitor 30s | :62-72, :1829-1845 |
| System log TTLs | text/trace/metric/... logs 3 days, query_log/part_log 7 days | :93-101 |
| **Backups** | Sidecar `altinity/clickhouse-backup:2.8.0`, `server --watch`; `REMOTE_STORAGE=azblob`, container `ch-backups` in the same `trenchchcold` account; `WATCH_INTERVAL=1h` (incremental), `FULL_INTERVAL=24h`, `BACKUPS_TO_KEEP_LOCAL=1`, `BACKUPS_TO_KEEP_REMOTE=180`, upload capped at 20 MiB/s, skips system tables; metrics on :7171 with a basic-auth ServiceMonitor | :1565-1690 (`:1566`, `:1617`, `:1637`, `:1679-1686`), :1869-1890 |
| Restore helper | Static PV/PVC `clickhouse-data-restored-pv` (32Gi, placeholder `volumeHandle`) | [main] k8s/frankfurt/data/clickhouse-static-pv.yaml:22-49 |

Whether the backup sidecar is actually running and producing restorable backups in prod is **UNVERIFIED** from code. The manifest carries it, but the repo docs disagree with each other about whether backups are live (prior audit §4). The memory note "prod CH has NO backups (P0)" predates this manifest state; it needs a live check (`clickhouse-backup list remote`, or the :7171 metrics).

Cold data and backups sit in the **same storage account**, so one account-level failure or deletion takes both the cold tier and the backups.

**Query guardrails (users.d, `default` profile):** `max_execution_time 600`, `max_concurrent_queries_for_user 56` (raised from 40 on 2026-08-26), `max_memory_usage 4 GB`, `max_memory_usage_for_user 12 GB`, spill thresholds 2 GB, temp-disk caps 8 GiB per query and 16 GiB per user. The `<constraints>` block sets ceilings: max_memory_usage ≤ 4.5 GB, concurrency 1..56, max_execution_time ≤ 1800 ([main] clickhouse.yaml:372-465, `:375`, `:386`). Two workload profiles, `st_interactive` and `st_background`, are defined with binding constraints (:502, :736), but **"Nothing selects them yet"** (:359, :488). A grep of the crates finds no `profile=st_*` anywhere.

**Users:**
- `trenchers` is the single service credential. The container sets `CLICKHOUSE_USER=trenchers` with `CLICKHOUSE_DEFAULT_ACCESS_MANAGEMENT=1` (:1405-1413). `CLICKHOUSE_URL/USER/PASSWORD/DATABASE` live in the shared `trenchers-secrets` Secret ([main] k8s/frankfurt/secrets/secrets.enc.yaml:21-25), which workloads mount with `envFrom` (for example [main] k8s/frankfurt/apps/st-api.yaml:76-78 and st-indexerd.yaml:80-81). So **every workload that mounts the Secret holds the full read-write CH credential**, and the indexer's writer, the indexer's readers and st-api all connect as `trenchers`.
- `st_ai_ro` is a read-only role for model-authored SQL. It uses profile `st_ai_sql` (readonly=2, max_execution_time 30), `networks ::/0`, and an allowlist of grants: `pulse.creates`, `pulse.graduations`, 17 identity/timing columns of `pulse.trades`, plus `system.tables` and `system.columns` ([main] clickhouse.yaml:1137-1150, :1293-1341).

**Staging** ([main] k8s/staging/data/clickhouse.yaml) runs 1 replica of `altinity/clickhouse-server:25.3.8.10042.altinitystable` pinned by digest (:210, :233). It has `max_server_memory_usage` 15 GB (:29), a 32Gi PVC (:354), no `hot_cold` policy and no backup sidecar (grep). **The CH version differs from prod** (25.3 Altinity vs 24.8 upstream).

**Testing (ft-*)**, [rh] only:
- The legacy `testing` namespace runs `st-indexerd` with `CH_READ_ONLY=true` against **ft-probe's** ClickHouse, using a `CLICKHOUSE_RO_USER` ([rh] k8s/testing/data/legacy-indexer.yaml:1-30, :116-124).
- `spawn.sh` can lend one tenant's CH to another as a borrower: it creates a time-bounded SELECT-on-`pulse.*` user ([rh] k8s/testing/tenant/spawn.sh:76-105, :575-582).
- The EVM lane has its **own** `clickhouse-evm` StatefulSet: 1 replica, `altinity/clickhouse-server:25.3.8.10042.altinitystable`, 64Gi, holding only the `pulse_evm` database ([rh] k8s/testing/evm/evm-lane.yaml:7, :121-147, :187).

### 4.2 Databases

- `pulse`: the Solana market store. It is the default DB (`CLICKHOUSE_DB=pulse` in the manifest :1402-1404; the code default is at [main] crates/st-indexer/src/persistence/clickhouse.rs:141).
- `wt`: the wallet-tracking ledger ([main] migrations/clickhouse/0026_wallet_tracking.sql:76). It was re-keyed with `chain` by 0050, which is a manual migration.
- `pulse_evm`: [main] has only `0051_pulse_evm_init.sql` (trades + watermark), and it is in the MANUAL list, so boot never applies it. [rh] has the full 0051-0072 family, also all MANUAL ([rh] crates/st-indexer/src/persistence/clickhouse.rs MANUAL list). In testing it is applied by `k8s/testing/evm/migrate.sh` to the separate `clickhouse-evm`.

### 4.3 Migration provisioning and numbering hazards

- **Boot provisioning.** `ensure_schema` ([main] crates/st-indexer/src/persistence/clickhouse.rs:5432) `include_str!`s the migrations: 0001-0005, 0007-0009, 0012-0013, 0015-0022, 0024-0027, 0029-0035, 0038-0039, 0041-0044, 0046-0048, 0052, **0053, 0055** ([main] :3272, :3889, :3907, :4025). The step is warn-and-continue.
- **MANUAL list, never applied at boot** ([main] :11023-11080): 0006 tiered storage, 0040 60d TTL, 0010 creates search index, 0028 repartition, 0036 trades projection, 0037 creates creator projection, 0050 wt re-key, 0051 pulse_evm. What prod actually has applied from that list is **UNVERIFIED from code**; it depends on hand runs.
- **Numbering collisions between the two trees:**
  - main `0053_candles_1m_year_retention.sql` vs rh `0053_pulse_evm_backfill.sql`
  - main `0055_token_boosts.sql` vs rh `0055_pulse_evm_holders.sql`
  - both trees have `0052_fee_claims.sql`, and rh also has `0052_pulse_evm_tokens.sql`
  - The 0055 header itself records that `scripts/check-migrations.sh` does not scan `migrations/clickhouse/`, so collisions are caught only by manual review ([main] migrations/clickhouse/0055_token_boosts.sql:100-117).

### 4.4 Table catalogue: `pulse` (Solana), live definition in [main]

The `chain` column appears only on `token_card` (as the sort-key prefix), on the four slot-ledger tables and on `trades_unpriced`. Every one of them has `DEFAULT 'solana'` ([main] 0047:110, 0043:110/204/262/276, 0046:109). **`pulse.trades`, `creates`, `graduations`, `transfers`, candles and all rollups have no chain column.**

| Table | Engine (version) | PARTITION BY | ORDER BY | TTL (effective) | Writer | Main readers | Evidence |
|---|---|---|---|---|---|---|---|
| `trades` | RMT(block_time) | toYYYYMMDD(block_time) | **(slot, signature, event_index)** | 60d TO VOLUME 'cold' (0040, MANUAL). Boot DDL says 30d DELETE; 0006 made it 30d TO VOLUME, also MANUAL. Skip indexes `idx_mint`, `idx_trader` bloom(0.01) GRANULARITY 4 | indexer writer loop | terminal candles/tape/traders/marks, search metrics, counter rebuilds, gap heal, pro-trader classifier, KOL leaderboard (st-api), AI market reads (st-api), consistency parity (st-api) | 0001:79,91,102-105; 0006:28-30; 0040:39-41 |
| `creates` | RMT(block_time) | toYYYYMMDD(block_time) at boot; `tuple()` only if 0028 was hand-applied | mint | none | writer | identity (st-api clickhouse_trades.rs:266), dev-tokens, search, marks | 0001:127-129; 0028:119-123 (commented runbook) |
| `graduations` | RMT(block_time) | as creates | mint | none | writer | marks, AI migrations read | 0001:147-149 |
| `transfers` | RMT(block_time) | toYYYYMMDD(block_time) | (mint, slot, signature, event_index) | 60d TO cold (0040, MANUAL) | writer | holders/backfills | 0004:61-64; 0040:52-53 |
| `wallet_transfers` | RMT(block_time) | toYYYYMMDD(block_time) | (owner, slot, signature, event_index) | ingest_time + 90d TO cold (0044, boot) | writer | wallet views | 0017:43-46; 0044:119-124 |
| `cohorts`, `coverage` | RMT(updated_at) | none | mint | 365d TO cold (0021, gated) | writer | completeness | 0002:41,55; 0021:118-127 |
| `watermark` | RMT(updated_at) | none | id (singleton) | none | writer | resume / J8a | 0003:40; 0048:77 |
| `holder_snapshots` | RMT(ts) | none | (mint, ts) | 180d TO cold (0021) | writer | search | 0004:81; 0021:111-113 |
| `wallet_links` | RMT(first_seen) | none | wallet | none | writer | insider/traders (`FINAL`) | 0004:94; traders.rs:1107; insider_reconciler.rs:71 |
| `exports` | RMT(exported_at) | none | (table_name, partition_day) | 365d TO cold | cold_export | - | 0005:39-40; 0021:132-134 |
| `holder_book` | MergeTree | none | (mint, snap_ts, owner) | snap_ts + 2h | writer | holders | 0007:27-29 |
| `candles_1s` | AggregatingMT | toYYYYMMDD(ts) | (mint, ts) | 30d DELETE, ttl_only_drop_parts | MV from trades | terminal candles | 0009:44-47; 0016:26-29 |
| `candles_1m` | AggregatingMT | toYYYYMMDD(ts) | (mint, ts) | **[main] 365d DELETE (0053, boot)**; [rh] still 30d | MV from candles_1s | terminal candles (`TERMINAL_CANDLE_1M_READ=1` in prod) | 0015:49-52; [main] 0053:52-53; st-indexerd.yaml:682-683 |
| `trade_rollup_5m` | AggregatingMT | toYYYYMMDD(bucket) | (mint, bucket) | 30d DELETE | MV | - | 0013:47-50 |
| `trader_pnl_daily` | AggregatingMT | toYYYYMM(day) | (mint, trader, day) | 90d DELETE | MV (`TRADER_PNL_MV=1`, cutover 2026-08-08) | traders rollup arm, classifier rollup | 0019:78-81; st-indexerd.yaml:545-548 |
| `mint_daily` | AggregatingMT | toYYYYMM(day) | (mint, day) | none | MV (`CH_MINT_DAILY_MV=1`) | mint_daily reads (`CH_MINT_DAILY_READ=1`) | 0022:187-189; st-indexerd.yaml:386-389, 503-504 |
| `mint_price_summary` | AggregatingMT | tuple() | mint | none | MV from candles_1s | ATH probe (`TERMINAL_ATH_SUMMARY_READ=0` in prod) | 0038:145-151; st-indexerd.yaml:696-697 |
| `shed_ranges` | RMT(shed_at) | toYYYYMM(shed_at) | (table, partition, min_slot, reason) | none | writer | shed_redrive | 0020:122-124 |
| `dex_orders` / `dex_checked` | MergeTree / RMT(checked_at) | none | (mint, order_type, payment_at, observed_at) / mint | none | writer | marks | 0029:202-203, 247-248 |
| `mint_decimals` + 3 audit tables | RMT(version) | none | mint etc. | none | writer | decimals truth | 0033:35-91 |
| `holder_state` / `holder_book_meta` | RMT(ver) | none | (mint, owner) / (mint) | none | writer | holder_state_reader.rs:812-849 | 0034:118-121, 181-182 |
| `pools` | RMT(ver) | none | (mint, venue, pool) | none | writer | pool_book | 0035:58-62 |
| `venue_reconciler_price_events` | MergeTree | none | (mint, observed_at) | 90d | venue_reconciler | - | 0042:116-118 |
| `slot_expected` | RMT(flushed_at) | toYYYYMMDD(flushed_at) | (slot, writer_epoch) | 90d | writer (ingest ledger) | slot_ledger audit | 0043:115-118 |
| `ingest_breaks` | RMT(updated_at) | tuple() | (kind, slot_from, slot_to) | none | audit job **and st-api** (consistency_parity.rs:447) | resync.rs:871 (`FINAL`) | 0043:206-208 |
| `slot_shortfall` / `_judged` | RMT(version / judged_at) | tuple() | slot | none | slot_ledger | slot_ledger.rs:2579-2583 | 0043:264-280 |
| `trades_unpriced` | RMT (no version) | toYYYYMMDD(block_time) | (reason, mint, slot, signature, event_index) | 30d | writer, flag-gated off | - | 0046:169-172 |
| `token_card` | RMT(ver) | tuple() | **(chain, mint)**; bloom on lower(symbol), ngram on lower(name) | none | writer | search_ch.rs:549, :611, :1824 (`FINAL`) | 0047:190-195 |
| `fee_claims` | MergeTree | none | (claimer, block_time, signature, event_index) | none | writer (`flush_fee_claims`, clickhouse.rs:8754) | marks.rs:1798 | 0052:120-121 |
| **`token_boosts`** ([main] only) | MergeTree | none | (mint, payment_at, boost_id) | none | writer (`flush_token_boosts`, clickhouse.rs:8917) | marks.rs:1838 (`LIMIT 1 BY boost_id`) | [main] 0055:119, :169-170 |
| `*_backfill_ledger` (mint_daily, trader_pnl) | created in code | - | - | - | backfills | read with `FINAL` | mint_daily.rs:511; traders.rs:255 |

**Solana MV graph** (all boot-applied):
- `trades → candles_1s_mv → candles_1s` (0009:57-58)
- `candles_1s → candles_1m_mv → candles_1m` (0015:59-60)
- `candles_1s → mint_price_summary_mv` (0038:150-151)
- `trades → trade_rollup_5m_mv` (0013:57-58)
- `trades → trader_pnl_daily_mv` (0019:90-91)
- `trades → mint_daily_mv` (0022:208-209)

Every MV insert rides the trades block's dedup token (below).

**`wt.*`** ([main] 0026 / 0041; 0050 re-keys it but is MANUAL):
- `fills`, `flows`, `user_feed`: RMT(ver), `PARTITION BY intDiv(slot, 216000)`, keyed `(wallet, chain, slot, …)`
- `user_wallet_position`, `user_daily`: AggregatingMT via MV from `user_feed`
- `subs`, `watch`, `shed`, `mint_mark`, `holdings`, `token_dim`, `wallet_coverage`, `token_identity`: RMT, all with `chain` in the key
- No TTLs (0026:288-290, 425-427, 626-628, 744-746, 825-827, 1099-1670; 0041:271-272, 338-339).

**`pulse_evm.*`** ([rh] full family; testing-only CH):
- `trades`: RMT(ver), `PARTITION BY toYYYYMMDD(block_time)`, `ORDER BY (chain, token, block_number, tx_hash, log_index)`, no TTL ([rh] 0051:272-278)
- `tokens`, `holders`, `token_holders`, `image_mirror`, `wallet_cohorts`: RMT(ver), `tuple()`, chain-first keys ([rh] 0052:126-131, 0055:84-89, 0056:127-129, 0066:67-69, 0070:39-41)
- `candles_1s` / `candles_1m`: AggregatingMT, 30d DELETE ([rh] 0058:87-90, 0060:28-31)
- `trader_daily`: AggregatingMT, 90d ([rh] 0062:63-66)
- `derived_populated`, `quote_assets`: RMT ([rh] 0064:63-64, 0067:45-46)
- MVs: 0059, 0061, 0063
- New since the prior audit: 0069 (bundlers column on token_holders), 0070 (wallet_cohorts), 0071 (token socials), 0072 (image_mirror source).

### 4.5 Write path (Solana), [main] `crates/st-indexer/src/persistence/clickhouse.rs` (17,215 lines)

- **Client.** `clickhouse` crate 0.13, with features lz4, rustls-tls, inserter, chrono ([main] Cargo.toml:95). It talks HTTP on port 8123 and uses RowBinary through `clickhouse::Row` derives.
- **Queue.** One bounded `mpsc::channel(config.channel_capacity)` with capacity **100_000** (:141, :3223). One `writer_loop` task drains it (:3226-3234, :9113). Per-table `Inserter`s inside that task use `with_max_rows(batch_size)` and `with_period(max_batch_age)` (:9281-9289). So there is one task, not a task per table. Trades have their own retained buffer so a batch can be retried (:9160-9165).
- **Batching.** `DEFAULT_BATCH_SIZE 5000` (env `CH_WRITER_BATCH_SIZE`, clamp 100..100k) and `DEFAULT_MAX_BATCH_AGE_MS 1000` (env `CH_WRITER_MAX_BATCH_AGE_MS`, clamp 50..10k) (:509, :516, :518-535). An idle force-flush fires every 5s (:9291-9304).
- **Insert settings.** `max_insert_threads=1`, `max_insert_block_size=100000` (:2880-2883). The trades and transfers inserts also carry a content-derived `insert_deduplication_token`, `deduplicate_blocks_in_dependent_materialized_views=1` and a deterministic `query_id` (:4158-4183). At boot the writer sets `non_replicated_deduplication_window` from `CH_TRADES_DEDUP_WINDOW` (default 1000) on the source tables and the MV targets (:4186-4235, :6822-6828). **No `async_insert`** anywhere (a grep of the crates finds none; the reason is in docs/architecture/clickhouse-runbook.md).
- **Failure handling.**
  - Retry: `CH_WRITER_RETRY_ATTEMPTS` (default 3) and `CH_WRITER_RETRY_BASE_MS` (1000), giving 1s/4s/16s ≈ 21s before the batch is declared lost to the gap healer (:540-590).
  - On a full queue the live hot path uses `try_send` and drops the event, then counts and WARNs. The chain catch-up path blocks up to 2s first (:16-26).
  - Old-partition lane: backfill and heal rows for partitions older than yesterday accumulate per partition and flush behind a parts probe on `system.parts` (:948-975). The insert timeout is `OLD_INSERT_TIMEOUT` 120s (:755). While a lane is backed off, `OldPartsGate` makes the gap healer defer (:1720-1760).
- **Transport timeouts.** No explicit transport timeout is set on the live writer client (no `with_timeouts`; only the plain `Client::default().with_url/user/password/database`, :3207-3222). Whether clickhouse 0.13 applies a default HTTP timeout is **UNVERIFIED**.
- **Read-only mode.** `CH_READ_ONLY` skips `ensure_schema` and suppresses every writer and backfill (:3244-3255; cold_export.rs:467; mint_daily_backfill.rs:948; trader_pnl_backfill.rs:680-686).
- **Other CH writers in [main]:**
  - st-api `consistency_parity.rs:447` writes `INSERT INTO pulse.ingest_breaks`.
  - st-api `wallet_ledger/ch.rs:293` inserts `wt.fills` as a JSONEachRow block with a 60s deadline.
  - st-api `wallet_ledger/ch.rs:803` writes `wt.token_identity`.
  - All of these go through `ChConfig::query_raw` as the `trenchers` user. So **st-api is a second ClickHouse writer**, in the `wt` DB and in `pulse.ingest_breaks`.

### 4.6 How queries reach ClickHouse

1. **st-indexerd serves the Solana terminal reads directly** from its own HTTP server: candles, trades, top-traders, holders, dev-tokens, marks, search, completeness, resync. It uses `trade_backfill::read_client()`, which is the same URL and credential as the writer but a separate `Client` ([main] crates/st-indexer/src/trade_backfill.rs:1596-1606). Every read appends a hand-built `SETTINGS` clause from `mem_guard_for_with_deadline_lane` (:1488-1503), which contains:
   - `max_threads` (interactive lane `CH_INTERACTIVE_THREADS` default 4, background 1; :1442-1464)
   - spill thresholds of bytes/3
   - `max_memory_usage = CH_QUERY_MEM_BYTES` (code default 2 GB, :1319; **prod pins 4 GB**, st-indexerd.yaml:348-349)
   - `priority = 1` interactive / `priority = 10` plus filesystem-cache-bypass for background, when `CH_QUERY_LANES` is on (default true, :1396, :1474-1484)
   - `max_execution_time` (default `CH_QUERY_MAX_SECS` 60s, clamp to 600; :1314-1346)
2. **st-api** reaches ClickHouse over **raw HTTP with reqwest**, not the clickhouse crate ([main] crates/st-api/src/clickhouse_trades.rs:40-46). It is a process-wide pooled client with a 150s client timeout (:74-84, :114-143), authenticates with the `X-ClickHouse-User/Key` headers (:146-178), and SQL-injection defence is a base58 check (:60-68). Callers:
   - token identity from `pulse.creates` (:245-272, 5s server deadline)
   - KOL leaderboard (providers/kol_leaderboard.rs:203-230, day-chunked, `max_execution_time 120` :122)
   - internal AI market reads (routes/internal_ai.rs:1166-1173, :1409-1410, 12s client deadline :1027)
   - the model-authored SQL relay as `st_ai_ro` (internal_ai.rs:3499-3953)
   - consistency parity
   - the wallet ledger (wallet_ledger/ch.rs, own guard :84-92 and a semaphore)
3. **st-ws-server does not hit ClickHouse.** Its resync lane calls the indexer's HTTP, with 3s upstream timeout, 4 in flight per socket and 64 per pod, explicitly to protect the indexer's interactive CH lane ([main] crates/st-ws-server/src/resync.rs:80-91).
4. **st-botd, st-sniper, st-copytrade and st-engine** have no ClickHouse client. The only mentions in those crates are comments (grep).
5. **st-ai** (python) reaches ClickHouse only through st-api's `/internal/ai/market/*`.
6. **evm-api** ([rh] `crates/st-indexerd-evm/src/read.rs`) sends bounds as URL settings: `max_execution_time 10`, `max_rows_to_read 2e8`, and others ([rh] read.rs:47-85). It reads `trades FINAL` (:175), and board reads use `BOARD_LOOKBACK_DAYS = 7` (:42).
7. **Correction to an in-repo claim.** [rh] k8s/testing/data/legacy-indexer.yaml:20-24 says "st-api touches ClickHouse for exactly one thing (the KOL leaderboard)". That is **stale**: see item 2 above and the wallet_ledger writes.

### 4.7 Heaviest read queries and whether they are bounded

| Query | Site | Shape | Bound |
|---|---|---|---|
| Pro-trader classifier | [main] crates/st-indexer/src/pro_trader_reconciler.rs:335-359 | `pulse.trades WHERE block_time >= today-28d GROUP BY trader, mint` then `GROUP BY trader`: a full 28-day scan including cold blob parts | `max_execution_time 1800` (:122), the exemption from the 600s default. Measured 945-1206s per the manifest comment ([main] clickhouse.yaml:338). Rollup arm on `trader_pnl_daily` at 600s (:159, :516) |
| Per-mint counter rebuild | [main] trade_backfill.rs:2382-2410 | `pulse.trades WHERE mint = ? LIMIT 1 BY signature, event_index`, **no time bound**. Relies on `idx_mint` bloom across every daily partition, cold ones included | deadline `CH_QUERY_MAX_SECS` 60s, mem 4 GB. The doc comment records 1,315 Code 241 in 24h, from the `LIMIT 1 BY` hash set (:1256-1300) |
| Top traders, full refresh | [main] terminal/traders.rs:407-409, :434-460 | `WHERE mint = ? AND trader != ''` with no recency clause, `GROUP BY trader` over the mint's lifetime | background concurrency `TERMINAL_TRADER_AGG_FULL_CONCURRENCY` default 2 (:788-795); serving path uses the bounded variant `TERMINAL_TRADER_AGG_WINDOW_DAYS` default 7 (:136-144, :417-420); 20s agg cache, max 512 mints (:470-472) |
| Trade tape | terminal/trades.rs:395-418 | `mint = ?` + `block_time >= now() - INTERVAL {window_hours} HOUR`, keyset, `LIMIT ?` | bounded |
| Candles raw fallback / rungs | terminal/candles.rs:257, :313, :360, :672 | mint + half-open ts window | bounded, `max_execution_time 5` interactive |
| Marks | terminal/marks.rs:905-925 | mint + `fromUnixTimestamp` window | bounded |
| Search metrics | search_ch.rs:845-865 | `mint IN (…) AND block_time >= now() - 30 DAY` (:825) | bounded by list + 30d |
| Dev-tokens | terminal/dev_tokens.rs:67-99 | `pulse.creates WHERE creator = ?`: `creator` is not in `ORDER BY mint`, so this is a **full scan of creates** unless the 0037 creator projection was hand-applied (MANUAL) | mem guard + deadline only |
| KOL leaderboard (st-api) | kol_leaderboard.rs:210-230 | `PREWHERE trader IN (registry list)`, one UTC day per chunk | 120s |
| AI market reads (st-api) | internal_ai.rs:1166-1173, :1409 | `graduations/trades WHERE block_time >= from` | `max_threads 2`, memory cap, 12s client |
| wt.fills transfers read (st-api) | wallet_ledger/ch.rs:612-621 | `WHERE wallet = ?` with **no slot bound**, `ORDER BY slot DESC` (the reverse of the sort order), `LIMIT max_rows` | caller deadline + `max_threads 1` |
| EVM /pulse board ([rh]) | st-indexerd-evm/src/read.rs | 7-day `trades FINAL` then `GROUP BY token` over all tokens (prior audit §3.2, re-confirmed constants :42, :68, :175) | `max_execution_time 10` |

**Structural root cause.** `pulse.trades` is sorted by `(slot, signature, event_index)` ([main] 0001:104), but nearly every serving query filters on `mint`. Mint selection depends on a bloom skip index at GRANULARITY 4 and on `block_time` partition pruning. Lifetime-per-mint reads therefore open every partition, hot and cold. The mint-first projection (0036) and `trades_v2` are still not boot-applied. No `trades_v2` table exists in migrations; the name appears only in comments (0046, 0050, 0051).

---


---

# Part A (Q5, Q6): Checkpointing/resume/dedupe/reorg and backpressure

## Q5. Checkpointing, resume, dedupe, reorg, SlotGate, duplicate folds

### 5.1 Checkpoints that exist
1. **`pulse.watermark`** (single row). It is advanced by `gap_heal`, which clamps it to the writer's durable frontier (`PersistFrontier::safe_slot`) and regresses it on any pre-durability loss (`gap_heal.rs:4095-4150`; `clickhouse.rs:2886-2960`). Regression is capped at `max_regression_slots=50_000` (`gap_heal.rs:246`, `:304`).
2. **`registry:meta.last_snapshot_slot`** in Redis (`persistence/snapshot.rs:77-81`). Boot replays ClickHouse trades with `slot > last_snapshot_slot` into the registry via `stream_trades_after` (`bin/st-indexerd.rs:7843`; `clickhouse.rs` module doc lines 47-54, read-time `LIMIT 1 BY (signature,event_index)`).
3. **Socket last-seen slot.** Kept in RAM only (`resume.rs:284-317`).
4. **gap_heal block-walk cursor** (`heal_from..heal_to`), persisted in the watermark row (`gap_heal.rs:26-30`).
5. **Slot ledger** (J1, migration 0043). Four legs:
   - expected at the socket;
   - expected rows at `try_send`;
   - committed at ack;
   - landed, read back from ClickHouse.

   Slots seal 64 slots behind BlockMeta (`slot_ledger.rs:285`). Break kinds include `slot_missing_rows`, `slot_expected_short`, `forced_eviction` and `cap_refused` (`slot_ledger.rs:2652-2676`).
6. **J7 finalized recount** (`recount.rs:30-48`). Emits `recount_delta` and `phantom_finalized` (`recount.rs:170-172`).

### 5.2 Boot order (prod, resume disabled)
1. Health plane (`bin/st-indexerd.rs:7538`).
2. Leader (`:7577`).
3. Redis hydrate, then token_card hydrate (`:7700-7780`).
4. `backfill_windows_until` (`:7799`).
5. `stream_trades_after` (`:7843`).
6. HTTP (`~:8289-8431`) and BoardPublisher (`:8372`).
7. ClickHouse writer (`~:9086`, `ch_tx` at `:9096`).
8. Slot ledger (`:9120`).
9. Subscribe (`:10724`) at the **live edge**.

The trades between the last CH commit and the new live edge are a hole for both RAM and CH. It is filled into **ClickHouse only** by `gap_heal` (≤1500 slots via gRPC replay, else getBlock walk) and `chain_catchup`. Card counters are corrected raise-only (`gap_heal.rs:32-56`).

### 5.3 Dedupe layers
- **Row key.** `pulse.trades` is `ReplacingMergeTree(block_time) ORDER BY (slot, signature, event_index)` (`[main] migrations/clickhouse/0001_*.sql:102-104`). `event_index` is computed over all trade events in a tx, with per-venue base offsets (`DBC_EVENT_INDEX_BASE`, `SEND_EVENT_INDEX_BASE`; `bin/st-indexerd.rs:4546`, `:4975`). **There is no inner-instruction path in the key**; identity relies on the event ordinal.
- **Block dedup.** A content-hash `insert_deduplication_token` plus MV-dependent dedup and `non_replicated_deduplication_window` (default 1000, `clickhouse.rs:4175-4215`) protects **only identical retried batches**. A different batching of the same rows gets a new token (acknowledged at `resume.rs:28-33`).
- **R12 pre-existence probe.** Runs in the writer for rows whose slot is inside an armed boot band (`clickhouse.rs:1197`, `:8547-8580`, fail-closed). It also runs on `gap_heal`'s *targeted* re-ingest lane (`ReplayLane::ProbeFiltered`, `gap_heal.rs:2500-2511`, `:2641-2670`, `:2689`) and on the old-partition lane (`clickhouse.rs:999-1073`).
- **RAM.** There is **no signature dedupe** in `handle_trade`. The code admits it at `bin/st-indexerd.rs:7991-7993` and `:9355-9356`.

### 5.4 Where duplicates can still fold (code-reading findings; not measured)
- **(a) SDK internal replay after a clean server EOF or connect failure.** ≤31 processed slots are re-delivered to the handler (`[sdk] client.rs:133-140`, `:226-275`) while **no boot band is armed**. The band is armed only in the app's `build_request` closure (`bin/st-indexerd.rs:10659-10665`), and the SDK reconnect never calls it. Consequences:
  - **RAM:** card V/TX/F double-count for the replayed trades.
  - **ClickHouse:** the live lane has no filter and the batches differ, so the token does not match. Raw rows collapse at merge, but the **additive MVs double-fold permanently** for those rows.
  - Frequency is UNVERIFIED (depends on how often Helius ends a stream without a `Status` error).
- **(b) Resume band, venue trades.** `admit_card_edge` (the in-band RAM refusal) is only called for Pyth frames (`bin/st-indexerd.rs:1922`) and CPMM pool trades (`:6141`). The 15-venue trade loops (e.g. pump.fun `handle_trade` at `:4122`) are **not gated**. With resume enabled, a replayed band double-counts card counters even though the writer's R12 probe protects ClickHouse. `resume.rs:50-66` claims only three frame classes re-deliver, but venue trades re-deliver too. **This is latent in prod** (resume killed) and live if resume is re-enabled or `[rh]` ships.
- **(c) Frontier-regression re-heal.** A single hot-path drop or failed flush at slot S regresses the watermark to S-1 (`gap_heal.rs:4108-4146`). The next sweep heals `[S, tip]` through `replay_small_gap` = **`ReplayLane::Live` (unfiltered)** (`gap_heal.rs:2870-2890`) or the block walk. Both are described as "sound for a GAP because a gap is a hole" (`gap_heal.rs:2501-2506`), but this range is *mostly committed*. Every already-committed trade in `[S, tip]` is re-inserted unfiltered → additive MV double-fold (raw collapses at merge). Only the *targeted* lane uses `ProbeFiltered`.
  - Likelihood: tied to `st_indexer_ch_rows{outcome="send_dropped"}` / flush errors.
  - Severity: bounded by 50,000 slots per regression.
  - Status: inference from code, UNVERIFIED in data.

### 5.5 Fork / reorg handling
- Commitment is `processed`. There is **no un-apply path** in the registry and no `ver`/`is_deleted` on `pulse.trades`.
- A forked-out trade is a unique wrong row that RMT cannot remove. J7 measures phantoms but nothing purges them; the purge is explicitly deferred (`recount.rs:30-48`).
- The fork-aware piece is `chain:blockhash`: a lagged head-ancestry walk via `ST_CHAINMETA_PUBLISH` (`bin/st-indexerd.rs:7985-7987`; `chainmeta.rs:82-86`).
- Confirmed/finalized appear only as the J7 finalized replay. There is no per-row commitment column.

### 5.6 SlotGate
- **Does not exist in code.** `grep -rn 'SlotGate\|slot_gate'` over both trees returns nothing.
- It appears only in architect design docs: `architect/data-platform/adr/ADR-003-durable-ingestion-boundary.md`, `target-architecture.md`, `migration-plan.md`, `ADR-006`, `ADR-001`.

---

## Q6. Backpressure: every channel on ingest → persist → publish

| # | Stage | Primitive / capacity | Overflow behaviour | Cite |
|---|---|---|---|---|
| 1 | SDK internal request lane | `mpsc::unbounded_channel` (filter writes) | unbounded (tiny volume) | `[sdk] client.rs:86` |
| 2 | Socket → gRPC | tonic HTTP/2 window (SDK defaults 4 MB stream / 8 MB conn, per doc) | TCP backpressure → Helius kills slow client ("could not keep up") | `[sdk] config.rs:46-48`; `laser.rs:992-1010` |
| 3 | Tee tap | `broadcast` 16,384 (`ST_TEE_CAPACITY`) | oldest overwritten; sink sees `Lagged` | `tee/mod.rs:51`, `:293`, `:318-332` |
| 4 | Tee per-sink | `mpsc` 8,192 (`ST_TEE_OUTBOUND_CHANNEL`) | `try_send` drop for that sink | `tee/server.rs:26`, `:106`, `:149-157` |
| 5 | Ingest lanes | `mpsc` ×4 (max 8), 4,096 each (`ST_INGEST_QUEUE_CAP` 64..65536) | `try_send` → count saturated → **await** (never drop; stalls socket read) | `laser.rs:1032-1043`, `:1551-1561`, `:2431` |
| 6 | Filter-update lane | `mpsc` 4 | drop + rebuilt on next 2 s tick | `bin/st-indexerd.rs:10694-10700` |
| 7 | Shutdown drain | ≤3 s (`ST_SHUTDOWN_DRAIN_MS`, ≤15 s), then discard queue | discarded rows → gap_heal | `laser.rs:1072-1136` |
| 8 | Registry → pulse fan-out | `broadcast<PulseEvent>` 16,384 | `send` never blocks; slow receiver `Lagged` → redis_bridge publishes a `resync` frame (rate-limited) | `fanout/broadcast.rs:35`, `:448`; `redis_bridge.rs:282-301`, `:390-440` |
| 9 | Registry → signals | `broadcast<SignalsEvent>` 4,096 | `Lagged` drop (separate from pulse) | `registry/mod.rs:2843` |
| 10 | Rooms | per-room mailbox `mpsc` 1,024; frame `broadcast` 256; single egress `mpsc` 8,192 | `try_send` drop-newest (FE rehydrates on seq gap) | `terminal/rooms.rs:1154-1172`, `:1218`, `:1268-1269`, `:1295`, `:1342` |
| 11 | CH writer | `mpsc` 100,000 (hard-coded) | live path `try_send` **drop** + `frontier.note_dropped` → watermark regression → heal (see 5.4c). Off-hot-path healers block ≤2 s then drop | `clickhouse.rs:16-26`, `:141`, `:3223`; `bin/st-indexerd.rs:270-282` |
| 12 | CH writer task | ONE task, serial `await` on inserts, retries up to ~21 s plus ≤60 s saturation per batch | while a batch retries, `rx` is not drained → #11 fills → drops | `clickhouse.rs:9040-9110`, `:9113`, `:9403-9408`, `:915-921` |
| 13 | CH boot-band probe | 3 attempts, 5 s timeout | fail-closed: batch dropped, frontier regresses | `clickhouse.rs:1159-1166`, `:8560-8580` |
| 14 | Wallet pub | `mpsc` 4,096 | `try_send` drop + counter; publisher fenced | `bin/st-indexerd.rs:1329`, `:1343`, `:9821` |
| 15 | chain:blockhash feed | `mpsc` 64 | bounded `try_send` drop | `chainmeta.rs:86`, `:382`; `bin/st-indexerd.rs:1837` |
| 16 | pool book feed | `mpsc` 1,024 | drop counter | `pool_book.rs:138`, `:458` |
| 17 | holder stream | frame `mpsc` 8,192; bootstrap 1,024 / prio 256; durable pending 200,000 | per module (UNVERIFIED detail) | `holder_stream.rs:444-456`, `:1995`, `:2237-2243` |
| 18 | image push | `mpsc` 512 | per module | `image_push.rs:56`, `:198` |
| 19 | pulse:events Redis publish | pipelined batch ≤128, Lua fence | **publish error ⇒ batch dropped with a WARN, no resync owed**; `LockVacant` ⇒ batch dropped; `FencedOut` ⇒ bridge exits | `redis_bridge.rs:486-532` |
| 20 | board:pulse publish | 5 s timeout | failed publish leaves published state untouched; the next diff folds it (no gap) | `board_publisher.rs:22-33`, `:221` |
| 21 | Tee consumer (staging/ft) | handler inline on recv loop, 1 lane | slow consumer → source per-sink drop (#4); seq gaps logged | `tee/client.rs:250-281` |

### Subscriber-side backlog bounds
- **redis-rs 0.27.6 aio PubSub.** The connection driver pushes every message into an **unbounded** `mpsc` (`[sdk] redis-0.27.6/src/aio/pubsub.rs:257`, `:395`). Any consumer that stops polling `on_message()` grows RSS without bound in-process (the st-api / ws-server OOM class). The Redis server-side `client-output-buffer-limit pubsub` is not set in `k8s/frankfurt/data/redis.yaml` (grep), so the Redis default applies (UNVERIFIED value).
- **st-bus `RedisSubscriber::subscribe/psubscribe`.** Bounded `mpsc(buffer_size)` with `tx.send(event).await` (blocking) (`[main] st-bus/src/fanout.rs:119`, `:147`, `:176`, `:204`). When full it stops draining `on_message`, which pushes the backlog into the unbounded redis-rs buffer above.
- **st-ws-server:**
  - `grpc:*` subscribers: `PUBSUB_BUFFER=1024` (`st-ws-server/src/redis_bridge.rs:20`).
  - Process event broadcast: `BROADCAST_CAPACITY=4096` (`main.rs:82`, `:187`). `Lagged` is counted (`st-ws/src/manager.rs:3538-3544`).
  - Per-client `mpsc` `CLIENT_BUFFER_SIZE=256` (`main.rs:83`, `:250`; `manager.rs:2406`).
  - Reliable backlog 512 then 4008 kick / `user_resync`; latest-value backlog 4,096 keys (`manager.rs:57`, `:179-198`).
  - `/pulse` relay: session `mpsc(1)` nudge plus a ring of 15 s, max 4,096 sessions (`st-ws/src/pulse_relay.rs:100`, `:220`, `:1171`, `:1577`).
  - Reconnect 1 s → 30 s (`redis_bridge.rs:29-30`).
- **st-api:** `wallet_tracker` `SUBSCRIBER_BUFFER=2048` (`st-api/src/wallet_tracker.rs:63`). `price_publisher` uses a raw `on_message` loop (`price_publisher.rs:77-81`).
- **st-botd (st-sniper):** signals dispatcher → `broadcast(4096)` (`bot_engine.rs:156`, `:2059`), with `Lagged` handled (`:4874`, `:4903`, `:4922`). Per-bot task input is `mpsc(256)` (`:161`, `:3690`).

---


---

# Part D (Q7, Q8, Q9): Leadership, chain coupling, indexer HTTP

# Part D: Leadership/singletons (Q7), chain coupling + Robinhood integration (Q8), indexer HTTP serving (Q9), stateful components + SPOFs (Q11)

Trees: `[main]` = `st-main` @ `3f057dbae` (prod). `[rh]` = `st-robinhood` @ `379403d6` (ft-1 testing). Merge-base `232a2f0c2`; rh has 309 commits not on main, main has 342 not on rh. All paths relative to the worktree root. Anything not read in code is marked UNVERIFIED.

---

## Q7. Leadership, fences, singletons

### 7.1 st-indexerd leader lock (Solana indexer)

| Aspect | Fact | Evidence |
|---|---|---|
| Lock | `SET indexer:leader <uuid> NX PX 30000` | [main] crates/st-indexer/src/leader.rs:662-678, key/ttl defaults :556,:569 |
| Refresh | Lua `GET==id then PEXPIRE` every 5 s (`LEADER_REFRESH_SECS`), 2 s op timeout, on a dedicated OS thread + current_thread runtime | leader.rs:683-705, :560-574, :877-925 |
| Standby retry | 3 s; standby does NOT subscribe to LaserStream, re-hydrates from `registry:snapshot` each tick | leader.rs:574; [main] crates/st-indexer/src/bin/st-indexerd.rs:7545-7597 |
| Redis error while leader | Retryable: leadership KEPT indefinitely (no local lease expiry). Only `NotOwner` triggers step-down or a PR-4 `SET NX` re-acquire | leader.rs:951-990 |
| Epoch (fencing token) | Postgres SEQUENCE `indexer_leader_epoch` (`ST_LEADER_EPOCH_PG` default ON), 5 s budget; failure = `WallClockFallback` (UNFENCED), never Redis INCR; opt-out = Redis `INCR indexer:leader:epoch` | leader.rs:44-64, :244, :297-350; st-indexerd.rs:1483-1491 |
| Live publish fence | One `EVALSHA` per batch: `GET indexer:leader == me` fused with the N PUBLISHes. Verdicts FencedOut / LockVacant / Published | [main] crates/st-indexer/src/fanout/live_fence.rs:1-58, :143,:159 |
| Durable Redis writes fenced | `registry:snapshot` / `registry:ledger` HSET via Lua fence; `chainmeta`, `board_publisher`, `cpmm_watch` gate on epoch | [main] persistence/snapshot.rs:331,:526; chainmeta.rs:456; persistence/cpmm_watch.rs:225; board_publisher.rs:1666 |
| ClickHouse writes | NOT refused on epoch 0. Rows are only STAMPED with `writer_epoch` (`CH_WRITER_EPOCH` default on) | [main] crates/st-indexer/src/persistence/clickhouse.rs:4090-4106, :8355-8391 |
| Step-down | watch flips, stop signal, 20 s-bounded drain then `process::exit(70)` (zombie guard) | st-indexerd.rs:7623-7651 |
| Shutdown | Heartbeat stopped, lock NOT deleted ("let it expire") | st-indexerd.rs:10742-10747; LeaderHandle::stop doc leader.rs:651-656 |

Consequences:
- **Lock never released on SIGTERM**: with `replicas: 1` + `Recreate`, the replacement pod waits for the dead pod's lock to expire (up to 30 s) before it does anything. That is a fixed part of every deploy blackout. Combined with the fact that the **pulse HTTP server only starts after leadership plus boot hydrate** (`start_pulse_http_server_from_env` at st-indexerd.rs:8404-8420, far after `run_until_leader` at :7577), every restart takes `pulse.trenchers.ai` fully down for its duration. The memory note measured 60-89 s.
- **Hidden Postgres dependency on the live board**: if the PG epoch mint fails at acquire (Supabase down or slow for more than 5 s), the term is `WallClockFallback`. `BoardPublisher::on_term` treats Fallback as "no term" (`on_epoch(0)`), so the `board:pulse` plane does not publish for that whole term, until the next restart. `token_card` writes also refuse. Evidence: [main] board_publisher.rs:971-987, :1664-1674; token_card.rs:274-275. Counter: `st_indexer_board_fallback_term_windows_total` (daemon_metrics.rs:1042).
- The active-passive design is **not deployed**. Prod runs `replicas: 1`, `strategy: Recreate`, no PDB, no HPA ([main] k8s/frankfurt/apps/st-indexerd.yaml:1-15). The warm-standby overlay exists but is trigger-gated and not in CI ([main] k8s/frankfurt/scale-readiness/2.4-indexer-standby.yaml:1-40, README.md:1-13). A K8s Lease variant also exists (`2.6-lease-election.yaml`, unapplied).
- Split-brain residue: CH inserts are not fenced, so a partitioned ex-leader that keeps its (sticky) belief could double-insert rows. That is tolerated by ReplacingMergeTree keys, but SummingMergeTree/AggregatingMergeTree MVs would double-fold. The standby overlay header calls unfenced full-pass writers "THE blocking invariant" (2.4-indexer-standby.yaml:17-20).

### 7.2 st-api (HPA 2 to 3 replicas)

- HPA `minReplicas: 2`, `maxReplicas: 3` for both st-api and st-ws-server ([main] k8s/frankfurt/apps/hpa.yaml:34,50 (st-api), :75-76 (ws)). PDB `maxUnavailable: 1` for both (pdb.yaml:23-39). RollingUpdate maxSurge 1 / maxUnavailable 0 (st-api.yaml:25-29; st-ws-server.yaml:16-20). Manifest comments are stale: st-api.yaml:12 says "min 1, max 4" and st-ws-server.yaml:12 says "min 1".
- Six Redis leader keys in st-api, all `SET NX EX` + renew, **no fencing, sticky/availability-first** (a Redis error keeps the last state):
  - `st-api:writers:leader` (TTL 15 s, renew 5 s). Covers price_publisher, portfolio snapshot, SOL/USD hourly/minute, share_watcher, gamification, PostHog, consistency_parity, arena scheduler, **tuner scheduler**. Evidence: [main] crates/st-api/src/leader.rs:1-52; main.rs:350, :1533-1594, :1699, :1987, :2317-2377; tuner/scheduler.rs:38,:303.
  - `portfolio:pnl:leader` (portfolio_pnl.rs:97), `deposit:ledger:leader` (deposit_ledger.rs:228), `walletstream:leader` (wallet_stream.rs:69), `xtracker:leader` (providers/x_poller.rs:48), `kolscan:warm:leader` (kol_scan_warmer.rs:47).
- Fixed since the 07-27 audit: order execution now does an atomic DB claim (`WHERE id=$1 AND status='pending'`, [main] crates/st-db/src/repo_orders.rs:208,:245; order_executor.rs:421-428).
- **Still open, a real-money double-execution risk with 2 replicas**: `SniperEngine` starts unconditionally on every st-api replica with `set_trade_service` wired ([main] crates/st-api/src/main.rs:1328-1343). Its spend limit is in-process (`spend_limit.try_deduct`) with no cross-replica claim ([main] crates/st-sniper/src/engine.rs:440-520). Any live (non-paper) sniper config would buy once per replica. Whether live sniper configs exist in prod is UNVERIFIED. `CopyTradeEngine` is also started per replica, but it only paper-logs (main.rs:1351-1365).
- Swap idempotency (`swap:idem`) **fails open** on a Redis error ("claim failed; allowing execution"), [main] crates/st-api/src/swap_idempotency.rs:251-254. The rate limiter also fails open (rate_limit.rs:265).
- `run_migrations` on every replica boot, serialized by `pg_advisory_lock` with `lock_timeout 60s` ([main] crates/st-api/src/main.rs:292; crates/st-db/src/pool.rs:115-157).

### 7.3 st-botd

- `replicas: 1`, `Recreate`, no PDB, no HPA, dedicated `botd` x86 node ([main] k8s/frankfurt/apps/st-botd.yaml:1-45).
- **No leader lock.** Single-writer safety rests on a static BootGuard: `assert_wallet_ledger_safe(backend, REPLICA_COUNT, signing_enabled)` refuses in-memory ledger + replicas > 1 + signing. A heartbeat-table cross-check only logs an error ([main] crates/st-botd/src/lib.rs:219-270; crates/st-sniper/src/wallet_ledger_bootguard.rs:100). The prod manifest sets no `WALLET_LEDGER_BACKEND` / `CONTENTION_BACKEND` / `REPLICA_COUNT`, so defaults apply: in_memory / in_memory / 1 (lib.rs:204-216).
- A Recreate rollout is therefore the only thing preventing two engines. A manual `kubectl scale` with the defaults passes the BootGuard, because `REPLICA_COUNT` is static env.

### 7.4 Others

- st-ws-server: stateless, no lock. Requires only `REDIS_URL` + `JWT_SECRET` ([main] crates/st-ws-server/src/main.rs:184-185). Hard topology spread by hostname (st-ws-server.yaml:87-88). Safe to scale horizontally.
- st-ai: 1 replica RollingUpdate (st-ai.yaml:34-39).
- Staging: indexer 1/Recreate, botd 1/Recreate, ws 2, api 1 ([main] k8s/staging/apps/*.yaml). Testing tenants: every app 1 replica; `legacy-indexer` and `feed` Recreate ([main] k8s/testing/data/legacy-indexer.yaml:60-63, feed/feed.yaml:155-159).
- [rh] evm-indexer: 1 replica Recreate, **no leader lock at all** (no leader/NX in crates/st-indexerd-evm/src outside tests); evm-api 1 replica ([rh] k8s/testing/evm/evm-lane.yaml:238-245, :335-341).

### 7.5 Singleton / horizontal summary

| Service | Prod replicas | Scales? | Blocker |
|---|---|---|---|
| st-indexerd | 1, Recreate | No | Owns the LaserStream sub, in-RAM registry/holder ledger/rooms/candle ring, all CH inserts (unfenced), pulse HTTP; standby not Ready-able pre-P1-1 per overlay; lock not released |
| st-botd | 1, Recreate | No | In-memory wallet ledger + contention tracker; static BootGuard; no lease |
| st-api | 2-3 HPA | Yes, with caveats | SniperEngine per replica; swap idem fails open; Supabase connection ceiling (maxReplicas cut 6 to 3, hpa.yaml:41-49) |
| st-ws-server | 2-3 HPA | Yes | Needs one shared Redis for pub/sub; in-cluster `http://st-indexerd` for search/resync lanes |
| Redis | 1 StatefulSet | No | No replica, no sentinel (see other parts) |
| ClickHouse | 1 StatefulSet, PDB minAvailable 1 | No | Single replica, 512Gi PV ([main] k8s/frankfurt/data/clickhouse.yaml:1353-1359, :1746, :1776-1781) |

---

## Q8. Chain-specific vs generic

### 8.1 Is there a chain abstraction?

- **[main] (prod): none.** There is no `enum Chain`, `ChainId`, chain registry, `CHAIN_SOLANA`, or `channel_for`. `crates/st-common/src/redis_keys.rs` has no chain namespacing (the only "chain" hits are the `chain:blockhash` key doc, lines 7-9 and 76-78). Zero `for_chain` / `SetPulseChains` / `WS_CHAINS` hits in [main] crates.
- **[rh]: string-typed namespacing only.** `CHAIN_SOLANA = "solana"` ([rh] crates/st-common/src/redis_keys.rs:130), `channel_for(chain, base)` returns `base` unchanged for Solana and `"{chain}:{base}"` otherwise (:152-159). Helper wrappers: `pulse_events`, `room_events`, `signals_trades`, `board_pulse`, `holders_wanted`, `trenches_row_update`, `wallet_created_zset` (:162-213). Call sites outside the module:
  - `pulse_events`: [rh] st-ws-server/redis_bridge.rs:691,702; st-ws/manager.rs:399; st-indexerd-evm/publisher.rs:18,387,424,790
  - `holders_wanted`: st-indexerd-evm/wanted.rs:17,109,148,292
  - `channel_for`: st-ws/manager.rs:2763
  - `room_events`, `signals_trades`, `board_pulse`, `trenches_row_update`, `wallet_created_zset`: **zero** call sites.
  - `CHAIN_ROBINHOOD = "robinhood"` and `ROBINHOOD_CHAIN_ID = 4663` live in the EVM crate, which `st-common` cannot see ([rh] crates/st-indexerd-evm/src/lib.rs:63-73).
- **Redis keys with chain**: [rh] only, `robinhood:pulse:events` and `robinhood:holders:wanted`. Every Solana key is bare on both trees.

### 8.2 `chain` in ClickHouse ([main])

- **No chain axis** on the core Solana tables: `pulse.trades ORDER BY (slot, signature, event_index)`; `pulse.creates` / `pulse.graduations ORDER BY mint` ([main] migrations/clickhouse/0001_init.sql:102-149).
- **Chain in the key**:
  - `pulse.token_card ORDER BY (chain, mint)` (0047_token_card.sql:3,26-27,193-195)
  - the whole `wt.*` database re-keyed on `(wallet, chain, ...)`, e.g. `wt.fills ORDER BY (wallet, chain, slot, signature, leg_index)` (0050_wt_chain_sort_keys.sql:2-54; 0026_wallet_tracking.sql:102,290,318). The rationale is that "chain IN THE SORT KEY" is required, and a plain column does not help (0050:48-52).
- **Chain as a column but not in the key**: `pulse.slot_expected` (`chain LowCardinality(String) DEFAULT 'solana'`, `ORDER BY (slot, writer_epoch)`) and `pulse.ingest_breaks` (0043_slot_ledger.sql:44,110-117,204-208).
- **Separate database for EVM**: `pulse_evm` (0051 on both trees). [rh] adds 0052-0072 `pulse_evm_*`, all in the MANUAL list, applied by `k8s/testing/evm/migrate.sh` against a per-tenant `clickhouse-evm` StatefulSet ([rh] crates/st-indexer/src/persistence/clickhouse.rs MANUAL additions; k8s/testing/evm/evm-lane.yaml:121-200).
- **Migration-number collision between the trees**: [main] has `0052_fee_claims`, `0053_candles_1m_year_retention`, `0055_token_boosts`. [rh] has `0052_fee_claims` + `0052_pulse_evm_tokens`, `0053_pulse_evm_backfill`, `0055_pulse_evm_holders`. The evm files are MANUAL, so there is no boot crash, but the README's "unique on target branch" rule is already violated inside [rh] (0052 twice) and will conflict on merge ([rh] migrations/clickhouse/README.md:14-22).
- **Postgres**: no `chain` / `chain_id` column in any of the 171 [main] `migrations/*.sql`. 39 migration files mention `lamports`.

### 8.3 Chain in wire frames (st-ws)

- [main]: no chain anywhere in the WS protocol. Sessions have no chain set.
- [rh] ([rh] crates/st-ws/src/manager.rs):
  - `ClientMessage::SetPulseChains { chains }` (:403): wholesale replace, lowercased, capped at `MAX_PULSE_CHAINS_PER_SESSION = 8` (:62, :2762-2790). Every session starts `{"solana"}` (:1079).
  - `broadcast_pulse_raw_for_chain(chain, mint, payload)` (:3291) gates on `session.pulse_chains.contains(chain)` (:3484).
  - Non-Solana room key is `"{chain}:{mint}"` (:3375-3380) plus a chain **board room** `"{chain}:board"` that receives every `terminal_trade` of the chain (:30-45, :3381-3383).
  - Non-Solana `stats` / `bar` / `status` frames are room-only (:3361-3363). A board-room trade is conflated per `tx_hash:log_index` (:3384-3396).
  - Solana keys stay bare and byte-identical.
- The chain identity rides the **channel name**, never the envelope (`mint|{json}`), by design ([rh] redis_keys.rs:101-127).
- [rh] st-ws-server subscribes one extra task per chain from `WS_CHAINS`, **default `robinhood` when unset** ([rh] crates/st-ws-server/src/main.rs:294-305; redis_bridge.rs:667-684). No manifest in either tree sets `WS_CHAINS`. Room channels remain Solana-only (redis_bridge.rs:1209-1217).

### 8.4 How Robinhood was integrated ([rh] vs [main], three-dot diff)

Summary: 99 files, +47.6k / -0.8k lines.
- **Shared crates touched**: `st-common` (redis_keys +185, image_fetch/image_push/public_net moved from st-indexer), `st-ws` manager (+557), `st-ws-server` main/redis_bridge (+165), `st-indexer` (image_cache refactor, MANUAL list, ~5 lines elsewhere).
- **Not touched at all**: `st-api`, `st-botd`, `st-db`, `st-bus`, Postgres migrations (the diff stat for those paths is empty).
- **Result**: the EVM lane is a sibling stack with its own pods, CH and hostname:
  - `evm-indexer` (Recreate, no lease) writes the per-tenant `clickhouse-evm` / `pulse_evm` and publishes `robinhood:pulse:events` + `robinhood:holders:wanted` to the tenant Redis.
  - `evm-api` serves `/{chain}/board|pulse|search|tokens/*|terminal/{token}/*` behind nginx Ingress `t-hood-<ns>.trenchers.ai`. It has no auth and CORS `Any/Any/Any` ([rh] crates/st-indexerd-evm/src/http_server.rs:2831-2860; k8s/testing/evm/evm-lane.yaml:405-435; README.md:7-18).
  - `check_chain` is a single-value equality ([rh] http_server.rs:455).
  - The **only shared-service integration is st-ws-server relaying the chain pulse channel**. st-api is entirely chain-unaware: portfolio, trades, orders and bots for EVM do not exist.
  - Feature gating is client-side (`set_pulse_chains`) plus env `WS_CHAINS`. No server-side flag.
- evm-api / evm-indexer exist **only** under `k8s/testing/evm/`, not in prod or staging.

### 8.5 Hard-coded Solana assumptions in shared crates ([main])

- `st_common::types::TokenMint(pub Pubkey)` and `WalletAddress(pub Pubkey)`, serialized as base58 ([main] crates/st-common/src/types.rs:47-84). `TradingEvent` (types.rs:2400) is built on these, so an EVM `0x` address cannot be represented on the internal bus at all.
- Grep counts (src only):

  | crate | lamports | Pubkey | LAMPORTS_PER_SOL / 1e9 |
  |---|---|---|---|
  | st-common | 409 | 14 | 7 |
  | st-bus | 26 | 0 | 0 |
  | st-ws | 15 | 4 | 0 |
  | st-api | 1791 | 181 | 114 |
  | st-db | 1243 | 0 | 50 |
  | st-engine | 762 | 1304 | 90 |

- st-api / st-db / st-bus / st-botd: zero hits for `chain_id|ChainId|evm|robinhood`.
- `st-ws-server` resync lane `is_safe_mint` requires 32-44 base58 chars (identical on both trees: [main]/[rh] crates/st-ws-server/src/resync.rs:358-361), so EVM candles can never use the WS lane.
- `TOTAL_SUPPLY_RAW = 1e15` pump.fun constant ([main] crates/st-indexer/src/holder_ledger.rs:58).
- Hard channel literals: `board_contract::CHANNEL = "board:pulse"` (st-common/src/board_contract.rs:37); `room_contract::CHANNEL = "room:events"` (room_contract.rs:28); `"signals:trades"` duplicated in st-sniper (bot_engine.rs:4846) and st-indexer (fanout/signals_bridge.rs:19).
- The CF edge worker caches `/tokens/[A-Za-z0-9]{32,44}/metadata` for st-api only ([main] infra/cloudflare-worker/src/index.ts:47-49).

---

## Q9. HTTP served by st-indexerd itself

### 9.1 Listeners

| Port | Server | Routes | Evidence |
|---|---|---|---|
| 8082 (`PULSE_HTTP_BIND`) | axum on the **read runtime** (1 worker at 7 CPUs: `(cpus/4).clamp(1,2)`) | 26 routes, below | [main] crates/st-indexer/src/http_server.rs:5072-5116, :5413; runtime.rs:180; st-indexerd.yaml:291-292 |
| 8092 (`INDEXER_HEALTH_PLANE_PORT`) | isolated OS thread + own runtime, up BEFORE the leader wait | `/healthz/live`, `/readyz` (leader/standby role + boot_complete, 503 otherwise), `/healthz/started`, `/metrics` | [main] crates/st-indexer/src/health_plane.rs:36-88, :270-273; st-indexerd.rs:7502-7541 |
| 50052 (`ST_TEE_BIND_ADDR`) | gRPC tee server (firehose fan-out to staging / testing indexers) | n/a | st-indexerd.yaml:185-187, :277-278; st-indexerd.rs:10431; services.yaml:179-188 |

### 9.2 Routes on :8082 ([main], identical set in [rh] shifted about 13 lines)

- **Board**: `GET /pulse/new`, `/pulse/final_stretch`, `/pulse/migrated` (served from the published board when `ST_BOARD_PAGES=1`, set in prod st-indexerd.yaml:132)
- **Discover**: `GET /discover/top|trending|early|surging|dex_screener`
- **Search**: `GET /search` (RAM index + CH cold fallback, http_server.rs:5040-5066)
- **Token**: `GET /pulse/token/{mint}`
- **Terminal**: `GET /terminal/{mint}/candles|trades|marks|snapshot|holders|top-traders|dev-tokens|status|open`, and `POST /terminal/{mint}/marks/wallets` (body-limited)
- **Debug**: `GET /debug/holders/{mint}`, `/debug/cohorts/{mint}` (need `DEBUG_ROUTES_TOKEN`, :4480, :5380)
- **Images**: `GET /img/{mint}` (image proxy/cache)
- **Health**: `GET /healthz` (human; body carries leader + lag fields, :4667-4680)
- **Backfill**: `GET /backfill/status`
- **Admin**: `POST /admin/recompute` (404 unless `INDEXER_ADMIN_TOKEN` is set, :4779, :5369)
- **CORS / compression**: CORS permissive, gzip.

### 9.3 Who calls them

- **Browser directly**: Cloudflare, then Azure `LoadBalancer` Service `st-indexerd` (`pulse.trenchers.ai`, port 80 to 8082, source ranges limited to Cloudflare IPs). The Azure LB health probe hits **`/healthz` on 8082, the main HTTP server, not the isolated plane** ([main] k8s/frankfurt/apps/services.yaml:126-169). There is no Ingress in prod. The FE var is `VITE_PULSE_HTTP_URL` (trenchers_fe src/lib/env.ts:60,185-190). The prod value `pulse.trenchers.ai` is from the services.yaml:126 comment and the FE `.env` shows `pulse-dev`, so the exact prod FE value is UNVERIFIED.
- **st-ws-server (in-cluster)**: `WS_SEARCH_INDEXER_URL` / `WS_RESYNC_INDEXER_URL`, default `http://st-indexerd` ([main] crates/st-ws-server/src/search_lane.rs:75,397-401; resync.rs:76,202). When the indexer is down these lanes answer `lane_disabled` and the FE polls HTTP (resync.rs:55,186).
- **st-api**: makes no HTTP calls to the indexer. It couples through Redis instead: `registry:snapshot` read by order_executor's price poll ([main] crates/st-api/src/order_executor.rs:13-17), and `wallet:created:*` plus SOL/USD keys written by the indexer (providers/sol_price_feeder.rs:90,177).
- **st-ai**: calls st-api internal routes only (`ST_API_INTERNAL_URL`, [main] crates/st-ai/src/st_ai/engine/client.py:232-256,406-432).
- **Staging and testing indexers**: consume the prod tee at `http://st-indexerd-tee.trenchers:50052` ([main] k8s/staging/apps/st-indexerd.yaml:168).

### 9.4 Implications

- Market-data reads (board hydrate, token card, candles, trades, holders, top traders, search, images) live in the **same singleton process** as ingest, persistence and the tee. The read plane is one tokio worker.
- **Deploy**: `Recreate` gives zero replicas during the rollout. The unreleased 30 s lock, the HTTP server starting only after leadership + hydrate, and the CH `ensure_schema` + backfill all add up. The result is a full `pulse.trenchers.ai` HTTP outage **and** an ingest gap **and** a tee gap for staging/testing on every indexer restart. Memory note: 60-89 s measured, about 11 restarts per week because main deploys re-render every image.
- **Scaling**: reads cannot scale without scaling the ingest singleton, because they need the in-RAM registry. A second indexer replica would today be a standby serving nothing until it wins the lock (HTTP binds after leadership). Read scale-out requires either a read replica fed by the tee/Redis board, or moving reads to a stateless service over CH + a Redis-published registry.

---


---

# Part C (Q10): Freshness/lag and ingest-volume metrics

## Q10. Freshness/lag and ingest-volume metrics (Prometheus names)

Registration: most metrics are `prometheus` crate macros in [main] crates/st-common/src/metrics.rs and metrics_rev5.rs. The st-indexerd health plane also writes hand-rolled text exposition in crates/st-indexer/src/daemon_metrics.rs, latency.rs and board_obs.rs. The same names exist in [rh]. **The [rh] EVM crate `st-indexerd-evm` has no Prometheus dependency and no `/metrics` route** (grep of its Cargo.toml and http_server.rs), so the EVM lane exports no metrics.

### Ingest freshness / lag (Solana indexer)

| Metric | Type / labels | Meaning | Evidence |
|---|---|---|---|
| `st_indexer_ingest_lag_ms` (`_bucket/_sum/_count`, `_overflow`) | histogram | `now - block_time` at the hot handler. Emitted only in FULL filter mode | [main] crates/st-indexer/src/latency.rs:7-13, :458, :876-881 |
| `st_indexer_publish_lag_ms` | histogram | PulseEvent creation → Redis `pulse:events` publish done | latency.rs:15-19, :461, :883-885 |
| `st_indexer_last_publish_timestamp_seconds` | gauge | last pulse publish unix ts; alert with `time() - x` | daemon_metrics.rs:659-665 |
| `st_indexer_watermark_lag_slots` | gauge | freshest live slot − durable `pulse.watermark` slot | st-common/src/metrics.rs:3787-3790 |
| `st_indexer_watermark_age_secs` | gauge | age of the watermark row | metrics.rs:3806 |
| `st_indexer_slot_ledger_frontier_slot` | gauge | highest BlockMeta slot seen | metrics.rs:3575 |
| `st_indexer_slot_ledger_frontier_stalls_total` | counter | frontier stuck ≥ 1 min | metrics.rs:3609 |
| `st_indexer_slot_ledger_tracked_slots`, `_arm_pending`, `_sealed_slots_total` | gauge/counter | ledger ring state | metrics.rs:3564-3596 |
| `st_indexer_canary_mint_staleness_seconds` | gauge | age of newest `pulse.trades` row across canary mints (end-to-end CH freshness) | metrics.rs:3858 |
| `st_indexer_ch_last_insert_timestamp_seconds` | gauge {table} | last successful CH commit per table (19 registered tables, clickhouse.rs:410-440) | metrics.rs:4137 |
| `st_indexer_heal_cursor_slot` | gauge {outcome} | gap-heal cursor | metrics.rs:3820 |
| `st_indexer_resume_subscribes_total` | counter {outcome} | from_slot resume vs live-edge fallback | metrics.rs:3840 |
| `st_indexer_resume_band_probe_failures_total` | counter | - | metrics.rs:3874 |
| `st_indexer_stream_resubscribes_total` | counter | LaserStream stream-A rebuilt after a terminal error | daemon_metrics.rs:687 |
| `st_indexer_stream_provider_active`, `st_indexer_stream_provider_failovers_total` | gauge/counter | provider failover | metrics.rs:6492-6505 |
| `st_indexer_ingest_queue_depth`, `st_indexer_ingest_queue_depth_lane`, `st_indexer_ingest_queue_saturated_total` | gauge/counter | recv→worker queue backpressure | daemon_metrics.rs:701-711, :889 |
| `st_indexer_ingest_handler_busy_seconds_total`, `st_indexer_ingest_handler_updates_total` | counter | handler saturation and update throughput | daemon_metrics.rs:847-860 |
| `st_indexer_event_loop_lag_seconds` | gauge | tokio loop lag | daemon_metrics.rs:590 |
| `st_indexer_trade_backfill_queue_depth`, `_oldest_age_seconds`, `_evictions_total` | {state}, {state,reason} | backfill backlog | metrics.rs:4305-4325 |
| `st_indexer_card_price_age_max_seconds`, `st_indexer_oracle_price_age_seconds` | gauge | price staleness | daemon_metrics.rs:356, :1259 |
| `st_indexer_leader`, `_leader_epoch`, `_leader_lock_age_seconds`, `_leader_transitions_total`, `_leader_reacquires_total` | gauge/counter | leadership (context for freshness gaps) | daemon_metrics.rs:612-644 |
| `st_indexer_board_*` (e.g. `board_window_seconds`, `board_stage_seconds{stage}`, `board_redis_publish_total{outcome}`, `board_redis_reconnects_total{reason}`) | mixed | board tick pipeline | daemon_metrics.rs:975-1206; metrics_rev5.rs:102-250 |
| `st_indexer_terminal_http_seconds{route}`, `st_indexer_candle_read_seconds{path}` | histogram | serving latency | metrics.rs:5239, :4924 |

### Ingest volume

| Metric | Labels | Evidence |
|---|---|---|
| `helius_stream_bytes_total` | stream | LaserStream ingress bytes; metrics.rs:2762 |
| `st_stream_a_venue_tx_total` | venue | txs by venue program, overlapping; metrics.rs:2854 |
| `st_stream_a_venue_bytes_total` | venue | metrics.rs:2864 |
| `st_indexer_ingest_handler_updates_total` | - | daemon_metrics.rs:857 |
| `st_indexer_ch_rows_total` | table, outcome (inserted, dropped, shed_historical, dropped_catchup, dropped_catchup_too_old, heal_enqueue_refused, heal_enqueue_backpressure, send_dropped) | metrics.rs:3048 |
| `st_indexer_ch_flush_errors_total` | - | metrics.rs:4055 |
| `st_indexer_ingest_missing_rows_total`, `_duplicate_band_rows_total`, `_parse_suspect_slots_total`, `_slot_*_total`, `_dust_dropped_total{venue}`, `_slot_shortfall_record_failed_total{venue}` | - | metrics.rs:3318-3476 |
| `st_indexer_pg_rows_written_total{table}`, `st_indexer_pg_flushes_total` | - | metrics.rs:4861-4872 |
| `solana_rpc_calls_total{method,lane,provider}`, `helius_rpc_calls_total{method,lane}`, `helius_credits_*` | - | metrics.rs (grep) |

### Bus / WS / botd delivery lag

| Metric | Labels | Evidence |
|---|---|---|
| `ws_pulse_age_seconds` | - | since relay last saw a frame; metrics.rs:6634 |
| `ws_pulse_cursor_lag_ticks` | histogram | metrics.rs:6580 |
| `ws_structural_delivery_latency_seconds` | histogram | indexer publish → WS receive; metrics.rs:1846 |
| `ws_bus_messages_total` | channel | metrics.rs:2030 |
| `ws_bus_decode_failures_total` | channel | metrics.rs:2042 |
| `ws_event_loop_lagged_total` | - | broadcast-lag drops; metrics.rs:2054 |
| `ws_redis_sub_reconnects_total` | channel | metrics.rs:1783 |
| `ws_frames_dropped_total` | path, class | metrics.rs:1715 |
| `ws_session_queue_depth`, `ws_sessions_behind`, `ws_pulse_sessions_behind` | - | metrics.rs:1828, :1892, :6646 |
| `ws_pulse_send_queue_wait_seconds{outcome}`, `ws_pulse_recovery_seconds{path}`, `ws_pulse_ring_oldest_age_seconds{reason}`, `ws_room_seq_gap_total`, `ws_room_resync_total{reason}` | - | metrics_rev5.rs:312, :376, :515, :830, :854 |
| `botd_control_consume_lag_seconds`, `botd_status_key_age_seconds`, `botd_status_write_age_seconds`, `botd_events_lagged_total{reason}`, `botd_events_dropped_total{reason}` | - | metrics.rs:755, :792, :776, :659, :673 |
| `bot_events_publish_total{service,channel,outcome}`, `bot_events_bytes_total{service,class,variant}`, `bot_events_publish_seconds{service}` | - | metrics_rev5.rs:580, :653, :734 |

### ClickHouse server-side

- Native exporter on :9363 exposes the standard `ClickHouseProfileEvents_*`, `ClickHouseMetrics_*`, `ClickHouseAsyncMetrics_*` and `ClickHouseErrorMetric_*` series ([main] clickhouse.yaml:62-72). Names follow the standard 24.8 exporter; not enumerated in code.
- `clickhouse-backup` exposes its metrics on :7171 (:1869-1890). Metric names are **UNVERIFIED**; the upstream names are `clickhouse_backup_last_*`.
- **No metric in the code measures ClickHouse insert latency** as a histogram. Freshness comes from `st_indexer_ch_last_insert_timestamp_seconds` and `st_indexer_canary_mint_staleness_seconds`.

---


---

# Part D (Q11): Stateful components, SPOFs, failure behaviour

## Q11. Stateful components, SPOFs, failure behaviour

### 11.1 Stateful inventory (prod `franktrench-production`, AKS germanywestcentral, single cluster/region)

| Component | State | Durability | Placement |
|---|---|---|---|
| st-indexerd | In-RAM TokenRegistry, holder ledger, room tapes, candle ring, search index, LaserStream cursor | Rebuilt from Redis `registry:snapshot` + CH backfill; `ST_RESUME_FROM_SLOT=0` pinned off, so there is no replay of the downtime window from the provider | 1 pod on 1 `dataarm8` node, **co-located with redis-0** (st-indexerd.yaml:27-69) |
| Redis | Leader locks, registry snapshot, pub/sub bus, caches, idempotency, rate limits | AOF **off**, RDB `save 900 1`, `maxmemory 2000mb noeviction`, 1 replica, 8Gi PVC, non-zonal ([main] k8s/frankfurt/data/redis.yaml:6,17-23,84-95,146-149,229) | same `dataarm8` node (redis.yaml:55-69) |
| ClickHouse | All Solana history, MVs, watermark, token_card | 1 replica, 512Gi, clickhouse-backup sidecar (clickhouse.yaml:1353-1359,1560-1575,1746); PDB minAvailable 1 | `workload: clickhouse` pool (:1383) |
| Postgres (Supabase, external) | Users, bots, orders, ledgers, indexer epoch SEQUENCE | Managed; region UNVERIFIED | external |
| st-botd | In-memory wallet ledger, contention tracker, live bot tasks | Rehydrates bots from PG on boot (st-botd/src/main.rs:24-28) | 1 pod on the `botd` pool |
| st-api | Leader flags, per-replica sniper spend limits, in-memory order manager (rehydrated from PG) | PG | apparm |
| st-ws-server | Session state only (client rebuilds) | none | apparm, hard spread |

### 11.2 Failure modes

**st-indexerd crash or OOM**
- Kubelet restarts it (no standby). The new pod waits for the old lock TTL (≤30 s), hydrates from `registry:snapshot`, runs `ensure_schema` + CH backfill, then HTTP starts.
- Probes: startup `/healthz/started` 60×10 s; readiness `/readyz` 3×10 s; liveness `/healthz/live` 3×30 s with a 120 s watchdog (st-indexerd.yaml:817-845).
- **Impact during the gap**:
  - Board plane goes STALE after 5 s ([main] crates/st-ws/src/pulse_relay.rs:194).
  - No `pulse:events` / `room:events` / `signals:trades`, so bots in st-botd see no signals.
  - Pulse HTTP returns 5xx at the LB; ws search/resync lanes are `lane_disabled`.
  - Staging and testing lose the tee.
  - st-api order_executor prices from a stale `registry:snapshot` (price poll still runs, so there is a stale-price trigger risk).
- The ingest gap is healed after the fact by gap_heal from RPC (other part). Liveness kill budget is about 90 s.

**Redis dies or restarts empty** (AOF off, so the lock, snapshot delta since the last RDB, and all ephemeral keys are gone)
- Indexer leader: refresh errors are retryable and leadership is kept. On return, the key is absent, giving `NotOwner`, then a `SET NX` re-acquire and a new epoch (PG). Live fence returns `LockVacant` and batches are dropped until re-acquire (live_fence.rs:44-52; leader.rs:951-990).
- Manifest gotcha: on a redis-0 recreate the indexer keeps writing to the old pod IP for about 3 minutes, with heartbeat timeouts (redis.yaml:58-65).
- If the indexer also restarts while Redis is empty or old, the registry starts cold and the board and cards are thin until backfill (st-indexerd.rs:7711-7726 "registry hydrate failed; starting cold").
- st-ws-server: every subscriber auto-reconnects with 1 s to 30 s backoff (redis_bridge.rs:29-30). Messages published during the outage are lost (pub/sub). The FE recovers via resync frames and HTTP.
- st-botd: signals dispatcher reconnects with capped backoff ([main] crates/st-sniper/src/bot_engine.rs:4829-4838, :953-958). No signals, so no bot trades.
- st-api:
  - Leader flags stay sticky.
  - **swap idempotency fails OPEN** (duplicate-submit protection lost on the money path).
  - Rate limiter fails open.
  - Redis-cached reads miss.
  - Readiness targets `/health/live`, so pods stay Ready (st-api.yaml:385-405).
- `noeviction` + full memory refuses writes, including snapshot writes and (per the manifest comment) leader-lock refresh (redis.yaml:96-106).

**Redis partition (indexer can't reach, others can)**
- The indexer keeps sticky leadership and keeps inserting to CH (unfenced), while its Redis publishes fail.
- With a single replica there is no rival, so this is a live-data outage without split-brain.
- With the 2.4 standby overlay, the standby would acquire. The ex-leader's pub/sub is fenced by Lua, but its CH inserts are not.

**ClickHouse dies**
- Running indexer: RAM-first HTTP routes keep serving. CH-backed routes and fallbacks fail. Writer buffering and backpressure are covered in the other part.
- **Indexer restart while CH is down: boot aborts**. `ensure_clickhouse_schema_from_env().await.context(...)?` has no retry ([main] st-indexerd.rs:7735-7737; persistence/clickhouse.rs:3255-3268, ensure_schema :5432-5490 propagates `?`). The result is a crash loop, which means **all Solana live data, board and pulse HTTP are down** until CH returns.
- The PDB `minAvailable: 1` on a 1-replica CH blocks voluntary node drains (clickhouse.yaml:1751-1781).

**Postgres (Supabase) slow or down**
- Indexer leadership acquired during the outage gets an unfenced WallClockFallback term. **The board plane refuses to publish for the whole term** (Q7.1). Once PG is back, this only clears on the next restart or re-acquire.
- st-api / st-botd boot runs migrations and fails without PG.
- Orders, bots and portfolio are all down.

**st-api pod dies**
- The other replica serves (HPA min 2, PDB maxUnavailable 1). Leader keys lapse within 15 s and the other replica takes over the singleton writers.

**st-ws-server pod dies**
- Clients reconnect to another pod (min 2, hard hostname spread). Session state is rebuilt from the client. SIGTERM sends a 4009 goodbye.

**st-botd dies**
- No bot trading until restart + PG rehydrate. Recreate means no overlap. In-memory ledger / contention state is lost (rebuilt).

**dataarm8 node loss**
- Takes **indexer and Redis together**: one node, a non-zonal PV, no replica. This is the correlated worst case, with a cold registry, lost locks and no bus.
- Recovery = node replacement + PV reattach + indexer hydrate from RDB (≤15 min stale) + CH backfill.

**Region (germanywestcentral) loss**
- Everything is gone. There is no second cluster, no Redis or CH replica elsewhere, and CH backups are local sidecar (the offsite target is covered in the CH part, UNVERIFIED here).
- The FE (Vercel) stays up but talks to nothing.
- Staging shares the prod cluster's tee (the staging indexer consumes the prod tee), so staging is not a DR site.

### 11.3 SPOF ranking (this part's view)

1. `dataarm8` single node hosting both st-indexerd and Redis (correlated failure, non-zonal).
2. st-indexerd singleton serving ingest + persistence + tee + all market-data HTTP (every deploy = outage).
3. Redis single instance, AOF off: sole home of the leader lock, the snapshot used for warm boot, and the entire realtime bus.
4. ClickHouse single replica, plus the indexer's hard boot dependency on it.
5. Supabase epoch mint silently disables the board plane on a failed acquire.
6. st-botd singleton with no lease (Recreate is the only guard).
7. st-api per-replica SniperEngine + fail-open swap idempotency.

---


---

# Detailed deltas vs prior traces (per part)

## Part A delta

| # | Prior claim | Now (`[main]` 3f057dbae unless noted) |
|---|---|---|
| 1 | Resume "ON by default" (implying live) | Code default ON, but **prod pins `ST_RESUME_FROM_SLOT=0`** since the 09-09 outage (`st-indexerd.yaml:193-207`). `[main]` added the `HeadUnknown` fallback (`resume.rs:190-203`); `[rh]` has neither the fix nor the pin. |
| 2 | "SDK rewinds 31 slots on every reconnect → double counts every reconnect" | Imprecise. A mid-stream `Status` error is yielded and the app drops the SDK stream, so there is no SDK replay; the resubscribe goes to the live edge in prod (hole → gap_heal) (`laser.rs:2157`; `[sdk] client.rs:221-225`). The 31-slot replay happens only on clean EOF / connect-failure reconnects inside the SDK, **unguarded by the boot band** (new finding 5.4a). |
| 3 | Boot band protects the resume replay | It protects CH (R12 writer probe) and RAM for Pyth + CPMM only. **Venue trades are not `admit_card_edge`-gated** (`bin/st-indexerd.rs:1922`, `:6141` are the only call sites). |
| 4 | Healed trades "dedup-safe" via RMT | Raw rows yes. The small-gap replay and block walk use the **unfiltered Live lane**; frontier-regression heals over committed ranges double-fold additive MVs (`gap_heal.rs:2500-2511`, `:2888`, `:4108`). Only targeted re-ingest is `ProbeFiltered`. |
| 5 | Provider failover "exists" | Exists in code; **not configured in prod** (no `LASERSTREAM_FALLBACK_*` in manifest or secret key list). |
| 6 | `WS_CHAINS` defaults robinhood; `redis_keys::channel_for` at `redis_keys.rs:105-190` | **`[rh]`-only.** `[main]` has neither (`[rh] st-common/src/redis_keys.rs:152-177`; `[rh] st-ws-server/src/main.rs:295-301`). The prior SHA was the robinhood branch. |
| 7 | "Redis publish" failure behaviour not stated | pulse bridge publish error ⇒ batch dropped, **no resync frame** (`redis_bridge.rs:525-531`); only broadcast `Lagged` triggers a resync. |
| 8 | CH writer described per-channel | It is a **single serial task for 22 event kinds**; retries/saturation stall intake and turn into hot-path drops (`clickhouse.rs:9113`, `:9403`). |
| 9 | Staging tee internal LB, tenants "hardcoded" | `spawn.sh` now resolves the internal-LB IP dynamically and refuses otherwise (`spawn.sh:149-162`); the services.yaml comment is stale. |
| 10 | Line numbers | Handler now `bin/st-indexerd.rs:1688` (was 1630); resume wiring `:10595-10690` (was 10151-10229); supervise call `:10724`; tee tap `laser.rs:2148` (was 2107); boot sequence `:7538 → 7577 → ~7700 → 7799 → 7843 → 8372 → ~9086 → 10724`. |
| 11 | `rh` = superset | False: merge-base `232a2f0c2` (09-09); `[main]` +342 commits; `[rh]` lacks later resume/gap_heal/CH/holder/prod-manifest changes. |
| 12 | "HARD cap 240 reconnect attempts" | Confirmed: 240 × 5 s fixed = 20 min before the app ever sees `MaxReconnectAttempts` on connect failures (`[sdk] client.rs:22-23`). |
| 13 | Compression none | Confirmed (`[sdk] config.rs:30`, `:94-101`; `client.rs:336-354`; no override in repo). |
| 14 | `[rh]` migrations | `[rh]` registers `0051..0072_pulse_evm_*` as manual migrations (`[rh] persistence/clickhouse.rs` test list). `[main]` already uses 0051/0052/0053/0055 for different files (`0051_pulse_evm_init`, `0052_fee_claims`, `0053_candles_1m_year_retention`, `0055_token_boosts`) → **migration number collisions on merge** (Part C to confirm). |

---


## Part B1 delta

1. **Chain namespacing is [rh]-only.** The prior trace cited `redis_keys.rs:148-193` as the canonical registry. On main the file is 99 lines (pool-book hashes + 2 scalar channels) with no chain helpers. In [rh] the helpers sit at `:100-209`, and most are uncalled.
2. **`price:SOL_USD` producer changed**: now st-indexerd `oracle.rs:1661`, `:2009` (SET PXAT, 2s cadence, ≤30s TTL), not st-api `sol_price_feeder.rs:31`. The feeder "no longer polls" (`sol_price_feeder.rs:63`). This adds an indexer → st-api hard dependency for USD numbers.
3. **Prior row "room:events, board:pulse, signals:trades, pulse:new_listings, pf:state:{…}, whale:trades, grpc:{new_tokens,pump_trades,raydium_pools} — producer st-indexer" is wrong for 7 of those channels.** Only room / board / signals are produced. `pulse:new_listings`, `pf:state:*` (3), `whale:trades`, `grpc:new_tokens`, `grpc:pump_trades`, `grpc:raydium_pools` have **no producer in either tree**. That leaves the st-sniper `SniperEngine` (in st-api) and bot_engine new-token/pump-trade dispatchers subscribed to silence.
4. **`st_bus::RedisPublisher` is dead.** The prior "`st-bus/src/fanout.rs:36-52` publishes and warns" describes no live path. The indexer's `grpc:wallet:*` / `grpc:botwallet:*` publishes now go through a leader-fenced Lua drain (`st-indexerd.rs:11520-11560`).
5. **Missed indexer keys:** `registry:ledger`, `registry:meta`, `registry:closed_mints` (unbounded, sole copy), `registry:cpmm_watch`, `pumpswap:pools:rank`, `meteora:pools:rank`, `dbc:curve_params` (+`:v2`), `backfill:trade_pending`, the `backfill7d:*` family, `heal:*`, `indexer:leader:epoch`. **Missed Lua:** 8 indexer scripts (fences, chainmeta, pool book, leader refresh).
6. **`kols:leaderboard:*`**: st-indexer `kol_reconciler.rs` only **reads** (GET). The prior trace listed it as a producer.
7. **`config:invalidate:*` consumers are only st-api and st-botd**, not "every service".
8. **`indexer:leader`**: TTL 30s / refresh 5s / 2s op timeout. The term source is now a **Postgres sequence by default** (`ST_LEADER_EPOCH_PG`), and Redis INCR is only an opt-out fallback. Fencing is server-side Lua on every indexer write or publish. The prior "No fencing token" (st-api leader.rs) does not apply to the indexer.
9. **Wallet ledger (`walletfree:` etc.) is likely dormant in prod.** Default InMemory, and `WALLET_LEDGER_BACKEND` is absent from all manifests and sops. The prior trace presented it as the live authoritative ledger. Conversely, `coord:adm` is likely **active**: the prod `CONTENTION_BACKEND` ciphertext length fits `redis`. Both points are inference.
10. `robinhood:holders:wanted` ZSET (evm-api → evm-indexer demand signal) was not in the prior inventory.
11. `chain:blockhash` has a 30s PEXPIRE hygiene TTL and a 6-slot lag. `blockhash:updates` is conflated to 1 Hz and emitted only after a landed write.
12. New systemic facts: **no Redis response timeout anywhere**; **st-indexerd hard-fails boot on Redis unreachable**; the indexer's `wallets:control` subscriber **does not resubscribe** after stream end; and `pumpswap:pools` / `meteora:pools` / `registry:closed_mints` have **no size bound**.
13. Still true: `st-cache` is dead; `st-users` has an unused redis dep; `wallet:created:*` has dual writers (indexer: cap 500, 30d; st-api `pumpportal_subs.rs:674`); `grpc:account:*` and `grpc:slots` are dead.

## Part B2 delta

| # | Prior claim | Now (`[main]` 3f057dbae unless noted) |
|---|---|---|
| 1 | "Chain-namespacing at `redis_keys.rs:148-193`" presented as the shared contract | **[rh-only].** `[main] st-common/src/redis_keys.rs` is 99 lines: pool-book hashes plus two scalar channels, no `channel_for`/`CHAIN_SOLANA`. rh adds 185 lines (`[rh] :100-284`). |
| 2 | "st-ws-server `redis_bridge.rs:498` subscribes `bots:events`" | Code exists but is **not started**: `bot_per_user = true` is hard-coded (`main.rs:248-249,328-330`). ws-server consumes only `bots:events:{u}`. |
| 3 | "Every st-api replica subscribes and deserialises the whole bus" | **Fixed in prod** by `ST_API_BOT_EVENTS_CHANNEL=critical` (`st-api.yaml:156-166`, 2026-09-10). Aggregate `bots:events` now has **no prod subscriber** but is still published at full rate. |
| 4 | "st-ws-server boot: every `start_*().await?` propagates a failed initial subscribe" | **Wrong now.** All `start_*` spawn reconnect loops and return `Ok(())`. Only `ConnectionManager::new` (`main.rs:192-194`) is a boot dependency. |
| 5 | Prod Redis "AUTH none" | Still true in the manifest. **New evidence:** the SOPS ciphertext length of `REDIS_URL` (18 bytes = `redis://redis:6379`) indicates no password in the URL (INFERRED). |
| 6 | "`coord:adm:{mint}` may not be active (default in_memory)" | Prod and staging `CONTENTION_BACKEND` ciphertext is 5 bytes ⇒ `redis` ⇒ **active** (INFERRED). |
| 7 | `walletfree:`/`walletinflight:` framed as "authoritative live-money state" | Code accurate, but **dormant in prod**: `WALLET_LEDGER_BACKEND` unset ⇒ `in_memory` (`st-botd/src/main.rs:16-21`); st-botd single replica (`st-botd.yaml:15-17`). |
| 8 | `pumpportal_subs` keys (`tokens:meta/new/about_to_migrate/migrated`, st-api writer of `wallet:created`) listed as live caches | **Dead**: `pumpportal_subs disabled` (`st-api/src/main.rs:762-767`). Also unlisted before: `tokens:vol:*`, `tokens:txs:*`, `tokens:last_column:*`. `routes/wallets.rs:226` still reads `tokens:meta:{mint}`, which has no live writer, so that hydration is a no-op. |
| 9 | Dead channels: `birdeye:sub_ref`, `whale:trades`, `grpc:pump_trades` | Dead set is larger: add `grpc:new_tokens` (no `BusEvent::NewToken` constructed anywhere, so st-api's `SniperEngine` and bot_engine NEW_TOKENS listener are idle), `grpc:raydium_pools`, `pulse:new_listings`, `pf:state:{new,final_stretch,migrated}` (indexer says "no legacy pf:state", `st-indexerd.rs:16`), `token:*` pattern. |
| 10 | Channel count "29 pub/sub channels" | [main]: 18 live names/families + 11 dead + 2 unpopulated (§2.6). |
| 11 | Not listed | New keys/channels: `x:events`, `x:control` (st-api xtracker, `xtracker.rs:36-38`); `tracker:bf:*`, `tracker:balrefresh:wallet:*`, `trackers:balrefresh:*`, `trackers:scan*`, `trackers:monitor:*`, `portfolio:swaphist:*`, `portfolio:transfers[:v2]:*`, `tokens:watchlist_count:*`. **[main-only]:** `ai:mint_lock:{u}` with 2 Lua scripts, `arena-clone:{k}` claims, rate-limit subjects `refreship:`, `authuser:`, `pubip:`, `addr:`. |
| 12 | "`authip:{ip}` string key, rate limit" | Not a key of its own: it is a *subject* inside `rl:user:{subject}:{group}` (`rate_limit.rs:204`; `routes/auth.rs:143`). |
| 13 | Leader list "6 st-api locks, sticky" | Still 6, but only `st-api:writers:leader` is sticky SET-EX renew. `portfolio:pnl:leader` and `walletstream:leader` use Lua CAS PEXPIRE and **step down on consecutive refresh errors** (`portfolio_pnl.rs:1290-1300`; `wallet_stream.rs:648-664`). |
| 14 | "`price:updates` … order_executor falls back to polling" | Producer is st-api `price_publisher` (leader, `main.rs:1987`), which subscribes to the **entire `pulse:events` firehose on every st-api replica** (`price_publisher.rs:65-104`). That is an unbounded-pubsub OOM surface the prior trace did not flag. The `order_executor.rs:19-22` doc still claims there is no publisher. |
| 15 | Not analysed | redis-rs has **no response timeout** by default, and no serving crate sets one, so a partition hangs rather than fails open or closed (§3.4). Pubsub is **unbounded** client-side (`pubsub.rs:395`). Server `client-output-buffer-limit` pubsub not overridden in prod (default 32mb/8mb/60s). |
| 16 | Not analysed | RDB-restore replays `botcmd` entries after the snapshot's last-delivered-id (§3.3). The botd consumer name uses PID, possibly always 1 (UNVERIFIED). `BotdControlPublisher` serializes all XADDs behind one `AsyncMutex` (`botd_control.rs:561`). |
| 17 | "Prod Redis on dataarm (redis.yaml)" and resource figures | Unchanged except placement is `dataarm8`, co-located with indexer (`redis.yaml:49-52,66-67`). Manifest header still claims "no durable money state lives here" (`:8-9`), contradicted by its own `:134-137` and by `swap:intent`. |
| 18 | Prior feed/testing table | Still accurate. Feed hub is the only Redis with `requirepass` and a pubsub buffer cap (`feed.yaml:64-68`). **[rh-only]** `k8s/testing/evm/evm-lane.yaml` wires st-indexerd-evm to the tenant Redis. |
| 19 | rh described as the superset tree | rh diverged at `232a2f0c2` (09-09): main is 342 commits ahead, rh 309. rh's prod manifest lacks the critical-channel switch. |

---


## Part C delta

1. **Wrong premise.** The prior audit ran against a robinhood SHA and implicitly treated it as the superset. Main and robinhood have diverged (342 and 309 unique commits), and **prod runs main**.
2. **`candles_1m` TTL is now 365 days in [main]** (0053, boot-applied), not 30. [rh] is still 30. Prod also sets `TERMINAL_CANDLE_1M_READ=1` (st-indexerd.yaml:682-683); the prior audit said it was off pending repair.
3. **`CH_MINT_DAILY_READ=1`, `CH_MINT_DAILY_MV=1` and `TRADER_PNL_MV=1` are live in prod** (st-indexerd.yaml:386-389, 503-504, 545-548). The prior audit said `CH_MINT_DAILY_READ=0`.
4. **New table `pulse.token_boosts`** ([main] 0055), with writer and reader. New [rh] EVM migrations 0069-0072, including `pulse_evm.wallet_cohorts`.
5. **Migration number collisions** across trees (0053, 0055; 0052 duplicated in rh). The prior audit listed only numbering gaps.
6. **Writer shape.** The prior audit said "one drain task per table". The code has **one `writer_loop` task** over one 100k mpsc, with per-table Inserters inside it ([main] clickhouse.rs:9113, :9281-9289). Line numbers moved: batch :509/:516 (was :482/:489), INSERT_SETTINGS :2880 (was :2853). The file is now 17,215 lines in main and 16,431 in rh.
7. **Concurrency cap is 56, not 40** (clickhouse.yaml:386). Prod per-query memory is 4 GB via env (st-indexerd.yaml:348-349) against a 4.5 GB constraint ceiling.
8. **st-api writes to ClickHouse beyond `pulse.ingest_breaks`**: `wt.fills` and `wt.token_identity` (wallet_ledger/ch.rs:293, :803). "The only place st-api writes" holds for `pulse.*` only.
9. **Credential exposure.** `CLICKHOUSE_URL/USER/PASSWORD` sit in the shared `trenchers-secrets`, so every workload has the full `trenchers` credential (secrets.enc.yaml:21-25). The prior audit did not flag this.
10. **Workload profiles are still unused.** `st_interactive`/`st_background` remain unadopted (clickhouse.yaml:359, :488). Lane separation in code relies on `priority` settings (trade_backfill.rs:1474-1484).
11. **Staging CH is 25.3 Altinity and prod is 24.8 upstream.** Staging is therefore not a faithful test of prod CH behaviour.
12. **Confirmed unchanged:** single node, no replication or Keeper, 512Gi PVC, blob tier plus 45Gi SLRU cache, backup sidecar config, `pulse.trades` key `(slot, signature, event_index)` with bloom indexes, 0006/0028/0036/0037/0040/0050/0051 MANUAL, no `async_insert`.

## Part D delta

1. **Wrong for prod**: "prod pods already hold an idle Hood subscription (`WS_CHAINS` unset)". `extra_chains_from_env`, `SetPulseChains`, `broadcast_pulse_raw_for_chain` and `CHAIN_SOLANA` / `channel_for` exist **only on [rh]**. [main] st-common/redis_keys.rs has no chain namespacing and [main] st-ws / st-ws-server have zero chain code. The prior trace was on the robinhood branch and attributed branch code to prod.
2. **Line numbers shifted**:
   - indexer router is [main] http_server.rs:5072-5116 (prior 5061-5114, which matches [rh] 5059-5101)
   - `redis_keys` chain block is [rh] :101-213 (prior :110-192)
   - `channel_for` is [rh] :152 (prior :147)
   - `CHAIN_ROBINHOOD` is [rh] lib.rs:70 (prior :66)
   - `check_chain` is [rh] http_server.rs:455 (prior :160)
   - evm-api replicas is evm-lane.yaml:341 (prior :338); Ingress :419-435 (prior :404-421)
3. **"Seven distinct leader locks" in st-api is wrong**: there are six Redis keys. `tuner_scheduler_is_leader` is a gauge on the shared `st-api:writers:leader` election ([main] tuner/scheduler.rs:38,303; tuner/metrics.rs:117).
4. **New since prior**:
   - [rh] chain **board room** `{chain}:board`, and room-only `stats` / `bar` / `status` kinds for non-Solana chains (st#2209)
   - per-trade conflation key
   - `holders_wanted` chain key (`robinhood:holders:wanted`)
   - `MAX_PULSE_CHAINS_PER_SESSION` const
5. **Not in prior traces (new findings)**:
   - the indexer lock is not released on shutdown
   - the pulse HTTP server binds only after leadership
   - PG epoch-mint failure silently disables the board publisher for the term
   - CH unavailability crash-loops indexer boot
   - swap idempotency fails open
   - SniperEngine is per-replica with in-memory spend limits (multi-replica money risk)
   - the Azure LB probe for pulse targets main-runtime `/healthz` rather than the isolated plane
   - indexer + Redis share one node
6. **Memory note `st-api-multi-replica-blockers` (07-26) partly stale**: order_executor now has an atomic claim (repo_orders.rs:208), and price_publisher, snapshot and gamification ride the writers leader. SniperEngine remains unguarded.
7. **Prior "3 of 26 routes auth"**: confirmed 26 routes. The token-gated ones are `/debug/holders`, `/debug/cohorts` (`DEBUG_ROUTES_TOKEN`) and `/admin/recompute` (`INDEXER_ADMIN_TOKEN`).
8. **Migration-number collisions between main and rh** (0052/0053/0055) are not mentioned in either prior trace.

---

# Appendix: per-part risk candidate lists

## Part A risks

1. **Single ingest provider, single process, no failover armed.** Prod has one Helius LaserStream key/region, no `LASERSTREAM_FALLBACK_*`, and a singleton indexer. SDK connect failures retry silently for up to 20 min before the app even sees an error (`[sdk] client.rs:22`, `:256-270`).
2. **Additive-MV double-fold paths remain outside R12.**
   - (a) SDK internal 31-slot replay on EOF/connect retry;
   - (b) frontier-regression heals through the unfiltered Live replay lane / block walk.

   Corruption would be permanent and invisible to RMT. The J1/J7 audits count rows, not MV folds (inference; UNVERIFIED in data).
3. **Every stream break is a data hole in prod** (resume killed): RAM never recovers the trades (ClickHouse-only heal; raise-only counter rebuild), and the tee consumers (staging/ft) lose those frames permanently (no tee replay).
4. **`[rh]` would re-arm the 09-09 resume outage** if shipped to prod or run on direct Helius: no `HeadUnknown` fix, no manifest pin.
5. **CH writer is one serial task behind a 100k `try_send` channel.** Any ClickHouse slowness (retries up to ~21 s, saturation ≤60 s) converts directly into dropped live rows, then watermark regression, then re-heal load (feeding risk 2b).
6. **In-RAM registry has no signature/event dedupe.** Correctness depends on every replay path being RAM-free or band-gated; venue trades in a resume band are not gated.
7. **Processed commitment with no retraction** on the Solana plane. Phantoms are measured (J7) but never removed from `pulse.trades` or the MVs.
8. **Unbounded redis-rs pubsub buffers in every subscriber**, plus st-bus's blocking `send().await`: a slow consumer means unbounded RSS growth rather than loss (st-api/ws-server OOM class).
9. **Lossy pub/sub as the only live transport:**
   - a pulse publish error drops the batch with no resync;
   - wallet fills (`grpc:wallet:*`, which feed copy-trade/money paths) are `try_send`-dropped and pub/sub-only;
   - there is no replay for any consumer that reconnects.
10. **Tee is plaintext/unauthenticated with no replay.** Security is purely network scoping. Staging's re-serve rides an internal LB across VNet peering. Source restarts silently lose frames for every downstream environment.
11. **Ingest backpressure ultimately stalls the socket.** Lanes await on full, so a slow handler lane (lane 0 carries all multi-mint/aggregator txs) can re-create the 08-27 "client could not keep up" kill.
12. **Uncompressed gRPC wire** against a bill driven by encoded bytes (credit cost; separate from correctness).

## Part B2 risks

1. **One unauthenticated, unreplicated Redis is a hard SPOF for trading, bots and all realtime.** It combines a queue (`botcmd`), sole-copy money state (`swap:intent`), the money idempotency guard (`swap:idem`), all leader election, and all pub/sub. There is no Sentinel, replica or PDB, and it is `safe-to-evict: false` on a single `dataarm8` node (`redis.yaml:23,36,66`). Boot of st-api, ws-server and st-botd hard-depends on it.
2. **No response timeouts on any ConnectionManager.** A black-hole partition turns every documented fail-open/fail-closed posture into a hang: request pile-up in st-api and a stalled botcmd mutex (§3.4).
3. **Unbounded client-side pubsub buffering (redis-rs 0.27).** The OOM class is only partially mitigated. st-api still drains the full `pulse:events` firehose on every replica, and ws-server drains `pulse:events`, `room:events` and `board:pulse`.
4. **`swap:idem` claim fails open.** Combined with a Redis wipe or restart, retries can double-execute real swaps. `swap:intent` loss makes landed trades unrecorded.
5. **`botcmd` durability relies on Redis with AOF off.** An empty restart silently loses commands (group at `$`). An RDB restore replays up to 15 min of commands, guarded only by a RAM seq fence plus a 30s age gate.
6. **st-api leaders have no fencing and `writers:leader` is sticky on error.** A partition yields double producers of `price:updates`, `fee:updates`, notifications and points (accepted in `leader.rs:31`; `st-api.yaml:107-109`).
7. **Pub/sub has no replay.** Bot fills (`bots:events:{u}`, `bots:events:critical`), notifications and gamification awards are lost across any subscriber reconnect or Redis blip. Critical money-truth notifications ride fire-and-forget pub/sub.
8. **Period leaderboards are sole-copy in Redis**, with a discarded ZINCRBY result and no rebuild path.
9. **Aggregate `bots:events` is still published at ~5.8k msg/s to zero prod consumers.** That is wasted Redis CPU and bandwidth on the single-threaded server shared with the indexer's snapshot writes.
10. **Dead subscriptions** (11) hold Redis connections, and their idle listeners mislead operators (`whale:trades` shows in `PUBSUB CHANNELS`).
11. **Multi-region blockers in Redis form:** `swap:idem`, `swap:intent:lock`, `coord:adm`, the wallet ledger (if enabled), 6 leader locks, `rl:*`, `wt:recon:budget` and `config:invalidate` all assume one global Redis. Only `botcmd:{region}` is region-keyed. There is no `chain` component in any main key; rh's `channel_for` covers pub/sub plus `wallet:created`/`holders:wanted` only.
12. **Staging and testing have no persistence at all**, and staging exposes a replica of a nopass Redis through an internal LB. Tenant and feed networks rely on a read-only replica and NetworkPolicy, not auth.
