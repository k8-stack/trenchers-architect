# L2: Backend hot-path latency trace (provider socket to browser bytes, plus bot/trade path)

- **Code:** prod `origin/main` @ `3af266207`. Prod was actually running `774cec918`, an ancestor, at trace time.
- **Paths:** all `path:line` citations are relative to `crates/` unless they start with `k8s/`. Every one was verified in this checkout.
- **Method:**
  - Five parallel read-only traces. Their full notes are appended below as Appendices A-E.
  - Load-bearing claims were spot-checked by hand (room coalesce, price_publisher kind filter, leader lock release, executor `join!`, per-bot clone, board constants, runtime thread split).
  - Numbers tagged **(prom)** are prod Prometheus reads from 2026-09-15.
  - Numbers tagged **(doc)** come from `docs/architecture/trade-submit-boundary.md`.
  - Numbers tagged **(est)** are estimates.
- **Scope:** no code was modified.

## 0. Headline

Steady-state server-side processing is fast.
- **Ingest:** each handler takes about 411 µs per update, lane queue depth is at most 2, and there is zero saturation (prom).
- **Publish:** the registry-to-Redis-ack lag averages 8.7 ms, with 98% under 100 ms (prom).
- **ws-server:** no timers or debounces exist on any send loop.

The visible delay is therefore mostly **deliberate cadence constants** and **round trips/serialization in the trade and read paths**, not CPU:

1. Every token-page room frame is held on a **fixed 250 ms tick**.
2. Chart candles stream **only when a bar closes**.
3. Bots are **strictly serial per bot**, and every direct pump trade **waits for a Jupiter quote**.
4. The indexer HTTP plane runs on **one read thread**, and `/open` is gated by 60 s-deadline ClickHouse legs.
5. Deploys cause **60-90 s blackouts**. Recreate is compounded by a leader lock that is not released and only expires after its 30 s TTL.

## 1. Top 10 code-induced delays, ranked by user-visible impact

| # | Delay | User sees | Size | Cite | Fix |
|---|---|---|---|---|---|
| 1 | Indexer deploy = Recreate + leader lock left to expire + no Ready standby | Board, token page, price, candles and bot signals all frozen | 60-90 s per deploy | `k8s/frankfurt/apps/st-indexerd.yaml:14-15`; `st-indexer/src/leader.rs:653-655` (stop does not DEL), TTL `:556` (30 s); standby never Ready `bin/st-indexerd.rs:7848,8251` | Fenced `DEL if val==id` on clean shutdown. Warm standby with a lease-handoff readiness gate. |
| 2 | Room coalesce tick fixed at 250 ms, `MissedTickBehavior::Delay`, no env override | Token page tape rows and header stats arrive in 0-250 ms steps (mean ~125 ms), on top of everything else | 0-250 ms on every frame | `st-indexer/src/terminal/rooms.rs:1177`, `:1231`, `:1295-1297`, drain on tick `:1307-1311` | Send immediately when idle (leading edge) and coalesce only under burst. Or lower to 50-100 ms with an env knob. |
| 3 | Bot loop is serial: the entire swap (quote, sign, send, confirm) runs inside the bot's own task | Bot misses its own TP/SL and new signals while a swap is in flight (~1-2 s) | ~1.1-1.7 s head-of-line per swap (est) | `st-sniper/src/bot_engine.rs:8590-8607`; mailbox drop on full `:4903` | Spawn swap as a child task with a per-bot in-flight guard. The loop keeps evaluating exits. |
| 4 | Direct pump/curve path waits for the Jupiter quote. `tokio::join!(balance, quote, blockhash, fee)` means the slowest leg gates the build, and the mint is then re-read twice in sequence | Bot and manual trade time-to-wire | +100-300 ms (Jupiter HTTP, est) + 2 serial RPC reads (~50-150 ms each, est) | `st-engine/src/executor.rs:4965`; mint guard `:5089-5097`; curve read `:6901-6911` | Skip the quote for direct venues, or race it. Fold the mint read into the first join batch. |
| 5 | st-botd is wired without the st-api fast paths: no wallet-stream confirm wake (pure 150 ms polling), no Redis `chain:blockhash` consumer (RPC refresh every 20 s), Privy connection not pre-warmed, `getTransaction` cost lookup before `BotTradeOpened` is emitted | Bot confirm and "position opened" appear late | Confirm granularity 150 ms; open-event delayed by one extra `getTransaction` on the 50 rps background budget (~100 ms to seconds, est) | `st-botd/src/lib.rs:188-193`; `st-engine/src/executor.rs:14786`, `:14823`; `st-solana/src/client.rs:2704`; `st-sniper/src/bot_engine.rs:8813` vs `:8874/:8911` | Wire `grpc:botwallet` confirm wake and `ST_CHAINMETA_CONSUME` in botd. Warm the Privy pool. Emit the open event before the cost lookup and backfill cost later. |
| 6 | Candles stream only closed bars; there is no open-bar producer. HTTP candle freshness = CH writer batch (1 s / 5000 rows) + FE 2 s poll | Last candle lags; on slow tokens it sits unclosed until the next trade in a later second | Live bar: 1-3 s over HTTP; unbounded on thin tokens | `st-indexer/src/terminal/rooms.rs:290-324`; `st-indexer/src/persistence/clickhouse.rs:509,516`; ring holds only >90 s old bars `st-indexer/src/terminal/candle_ring.rs:263` | Emit an open-bar frame per coalesce tick from room state. Serve the tail from RAM. |
| 7 | Indexer HTTP runs on 1 read thread (limits.cpu 7000m gives 6 ingest + 1 read). No concurrency limit, timeout or shed. JSON and gzip on that thread | Terminal first paint (`/open`, `/candles`, `/trades`, holders, `/pulse` snapshot) queues behind any heavy request | Queueing: ms normally, seconds under burst (est); Server-Timing under-reports because it stamps before gzip | `st-indexer/src/runtime.rs:180`; `k8s/frankfurt/apps/st-indexerd.yaml:785-802`; `st-indexer/src/http_server.rs:5238` | Raise to 2 read threads (the cap) or split reads into a separate pod. Add a timeout + load-shed layer. |
| 8 | `/open` joins candles + status + cold card. Status and cold card have 60 s CH deadlines, and candles bypass the RAM ring | Terminal time-to-first-paint tail equals the slowest leg | p50 fine (~9 ms queries per comment); tail up to 60 s on CH stall | `st-indexer/src/http_server.rs:3092-3101`; `st-indexer/src/trade_backfill.rs:1314,1538`; ring path `http_server.rs:710` | Route `/open` candles through the ring. ~1.5 s deadline per leg with partial response. |
| 9 | ws-server fan-out is inline in the Redis reader, every broadcast walks all sessions (no mint to sessions index), and redis-rs buffers unbounded behind it. Parked latest-wins frames drain only on the next fan-out or the 30 s ping sweep. One `send` (write+flush) per frame | Normally µs-ms. Under load, all clients slip by seconds with no drop signal. Quiet rooms can hold a parked frame up to 30 s | 0 to seconds; parked up to 30 s | `st-ws-server/src/redis_bridge.rs:704,1284`; `st-ws/src/manager.rs:3128,3343,3671` (walks), `:3783,:3907` (drain points); `redis-0.27.6/src/aio/pubsub.rs:265`; `st-ws-server/src/ws_route.rs:759` | Decouple reader via bounded channel with lag metric. Mint-to-session index for rooms. Writer drains backlog. `recv_many` + feed + one flush. |
| 10 | st-api `price_publisher` ignores `kind:"trade"` keyframes (accepts only `price_update`/`terminal_trade`). A token trading less often than every 10 s only ever emits full `trade` frames, so it gets no `price:updates`, and limit/stop orders fall back to a 10 s poll. One un-batched PUBLISH per price | Limit/stop triggers and price-dependent UI on thin tokens lag up to 10 s | 0-10 s | `st-api/src/price_publisher.rs:163`, `:132`; keyframer `st-indexer/src/fanout/redis_bridge.rs:73`, `:120-151`; `st-api/src/order_executor.rs:70` | Accept `trade` frames (they carry price). Pipeline publishes. |

**Near misses (#11-#16):**
- **Holders panel runs its steps serially.** Trader aggregates run under a per-mint lock (≤8 s scan, 20 s cache), then `holder_book`, then an uncached Helius `getMultipleAccounts` on every request with a 3 s timeout (`st-indexer/src/terminal/traders.rs:469,979`; `st-indexer/src/terminal/sol_balances.rs:57-90`; `st-indexer/src/http_server.rs:3880`).
- **Manual confirmed toast holds.** It polls Redis every 200 ms for up to 3 s waiting on the indexer fill price (`st-api/src/own_fill_stamp.rs:23-41`, called at `st-api/src/routes/trades.rs:1626`).
- **Every signal is deep-cloned to every bot, paper bots included.** There is no interest index (`st-sniper/src/bot_engine.rs:4893-4897`).
- **st-api auth does a Postgres user-row read per request.** It runs inside a 20-permit global limiter with no timeout (`st-api/src/middleware.rs:100,155`; `st-api/src/router.rs:27,745-746`).
- **A new ClickHouse client is built per call.** Idle sockets drop after 2 s, so each call pays a fresh TCP connect and DNS lookup (`st-indexer/src/terminal/trades.rs:449`, `st-indexer/src/terminal/traders.rs:877`, …; `clickhouse-0.13.3/src/http_client.rs:45,75`).
- **Earliest signal is unused.** Ingest is `processed` only; `subscribe_preprocessed` exists in the SDK but is not used (`st-indexer/src/laser.rs:717`; `helius-laserstream-0.4.1/src/client.rs:378`). PumpSwap fills on unlearned pools wait for the next BlockMeta, ≥400 ms (`st-indexer/src/registry/pending_fills.rs:140`).

## 2. Latency budget table (consolidated; per-section tables with more rows are in the appendices)

### 2.1 Provider → ingest (Appendix A)
| Hop | Mechanism | Constant / typical | file:line | Avoidable? | Fix idea |
|---|---|---|---|---|---|
| Provider commitment | Yellowstone tx filter at `processed` (env `ST_PUMP_COMMITMENT`) | Already the earliest executed commitment; ~slot time 400 ms after leader | `st-indexer/src/laser.rs:717`; `st-indexer/src/bin/st-indexerd.rs:10666` | Partly | Preprocessed/deshred lane for creates only (`subscribe_preprocessed`, SDK `client.rs:378`) |
| Region / transport | `fra` endpoint, uncompressed protobuf, H2 windows 4/8 MB adaptive | RTT ~1-5 ms (est); no SDK buffer | `st-indexer/src/laser.rs:40`; SDK `config.rs`, `client.rs:336-354` | No | Keep uncompressed (CPU > bytes on intra-region) |
| Reconnect | SDK fixed 5 s retry; app 1→30 s; no fallback provider in prod | 5-30 s on break (rare; resubscribes 0 prom) | SDK `client.rs:23`; `st-indexer/src/laser.rs:2170-2176` | Yes | Arm `LASERSTREAM_FALLBACK_*`; shorter first retry |
| Tee tap | broadcast 16 384; forces deep copy of each update in lane worker when a sink holds the Arc | µs, per-update alloc | `st-indexer/src/laser.rs:1816-1817`; `k8s/frankfurt/apps/st-indexerd.yaml:185` | Yes | Pass update by reference to handler |
| Router / lanes | 4 lanes × mpsc 4096; multi-mint/no-mint txs (36%) pinned to lane 0 | depth ≤2 (prom); lane 0 ~3.2× load | `st-indexer/src/laser.rs:1349-1356` | Yes (burst risk) | Hash multi-mint by first non-quote mint; move per-slot chores off lane 0 |
| Handler: parsers | 15 venue parsers run sequentially on every tx; each rebuilds account keys | ~411 µs/update total (prom) | `st-indexer/src/bin/st-indexerd.rs:2325…4138`; `st-indexer/src/tx.rs:121,153,194` | Yes (CPU) | Program-id pre-dispatch from key list built at `st-indexerd.rs:2205` |
| Handler I/O | None awaited (sync fn, `try_send`/`offer`) | 0 | `st-indexer/src/laser.rs:1685` | n/a | — |
| Metadata enrichment | Non-pump create names/images/supply via async RPC enrichers | Card incomplete for 100s of ms to seconds (est) | `st-indexer/src/bin/st-indexerd.rs:2845,7211`; `st-indexer/src/registry_supply.rs:104` | Partly | Parse on-chain metadata inline from create tx where present |
| PumpSwap pending fills | Fill on unlearned pool waits for BlockMeta drain; drop after 120 s | ≥400 ms | `st-indexer/src/registry/pending_fills.rs:140`; `st-indexer/src/bin/st-indexerd.rs:2030-2048` | Yes | Drain on pool-learn event, not BlockMeta |
| Registry apply | DashMap shard; full 67-field card clone per trade (+ merge clone, + `set_card_quote` clone before change check); base58 re-encode | µs; alloc pressure | `st-indexer/src/registry/mod.rs:4680-4684,5936,3201-3207,4554-4592` | Yes | Arc fields / mutate in place; compare-before-clone |
| Slot ledger | Global `std::Mutex` per frame (recv task) and per trade (every lane) | µs, contention point | `st-indexer/src/slot_ledger.rs:1580-1597,1630,1658` | Yes | Per-lane counters, merge on tick |
| Runtime | Lanes share 6-thread runtime with reconcilers | HOL risk | `st-indexer/src/bin/st-indexerd.rs:1714-1723,8797` | Yes | Dedicated ingest runtime |
| Measurement | `ingest_lag = now - block_time` (whole seconds); `created_at` unused | Sub-second latency is not observable | `st-indexer/src/bin/st-indexerd.rs:2149-2178`; `geyser.proto:199` | Yes | Stamp recv/dequeue/publish with `created_at` |

### 2.2 Fold → Redis publish (Appendix B)
| Hop | Mechanism | Constant / typical | file:line | Avoidable? | Fix idea |
|---|---|---|---|---|---|
| pulse:events bridge | Drain-until-empty batch ≤128, no linger; 1 Lua (fence+PUBLISH×n) per batch | 8.7 ms mean send→ack; 99.64% <500 ms (prom) | `st-indexer/src/fanout/redis_bridge.rs:68,276-310`; `st-indexer/src/fanout/live_fence.rs:68-78,192` | Tail yes | Run bridges on non-ingest runtime |
| Keyframer | Full Trade on first sight / phase change / 10 s; otherwise `price_update` delta; nothing dropped | Price at trade rate | `st-indexer/src/fanout/redis_bridge.rs:73,120-151` | n/a | (see #10 consumer bug) |
| Quality floor | Env re-read ~11×/card event; suppresses wash/copycat, mcap>1000×liq, nameless non-pump ≤60 s | CPU; nameless cards invisible up to 60 s | `st-indexer/src/registry/mod.rs:625-638,446,500,686` | Yes (env) | Cache config in `OnceLock`/watch |
| Redis timeouts | `ConnectionManager` without response timeout on pulse/room/signals bridges | Hang until TCP gives up on Redis stall | `st-indexer/src/fanout/redis_bridge.rs` (ConnectionManager::new) | Yes | Set response timeout (e.g. 1 s) |
| board:pulse | 100 ms window, ack-gated; keepalive 1 s; snapshot 10 s; publish timeout 5 s | Row staleness ~70 ms mean, ~235 ms p99 (prom); ≤5 s on stall | `st-indexer/src/board_publisher.rs:76,214,216,221` | Mostly no | 50 ms window if FE can absorb |
| room frames | 250 ms coalesce tick (see #2); 25 rows/frame; prewarm rooms 32/s; trades dropped until room exists | 0-250 ms; new room up to seconds | `st-indexer/src/terminal/rooms.rs:1177,1295-1311`; `st-indexer/src/terminal/prewarm.rs:25,35` | Yes | Leading-edge flush; create room on first subscribe synchronously |
| room:events bridge | batch ≤256, 1 Lua per batch | p99 RTT 21 ms (prom) | `st-indexer/src/fanout/room_bridge.rs:48` | Tail | — |
| signals:trades | batch ≤128 same loop | ms | `st-indexer/src/fanout/redis_bridge.rs:583` | No | — |
| registry:snapshot | 1 s, 2000-field chunks, 10 ms sleep between chunks | 1 s + chunk sleeps (readers: st-api cold reads) | `st-indexer/src/persistence/snapshot.rs:84,124,131,1244` | Partly | Drop inter-chunk sleep if Redis latency ok |
| price:updates (st-api) | Ignores `trade` kind; one PUBLISH per price | 0-10 s on thin tokens | `st-api/src/price_publisher.rs:132,163` | Yes | See #10 |
| Postgres on publish | None (atomics) | 0 | `st-indexer/src/registry/mod.rs:2847,2941` | n/a | — |

### 2.3 Redis → st-ws-server → browser (Appendix C)
| Hop | Mechanism | Constant / typical | file:line | Avoidable? | Fix idea |
|---|---|---|---|---|---|
| Subscribers | ~19 pub/sub conns; reconnect 1→30 s; redis-rs unbounded buffer | µs; unbounded on slow fan-out | `st-ws-server/src/redis_bridge.rs:29-35`; `redis-0.27.6/src/aio/pubsub.rs:265` | Yes | Bounded hand-off + lag gauge |
| Fan-out | Inline in reader; O(all sessions) scan per event | µs-ms; grows with sessions | `st-ws-server/src/redis_bridge.rs:704,1284`; `st-ws/src/manager.rs:3128,3343,3671` | Yes | mint→sessions index |
| Encode | pulse raw verbatim (shared); typed events re-encoded 2-3× on one task; per-session copy/UTF-8 check for JSON | µs per session per frame | `st-ws/src/manager.rs:3453-3500`; `st-ws-server/src/ws_route.rs:145`; `st-ws-server/src/pulse_route.rs:521` | Yes | Encode once to `Bytes`, share |
| Per-session queue | mpsc 256; overflow → latest-wins/FIFO backlog drained only on next fan-out or 30 s ping sweep | 0 to 30 s for parked frames | `st-ws-server/src/main.rs:83`; `st-ws/src/manager.rs:3178,3430,3746,3783,3907` | Yes | Writer-side drain |
| Event broadcast | cap 4096; overflow drops for all + resync ≤1/2 s | loss → resync round trip | `st-ws-server/src/main.rs:82`; `st-ws/src/manager.rs:994,3876-3893` | Partly | Bigger cap / per-channel lanes |
| Socket write | one `sink.send` (write+flush) per frame | 150-250 syscalls/s per busy session | `st-ws-server/src/ws_route.rs:759`; `st-ws-server/src/pulse_route.rs:523` | Yes | `recv_many` + feed + flush |
| /pulse relay | tick fan-out under relay write lock; mailbox 1; no extra throttle (≤10 ticks/s from indexer) | µs-ms; blocks joins during fan-out | `st-ws/src/pulse_relay.rs:1048,1171,1570-1603` | Yes | Read lock / snapshot Arc swap |
| /pulse join | ~360 kB snapshot + up to ~100 ticks written one by one; waits ≤1 s for relay nudge if not ready | 100s of ms on join (est) | `st-ws-server/src/pulse_route.rs:639-653`; `st-ws-server/src/redis_bridge.rs:1444` | Yes | Single coalesced write; immediate nudge |
| Room subscribe | ack only, no snapshot | first data waits next room frame (≤250 ms + trade) | `st-ws/src/manager.rs:2861-2881` | Yes | Send room snapshot on subscribe |
| Compression | no permessage-deflate; opt-in app DEFLATE once per frame (L1 /ws, L6 /pulse ~123 µs/tick) | µs | `st-ws/src/manager.rs:767-771`; `st-ws/src/pulse_relay.rs:525` | No | — |
| TCP_NODELAY | set explicitly | 0 | `st-ws-server/src/main.rs:433-446` | n/a | — |
| Keepalive / auth | ping 30 s, reap 90 s; `/ws` JWT + 1 Redis EXISTS; `/pulse` JWT only | ~1 ms on connect | `st-ws/src/manager.rs:1393,3904`; `st-ws-server/src/pulse_route.rs:158-162`; `st-ws-server/src/ws_route.rs:193-212` | No | — |

### 2.4 HTTP read path (Appendix D)
| Hop | Mechanism | Constant / typical | file:line | Avoidable? | Fix idea |
|---|---|---|---|---|---|
| Geography | CF → Azure FRA leg ~306 ms (comment); 400-600 ms per request overhead vs 9 ms p50 query | Dominates first paint | `st-indexer/src/http_server.rs:5210`; FE `terminal-open-prefetch.ts:38-41` | Partly | Bundle more into `/open`; CF cache rule for settled candles (`s-maxage` already sent `http_server.rs:1102-1196`) |
| Indexer read runtime | 1 read thread; no limit/timeout/shed | queueing under burst | `st-indexer/src/runtime.rs:180`; `st-indexer/src/http_server.rs:5238` | Yes | 2 threads / read pod |
| /open | join(candles, status, cold card); CH deadline 60 s; bypasses ring | tail = slowest leg | `st-indexer/src/http_server.rs:3092-3101`; `st-indexer/src/trade_backfill.rs:1314,1538` | Yes | ring + 1.5 s per-leg deadline |
| /candles | ring (>90 s bars) + CH tail; MV 5 s + 2 retries × 5 s + raw permit (2 permits, 2.5 s wait) + raw 5 s | worst ~22 s; shed → empty chart | `st-indexer/src/terminal/candle_ring.rs:263`; `st-indexer/src/terminal/candles.rs:753,817,828,1656` | Yes | RAM tail from rooms; cap total budget |
| Candle freshness | CH writer batch 1 s/5000 rows + FE 2 s poll | 1-3 s | `st-indexer/src/persistence/clickhouse.rs:509,516` | Yes | stream open bar (#6) |
| /holders, top traders | serial: trader agg (20 s cache, ≤8 s) → holder_book → Helius `getMultipleAccounts` (3 s, uncached) ; traders + `wallet_links FINAL` uncached | 100s ms-seconds | `st-indexer/src/terminal/traders.rs:469,979`; `st-indexer/src/terminal/sol_balances.rs:57-90`; `st-indexer/src/http_server.rs:3880,3983-3990` | Yes | parallelize; cache balances 5-10 s |
| CH client | new client per call; idle socket 2 s; no request timeout | +TCP/DNS per call | `st-indexer/src/terminal/trades.rs:449` etc; `clickhouse-0.13.3/src/http_client.rs:45,75` | Yes | shared client, keepalive |
| st-api auth | local JWT + Postgres user row per request, repeated in handlers | +1-3 ms × n (est) | `st-api/src/middleware.rs:100,155`; `st-api/src/routes/portfolio.rs:3463,3947`; `st-api/src/routes/trades.rs:312` | Yes | few-second user-row cache |
| st-api concurrency | 20 global permits, auth inside permit, no timeout; PG pool 18, 5 s acquire | queueing under burst | `st-api/src/router.rs:27,745-746`; `st-db/src/pool.rs:56` | Yes | per-route lanes, timeout |
| st-api external calls | sol-balance miss → 50 rps paced RPC, retries ≤30 s; holdings → DexScreener/Jupiter without deadline | seconds on miss | `st-solana/src/rate_limit.rs:37`; `st-solana/src/client.rs:2894,2898`; `st-api/src/routes/portfolio.rs:3614`; `st-api/src/wallet_scan.rs:750` | Yes | deadlines + stale-while-revalidate |

### 2.5 Bot and manual trade path (Appendix E)
| Hop | Mechanism | Constant / typical | file:line | Avoidable? | Fix idea |
|---|---|---|---|---|---|
| Signal fan-out | Redis `signals:trades` → broadcast 4096 → deep clone to every bot mpsc(256); drop w/ warn when full | µs × bots (400+) | `st-sniper/src/bot_engine.rs:156,4893-4903` | Yes | mint/interest index; `Arc` share |
| Decision | Postgres exit-only check on every buy attempt | ~1-5 ms (est) | `st-sniper/src/bot_engine.rs:7929` | Yes | cache per bot |
| Serial bot loop | swap awaited inline | whole swap duration blocks bot | `st-sniper/src/bot_engine.rs:8590-8607` | Yes | child task |
| Build | join(balance, Jupiter quote, blockhash, fee) even for direct venues; then 2 serial mint reads | +100-300 ms quote (est), +2 RPC | `st-engine/src/executor.rs:4965,5089-5097,6901-6911` | Yes | skip quote; batch reads |
| Blockhash (botd) | RPC refresh 20 s; Redis `chain:blockhash` unused (`ST_CHAINMETA_CONSUME` unset) | occasional +RPC | `st-solana/src/client.rs:2704`; `st-botd/src/lib.rs:188-193` | Yes | enable consumer |
| Sign | Privy remote HTTP; warmer covers only Helius | 142 ms p50 (doc) | `st-signing/src/privy.rs`; `st-engine/src/executor.rs:14823` | Partly | warm Privy conn; local signer for bot keystore where allowed |
| Submit | Helius sender / landers | ~250-390 ms p50 to HTTP answer (doc, manual) | `st-api/src/routes/trades.rs` (`ST_TRADE_SUBMIT_BOUNDARY=1`) | No | — |
| Confirm (botd) | pure poll, 150 ms steps, no wallet-stream wake | confirm 672 ms p50 (doc) + up to 150 ms granularity | `st-engine/src/executor.rs:14786` | Yes | grpc:botwallet wake |
| Trade opened event | `getTransaction` cost lookup on 50 rps budget before record + emit | +100 ms-seconds (est) | `st-sniper/src/bot_engine.rs:8813,8874,8911` | Yes | emit first, backfill cost |
| Manual confirmed toast | waits confirm, then Redis poll 200 ms × ≤3 s for fill price | +0-3 s | `st-api/src/own_fill_stamp.rs:23-41`; `st-api/src/routes/trades.rs:1626` | Yes | emit at confirm, patch price later |
| Client-signed flow | prepare → client sign → complete = 2 client round trips (≥2 × ~300-600 ms from India via CF, est) | 2 RTT | `st-api/src/client_signing.rs`; `st-engine/src/client_signed.rs` | Partly | pre-prepare on quote view |

### 2.6 Deploy / restart (Appendix E)
| Hop | Mechanism | Constant / typical | file:line | Avoidable? | Fix idea |
|---|---|---|---|---|---|
| st-indexerd | Recreate; lock not deleted (30 s TTL); standby never Ready; ring/image cache wiped; ring hydrate budget 180 s @ conc 2 | 60-90 s blackout + cold charts ≤180 s | `k8s/frankfurt/apps/st-indexerd.yaml:15`; `st-indexer/src/leader.rs:556,653-655`; `st-indexer/src/bin/st-indexerd.rs:7848,8251`; `st-indexer/src/terminal/ring_hydrate.rs:147,153` | Yes | DEL-on-shutdown + warm standby |
| st-botd | Recreate, 30 s drain; bots started serially w/ several PG RTT each; SharedWalletNative region scan per custodial bot (O(n²)); signals during gap lost | tens of seconds+ (est) | `k8s/frankfurt/apps/st-botd.yaml:15-17`; `st-botd/src/lib.rs:559`; `st-sniper/src/bot_engine.rs:2452-2453,3636-3641` | Yes | parallel start, one region scan |
| st-ws-server | shutdown broadcasts reconnect to all at once, 5 s + ≤10 s drain; TCP-only readiness; no preStop; FE redial 1.05-1.95 s | reconnect storm + snapshot re-send | `st-ws-server/src/main.rs:458-470` | Yes | preStop sleep; staggered reconnect hints |
| st-api | readiness `/health/live`; blockhash/ALT/TLS caches cold on first trades | first trades slower (est +100s ms) | `k8s/frankfurt/apps/st-api.yaml:390-396` | Yes | warm-cache readiness gate |

## 3. What a user sees, end-to-end (composition)

- **Board row update:**
  - chain → processed stream: slot ~400 ms
  - ingest: <1 ms
  - board window wait: 0-100 ms, plus sample ~35-94 ms
  - Redis: ~1-10 ms
  - relay/ws: µs-ms
  - CF/Internet: RTT
  - **≈ 0.5-0.7 s after slot processing on healthy days.** It's not code-dominated.
- **Token page trade row / header:** ingest <1 ms, then **room tick 0-250 ms**, then bridge ~9 ms, then ws µs-ms. **The tick is the largest avoidable piece.**
- **Chart live candle:** closed bar only (next-trade dependent). HTTP tail ≥1 s writer batch + 2 s FE poll. **This is the worst freshness surface.**
- **Terminal first paint:** geography (~300-600 ms per round trip) × number of requests. `/open` tail equals its slowest ClickHouse leg (60 s deadline). All reads go through 1 indexer read thread.
- **Bot reaction:**
  - signal publish ~ms
  - fan-out µs
  - build 150-400 ms (quote + RPCs, est)
  - Privy sign 142 ms p50
  - send, then confirm 672 ms p50 with 150 ms poll granularity
  - `getTransaction` before open event
  - **≈ 350-550 ms to wire, 1.1-1.7 s to "opened" (est).** The bot is blind for that whole window.
- **Manual trade:** HTTP answer ~250-390 ms p50; confirm ~1.06 s p50 total (doc); the "confirmed" toast can add up to 3 s more.

## 4. Not issues (checked)

- **Ingest handler:** no I/O is awaited inside it.
- **Ingest queues:** lane saturation is 0.
- **ws-server Nagle:** TCP_NODELAY is set on the ws-server.
- **ws-server compression:** no permessage-deflate.
- **Publish path:** no Postgres on it.
- **Batching delays:** redis/room/signals bridges have no linger timers.
- **Holders RPC:** no `getTokenLargestAccounts` or `getProgramAccounts` on user requests.
- **st-api proxy hop:** st-api does not proxy the indexer.
- **LaserStream transport:** already the `fra` region, `processed` commitment, and uncompressed.

---
# Appendices (full section notes from the parallel traces)


---
<!-- Appendix: notes-A-provider-ingest.md -->

## Appendix: Notes A: Solana provider + ingest hot path latency (st-indexerd)

Checkout: `lat-main` @ `3af266207` (origin/main). Prod pod image is `774cec918`, which is an ancestor of this HEAD, so the checkout is slightly NEWER than what runs in prod.
All `path:line` below are verified in this checkout. Paths are relative to the checkout root.
SDK paths are under `~/.cargo/registry/src/index.crates.io-1949cf8c6b5b557f/` (helius-laserstream-0.4.1, laserstream-core-proto-9.3.0, tokio-1.52.3).

## 0. Live prod numbers (Prometheus, franktrench-production, pulled 2026-09-15, 30m window unless noted)

| metric | value | reading |
|---|---|---|
| `st_indexer_ingest_tx_route_total` by class | single_mint 457/s, no_mint 201/s, multi_mint 54/s | 36% of txs (255/s) are pinned to lane 0 |
| handler busy (`rate(busy_seconds)`) | 0.30 core, summed over all 4 lanes | handlers are NOT CPU-bound |
| mean handler service time | 411 µs per update, over ~730 updates/s (all frame types) | since boot: 24,975 s / 69.46M = 360 µs |
| `ingest_queue_depth_lane` max over 30m | lane0=2, lane1=1, lane2=0, lane3=0 | no queueing |
| `ingest_queue_saturated_total` | 0 | the socket is never back-pressured |
| `stream_resubscribes_total` | 0 | stable connection |
| container CPU | 2.12 cores of a 7-core limit | handlers are ~14% of pod CPU; the rest is background work on the same runtime |
| `ingest_lag_ms` since boot | mean 1,300 ms; 79% in the [1000, 2500) bucket; only 0.04% under 500 ms | dominated by whole-second `block_time` (see A3), not by our pipeline |
| `publish_lag_ms` since boot | mean 8.7 ms; 93.6% under 10 ms; 99.7% under 500 ms | registry emit to Redis publish (Part B territory) |

**Bottom line:** in steady state, in-process ingest adds about 0.4 ms per update and roughly 0 ms of queueing. The user-visible budget sits in (a) provider arrival time at `processed`, (b) downstream fan-out, which is Part B, and (c) async enrichment for card completeness. **The current metric cannot resolve (a) at all.**

## 1. Hop table

Ranked by likely user-visible impact. Rows marked "inert today" are real mechanisms that cost nothing measurable now.

| # | hop | mechanism | constant / typical delay | file:line | avoidable? | fix idea |
|---|---|---|---|---|---|---|
| 1 | Provider → socket | Transaction frames arrive at `processed` commitment, after the validator replays the tx. No earlier signal is subscribed: no shreds, no Entry, no SubscribePreprocessed. | Solana slot is ~400 ms. A processed tx lands roughly one slot after the leader's first shred. ShredStream/deshred is 50–200 ms earlier (AZURE-LATENCY-PLAN §9). | commitment default `crates/st-indexer/src/laser.rs:717`; env read `crates/st-indexer/src/bin/st-indexerd.rs:10666`; request builder `laser.rs:878-947` (tx filter + blocks_meta + pyth only). `grep deshred/shred/entry/Preprocessed` finds nothing in crates/. | Partly | SDK 0.4.1 ships `subscribe_preprocessed` (`helius-laserstream-0.4.1/src/client.rs:378`; proto `SubscribePreprocessedTransaction` `laserstream-core-proto-9.3.0/proto/geyser.proto:23-56`): pre-execution txs, no meta and no logs. Use it as an early-signal lane for creates, where name/symbol come from ix data; keep processed for price/fills. Jito ShredStream is the other route. |
| 2 | Latency measurement | `ingest_lag = now - block_time`, where `block_time` comes from BlockMeta in WHOLE SECONDS. For a tx arriving before its slot's BlockMeta, the value is interpolated or extrapolated from the SlotTimeCache. | 1 s quantization. The prod histogram puts 79% in [1s, 2.5s), so sub-second provider or network regressions are invisible. | `st-indexerd.rs:2149-2178`, `:1956-1961`; doc `crates/st-indexer/src/latency.rs:8-14`; `docs/laserstream-max-followon-report.md:15-18` | Yes | Stamp `SubscribeUpdate.created_at` (server-side timestamp, `geyser.proto:199`). It is never read anywhere in crates/. Record `recv_instant - created_at` in the recv task (`laser.rs:2152-2161`), plus `worker_dequeue - recv` per lane. This is the missing provider→socket and queue-dwell measurement. |
| 3 | Card completeness (name/image/supply) | Metadata, identity and supply are enriched asynchronously through bounded `try_send` queues. Pump.fun decodes the name inline; DBC/LaunchLab/Boop/Moonit/Heaven creates go through `enqueue_identity`, which makes an RPC call. | Card may first render without name/image for one RPC round trip plus queue dwell. Supply queue cap is 4096 (`crates/st-indexer/src/registry_supply.rs:128`). | `st-indexerd.rs:2478`, `:2841-2845`, `:3216`, `:3462`, `:3555-3557`, `:7211`; `registry_supply.rs:104-109`; `crates/st-indexer/src/registry_metadata.rs:292` | Partly | This is a correct design (no I/O in the handler). Measure enqueue→apply latency per enricher. For venues whose create carries a Metaplex CreateMetadata ix in the same tx, decode it inline via `token_metadata::tx_token_metadata` (already used at `st-indexerd.rs:2822-2826`). |
| 4 | PumpSwap fills on an unknown pool | Parked in the deferral store and replayed only when the pool is learned. Drain happens on the next BlockMeta tick. | ≥1 slot (~400 ms) after the learn. TTL 120 s by default (`ST_PUMPSWAP_DEFER_TTL_SECS`), then dropped. | `crates/st-indexer/src/registry/pending_fills.rs:1-30`, `:140-150`; drain `st-indexerd.rs:2030-2048` (limit 512 per tick) | Partly | Drain the pool's ready list inline at the learn site within the same tx (same lane), instead of waiting for the next BlockMeta. |
| 5 | Lane skew | Multi-mint (aggregator) and no-mint txs are pinned to lane 0. Lane 0 also owns once-per-slot duties: lag EMA, pending sweep, mint-hint scan. | Lane 0 load ≈ 255/s pinned + 457/4 ≈ 369 tx/s, vs ~114 tx/s on each other lane (**~3.2x**). Harmless at 0.30 core total; it becomes the first lane to queue under a burst. | route `laser.rs:1296-1356`, `:1409-1447`; lanes default 4, clamp [1,8] `laser.rs:1210-1221`; lane-0 duties `st-indexerd.rs:1981-1991`, `:2043-2047` | Yes | Route no-mint txs (native transfers, wallet-lane txs) by fee payer or first account hash. Pick a hash of the first non-quote mint as the multi-mint lane, accepting bounded cross-lane interleave, which already exists for mixed mints. Watch the per-lane depth gauge. |
| 6 | Parser dispatch per tx | **No program-id pre-dispatch.** Every delivered tx runs ALL venue parsers sequentially: pump.fun ix pass, pump trade + PumpSwap log scans, LaunchLab, DBC, Boop, Sugar, Send, Trench, Moonit, Heaven, DAMM v2, DAMM v1, Whirlpool, CPMM, DLMM, plus coverage/printr/token_metadata. **About 13 of them each call `for_each_resolved_instruction`**, which rebuilds the full resolved key Vec and allocates one `Vec<Pubkey>` per instruction. Most also scan `log_messages` independently. | Contributes to the 411 µs mean. Estimate: ~13 key-table rebuilds, ~13×(ix count) Vec allocations, and ~10 log scans per tx. | parsers `st-indexerd.rs:2325`, `:2868`, `:3035`, `:3332`, `:3423`, `:3509`, `:3607`, `:3708`, `:3800`, `:3949`, `:4028`, `:4067`, `:4104`, `:4138`; walker `crates/st-indexer/src/tx.rs:149-211` (keys rebuilt `:153`, per-ix Vec `:121`, `:194`); keys computed once but unused for gating `st-indexerd.rs:2205`, venue attribution loop `:2224-2229` already does the exact membership test | Yes | Compute a 15-bit "venues present" mask from the `keys` Vec already built at `:2205` (the loop at `:2224` does the test). Skip parsers whose program is absent. Walk instructions once, passing a borrowed key table and slice-of-indices instead of rebuilding. Likely cuts handler CPU by more than half. Low user-visible gain today (lanes are idle); it matters for burst headroom and tail latency. |
| 7 | Registry apply: full TokenState clone | `handle_trade` deep-clones the whole card (67 fields, up to 15 heap Strings/Options) on every trade (copy-on-write via `Arc` replace, not `Arc::make_mut`). `commit_card` clones AGAIN on the merge path. `set_card_quote` clones the full card BEFORE checking whether quote changed. It is called unconditionally per trade on the LaunchLab/DBC/DAMM v1/v2/CPMM/Whirlpool/DLMM arms. | ~1–3 allocs×15 per clone. Two clones per non-pump trade in steady state; three when the merge path triggers. | `crates/st-indexer/src/registry/mod.rs:4650-4654`, `:4680-4684` (trade clone), `:5936` (merge clone), `:3201-3207` (set_card_quote clone-then-compare), `:3182-3187` (set_card_quote_mint same); callers `st-indexerd.rs:4656`, `:4836`, `:6099`, `:6478`, `:6743`, `:6916`, `:7045`; TokenState def `registry/mod.rs:1558-1904` | Yes | In `set_card_quote`/`_mint`, compare through the DashMap guard (`by_mint.get(mint).map(\|s\| s.quote == quote)`) and clone only on change. Longer term, split hot numeric fields (price/reserves/counters/windows) from cold strings (name/uri/socials) as `Arc<ColdMeta>` inside TokenState, so each clone is a memcpy plus one refcount. |
| 8 | Registry apply: base58 + String churn | `e.mint.to_string()` (base58, about 44 chars, O(n²) bs58) is repeated 2–3× inside `handle_trade`. The pump trade loop adds more `evt.mint.to_string()`/`evt.user.to_string()` calls. Also a signature bs58 per tx, `windows.entry(mint.to_string())` key allocation per trade, and a trader bs58 in `update_signals`. | ~1–2 µs per encode × ~10–20 per trade. | `registry/mod.rs:4554`, `:4558`, `:4592`, `:3226`, `:4032` (in update_signals); `st-indexerd.rs:2236`, `:4261-4262`, `:4294`, `:4307-4309`, `:4367`, `:4378`, `:4388`, `:4418`, `:4436`, `:4557-4558` | Yes | Encode once per event and pass `&str`. Key DashMaps by `[u8;32]`. Use `get_mut` before `entry` (as `update_signals` already does at `registry/mod.rs:4016-4025`). |
| 9 | Registry locking | `by_mint: DashMap<String, Arc<TokenState>>` is sharded. Three `std::sync::RwLock<BTreeMap>` sorted indexes are write-locked only on phase change or first sight. SOL/USD is a `std RwLock<Option<Decimal>>` read (plus Decimal→f64) several times per tx. `seq_and_fresh` adds a second DashMap read per emit. | Microseconds. No lock is held across I/O. RwLock write only on New→FinalStretch transitions or first adoption. | `registry/mod.rs:2376-2386` (fields), `:4732-4786` (index writes), `:3083-3089` (read_sol_usd), `:2960-2968` (seq_and_fresh); `st-indexerd.rs:2865-2867` (hoisted once per tx) | Minor | Replace `sol_usd` with an `AtomicU64` holding f64 bits (it is read on every dust check, `registry/mod.rs:3166`). |
| 10 | Slot ledger | A **global `std::sync::Mutex<SlotRing>`** is locked by the recv task on EVERY Transaction/BlockMeta frame, by every lane on every trade row (`note_expected_row`), and by the CH writer per batch. | Short hold, but it is the only process-global mutex crossing the socket task and all 4 lanes. Contention scales with lanes. | `crates/st-indexer/src/slot_ledger.rs:1580-1597` (ring + with_ring), `:1630-1640` (socket leg), `:1658-1660` (row leg); called from `crates/st-indexer/src/ingest_observe.rs:57-60` ← `laser.rs:1608` | Yes | Use per-lane or thread-local counters folded by the 5 s flusher, or atomics in a fixed slot ring indexed by `slot & mask`. Kill switch `ST_SLOT_LEDGER=0` (`slot_ledger.rs:526`). |
| 11 | Tee | Prod has `ST_TEE_ENABLE=true` with staging attached. `tap` is an Arc refcount plus a broadcast send (cap 16,384). The worker's `Arc::try_unwrap` falls back to a **full `SubscribeUpdate` deep clone** whenever the tee drain task hasn't yet dropped its ref; with a consumer attached this is a race on every frame. | One deep protobuf clone per frame that loses the race (7.4 MB/s decoded stream, `tee/mod.rs:325-327`). | tap `crates/st-indexer/src/tee/mod.rs:318-332`, cap `:51`; worker unwrap `laser.rs:1816-1817`; tokio slot release `tokio-1.52.3/src/sync/broadcast.rs:377-394`; manifest `k8s/frankfurt/apps/st-indexerd.yaml:185-186` | Yes | Change the handler signature to take `&SubscribeUpdate` / `Arc<SubscribeUpdate>`. It only reads, except `update.update_oneof` is moved at `st-indexerd.rs:2122`; borrow it instead. That removes the clone entirely. |
| 12 | Metering walks | `prost::encoded_len` full-tree walk runs twice per tx: the billed meter in the worker, then per-venue attribution in the handler. | Tens of µs on large txs. | `laser.rs:1804-1809`; `st-indexerd.rs:2221-2235` | Yes | Compute once, pass it through `LaneItem`. |
| 13 | Runtime sharing | Lane workers run SYNC handlers directly on the 6-thread `st-ingest` tokio runtime. That runtime also hosts the recv task, CH writer, Redis bridges and all reconcilers/healers (pod CPU 2.1 cores vs 0.3 in handlers). | Head-of-line risk: a reconciler doing synchronous work on an ingest worker delays a lane's next dequeue. Not observed now (depth ≤ 2). | `st-indexerd.rs:1714-1723`; `crates/st-indexer/src/runtime.rs:30-37`; worker `laser.rs:1712-1833`; manifest limits.cpu 7000m → 6 ingest workers (`st-indexerd.yaml:785-806`) | Partly | Move the 4 lane workers (and recv) to a dedicated runtime or dedicated OS threads, and put reconcilers on a separate "background" runtime. This is the same isolation argument as `runtime.rs` for reads. |
| 14 | Recv → lane queue | Bounded mpsc, cap 4096 per lane (≈2.3 s of peak burst). `try_send`, then await on full, with backpressure to TCP. | ~0 in steady state (saturated_total = 0). | `laser.rs:1049-1060`, `:1568-1578`, `:2448` | n/a | Keep. Alert on `rate(ingest_queue_saturated_total) > 0`. |
| 15 | Recv task decode | tonic HTTP/2 read plus prost decode run inline in the single recv task (`stream.next()`). The SDK stream is an `async_stream`, so the SDK adds **no internal update channel**; ping/pong and the internal slot subscription are filtered in-loop. | 1 core ceiling on decode. Fine at ~730 updates/s and ~4.5 MB/s average (385 GB/day, `laser.rs:760-762`). | `laser.rs:2152-2177`; SDK `helius-laserstream-0.4.1/src/client.rs:88-230` (internal slot sub `:106-113`, filtered `:195-218`) | n/a | Keep. If decode ever pins a core, shard by splitting subscriptions (already the documented next step). |
| 16 | Transport config | HTTP/2 stream window 4 MB, connection window 8 MB, adaptive window on, TCP_NODELAY on, 64 KB buffer, 30 s h2 keepalive, 10 s connect timeout. **No compression:** `ChannelOptions::default()` leaves `accept_compression=None` (the doc comment claims gzip/zstd default, but the code only applies `Some`). | Nothing to gain for latency on the intra-Frankfurt link. zstd would add decode CPU on the single recv task. It may cut billed MB if Helius bills compressed bytes (cost question, not latency). | SDK `client.rs:300-311`, `:336-354`; `config.rs:57-61` vs `:96-106`; our config `laser.rs:338`, `:421-423` (no `with_channel_options`) | n/a | Leave as is for latency. Test `with_zstd_compression()` only as a cost experiment and watch recv-task CPU. |
| 17 | Region | Default region `fra`, same metro as the germanywestcentral cluster. Unset in the prod manifest, so prod uses `fra`. Boot probe is DNS+TCP+TLS with a 5 s timeout, advisory only. | Network RTT a few ms (was ~1.2 s extra when on `ewr`, per `docs/laserstream-max-live-audit.md:50-57`). | `laser.rs:40`, `:52-54`, `:195-206`, `:253`, `:321-326`; probe call `st-indexerd.rs:7756` | Done | none |
| 18 | Reconnect | SDK: fixed 5 s sleep between attempts, cap 240 attempts (20 min), replay from `tracked_slot-31` at processed. Supervisor on terminal error: backoff 1 s→2 s→…→30 s, reset after a 120 s healthy run. Failover after 3 fast failures (<60 s); primary retry after 15 min. | Each drop costs ≥5 s of dead air (SDK) and a replayed 31-slot band. Terminal errors cost +1–30 s. | SDK `client.rs:22-23`, `:133-143`, `:273-275`; `laser.rs:2186-2193`, `:2208-2214`, `:2372-2379`, `:434`, `:443`, `:451` | Partly | The SDK 5 s fixed interval is not configurable in 0.4.1. A fallback provider only arms if `LASERSTREAM_FALLBACK_*` is set; the manifest has none, so failover is unarmed in prod. Resubscribes are 0 now, so this matters only for incidents. |
| 19 | Shutdown drain | Up to 3 s drain on SIGTERM, then discard; gap_heal replays. | Deploy-only. | `laser.rs:1089-1109`, `:1892-1962` | n/a | Covered by the indexer-deploy-downtime research. |
| 20 | Blocks-meta / Pyth | BlockMeta is broadcast to all 4 lanes (4 handler invocations per slot). Pyth SOL/USD comes from the stream account filter, lane-sticky. | Negligible (2.5/s × 4). | `laser.rs:1418-1422`; `st-indexerd.rs:1954-2050`, `:2061-2119` | n/a | none |

### I/O inside the handler

**None is awaited.** The handler type is a synchronous `FnMut(SubscribeUpdate) -> ControlFlow` (`laser.rs:1685`, `st-indexerd.rs:1846`), so an `.await` cannot compile inside it. Every side effect is a non-blocking enqueue:

| side effect | how it is enqueued | where |
|---|---|---|
| ClickHouse | `ch_tx.try_send(WriterEvent::…)` | e.g. `st-indexerd.rs:2481`, `:2523`, `:2679`, `:4544+`, `:7546` |
| metadata / supply / curve-params enrichers | `try_send` | `registry_supply.rs:104-109`; `dbc_curve_params.rs:327` |
| chainmeta / pool-book feeds | `offer`, bounded, drop-on-full | `st-indexerd.rs:2002`, `:2545`, `:2793`, `:3071`, `:4010` |
| registry fan-out | tokio broadcast `send`, cap 16,384 | `registry/mod.rs:4826`; `fanout/broadcast.rs:35` |
| signals | tokio broadcast `send` | `registry/mod.rs:4040` |
| backfill kicks | fire-once, non-blocking | `registry/mod.rs:4811-4816` |

Grep of the handler range 1844–7667 for `.await`, `tokio::spawn`, `spawn_blocking`, `block_in_place`, `reqwest`, `redis::`, `sqlx`, `std::fs` returns zero hits.

## 2. Prose findings, ranked by user-visible impact

1. **The provider signal is the floor, and we use the latest cheap one.** Frames are processed-commitment txs (`laser.rs:717`). The same SDK already exposes `subscribe_preprocessed` (`client.rs:378`), and ShredStream is documented but unbuilt (`docs/AZURE-LATENCY-PLAN.md` Phase 2 item 9). For "new token appears" latency, a pre-execution create lane is the only lever that moves the number by hundreds of ms. Everything in-process together is under 1 ms mean.

2. **We cannot see sub-second ingest latency.** `ingest_lag_ms` is anchored to whole-second `block_time` (79% of samples in the 1–2.5 s bucket). `SubscribeUpdate.created_at` exists in the proto (`geyser.proto:199`) and is never read. Instrument recv-time minus created_at, and dequeue minus recv per lane, before any other latency work. Otherwise improvements are unmeasurable.

3. **Card completeness lags card existence for non-pump venues.** Identity and supply resolution are async RPC enrichers. This is correct for the hot path, but the user sees a nameless or imageless card or wrong MC denominator for an RPC round trip. Worth timing enqueue→apply.

4. **Unrouted PumpSwap fills wait for the next BlockMeta** (≥1 slot) after the pool is learned, or drop after 120 s. The graduation moment is exactly when users watch.

5. **Handler CPU is wasteful but not currently a bottleneck.** Measured at 0.30 core, 411 µs mean, queue depth ≤ 2. The waste (no program pre-dispatch, ~13 key-table rebuilds, 2–3 full TokenState clones per trade, `set_card_quote` clone-before-compare, repeated base58) shows up as tail latency during bursts. On 2026-08-27 a serial handler at 0.85 utilization produced 42.9 s p50 lag (`laser.rs:1009-1022`). Fixing items 6–8 buys headroom rather than p50.

6. **Lane 0 carries ~3.2x the tx load** of the other lanes (36% of txs are multi/no-mint, plus lane-0 duties). It is the first to queue under a burst. Per-lane depth is exported; watch lane 0.

7. **Hidden shared-state costs:** the global slot-ledger `std::Mutex` is taken by the socket task and all lanes per frame or row. The tee forces a probable deep clone of every frame in the worker, because the handler takes the update by value. Both are cheap fixes.

8. **Runtime sharing:** reconcilers and healers (about 1.8 of the 2.1 pod cores) share the 6 `st-ingest` workers with the 4 sync lane workers and the recv task. Isolating ingest onto its own runtime applies the same proven remedy as the read runtime.

9. **Transport and region are already right:** `fra`, no compression, 4/8 MB adaptive windows, nodelay. No SDK-internal buffering channel. The reconnect path costs ≥5 s per drop (fixed SDK interval) and failover is unarmed in prod, but that is incident latency, not steady state.


---
<!-- Appendix: notes-B-fold-publish.md -->

## Appendix: Notes B: latency from in-RAM fold (TokenRegistry) to Redis publish

Checkout: `lat-main` @ `3af266207` (Merge PR #2260 from dev; prod origin/main). All `path:line` below are verified in THIS checkout. Paths relative to `crates/`.
Live calibration (prod Prometheus `franktrench-production`, queried 2026-09-15, 1 h rate unless noted) is marked **[prom]**; everything else is code reading.

## 0. Topology of the publish side (what runs where)

| Publisher | Source | Redis channel | Task / runtime |
|---|---|---|---|
| Pulse bridge | `broadcast<PulseEvent>` cap 16,384 (`st-indexer/src/fanout/broadcast.rs:35`) | `pulse:events` (JSON, `<mint>\|{json}`) | `tokio::spawn` on the **ingest** runtime (`bin/st-indexerd.rs:8797`, `fanout/redis_bridge.rs:210`) |
| Board publisher | samples registry pages directly (NOT the broadcast) | `board:pulse` (JSON ticks/snapshots) | own 1-worker runtime `st-board` (`runtime.rs:153`, `bin/st-indexerd.rs:8703-8720`) |
| Room actors (1 task per room) + room bridge | handler `RoomInput` → per-room mpsc 1,024 → egress mpsc 8,192 | `room:events` (msgpack, `<mint>\|<body>`) | ingest runtime (`terminal/rooms.rs:1293`, `bin/st-indexerd.rs:8867`) |
| Signals bridge | `broadcast<SignalsEvent>` cap 4,096 (`registry/mod.rs:2843`) | `signals:trades` (JSON) | ingest runtime (`fanout/signals_bridge.rs:88`, `bin/st-indexerd.rs:8897`) |
| registry snapshot | dirty cards | HASH `registry:snapshot` | 1 s ticker (`persistence/snapshot.rs:84`, `:1244-1245`) |
| st-api price publisher | subscribes `pulse:events` | `price:updates` | st-api (`st-api/src/price_publisher.rs:68-145`) |

Ingest runtime = cpus - read (`runtime.rs:178-183`): 7 CPU prod ⇒ 6 ingest workers + 1 read. So the pulse bridge JSON encoding, all room actor ticks, the room bridge and the signals bridge **share the 6 workers with LaserStream decode/fold**.

## 1. The fold → broadcast hop (registry)

* `handle_trade` (`registry/mod.rs:4553`) folds and immediately `fanout.send(PulseEvent::Trade{state: Arc<TokenState>, ..})` per trade (e.g. `:4664`, `:4826`). No conflation, no timer. `created_at_us` is stamped **at send** (`registry/mod.rs:4668`), so `st_indexer_publish_lag_ms` measures send→Redis-ack only, not chain→fold.
* `seq_and_fresh` (`:2961-2968`) takes seq then re-reads the card: one extra DashMap get per event (µs).
* Signals fold runs AFTER the pulse send (`:4671-4675`), gated on `receiver_count()==0` (`:3999`) → `signals_tx.send` (`:4040`). Per-trade tracker fold + `SolPubkey::to_string` (base58) of the trader.
* **Dust trades** (`trade_is_dust`, `registry/mod.rs:659-668`; < $0.10 or < 0.0006 SOL) reprice the card via `note_dust_trade` → `commit_card` (`:4467-4548`) but emit **no** pulse event and no signals event. Board picks the reprice up on its next sample; `pulse:events` / room frames / `price:updates` never see it.
* Terminal trade feed: for mints in the terminal interest set (`terminal/interest.rs:19` TTL 600 s) the handler builds a `TerminalTradeDetail` and (a) routes a `RoomInput::Trade` to the room (`bin/st-indexerd.rs:663-671`, `:4527-4535`), and (b) `emit_terminal_trade` → `pulse:events` `terminal_trade` (`registry/mod.rs:2983-2990`), per trade, unconflated. Visible-but-not-viewed mints only get (a) if a pre-warmed room exists.

## 2. `pulse:events` bridge (`st-indexer/src/fanout/redis_bridge.rs`)

**Batching.** `collect_batch` (`:276-310`): one awaited `recv()`, then `try_recv()` until `Empty` or `MAX_BATCH = 128` (`:68`). **No linger, no flush timer, no sleep**: flushes the instant the channel would block. Steady state = batch of 1. Only timer is `RESYNC_MIN_INTERVAL = 2 s` (`:224`), used as an idle wake **only while a resync frame is owed** (`:345-354`).

**Per-event CPU before the round trip** (`:468-498`, serial, in the bridge task):
1. `passes_fe_quality_floor` (`fanout/broadcast.rs:476-484`) → `launchpad_quality_ok` (`registry/mod.rs:467-490`) → `card_is_wash_or_copycat` → `WashConfig::from_env()` (`registry/mod.rs:625-638`): **9 `std::env::var` reads**, plus `ST_LAUNCHPAD_MAX_MC_LIQ_RATIO` (`:447-453`) and `ST_METADATA_GATE_TIMEOUT_SECS` (`:500-506`) = **~11 env lookups per state-bearing frame** (each: global env lock + linear `environ` scan + String alloc + parse). Pure waste on a per-event path; config never changes at runtime.
2. `TradeKeyframer::maybe_downsample` (`:106-152`): HashMap lookup per trade; delta built by copying ~15 fields.
3. `wire_frame` (`:230-260`): `serde_json::to_string` of the event. Keyframe `Trade` = full `TokenState` (~3.4 kB per the module comment `:83`); delta `PriceUpdate` is small. Structural frames + `terminal_trade` get a `format!` string splice for `published_at_ms` (`:243-250`), then a second String copy for the envelope (`:251-256`). ~2-3 allocations per frame.
4. `chrono::Utc::now()` twice per batch (`:462`, `:467`).

**Round trip.** `LivePublishFence::publish_all` (`fanout/live_fence.rs:133-146`) → one `EVALSHA` of `LIVE_PUBLISH_FENCE_LUA` (`:68-78`: `GET lock`, compare, loop `PUBLISH`) carrying **the whole batch** (`:179-195`). One RTT per batch, one `GET` per batch, not per event. Script SHA computed once (`:82-85`); NOSCRIPT retry handled by redis-rs. Unfenced path = plain pipeline (`:197-211`). The batch is serialized as ONE Lua call, so Redis executes N PUBLISHes inside one script: the Redis main thread is blocked for the whole batch (128 × fan-out to subscribers) — fine at these sizes.

**Publish timeout: NONE.** `redis::aio::ConnectionManager::new(client)` (`redis_bridge.rs:204`, also `room_bridge.rs:101`, `signals_bridge.rs:83`) uses redis-rs 0.27.6 defaults `DEFAULT_RESPONSE_TIMEOUT: None` (`~/.cargo/registry/.../redis-0.27.6/src/aio/connection_manager.rs:73-74`). A black-holed Redis (partition, node live-migration) parks the bridge on `invoke_async(...).await` until the kernel TCP retransmit gives up (Linux default ~15 min). Meanwhile the 16,384-slot broadcast overflows → `Lagged` → `resync`. The board publisher is the only publisher with a bound (5 s, §4).

**Failure semantics that affect freshness:** publish error ⇒ batch dropped with WARN, no resync owed (`:555-562`); `LockVacant` ⇒ dropped (`:531`); lag ⇒ `resync` frame throttled to 1 per 2 s (`:414-448`).

**[prom] `st_indexer_publish_lag_ms` (prod pod lifetime, 28.26 M samples):** mean 8.7 ms; ≤10 ms 93.6 %; ≤25 ms 96.9 %; ≤100 ms 98.0 %; ≤250 ms 98.7 %; ≤500 ms 99.64 %; ≤1 s 99.985 %; max bucket ≤2.5 s. **[prom]** `rt_publish_roundtrip_seconds` p99: `pulse:events` 9.5 ms, `room:events` 21 ms. So the Redis RTT is ~≤10 ms p99 and the 1.3-2 % tail above 100 ms is scheduling/encoding on the shared ingest runtime (bursty slots), not Redis.

### TradeKeyframer (what the browser gets)
* Rule (`redis_bridge.rs:120-126`): a trade is a **full `Trade` keyframe** if it is the mint's first trade since boot (or since its entry was pruned: TTL 60 s `:78`, sweep every 30 s `:80`), OR the phase changed, OR ≥ `KEYFRAME_INTERVAL_US = 10 s` (`:73`) since the last keyframe of that mint. Otherwise it becomes a `PriceUpdate` delta (`:133-151`) with price_sol/usd, mcap, liquidity, bonding %, buy/sell/tx counts, 5m/1h/24h volume, total volume.
* **No trade is dropped and nothing is time-throttled**: every non-dust, quality-passing trade produces exactly one frame on `pulse:events` (full or delta). A HOT token's price cadence on `pulse:events` = its trade rate (plus bridge batching ≤ one RTT). The keyframe interval only bounds staleness of the *non-delta* fields (holders, cohort %, dev %, socials, etc.) to ≤10 s from the pulse stream.
* The quality floor is checked on the ORIGINAL event before the keyframer (`:474`), so a suppressed card never advances keyframe state.
* Clock is `created_at_us` (process micros), not block time.

### Quality floor (suppressed entirely from `pulse:events`)
`passes_fe_quality_floor` applies only to state-bearing variants `New/Trade/FinalStretchEntry/Migrated/MetadataUpdate` (`fanout/broadcast.rs:452-461`); `PriceUpdate`, `Evict`, `TerminalTrade`, `DiscoverTop` always pass.
* `card_is_wash_or_copycat` (`registry/mod.rs:686-`) — **all venues including pump.fun**: tiny-amount wash churn (tx ≥ 500 & buy/sell symmetry ≥ 0.80 & mean trade ≤ 0.01 SOL), tx-per-holder ≥ 300 with tx ≥ 1000, and "print" copycats (liq ≤ $25k, mc/liq ≥ 50,000, age ≤ 48 h) (`:625-638` defaults).
* Non-pump only: mc/liq > 1000 (`registry/mod.rs:446`, `:486-489`).
* Non-pump/non-PumpSwap only: name or symbol empty and age ≤ 60 s (`:500`, `:521-530`). **This is a deliberate up-to-60 s delay** for a nameless launchpad card (normally 1-3 s until DAS metadata resolves).
* Dust trades never reach the bridge at all (§1).

## 3. `room:events` (token page tape / header stats / closed bars)

Per room actor (`terminal/rooms.rs:1279-1350`):
* Mailbox `mpsc(ROOM_INPUT_CAP = 1024)` (`:1173`, `:1285`), `try_send` drop-newest (`:1367`, `:1393`).
* `tokio::time::interval(DEFAULT_COALESCE_MS = 250 ms)` (`:1177`, `:1295-1297`), **`MissedTickBehavior::Delay`**. Each input is folded immediately (`apply_trade` `:1002-1056`), frames are emitted **only on the tick** by `drain_frames` (`:1086-1166`). So every frame waits **0-250 ms (mean ~125 ms)** after the trade was folded. Constructed via `RoomManager::new()` (`bin/st-indexerd.rs:7820`) — cadence is hard-coded, no env override (`with_cadence` exists but is unused outside tests).
* Frames per tick: closed `Bar` frames (1 s and 60 s) (`:1003-1016`), `Trades` frames of ≤ `DEFAULT_TRADES_PER_FRAME = 25` rows (`:1179`), up to `MAX_TRADES_FRAMES_PER_DRAIN = 8` frames (`:1186`) ⇒ ≤200 rows per 250 ms = 800 trades/s without loss; beyond that the OLDEST are dropped and `dropped_n` forces a client rehydrate (`:1106-1135`). `Stats` (price, mcap, last_ts, 5m vitals) when dirty (`:1139-1148`), `Cohorts` when changed (`:1150-1166`).
* **Bars: only CLOSED bars are streamed.** `OpenBar::fold` returns the previous bar only when a trade lands in a strictly newer bucket (`:290-324`). There is no non-test producer of `closed: false` (grep). Consequence: a 1 s bar closes on the NEXT trade in a later second (could be minutes for a slow token), then waits ≤250 ms for the tick. The live candle must be synthesised client-side from `Trades`/`Stats` frames. Bars bucket on block time (`ts`), not arrival time.
* Each tick with a dirty ledger also recomputes `top_traders(200)` (sort of the whole wallet ledger) and `recent_tape(200)` and writes them into global DashMaps (`:1326-1335`, `terminal/room_ledger.rs:26-28`) — per room, every 250 ms while trading, on the ingest runtime. Cost scales with wallets per token (a viral token can have 10k+ wallets ⇒ O(W log W) sort 4×/s). Not on the publish path's serial chain, but it steals ingest CPU.
* Egress: every room `try_send`s into ONE `mpsc(ROOM_EGRESS_CAP = 8192)` (`:1189`, `:1235`, `:1317`), drop-newest with counter.

Room bridge (`fanout/room_bridge.rs`): `recv()` + `try_recv()` drain to `MAX_BATCH = 256` (`:48`, `:127-137`), no linger; per-frame `rmp_serde::to_vec_named` + `pub_ms` stamp + envelope copy (`:80-92`); one fenced `EVALSHA` per batch (`:191-193`); no response timeout (`:101`). **[prom]** RTT p99 21 ms.

Room lifecycle latency: pre-warm loop ticks every 1 s (`terminal/prewarm.rs:35`, `:78-79`, Delay) activating ≤ `DEFAULT_PREWARM_BUDGET = 32` rooms/tick (`:25`) from the top 120 per board (`:33`), cap 2000 rooms (`:23`). A card that just entered the board can therefore have no room for 1-several seconds; its trades are dropped by `route()` (`rooms.rs:1364-1370`) until then. Opening the token page marks interest → `route_or_activate` spawns the room on the next trade (`bin/st-indexerd.rs:669`, `:4533`), so the first trade after open creates the room and the first frame goes out ≤250 ms later.

Parallel terminal path: `terminal_trade` on `pulse:events` for viewed mints arrives **~0-250 ms earlier** than the same row on `room:events`.

`candle_coalesce.rs`, `candles.rs`, `trades.rs`, `marks.rs` are **HTTP read paths** (ClickHouse), not publish-path coalescers: `candle_coalesce` = singleflight of identical in-flight CH queries (`terminal/candle_coalesce.rs:1-100`); `CANDLE_RAW_CONCURRENCY = 2`, `CANDLE_RAW_WAIT_MS = 2500` then shed (`terminal/candles.rs:817`, `:828`); candle query `max_execution_time` default 5 s (`:753`); marks scan wait 2.5 s (`terminal/marks.rs:135`) and TTLs live 10 s / unsettled 5 s / past 60 s (`:118-123`). The closed-candle ring only memoises buckets settled > 90 s (`terminal/candle_ring.rs` module doc F1). So an HTTP chart load's live edge is bounded by ClickHouse writer freshness (batch 5,000 rows or 1,000 ms, per old map §Q2 hop 8; not re-verified here), not by these modules.

## 4. `board:pulse` (Pulse board) — `st-indexer/src/board_publisher.rs`

* `DEFAULT_WINDOW = 100 ms` (`:76`), `interval` with **`MissedTickBehavior::Delay`** (`:1756-1757`). Env override `ST_BOARD_WINDOW_MS` (`:1897`); prod manifest sets only `ST_BOARD_PAGES=1` (`k8s/frankfurt/apps/st-indexerd.yaml:126`), so defaults apply.
* The loop is **strictly serial**: tick → `term()` → `BoardState::compute_with_prev` (synchronous sample of 3 pages, `:1794`, `:317-347`) → `run_window` (`:1805`) which diffs (`:1083`, `diff` `:476-537`, LCS moves `:549-`), serializes, and **awaits the publish ack** before the next tick. It is ack-gated: the next window cannot start until this window's publish (and, in a snapshot window, the SECOND publish for the snapshot `:1177-1203`) returns or times out.
* Keepalive empty tick after `DEFAULT_KEEPALIVE = 1 s` of silence (`:214`, `:1125-1157`). Periodic snapshot `DEFAULT_SNAPSHOT_EVERY = 10 s` (`:216`, `:1164-1175`), rendered from the published state (no extra sample).
* Publish bound `DEFAULT_PUBLISH_TIMEOUT = 5 s` (`:221`, `:1231`); timeout ⇒ ambiguous ⇒ tick burnt + snapshot forced (`:1286-1293`). Plain failure ⇒ published state untouched, the next window's diff folds it in (`:1120-1123`).
* Fence: per-frame `PUBLISH_FENCE_LUA` (`:1575-1578`: `GET lock == id` then `PUBLISH`), one EVALSHA per frame (`:1597-1624`).
* Diff cost: `Card::reuse_or_new` reuses the previous projection when `Arc::ptr_eq` (`:260-265`), so only cards rewritten by the registry are re-serialised (`serde_json::to_value` + `project_card` retain over 64 fields `:199-212`) and `diff_cells`'d. ≤180 cards; LCS is 60×60 u16 per table.
* Sample cost drivers (code reading, not profiled): `page_new_fresh_in_sources` walks `new_by_recency` newest-first up to `FILTER_SCAN_CAP = 30,000` (`registry/mod.rs:10252`, `:10348-10375`) doing a DashMap get + `launchpad_quality_ok` (**`WashConfig::from_env()` = 9 env reads per scanned card**) + metadata gate until 60 pass; `page_about_to_migrate_in_sources` (`:10534-`); `page_migrated_served` passes `require_anchored=true` ⇒ scan cap = **entire 24 h `migrated_by_recency` range** (`:11247-11285`, `:10285-10287`).
* **[prom] stage p50 / p99:** sample 35 ms / 94 ms; diff 0.44 / 4.2 ms; serialize 0.25 / 1.6 ms; publish 0.34 / 42 ms; commit 0.27 / 3.3 ms; lock_wait 0.25 / 0.5 ms; **whole window 37 ms / 139 ms**. The sample is ~95 % of the window. (The code comment "p50 79 ms / p95 209 ms" at `bin/st-indexerd.rs:8672-8674` / `board_publisher.rs:1680` is older than the current numbers.)
* Effective cadence = max(100 ms, window). At p99 (139 ms) the next tick fires immediately (Delay) ⇒ ~140 ms period.

**Board row staleness (registry change → frame acked on Redis):**
* change lands just after a sample started: waits for that window + next tick ⇒ ≈ 100 ms + sample(35 ms) + publish(0.3 ms) ≈ **~135 ms typical worst, ~70 ms mean**;
* p99 windows: ≈ 140 ms period + 94 ms sample ≈ **~235 ms**;
* snapshot window (every 10 s): +1 extra RTT;
* Redis stall: up to **5 s** (timeout) per window, then folds; repeated ambiguous timeouts keep the loop at 5 s per window.
* Data in the card itself is as fresh as the registry fold, EXCEPT: non-pump nameless cards are withheld up to 60 s by the metadata gate (the page functions apply the same gate, `registry/mod.rs:10377`), and dust reprices are only visible here (not on `pulse:events`).

## 5. `signals:trades` (bots)

`batched_bridge_loop` (`fanout/redis_bridge.rs:625-721`): awaited `recv()` + `drain_queued` `try_recv()` up to `PUBLISH_BATCH_MAX = 128` (`:583`, `:594-620`), `serde_json::to_string` per event (`:641`, `:604`), one fenced EVALSHA per batch (`:674`). **No linger, no timer, no response timeout** (`signals_bridge.rs:83`). Broadcast cap 4,096 (`registry/mod.rs:2843`), overflow = `Lagged` drop with WARN only (no resync) (`:645-648`, `:609-612`). Added delay ≈ one Redis RTT (+ queueing behind the previous batch's RTT). No channel-specific metric for publish RTT (only pulse/room are observed).

## 6. `registry:snapshot` (1 s) and `price:updates` (st-api)

* `persistence/snapshot.rs`: `DEFAULT_INTERVAL = 1 s` (`:84`), `MissedTickBehavior::Skip` (`:1244-1245`), dirty-only HSET via fenced Lua in chunks of `DEFAULT_SNAPSHOT_CHUNK_FIELDS = 2000` with `DEFAULT_SNAPSHOT_CHUNK_PACING_MS = 10` sleep between chunks (`:124`, `:131`, `:1574`); full rewrite every 3600 ticks (`:114`). Field values gzipped JSON. Staleness of a card in the hash: ≤1 s + (dirty_cards/2000)×10 ms + encode; with Skip, a slow flush drops ticks ⇒ staleness can reach 2+ s.
* Hot-ish readers: st-api `wallet_scan` portfolio pricing via `HMGET` (`st-api/src/wallet_scan.rs:39`, `:594`, `:645`), order executor / alerts / wallet tracker price resolver chain `registry:snapshot → DexScreener → Jupiter` (`st-api/src/order_executor.rs:16`, `:177`). Order executor fallback poll `PRICE_POLL_INTERVAL = 10 s` (`st-api/src/order_executor.rs:70`, `:383`).
* `price_publisher` (`st-api/src/price_publisher.rs`): subscribes to ALL of `pulse:events`, `serde_json::from_str` of every frame including ~3.4 kB keyframes (`:161`), per-mint dedupe on identical price (`:119`), then **one awaited `PUBLISH` per price change, unpipelined** (`:132-133`). No throttle/timer. Throughput capped at ~1/RTT; a backlog grows in redis-rs' unbounded pubsub buffer (the st-api OOM class). Followers drain but don't publish (`:106-108`).
* **Correctness bug with latency impact:** `parse_price` accepts only `kind == "price_update" | "terminal_trade"` (`:163`). Keyframe frames are `kind:"trade"` (price nested in `state.price_usd`) and are ignored. Every trade of a mint whose trades are ≥10 s apart (or the first trade after boot/prune, or a phase change) is a keyframe ⇒ **for slow/illiquid tokens, `price:updates` never fires from the pulse stream** (unless someone is viewing the token, which adds `terminal_trade`). Limit/SL/TP triggers for those tokens fall back to the 10 s poll of `registry:snapshot` ⇒ trigger latency up to ~11 s.

## 7. Postgres / other I/O on the publish path

None found. Epoch and seq are in-process: `seq` is an `AtomicU64` (`registry/mod.rs:2941-2943`), pulse `epoch` = boot millis (`:2847`), board epoch = `leader::current_valid_epoch()` read from an atomic (`board_publisher.rs:1665-1676`; the Redis `INCR` happens at lock acquisition, not per publish). Only I/O on the paths = the Redis EVALSHA per batch/frame. Per-event `std::env::var` reads (§2, §4) are the only syscall-free-but-lock-taking "I/O-like" cost.

## 8. Table: hop | mechanism | constant / typical delay | file:line | avoidable? | fix idea

| # | hop | mechanism | constant / typical delay | file:line | avoidable? | fix idea |
|---|---|---|---|---|---|---|
| 1 | fold → broadcast | per-trade `fanout.send`, no conflation | µs | `st-indexer/src/registry/mod.rs:4664`, `:4826`, `:2961` | n/a | — |
| 2 | broadcast → pulse bridge | `recv` + `try_recv` drain ≤128, no linger | 0 ms added; queued behind the in-flight batch RTT (p99 9.5 ms) | `fanout/redis_bridge.rs:68`, `:276-310` | mostly no | — |
| 3 | pulse bridge quality floor | ~11 `std::env::var` per state frame | est. tens of µs/frame, adds up in 128-frame bursts on the ingest runtime | `fanout/broadcast.rs:476`; `registry/mod.rs:625-638`, `:447`, `:500`, `:686` | **yes** | cache `WashConfig` + ratios in a `OnceLock`/`ArcSwap` (reload on SIGHUP) |
| 4 | pulse bridge encode | `serde_json::to_string` per frame; keyframe = full TokenState ~3.4 kB; string splice + envelope copy | µs-100s µs per keyframe | `fanout/redis_bridge.rs:230-260`, `:480-482` | partly | write `mint\|` prefix + JSON into one pre-sized `Vec<u8>` via `to_writer`; serialize the narrowed board projection for keyframes |
| 5 | pulse bridge publish | 1 fenced EVALSHA per batch | p99 9.5 ms **[prom]** | `fanout/live_fence.rs:68-78`, `:192` | no | — |
| 6 | pulse end-to-end | send→ack | mean 8.7 ms, 98.0 % ≤100 ms, 99.64 % ≤500 ms, max ≤2.5 s **[prom]** | `latency.rs:461-472` | tail yes | move bridges (and room actors) off the ingest runtime onto a dedicated publish runtime so decode bursts cannot starve them |
| 7 | all 3 bridges | no Redis response timeout | unbounded (TCP retransmit ~15 min) on black-holed Redis | `redis_bridge.rs:204`, `room_bridge.rs:101`, `signals_bridge.rs:83`; redis-0.27.6 `aio/connection_manager.rs:73` | **yes** | `ConnectionManagerConfig::set_response_timeout(2s)` or wrap `publish_all` in `tokio::time::timeout` |
| 8 | keyframer | full Trade only every 10 s/mint; others → PriceUpdate | non-delta fields ≤10 s stale on pulse stream; price itself per-trade | `redis_bridge.rs:73`, `:120-151` | by design | — |
| 9 | metadata gate | non-pump nameless card withheld | ≤60 s (normally 1-3 s) | `registry/mod.rs:500`, `:521-530` | by design | — |
| 10 | dust reprice | commit without fanout | pulse/room never; board ≤~135 ms | `registry/mod.rs:4553-4595`, `:4467-4548` | yes | emit a `PriceUpdate` on dust reprice when price moved |
| 11 | room coalesce | per-room 250 ms interval, Delay | 0-250 ms (mean ~125 ms) per trade/stats frame | `terminal/rooms.rs:1177`, `:1295-1297` | **yes (tunable)** | 100 ms (matches board), or drain immediately when the pending set was empty and coalesce only under load; add env override (`with_cadence` already exists `:1234`) |
| 12 | room bars | closed bars only; close emitted on NEXT trade in a newer bucket | slow token: seconds-minutes; hot token: ≤1 s + ≤250 ms | `terminal/rooms.rs:290-324`, `:1002-1016` | yes | emit `Bar{closed:false}` for the open 1 s bar on each tick when dirty; close bars on a wall-clock boundary timer |
| 13 | room tick side work | `top_traders(200)` sort + `recent_tape(200)` per dirty tick per room | O(W log W) 4×/s per hot room, ingest runtime | `terminal/rooms.rs:1326-1335` | yes | compute on read (HTTP handler) or at most 1×/s; bounded heap instead of full sort |
| 14 | room egress → bridge | mpsc 8192 → drain ≤256, 1 EVALSHA/batch | p99 21 ms **[prom]** | `terminal/rooms.rs:1189`, `fanout/room_bridge.rs:48`, `:127-137`, `:191` | no | — |
| 15 | room prewarm | 1 s tick, ≤32 activations/tick | new board card: 1-several s without a room (trades dropped) | `terminal/prewarm.rs:25`, `:35`, `:78` | yes | activate on board entry event instead of polling; raise budget |
| 16 | board sample | sync 3-page scan, WashConfig env reads per scanned card, full 24 h migrated scan | p50 35 ms / p99 94 ms **[prom]** | `board_publisher.rs:1794`; `registry/mod.rs:10348-10375`, `:10534-`, `:11247-11285`, `:10252` | **yes** | hoist `WashConfig::from_env` out of the per-card filter (page_about_to_migrate already does); maintain per-table sorted top-60 incrementally instead of scanning |
| 17 | board window cadence | 100 ms interval, Delay, ack-gated serial loop | period max(100 ms, window); window p99 139 ms **[prom]** | `board_publisher.rs:76`, `:1756-1757`, `:1805` | partly | faster sample (above) keeps it at 100 ms; could go 50 ms once sample < 10 ms |
| 18 | board publish | 1 EVALSHA per frame; snapshot windows publish twice | p50 0.34 / p99 42 ms **[prom]**; +1 RTT every 10 s | `board_publisher.rs:1575-1624`, `:1177-1203`, `:216` | minor | pipeline tick+snapshot into one script call |
| 19 | board publish timeout | 5 s bound | worst 5 s per window during Redis stall | `board_publisher.rs:221`, `:1231` | tunable | 1-2 s (consumers already consider 1 s silence stale per keepalive) |
| 20 | board end-to-end row staleness | above combined | typ ≤~135 ms, mean ~70 ms, p99 ~235 ms, stall 5 s | — | — | — |
| 21 | signals bridge | drain ≤128, no linger, 1 EVALSHA/batch, no timeout | ≈1 RTT; lag = silent drop | `fanout/redis_bridge.rs:583`, `:625-721`; `registry/mod.rs:2843` | timeout yes | add response timeout + RTT metric for `signals:trades` |
| 22 | registry:snapshot | 1 s ticker Skip, 2000-field chunks + 10 ms pacing | ≤1 s typical, 2+ s on slow flush | `persistence/snapshot.rs:84`, `:124`, `:131`, `:1244-1245`, `:1574` | by design | readers needing real-time price should use pulse/ price:updates |
| 23 | st-api price_publisher | JSON-parse every pulse frame; 1 unpipelined PUBLISH per price change | ≥1 RTT per change, serialized; backlog unbounded | `st-api/src/price_publisher.rs:95-143`, `:161` | **yes** | batch drain + pipeline; cheap prefix sniff for `"kind":"trade"` before full parse |
| 24 | st-api price_publisher kinds | ignores `kind:"trade"` keyframes | slow tokens: no price:updates at all ⇒ order triggers fall to 10 s poll (`order_executor.rs:70`) | `st-api/src/price_publisher.rs:163` | **yes (bug)** | also accept `trade` and read `state.price_usd` |

## 9. Ranked by user-visible impact

### A. Token page (price / trades freshness) — biggest avoidable delay
1. **Room coalesce 250 ms** (#11): every tape row, header price/mcap/5m stat on `room:events` is delayed 0-250 ms after the fold, on top of ~10 ms Redis. This is the single largest fixed delay on the token page and it is a hard-coded constant (`rooms.rs:1177`). Viewed tokens also get `terminal_trade` on `pulse:events` unconflated (so a client that renders `terminal_trade` sees the row ~125 ms earlier on average). Recommend 100 ms or immediate-when-idle.
2. **Ingest-runtime sharing** (#6, #13): bridges, room actors and per-room top-trader sorts share 6 workers with decode/fold. The measured pulse publish-lag tail (2 % > 100 ms, 0.36 % > 500 ms, up to 2.5 s) is not Redis (RTT p99 9.5 ms); it is task scheduling during bursts.
3. **No Redis response timeout** (#7): rare but unbounded; during a partition the token page and pulse stream freeze until TCP gives up, then rehydrate storm.
4. Room prewarm lag (#15) for tokens just entering the board.
5. Limit/stop orders on slow tokens (#24): not a display issue but a trigger-latency bug of up to ~10-11 s.

### B. Board (Pulse) freshness
1. **Board sample cost** (#16/#17): p50 35 ms / p99 94 ms dominates each window; pushes the effective period above 100 ms at the tail. Typical board staleness ~70 ms mean / ~135 ms worst, p99 ~235 ms. The per-card `WashConfig::from_env()` inside `page_new_fresh_in_sources` and the unbounded 24 h migrated scan are the obvious code-level suspects (not profiled).
2. Ack-gated loop + 5 s timeout (#19): a slow Redis turns directly into a frozen board for up to 5 s per window.
3. Metadata gate 60 s (#9) and wash/copycat filtering are product rules, not latency bugs, but they explain "token appears on Axiom first" reports for non-pump launchpads.

### C. Chart candle freshness
1. **Only closed bars are streamed** (#12): the live open candle is not on the wire; a 1 s bar's close is emitted only when the next trade in a later second arrives, then waits ≤250 ms. For a hot token that is ≤~1.25 s; for a slow token the last bar can be "open" indefinitely. The FE must fold `Trades`/`Stats` frames to animate the current candle.
2. HTTP candle loads are bounded by ClickHouse writer freshness (~1 s batch age, old map hop 8) + raw-arm concurrency 2 with a 2.5 s wait-then-shed (`candles.rs:817`, `:828`); `candle_coalesce` is a singleflight, adds no delay.

### D. Bots (`signals:trades`)
Already minimal (≈1 RTT, no linger). Risks: no response timeout, overflow is a silent drop with no resync, and no RTT metric for this channel.


---
<!-- Appendix: notes-C-ws-server.md -->

## Appendix: Notes C: st-ws-server latency, Redis pub/sub to bytes on a browser WebSocket

Checkout: `lat-main` @ `3af266207` (Merge PR #2260 from dev). Every `path:line` below was checked in this checkout.
Stack: axum 0.8.9 (`Cargo.lock:516`), `tokio-tungstenite 0.29.0` / `tungstenite 0.29.0` pulled in by axum, redis-rs 0.27.6 (`Cargo.lock:4629`).
Scope: `crates/st-ws-server/src/{main,redis_bridge,ws_route,pulse_route,resync,search_lane,auth}.rs`, `crates/st-ws/src/{manager,pulse_relay}.rs`, `crates/st-bus/src/fanout.rs`.

## 0. Summary

On the steady-state path the server adds **no timers, flush windows, debounce or conflation delay**. Every hop is event-driven: `try_send` into the per-session mpsc, then `sink.send()`. When the pod is healthy, the latency it adds is CPU and queueing on the order of µs to low ms. Ranked by user-visible impact, the real sources are:

1. **Synchronous O(sessions) fan-out inside the Redis reader task, with redis-rs's UNBOUNDED pub/sub buffer behind it.** A slow fan-out never drops anything. The backlog grows in memory with no bound and no alert, so latency grows without limit (the same mechanism as the known st-ws-server OOM).
2. **Parked conflation-backlog frames are only drained when a later fan-out touches that session, or by the 30 s ping sweep.** After a burst, a session on a quiet stream (a quiet room, a user event) can hold its last parked frame for **up to about 30 s**.
3. **One write+flush syscall per frame** on both `/ws` and `/pulse`. There is no `feed`-many-then-flush, so at 150-250 frames/s per firehose session that is 150-250 syscalls/s per session. This is CPU per session, and it fills the queue on slow links, which feeds (2).
4. **`/pulse` writes all sessions under one relay `RwLock` write guard**, and a new session is served a snapshot (about 360 kB) plus up to about 10 s of ring ticks, all written serially. Time-to-first-board depends on link speed, and a connect storm contends the write lock with tick fan-out.
5. **Per-event decode and re-encode on the `/ws` typed path.** JSON parse becomes `TradingEvent`, then `serde_json::to_string`, then `to_value`, then msgpack, plus DEFLATE when a deflate session is connected. It runs once per event (not per session) but serially on one task, so it sets the event-loop throughput ceiling (broadcast cap 4096, then Lagged drops and a resync).
6. **Room subscribe sends no snapshot.** The first room data arrives with the indexer's next frame for that mint, or through the HTTP/resync lane.

Things that are fine: TCP_NODELAY is set explicitly (`main.rs:440-444`), and axum 0.8.9 does NOT set it itself (the only `set_nodelay` in `axum-0.8.9/src/serve/mod.rs:519-606` is test code). No permessage-deflate is negotiated. App-level compression runs once per frame and is shared. JWT verification is in-process HS256.

## 1. Hop table

| # | hop | mechanism | constant / typical delay | file:line | avoidable? | fix idea |
|---|---|---|---|---|---|---|
| 1 | Redis to pod: connections | About 19 dedicated pub/sub TCP connections plus 1 `ConnectionManager` for commands. Each `connect_channel`/`connect_pattern` opens its own `redis::Client` and pubsub socket. Channels: `grpc:new_tokens`, `grpc:pump_trades`, `grpc:raydium_pools`, `grpc:wallet:*` (via st-bus `RedisSubscriber`); `price:updates`, `fee:updates`, `blockhash:updates`, `tip:updates`, `ops_view:control`; `pulse:new_listings`, `whale:trades`, `pf:state:{new,final_stretch,migrated}`; `pulse:events`; `token:*`; `room:events`; `board:pulse`; one shared conn for all `bots:events:{user}` | connection count only, not a delay | `redis_bridge.rs:38-65`, `:78-83`, `:579-591`, `main.rs:305-360`, `redis_bridge.rs:1582` | n/a | fine; the separate connections isolate hot channels from each other |
| 2 | Redis socket to reader task | redis-rs 0.27 `aio::PubSub` pushes messages into an **`unbounded_channel`**; `on_message()` reads from it. If the consumer is slow, messages queue in RAM with no bound, and there is no drop signal or metric | 0 when keeping up; **unbounded** when fan-out is slower than the publish rate | `~/.cargo/registry/.../redis-0.27.6/src/aio/pubsub.rs:265`, `:395` | yes | move fan-out off the reader task (bounded mpsc with a lag metric) or measure the lag (compare `pub_ms` at receive; `ws_received` latency already exists for pulse and room) |
| 3 | reconnect | capped exponential backoff 1 s, 2 s, ... 30 s; pub/sub has no replay, so frames published during the gap are lost (board uses tick gap then snapshot; room uses seq gap then `ROOM_RESYNC_TOTAL`) | 1-30 s outage per blip | `redis_bridge.rs:29-35`, e.g. `:775-776`, `:1311-1312`, `:1568-1569` | partly | reset backoff after N s healthy (already resets on connect); fine |
| 4a | `pulse:events` decode | per message: `get_payload` to String, split `mint|json`, then **always** `serde_json::from_str` to `Value` (viewport kind), plus `rmp_serde::to_vec_named` if any msgpack session, plus DEFLATE (level 1, `Compression::fast`) if any deflate session. Once per frame, not per session | µs to sub-ms per frame at 150-250 frames/s | `redis_bridge.rs:667-705`, `manager.rs:3520-3658`, `manager.rs:767-771` | small | parse only `kind`/`published_at_ms` with a borrowed struct instead of a full `Value` |
| 4b | `room:events` decode | partial msgpack probe (`seq`,`kind`,`pub_ms`) per frame; for JSON sessions a lazy full msgpack to `Value` to JSON twin once per frame; DEFLATE once when deflate sessions exist | µs per frame | `redis_bridge.rs:1227-1289`, `:1337-1339`, `manager.rs:1052-1071`, `:3114-3150` | minor | fine |
| 4c | typed path (`token:*`, price, fee, blockhash, tip, pf:state, listings, whale, per-user bots, legacy pulse) | JSON parse to `TradingEvent`/`Value` in the reader, `broadcast::Sender::send` (cap **4096**), ONE event-loop task, `broadcast_event` then `serialize_shared`: `event.clone()` + `serde_json::to_string` + `serde_json::to_value` + `rmp_serde::to_vec_named` + DEFLATE. **Decode 1x, re-encode 2-3x, once per event**, lazily on the first interested session | µs to ms per event, serial on one task | `main.rs:82`, `:187`, `redis_bridge.rs:125-151`, `:822-867`, `manager.rs:3861-3901`, `:3453-3500` | yes | forward pre-serialized bytes like `pulse:events` does; skip the `to_value` round-trip |
| 5 | event loop overload | `RecvError::Lagged(n)` drops events for all sessions and sends a global resync at most every **2 s** | loss then a client rehydrate (seconds) | `manager.rs:994`, `:3876-3893` | yes | shard the event loop per channel class |
| 6 | per-event fan-out cost | **every** broadcast iterates **all** sessions in `DashMap` (`sessions.iter()`) and filters per session (`subscribed_rooms.contains`, viewport set, `is_interested`). Room frames do NOT use a mint-to-sessions index. Each delivered session does: backlog `std::Mutex` lock, `try_send`, 1-2 Prometheus `with_label_values` (egress + rt meter, on by default) and `drain_session` | O(sessions) per frame; at 200 frames/s x N sessions, pure CPU | `manager.rs:3128-3179` (room), `:3232` (global room), `:3343-3431` (event), `:3671-3747` (pulse raw), `:2025-2032` (lock+try_send+egress metric), `main.rs:254-261` (`WS_RT_METER` default on) | yes | `mint -> SmallVec<session>` index for rooms and viewport; cache label handles |
| 7 | shard contention | `handle_message`/`note_client_activity` take `sessions.get_mut` (shard write lock), which waits on a broadcast's shard read guard and vice versa | µs | `manager.rs:2787`, `:3010` | minor | fine |
| 8 | per-session queue | `mpsc::channel(CLIENT_BUFFER_SIZE = 256)` of `OutFrame` (an Arc-shared buffer) | 0 when drained; when full the frame goes to backlog | `main.rs:83`, `manager.rs:2636` | n/a | size is fine |
| 9 | conflation backlog | channel full, so frame parks. State streams keep **latest per (class, scope) key** (cap `LATEST_BACKLOG_MAX_KEYS = 4096`, eviction counts as loss). User facts go to a FIFO reliable lane (`RELIABLE_BACKLOG_RESYNC_MAX = 64`, then cleared and one `user_resync`). While any backlog exists, new frames also park (ordering) | superseded frames are **dropped** (conflated); latest ones are **delayed** until the next drain | `manager.rs:185-204`, `:2006-2145` | by design | fine semantically, but see row 10 |
| 10 | **drain trigger** | `drain_session` runs only (a) right after a fan-out to that same session, or (b) from `ping_all` every **30 s** (`spawn_heartbeat_loop`). The writer does NOT signal "queue has room" | **up to 30 s** extra delay for the last parked frame of a session that gets no further traffic | `manager.rs:2153-2253`, `:3178`, `:3430`, `:3746`, `:3758-3787`, `:3904-3919` | **yes** | writer-side `Notify`/atomic: after `recv`, if `backlog_len>0` call `manager.drain_session(id)`; or have the writer pull from the backlog |
| 11 | slow client policy | queue continuously full for **10 s**, then kick 4008; drop WARN every 60 s | n/a | `manager.rs:87`, `:93` | n/a | fine |
| 12 | `/ws` writer | one task per session: `select!` on the manager rx and lane rx, then `frame_to_message` (text: **one copy per session** `Arc<str>`→`Utf8Bytes`; bin: zero-copy `Bytes::from_owner`), then `sink.send(msg).await` = `start_send` + **`poll_flush` per frame**, then 3 histogram observes (`record_ws_sent`). No `recv_many`, no feed-then-flush batching | 1 write syscall per frame; queue wait metered as `RT_WS_QUEUE_WAIT_SECONDS` | `ws_route.rs:722-797`, `:143-161`, `:120-132`; `tokio-tungstenite-0.29.0/src/lib.rs:345-374` | **yes** | `server_rx.recv_many(&mut buf, 64)`, then `feed` each, then one `flush`; JSON sessions: build `Utf8Bytes` once per broadcast (Bytes-backed) to avoid per-session copies |
| 13 | tungstenite buffering | `write_buffer_size` default **128 KiB** (not overridden anywhere in st-ws-server); send flushes immediately, so no Nagle-like hold | 0 | `tungstenite-0.29.0/src/protocol/mod.rs:99` | n/a | fine |
| 14 | TCP_NODELAY | set via `TcpListener::tap_io(set_nodelay(true))`; axum 0.8.9 `serve` does not set it | avoids up to 40 ms Nagle/delayed-ACK stall | `main.rs:433-446` | done | fine |
| 15 | split halves | `socket.split()` (futures `BiLock`): reads and writes of one socket serialize on the lock (µs); tungstenite pong replies go through the write path | µs | `ws_route.rs:700`, `pulse_route.rs:316` | minor | fine |
| 16 | compression | **No permessage-deflate** (tungstenite 0.29 has no extensions; axum exposes no knob). App-level raw DEFLATE, opt-in: `/ws ?enc=msgpack+deflate` level 1 (`Compression::fast`) once per broadcast; `/pulse ?enc=deflate` level 6, lazily **once per frame** in `OnceLock` (≈123 µs for a 6.2 kB tick, ≈1.3 ms CPU/s pod-wide; the first writer pays it, others park on the `OnceLock`) | ≤0.12 ms once per frame | `manager.rs:767-771`, `:2601-2608`; `pulse_relay.rs:504-525`, `:537-563`, `:641`, `:688-706` | n/a | fine |
| 17 | `/ws` keepalive | app-level `ServerMessage::Ping` every **30 s** (`interval`, default Burst), reap if no inbound for **90 s** (`is_dead`), reap pass 10 s after ping | not on data path | `manager.rs:3784-3786`, `:1393-1395`, `:3904-3920` | n/a | fine |
| 18 | `/pulse` ingest | `board:pulse` reader: `WireText::from_string` (moved, no copy), `Frame::from_wire` parse outside lock, then **`inner.write()`** (std `RwLock`) for apply + ring push + **`fan_out` over all sessions** under the write guard | parse + apply ≈ sub-ms; fan-out O(sessions) `try_send` under the lock | `redis_bridge.rs:1502-1522`, `pulse_relay.rs:1015-1107`, `:1476-1566`, `:1570-1603` | partly | collect `tx` clones under the lock, `try_send` after release; or `ArcSwap` for the board plus a lock-free session list |
| 19 | `/pulse` board cadence | publisher (indexer) window 100 ms, **ceiling 10 ticks/s** (measured 8.0-8.7/s), checkpoint snapshot every **10 s**; the relay adds no throttle or min-interval | 0-100 ms by publisher coalescing (indexer side, not this pod) | `pulse_relay.rs:139-150` | indexer side | n/a here |
| 20 | `/pulse` session mailbox | `mpsc::channel(1)`: a full slot sets `behind` (no alloc). The writer finishes its write, then `catch_up` replays the missing ring ticks (no loss, but they arrive as a burst) | a slow link gets ticks in bursts; delay equals its write time | `pulse_relay.rs:1171`, `:1574-1580`, `pulse_route.rs:807-813` | by design | fine |
| 21 | `/pulse` writer | per frame `sink.send` (flush per frame); JSON frames: `Utf8Bytes::try_from(Bytes)` re-validates UTF-8 **per session per frame** (O(n) scan, about 0.1 ms on a 360 kB snapshot, µs on a 7 kB tick); `diag` sessions send an extra frame each | µs to 0.1 ms per frame per session | `pulse_route.rs:511-531`, `:550-592`, `:699-719`, `:758-814` | yes | keep a pre-validated `Utf8Bytes` in `RelayFrame`; batch `catch_up` writes with feed + one flush |
| 22 | `/pulse` join (TTFF) | upgrade then `connect_with` (write lock), `initial_catch_up`: `status` + (cursor none) **snapshot ≈360 kB** + every ring tick after the checkpoint (up to about 10 s × ~8.5/s ≈ 85-100 ticks × ~7 kB ≈ 600 kB), all sent serially with one flush each. If the relay is not servable, it waits for `Nudge`, which fires only from housekeeping on a state change (**1 s** interval) or on epoch adoption | TTFF ≈ RTT + about 1 MB transfer; up to +1 s when not ready | `pulse_route.rs:272`, `:747-749`, `:614-656`; `pulse_relay.rs:1170-1203`, `:1212-1260`; `redis_bridge.rs:1444-1447`; `pulse_relay.rs:1117-1141` | partly | send deflate by default; cursor resume from the client's last `(epoch,tick)`; skip the checkpoint when ticks suffice |
| 23 | `/pulse` keepalive | WS protocol Ping every **30 s** (`interval_at`, `MissedTickBehavior::Delay`, first tick deferred so it does not steal the post-catch-up await); idle close **90 s**; resume limiter 1/s burst 3; stale after 5 s | not on data path | `pulse_route.rs:155-165`, `:755-757`, `:359-366`; `pulse_relay.rs:194` | n/a | fine |
| 24 | `/ws` auth on connect | HS256 JWT verified in-process (`jsonwebtoken`), then **one Redis `EXISTS`** revocation lookup on the shared `ConnectionManager` before upgrade (plus a `GET` for read-only ops-view tokens, twice). No Postgres | about 1 Redis RTT (sub-ms in cluster) | `ws_route.rs:192-226`, `:319-325`, `:687`; `auth.rs:67-71` | minor | fine |
| 25 | `/pulse` auth | in-process JWT only; no Redis | µs | `pulse_route.rs:254-256` | n/a | fine |
| 26 | `/ws` TTFF | `Connected` echo queued before the session is visible; any auth notice follows it. **No snapshot on `subscribe_room`**: only the ack `Subscribed`, and data arrives with the indexer's next room frame for that mint | first room data = time to the next producer frame | `manager.rs:2636-2649`, `:2861-2881`, `ws_route.rs:766-780` | **yes** | serve the room's last frame (kept per mint) on subscribe, or answer via the resync lane immediately |
| 27 | per-user bot channel subscribe | first session of a user sends the hook into a queue (8192), then an async `SUBSCRIBE bots:events:{user}`. Frames published before the SUBSCRIBE lands are lost (no replay) | RTT-scale gap at connect | `manager.rs:2683-2691`, `redis_bridge.rs:1593`, `:1638`, `:1698` | partly | client rehydrates by `since_id` (exists) |
| 28 | request/response lanes | resync lane: upstream timeout **3 s**, 4 inflight per socket, 64 per pod; search lane: **2 s**, 4 per socket, 20 req/s. Replies go on a separate `LANE_RESPONSE_BUFFER = 32` channel, **not polled until the first manager frame is sent** | lane RTT (~24 ms upstream read, per the comments) | `resync.rs:81-91`, `search_lane.rs:81-94`, `ws_route.rs:87`, `:732-752` | n/a | fine |
| 29 | st-bus `RedisSubscriber` (grpc:*) | inner task `tx.send(event).await` into `mpsc(PUBSUB_BUFFER = 1024)`, then the outer loop maps and sends to the broadcast. Backpressure flows back into the redis-rs unbounded buffer | as row 2 | `redis_bridge.rs:20`, `:1003-1080`; `st-bus/src/fanout.rs:103-151`, `:154-200` | as row 2 | as row 2 |
| 30 | other periodic tasks | revocation sweep 30 s (pipelined EXISTS for all online users), ops-view sweep 15 s, relay housekeeping 1 s (write lock, O(1) except `nudge_all` on state change). None sit on the data path, but housekeeping/`status` take the relay lock | µs lock hold | `ws_route.rs:259`, `:303-315`; `redis_bridge.rs:395-401` (`ops_view.rs:49`); `redis_bridge.rs:1443-1487` | n/a | fine |

No `sleep`, `interval`, debounce, `FLUSH`/`CONFLATE`/`THROTTLE` window exists on any send loop. The grep over the scoped files found only the keepalive, housekeeping and sweep intervals listed above, and reconnect backoff sleeps (`redis_bridge.rs:160,219,304,472,557,775,876,904,989,1036,1074,1311,1568,1742`). The only `resync.rs` sleeps (`:734,:743,:1226`) and `fanout.rs:269,338` are in tests.

## 2. Prose, ranked by user-visible impact

### 2.1 Fan-out runs inside the Redis reader, with an unbounded buffer behind it (rows 2, 6, 18, 29)
`pulse:events` and `room:events` call `ws.broadcast_pulse_raw` / `broadcast_room_binary_as` **synchronously inside the `on_message` loop** (`redis_bridge.rs:704`, `:1284`). The typed channels hand off to one event-loop task (`manager.rs:3872-3874`). `board:pulse` fans out under the relay write lock (`pulse_relay.rs:1048`, `:1560`). Every broadcast walks **every** session in the DashMap (`manager.rs:3128`, `:3343`, `:3671`), including room frames, which are addressed to one mint. With N sessions, per-frame cost is N × (filter + backlog mutex + `try_send` + 1-2 Prometheus label lookups). When that exceeds the inter-arrival time, redis-rs's `unbounded_channel` (`redis-0.27.6/src/aio/pubsub.rs:265`) absorbs the difference with no bound. Nothing is dropped and no counter moves; `ws_received` latency (`manager.rs:3551-3557`, `redis_bridge.rs:1279-1283`) climbs. This is the only mechanism here that can add seconds-to-minutes of delay to **every** client at once. It matches the prior "st-ws-server OOM = pubsub backlog" finding. Fixes: a mint-to-sessions index for rooms and viewport; move fan-out off the reader into a bounded queue with an explicit lag metric; cache metric handles.

### 2.2 Conflation backlog drains only on the next fan-out or the 30 s ping (row 10)
The conflation design is correct: latest-wins per `(class, scope)` for state, FIFO for user facts. Drain liveness is the gap. `drain_session` is called only right after that same session is offered another frame (`manager.rs:3178`, `:3261`, `:3430`, `:3746`) or from `ping_all` (`:3783`) every 30 s (`:3907`). The outbound writer (`ws_route.rs:733-781`) empties the mpsc but never asks the manager to move parked frames in. A terminal-room viewer whose socket stalled briefly, on a mint that then goes quiet, keeps a stale price/stats frame parked for up to **30 s**. The same applies to a parked `OrderFilled`/bot fact on a session with no other traffic (for example a viewport-filtered session). Fix: when the writer's `recv` returns and `backlog_len > 0`, call a drain (a cheap atomic check), or give the writer a `Notify`.

### 2.3 One flush per frame, and per-session copies (rows 12, 21)
Both writers do `sink.send(msg).await` per frame (`ws_route.rs:759`, `pulse_route.rs:523`). In tokio-tungstenite 0.29 that is `start_send` then `poll_flush` (`lib.rs:345-374`), so one `write(2)` per WS frame. There is no Nagle penalty (NODELAY is on), but a firehose `/ws` session at 150-250 frames/s costs that many syscalls, and when the writer lags the 256-slot queue fills, which triggers 2.2. JSON `/ws` sessions also pay a byte copy per session per frame (`ws_route.rs:145` `text.as_ref().into()`). JSON `/pulse` sessions pay a UTF-8 re-validation per session per frame (`pulse_route.rs:521`). Fix: `recv_many` then `feed`×k then one `flush`; build `Utf8Bytes` once per broadcast/frame.

### 2.4 `/pulse` join cost and relay lock (rows 18, 20, 22)
Live cadence is set by the indexer publisher (≤10 ticks/s, `pulse_relay.rs:146`); the relay adds no throttle, and the one-slot mailbox plus ring catch-up keeps delivery gap-free. Two things matter for UX:
- **TTFF**: a cursorless client gets `status` + the ≈360 kB checkpoint + all ring ticks after it (up to ≈100 × 7 kB) written serially (`pulse_route.rs:639-653`, `pulse_relay.rs:1253-1259`). On a mobile link that is hundreds of ms to seconds before the board is live. If the relay is not servable, the session waits for a housekeeping nudge (1 s tick, `redis_bridge.rs:1444`, fired only on state change `pulse_relay.rs:1133-1139`).
- **Lock**: `fan_out` iterates all sessions under `inner.write()` (`pulse_relay.rs:1570-1603`). New connects (`:1177`), session drops (`:945`), `status()` (`:1150`) and every `catch_up` (`:1213`) queue behind it, so a connect storm and tick fan-out contend.

### 2.5 Typed-path encode cost and the single event loop (rows 4c, 5)
Channels on `event_tx` are decoded to `TradingEvent` in the reader, then `serialize_shared` clones the event, serializes JSON, re-serializes to `serde_json::Value`, then msgpack, then optionally DEFLATE (`manager.rs:3453-3500`). All of it runs on ONE task (`manager.rs:3861-3901`) with broadcast capacity 4096 (`main.rs:82`). Overflow drops events for every client and triggers a global resync at most every 2 s (`manager.rs:994`, `:3889-3892`). The `pulse:events` fast path already avoids most of this (`manager.rs:3520`); `token:*` and the per-user bot channels do not.

### 2.6 Room subscribe has no snapshot (row 26)
`SubscribeRoom` only inserts the mint and acks (`manager.rs:2876-2880`). The terminal shows nothing live until the indexer's next coalesced room frame for that mint. For an illiquid mint that can be many seconds. The FE fills the gap through HTTP or the resync lane (`resync.rs`, 3 s budget, ~24 ms upstream per comment).

### 2.7 Non-issues (verified)
- TCP_NODELAY on every accepted socket: `main.rs:440-444`. axum 0.8.9 does not do it for you.
- No permessage-deflate. App DEFLATE is once per frame and shared: `/ws` level 1 `manager.rs:768`; `/pulse` level 6 lazily `pulse_relay.rs:525`, `:688-706`.
- No interval, sleep or debounce in any send loop. The `/pulse` ping `interval_at` is deliberately deferred so it does not delay the first live frame (`pulse_route.rs:750-757`).
- Auth is in-process HS256 plus one Redis `EXISTS` for `/ws` (`ws_route.rs:193-212`); `/pulse` is JWT only (`pulse_route.rs:254`).
- The per-session mpsc is 256 (`main.rs:83`) and holds Arc'd buffers, so there is no per-session serialization.


---
<!-- Appendix: notes-D-http-read.md -->

## Appendix: D. HTTP read path latency: terminal/token page and board

Traced 2026-09-15, read-only, against solana-terminal `origin/main` @ `3af266207` (2026-09-15 18:20 +0530), checkout `scratchpad/lat-main`. FE evidence from `trenchers_fe origin/main @ 857c3c9a`.
All `path:line` citations are relative to `crates/` unless they start with `k8s/` or `fe:`.

**Evidence labels**
- **[INFERENCE]** marks a conclusion drawn from code but not stated in it.
- **[OUT-OF-REPO]** marks an operator note or a measurement quoted in a code comment that this trace could not re-run.

## 0. What the page actually calls

- **Terminal first paint (unwarmed):** `GET pulse/terminal/{mint}/open` (`fe: src/lib/tradingview/terminal-open-prefetch.ts:277`). It bundles snapshot + candles + status (+ cold_card, + RAM trades/holders page).
- **Then, standalone:**
  - `/terminal/{mint}/candles`: 2s live resync poll (`fe: pulse-candles.ts:656,847`).
  - `/trades` (`terminal-trade.ts:450,532`).
  - `/status` (`pulse-candles.ts:1684`).
  - `/marks` and `/marks/wallets` (`terminal-marks.ts:350,403`).
  - `/dev-tokens` (`terminal-panels.ts:325`).
  - `/snapshot` (`terminal-snapshot.ts:160`).
  - Holders / top-traders panels.
- **st-api (auth):**
  - `/wallets/{w}/sol-balance` (`fe: hooks/use-wallet-sol-balance.ts:48`)
  - `/trades?mint=` (`hooks/use-own-mint-fills.ts`)
  - `/portfolio/positions` (`terminal-chart-trade-lines-controller.tsx:163`)
  - `/portfolio/holdings` (navbar)
  - `/price/sol`, `/fees/recommendation`
- **Board:** `/pulse/{new,final_stretch,migrated}`, `/discover/*`, `/img/{mint}`.
- **st-api does NOT proxy the indexer.** No indexer URL exists in `st-api/src`, so the browser hits `pulse.*` (st-indexerd :8082) directly.

## 1. Table

| # | hop | mechanism | constant / typical delay | file:line | avoidable? | fix idea |
|---|---|---|---|---|---|---|
| 1 | Browser→CF→Azure origin | Single origin region (Frankfurt). CF compresses only the client leg. CF→origin leg is a long RTT | "Cloudflare edge to Azure, ~306 ms RTT" [OUT-OF-REPO measurement in comment]; FE: "~400-600 ms per-request wire overhead" vs "queries that cost p50 9 ms" | st-indexer/src/http_server.rs:5207-5213; fe: terminal-open-prefetch.ts:38-41 | Yes (dominant) | Edge-cache settled reads (candles already emit `s-maxage`); regional read replica of indexer HTTP; keep-alive/Argo; fewer round trips (the /open bundle is the right direction) |
| 2 | Two first-party hosts | `api.*` (st-api) and `pulse.*` (indexerd) are separate origins, so a cold page pays TCP+TLS twice (plus WS host) | 1 extra handshake set per origin [INFERENCE] | fe: src/lib/env.ts (API_BASE_URL / PULSE_HTTP_URL); prior trace §2 | Partly | Serve pulse reads under the api host via CF route, or rely on preconnect (exists for API/pulse/WS only) |
| 3 | indexerd read runtime | ALL :8082 HTTP work runs on a separate tokio runtime sized `(cpus/4).clamp(1,2)`. Prod limits.cpu 7000m gives **1 worker thread** for every handler poll, JSON serialize (a 401 KB candles body), gzip frame, and RAM snapshot build | 1 thread; head-of-line blocking under bursts; shares cgroup with 6 ingest threads | st-indexer/src/runtime.rs:126,180; test pinning "1 worker on prod" runtime.rs:259; bin/st-indexerd.rs:1717,8648-8653,8748; k8s/frankfurt/apps/st-indexerd.yaml:785-806 | Yes | Raise `MAX_READ_THREADS`/formula (reads are CPU-light but serialization is sync), or split read-API pods (reads off the ingest singleton) |
| 4 | indexerd router | No request-concurrency limit, no load shed, no timeout layer | unbounded queue on the 1 read thread | http_server.rs:5236-5240, 5072-5116 | Yes | `tower::timeout` + load-shed per route; the raw-scan semaphore is the only bound |
| 5 | indexerd gzip | `CompressionLayer` gzip level 4, bodies ≥1 KiB known-size, incremental 4 KiB frames | 5.10 ms/core for a 401 KB candle body; 23 reads/s peak = 3.4% cgroup [OUT-OF-REPO measurement in comment] | http_server.rs:5149,5171,5296-5307,5277-5290 | Minor | Fine. Note `Server-Timing` excludes gzip + body streaming (stamped at http_server.rs:4931-4939 before the outer compression layer), so it under-reports |
| 6 | /open bundle | `tokio::join!(candles, build_status, cold_card)`. **Response waits for the slowest leg** | status and cold_card use the interactive guard with `max_execution_time = CH_QUERY_MAX_SECS` default **60 s** (not set in prod manifest) | http_server.rs:3092-3101; completeness.rs:110-116,122-139; trade_backfill.rs:1314,1538-1546; search_ch.rs:2018 | Yes | Give status/cold-card a 1-2 s server deadline and a client `tokio::time::timeout`; serve `status: null` on timeout (already tolerated) |
| 7 | /open candles | `/open` calls `fetch_candles_with_client` directly and **bypasses the candle RAM ring** (only `/candles` uses `serve_candles_via_ring`) | always a full 1000-1500-bar CH MV read: "p50 16 ms / p99 123 ms" vs tail "p50 5 / p99 17" [OUT-OF-REPO numbers in ring doc] | http_server.rs:3093 vs 710; terminal/candle_ring.rs:7-18 | Yes | Route /open through `serve_candles_via_ring` |
| 8 | /candles ring | Byte-capped RAM memo of SETTLED bars only (settle 90 s). Every live-edge request still issues a CH tail query. Prod cap 64 MiB (code default 256) | settle 90 s; cap 64 MiB; entry ≤1/8 cap; hot = viewed in the last 600 s | candle_ring.rs:257,263,272,317; k8s st-indexerd.yaml:605-606; terminal/interest.rs:19 | Partly | Raise cap back to 256; the live tail from CH is by design (correctness fences F1-F4) |
| 9 | ring after deploy | Ring + interest set in process RAM; boot hydrate re-seeds board mints | hydrate budget 180 s, concurrency 2, 1500 bars, seed TTL 3600 s | ring_hydrate.rs:141,147,153,161,166 | Partly | Persist/warm via standby; see deploy blackout (#28) |
| 10 | candle MV read | Server `max_execution_time` 5 s, `max_rows_to_read` 20M, `max_bytes_to_read` 1 GiB, interactive lane `priority=1, max_threads=4` | 5 s cap | terminal/candles.rs:695-716,753-758,868-880; trade_backfill.rs:1408-1447,1494-1502 | n/a | — |
| 11 | candle MV-empty probe | An empty MV read is arbitrated by a 2nd CH round trip (`probe_trades_exist`), with a negative cache for probe=false | +1 RTT; neg-cache TTL 10 s (1-60), 4096 keys; "~94% of prod candle reads were mv-empty + probe" [OUT-OF-REPO] | candles.rs:894-903,1246-1275,2034 | Partly | Longer neg TTL for quiet mints, or answer quiet-token polls from the RAM room open-bar |
| 12 | candle resource-pressure degrade | On Code 241/159-type errors, retry up to 2 narrower MV windows sequentially | each ≤5 s, so up to 15 s on the MV arm | candles.rs:1296-1348,1656-1671 | Yes | Cap total wall time (a deadline across the ladder) |
| 13 | candle raw arm | Query-time scan of `pulse.trades` gated by a global semaphore. A waiter **sheds** (empty chart) after 2.5 s | `CANDLE_RAW_CONCURRENCY=2`, `CANDLE_RAW_WAIT=2500 ms`, then 5 s scan; worst total ~5+5+5+2.5+5 ≈ 22.5 s [INFERENCE] | candles.rs:817,828-829,848-856,1386-1410,1794-1826 | Partly | Only used for pre-trusted-boundary / MV miss; push MV backfill so the raw arm is never hit |
| 14 | candle coalescer | moka singleflight on in-flight identical statements (key includes arm/window) | in-flight TTL 1 s, 4096 keys; helps only exact-duplicate windows [INFERENCE: FE `to=now` differs per second] | candle_coalesce.rs:121,130,151-154; candles.rs:1846-1880 | — | Align FE `to` to bucket boundaries so polls coalesce and match edge-cache canonical URLs |
| 15 | candle edge cache | `Cache-Control: public, max-age=0, s-maxage=min(60, pyth-fresh)` only when the window is settled, MV arm, non-empty, bucket-aligned. Otherwise `no-store` + `Link rel=canonical`. /open always `no-store` | TTL 60 s (5-3600) | http_server.rs:947,1102-1135,1168-1196,3136-3138 | Yes | CF cache rule for `/terminal/*/candles` is not visible in any repo [INFERENCE: edge may not honor it] |
| 16 | candle freshness (HTTP) | Live bars reach CH via the writer batch; HTTP chart = CH state + FE 2 s resync; WS forming bar covers the live edge | writer batch 5000 rows or 1000 ms; FE resync 2 s; ring settle 90 s | persistence/clickhouse.rs:509,516; fe: pulse-candles.ts:656 | Partly | Serve the tail from the RAM room fold for display (needs parity with CH bar definition; ring doc explains why it is not done) |
| 17 | ClickHouse client per call | `clickhouse::Client::default()` builds a NEW hyper pool on every call: fresh TCP connect + DNS (short in-cluster name → ndots search expansion [INFERENCE: `CLICKHOUSE_URL` ciphertext is 22 bytes = `http://clickhouse:8123` length]) | +1 connect + DNS per read | trades.rs:449; traders.rs:877,1017,1129; dev_tokens.rs:114; completeness.rs:126; search_ch.rs:754,2018; http_server.rs:3845 | Yes | One shared `Client` in `AppState` (candles already share one, http_server.rs:5357) |
| 18 | ClickHouse client idle / timeout | clickhouse 0.13.3 default hyper: pool idle timeout **2 s**, TCP keepalive 60 s, **no request timeout** (relies on server `max_execution_time`) | even the shared client reconnects after 2 s idle; a hung socket has no client bound | ~/.cargo/.../clickhouse-0.13.3/src/http_client.rs:41,45,75; candles.rs:990-999 | Yes | Custom hyper client with longer idle timeout (CH server keep-alive 3 s → set server `keep_alive_timeout` higher); wrap reads in `tokio::time::timeout` |
| 19 | /trades | RAM tape first (`ram_trades`); CH fallback only if RAM < limit. CH: 72 h window on `pulse.trades` (mint = skip index only), `LIMIT 1 BY`, 5 s deadline, **no concurrency bound** | limit 50 (max 200); 5 s; 72 h | http_server.rs:2045-2065,2084; terminal/trades.rs:26-28,186-188,203-205,363-415,441-455 | Partly | Bound with a semaphore like candles; a `(mint, block_time)` projection would make it a range read |
| 20 | /holders | **Serial awaits:** (a) trader aggregates (20 s cache, per-mint mutex singleflight: waiters sit behind the leader's query; bounded 7-day raw scan, 8 s deadline, not semaphore-bounded); (b) if RAM book incomplete, CH `holder_book` read (new client); (c) **Helius `getMultipleAccounts` every request, uncached**, sequential 100-chunks, 3 s timeout (borrowed image-proxy client) | (a) ≤8 s; (c) 1 external RTT per ≤100 wallets, ≤3 s each | http_server.rs:3780-3895 (3811, 3843-3853, 3880); traders.rs:126-133,138-140,469,979-1050; sol_balances.rs:17,57-90; http_server.rs:117,5345-5355 | Yes | `tokio::join!` a/b/c; short TTL (5-10 s) balance cache; `/open` already serves an unenriched RAM holders page |
| 21 | /top-traders | Same agg cache → Helius balances (uncached) → `wallet_links FINAL` IN-list (uncached, new client), serial | agg ≤8 s + RPC ≤3 s + CH | http_server.rs:3913-4000 (3983-3990); traders.rs:1100-1133 | Yes | Parallelize; cache funders (they change rarely) |
| 22 | cold mint (not in registry) | `/pulse/token` and `/open` do a `pulse.token_card` point read (60 s guard, new client). Holders: RAM book incomplete → CH `holder_book` (a snapshot exists only after the gPAv2 walk, which runs on a **1800 s tick**). Ring cold. Trader agg cold | holder snapshot cadence 1800 s; gPAv2 60×5000 pages, 15 s RPC timeout (background) | http_server.rs:3635-3649,3089; holder_book.rs:37,40-43,546-600 | Partly | Trigger a walk on first interest instead of waiting for the tick |
| 23 | /marks | Global scan semaphore 2 permits, 2.5 s wait then degrade; response caches 5/10/60 s | 2 permits; 2.5 s | marks.rs:118-123,135,211-213,1633-1662 | — | — |
| 24 | /status, /dev-tokens | Uncached CH point reads, new client each, 60 s guard | 60 s worst case | http_server.rs:2837-2850; completeness.rs:122-139; dev_tokens.rs:66-99,106-116 | Yes | Cache status per mint (resync.rs already pushes status frames over WS) |
| 25 | /snapshot, /pulse/* board, /discover | RAM only. Board pages come from the published board (`ST_BOARD_PAGES=1`) and are serialized per request; no Cache-Control | sub-ms compute, serialization on the 1 read thread | http_server.rs:337-365,390-460,4390-4460; k8s st-indexerd.yaml:126 | Minor | Pre-serialize the board JSON once per tick (100 ms) and serve bytes |
| 26 | /img/{mint} (board logos) | Disk cache; on miss, singleflight upstream fetch (16 permits, 3 s timeout), resize in `spawn_blocking`; `max-age=604800, immutable`. Cache dir in-container, lost per deploy | 3 s upstream timeout | http_server.rs:117,123,3193-3260,3421-3445; image_cache.rs:218 | Partly | Image CDN (TRE-627 memory) |
| 27 | TCP_NODELAY | Set on accepted indexer sockets (removes Nagle 40 ms) | — | http_server.rs:5418-5424 | done | — |
| 28 | indexer deploy | Recreate singleton; HTTP binds only after leader lock + hydrate + CH DDL | 60-90 s blackout per deploy [OUT-OF-REPO memory] | prior trace §1.3; bin/st-indexerd.rs:8740-8790 | Yes | Read-only standby / split read API |
| 29 | st-api auth | `require_auth`: local HS256 JWT decode, then **Postgres `SELECT … FROM users WHERE id=$1` every request** (+ allow-list EXISTS if `LOGIN_WHITELIST_ENFORCED`) | +1 PG RTT per protected request (Supabase pooler :6543, cross-cloud [INFERENCE]) | st-api/src/middleware.rs:36,100,155-177; st-db/src/repo_users.rs:626-636 | Yes | 5-30 s in-proc cache of the admitted user row (comment at middleware.rs:97 already suggests it) |
| 30 | st-api handlers re-read user | `/portfolio/holdings`, `/portfolio/positions`, `/trades` call `user_repo.get_by_id` again after auth | 2nd PG RTT | routes/portfolio.rs:3463,3947; routes/trades.rs:312 | Yes | Pass the loaded user through request extensions |
| 31 | st-api concurrency | `ConcurrencyLimitLayer` is a queue, not a shed. `protected` = 20 permits per replica for ~170 routes; auth runs INSIDE the permit (limit is the outer layer). `tokens` group 30 | queue wait unbounded; no timeout layer | st-api/src/router.rs:27,150,745-746 | Yes | Load-shed + timeout; move hot terminal reads to their own group |
| 32 | PG pool | sqlx max 18 / min 6 per replica, `acquire_timeout` 5 s, statement cache 0 | ≤5 s acquire wait then error | st-db/src/pool.rs:48-58; k8s/frankfurt/apps/st-api.yaml:249-252 | — | — |
| 33 | st-api rate limit | Per-handler Redis ZSET (`ZADD`+count pipeline), fail-open. Read group 60/60 s | +1 Redis RTT; single ConnectionManager, redis-rs 0.27 (no response timeout) | st-api/src/rate_limit.rs:118,194-230,415-430; main.rs:340; Cargo.toml:149 | Minor | — |
| 34 | /wallets/{addr}/sol-balance | Redis GET cache 10 s → (miss) rate-limit ZSET → `getBalance` via SolanaClient: process read limiter **50 rps pacing** (strict spacing, 20 ms slots) + 24 outbound permits + retry with per-attempt 10 s / overall 30 s | hit: 1 Redis RTT; miss: Redis×2 + limiter wait + Helius RTT | routes/wallets.rs:275,289-322; st-solana/src/rate_limit.rs:37,67-100; st-solana/src/client.rs:887,1069-1085,2894,2898 | Partly | Serve from the stream-fed `chain:sol:{wallet}` cache (wallet_chain_cache) instead of RPC |
| 35 | /portfolio/holdings | chain cache SOL 15 s / SPL 30 s (RPC on miss) → registry HMGET → DexScreener + Jupiter fallback (8 concurrent, 10 s client timeout, **no deadline passed** on this route) → Helius DAS enrich → CH identity (6 s deadline; CH client 150 s) | worst case ≥10 s on a slow DexScreener [INFERENCE] | routes/portfolio.rs:173,3446-3634; wallet_scan.rs:48,750-756,773; wallet_chain_cache.rs:58,64; main.rs:679-684,840-845; clickhouse_trades.rs:71,84 | Yes | Use `resolve_scan_markets_deadline` with ~1-2 s on the interactive route |
| 36 | /price/sol | Redis GET `price:SOL_USD` only | 1 Redis RTT | routes/price.rs:30-39 | — | — |
| 37 | st-api gzip | Same policy as indexer (level 4, ≥1 KiB) | minor CPU | st-api/src/router.rs:1283,1287 | — | — |
| 38 | /tokens/{mint}/security | RugCheck + GoPlus + sell-sim external, 10 s client | seconds | routes/tokens.rs:38-45; main.rs:853-858 | — | Not referenced by the FE terminal lib on main [INFERENCE] |

## 2. Ranked by user-visible impact

### 1. Geography and round-trip count dominate first paint (#1, #2, #15)
The code itself records the problem:
- the CF edge→Azure leg costs ~306 ms RTT (`http_server.rs:5210`);
- per-request wire overhead is ~400-600 ms, against p50 9 ms query cost (FE `terminal-open-prefetch.ts:38-41`).

Every standalone terminal request pays that overhead, and so do the separate st-api host requests (sol-balance, positions, holdings, own fills). The `/open` bundle collapses 3-5 requests into one; that is the single largest lever already shipped.

Candles are the only edge-cacheable route, and only for settled, bucket-aligned windows. No CF cache rule is visible in any repo. The live chart polls a `no-store` tail every 2 s.

Next levers:
- serve pulse reads from a region near users (read replica of the indexer HTTP);
- bucket-align FE candle URLs so polls hit the `s-maxage` path.

### 2. One read thread for the whole indexer HTTP plane (#3, #4, #25)
Prod gets `read_threads = 1` (`runtime.rs:180`; the test at `runtime.rs:259` asserts "production is a 7-cpu pod" → 1). That one thread does:
- every request's synchronous work: JSON serialization of up to ~400 KB candle bodies and 60-card board pages;
- RAM snapshot/holder/trader row builds;
- gzip frames.

The router has no concurrency limit, timeout or shed. A burst of opens (board click storms, a deploy reconnect herd) therefore queues on one core while ingest keeps 6.

This is pure queueing latency. Nothing in Server-Timing shows it: the timing is stamped before gzip and before the body is streamed.

### 3. `/open` first-paint tail is bounded by its slowest leg, and it skips the ring (#6, #7, #24, #17)
- `tokio::join!` waits for `build_status` (coverage point read) and `cold_card`. Both use the interactive guard, whose deadline is `CH_QUERY_MAX_SECS` = 60 s by default and is not set in the prod manifest. Neither has a client-side timeout.
- Each builds a fresh ClickHouse client (new TCP + DNS).
- The candles leg calls `fetch_candles_with_client` directly, so a warm mint whose settled prefix sits in the ring still pays a full-window MV read on `/open` (p99 ~123 ms vs ~17 ms per the ring doc).
- Fixes are cheap: route through `serve_candles_via_ring`, add a ~1.5 s timeout to the status and cold-card legs, and share one CH client.

### 4. Holders / Top Traders panels are serial, and one leg is an uncached external RPC per request (#20, #21)
`handle_holders` awaits, in order:
1. the trader aggregation (20 s cache; on a miss, a per-mint mutex makes concurrent viewers wait behind an up-to-8 s bounded scan that no semaphore bounds);
2. an optional `holder_book` CH read;
3. **Helius `getMultipleAccounts` every request, uncached**, in sequential 100-wallet chunks with a 3 s timeout.

Top-traders adds an uncached `wallet_links FINAL` IN-list.

Answering the task's specific question: there is **no per-request `getTokenLargestAccounts` or `getProgramAccounts`** on the user path.
- `getTokenLargestAccounts` exists only in the token-gated `/debug/cohorts` (`cohort_debug.rs:182`).
- gPAv2 runs in background lanes (`holder_book.rs` 1800 s tick; holder_stream bootstrap).

Fix: `tokio::join!` the three legs and add a 5-10 s balance cache.

### 5. Chart candle path: correctness-first, with retries that stack (#8-#14, #16)
- **Steady state is good:** the ring holds the settled prefix, so CH serves only a ~90-bar tail. Quiet tokens hit the negative probe cache, and identical in-flight queries coalesce.
- **The tail stacks under pressure:**
  - MV read 5 s;
  - up to 2 narrower MV retries of 5 s each;
  - raw-arm permit wait of 2.5 s (2 permits, global);
  - a 5 s raw scan.

  That is ~22 s worst case, or an **empty chart when shed**.
- **The prod ring cap is 64 MiB** vs a 256 MiB code default (`st-indexerd.yaml:605`).
- **HTTP freshness floor** = CH writer batch (≤1 s or 5000 rows, `persistence/clickhouse.rs:509,516`) + FE 2 s resync. The WS forming bar carries the true live edge.
- **Deploys** wipe the ring; boot hydrate re-seeds for ≤180 s at concurrency 2.

### 6. ClickHouse client construction and idle handling (#17, #18)
- About eight read paths build `clickhouse::Client::default()` per call. In clickhouse 0.13.3 that is a new hyper pool, so every read pays a TCP connect and a DNS lookup.
- The short service name probably expands through k8s ndots search domains [INFERENCE].
- Even the shared candle client drops idle sockets after 2 s (`http_client.rs:45`).
- There is no client-side request timeout anywhere on these readers.
- The extra cost per read is single-digit ms in-cluster, but it multiplies across the 3-4 CH legs of an open [INFERENCE on magnitude].

### 7. st-api per-request overhead on the terminal's authenticated calls (#29-#35)
- **Auth:** every protected request does a local JWT verify plus a Postgres user-row read. Handlers such as holdings, positions and trades then read the same row again.
- **Concurrency:** 20 permits per replica shared by ~170 routes, with auth inside the permit and no timeout. Slow reads therefore queue fast ones.
- **`/wallets/{addr}/sol-balance`:** on a miss it goes through a strictly paced 50 rps process-wide RPC read limiter and retries up to a 30 s overall bound.
- **`/portfolio/holdings`:** can wait on DexScreener/Jupiter (10 s client timeout) because this route passes no deadline.
- **Cheap:** `/price/sol` is one Redis GET. Rate limiting is one Redis round trip and fails open.

### 8. Cold-mint and deploy effects (#22, #26, #28)
- **Cold mint:**
  - costs one extra `token_card` point read;
  - trader aggregation cold;
  - ring cold;
  - holders degraded until the stream bootstraps (a full `holder_book` snapshot waits for the 1800 s tick).
- **Deploy:**
  - the HTTP plane is dark ~60-90 s [OUT-OF-REPO];
  - the image cache and candle ring are lost;
  - the board reloads logos through `/img` upstream fetches (3 s timeout, 16 permits).

## 3. Not found / checked negative
- **No moka or TTL response cache** on `/status`, `/dev-tokens`, `/trades` CH fallback, funders, or RPC balances.
  - Caches that do exist: the trader-agg DashMap (20 s), marks (5/10/60 s), the probe negative cache (10 s), the candle ring, and the coalescer (in-flight only).
- **No Cache-Control** on pulse/snapshot/trades/holders (CF default = not cached for JSON). `/img` is immutable. Candles are conditional.
- **st-api `st-cache` crate:** not a dependency (prior trace, unchanged).
- **Birdeye:** fully removed from `routes/tokens.rs` (module doc lines 1-7).


---
<!-- Appendix: notes-E-trade-bot-deploy.md -->

## Appendix: Notes E: latency on the trade / bot / deploy paths

Checkout: `lat-main` = prod origin/main @ `3af266207` (Merge PR #2260 from dev). Read-only trace.
All `path:line` are relative to `crates/` unless they start with `k8s/` or `docs/`.
"MEASURED" = number found in repo docs/comments (source cited). "EST" = my estimate, not measured.

Measured anchor (docs/architecture/trade-submit-boundary.md:11-24, 40 prod swaps 2026-08-19, manual server-signed path):
balance 25ms p50, quote 12 (n=6), build 54, pool_read 30, sim_gate 41, sign(Privy) 142 (max 352), submit 21, **confirm 672** (max 3157), TOTAL 1062 p50 / 1312 mean / 5158 max. Prometheus `trade_submission_latency_seconds` p50 = 1.37s.

---

## 1. Ranked by user-visible impact

### Rank 1: deploy blackouts (tens of seconds, every main deploy)
1. **st-indexerd = 60-90s total signal blackout** (MEASURED, memory note indexer-deploy-downtime-research). `Recreate` (k8s/frankfurt/apps/st-indexerd.yaml:15), grace 60s (:26), startupProbe 60x10s (:817-823), readiness `/readyz` (:827-833). Leader lock `SET indexer:leader NX PX 30000` (st-indexer/src/leader.rs:556 ttl 30s, :668-676 try_acquire, retry 3s :574); `LeaderHandle::stop()` only flips a watch channel (leader.rs:653-655, heartbeat just returns at :1071-1074), it never DELs the key, so the new pod waits out the TTL. `hp_boot_complete` flips only after leadership+hydrate (st-indexer/src/bin/st-indexerd.rs:7848, :8251), Standby never Ready. During this window `signals:trades` is silent: every bot is blind, held positions only re-evaluate on the 2s tick against the LAST cached price (bot_engine.rs:174, :5780-5815) so TP/SL cannot react to real moves, and Redis PUB/SUB has no replay.
2. **st-botd = full engine gap** on every rollout. `Recreate`, replicas 1 (k8s/frankfurt/apps/st-botd.yaml:15-17), grace 40s (:28), engine drain `handle.shutdown(30s)` (st-botd/src/lib.rs:559). New pod: startup/readiness probes period 10s (:120-132), then boot re-spawns bots **sequentially** `for bot in active { handle.spawn_bot(..).await }` (st-sniper/src/bot_engine.rs:2452-2453). Each spawn = several PG round-trips (lifecycle.get :3543, live_trading_entitled :3608, conditional `list_active_in_region` full-region scan per custodial bot :3636-3641 = O(N^2) under SharedWalletNative, unseal/Privy bot_wallet lookup :3670, username :3833) plus in-task rehydrate (`load_traded_mints` :5750). EST: drain up to 30s + pod start ~5-15s + sequential spawn of ~400 bots at ~5 PG RTT x 2-5ms = ~4-10s before the last bot sees signals. Signals during the gap are lost (pubsub).
3. **st-ws-server rollout = synchronized reconnect herd.** RollingUpdate maxSurge 1 / maxUnavailable 0 (st-ws-server.yaml:16-20), grace 30s (:31), readiness is only `tcpSocket 8081` initialDelay 10s (:241-245), no preStop. On SIGTERM it broadcasts 4009 `server_restarting` to EVERY session at once (st-ws-server/src/main.rs:458-470), waits `CLOSE_NOTICE_FLUSH_TIMEOUT` 5s (st-ws/src/manager.rs:104), then drains up to `SHUTDOWN_DRAIN_LIMIT` 10s (main.rs:92). FE (trenchers_fe checkout, not verified == prod) reconnects after 1500ms x [0.7,1.3] jitter, doubling to 15s cap (src/lib/ws.ts:820-830, :1848-1858): min ~1.05s dark per tab, then full resubscribe+resync on the new pod; with no preStop the endpoint removal races SIGTERM so early redials can still hit the dying pod (EST, standard kube-proxy behavior) and back off to 3s+.
4. **st-api rollout**: RollingUpdate maxSurge 1/maxUnavailable 0 (st-api.yaml:25-29), grace 120 (:49), in-flight swap drain `POST_SUBMIT_DRAIN_TIMEOUT` 45s (st-api/src/inflight.rs:75). Readiness is `/health/live` (st-api.yaml:390-396), i.e. Ready as soon as the process answers, before caches warm (blockhash cache, ALT cache, Jupiter/Privy TLS pools, mint-guard cache). EST: first trades on a new pod pay +1 blockhash RPC, +1 ALT getMultipleAccounts (shared_alt.rs:672-678 documents this exact cost), cold TLS to Privy/Jupiter (+100-300ms EST).

### Rank 2: bot reaction time (signal -> tx on wire -> BotTradeOpened)
Pipeline for a pump.fun auto-buy (Privy or local bot), in order:

a. Indexer LaserStream at `Processed` (st-indexer/src/laser.rs:717; ST_PUMP_COMMITMENT unset in yaml) -> batched PUBLISH with no linger timer (st-indexer/src/fanout/redis_bridge.rs:625-660, batch 128). Good.
b. st-botd single subscriber deserializes JSON once (bot_engine.rs:4777-4830), `broadcast(4096)` (:156, :2059).
c. **Fan-out to EVERY bot, no interest index.** One forwarder task per bot subscribes to the shared broadcast and **deep-clones the whole SignalsEvent per bot** `BotTaskInput::Signals(Box::new((*ev).clone()))` (:4893-4897) into a per-bot `mpsc(256)` (:161, :3690). Paper bots get the same firehose. Cost is O(bots x signals) allocations + evaluate_buy_signals CPU (:6681) on a 4-vCPU node (st-botd.yaml requests 3 / limit 4). Under burst, a bot whose task is busy blocks its forwarder's `send().await`, the broadcast receiver then `Lagged` and **drops signals silently (warn only)** (:4903-4905).
d. **Per-bot task is strictly serial**: `try_buy`/`try_sell` and the whole swap (seconds) are awaited INSIDE the task loop (:5780-5960, execute at :8590-8607). While one bot is mid-swap it evaluates nothing else (other mints, its own TP/SL).
e. Pre-swap gates in try_buy (:7805): `is_exit_only` = **Postgres query per buy attempt** `SELECT TRUE FROM bot_exit_only` (:7929 -> st-db/src/repo_bots.rs:1155-1163); optional security scan `scanner.analyze` with 6-arm join incl. external rugcheck/goplus HTTP on cache miss (:8021, st-analysis/src/scanner.rs:193-207; always a miss for a fresh snipe, EST 0.5-2s); exit-gas floor refresh (:8227); wallet ledger reserve (Redis) (:8252); contention admit (Redis Lua or in-mem) (:8496).
f. Executor (st-engine/src/executor.rs `execute_or_prepare_inner` :4716):
   - `signer.pubkey` (in-process for bots) (:4786).
   - **`tokio::join!(validate_balance, jupiter.get_quote, get_blockhash_with_height, fee)`** (:4965-5001). A Jupiter quote HTTP is fired on EVERY trade, including pump.fun curve trades that never use it except as a best-execution reference (:5116-5129), and `join!` means the direct path cannot start until the quote returns. Quote timeout 10s per attempt, 3 attempts, 100/250ms backoff (jupiter.rs:45-65). MEASURED p50 12ms (n=6) but tail is unbounded by the direct path.
   - Blockhash: `chain:blockhash` Redis consumer is off (ST_CHAINMETA_CONSUME unset everywhere in k8s/frankfurt; st-solana/src/client.rs:233-236) and **st-botd never injects a provider at all** (only st-api does, st-api/src/main.rs:1003, :1221). Falls to a 20s TTL process cache with single-flight (client.rs:245, :2704-2743) -> one getLatestBlockhash RTT every 20s per process, paid inline by whichever trade misses.
   - **Mint guard** read on a cold mint, SEQUENTIAL after the join (:5089-5097 -> :6802-6830), 1.5s per attempt, up to 3 retries 100ms doubling (mint_guard.rs:177-186). A bot snipe is always a cold mint. Then pump.fun direct **re-reads the same mint** in `getMultipleAccounts([curve, mint])` (:6901-6911): two sequential RTTs where one would do.
   - pump.fun Global: TTL 60s cache (:2141, :7040-7050). Shared ALT resolve 300s cache (shared_alt.rs:672-685); ST_SHARED_ALT not set on st-botd (only st-api.yaml:311).
   - `simulate_unsigned` RTT always (no bot exemption) (:7474). MEASURED sim_gate 41ms p50 / 507 max.
   - Sign: Privy bots = HTTPS POST `/v1/wallets/{id}/rpc` + local P-256 authz sig (st-signing/src/privy.rs:627-690, privy_authz.rs:94-115), 10s client timeout (privy.rs:267), no retry. MEASURED 142ms p50 / 352 max. Local keystore bots sign in-process (~0). The Privy client is NOT in the connection warmer (warmer only warms Helius RPC + Sender, executor.rs:14823-14850, 30s cadence).
   - Submit: parallel fan-out to all rails, first ACK wins (lander/cannon.rs:41-80), `get_slot` joined concurrently (:4094-4097). MEASURED 21ms p50 / 816 max.
   - Confirm: poll `getSignatureStatuses` 150ms for first 5s, 500ms to 15s, 1s after (:14786-14794), requires `confirmed` (:4184-4210), rebroadcast every 400ms (st-config default :1352), expiry check every 2s (:14780), timeout 30s (:2949). **st-botd's executor has no `signature_sightings`** (st-botd/src/lib.rs:188-193 vs st-api/src/main.rs:996), so it cannot be woken early by the gRPC wallet stream: pure polling, mean quantization ~75ms (docs/architecture/trade-submit-boundary.md:616-618). MEASURED confirm 672ms p50.
   - Blockhash-expiry resign: 200/400/800ms + jitter backoff, fresh RPC blockhash, re-sign (Privy again), max 3 (:4447-4470).
g. Post-confirm, before the user sees `BotTradeOpened`: **`fetch_sol_delta_lamports` awaited inline** (:8813-8816, sells :10230-10233) = `getTransaction` via `throttled_retry` i.e. under the **50 RPS process read budget shared with background lanes** (st-solana/src/client.rs:1956, rate_limit.rs:36) and the 24-permit outbound semaphore (client.rs:887). Its own doc claims it "runs after the trade is already recorded" (client.rs:2199-2201) but in bot_engine it runs BEFORE `record_buy` (PG, :8874) and the emit (:8911). Only `BotTradeSubmitted` (sign-time) is early (:12213-12230).
h. Sells add: durable PG sell claim `try_claim_sell` before the swap (:10025-10034); `get_token_accounts_priority` on-chain inventory read inside the executor before the join (executor.rs:4822-4834).

EST bot buy wall-clock (Privy bot, pump curve, warm caches): gates 5-20ms + join max(quote ~12-150, balance) + mint guard ~30-80 + curve read ~30 + build ~50 + sim ~41 + sign ~142 + submit ~21 = **~350-550ms to wire** (consistent with the "~413ms into the executor" comment, bot_engine.rs:12213), + confirm ~672 + getTransaction ~50-400 + PG record ~5 = **~1.1-1.7s to BotTradeOpened**. Add 0.5-2s when the security gate is on. Add queueing if the task was busy.

### Rank 3: manual trade confirmation time
Server-signed `/trade/swap` (st-api/src/routes/trades.rs:999): Redis idempotency claim (:1007), `execute_swap_raced` spawns the pipeline and answers at the submit boundary (`ST_TRADE_SUBMIT_BOUNDARY=1`, st-api.yaml:319-320; trades.rs:1117-1283). Before the executor: Redis deletion fence (:1297-1298), Redis rate limit (:1307-1315), sol_usd Redis only for USDC (:1357), wallet resolve (:1373). No PG write before submit (audit + trades rows after, st-engine/src/trade_service.rs:960-990). USDC quote may add a whole fee top-up tx first (trade_service.rs:548-590, getBalance + separate swap). Then the same executor chain as the bot (join incl. Jupiter quote, mint guard, sim, Privy sign 142ms, submit). HTTP answer ~250-390ms p50 (MEASURED, trade-submit-boundary.md:327-328).
Terminal frame (the "confirmed" toast) waits confirm (672ms p50) **+ `await_own_fill_stamp` polling Redis every 200ms for up to 3000ms** (st-api/src/own_fill_stamp.rs:23-41, called at trades.rs:1626-1629) because the indexer prices the fill "about 1.7s p50 after landing" (own_fill_stamp.rs:4-11). Then PG `set_fill_pricing` (:1650-1653) and chain-cache invalidate (:1669-1675) before the WS push. So confirmed-toast latency is roughly max(confirm, stamp arrival) up to confirm+3s.
Client-signed (`ST_CLIENT_SIGNING=1`, st-api.yaml:299-300): 2 client round-trips (prepare -> browser sign/send -> complete). Prepare (trades.rs:2652): rate limits (Redis x1-2 :2680-2698), wallet resolve (:2735), cosign resolve (second wallet resolve, :2046-2080), full build with the same join+sim, and under co-sign a server-side Privy sign of the main slot at prepare (`prepared_maybe_cosigned`, executor.rs:7436 / :14900+), Redis store_intent (:2858). Complete (:2977): Redis load_intent, settle lock, re-load, verify, keyed rail race spawned (:3229-3238), mark_settling, respond; settle/confirm in a detached task (:3460-3490). st-api executor does have signature_sightings so confirm can wake early.

---

## 2. Hop table

| hop | mechanism | constant / typical delay | file:line | avoidable? | fix idea |
|---|---|---|---|---|---|
| Indexer deploy | Recreate + lock not released | 60-90s blackout (MEASURED) | k8s/frankfurt/apps/st-indexerd.yaml:15; st-indexer/src/leader.rs:556,:653-655 | mostly | compare-and-DEL `indexer:leader` at end of drain; skip indexer rollout when crate unchanged; Ready standby |
| Leader TTL wait | `SET NX PX 30000`, retry 3s | up to 30s | leader.rs:556,:574,:668-676 | yes | release on clean shutdown |
| Standby never Ready | boot_complete only after leadership | blocks surge pod | st-indexerd.rs:7848,:7855-7862,:8251 | yes | Standby Ready after warm hydrate |
| botd deploy | Recreate, drain 30s, grace 40 | ~40-60s gap EST | k8s/frankfurt/apps/st-botd.yaml:15-17,:28; st-botd/src/lib.rs:559 | partly | shorter drain when no in-flight swaps; pre-pull; faster boot |
| botd boot spawn | sequential `spawn_bot().await` per bot, ~5 PG RTT each, O(N) region scan per custodial spawn | ~4-10s for ~400 bots EST | st-sniper/src/bot_engine.rs:2452-2453,:3543,:3608,:3636-3641,:3670,:3833 | yes | `buffer_unordered(32)`; hoist `list_active_in_region` out of the loop |
| ws-server deploy | 4009 goodbye to all at once, tcp readiness, no preStop | 5s flush + 10s drain; clients 1.05-1.95s min redial, herd | st-ws-server/src/main.rs:92,:458-470; st-ws/src/manager.rs:104; st-ws-server.yaml:241-245; FE ws.ts:820-830 | partly | preStop sleep 5-10s; stagger goodbye over N s; HTTP readiness that checks Redis subscriptions |
| st-api deploy | readiness `/health/live`, no warm-up | cold caches on first trades (+RPC, +TLS) EST 100-300ms | st-api.yaml:25-29,:390-396; shared_alt.rs:672-678 | yes | warm blockhash/ALT/Privy/Jupiter before Ready; preStop sleep |
| Signal ingest | LaserStream processed, no-linger batch publish | sub-slot (good) | st-indexer/src/laser.rs:717; fanout/redis_bridge.rs:583,:625-660 | n/a | none |
| botd dispatch | 1 subscriber -> broadcast(4096) | ~0 | bot_engine.rs:156,:2059,:4777-4830 | n/a | none |
| Fan-out to bots | every bot gets every signal; deep clone per bot; per-bot forwarder task | O(bots x signals) CPU; drops on Lagged | bot_engine.rs:4883-4905,:3690-3703,:161 | yes | mint/phase interest index; send `Arc<SignalsEvent>` not a clone; prefilter launch vs migration bots once |
| Per-bot serial loop | swap awaited inside task loop | blocks bot for whole swap (~1-2s) | bot_engine.rs:5780-5960,:8590-8607 | yes | spawn swap as child task with per-mint state guard; keep evaluating |
| Exit-only gate | PG SELECT per buy attempt | ~2-5ms EST (+pool contention) | bot_engine.rs:7929; st-db/src/repo_bots.rs:1155-1163 | yes | cache flag, invalidate via botcmd |
| Security gate (opt-in) | Redis cache then 6-arm join incl. external HTTP | 0.5-2s on miss EST | bot_engine.rs:8021; st-analysis/src/scanner.rs:193-207 | partly | pre-scan on create frame before the bot decides |
| Ledger reserve / admit | Redis | ~1ms each EST | bot_engine.rs:8252,:8496 | no | none |
| Quote/balance/blockhash join | `tokio::join!` incl. Jupiter HTTP on every trade | quote 12ms p50 (n=6), 10s x3 worst | st-engine/src/executor.rs:4965-5001; jupiter.rs:45-65 | yes | don't gate pump-curve direct path on the quote: `select`/spawn quote, use it only if ready, or skip for bots with `native_pair_only` |
| Blockhash | 20s TTL cache + RPC; chain:blockhash off; botd no provider | 1 RTT/20s paid inline ~50-150ms EST | st-solana/src/client.rs:233-245,:2704-2743; st-api/src/main.rs:1003 | yes | set ST_CHAINMETA_CONSUME=1 and inject provider in st-botd/src/lib.rs:188; background refresher |
| Mint guard | sequential getMultipleAccounts(mint) on cold mint | 1 RTT ~30-80ms EST; 1.5s x4 worst | executor.rs:5089-5097,:6770-6830; mint_guard.rs:177-186 | yes | fold into the join, or into the curve batch read (same account) |
| Curve read | getMultipleAccounts([curve,mint]) processed | pool_read 30ms p50 (MEASURED) | executor.rs:6901-6911 | partly | read in parallel with the join; use signals-frame reserves as plan and sim as the check |
| Priority fee | auto_fee only (bots off); Helius estimate 1s TTL cache | in join, manual only | executor.rs:4944-4962; lander/autofee.rs:26-40 | n/a | none |
| Sim gate | simulate_unsigned always | 41ms p50 / 507 max (MEASURED) | executor.rs:7474 | policy | ST_SKIP_SIM_MANUAL exists (manual only) |
| Privy sign | HTTPS to Privy + P-256 authz | 142ms p50 / 352 max (MEASURED); 10s timeout | st-signing/src/privy.rs:267,:627-690; privy_authz.rs:94-115 | partly | keep TLS warm (add to warmer); client-sign; local keystore for bot wallets |
| Submit | parallel rails, first ack | 21ms p50 (MEASURED) | lander/cannon.rs:41-80; executor.rs:4094-4097 | no | none |
| Confirm | getSignatureStatuses 150/500/1000ms, `confirmed`; rebroadcast 400ms; timeout 30s | 672ms p50 (MEASURED) | executor.rs:4158-4290,:14780-14794,:2949; st-config :1352 | partly | wire `with_signature_sightings` in st-botd (st-api has it) |
| Resign | backoff 200/400/800ms, fresh blockhash, re-sign | +0.3-1.2s + Privy per round | executor.rs:4447-4470 | rare | none |
| Post-confirm delta | getTransaction via 50 RPS read limiter, inline before record+emit | 1 RTT ~50-150ms + limiter queue EST | bot_engine.rs:8813-8816,:10230-10233; st-solana/src/client.rs:1956,:2194-2235; rate_limit.rs:36 | yes | emit/record first, backfill cost async (tx_cost_resolver already exists: st-botd/src/tx_cost_resolver.rs:27) or use priority lane |
| Record buy | PG insert inline | ~5ms EST | bot_engine.rs:8874,:8911 | no | none |
| Sell claim | PG claim before swap | ~2-5ms EST | bot_engine.rs:10025-10034 | no (safety) | none |
| Sell inventory | get_token_accounts_priority before join | 1 RTT | executor.rs:4822-4834 | partly | join with quote/blockhash |
| Position TP/SL tick | re-eval every 2s when no new frame | up to 2s exit latency on quiet tokens | bot_engine.rs:174,:5783-5815 | partly | 500ms tick for positions near thresholds |
| Outbound semaphore | 24 permits shared by all bots + background reads | queueing under burst | st-solana/src/client.rs:887,:1080-1089 | partly | separate permit pool for trade path |
| Manual pre-exec | Redis idem + fence + rate limit + wallet resolve | ~3-10ms EST | st-api/src/routes/trades.rs:1007,:1297-1315,:1373 | small | pipeline Redis ops |
| Manual USDC top-up | extra getBalance + possible top-up swap | +1 full swap when triggered | st-engine/src/trade_service.rs:548-590 | partly | async top-up |
| Manual terminal frame | own-fill stamp wait, 200ms poll | up to 3000ms after confirm | st-api/src/own_fill_stamp.rs:23-41; trades.rs:1626-1629 | yes | publish terminal frame at confirm, patch price when stamp lands (pub/sub instead of polling) |
| Client-signed | prepare + browser + complete (2 RTT), cosign Privy sign at prepare | prepare ~ build+sim+sign | trades.rs:2652-2870,:2977-3240; executor.rs:7436 | partly | speculative prepare warm already exists (`payload.speculative`, trades.rs:2680) |

---

## 3. Parallelization / pre-warm opportunities (ordered by win)
1. Indexer lock release + Ready standby (tens of seconds per deploy).
2. botd: stop blocking the per-bot loop on the swap; parallel boot spawn; interest index instead of cloning every signal into every bot.
3. Executor: un-gate the direct pump.fun path from the Jupiter quote; merge mint-guard read + curve read into one batched call that runs inside the initial join (saves 1-2 sequential RTTs, EST 30-150ms).
4. st-botd: wire signature_sightings and chain:blockhash provider like st-api (EST 0-150ms confirm, removes inline blockhash RTTs).
5. Move `fetch_sol_delta_lamports` after record+emit (EST 50-400ms earlier BotTradeOpened; off the throttled read lane).
6. Manual: emit terminal frame at confirm, don't hold for the 3s own-fill stamp window.
7. Warm Privy TLS in the connection warmer; readiness gates that include warm caches; preStop sleeps on st-api/st-ws-server.

Caveats: FE reconnect constants come from the local trenchers_fe checkout (HEAD 73e0fd43), not verified against prod. PG/Redis/RPC RTTs are estimates. Quote p50 12ms has n=6 only.
