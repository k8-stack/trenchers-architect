# Code inventory: every Redis usage across services

*Inventoried 2026-09-12 against `origin/robinhood` @ `6661c87d5`, cross-checked with the live ft-1 keyspace. Input for `../redis-role-and-migration.md` and `../reliability-and-failure-model.md`. The final section is the agent's own addendum with corrections; both are kept.*

---

I have comprehensive coverage. Writing up the inventory now.

---

# Redis Inventory — every service except st-indexer pipeline internals

Worktree `/home/anand/TrenchersAI/st-wt-arch` @ `robinhood` / 6661c87d5. All paths relative to that root.

## Orientation: three Redis "planes" in one instance

The prod manifest states the design intent outright (`k8s/frankfurt/data/redis.yaml:2-15`): *"leader lock + registry snapshot + pub/sub"*. That is exactly the claim under review, and the code confirms it — with two additions the manifest does **not** mention: a **Redis Stream carrying live-money control commands** and a **durable per-user spend ledger**.

The canonical name registry is `crates/st-common/src/redis_keys.rs` (chain-namespacing at `:148-193`), with the bot-plane contract in `crates/st-common/src/bot_channels.rs` and the generic cache wrapper in `crates/st-cache/src/lib.rs`.

---

## Inventory table

| Name/pattern | Type | Producer(s) | Consumer(s) | TTL / size / cadence | Role | If Redis DOWN | If Redis WIPED | Multi-replica / multi-region hazard |
|---|---|---|---|---|---|---|---|---|
| `botcmd:{region}` (`botcmd:us-east`) | **Stream** | st-api `botd_control.rs:616`, `:735` — `XADD … MAXLEN ~ 10000` (`CONTROL_STREAM_MAXLEN`, `:52`) | st-botd `control.rs:646` `XAUTOCLAIM`, `:681` `XREADGROUP`, group `botd` (`bot_channels.rs:210`), `XACK` on Ok **or** Err (`control.rs:32`, `:700`) | ~10k entries, no TTL; cadence = user clicks | **Queue (money control)** | XADD is fire-and-forget in a spawned task; failure logs `botcmd XADD failed ({recovery})` (`:752-759`). Spawn/stop heal from the 10s DB reconcile; **OpenPosition/ClosePosition have NO healer by design** (`:762-767`). Consumer reconnects forever with backoff (`control.rs:557-600`) | Group is recreated at `$` (`control.rs:610`) ⇒ **every unconsumed command is lost silently**, plus the PEL. Lifecycle commands heal from DB; manual buy/sell do not | Region-sharded by key. Two st-botd in one region share the group (fine). **Two regions = two streams**; a bot's commands must be XADDed to the region actually running it |
| `bots:events` | pub/sub | st-api `botd_control.rs:1351/1361`; st-botd `events.rs` | st-ws-server `redis_bridge.rs:498`; st-api remote-mode subscriber `botd_control.rs:1191` | ~5.8k/s in prod (memory: `bot_watch_update` = 99.7 % of bus) | Ephemeral broadcast | Publish logs "REST hydrate heals" (`:1348`). Subscriber reconnects with capped backoff | Nothing stored; next event repopulates | Every st-api replica subscribes and deserialises the whole bus — ~18 MB/s + 735 MB/s alloc per replica (`bot_channels.rs:79-85`). CPU does not shard |
| `bots:events:{user_id}` | pub/sub | dual-publish, `botd_control.rs:1357`, `portfolio_pnl.rs:292` | st-ws-server `redis_bridge.rs:1561-1616` (exact `SUBSCRIBE` per served user) | per-user | Ephemeral routing | as above | n/a | **⚠ `bot_channels.rs:56-66`: never `PSUBSCRIBE bots:events:*`** — it would swallow `bots:events:critical` and deliver global critical events to every browser |
| `bots:events:critical` | pub/sub | `botd_control.rs:1353` | st-api when `ST_API_BOT_EVENTS_CHANNEL=critical` | critical class only (`bot_channels.rs:172-201`) | Ephemeral | as above | n/a | Misclassification = silent outage of notifications/PostHog/gamification (`bot_channels.rs:104-110`) |
| `botd:status:{region}` | string | st-botd `status.rs` (`RedisStatusSink`) | st-api REST honesty surface | `SET … EX 10`, 2 s cadence (`bot_channels.rs:236-241`) | Ephemeral liveness | TTL lapses ⇒ st-api degrades to `engine_offline`, never falsely "running" | Same as down — degrades honestly | One key per region; two st-botd in a region would race-overwrite |
| `botd:watching:{bot_id}` | string | st-botd | st-api | `SET … EX 15`; absent = honest empty | Ephemeral | degrade to empty | rebuilt in ≤15 s | benign |
| `walletfree:{user_id}` | string (int lamports) | st-sniper `wallet_ledger.rs:775`, RESERVE/COMMIT/RELEASE/RESYNC Lua | same | no TTL | **Authoritative — durable single-writer spend ledger** | Reserve Lua fails ⇒ no buy admitted. `commit` retries 4× @50 ms (`:792-805`); beyond that the entry stays `O:` and the reaper is alert-only, never refunds (`:1160-1168`) | `GET` of a missing key ⇒ `tonumber(false)` treated as 0 ⇒ **fail-closed reject** (`:817-819`). Rebuilt by the periodic `RESYNC_LUA` (`:1131`) from the on-chain balance | This key *is* the cross-replica serialization (`:20-30`). **Split Redis per region = two ledgers for one wallet = double-spend of the user's single Privy wallet** |
| `walletinflight:{user_id}` | hash `res_id → "O:need:ms" \| "C:actual"` | `wallet_ledger.rs:777` | same | no TTL | **Authoritative in-flight reservations** | as above | Wipe loses `C:` (committed-pending) entries; the next resync then computes `free = on_chain` with nothing subtracted ⇒ **transiently over-credits headroom** for a landed-but-unconfirmed buy | as above |
| `walletfloor:{user_id}` | hash `bot_id → lamports` | `wallet_ledger.rs:780`, `:1319`, `:945` | RESERVE Lua `:828-835` | no TTL | Authoritative exit-gas floor | reserve fails | Floor = 0 ⇒ bots may spend down to zero and be unable to exit positions | per-user, single ledger |
| `walletseq:{user_id}` | string (INCR) | `wallet_ledger.rs:779` | same | no TTL | Coordination (id source) | — | resets to 1 ⇒ reservation-id reuse against a wiped inflight hash (harmless if both wiped together) | — |
| `coord:adm:{mint}` | zset, member `bot\|sol\|prio` | st-sniper `coordinator.rs:344`, `ADMIT_LUA:296-328` | same | `PEXPIRE ttl_ms` | **Coordination — per-bot buy dedup across engine nodes** | Unknown return code ⇒ Rust side is **fail-closed** (`:293-294`) | Dedup window lost ⇒ a retry within the window can admit twice | The Lua exec *is* the cross-node serialization (`:288-291`). Per-region Redis ⇒ the same bot could be admitted once per region |
| `swap:idem:{scope}{user_id}:{key}` | string | st-api `swap_idempotency.rs:197`, `SET NX EX 900` `:226`; outcome `SET EX 900` `:340` | `routes/trades.rs:818-908` | 900 s | **Idempotency — money** | **`claim` FAILS OPEN** (`:250-253`): a Redis error returns `Verdict::Execute`. Once `SET NX` proved a claim exists, every unreadable outcome refuses (`:305-318`) | In-flight claims lost ⇒ a retry with the same key executes a second swap | **st-api only** (only caller: `routes/trades.rs`). Per-region Redis ⇒ a retry landing in another region bypasses the guard entirely |
| `swap:intent:{user_id}:{intent_id}` | string | st-api `client_signing.rs:1452`, `store_intent:1498` | `load_intent:1548`, `/complete` | 900 s real / 200 s speculative (`:1120`, `:1132`) | **Authoritative — the only copy of the unsigned message + validated payload** | `store_intent` failure is **FATAL to `/prepare`** (`:1495`, `:1515`); a read error is an error, never `None` (`:1544-1547`) | A client that signed and sent gets "no such intent" on `/complete` ⇒ **a landed on-chain trade never gets its row; PnL silently wrong** (`:1113-1118`) | Sticky routing not required (key is user-scoped) but a region split loses the intent if `/complete` lands elsewhere |
| `swap:intent:lock:{user_id}:{intent_id}` | string | `client_signing.rs:1460`, `SET NX` | `/complete` | short | **Coordination — single-settle lock** | Refuses rather than double-settles | lock lost ⇒ concurrent `/complete` can double-settle | per-region split = two settles |
| `swap:intent:open` | zset, score = blockhash expiry | `client_signing.rs:1466`, `ZADD :1521`; sweeper `ZRANGEBYSCORE :1711`, `ZREM :1648/:1777` | abandonment sweeper, batch 200 (`:1481`) | unbounded | Ephemeral visibility index | ZADD is best-effort (`:1526-1529`) | Abandoned-intent visibility lost; correctness unaffected | one global key; every replica sweeps it |
| `st-api:writers:leader` | string | `leader.rs:45`, `SET NX EX 15`, renew 5 s (`:118-145`) | `is_leader()` gate on price_publisher, portfolio snapshot, sol/kol feeders, notification writer, gamification, PostHog | 15 s | **Coordination — singleton election** | **Sticky**: a transient error returns `None` and keeps the last state (`:139`), so a blip never stops production | lock gone ⇒ every replica re-acquires; brief double-leader | No fencing token (`:62-64`). A partition gives a **double-leader window** — accepted because guarded work is idempotent/best-effort |
| `portfolio:pnl:leader`, `deposit:ledger:leader`, `walletstream:leader`, `xtracker:leader`, `kolscan:warm:leader` | string | `portfolio_pnl.rs:97/1271`, `deposit_ledger.rs:228/801`, `wallet_stream.rs:69/632`, `providers/x_poller.rs:48`, `kol_scan_warmer.rs:47/167` | their own tasks | 15–60 s leases | Coordination | same availability-first pattern | duplicate work for one lease | Per-region Redis = one leader **per region**, i.e. N× the writes these locks exist to prevent |
| `indexer:leader` | string | st-indexer | st-indexer; `st-bench/src/pulse_replay/mod.rs:58` | — | Coordination (shared) | indexer exits 70 on loss (manifest `:47`) | leadership churn | single-writer by construction |
| `registry:snapshot` | hash, field = mint, value = gzipped card JSON | st-indexer | **st-api `wallet_scan.rs:39`, `HGET :617`, `HMGET :645`** — the first rung of the no-Birdeye price resolver | no TTL; 541 799 fields live; manifest calls it "~350-480MB" (`redis.yaml:96-98`) | Cache (rebuildable) — **but the hot pricing path** | HMGET fails ⇒ fall through to DexScreener → Jupiter (slower, costs credits) | Indexer rehydrates from the live feed + ClickHouse in ~1 s (`redis.yaml:77-81`) | Single global hash; a per-region split means each region pays full memory + rebuild |
| `chain:blockhash` | hash | st-indexer `chainmeta.rs` | st-api `chainmeta.rs:38`, `HMGET :63`; `RedisBlockhashProvider` injected into the swap executor (`main.rs:929`, `:1146`) | ~2.5/s writes | **Cache on the money path** | Blockhash provider falls back to RPC | rebuilt in <1 s | shared read, benign |
| `blockhash:updates` | pub/sub | st-indexer (`redis_keys.rs:73-86`) | st-ws-server `redis_bridge.rs:324` | ≤1 frame/s | Ephemeral | reconnect-forever | n/a | benign |
| `pumpswap:pools`, `meteora:pools` | hash mint→pool | st-indexer pool_book | **st-engine `executor.rs:6870`, `:10022`** via `st_db::redis_kv::hget_string` | no TTL | **Cache on the swap path** (rescue rung) | `redis_kv.rs:31-38`: the deadline is **mandatory** in the signature — a black-holed Redis errors in µs instead of stalling a swap for minutes. Miss ⇒ decline to Jupiter | Rescue rung disabled until the indexer republishes | A poisoned/stale entry can never mis-route funds: owner, decode, wSOL-pairing and **mint-equality** are re-validated on chain (`redis_keys.rs:20-31`) |
| `pulse:events` | pub/sub, envelope `mint\|{json}` | st-indexer | st-ws-server `redis_bridge.rs:686-702`; **st-api `price_publisher.rs:41/81`** (re-publishes `price:updates`) | high rate | Ephemeral | ws-server reconnects; price_publisher's `start()` returns `Err` on failure | n/a | Empty mint = **global resync sentinel** (`redis_keys.rs:104-127`) — the reason a second chain must not share the channel |
| `robinhood:pulse:events` | pub/sub | **st-indexerd-evm `publisher.rs:234`** via `redis_keys::pulse_events(chain)`; chain from `ST_EVM_CHAIN`, default `CHAIN_ROBINHOOD = "robinhood"` (`lib.rs:66`, `config.rs:149`) | st-ws-server `start_pulse_events_channel_for_chain`, enabled by `WS_CHAINS` (`main.rs:301`) | batched pipeline, `FRAMES_PER_TRIP` | Ephemeral | **Lazy connect + retry with backoff; boot never depends on Redis** (`publisher.rs:229-231`, `:444-456`). Bounded channel, `try_send`, never awaits (`:45`) | Resync-debt bookkeeping: a `resync` is owed until Redis **acknowledged** the batch carrying it (`:400-420`) | Namespaced channel is exactly what stops an EVM hiccup forcing Solana clients to rehydrate |
| `room:events`, `board:pulse`, `signals:trades`, `pulse:new_listings`, `pf:state:{new,final_stretch,migrated}`, `whale:trades`, `grpc:{new_tokens,pump_trades,raydium_pools}` | pub/sub | st-indexer | st-ws-server `redis_bridge.rs:1211`, `:1418`, `:579-591`, `:580`; st-sniper `bot_engine.rs:145-146`, `:4767/:4840` (signals), `engine.rs:40` | continuous | Ephemeral | reconnect-forever with capped backoff, `ws_redis_sub_reconnects_total` (`redis_bridge.rs:1036-1078`) | n/a | `board:pulse` PUBLISH is fenced (`metrics_rev5.rs:59-67`, `:186-213`) |
| `grpc:wallet:{wallet}` | pub/sub | st-indexer **and st-api `wallet_stream.rs:490-497`** | st-copytrade `engine.rs` psubscribe; st-api `wallet_tracker.rs:1290`, `wallet_meta_consumer.rs:260`; st-ws-server | per tracked wallet | Ephemeral | publish failure warns only (`wallet_stream.rs:498`) | n/a | **Two producers on one channel** (indexer + st-api's leader-gated wallet_stream) |
| `grpc:botwallet:{pubkey}` | pub/sub | st-indexer (`st-bus/events.rs:230`) | st-sniper `wallet_balance_consumer.rs:74` | — | Ephemeral balance truth | write-through skipped | n/a | deliberately its own channel, never `grpc:wallet:*` (`events.rs:46`, `:467`) |
| `grpc:account:*`, `grpc:slots` | pub/sub | wire-defined, **unpopulated**; slots never published (`events.rs:231/236`) | — | — | dead | — | — | — |
| `wallets:control` | pub/sub | st-api `wallet_tracker.rs:67`, `wallet_stream.rs:73`; st-copytrade `engine.rs:45/121` | st-indexerd (live tracked-set add/remove); st-api `wallet_stream.rs:242` | on add/remove | Coordination | publish error logged only | tracked set drifts until next full resync | every replica publishes; indexer must dedupe |
| `price:updates` | pub/sub | st-api `price_publisher.rs:133` (leader-gated) | st-ws-server `:97`; st-api `order_executor.rs:504`, `alerts.rs:305` | conflated | Ephemeral — **trigger path** | order_executor falls back to polling (`order_executor.rs:15-19`) | n/a | Without the writers-leader, N replicas ⇒ N× volume (`leader.rs:9-12`) |
| `fee:updates` / `fee:recommendation` | pub/sub + string | st-api `fee_calculator.rs:52` / `:48`, `set_ex :297` | ws-server `:180`; st-api readers | `FEE_MIRROR_TTL_SECS` | Ephemeral / cache | PUBLISH failure warns (`:329`) | recomputed next tick | leader-gated |
| `tip:updates` | pub/sub | st-api `fee_calculator.rs:480` (leader-gated, `redis_keys.rs:88-99`) | ws-server `:342` | conflated | Ephemeral | warn only | n/a | leader-gated |
| `ops_view:enabled` / `ops_view:control` | string / pub/sub | st-api `ops_view.rs:125` `SET EX` (`MIRROR_TTL_SECS = SWEEP*4`, `st-common/ops_view.rs:58`) / `:144` PUBLISH | ws-server `ws_route.rs:221`, `redis_bridge.rs:412` | lease | **Kill switch** | Postgres still decides st-api's own answer; the lease expires and **absent = off ⇒ fails closed** in ws-server (`ops_view.rs:110-115`) | fails closed | correct-by-construction |
| `config:invalidate:{namespace}` | pub/sub | st-api `routes/admin.rs:434` | **every service** via `st-db/live_config.rs:127` | on write | Coordination (kill-switch propagation) | Listener reconnects every 5 s; **5 s polling remains as fallback** (`live_config.rs:115-119`) | n/a | benign |
| `rl:user:{subject}:{group}` | zset sliding window | st-api `rate_limit.rs:195` (ZREMRANGEBYSCORE→ZADD→ZCARD→EXPIRE, `:145-167`); **st-ai `limits.py:93-119`** same key shape | same | `window+1` s | **Rate limit** | **Rust FAILS OPEN** — `decide(None, _) = Allow`, pinned by `fail_open_tests` (`rate_limit.rs:311-329`), outage log throttled (`:215-230`). **Python FAILS the turn (500)** (`limits.py:16`) | counters reset; one free window | Shared key across Rust + Python = one continuous budget. A per-region Redis multiplies every user's limit by the region count |
| `alert:rl:{user_id}:{alert_type}` | string | `alerts.rs:585`, `portfolio_snapshot.rs:641` | same | TTL'd | Rate limit | best-effort | duplicate alerts | per-region duplicates |
| `wt:recon:lock:{wallet}` | string | st-api `wallet_ledger/reconcile.rs:1364` `SET NX EX 900`; released by compare-and-delete `EVAL` `:1405-1420` | same | 900 s | **Coordination — paid-work lock** | **Fails closed**: a Redis error returns `false` and the walk does not start (`:1370-1374`) | two pods could walk one wallet and pay twice | per-region split = duplicate provider spend |
| `wt:recon:budget:{day}`, `wt:recon:user:{day}:{u}`, `wt:prewarm:user:{day}:{caller}` | string counters | `reconcile.rs:1455-1490` / `:1513-1535` `EVAL` | same | 172 800 s | **Rate limit / cost budget** | `Err ⇒ Budget::FleetExhausted` and `admit_prewarm ⇒ false` — **fail closed** (`:1493`, `:1530`) | daily budget resets ⇒ one extra day of spend | per-region Redis = N× the daily provider budget |
| `wt:warm:{wallet}` | string | `reconcile.rs:1545` `SET NX EX` | same | cooldown | Dedup | error ⇒ skip warm | duplicate warms | benign |
| `leaderboard:{manual:\|bots:\|}{daily:date\|weekly:iso\|monthly\|alltime}` | zset `ZINCRBY` | st-gamification `leaderboard.rs:191` | `get_top` | daily 2 d, weekly 14 d, monthly 62 d, **all-time none** (`:197-210`) | **Authoritative ranking (no rebuild path)** | `ZINCRBY` result is discarded (`let _:`) — **an award silently does not land** | **No reconciler exists in the crate.** Postgres holds lifetime totals (`points.rs:245`, `:319`) but no per-period award log ⇒ daily/weekly/monthly rankings are **unrecoverable** | Gated by `st-api:writers:leader`; without it every replica increments |
| `kols:leaderboard:{daily\|weekly\|monthly}`, `kols:pnl:day:YYYYMMDD` | string | st-api `providers/kolscan.rs:51`, `kol_leaderboard.rs:256`; st-indexer `kol_reconciler.rs:60` | `/trackers/kols` | `CHUNK_TTL_SECS`, sealed-day logic (`kol_leaderboard.rs:270-290`) | Cache | serve stale/empty | recomputed from ClickHouse | leader-gated |
| `wallet:created:{creator}` | zset mint→ts | st-indexer `fanout/wallet_index.rs:109` (ZADD + ZREMRANGEBYRANK + `EXPIRE INDEX_TTL`); st-api `pumpportal_subs.rs:674-679` (30 d) | st-api `routes/wallets.rs:214` ZREVRANGE | 30 d, capped `MAX_MINTS_PER_WALLET` | Cache | `.unwrap_or_default()` ⇒ empty Dev-Tokens tab | Rebuilt only as new mints stream in — **historical creators are lost** | 99.9 % of ft-1's 52 k keys; dominates key count, not memory |
| `price:SOL_USD` | string | st-api `providers/sol_price_feeder.rs:31`, 2 s cadence, 30 s TTL | many (`:106`, `:118`), st-indexer | 30 s | Cache | `.ok().flatten()` ⇒ `None` ⇒ callers degrade | recomputed in 2 s | leader-gated |
| `chain:sol:{w}`, `chain:spl:{w}`, `chain:spl:gen:{w}` | string | st-api `wallet_chain_cache.rs:72-93`, `set_ex :188` | same | logical 15 s/30 s, **physical ×4** (`:58-69`) | Cache | fall through to RPC | RPC repopulates | fleet-shared cache, ×4 physical TTL is deliberate |
| `supply:{mint}` / `das:hit:{mint}` / `das:miss:{mint}` / `security:full:v{N}:{mint}` / `analysis:{mint}` / `traders:{mint}:{limit}` / `migrations:{limit}` / `token_data:{mint}` / `wallets:solbal:{pubkey}` / `x:top_subscriptions` / `rewards:v1:{user}` / `monitor:tokencreated:{mint}` / `trackers:*` (≈14 keys, `routes/trackers.rs`) / `cache:{prefix}:{key}` (`st-cache/src/lib.rs:43`) | strings | st-api / st-analysis | st-api | 30 s – 7 d (`supply_cache.rs:48` 3600 s; `das_hit.rs:48` 604 800 s) | **Pure cache** | `st-cache` never fails a request — logs and falls back to `fetch` (`lib.rs:46-50`, `:69`) | refetched | safe |
| `tokens:meta:{mint}`, `tokens:new`, `tokens:about_to_migrate`, `tokens:migrated` | string + zsets | st-api `providers/pumpportal_subs.rs:603/664/941/1043` | st-api routes | capped `MAX_ZSET_ENTRIES` | Cache | `let _:` everywhere | repopulates | leader-gated feeder |
| `portfolio:active` (zset), `portfolio:pnl:dirty` (set) | zset / set | st-api `portfolio_pnl.rs:90/205`, `:130/1241` | `:234` ZRANGE, `:1120` SPOP | pruned by ZREMRANGEBYSCORE | Ephemeral work queue | best-effort | dirty set lost ⇒ one missed tick | SPOP is single-consumer-safe |
| `swallet:nonce:{user_id}` | string | st-api `session_wallets.rs:181` SET / `:225` **GETDEL** | same | short | **Idempotency (single-use nonce)** | `?` propagates ⇒ `AppError::Internal` (`:188`, `:229`) | pending session-wallet handshakes fail | GETDEL is atomic; per-region split breaks single-use |
| `ai:live_confirm:{u}:{tok}`, `ai:live_confirm_ix:{u}`, `ai:spawn_key:{u}:{k}`, `ai:live_spawn_rate:{cid}`, `ai:market:walletwarm:{w}` | string/zset | st-api `live_confirm.rs:90-105`, SET NX `:365`, INCR/EXPIRE/DECR `:468-533`, zset index `:570-604` | same | `SPAWN_KEY_TTL` etc. | Idempotency + rate limit for AI-initiated actions | mixed; INCR/DECR pattern leaks on crash | pending confirms lost (safe direction) | per-region split = duplicate AI-spawned bots |
| `authip:{ip}` | string | st-api `routes/auth.rs:135`, `:497` | same | TTL'd | Rate limit | fail-open (shares `rate_limit.rs`) | reset | per-region multiplier |
| `tracker:wspub:{wallet}:{sig}:{user}` | string | st-api `wallet_tracker.rs:1991` | same | `DEDUP_TTL` 120 s | Idempotency (WS dedup) | duplicate frames | duplicate frames | per-replica dedup already imperfect |
| `sol_usd_backfill:complete:{source}` | string | st-api `sol_usd_backfill.rs:974`, `SET :611` | `GET :597` | none | Ephemeral watermark | backfill re-runs | backfill re-runs (idempotent) | leader-gated |
| `birdeye:sub_ref` | pub/sub | **st-ws-server `main.rs:69` — the only write in the whole service** | **NOBODY** | per token sub | **Dead** | — | — | — |
| `bench:synthetic_load_allowed` | string | st-bench `bot_events/mod.rs:150` | st-bench | — | Test guard | — | — | non-prod |

`env:v1:` (`st-signing/bot_keystore.rs:163`) and `x_share:` (`st-db/repo_user_shares.rs:290`) look like Redis keys in a grep but are **not** — a DEK wrapper prefix and a Postgres quest id.

---

## A. Where Redis is an authoritative source of truth

1. **`walletfree:` / `walletinflight:` / `walletfloor:` / `walletseq:{user_id}`** — st-sniper's `RedisWalletLedger`. The module header calls it "**the DURABLE single-writer**" and states plainly why Postgres is not used: the in-RAM lock "cannot serialize across replicas … two replicas would each hold their own in-RAM ledger for one user and **cross-replica double-spend the user's ONE wallet**" (`crates/st-sniper/src/wallet_ledger.rs:19-30`). This is live-money state with no Postgres mirror. It is *partially* rebuildable — `RESYNC_LUA` (`:1131-1155`) recomputes `free` from the on-chain balance minus inflight — but the inflight hash itself is only in Redis, so a wipe loses the `C:` entries the resync must subtract.

2. **`swap:intent:{user_id}:{intent_id}`** — between `/prepare` and `/complete`, Redis is the *only* copy of the exact serialized v0 message, the server-validated payload, and the fee payer (`client_signing.rs:1163-1180`). The code says the consequence out loud: if the record is gone, "a real landed trade arriving late would be answered 'no such intent', and **PnL would be silently wrong**" (`:1116-1118`). A store failure is therefore fatal to `/prepare` (`:1495`).

3. **`leaderboard:*` sorted sets** — `st-gamification/src/leaderboard.rs:191` is the only writer and there is no reconciler in the crate. Postgres holds lifetime point totals (`points.rs:245`), but nothing holds a per-award event log, so the **daily/weekly/monthly rankings cannot be reconstructed**. (Ambiguous: all-time could plausibly be re-seeded from `user_points`, but no such code exists.)

4. **`botcmd:{region}` in-flight entries** — a manual buy/sell command sitting unconsumed in the stream exists nowhere else. `publish_failure_recovery` (`botd_control.rs:762-767`) documents that these two actions have **no healer by design**.

Everything else that *looks* authoritative is not: `registry:snapshot` is explicitly "a REBUILDABLE cache … the indexer rebuilds the snapshot from the live feed + ClickHouse" (`k8s/frankfurt/data/redis.yaml:77-81`).

## B. Queues, and their durability

- **`botcmd:{region}` (Stream)** is the only real queue. Durability: `XADD MAXLEN ~ 10000`; at-least-once via consumer group `botd`; crash recovery via `XAUTOCLAIM` before each `XREADGROUP` (`st-botd/src/control.rs:636-681`); `XACK` after `apply_command` returns **Ok or Err** — a locked policy (`:32`, `:298`). Duplicate delivery is defended by a **per-bot `seq` fence** (`last_applied_seq`, `:552`) plus the 10 s DB reconcile. Critically, the group is created at `$` (`:610`), so **AOF being off means an unconsumed command does not survive a Redis restart** — and the manifest confirms AOF is off (`redis.yaml:87-88`) with only `save "900 1"`.
- **`portfolio:pnl:dirty`** (SADD/SPOP, `portfolio_pnl.rs:1241`/`:1120`) is a work set, not a durable queue; a lost member costs one skipped tick.
- Everything else labelled "bus" is **pub/sub**, i.e. fire-and-forget with zero durability. `st-bus/src/fanout.rs:36-52` publishes and warns on failure; there is no retry, no buffer, no replay.

## C. Coordination that would double-execute money if Redis were split

Ranked by blast radius:

1. **`walletfree:`/`walletinflight:`** — the Lua exec *is* the serialization point. A per-region Redis gives one user two independent spend ledgers on one Privy wallet. This is the textbook overspend the module was written to close.
2. **`swap:idem:*` `SET NX`** — and note it **fails open** on a Redis error (`swap_idempotency.rs:250-253`). Two Redises means the guard simply does not exist for cross-region retries.
3. **`coord:adm:{mint}` `ADMIT_LUA`** — per-bot buy dedup; split ⇒ one admit per region.
4. **`swap:intent:lock:*` `SET NX`** — split ⇒ concurrent `/complete` settles twice.
5. **All six leader locks** (`st-api:writers:leader`, `portfolio:pnl:leader`, `deposit:ledger:leader`, `walletstream:leader`, `xtracker:leader`, `kolscan:warm:leader`) — split ⇒ one leader per region, which is exactly the N× duplication `leader.rs:6-13` enumerates (N× `price:updates`, N duplicate notification rows, N× points, N× external API burn).
6. **`wt:recon:*` budgets** — split ⇒ N× the daily provider spend cap.
7. **`rl:user:*`** — split ⇒ every rate limit multiplied by the region count.

Note none of the leader locks use a **fencing token** (`leader.rs:62-64`): "a brief double-leader window during a Redis partition is tolerable". That judgement is defensible for the writers-leader; it is a weaker story for `walletstream:leader`, which gates a publisher to `grpc:wallet:*`.

## D. Pure caches, safe to lose

`cache:{prefix}:{key}` (the whole `st-cache` surface — `lib.rs:46-50` never fails a request), `supply:*`, `das:hit:*` / `das:miss:*`, `security:full:*`, `analysis:*`, `traders:*`, `migrations:*`, `token_data:*`, `wallets:solbal:*`, `chain:sol:*` / `chain:spl:*`, `tokens:meta:*` / `tokens:new` / `tokens:*`, `trackers:*` (~14 keys), `kols:*`, `price:SOL_USD`, `fee:recommendation`, `x:top_subscriptions`, `rewards:v1:*`, `monitor:tokencreated:*`, `registry:snapshot`, `chain:blockhash`, `pumpswap:pools`, `meteora:pools`, and every pub/sub channel. `wallet:created:*` is *nominally* a cache but has no backfill — losing it empties the Dev-Tokens tab for every historical creator.

## E. Boot and runtime behaviour when Redis is unreachable

| Service | At boot | At runtime |
|---|---|---|
| **st-api** | **Hard fail.** `ConnectionManager::new(...).await.context("failed to connect to redis")?` (`main.rs:340-342`) — the process exits | Mixed by call site. Rate limits fail **open** (`rate_limit.rs:313`); swap idempotency claims fail **open** (`swap_idempotency.rs:250`); `wt:recon` budgets and locks fail **closed** (`reconcile.rs:1370`, `:1493`); `store_intent` fails the request (`:1495`); caches degrade to the source; leader flags stay sticky (`leader.rs:139`); the bots:events subscriber and config-invalidation listener reconnect forever |
| **st-ws-server** | **Hard fail.** `main.rs:191-194` `?`, then every `redis_bridge::start_*(...).await?` at `:284-362` propagates a failed initial subscribe out of `main` | Reconnect-forever with capped backoff on every channel (`redis_bridge.rs:1036-1078`, `:1082-1113`), counted in `ws_redis_sub_reconnects_total`. Sockets stay up and serve nothing |
| **st-botd** | **Hard fail.** `main.rs:105-107` same pattern | Control consumer opens a **fresh `ConnectionManager` inside the retry loop** so a blip reconnects instead of exiting (`control.rs:557-600`), emitting `botd_control_consumer_reconnect` status events |
| **st-indexerd-evm** | **Never blocks boot.** "connects lazily and retries, so a Redis that is down at boot costs [nothing]" (`publisher.rs:229-231`); frames `try_send` into a bounded channel and are dropped with a resync debt (`:45`, `:400-420`) | Retry with backoff; a dropped batch owes a resync until Redis ACKs it |
| **st-engine** | No Redis of its own — the owning binary injects `st_db::redis_kv::RedisConn` (`redis_kv.rs:6-17`) | **Mandatory deadline** on the only call (`hget_string`, `:31-38`) so a black-holed Redis cannot stall a swap; a miss declines to Jupiter |
| **st-copytrade** | `RedisSubscriber::new` is infallible (`st-bus/fanout.rs:91`); no connection at construction | Psubscribe listener wrapped in exponential-backoff retry (`engine.rs:314-317`); control publishes are optional (`redis_ctrl: Option<…>`, `:69`) |
| **st-ai (Python)** | **Degrades.** `state.redis` is `Optional`; if `st_ai_redis_url` is unset the app boots without it (`api/app.py:186-189`, `api/__init__.py:413`) | But a chat turn with `state.redis is None` raises **500** (`routes_chat.py:263-265`), and a Redis error during `record_and_count` propagates — "a Redis error **fails the turn** (500)" (`limits.py:16`). Opposite posture to Rust |
| **st-users** | Declares `redis` in `Cargo.toml:19` but **uses it nowhere in `src/`** — an unused dependency | — |
| **st-support** | **No Redis by design**: "No Redis by design (V1): FOR UPDATE SKIP LOCKED gives safe claiming" (`src/st_support/pipelines/worker.py:3`) | — |
| **st-ws (lib)** | No Redis at all — only references `redis_keys` constants for channel naming (`manager.rs:382`, `:1062`, `:3264`) | — |

## F. Deployment shape

| | **prod (frankfurt/trenchers)** | **staging** | **staging seed-replica** | **testing** | **feed (hub)** |
|---|---|---|---|---|---|
| Kind / replicas | StatefulSet, **1** (`redis.yaml:17-23`) | StatefulSet, **1** | Deployment, 1, `Recreate` | StatefulSet, **1** | Deployment, **1** |
| Image | `redis:7-alpine` | `redis:7-alpine` | `redis:7-alpine` | `redis:7-alpine` | `redis:7.4-alpine` |
| `appendonly` | **no** (`:87-88`) | **no** | no | no | no |
| `save` | **`"900 1"`** — light RDB for warm restart (`:94-95`) | **`""`** (off) | `""` | `""` | `""` |
| maxmemory / policy | **2000mb / `noeviction`** (`:146-149`) | 1536mb / `noeviction` | 2gb / `noeviction` | 384mb / `noeviction` | 192mb (+ `client-output-buffer-limit pubsub 32mb 8mb 60`) |
| resources | req 250m/2Gi, lim 1500m/**3.5Gi** (`:152-182`) | req 50m/512Mi, lim 500m/3Gi | req 50m/1536Mi, lim 500m/3Gi | req 50m/256Mi, lim 300m/768Mi | req 50m/96Mi, lim 300m/256Mi |
| Placement | `nodeSelector agentpool: dataarm8`, toleration `workload=data`, `safe-to-evict:"false"` (`:36`, `:66-72`) | `workload: staging` | `workload: staging-data` + arm64, `priorityClassName: staging-lowest` | none (single untainted pool) | `agentpool: apptest` |
| Storage | PVC 8Gi `managed-premium` | PVC 8Gi | **none** | PVC 4Gi | **none** |
| Service | headless `clusterIP: None`, 6379 + 9121 | headless | ClusterIP + **internal LoadBalancer** `redis-seed-ingress` | headless | ClusterIP + **internal LB** `redis-relay-ingress` |
| AUTH | **none** (no `requirepass`, no ACL) | **none** — documented as `user default on nopass ~* &* +@all` (`redis-seed-replica.yaml:26`) | none (but `--replica-read-only yes`) | none | **`--requirepass` from Secret `feed-auth`** (`feed.yaml:60-71`) |
| Replica / Sentinel | **none** | one read-only replica, for *seeding only* | — | none | none |
| Probes | `redis-cli ping`, timeout 5 s, failureThreshold 5 (`:190-202`) | yes | replication-aware (`master_link_status:up`) | yes | auth-aware ping |
| Exporter | `oliver006/redis_exporter:v1.86.0` sidecar + ServiceMonitor | same | — | — | — |
| PDB | **none found anywhere** | — | — | — | — |

Service wiring: everything reads `REDIS_URL` out of the per-namespace `trenchers-secrets` sealed secret (`k8s/frankfurt/apps/st-ai.yaml:90-92`, `k8s/testing/evm/evm-lane.yaml:298-300`); tenants get `redis://redis:6379` in-namespace (`k8s/testing/tenant/spawn.sh:721`). The feed hub is fed once across the VNet peering and re-fanned in-cluster by `pulse-fanout`, which does `psubscribe("*")` (`k8s/testing/feed/fanout.py:276`) — i.e. **everything, including `botcmd` XADDs is not pub/sub so it is not forwarded, but every control channel is**.

The manifest's `noeviction` rationale is explicit and correct (`redis.yaml:134-145`): "Under `allkeys-lru` a full Redis would silently evict … the `botcmd:{region}` Streams … the `indexer:leader` lock, and `registry:snapshot`". The 2026-08-11 incident narrative (`:116-133`) documents the failure mode: at the cap, `noeviction` rejected the snapshot flush Lua 98 times over 2.5 h and the indexer then HDEL'd mints from a snapshot that no longer held their state — **durable corruption**. The invariant `maxmemory ≤ limit/1.7` is alert-enforced.

The one gap the manifest comments do **not** acknowledge: `client_signing.rs:1129-1133` points out that when prod Redis fills, `swap_idempotency::claim` "fails OPEN and permits a double execution on the real trade path". A full Redis is therefore not merely a loud failure — it is a money-safety regression.

## G. Verdict on the prior claims

1. **"Redis is simultaneously bus + leader-lock + snapshot store"** — **True, and understated.** It is bus (29 pub/sub channels), leader-lock (6 st-api locks + `indexer:leader` + 5 money-critical `SET NX`/Lua locks), snapshot store (`registry:snapshot`, `chain:blockhash`, `pumpswap:pools`, `meteora:pools`) — **plus a durable work queue** (`botcmd:{region}` Stream) **plus an authoritative money ledger** (`walletfree:`/`walletinflight:`). The manifest's own summary line (`redis.yaml:2-3`) names only the first three.

2. **"`swap:idem` `SET NX` is st-api only"** — **True.** The only callers are `crates/st-api/src/routes/trades.rs:818-908`; `crates/st-api/src/swap_idempotency.rs` is not referenced from any other crate. Worth adding: st-api has a **second, independent** money-idempotency structure — `swap:intent:lock:*` `SET NX` (`client_signing.rs:1460`) — which the claim omits, and the two have opposite failure postures (idem fails open, intent-store fails closed).

3. **"`botcmd` stream w/ PEL reclaim"** — **True.** `XAUTOCLAIM` with `MIN_IDLE` runs before each `XREADGROUP` batch (`st-botd/src/control.rs:646-671`, `:681`), group `botd`, ack-on-Ok-or-Err. Caveat: the group is created at `$` (`:610`), so PEL reclaim only protects against *consumer* death, not against Redis restart with AOF off.

4. **"390MB registry snapshot"** — **Approximately right, but the figure is a moving target and the manifest disagrees with itself.** The manifest cites "~276MB" (`:7`, `:96`), then "~350-480MB" after growth to 455 k cards (`:96-98`), then a total `used_memory` of 671.83 MB measured 2026-07-31 (`:103-105`). The live ft-1 reading (541 799 fields, 848 MB total) is consistent with the upper end. Note the values are **gzip-compressed** (`wallet_scan.rs:41`), so "390MB" is compressed bytes, not card volume.

5. **"st-ws-server has exactly ONE write (`birdeye:sub_ref`)"** — **True, and the write is dead.** `crates/st-ws-server/src/main.rs:69` is the only write anywhere in `crates/st-ws-server` or `crates/st-ws` (every other Redis call in the service is `subscribe`/`psubscribe`, plus two read-only `GET ops_view:enabled` at `ws_route.rs:221` and `redis_bridge.rs:412`). But a whole-tree grep for `sub_ref` returns only those three lines in `main.rs` — **no service subscribes to `birdeye:sub_ref`**, because Birdeye was removed from st-api (`router.rs:89`, `price_updates.rs:8-9`). The doc comment at `main.rs:46` still claims "where st-api's BirdeyeTokenSubManager is listening"; that manager no longer exists.

## Two dead-channel findings worth filing

- **`birdeye:sub_ref`** — published by st-ws-server, subscribed by nobody (above).
- **`whale:trades`** — st-ws-server subscribes at `redis_bridge.rs:580` and maps it to `TradingEvent::PulseWhaleTrade` (`:982`), but a whole-tree grep finds **no publisher** in any crate. It appears in the live `PUBSUB CHANNELS` output precisely *because* ws-server subscribes, which is why it reads as live when it is not.

Also stale: `trenches:row_update{,:new,:migrated}` was deleted in Phase 5 (2026-09-06) and nothing subscribes (`redis_bridge.rs:581`, `pumpportal_subs.rs:683`, `:975`), yet `redis_keys.rs:141` and `:179-186` still export the constructor.

## Ambiguities I could not resolve from code

- Whether the **all-time** leaderboard zset is re-derivable from `user_points` — the data plausibly supports it, but no reconciler exists, so I have classified it as lost.
- The **`ft-1` producer of `wallet:created:*`**: both st-indexer (`wallet_index.rs:109`, TTL `INDEX_TTL`) and st-api (`pumpportal_subs.rs:679`, TTL 30 d) write the key with different caps and TTLs. Which one is active in ft-1 depends on `ST_*` toggles I did not resolve.
- Whether prod Redis has `requirepass` applied **out of band** — the manifest has none, and memory notes the auth-hardening branch was "built, not applied". The staging manifest documents `nopass` explicitly; I assume prod matches but could not verify from this repo.

---

The parallel agent covering st-botd / st-sniper / st-copytrade / st-engine has returned. Its findings corroborate the report above and add several corrections worth folding in.

## Corrections to the table above

1. **`st_cache::Cache` is dead code.** No crate in the workspace declares `st-cache` as a dependency (`grep -rn "st-cache" crates/*/Cargo.toml` returns only its own `Cargo.toml:2`). My row for `cache:{prefix}:{key}` describes a surface that is **never instantiated in production**. The read-through wrapper exists but nothing calls it — so the prefix does not appear in any live keyspace, which matches the ft-1 observation (no `cache:*` keys reported).

2. **`botd:status:{region}` TTL is 120 s, not 10 s.** I cited the doc comment at `bot_channels.rs:236-241` ("TTL 10s, 2s cadence"); the actual constant is `BOTD_STATUS_TTL_SECS = 120` (`bot_channels.rs:487`), with staleness judged separately at `BOTD_STATUS_STALE_SECS = 6` (`bot_channels.rs:459`). **The module doc comment has drifted from its own constants** — file that. Cadence of 2 s is correct (`st-botd/src/status.rs:57`).

3. **A third SEAM-2 key I missed: `botd:watching_doc:{bot_id}`** (JSON `BotWatchingDoc {buys_paused, entries}`), written at `st-botd/src/status.rs:304-309`, read at `st-api/src/botd_control.rs:998`, same 15 s TTL. It and `botd:watching:{bot_id}` ride **one `MULTI/EXEC` pipeline** (`status.rs:284-310`) so they can never diverge in age; both are DEL'd atomically when a bot empties (`:324-337`).

4. **`coord:adm:{mint}` may not be active at all.** `CONTENTION_BACKEND` defaults to `in_memory` (`st-botd/src/lib.rs:205-215`); Redis is opt-in. My "money-critical dedup" framing holds only when that env is set to `redis`, which I did not verify against the manifests.

5. **st-engine's Meteora **v1** path is the one real latency cost.** I said all three pool-book reads degrade cheaply; in fact `executor.rs:10022-10037` uses `if let Ok(Some(v))`, so a Redis error silently falls through to a `getProgramAccounts` scan under `DAMM_V1_LOOKUP_TIMEOUT` (~2.2 s) on the money path. The v2 and PumpSwap paths do degrade cheaply as I described.

6. **st-copytrade cold-start does propagate.** `engine.rs:320-324` returns `CopyTradeError::Subscription`, so a cold start with Redis down fails to return a handle — only the *running* loop is reconnect-forever. My table said the subscriber was infallible; that is true of `RedisSubscriber::new` but not of `start()`.

## New material strengthening answers A, C and E

**A (authoritative state)** — the agent's read of `wallet_ledger.rs` makes the demotion of the in-RAM copy explicit, which I had inferred: *"`free()` / `inflight_count()` … are a hint, **NOT the source of truth (the Lua-evaluated Redis state is)**"* (`:1204-1207`), and *"NEVER consulted by the Lua ops"* (`:1212-1214`, `:1233-1236`). The seed is a **sentinel**, not a balance (`bot_engine.rs:3395-3412`), and `is_grounded` starts `false` by design (`:1227-1232`) — the 60 s `resync` is what makes the number true. There is a `BootGuard` (`st-botd/src/lib.rs:228-236`, `st-sniper/src/wallet_ledger_bootguard.rs`) that **hard-fails boot** on in-memory ledger + >1 replica + signing enabled, which is the deployment-level enforcement of the hazard I flagged.

**B (queue durability)** — one caveat I understated: `XAUTOCLAIM` runs with **`min-idle = 0`** (`control.rs:93`, `:644-673`), and `control.rs:403-408` states outright that a redelivery of an *applied-but-unACKed* entry is indistinguishable from a first delivery. Inside the 30 s `POSITION_CMD_MAX_AGE_SECS` gate (`control.rs:107`, `:392-417`) it **would re-apply**. So the guarantee is "not applied late", not "exactly once" — a duplicate manual buy/sell is possible in that narrow window. Whether `client_attempt_id` (threaded at `control.rs:434-441`) dedups it downstream was not traced end to end; that is an open question for the review.

**C (coordination)** — confirmed negative result: **none of st-botd, st-sniper, st-copytrade or st-engine holds a leader lock or distributed lock.** All leader election lives in st-api (`leader.rs` + the five per-task locks) and st-indexer. The only cross-node serialization points in the bot plane are the two Lua paths: `ADMIT_LUA` and the wallet-ledger scripts.

**E (boot behaviour)** — st-botd's boot failure is confirmed at `main.rs:103-107`, but with a nuance: redis-rs 0.27 `ConnectionManager::new` does its own brief internal retry, so "unreachable" means unreachable for ~a second, not one failed SYN. Every *other* connection in the process is built lazily inside a retry loop, so Redis dying after boot is survivable and only Redis dying before boot is fatal.

## Additional dead/latent findings

- **`coordinator.rs` TTL divergence** (latent): `ADMIT_LUA` `PEXPIRE`s with the configurable `limits.admission_ttl` (`:326`, `:369`) while `count_active` / `sol_committed` hardcode a 45 s cutoff (`:460`, `:478`). Both are diagnostics-only today, so it is harmless — until someone tunes the TTL.
- **`grpc:pump_trades` is legacy and unpopulated in prod** (`bot_engine.rs:6069`, `:18570`) — a third subscribed-but-empty channel alongside `whale:trades`, though unlike `whale:trades` it at least has a wire-defined producer.
- The `SniperEngine` consumer of `grpc:new_tokens` (`st-sniper/src/engine.rs:40`) runs **inside st-api** (`st-api/src/main.rs:1313`), not st-botd — worth noting for any process-boundary redraw.

The one wipe scenario that can actually overspend remains `walletinflight:{user_id}`: no code path anywhere reconstructs outstanding reservations after a flush, so the first post-wipe `resync` computes `free = on_chain − 0` and re-opens headroom for buys whose SOL has not yet left the wallet.
