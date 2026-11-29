# 06 — Redis as an architectural component

Status: DRAFT · 2026-10-29 · Stream 06 (Phase 3) · Sources: backend `d0dc05d9a` (`/home/anand/TrenchersAI/st-wt-audit-main`); prod running `5a5c9f8a6`; live read-only snapshots `s1` 17:59:38Z, `s2` 18:06:17Z, `s3` 18:11:36Z on 2026-10-29 (raw in `evidence/06-redis/`); Prometheus (`franktrench-production`, redis-exporter v1.86.0 scraped every 30 s) queried 18:03–18:10Z.

Prior work reused (not redone): `architect/data-platform/redis-role-and-migration.md` (rev 2, 2026-09-14) and `adr/ADR-002-redis-role.md`; `architect/redesign/fix-02-redis-registry-mirror.md` (2026-09-29); `architect/realtime-ws-architecture.md`; memory notes `redis-registry-snapshot-full-deadlock`, `redis-bus-and-edge-architecture`, `redis-ha-auth-hardening`, `st-api-oom-redis-pubsub-leak`. Each section says what changed since.

## Summary

1. **One unauthenticated, unreplicated, single-threaded Redis 7.4.11 pod** (`redis-0`, `noeviction`, AOF off, RDB `save 900 1`) carries seven workloads with incompatible requirements: a pub/sub fan-out bus, a 2.8 GB derived-state mirror (`registry:snapshot` + `registry:ledger`), leader locks and Lua fences, a live-money command stream (`botcmd`), a money idempotency guard (`swap:idem`), a security tombstone (`auth:revoked`), and ~430k small cache/index keys. [Verified]
2. **It is 85% full and growing 0.34 GB/day with no sawtooth since 2026-10-26.** `used_memory` 3.39 GB vs `maxmemory` 3.98 GB at 18:00Z; ~0.59 GB of headroom is ~1.7 days at the 7-day slope. This is the third "full" incident in 18 days (10-11, 10-29, plus 09-28 near miss). The registry mirror is 82% of memory. [Verified; PA-06-01]
3. **When Redis is full, the money idempotency guard silently turns off.** `swap_idempotency::claim` fails open on any Redis error, and `noeviction` makes `SET NX` an error. 9.12 M `-OOM` replies have been served since the last restart (32 days). The per-user bot-event publish script (`USEQ_PUBLISH_SCRIPT`) also aborts when full, so UI bot facts stop (PA-06-17). [Verified in code; PA-06-02]
4. **Redis CPU is not the constraint** (main thread 16.5% of one core; commands 7.6%), **but one script is**: the registry snapshot flush (`EVALSHA`, ~3,700 args, 10–44 ms) is 69% of command CPU and the only thing in the slowlog; each call stalls every pub/sub delivery behind it. [Verified; PA-06-05]
5. **Pub/Sub is used as lossy everywhere it matters and the code mostly knows it** (per-user `useq`, signals `seq`, pulse keyframes, price last-value). Three consumers assume more than Pub/Sub gives (see §6): `wallets:control`/`ops_view:control` (loss = stale membership until reconcile), `bots:events:critical` side-effects (stream fix built but **off** in prod), and `botcmd` (stream without AOF; group created at `$`). [Verified; PA-06-06/07]
6. **No key, channel or hash in the backend carries a chain id.** `git grep -E "ChainId|chain_id|ChainKind"` over `crates/*/src` returns zero files. Keys are bare Solana mints/wallets; `pulse:events` is one fat channel for all tokens. The `price:updates` consumer parses with `Pubkey::from_str`, so an EVM address is dropped there. [Verified; PA-06-09]
7. **Dead and orphan surface:** the global `bots:events` channel has no subscriber (per-user mode on, `BOTS_AGGREGATE_PUBLISH=when_subscribed`); 8 subscribed channels (`pf:state:*`, `pulse:new_listings`, `whale:trades`, `grpc:new_tokens|pump_trades|raydium_pools`, `token:*`) have no publisher in the pinned tree. [Verified for subscribers/no producers in tree; PA-06-11]
8. **Recommendation direction (detail §9):** do not add a broker. Measured load is 10k ops/s, 30 MB/s in, 17 MB/s out, 78 pub/sub clients. Take the registry mirror out of this instance (it is the only reason the instance is full), keep one small Redis for the bus, and move the three durable-money responsibilities to Postgres, as ADR-002 already decided. No data in this audit contradicts ADR-002; it strengthens the case for sequencing the mirror first.

## Scope and method

Questions answered (brief Phase 3): inventory, live state, manifest, client side, guarantees, mixed workload, alternatives. Method: `git grep` over `crates/` at `d0dc05d9a` starting from `crates/st-common/src/redis_keys.rs`; read the producer and consumer code for each important path; `kubectl exec redis-0 -c redis -- redis-cli` limited to the CONVENTIONS §1 verbs (plus `df`/`ls` on `/data`); PromQL via the ops MCP. SCAN sampled **120 iterations x COUNT 1000 = 111,712 keys of 439,296 (25.4%)** at 17:59–18:01Z; per-family counts below are sample counts unless marked "x3.93". MEMORY USAGE with the default sampling of 5 is **wrong for the two big hashes** (see §3.4); I used `SAMPLES 200` for those two keys only.

Not done: `HLEN`/`ZCARD`/`LLEN` (not in the allowed verb list), `MONITOR`, per-channel payload sizing (needs a SUBSCRIBE; not allowed), any write. The `trenchers-ops-ro` MCP failed to connect (401); the `trenchers-ops` MCP worked.

---

## 1. Planes

```mermaid
flowchart LR
  subgraph prod["ns trenchers, one Redis pod redis-0 (dataarm8, same node as st-indexerd)"]
    R[("redis-0\n7.4.11, 3.98 GB cap, noeviction\nAOF off, RDB 900s")]
  end
  IDX[st-indexerd 1 pod]
  API[st-api 2 pods]
  WS[st-ws-server 2 pods]
  BOTD[st-botd 1 pod]
  LABD[st-labd]
  WT[st-wallet-tracker + api]
  OTH[st-ai, st-mcpd, alt-fleetd, rt-canary]
  IDX -->|"HSET/EVALSHA snapshot, PUBLISH pulse/signals/room/price, SET leader"| R
  IDX -->|"XADD signals:frames"| R
  BOTD -->|"SETEX watching x2/bot/5s, PUBLISH bots:events:{user}, EVAL useq"| R
  API -->|"XADD botcmd, SET NX swap:idem, caches, rate limits, PUBLISH fee/tip/chat"| R
  R -->|"SUBSCRIBE (78 pubsub clients)"| WS
  R -->|"XREADGROUP botcmd"| BOTD
  R -->|"SUBSCRIBE signals:trades"| LABD
  R -->|"GET registry:snapshot (marks fallback)"| WT
  R --> OTH
```
Legend: solid = verified from CLIENT LIST (service mapped by pod IP at 18:00Z) and code. Counts: connections per service in §4.

Control plane (leases): `indexer:leader`, `st-api:writers:leader`, `portfolio:pnl:leader`, `deposit:ledger:leader` are live; `walletstream:leader`, `xtracker:leader`, `kolscan:warm:leader`, `callouts:gmgn:leader` were absent at 18:00Z (workloads off or not elected). [Verified, `singles.s1.txt`]

---

## 2. Code inventory

Legend for columns: P = producer, C = consumer, DS = structure, TTL = expiry as coded/observed, **Sem** = delivery semantic the consumer *assumes* (L = tolerates loss, A = assumes no loss, N/A = not delivery). "obs" = observed live 2026-10-29. Evidence is the file listed; line numbers are at `d0dc05d9a`. Key text with `{x}` is a template.

### 2.1 Pub/Sub channels (44 active at s1; 40-41 at s2/s3)

NUMSUB at 18:00Z (per-user channels summarised). Publish rate is from code/Prometheus where available; per-channel rate and bytes are **not measurable read-only** (Redis has no per-channel counter; no per-channel app metric exists, `prom_discover` for `*pubsub*`/`*redis_bridge*`).

| Channel | P | C (NUMSUB) | Payload | Rate | Sem the consumer assumes |
|---|---|---|---|---|---|
| `pulse:events` | indexerd `fanout/redis_bridge.rs:64` (leader-fenced, pipelined batches <=128) | ws-server x2, st-api (price_publisher, exec_context, callouts_live) (6) | `mint\|json`, one fat channel, all kinds | 278/s on 08-31 (`redis-bus-and-edge-architecture`); not re-measured | L. Lightweight deltas + a full `Trade` keyframe every 10 s per mint (`redis_bridge.rs:KEYFRAME_INTERVAL_US`), so a lost delta self-heals in <=10 s. |
| `price:updates` | indexerd (SOL/USD push, `oracle.rs:1778`, carries `expires_at_ms`), st-api `price_publisher.rs:41` per-mint | ws-server, st-api alerts/order_executor/portfolio_pnl (7) | `{mint, price_usd}` | ~170-200/s (08-31) | L. Last value wins; `expires_at_ms` drops stale late deliveries (`st-ws-server/redis_bridge.rs:price_update_from_json`). |
| `room:events` | indexerd `fanout/room_bridge.rs` (fenced) | ws-server, st-api callouts_live (3) | per-mint room frames | 169/s (08-31) | L |
| `room:interest` | st-api/ws-server registry demand -> indexerd | indexerd (1) | which mints a browser watches | n/a | L (re-sent) |
| `board:pulse` | indexerd board plane (`st_indexer_board_redis_publish_total` 18.4/s) | ws-server (2) | board snapshots/ticks | **18.4/s** (prom 10 min, 18:09Z) | L, board has epoch/seq (stream 08). |
| `signals:trades` | indexerd `fanout::signals_bridge` (leader-only, fenced Lua also XADDs `signals:frames`) | st-botd (dispatcher), st-labd (2) | JSON `SignalsEvent` with dense `seq` | ~260/s (XADD rate on mirror, §2.3) | **L by design**: "LOSSY by design ... every reader counts its own holes from `seq`" (`redis_keys.rs:~290-308`). |
| `bots:events:{user}` | st-botd (`events.rs:3891+`), st-api (`botd_control.rs:3117`) via `USEQ_PUBLISH_SCRIPT` (`user_seq.rs`) | ws-server (21 active channels: 17 with 1 sub, 4 with 0 at the second call) | `"<n>\|<json>"` | `bot_events_publish_total{channel="per_user"}` 1,855/s (prom 18:09Z) | L with gap detection: `rt:useq:{user}` counter; reconnecting browser compares `last_useq`; "a number going BACKWARDS = resync". |
| `bots:events:critical` | same producers | st-api side-effect writers (bell/points/PostHog), 2 subs | facts | 38/s (prom) | **A, partly**: bell rows/points/PostHog assume every fact arrives. The fix (`bots:facts` stream, `BOTS_FACTS_STREAM`) is built but **off** in prod (key absent, env unset). Lost facts = lost notification/points (TRE-478). |
| `bots:events` (global) | st-botd/api when subscribed | **none** | n/a | counter shows 1,855/s "aggregate" but channel absent from `PUBSUB CHANNELS` | Dead path: `BOTS_AGGREGATE_PUBLISH=when_subscribed`, `WS_BOT_PER_USER=1`. The counter label counts the decision, not a PUBLISH [Inferred]. |
| `fee:updates`, `tip:updates`, `blockhash:updates` | st-api `fee_calculator.rs:52`, st-api tip mirror, indexerd `chainmeta.rs` (<=1/s) | ws-server (2 each) | scalar `TradingEvent` | ~1/s each | L, last value. HASH/key twin is the authority (`chain:blockhash`, `fee:recommendation`). |
| `chat:events` | st-api `private_chat/events.rs` | st-api x2 pods, + (4) | chat frames | low | L; chat is DB-backed [Inferred]. |
| `x:events`, `x:control` | st-api `xtracker.rs` | st-api, ws-server (2) | X tracker | low | L |
| `wallets:control` | st-api wallet_stream, copytrade, indexerd (`st-indexerd.rs:31385`) | indexerd, st-api, wallet-tracker (2 at 18:00Z) | wallet membership commands | low | **A (partial)**: membership add/remove; a lost message leaves stale tracked-wallet set until a reconcile. Reconcile exists for ws side (`redis_bridge.rs:402 "RECONCILIATION SWEEP"`); not traced for tracker [Hypothesis]. |
| `ops_view:control` | st-api `ops_view.rs` | ws-server (2) | ops view flag | rare | L with reconcile sweep (`redis_bridge.rs:397-402`). |
| `config:invalidate:*` (pattern) | st-api `routes/admin.rs:434` | `st-db::live_config` (psubscribe) | cache bust | rare | L; TTL refresh heals. |
| `grpc:wallet:{w}` (pattern `grpc:wallet:*`) | st-wallet-tracker compat publish (16/s `wt_compat_published_total`) | st-api x2 (meta consumer + tracker), copytrade, wallet-tracker parity, ws-server x2 | wallet tx frames | 16/s | L; backfills (`tracker:bf:*`) exist. |
| `wt:activity:*`, `grpc:botwallet:*` | wallet-tracker | ws-server/api | UI frames | low | L |
| `pf:state:{new,final_stretch,migrated}`, `pulse:new_listings`, `whale:trades`, `grpc:new_tokens`, `grpc:pump_trades`, `grpc:raydium_pools`, `token:*` | **no producer in the pinned tree** (indexerd header `st-indexerd.rs:16` states "no legacy `pf:state:*`") | ws-server (2 each), botd/sniper (`grpc:new_tokens`: 5 subs) | legacy | unknown, likely 0 | Orphan subscriptions. [Inferred: grep shows consumers only] |

Patterns (4 distinct, `PUBSUB NUMPAT`=4): `grpc:wallet:*`, `config:invalidate:*`, `token:*`, and one more per-service pattern I could not isolate (CLIENT LIST shows `psub=` counts only). Each PUBLISH is matched against every client pattern; with 4 patterns and ~3.6k PUBLISH/s this is cheap (publish costs 1.9 us/call, §3.5).

### 2.2 Persistent maps (HASH/ZSET/LIST/SET) with no TTL

| Key | DS | P | C | Size (obs) | Notes |
|---|---|---|---|---|---|
| `registry:snapshot` | HASH, field = mint, value = gzip JSON `TokenStateSnapshot` | indexerd `persistence/snapshot.rs:69`, 1 s tick, 2,000-field chunks, hourly full anti-entropy (`DEFAULT_SNAPSHOT_REWRITE_EVERY_TICKS` 3600) via Lua fenced on `indexer:leader` | indexerd boot hydrate; st-api `wallet_scan.rs:39`; wallet-tracker `marks_redis.rs:63` | **1.085 GB** (`MEMORY USAGE ... SAMPLES 200`, 3 runs) | Sem: rebuildable, but prod boot hydrates from it; corrupted by 08-11 incident. |
| `registry:ledger` | HASH, field = mint, value = holder-ledger book | indexerd, dirty books every 20 ticks, full pass hourly | indexerd boot | **1.681 GB** (SAMPLES 200); default estimate says 0.38 GB, 4.4x low | |
| `registry:meta`, `registry:cpmm_watch` (193 KB), `registry:closed_mints` | HASH/HASH/SET | indexerd | indexerd | tiny | |
| `pumpswap:pools` 42 MB, `pumpswap:pools:rank` 32 MB, `meteora:pools` 69 MB, `meteora:pools:rank` 38 MB | HASH mint -> pool | indexerd `pool_book.rs` (rank-conditional Lua) | st-engine direct routers (HGET, validated on-chain: `redis_keys.rs:32-60`) | 181 MB total | Hint only; wrong entry declines to Jupiter, cannot mis-route. Bare mint key. |
| `bridge:pools` | HASH | planned | st-engine paired router | **absent** | |
| `dbc:curve_params` (+`:v2` 13.5 MB, `:v3` 27.7 MB), `pool_fee:v1` 10 MB, `pool_tvl:v1:{pool}` | HASH / string TTL ~5 d | indexerd | indexerd/engine | ~58 MB | three generations of curve params left in place |
| `alt:fleet:{registry,tables,tier,born,closing,pending,pending:hot,pending:pinned,demand:{hour}}` | HASH/LIST | alt-fleetd + all trading procs (`redis_keys.rs:133-225`) | same | 0.6 MB + lists 0.9 MB | pending lists capped 20,000 / 2,000 |
| `kols:pnl:{v2,v3}:day:{n}`, `:fr:`, `:rev:`, `kols:leaderboard:{daily,monthly}` | string | st-api `providers/kol_leaderboard.rs`, `kolscan.rs` | st-api | **0.6-1.6 MB each, ~100 keys, est 125 MB** (x3.93) | TTL 11-31 d |
| `leaderboard:{daily,weekly,monthly,alltime}:*`, `leaderboard:manual:*`, `leaderboard:bots:*` | ZSET | st-gamification `leaderboard.rs:87-93` | st-api | tiny | sole copy? [Unknown], ADR-002 says sole-copy leaderboards |
| `ath_candle_floor:{pending,backfill_v1_done}`, `heal:{id}:*`, `backfill7d:*`, `candle_backfill:*`, `st:indexer:ath_*` | string/HASH, no TTL | indexerd one-shot jobs | indexerd | tiny | cursors with no TTL; **sole copy** of job progress (ADR-002) |
| `wallet:created:{creator}` | ZSET member=mint score=time, listpack, 168 B | indexerd `fanout/wallet_index.rs:226` (bounded `MAX_MINTS_PER_WALLET`, `INDEX_TTL`); st-api `pumpportal_subs.rs:674` legacy writer | st-api `routes/wallets.rs:721` (no CH fallback) | **108,758 of 111,712 sampled keys = 97.4%** of the key count (~427k keys, ~72 MB) | TTL 4 d to 24 d |

### 2.3 Streams and consumer groups

| Stream | P | C / group | Len / memory (obs 18:00Z) | Semantic |
|---|---|---|---|---|
| `signals:frames` | indexerd fenced script (XADD with id = `<seq>-0`, `MAXLEN ~`) | st-labd, **no consumer group** (`XINFO` groups=0); contract is XRANGE by seq + ack-by-trim | **30,000 entries, 168.7 MB (187 MB per MEMORY USAGE), 5.6 KB/entry**; first/last `published_ms` 114.7 s apart => ~261 entries/s => **retention ~115 s**. `entries-added` 529,678,041 | A for the lab only; if st-labd is down > ~2 min, frames are gone. Lab-only data. |
| `botcmd:us-east` | st-api `botd_control.rs:968` XADD `MAXLEN ~10000` (best-effort; "reconcile heals") | st-botd `control.rs:933-1060`, group `botd`, 1 consumer, XAUTOCLAIM min-idle then XREADGROUP `>`; XACK on Ok **or** Err (locked policy) | length 10,002, 6.8 MB, **2,270 entries/day**, lag 0, pending 0, group `entries-read` 58,721 | A for `open_position`/`close_position`/`spawn`/`stop`; group is created at `$` (`control.rs:ensure_group`), so after Redis data loss it restarts at the head and anything unconsumed is dropped. DB reconcile is the backstop. |
| `bots:facts` (+`bots:facts:tok:{id}`, `bots:facts:dead`) | st-botd and st-api via `FACT_APPEND_SCRIPT` | st-api `facts_stream.rs` group, PEL reclaim `claim_min_idle_ms`, dead-letter | **absent** (flags `BOTS_FACTS_STREAM` unset in `apps/st-api.yaml`, `apps/st-botd.yaml`) | Would be A; not running. |
| `bots:candidate_log` | none (RETIRED) | none | absent | |

PEL reclaim is only exercised for `botcmd` today (`XAUTOCLAIM`, pending 0 now). `BUSYGROUP` appeared 70 times in `errorstat` over the pod life, consistent with group re-ensure on each botd/api reconnect.

### 2.4 Locks, leases, fences

| Key | Holder | TTL / refresh | Fence |
|---|---|---|---|
| `indexer:leader` | st-indexerd (`leader.rs`) | 30 s TTL, 5 s refresh, `SET NX PX`; handover record `indexer:handover` and `indexer:cutover` (absent now) | Every `registry:*` write, `signals`/`pulse`/`room` publish is a Lua `GET indexer:leader == instance_id` fused with the write (`leader.rs:33-43`). Epoch minted from a Postgres sequence (`indexer_leader_epoch`), not Redis `INCR`. **Fence needs the lock key and the data on the same Redis**, which is the main reason the mirror cannot simply be moved without redesign. |
| `st-api:writers:leader` | st-api (`leader.rs`) | ~11 s ttl obs | read inside the facts append script |
| `portfolio:pnl:leader`, `deposit:ledger:leader` (ttl 1000 s), `walletstream:leader`, `xtracker:leader`, `kolscan:warm:leader`, `callouts:gmgn:leader` | st-api singletons | per file | none beyond the lock |
| `candle_backfill:run`, `candle_pool:replay_fence:{day}` | indexerd | job lease | |
| `coord:adm:{mint}`, `coord:closed:{mint}`, `coord:forced:{mint}` | st-sniper `coordinator.rs:854` | `admission_ttl` 45 s | per-mint double-buy guard; **fails closed** (`Unverified`, TRE-5997) |
| `swap:idem:{user}:{key}` | st-api `swap_idempotency.rs:197` | `SET NX EX 900` | **fails open** (below) |
| `swap:intent:{user}:{intent}`, `swap:intent:lock:*`, `swap:settling:*`, `swap:intent:open`, `swap:settling_index` | st-api `client_signing.rs:1473-1509` | short | prepared-swap sole copy (ADR-002) |
| `deletion:fence:{user}`, `swap:live:{user}:{id}` | account deletion | short | |
| `rt:presence:{users,ws_heartbeat,ws_pods}` | ws-server | 111/51/711 s ttl obs | gates botd per-user publish (`BOTS_PRESENCE_GATE=1`) |

### 2.5 Caches, per-user state, rate limits

| Family | P/C | TTL | Fill path / notes |
|---|---|---|---|
| `botd:watching:{bot}` + `botd:watching_doc:{bot}` | st-botd `status.rs:300-350` writes both in one MULTI every 5 s for every bot with candidates; st-api reads | **EX 15 s** (obs ttl 10-11) | ~**1.6k live keys** (sample 271 doc + 135 legacy, x3.93), **mean 37.5 KB (doc) and 73.6 KB (legacy)**, max 164 KB; est **80 MB live, ~16 MB/s of ingress** (`evidence/botd_watching_sizes.s1.txt`) [Inferred rate: 340 SETEX/s matches 1.6k keys / 5 s]. This is **~53% of the 30.2 MB/s input**. |
| `botd:status:{region}` | botd 2 s heartbeat | EX 10 (obs 120) | 164 KB |
| `rt:useq:{user}`, `rt:useq:tok:{token}` | botd, api via script | counter TTL ~30 d, token short | 88 B each, 194+290 in sample |
| `das:hit:{mint}`, `das:miss:{mint}` | st-api `das_enricher.rs:737-754`, `das_hit.rs`, `das_verdict.rs` | 25 k-480 k s | DAS metadata cache; negative cache 686 keys in sample |
| `supply:{mint}` `supply_cache.rs:54`, `tokens:meta:{mint}`, `tokens:vol:*`, `tokens:txs:*`, `tokens:watchlist_count:{mint}`, `security:full:v{n}:{mint}` (st-analysis) | st-api | 1-60 min | read-through; fill = RPC/DB |
| `chain:sol:{wallet}`, `chain:spl:{wallet}`, `chain:spl:gen:{wallet}` | st-api `wallet_chain_cache.rs:72-93` | secs-min (obs 4-55 s) | on-chain balance cache. **"chain:" here means the blockchain, not a chain id.** |
| `chain:blockhash` HASH | indexerd `chainmeta.rs:68`, consumed by st-solana `BlockhashProvider` | 30 s (obs) | authority for swaps; `blockhash:updates` is the push twin |
| `price:SOL_USD` (ttl 29), `fee:recommendation` (5 s), `ops_view:enabled` (59 s) | indexerd / st-api | | scalar |
| `cache:{prefix}:{key}` | `st-cache` generic read-through | per cache | **no `cache:*` key seen in the 25% sample**; crate may be unused in prod [Inferred] |
| `trackers:*`, `tracker:bf:{user}:{wallet}`, `tracker:wspub:{wallet}:{sig}:{user}`, `wt:recon:*`, `wt:prewarm:*`, `wt:warm:*` | st-api trackers/wallet ledger | 5 h-3 d | per-user scan/backfill throttles |
| `rl:user:{user}:{suffix}`, `alert:rl:*`, `authip:*`, `authuser:*`, `refreship:*`, `pubip:*`, `mcp:stepup:rl:*`, `sell_init:inflight:*`, `spend:user:*`, `ai:*` | st-api `rate_limit.rs:306-357` etc. | secs-days | Rate limiter "fail open" for non-money groups (`rate_limit.rs:135`); money-route groups refuse. |
| `mcp:idem:*`, `mcp:gw:{seq,issued}:*`, `mcpip:*`, `revoked_tokens:*`, `mcp_approval:*` | st-api mcp | hours-days | MCP gateway idempotency + OAuth state |
| `auth:revoked:{user}` | st-api deletion commit (`account_state.rs:80`) | covers all pre-deletion tokens | **security tombstone read by ws-server at upgrade**; no key present in sample |
| `privy:session:first-seen:did:privy:*` | st-api auth | ~60-85 d TTL | 136 B each, 340 in sample (~1.3k total) |
| `bots:events:rcv:{notifications,posthog,gamification}:{hex}` | `trade_fact_receipts.rs:136` | | dedupe receipts for side effects |
| `portfolio:active` ZSET, `portfolio:pnl:{leader,dirty,dirty:z}`, `portfolio:snapshot:basis:*`, `portfolio:{swaphist,transfers,transfers:v2}:{wallet}` | st-api | | |
| `walletfree/walletinflight/walletseq/walletfloor:{user}` | st-sniper `RedisWalletLedger` | none | **no key seen live**; backend choice made at `bot_engine.rs:5037`, not traced [Unknown] |

Totals and the other ~120 minor families are enumerated by the SCAN sample in `evidence/06-redis/keyfamilies.s1.txt` (58 normalised families in the sample, 430 raw patterns before normalisation).

---

## 3. Live state (2026-10-29)

Raw: `evidence/06-redis/s{1,2,3}.*`. Windows: s1 17:59:38Z, s2 18:06:17Z (+399 s), s3 18:11:36Z (+718 s). The platform was in an incident window (README: 79 alerts, `StApiErrors` from 17:40Z); Redis itself looked normal (no errors in the window, `total_error_replies` +0).

### 3.1 Server, persistence, config

| Item | Value | Evidence |
|---|---|---|
| Version / mode | Redis 7.4.11, standalone, `role:master`, 0 replicas, `io_threads_active:0`, jemalloc 5.3.0 | `s1.info.txt` |
| Uptime | 2,753,326 s = 31.9 d (last restart 2026-09-27 21:10Z, OOMKill) | `s1.info.txt`, pod `restarts 1 (31d ago)` |
| Image tag | `redis:7-alpine` (floating tag, not pinned) | `k8s/frankfurt/data/redis.yaml` |
| `maxmemory` | 3,984,588,800 (3800mb); policy `noeviction`; `maxmemory-clients 0` | `s1.config.txt`, `config_extra.txt` |
| Persistence | `appendonly no`; `save 900 1`; `stop-writes-on-bgsave-error yes`; RDB 2.74 GB on an 8 Gi PVC (7.8 GiB, 47% used) | `pvc.txt` |
| Stale file on PVC | `temp-233998.rdb` 1.14 GB dated 2026-09-27 21:10Z (killed BGSAVE), still present | `pvc.txt` |
| Output buffer limits | normal 0 0 0; replica 256mb 64mb 60; **pubsub 32mb 8mb 60** | `s1.config.txt` |
| `timeout` / `tcp-keepalive` / `maxclients` | 0 (idle clients never reaped) / 300 / 10000 | `s1.config.txt` |
| `latency-monitor-threshold` | 0 (so `LATENCY LATEST` is empty and cannot be used) | `config_extra.txt`, `s1.latency.txt` |
| `slowlog-log-slower-than` | 10000 us, `slowlog-max-len` 128 | `s1.config.txt` |
| Auth | `PING` and `CLIENT LIST` work with no password; all clients `user=default` | `s1.clients.txt` |
| Replica / Sentinel | none deployed; `redis-replica.yaml` / ACL branch from `redis-ha-auth-hardening` **not applied** (only `redis-0` exists; manifest has no `--aclfile`) | `kubectl get pods`, manifest |

### 3.2 Load (rates over s1->s3, 718 s, and the 10-minute Prometheus rates)

| Metric | Value | Source |
|---|---|---|
| Commands | 9,852/s (s1->s3); 10,262/s (s1->s2); instantaneous 7.7k-16.5k | INFO |
| Net input | **30.2 MB/s** (2.6 TB/day); Prometheus 10-min mean 30.4 MB/s | INFO delta; `rate(redis_net_input_bytes_total[10m])` |
| Net output | **17.2 MB/s** (1.5 TB/day); Prometheus 17.9 MB/s | same |
| Main-thread CPU | **0.165 core** (16.5%) over 10 min; lifetime average 15.5% | `redis_cpu_*_main_thread_seconds_total`; INFO |
| Command time | 75.9 ms of command execution per second (7.6% of a core); event loop total 94-194 us/cycle => ~54% of loop time is network read/write, not commands | `s1->s3 cmdstats`, `eventloop_duration_*` |
| Keyspace hit ratio | 700.9 hits/s vs 6.2 misses/s (99.1%) | INFO delta |
| Expiry | 19-29 keys/s expired; 29.9 M expired since start; `evicted_keys 0` | INFO |
| New connections | 0.8-2.3/s (306 in 6.6 min): churn is real, mostly short-lived per-request connections [Inferred] | INFO delta |

Command mix (s1->s3, per second): `publish` 3,632; `hset` 3,565; `get` 679; **`evalsha` 664 at 78.5 us = 68.6% of command CPU**; `setex` 337; `xadd` 259; `multi`/`exec` 222; `time` 161; `del` 105. Prometheus 10-min rates at 18:03Z were higher on publish/hset (5,926 / 5,286 per s), i.e. ±40% variation across minutes. Lifetime counters: 24.0 B commands, `publish` 7.5 B, `hset` 9.46 B, `evalsha` 1.9 B (65 us mean), `hkeys` 1,295 calls at **166.7 ms each**, `hscan` 85.6 k at 1.64 ms, `hgetall` 578 k at 0.42 ms (`evidence/s1.cmdstats.txt`).

What drives the bytes (inferred from rates x sizes; no per-key traffic counter exists):
- `botd:watching*` writes: ~16 MB/s (above) = 53% of input.
- `hset` 3.6k/s: the registry snapshot dirty-card flush at ~1.8 KB/field (`DEFAULT_SNAPSHOT_CHUNK_FIELDS` 2000) ~6 MB/s [Inferred]; the hourly full pass rewrites ~600k cards (~1.1 GB) in 2,000-field chunks.
- `xadd` 259/s x 5.6 KB (`signals:frames`) = 1.5 MB/s.
- Output 17 MB/s: 6-7 subscribers of `pulse:events`/`price:updates` plus 21 per-user channels; 08-31 measured 3.6x amplification, now 0.57x (input exceeds output because the watching writes are write-only).

Change since `redis-bus-and-edge-architecture` (2026-08-31: 0.104 core, 6,638 cmd/s, 22 MB/s in, 79.5 MB/s out, 113 clients): commands +48%, input +37%, **output -78%** (per-user channels live), CPU +60% (0.104 -> 0.165 core), clients 113 -> 126. The per-user bot channel change did what it promised.

### 3.3 Clients (CLIENT LIST, pod IP -> service)

| Service | Conns | Pub/sub conns | Channels / patterns | Notes |
|---|---|---|---|---|
| st-ws-server (2 pods) | 42 | 40 | 53-55 subs, 4 psubs | ~20 conns/pod: one dedicated connection per subscription group; `exists`/`exec` for presence |
| st-api (2 pods) | 30 | 26 | 19 subs, 7 psubs | |
| st-indexerd | 30 | 2 | 2 subs | 10 connections whose last command is `EVALSHA` (fenced publishers/flush), 3 `ltrim`, 1 `blpop` (alt-fleet), 1 blocked |
| st-botd | 7 | 5 | 3 subs, 2 psubs | 1 blocked in `XREADGROUP` |
| st-wallet-tracker (+api) | 6 + 2 | 3 | 1 sub, 2 psubs | |
| st-labd, rt-canary | 1 + 1 | 1 + 1 | 1 sub each | |
| st-ai, mcpd x2, alt-fleetd | 1 / 2 / 1 | 0 | | |
| redis-exporter | 2 (127.0.0.1) | | | `scan`, `client list` |
| **Total** | **125-126** | **78** | | `blocked_clients 2`, `maxclients 10000` |

- `omem` = 0 and `qbuf` = 0 on every client at all three snapshots; `client_recent_max_output_buffer` 20 KB at the three snapshots.
- **No client sets a name** (`name=` empty on all 125 lines): attribution needs pod IPs. [Verified] PA-06-13.
- Prometheus `redis_client_recent_max_output_buffer_bytes{ns=trenchers}`: max of the daily peaks: **27.3 MB** (24-48 h ago), 19.1 MB (3-4 d), 22.4 MB (5-6 d); last 24 h <=0.12 MB. The pub/sub hard limit is 32 MiB (33.55 MB), soft 8 MiB for 60 s. `redis_client_output_buffer_limit_disconnections_total` = 0 for the lifetime of the process. So a client buffer has reached **81% of the hard limit** in the last week without a disconnect. [Verified; PA-06-08]

### 3.4 Memory

| Item | Value |
|---|---|
| `used_memory` | 3,394,994,376 B (3.16 GiB) at s1; 3,398,237,856 at s3 |
| Peak since start | 3,990,478,752 B, **above `maxmemory`** (3,984,588,800): the cap was hit (10-29 ~11:13Z) |
| RSS / fragmentation | 3.67-3.70 GB; ratio 1.08-1.09; allocator frag 225 MB |
| Dataset / overhead | dataset 98.9%; overhead 39 MB (hashtable 21.7 MB + expires 14.7 MB + LUT 8.4 MB); clients 1.9-2.1 MB; no replication backlog |
| Keys | 439,296 (s1) -> 433,636 (s2) -> 438,384 (s3); 439,258 have an expiry; `avg_ttl` 13.4 d |
| COW at last fork | 349 MB (s1) -> **685 MB** (s3); 7-day max **1.45 GB**; fork stall `latest_fork_usec` 112-114 ms |
| RDB saves | 2,992 in 31.9 d = 94/day (every 15 min, because `rdb_changes_since_last_save` is always >0); last BGSAVE took 19 s (s1) -> **41 s** (s3) |
| Container | limit 6656Mi, request 2816Mi; cpu limit 1500m |

**Week series** (`redis_memory_used_bytes`, 6-hourly, GB): 10-22 2.36 | 10-25 00Z 2.54 | 10-26 00Z 2.29 | 10-27 00Z 2.57 | 10-28 00Z 2.94 | 10-29 00Z 3.24 | 10-29 18Z 3.39. Through 10-26 the series is a sawtooth (daily low ~2.2 GB at indexer restart); from 10-26 18Z it is monotonic at **~+0.34 GB/day**. Headroom to the cap: 3.985 - 3.395 = 0.59 GB => ~1.7 days (about 10-31 08Z). The same slope was recorded in the manifest comment (300-400 MB/day). [Verified, Prometheus]

**Where the memory is** (needs care: default `MEMORY USAGE` samples 5 fields and is wrong for 600k-field hashes of unequal size; `SAMPLES 200` run 3x gave stable results, `evidence/memusage_estimator_spread.txt`):

| Key / family | Bytes | Share of 3.39 GB |
|---|---|---|
| `registry:ledger` | **1.681 GB** (default estimate 0.380 GB) | 49.5% |
| `registry:snapshot` | **1.085 GB** (default estimate 1.096 GB) | 32.0% |
| `signals:frames` | 0.187 GB | 5.5% |
| `meteora:pools(+rank)` + `pumpswap:pools(+rank)` | 0.181 GB | 5.3% |
| `kols:pnl:*` (~100 keys, 0.6-1.6 MB) | ~0.125 GB (x3.93) | 3.7% |
| `botd:watching*` (~1.6k keys) | ~0.080 GB (x3.93) | 2.4% |
| `wallet:created:*` (~427k x 168 B) | ~0.072 GB | 2.1% |
| `dbc:curve_params*`, `pool_fee:v1` | ~0.058 GB | 1.7% |
| Everything else | <0.02 GB | <1% |
| **Sum** | **~3.49 GB** (vs 3.39 used: within estimator error) | |

**The two registry hashes are 81.5% of memory.** The 10-12 note quoted ledger ~1.15 GB and snapshot ~1.0 GB but not the estimator used, so I do not claim a growth rate from those two numbers. The reply to "why is it still growing at 600k cards" is per-card bytes (fix-02, manifest comment); the live ratio is snapshot 1.085 GB / ~600k = ~1.8 KB, ledger 1.68 GB / ~600k = ~2.8 KB per card (card count ~590k on 10-29 11:13Z per memory). The 10-12 breakdown (snapshot 1.0 GB / 553k, ledger 1.15 GB / 526k fields) is the only prior field-count we can cite; I did not run HLEN (not in the allowed verbs).

PVC math: dump 2.74 GB + stale temp 1.14 GB + a new temp during BGSAVE (~2.74 GB) = 6.6 GB of 7.8 GiB (8.4 GB). At the cap the dump would be ~3.2 GB, so 2x3.2 + 1.14 = 7.5 GB: still fits with ~0.9 GB spare. Deleting the stale file adds 1.14 GB. [Inferred from sizes; PA-06-12]

### 3.5 Slow commands, blocking and latency

- `SLOWLOG GET 128` at 18:07:58Z: the ring (128 entries) spans 18:05:24-18:07:58Z = 154 s => **0.83 slow commands/s**. **All 128 are `EVALSHA`** with `KEYS = indexer:leader, registry:snapshot` and ~3,700 args (the 2,000-field snapshot chunk flush): duration min 10.2 ms, median 11.7 ms, max **44.3 ms**. No other command exceeded 10 ms in the window. [Verified]
- Estimated time blocked by this one script: 0.83/s x 11.7 ms ~ **1% of wall clock**, in 10-44 ms stalls during which no PUBLISH fan-out, no `SET` leader refresh and no `GET` runs.
- Periodic larger stalls (lifetime counters): `HKEYS` 166.7 ms x 1,295 calls (hourly anti-entropy `HKEYS` on the two 600k-field hashes: ~2 per hour), BGSAVE fork 112-114 ms every 15 min (94/day).
- `LATENCY LATEST` is empty because the monitor is disabled; `redis_commands_latencies_usec_*` histograms exist in Prometheus but I did not query them.
- Blocked clients: 2 (`XREADGROUP` in botd, `BLPOP` alt-fleet in indexerd); both healthy.

### 3.6 Errors

`errorstat` since start (31.9 d): `OOM` **9,123,611**; `EXECABORT` 3,160,672 (MULTI failed on OOM); `LOADING` 3,054 (RDB load at boot); `BUSYGROUP` 70; `NOSCRIPT` 49; `ERR` 73; `WRONGTYPE` 7. Rejected calls last 7 d (`increase(redis_commands_rejected_calls_total[7d])`): `setex` 1,037, `xadd` 182, `set` 18, `hset` 17, `zincrby` 16 (all else 0): that is the 2026-10-29 11:13Z window; the 9.1 M figure is the 10-11/12 window (9.1 M per memory). Prometheus `increase(redis_errors_total[24h])` = 2,004. [Verified]

### 3.7 Streams and channels live

See §2.1 and §2.3. `PUBSUB NUMSUB` (18:00Z): `price:updates` 7, `pulse:events` 6, `grpc:new_tokens` 5, `chat:events` 4, `room:events` 3, `grpc:pump_trades` 3, `room:interest` 1, and 2 for each of 16 others; per-user channels 21 (17 with 1 sub, 4 with 0 at the second call); **no subscriber on `bots:events`**. `ws_redis_sub_reconnects_total` over 7 days: **0 for every channel on the pods that exist today**; `frames_redis_reconnects_total` 0. So no pub/sub reconnect (hence no gap) occurred in the last week on ws-server's side. [Verified]

---

## 4. Manifest and incidents

`k8s/frankfurt/data/redis.yaml @ d0dc05d9a`: StatefulSet `redis`, 1 replica, `updateStrategy OnDelete`, nodeSelector `agentpool: dataarm8` (single node shared with st-indexerd), image `redis:7-alpine`, args `--appendonly no --save "900 1" --maxmemory 3800mb --maxmemory-policy noeviction`; requests 250m / 2816Mi, limits 1500m / 6656Mi; PVC `managed-premium` 8Gi; `safe-to-evict: false`; probes `redis-cli ping` (readiness 5 s, liveness 10 s x5); `redis-exporter:v1.86.0` sidecar. The comment block records the sizing history: 900mb (07-10) -> 1500mb (07-31) -> 2000mb (08-11) -> 2600mb (09-29, F-148) -> 3300mb (10-12) -> **3800mb (10-29)**. The live StatefulSet carries 3800mb/6656Mi/2816Mi/OnDelete (applied 11:33Z per memory) but **the pod has not restarted since 09-27** (old revision hash), so the running process has `maxmemory` set by `CONFIG SET`, and the next `delete pod` loads a 2.74 GB RDB into the 3800mb cap. Memory ratio rule: limit/maxmemory = 6656/3800 = 1.75 >= 1.7 (alert-enforced).

Three "Redis full" events, all the same mechanism, and what is new:

| Date | Cap | What happened | Source |
|---|---|---|---|
| 2026-08-11 | 1500mb | `-OOM` x98 on snapshot flush; mass eviction HDEL'd mints from a hash that no longer held their state; corruption durable | manifest comment |
| 2026-09-27/28 | 2000mb | 97.7%; OOMKilled 09-27 21:10Z mid-BGSAVE (stale `temp-233998.rdb`); fix-02 opened | fix-02, memory |
| 2026-10-11/12 | 2600mb | 100% from 21:00Z; **SUBSCRIBE refused**, new ws-server pod never got `board:pulse`, deploy timed out; 9.1 M `-OOM` | memory `redis-registry-snapshot-full-deadlock` |
| 2026-10-29 | 3300mb | 100% from ~11:13Z; setex/xadd/exec/evalsha rejected (~1,000 in 30 min); botd status, st-api fee/chain cache writes, snapshot flush failed; flush failure re-armed the HDEL drain deadlock | same; Prometheus 7-day rejected counters |

What changed since fix-02 (2026-09-29): steps 1-2 landed (raises, HDEL drain even when HSET fails). **Steps 3-4 (mirror less; isolate the mirror in its own Redis) did not.** Growth continues: total used 2.29 GB (10-26 00Z) -> 3.39 GB (10-29 18Z). TRE-5451/TRE-4047 (cold prune / byte budget) are still the open fixes.

Capacity of the instance as a whole: 3.8 GB cap today; the single node `dataarm8` has 31.3 GiB allocatable and ~19.4 GiB requested, st-indexerd (13.8 GiB x2 with surge) shares it (manifest comment on request 2816Mi), so Redis cannot grow past ~4.5 GB on this node without breaking indexer rollouts. [Verified in manifest]

---

## 5. Client side

### 5.1 Connection model

- Library: `redis` crate **0.27.6** (`Cargo.lock`). All request/response traffic goes through one `ConnectionManager` per process (multiplexed, auto-reconnect), cloned freely: `st-api/src/main.rs:323-324`, `st-db/src/redis_kv.rs:60`, `st-ws-server/src/main.rs:225`, `st-sniper/src/coordinator.rs:1670`. **There is no connection pool** (no deadpool/bb8): a "pool size" per service is 1 multiplexed command connection plus N dedicated pub/sub connections plus a handful of ad-hoc `Client::open(...).get_multiplexed_async_connection()` publishers (price_publisher, private_chat events, ws-server redis_bridge:2869). Totals in §3.3.
- `ConnectionManager` defaults in 0.27.6 (read from `~/.cargo/registry/.../redis-0.27.6/src/aio/connection_manager.rs:70-74`): retry exponent base 2, factor 100 ms, **6 retries**, **`response_timeout = None`, `connection_timeout = None`**. No call site uses `ConnectionManagerConfig` (grep returned none), so **a command to a hung Redis has no client-side timeout unless the caller wraps one**. Some do (`oracle.rs:1888` publish budget, `oracle.rs:2181` write budget "SET exceeded its 500ms write budget"); `swap_idempotency::claim` does not. This is the mechanism behind the 08-30 note: after a pod IP change the indexer wrote to the dead IP for ~3 min (TCP retransmit) with no RST. [Verified for defaults; Inferred for impact; PA-06-14]
- Two different `RedisSubscriber` implementations exist: `st-bus/src/fanout.rs:121-250` opens a pub/sub connection and spawns a task that **ends** when the stream ends (no reconnect inside the helper); every consumer that matters wraps it in its own loop. `st-ws-server/src/redis_bridge.rs` has a capped-exponential reconnect loop per channel (`RECONNECT_MIN` -> `RECONNECT_MAX`=30 s, `next_backoff`), counts `ws_redis_sub_reconnects_total`, and a reconcile sweep for `ops_view:control` (lines 397-402). Not every other consumer was traced (alerts.rs:298, order_executor.rs:513, portfolio_pnl.rs:949, xtracker.rs:231/271, wallet_stream.rs:226 each open their own client): whether each re-subscribes after a drop is **[Unknown]**; reading each loop would settle it.

### 5.2 What a reconnect loses

Pub/Sub has no replay. A subscriber that reconnects after a restart or blip misses everything published between the drop and the completed SUBSCRIBE (plus up to 30 s of backoff). The measured reconnect count on ws-server is 0 in 7 days, so this is latent, not active, but the next Redis restart will cause it for every channel at once (RDB reload: `LOADING` was served 3,054 times at last boot, 09-27).

Per-channel recovery on reconnect (what is missed and how it is healed): `pulse:events` <=10 s of deltas until next keyframe; `price:updates`/`fee`/`tip`/`blockhash` next tick; `bots:events:{user}` hole in `useq` => browser resync via `GET rt:useq:{user}` (**but a Redis restart resets the counter to 1, which readers treat as "resync"**); `signals:trades` readers count `seq` holes (botd, labd) and continue; `bots:events:critical` facts lost; `wallets:control` lost until reconcile; `board:pulse` snapshot on resubscribe (stream 08).

### 5.3 Client output buffer growth

- Redis side: pub/sub buffer limit 32 MiB hard / 8 MiB for 60 s, enforced; disconnections so far 0. A slow subscriber is therefore **disconnected at 32 MiB**, not allowed to grow Redis memory unbounded (`maxmemory-clients 0` but normal clients 0 0 0 = unlimited for non-pubsub clients, e.g. `MULTI` replies; irrelevant at current sizes).
- Client side: the real risk was and is the **unbounded in-process channel** in redis-rs (`aio/pubsub.rs`, `unbounded_channel`, memory `st-api-oom-redis-pubsub-leak`, jemalloc-profiled 2026-07): a consumer slower than the publish rate grows heap without bound and Redis never sees it. Today the biggest per-process fan-in is ws-server: ~20 subscriptions per pod at up to ~6k msg/s total across channels, and st-api's `alerts.rs` loop was the offender. The 27.3 MB peak above, with no disconnect, shows the Redis-side buffer got close to the limit once in a week without a recorded cause. Whether st-api or ws-server still has an unbounded consumer on a hot channel today was not re-profiled: **[Unknown]**; settle with `process_resident_memory_bytes` slope per pod during a high-publish minute, or a jemalloc heap diff as in the July runbook.
- Fix status of the July issue: not re-verified against current `alerts.rs`; the July note says alerts table was empty in prod and loop did 2 SELECTs per message. Not checked at `d0dc05d9a`.

### 5.4 Unbounded-queue amplifiers specific to Redis

- ws-server: one `broadcast` channel fed by all Redis bridges; lag handling belongs to stream 08.
- Per-user fan-in: each WS pod subscribes to `bots:events:{user}` per connected user (21 channels today); the registry is bounded by connected users, not by total users. A deploy that restarts both ws-server pods re-subscribes every user at once; SUBSCRIBE is O(1) each.

---

## 6. Guarantees document (what this Redis does and does not guarantee)

Definition of the deployment: single process; `appendonly no`; `save 900 1`; no replica; `noeviction`; `stop-writes-on-bgsave-error yes`; no auth; pod `OnDelete`, `safe-to-evict false`; PVC LRS 8 Gi.

| Guarantee | Holds? | Reason |
|---|---|---|
| Durability of any write | **No.** Up to the last 15 minutes lost on process crash/OOMKill (RDB at 900 s); everything lost if the PVC is lost. Planned restart with `redis-cli SAVE` first loses nothing (documented in the manifest, not enforced). | AOF off, RDB only. Last good dump `2026-10-29 18:10Z`. |
| Durability of `botcmd` and its group position | No (same). Group created at `$`. | `control.rs:ensure_group` |
| Atomic multi-key operations | Yes inside one instance (MULTI/Lua). This is what the leader fence uses. | |
| Mutual exclusion (leader lock) | **Weak.** One Redis, no replica, so no split brain from failover, but restart wipes locks (up to a 30 s TTL race) and a stalled Redis (44 ms scripts, 112 ms forks, 167 ms HKEYS) delays refreshes. Safety comes from the Lua `GET==id` fence + Postgres epoch, not from the lock. | `leader.rs:17-64` |
| Pub/Sub delivery | **At-most-once, no replay, no ordering across channels.** Subscriber disconnect (restart, 32 MiB limit, Redis restart) drops messages. Within one channel and one publisher the order is publish order. | Redis semantics; code docs `redis_keys.rs`, `user_seq.rs` |
| Stream delivery | At-least-once within the stream's retention and until Redis restarts. `botcmd` has a consumer group with XAUTOCLAIM; `signals:frames` has none. | `control.rs`, XINFO |
| Writes when full | **Writes fail** (`-OOM`) for `SET*`, `HSET`, `XADD`, `ZINCRBY`, `EXEC` of a MULTI with writes; `PUBLISH` and reads keep working; Lua scripts without a shebang run and their inner write commands fail under `pcall` (`bot_facts.rs:~86-96`). 10-12: SUBSCRIBE refused (observed, memory). | `noeviction` |
| Capacity limits | `maxmemory` 3.985 GB hard; RSS 3.7 GB at 3.4 GB used; limit 6.5 GiB; RDB COW +0.35 to +1.45 GB on top. | §3.4 |
| Isolation between workloads | **None.** One event loop (hz 10, single thread), one memory budget, one persistence policy, one fork. A 44 ms snapshot script delays the leader refresh and every PUBLISH. A full memory budget blocks `swap:idem`, `botd:watching`, `botcmd`. | §7 |
| Access control | **None.** No password, no ACL, no network policy evidence read; any pod in the cluster can `FLUSHALL`. (F-149 in `fix-02` still true.) | `PING` without AUTH, `user=default` on all 125 clients |
| Availability | One pod; restart = every pub/sub subscriber drops, leader lock lost, RDB load of 2.74 GB (seconds to a minute [Unknown]), `LOADING` errors for the duration. The OnDelete pod must be deleted by a person. | §3, manifest |
| Expiry | Passive+active; 29.9 M expired since start; OK. | |

Delivery assumptions the code makes, by consumer (Sem column in §2): the tolerant ones (pulse, price, room, board, signals, per-user bot events, fee/tip/blockhash, config) are fine and mostly self-describing. The ones that **assume more than the transport gives**:

1. **`bots:events:critical` side-effect writers** (bell notifications, points, PostHog): assume no loss. Stream fix exists, unshipped in prod. Loss is silent except through the reconciliation counter `bot_trade_facts_unpublished` (TRE-6063). Published fact rate: 38/s (prom 18:09Z).
2. **`wallets:control`**: add/remove of tracked wallets; lost message = stale set until reconcile [Hypothesis, not traced for tracker/indexerd].
3. **`botcmd`**: a stream, so at-least-once, but not durable across a Redis crash and not retained beyond `MAXLEN ~10000` (4.4 days now). XACK on error means a poison command is dropped. The publisher is explicitly best-effort ("never fails the HTTP request", `botd_control.rs:70`): a rejected XADD (182 on 10-29) means the command never exists and only the DB reconcile can repair it. Manual `open_position` / `close_position` are commands too. Whether reconcile repairs **manual** commands (as opposed to lifecycle state) was not traced: **[Unknown]**; the code names the reconcile only for lifecycle (`control.rs`: "the DB reconcile heals it").
4. **`swap:idem`**: assumes Redis answers. Code is explicit: claim failure => `Verdict::Execute` (`swap_idempotency.rs:~205-215, 252-255`). In a full Redis `SET NX EX 900` returns `-OOM`, so **idempotency is off during every fullness incident, and the later `Done`/`Failed` write also fails**. In addition TTL 900 s means a Redis restart inside a retry window drops the claim. The intent row in Postgres is not shown to be a duplicate-execution guard here (ADR-002 asserts it should be; not re-checked). [Verified claim path; PA-06-02]
5. **`auth:revoked:{user}`**: a security tombstone read by ws-server at upgrade; stored with a TTL covering all earlier tokens, in volatile memory with an RDB horizon of 15 min and subject to `-OOM` at write. If the write is refused or the key is lost, a deleted user's existing token can open a WebSocket until the token expires. Postgres `account_state` is the authority for st-api, but ws-server has no Postgres (comment at `account_state.rs:78-80`). [Verified design; PA-06-04]
6. **Leader fence**: designed correctly (fused Lua + durable Postgres epoch). It requires the lock and the data to live in the **same** Redis, so any move of `registry:*` away from this instance needs a new fence design (the Postgres epoch exists; the same-instance atomicity is lost).

### 6.1 Failure behaviour per data path (restart / full / partition)

| Data path | Redis restart (RDB horizon 15 min) | Redis full (`-OOM`) | Redis unreachable (no client timeout) |
|---|---|---|---|
| Registry mirror write (indexerd) | hash restored from last RDB; indexer hydrates cards on boot; fence key gone => leader re-acquire; up to 15 min of card changes lost, healed from stream/CH | flush fails; HDEL drain was blocked until the 2026-09/10 fix; mirror goes stale and cannot shrink | calls hang up to caller timeout (some wrapped at 500 ms) |
| Leader lock `indexer:leader` | lost; `SET NX` by standby after <=30 s; handover record lost; exit-70 restart on pod recreate (manifest) | refresh (PEXPIRE) still works; re-acquire (`SET NX`) fails [Inferred from Redis flags] | lock expires after 30 s => failover or no leader |
| Pulse / price / room / board fan-out | subscribers reconnect (30 s backoff cap), gap healed by keyframe/last value | PUBLISH unaffected; SUBSCRIBE refused on 10-12 | silent: no frames |
| Per-user bot events + `rt:useq` | counter resets to 1 => readers resync | **Script aborts**: `USEQ_PUBLISH_SCRIPT` (`user_seq.rs:60-65`) uses plain `redis.call` for `SET NX` and `INCR` (both deny-oom) with no `pcall`, unlike the facts script (`bot_facts.rs`, which pcalls so PUBLISH still goes out). So no per-user frame is published while Redis is over `maxmemory` [Inferred from script text + Redis semantics; lifetime `evalsha failed_calls 309,288`, `exec failed_calls 3,158,714`] | browsers see a gap and resync after reconnect |
| `bots:events:critical` side effects | in-flight facts lost, not recoverable | PUBLISH works; stream append (off) n/a | facts lost |
| `botcmd` | stream + group position as of last RDB; group recreated at `$` if key missing | XADD rejected; command never exists; reconcile only | publish "never fails the HTTP request": command lost |
| `swap:idem` | claims lost (TTL 900 s window) => retry may execute twice | claim errors => `Execute` (fail-open) | claim hangs (no client timeout) or errors => `Execute` |
| `coord:adm` (double-buy guard) | lost (TTL 45 s) => <=45 s window | fails closed (`Unverified`) | fails closed |
| `auth:revoked` | lost => revoked sessions valid until token expiry | write refused | ws-server upgrade check fails open or closed? not traced [Unknown] |
| Caches (`das`, `supply`, `chain:*`, `tokens:*`) | cold start, refill from RPC/DB (stampede risk at restart) | fills fail, fall back to fetch (`st-cache` documents it) | per-call fallback |
| Rate limits | counters reset | non-money groups fail open; money groups refuse | same |

### 6.2 Pub/Sub plane (live distribution)

```mermaid
flowchart LR
  IDX[indexerd leader] -->|"pulse:events, room:events, board:pulse, signals:trades, price:updates, blockhash:updates"| R[("redis-0")]
  BOTD[st-botd] -->|"bots:events:{user} (21 active), bots:events:critical"| R
  API[st-api] -->|"fee:updates, tip:updates, chat:events, x:*, wallets:control, price:updates"| R
  WT[wallet-tracker] -->|"grpc:wallet:{w} 16/s"| R
  R --> WS[ws-server x2 : ~20 pubsub conns each]
  R --> APIC[st-api x2 : 26 pubsub conns]
  R --> BOTDC[st-botd : signals:trades]
  R --> LABD[st-labd : signals:trades + XRANGE frames]
  R -.->|"orphan subs, no producer in tree"| WS
```
Legend: solid = verified by CLIENT LIST/NUMSUB and code; dashed = inferred (no producer found for the legacy channels).

---

## 7. Mixed-workload analysis

### 7.1 Seven workloads, seven sets of requirements

| Workload | Needs | Currently gets |
|---|---|---|
| A. Real-time fan-out bus (pulse, price, room, board, per-user bot events, fee/tip/blockhash) | low latency, lossy ok, high fan-out, no memory | shares event loop with all |
| B. Derived-state mirror (`registry:*`, 2.77 GB) | large, durable enough for a warm boot, tolerant of lag, chunked writes | shares memory and fork with all; **drives every incident** |
| C. Coordination (leader locks, fences, `coord:*`) | low-latency, correctness-critical, survives restart | volatile, shared loop |
| D. Money control and guard (`botcmd`, `swap:idem`, `swap:intent`, `coord:*`) | durable, fail-closed | volatile; `swap:idem` fail-open |
| E. Security state (`auth:revoked`, `mcp:stepup`, `revoked_tokens`) | durable until expiry, never silently lost | volatile |
| F. Caches and indexes (`wallet:created` 427k keys, das, chain, tokens, kols) | cheap, evictable | `noeviction` => cannot be evicted |
| G. Per-bot live status (`botd:watching*` 16 MB/s) | high rate, short TTL, drop-ok | same instance; **53% of ingress** |

Class conflicts: (B) wants capacity and persistence, (A) wants none; (F)/(G) should be evictable but cannot be under `noeviction`, which exists to protect (C)/(D)/(B). The instance is configured for the strictest of them (no eviction) and consequently fails the whole thing when the largest, least valuable one (B+F+G) grows.

### 7.2 Hot keys and channels

- Hottest keys by memory churn: `registry:snapshot` and `registry:ledger` (single keys of 1.1/1.7 GB, rewritten by chunked HSET/EVALSHA every second and fully every hour; **HKEYS 167 ms**; the Lua flush script is 69% of command CPU).
- Hottest by byte rate: `botd:watching*` (~16 MB/s), `signals:frames` (1.5 MB/s), then pulse/price/room fan-out.
- Hot channels by subscriber count: `price:updates` 7, `pulse:events` 6; by rate: per-user `bots:events:{user}` 1,855/s aggregate (21 active users) and `pulse:events`. A single user's channel can be hot without impacting others (separate channel) but not separate in cost: each PUBLISH takes the same single thread.
- Hot key fan-in: `wallet:created:*` 427k keys is not hot, it is large (97.4% of keys; expiry work 14.7 MB of expires table).
- No `KEYS`/`MONITOR` was used; hot-key identification by sampling only. A `--hotkeys` run needs LFU policy; not available under `noeviction`.

### 7.3 Can one noisy workload take down the others? Yes, shown by incidents

- Memory: B filled the budget 10-11/12 and 10-29; collateral damage was A (SUBSCRIBE refused, deploy failed), D (`swap:idem` off, `botcmd` XADD rejected), G (botd status writes), leaders (refresh remained OK because EXPIRE/PEXPIRE are not deny-oom; re-acquire by `SET NX` would fail) [Inferred for the last].
- CPU/latency: B's hourly `HKEYS` blocks everything for 167 ms; the snapshot flush script blocks for 10-44 ms 0.83 times a second; fork every 15 min blocks 112 ms. None crosses a visible SLO today, but they sit directly on the pub/sub delivery path and the leader refresh path (30 s TTL, 5 s refresh: fine).
- Fork/COW: B and F dominate COW (0.35-1.45 GB observed); at the cap COW + RSS = ~5.1 GiB vs 6.5 GiB limit.
- Disk: RDB 2.74 GB + temp on an 8 Gi PVC (§3.4).

### 7.4 Cross-chain namespace analysis

Verified facts:
- `git grep -lE "ChainId|chain_id|ChainKind" -- 'crates/*/src'` returns no file (run 2026-10-29): the backend has no chain-id type at all. Keys and channels contain no chain segment. `chain:` in key names (`chain:sol:`, `chain:spl:`, `chain:blockhash`) refers to on-chain state caches, not a chain identifier.
- Bare-identifier keyspaces (single-chain by construction, all Solana base58): `registry:snapshot|ledger` (field = mint), `pumpswap:pools`, `meteora:pools`, `bridge:pools`, `dbc:curve_params*`, `pool_fee:v1`, `pool_tvl:v1:{pool}`, `das:hit|miss:{mint}`, `supply:{mint}`, `tokens:meta|vol|txs:{mint}`, `security:full:v{n}:{mint}`, `wallet:created:{wallet}`, `chain:sol|spl:{wallet}`, `coord:adm|closed|forced:{mint}`, `own_fill:{signature}`, `grpc:wallet:{wallet}`, `wt:*:{wallet}`; channels `pulse:events` (frame prefix `mint|`), `price:updates` (`{mint, price_usd}`), `room:events`, `signals:trades` (`mint` field).
- Code coupling that makes EVM addresses unrepresentable on a Redis path today: `st-ws-server/src/redis_bridge.rs:price_update_from_json` parses the mint with `Pubkey::from_str` and drops the message on failure; `pump.fun`-specific `signals` frames; `Pubkey`-typed `registry` key type (stream 03).
- Textual collision potential: base58 (Solana) and 0x-hex (EVM) do not collide as strings. **Two EVM chains do**: an address (token or wallet) is the same 20-byte string on every EVM chain, so `das:hit:0xabc...`, `tokens:meta:0xabc...`, `wallet:created:0xabc...`, `coord:adm:0xabc...` would alias across EVM chains if the same keyspace and format were reused. Also user-keyed keys (`rl:user:*`, `swap:idem:{user}:*`, `bots:events:{user}`) are chain-agnostic, which is correct for per-user state but means a second chain's rate-limit/idem traffic shares budgets with Solana's.
- Not a collision but a cost: `swap:idem` / `swap:intent` / `coord:adm` carry no chain; a signature or intent id from another chain cannot be told apart if the id spaces overlap [Hypothesis].

### 7.5 Can one chain exhaust the shared Redis and degrade another?

Shared, unpartitioned resources: the single event loop (~10k cmd/s, 16.5% loaded), the memory budget (3.985 GB, 85% used), one `pulse:events` channel carrying every token's frames to every subscriber, one `signals:trades` / `signals:frames` pair, one registry mirror capped by `CARD_STORE_MAX` 600k cards (**the cap is global**: a second chain's tokens would compete for the same 600k card slots and the same hash), one 32 MiB pub/sub buffer limit per subscriber connection, one RDB fork.

Bounds from measured numbers (illustrative, labelled **[Inference]**): CPU headroom is ample (7.6% of a core in commands; 16.5% total); a second chain at the Solana publish rate would roughly double 3.6k PUBLISH/s to 7.2k and the pulse/price output; the single thread would still be < 35% busy. **Memory is the binding constraint**: at +0.34 GB/day with 0.59 GB free the instance is out of memory in ~1.7 days today. A second chain adding tokens to `registry:snapshot`/`ledger` at the same per-card cost (~4.6 KB of snapshot+ledger per card) uses ~4.6 MB per 1,000 tokens; 100k tokens = 0.46 GB. So yes: **one chain can exhaust Redis memory and take down the other** (and today Solana alone does so every 1-2 weeks). CPU and bandwidth would not be the first limit.

---

## 8. Findings table

| ID | Sev | Status | One line | Evidence |
|---|---|---|---|---|
| PA-06-01 | P1 | Open | Redis 85% of `maxmemory`, +0.34 GB/day, no sawtooth since 10-26, ~1.7 days to full; third full event in 18 days; registry mirror 81.5% of memory (ledger 1.68 GB, snapshot 1.09 GB) | `s1/s3.info`, `memusage_estimator_spread.txt`, Prom week series 18:03Z |
| PA-06-02 | P1 | Open | `swap:idem` fails open on any Redis error, and `noeviction` turns `SET NX` into an error at full: swap duplicate protection is silently off in every fullness incident; claim also lost on restart (TTL 900 s) | `crates/st-api/src/swap_idempotency.rs:~198-258` @ d0dc05d9a; `errorstat_OOM 9,123,611` |
| PA-06-03 | P1 | Open | One instance mixes durable-money, security, coordination, bus, 2.8 GB mirror and caches under one `noeviction`/no-AOF/no-auth policy; one workload (mirror) causes the others' outages (SUBSCRIBE refused 10-12, writes refused 10-29) | §7; manifest comments |
| PA-06-04 | P1 | Open | `auth:revoked:{user}` (session tombstone read by ws-server) lives only in volatile Redis with a 15-min RDB horizon and is refused at write when full | `st-common/src/account_state.rs:78-83`; config |
| PA-06-05 | P2 | Open | Registry flush `EVALSHA` is 69% of command CPU, every call 10-44 ms (0.83 calls/s over 154 s), plus hourly `HKEYS` 167 ms x 1,295 and fork stalls 112 ms/15 min: periodic stalls on the pub/sub and leader-refresh path | slowlog 128 entries; `s1.cmdstats` |
| PA-06-06 | P2 | Open | `bots:events:critical` consumers assume no loss; the durable `bots:facts` stream is built and off in prod (key absent, env unset) | `bot_facts.rs`; `apps/st-api.yaml`, `apps/st-botd.yaml` |
| PA-06-07 | P2 | Open | `botcmd` publisher is best-effort and group starts at `$`; XADD rejected 182 times 10-29 under OOM; manual open/close repair by reconcile not shown | `botd_control.rs:70, 968`; `control.rs ensure_group`; Prom rejected counters |
| PA-06-08 | P2 | Open | A pub/sub client output buffer reached 27.3 MB (81% of the 32 MiB hard limit) within the last 24-48 h with no recorded cause; 0 disconnects so far | Prom `redis_client_recent_max_output_buffer_bytes` |
| PA-06-09 | P2 | Open | No key/channel/hash carries a chain; `price:updates` consumer parses `Pubkey`; EVM addresses alias across EVM chains in bare keys | §7.4; `git grep` result |
| PA-06-10 | P2 | Open | `botd:watching` + `botd:watching_doc` rewritten every 5 s for ~800 bots, mean 37-74 KB each: ~16 MB/s = ~53% of Redis ingress and ~80 MB resident | `status.rs:300-350`; `botd_watching_sizes.s1.txt` |
| PA-06-11 | P3 | Open | Dead surface: global `bots:events` has no subscriber; 8 legacy channels subscribed with no producer in tree (pf:state:*, pulse:new_listings, whale:trades, grpc:*, token:*); three generations of `dbc:curve_params*` | `PUBSUB CHANNELS`, `git grep` |
| PA-06-12 | P3 | Open | 1.14 GB stale `temp-233998.rdb` (09-27) on the 7.8 GiB PVC; headroom at cap ~0.9 GB; BGSAVE time 19 -> 41 s in 12 min | `pvc.txt`, `s3.info` |
| PA-06-13 | P3 | Open | No client sets a name (125 of 125 `name=` empty); no auth (`default` nopass); `timeout 0`; `redis:7-alpine` floating | `s1.clients.txt`, `s1.config.txt` |
| PA-06-14 | P2 | Open | `ConnectionManager` has no response/connection timeout in 0.27.6 defaults and no call site sets one; only some callers wrap their own budget | `redis-0.27.6/src/aio/connection_manager.rs:70-74`; grep |
| PA-06-15 | P3 | Open | Memory-by-key reporting is misleading by default: `MEMORY USAGE registry:ledger` says 0.38 GB, `SAMPLES 200` says 1.68 GB (4.4x); any dashboard or runbook using the default undercounts | `memusage_estimator_spread.txt` |
| PA-06-17 | P2 | Open | While Redis is full, per-user bot events (incl. trade facts shown in the UI) stop: `USEQ_PUBLISH_SCRIPT` runs deny-oom `SET NX`/`INCR` under `redis.call`, no `pcall`; lifetime failed EVALSHA 309,288, failed EXEC 3.16 M | `crates/st-common/src/user_seq.rs:60-65` @ d0dc05d9a; `s1.cmdstats` |
| PA-06-16 | P3 | Observed | Prior claim "botcmd ~41 entries" in ADR-002 is stale: 2,270/day now (10,002 retained, 58,721 lifetime) | XINFO; ADR-002 |

---

## 9. Alternatives (evaluated against the measured numbers only)

Baseline numbers used: 9.9-10.3k cmd/s; 30.2 MB/s in, 17.2 MB/s out; 16.5% of one core; 78 pub/sub clients (126 total); 3.6k PUBLISH/s; biggest channel group per-user bots 1.86k/s; 21 active per-user channels; durable-needing flows: `botcmd` 2,270 entries/day (0.026/s), `swap:idem`/`intent` at trade rate (low, unmeasured here), `auth:revoked` rare, leaders 10 keys; mirror 2.77 GB at +0.34 GB/day; heaviest single script 11.7 ms median.

| Option | What it fixes (measured) | What it does not | Cost / risk | Verdict |
|---|---|---|---|---|
| 0. Do nothing, raise `maxmemory` again | buys 1.7 -> ~12 days per +4 GB | grows the fork, RDB, PVC, node limits; node has ~4.5 GB ceiling (manifest) | blocks indexer rollouts at the next raise | Not sustainable; fourth raise in 18 days |
| 1. Redis for ephemeral state + cache only | A, C (locks), F, G stay | needs B, D, E moved | most of ADR-002 | **Target** |
| 2. Move B (registry mirror 2.77 GB) to its own Redis (own cap, own RDB, no lock key) | removes 81.5% of memory, the 167 ms HKEYS, the 10-44 ms script and the COW from the bus; main instance falls to ~0.6 GB | Lua fence no longer atomic with the lock (fix-02 step 4 designed around it); adds one pod, 4-5 GB node memory | medium; the fence must use the Postgres epoch as arbiter; boot hydrate path changes | **Do first** (fix-02 step 4 not done) |
| 2b. Shrink B (cold-prune / byte budget, TRE-5451) | cuts growth; lowers cost of 2 | does not isolate | already ticketed | Do with 2; neither alone is enough |
| 3. Redis Streams where durable replay is required | `botcmd` already is one; `bots:facts` ready | Streams on this instance are lost on crash; durability requires AOF or Postgres | AOF was the 2026-06 OOM cause (manifest) | Only with an instance that can have AOF; else use 4 |
| 4. Postgres for money/security (`swap:idem`/`intent`, `botcmd` queue, `auth:revoked`, cursors, awards) | closes PA-06-02/04/07 without new infrastructure; rates (0.03/s, low) are trivial for Postgres | ws-server has no Postgres client (needs a read path or a Redis mirror with Postgres authority) | ADR-002 decision; Postgres pooler is already the pain point (`StApiErrors` today) | **Do**, sequenced after 2 |
| 5. Separate Redis per concern (bus / mirror / coordination) | isolation | 3 pods to run, no replicas, same no-AOF issue | ops overhead | 2 pods (bus+mirror) is enough at these numbers |
| 6. Per-chain Redis | isolation across chains | multiplies every instance | N x 4-5 GB nodes | Defer until a second chain exists and measured; the bus part is tiny (0.17 core) |
| 7. Dedicated broker (Kafka/Redpanda/NATS) for the bus | durable replay, partitioning | **the bus is not the problem**: 10k cmd/s, 0.17 core, 78 subscribers, 0 reconnects/7 d, 0 buffer disconnects; every consumer already tolerates loss and repairs from `seq`/keyframes | new stateful system; async-nats `subscription_capacity` 65,536 msgs unbounded in bytes (memory note) | **No.** No measured number supports it. Revisit when subscribers > ~20 per channel or > 2 regions (existing note) |
| 8. Snapshot + event-log hybrid for the mirror | rebuild cost | needs a log store | ClickHouse `pulse.token_card` already holds the card image (fix-02) | The mirror's only job is fast boot: replace with CH hydrate or a smaller hot subset; no log store required |
| 9. Per-chain resource isolation inside one Redis | none (Redis has no per-key CPU/memory quota) | | | Not possible; only instance-level isolation exists |

Sequence consistent with the numbers: (1) remove the stale temp file and set client names (cheap hygiene); (2) isolate/shrink the mirror; (3) move `swap:idem`, `auth:revoked` and `botcmd` authority to Postgres; (4) keep one small `redis-bus` with `noeviction` off (allkeys-lru) once nothing durable remains, which also removes the reason `noeviction` exists. No broker.

---

## 10. Measurements not available (and the safe way to collect each)

| Gap | Why | Safe way |
|---|---|---|
| Per-channel publish rate and payload bytes | Redis has no per-channel counters; no app metric exists | Add a per-channel counter in the publishers (code change), or a short-lived subscriber pod that `SUBSCRIBE`s read-only and counts (needs approval; it is not in the allowed verb list) |
| Field counts of `registry:snapshot`/`ledger` | `HLEN` not in verbs | Allow `HLEN`; or read indexerd's card-count gauge from Prometheus |
| Exact bytes per card | estimator sampling | `MEMORY USAGE key SAMPLES 1000` (still cheap, ~ms) on both keys |
| Per-service command mix | Redis tracks by command only; no client names | `CLIENT SETNAME` in each service; then `CLIENT LIST` `cmd=`/`tot-cmds` per name |
| Which family drives the 30 MB/s input | no per-key traffic counter | Compare `net input` before/after a short botd pause in staging; or `redis-cli --bigkeys`-style sizing of the writes |
| Reconnect behavior of st-api consumers (alerts, order_executor, portfolio_pnl, xtracker, wallet_stream) | not read | Read each loop; confirm a resubscribe loop and gap handling |
| `swap:idem` duplicate frequency / `Execute` fallbacks | no counter | Add a metric on the `claim` error branch; Loki search for "swap idempotency: claim failed" in the 10-29 11:13-11:21Z window (`logs_query`) |
| RDB load time at restart | no restart allowed | Staging redis-0 restart timing (ns `staging`, 1.24 GB used) as a proxy |
| Stall distribution < 10 ms | `slowlog-log-slower-than` 10 ms, latency monitor off | `CONFIG SET latency-monitor-threshold` is a write: ask for it; or Prometheus `redis_commands_latencies_usec_bucket` percentiles (queryable now, not done) |
| Whether `RedisWalletLedger` is active | no live key; backend choice at `bot_engine.rs:5037` not traced | read the selection code and the botd env |

---

## 11. Unresolved questions

1. Is a swap that gets `Verdict::Execute` because of a Redis error protected downstream by a Postgres intent uniqueness constraint? ADR-002 says yes in principle; not re-checked.
2. What was the 27.3 MB output buffer? Time of the peak within 24-48 h ago, which connection, which channel? (Exporter keeps only the max; Prometheus 30 s samples could be correlated to the 10-28 deploy.)
3. Does the registry mirror's per-card growth continue to ~4.6 KB/card or is it bounded? (Needs the card-count and `SAMPLES 1000` figures.)
4. Does any st-api consumer still drain a hot channel through a slow DB call (July issue)?
5. How long does the 2.74 GB RDB take to load at restart, and what is the user-visible effect of `LOADING` for that period?
6. Who, if anyone, publishes to `grpc:new_tokens` (5 subscribers)? `st-bus` publisher `RedisPublisher::new` is used only by wallet-tracker `events/mod.rs:150`.
7. The ops-ro MCP (`trenchers-ops-ro`) returned 401; stream 06 used `trenchers-ops` for Prometheus only.

---

## 12. Reproducible commands (read-only)

```
# one snapshot (what evidence/06-redis/snap.sh runs)
kubectl --context franktrench-production-admin -n trenchers exec redis-0 -c redis -- redis-cli INFO ALL
... CONFIG GET maxmemory | maxmemory-policy | save | appendonly | client-output-buffer-limit | timeout | stop-writes-on-bgsave-error
... MEMORY STATS ; DBSIZE ; CLIENT LIST ; PUBSUB CHANNELS '*' ; PUBSUB NUMPAT ; PUBSUB NUMSUB <channels>
... SLOWLOG GET 128 ; LATENCY LATEST ; INFO COMMANDSTATS
# key sample: SCAN <cursor> COUNT 1000, 120 iterations, then TYPE/TTL/MEMORY USAGE/OBJECT ENCODING per family
# estimator check (stable): MEMORY USAGE registry:ledger SAMPLES 200   -> 1,681,199,349
# disk
kubectl ... exec redis-0 -c redis -- sh -c 'df -h /data; ls -la /data'
# Prometheus (franktrench-production)
rate(redis_net_input_bytes_total[10m]); rate(redis_net_output_bytes_total[10m])
redis_memory_used_bytes (7 d, 6 h step); max_over_time(redis_client_recent_max_output_buffer_bytes[1d] offset Nd)
sum by (cmd)(rate(redis_commands_total[10m])); increase(redis_commands_rejected_calls_total[7d])
sum by (channel)(increase(ws_redis_sub_reconnects_total[7d])) > 0        # empty
sum by (channel)(rate(bot_events_publish_total[10m]))
# code
git grep -lE "ChainId|chain_id|ChainKind" -- 'crates/*/src'              # empty
sed -n 195,260p crates/st-api/src/swap_idempotency.rs                     # fail-open claim
```
Expected shape: INFO matches `evidence/06-redis/s*.info.txt`; slowlog is dominated by `EVALSHA ... indexer:leader registry:snapshot`.
