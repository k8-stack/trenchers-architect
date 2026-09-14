# Redis: role and migration (rev 2)

*Rev 2, 2026-09-14, updated after the independent review (`architecture-review.md` §2 row 6–7). Decision of record: [ADR-002](adr/ADR-002-redis-role.md). Evidence:*
- *Code inventory: `research/code-trace-solana-platform-redis-clickhouse.md` §B1 (indexer and library crates) and §B2 (serving crates, manifests, failure semantics), plus `research/code-trace-evm-lane.md` §3b/§4. Trees are `origin/main` @ `3f057dbae` and `origin/robinhood` @ `379403d60`.*
- *Live numbers: `research/live-measurements-2026-09-14.md` §3 (ft-1) and §7 (prod).*
- *Redis vendor facts: `research/infra-building-blocks.md` §3.*

*Labels: **FACT** (code, measurement or vendor doc), **INFERENCE**, **RECOMMENDATION**.*

---

## 1. Verdict

**Redis stays, as one class: `redis-rt`, disposable, per region.** It is the right tool for an in-region real-time bus, hot scalar caches, interest sets and non-money rate limits. It is nowhere near its throughput limit: prod runs at 0.16 cores and 14.8 k cmd/s (D §7).

It is wrong for the durable responsibilities it holds today:
- the derived-state checkpoint;
- sole-copy backfill and heal cursors;
- sole-copy leaderboards;
- a fail-open money idempotency guard and the sole copy of prepared swaps;
- a durable money control stream (`botcmd`) without AOF;
- leader leases and fencing epochs on an async, unreplicated store;
- a bus that carries traffic to nobody.

**RECOMMENDATION (post-review).** Rev 2 first proposed a second, persistent `redis-coord` (AOF + replica + Sentinel) for leases, money rate limits, intents and `botcmd`. The independent review showed that design is unsound and costly (`research/independent-review-2026-09-14.md` C4, A7, §5.6):
- async replication can lose an `INCR`, so a fencing epoch can repeat after failover;
- every Sentinel failover (≥ 30 s detection by default) becomes a trading outage, because money guards fail closed.

`redis-coord` is **removed**. Each durable responsibility moves to a store that already has the right contract:

| Responsibility | Destination | Why |
|---|---|---|
| Leader leases (ingest, state, st-api writers, etc.) | **Kubernetes `Lease`** objects (etcd, linearizable within a cluster) | no new stateful system; lease renew/expiry semantics built in |
| Fencing epochs | **Postgres sequence** minted at lease acquisition | monotonic across clusters, so a standby-home promotion in another cluster can never reuse an epoch; the board epoch mint already uses Postgres (B §7.1) |
| `botcmd` control commands | **Postgres queue** (`FOR UPDATE SKIP LOCKED`); ~41 entries today (D §3) | DB is already truth for bot state; a command must be durable before delivery |
| `swap:idem`, `swap:intent` (prepared swaps) | **Postgres** (`order_intents`, intent row at prepare) | money truth belongs to Postgres (ADR-001) |
| Money-route rate limits | `redis-rt` counters; on Redis error **degrade to an in-process limiter** (over-allowance bounded per pod) | the intent row is the real double-spend guard, so a Redis loss must not halt trading |
| Derived-state checkpoint | `st-state` checkpoint (ADR-011) | — |
| Cursors, queues, awards | Postgres control tables / award log | — |

| Deployment | Scope | Persistence | Eviction | HA | Contract when lost |
|---|---|---|---|---|---|
| **`redis-rt`** | every region (home + edges) | **none, anywhere** (no AOF, no RDB requirement) | `allkeys-lru` on caches only; bus keys are channels (no memory) | none (rebuilds in seconds) | frames go STALE, clients resync; caches refill; interest sets re-learn within one TTL; rate limits fall back to local limiters. **No data loss, trading continues.** |

**Postgres load.** This moves low-rate state onto Postgres, which the review also identified as the first user-axis bottleneck (T18 in `scaling-and-capacity-model.md`). The added write rates are small (DERIVED, today's volumes):
- lease-acquisition epochs: a few per deploy;
- `botcmd`: ~41 rows in the stream today;
- intents: one per order.

They are carried in the Postgres budget, with Stage 0.9's session cache removing the per-request auth read that dominates today.

No Redis instance holds a derived-state checkpoint, a sole copy of a fact, a lease, a fencing epoch, or a money guard (ADR-001).

---

## 2. What Redis is today (measured)

### 2.1 Production (`trenchers/redis-0`), 2026-09-14 08:40 UTC (D §7, B §B2 1.1)

| Quantity | Value | Why it matters |
|---|---|---|
| Deployment | 1-replica StatefulSet, `redis:7-alpine` (floating tag), AOF off, RDB `save 900 1`, `maxmemory 2000mb noeviction`, no auth (the `REDIS_URL` ciphertext length fits `redis://redis:6379`, INFERENCE), no replica/Sentinel/PDB, same `dataarm8` node as the indexer | one correlated failure domain with ingest (B risk 1) |
| Memory | 1.46 G used; **peak 1.96 G vs maxmemory 1.95 G**; `total_eviction_exceeded_time` 613 ms | at the ceiling with `noeviction`: writes will be refused next time |
| Big keys | `registry:snapshot` **600,037 fields / 819.6 MB**; `registry:ledger` **239.1 MB**; `pumpswap:pools` 16.6 MB; `meteora:pools` 13.7 MB | 1.06 GB of ~1.46 GB is derived-state checkpoint |
| Traffic | 14,804 cmd/s; **in 44.7 MB/s, out 5.96 MB/s**; `PUBLISH` 10,583/s lifetime | ingress is 7.5× egress |
| What the ingress is | `bots:events` aggregate ≥ 487 msg/s / ≥ 1.36 MB/s in a truncated 10 s sample, plus ~230 per-bot channels (~400 msg/s, ~1.1 MB/s); code trace records ~5.8 k msg/s of `bot_watch_update` on the aggregate channel, **which has no prod subscriber** (B §B2 2.2) | the largest single Redis load is traffic to nobody |
| Pub/sub | 42 channels, 4 patterns, 65 pubsub clients; **104 `client_output_buffer_limit_disconnections`** | slow subscribers are already being cut |
| Lua | `EVALSHA` 204 M calls, 64.7 µs each, the largest CPU consumer with `PUBLISH` | fences and ledgers are CPU-significant |
| Keyspace | 174,476 keys (174,453 with TTL) | mostly TTL'd caches |

### 2.2 ft-1 tenant (`ft-1/redis-0`, shared by the Solana copy and the EVM lane), 08:33 UTC (D §3)

| Quantity | Value |
|---|---|
| Memory | 992.8 MB of 1.50 G maxmemory, `noeviction` |
| Persistence | **AOF off and `save ""`: none at all**. On 09-12 it was `save 900 1`; this is a regression. |
| Keys | 68,678, of which `wallet:created:*` = 68,603 |
| Big keys | `registry:snapshot` 616,719 fields / 779 MB; `registry:ledger` 127.8 MB |
| Ops | 2,780 cmd/s average; `EVALSHA` ≈ 76 % of command CPU |
| EVM lane | `robinhood:pulse:events` 49.3 msg/s / ~34 KB/s; `robinhood:holders:wanted` 569 members, 96 KB, no key TTL |

### 2.3 Client stack (B §B1 0, §B2 2.7)

- **FACT:** redis-rs 0.27.6. `ConnectionManager` has **no response timeout** by default and no crate sets one, so a black-holed Redis hangs every await until TCP gives up (~3 min observed on a pod recreate; B §B2 3.4).
- **FACT:** async pub/sub reads into an **unbounded** tokio channel (`redis-0.27.6/src/aio/pubsub.rs:395`). This is the mechanism of the 2026-09-10 st-api OOM and of the st-ws-server OOMs. `st_bus::RedisSubscriber`'s bounded mpsc sits on top of the unbounded stream, so the memory bound is illusory.
- **FACT:** st-api, st-ws-server, st-botd and st-indexerd all **exit at boot** if Redis is unreachable. The EVM lane connects lazily.
- **FACT:** every indexer fence Lua assumes the lock key and the data sit in the same single Redis, which breaks under Redis Cluster or a per-region split (B §B1 3).

---

## 3. Complete role table

Grouped by responsibility. For each group: today (writer → reader, persistence, failure), classification, target, why.

**Classification legend:**

| Code | Meaning |
|---|---|
| C | cache (rebuildable) |
| E | ephemeral state |
| Q | work queue |
| B | pub/sub bus |
| L | lock/lease |
| K | checkpoint/cursor |
| $ | money state |
| S | sole copy of data |
| Y | sync signal |

**Target legend:**

| Code | Destination |
|---|---|
| **rt** | `redis-rt` |
| **K8s** | Kubernetes `Lease` (leadership) + Postgres-minted fencing epoch |
| **PG** | Postgres |
| **ST** | `st-state` checkpoint |
| **CH** | ClickHouse |
| **LOG** | canonical log |
| **DEL** | delete |

### 3.1 Real-time bus (pub/sub)

| Channel(s) | Today | Class | Target | Why |
|---|---|---|---|---|
| `pulse:events` (9 `PulseEvent` variants + global resync) | indexer fenced batch ≤128 → ws-server, **and st-api `price_publisher` on every replica drains the whole firehose** (unbounded, B §B2 2.7) | B | **rt** as `solana:pulse:events` (`{chain}:pulse:events`); st-api stops subscribing (reads `price` from st-state scalar channel instead) | right tool; the st-api firehose subscription is an OOM surface for one scalar |
| `room:events` (msgpack, 6 `RoomFrame` variants) | indexer room bridge → ws-server | B | **rt** `{chain}:room:events`, published by `st-state` | chain-namespaced; EVM rooms use the same contract instead of room-only pulse kinds |
| `board:pulse` (tick/snapshot, ack-gated `(epoch,tick)`) | indexer board publisher → ws-server `/pulse` | B with snapshot recovery | **rt** `{chain}:board`, published by `st-state` | already has the right loss contract |
| `signals:trades` (bot trigger input) | indexer → st-botd `spawn_signals_dispatcher` | B, **a durable consumer on a lossy bus** | bots consume **LOG** (`evt.{chain}` provisional view via FinalityGate); `rt` copy only if a sub-log-latency fast lane is built (ADR-004 §5) | bots must not miss triggers silently; intents in Postgres make resume-at-live-edge safe |
| `blockhash:updates`, `price:updates`, `fee:updates`, `tip:updates` | indexer / st-api writers-leader → ws-server, order_executor, alerts | B (scalar) | **rt** | loss = next tick |
| `bots:events:{user}` | st-botd (and st-api `publish_dual`) → ws-server per-user SUBSCRIBE | B (routing) | **rt**; notifications Postgres-first so the frame is a hint, rehydrate via `since_id` | the durable copy is the row, not the frame |
| `bots:events:critical` | st-botd → st-api every replica → notification writer, analytics, gamification | B carrying **money-truth notifications** | **PG** first (notification/award rows written by the producer's transaction), then **rt** hint | a lossy bus is not a notification ledger |
| **`bots:events` (aggregate)** | st-botd + st-api publish at full rate; **no prod subscriber** | dead traffic | **DEL (Stage 0)** | ~5.8 k msg/s to zero consumers; the dominant ingress |
| `robinhood:pulse:events` [rh] (8 kinds: `terminal_trade,new,metadata_update,cohort_update,stats,status,bar,resync`) | evm-indexer, unfenced, `try_send` 4096 drop → ws-server `WS_CHAINS`; frames sent **before** the ClickHouse flush; ws reconnect sends no resync (A §3b) | B | **rt** `{chain}:room:events` / `{chain}:board` / `{chain}:pulse:events` published by `st-state` from the canonical log, with `(epoch,tick)` and a resync owed on subscriber reconnect | same contract as Solana; `stats/bar/status` stop being wire-only values |
| `grpc:wallet:*`, `grpc:botwallet:*` | indexer fenced drain (`try_send` 4096 drop) + st-api wallet_stream → st-api wallet_tracker ×2 psub, copytrade, ws-server; st-botd balance consumer writes balances through to PG | B, **copy-trade and balance-truth inputs on a lossy bus** | copy-trade and balance consumers → **LOG** (`Balance`/`Transfer` events for tracked wallets); ws display → **rt** | durable consumers leave pub/sub |
| `wallets:control`, `x:control`, `x:events`, `config:invalidate:*`, `ops_view:control` | st-api / copytrade → indexer, st-api, st-botd; indexer subscriber **never resubscribes** after stream end | Y | **rt** (per region) with polling fallback, plus control-plane config bundle for flags (ADR-016); fix the resubscribe bug | control signals tolerate loss if a periodic reconcile exists |
| Dead: `grpc:new_tokens`, `grpc:pump_trades`, `grpc:raydium_pools`, `grpc:account:*`, `grpc:slots`, `pulse:new_listings`, `whale:trades`, `pf:state:{new,final_stretch,migrated}`, `token:*`, `birdeye:sub_ref` | subscribed or published with no counterpart (B §B1 2, §B2 2.6) | dead | **DEL (Stage 0)** | 11 dead subscriptions; noise in every incident; `birdeye:sub_ref` write would fail on a read-only replica |

### 3.2 Leases and locks

| Key | Today | Class | Target | Why |
|---|---|---|---|---|
| `indexer:leader` (+ Lua fences on every write/publish; PG sequence epoch) | `SET NX PX 30000`, 5 s refresh; loss → exit 70 | L + fencing | **K8s** `Lease` `ingest-{chain}`, `state-{chain}`; epoch minted from a PG sequence at acquisition; lease loss stops *publishing*, not the process; producers stamp the epoch on every event | linearizable leadership without a persistent Redis; epochs survive cross-cluster promotion |
| `st-api:writers:leader` | `SET NX EX 15`, non-atomic renew, **sticky on error, no fencing**; gates price_publisher, fee/tip mirrors, notification/points writers, arena scheduler | L (unfenced) | **K8s** `Lease` + PG epoch; leader-gated writers write the epoch into their PG rows and refuse on mismatch | a partition gives a double leader today (B §B2 2.3) |
| `portfolio:pnl:leader`, `walletstream:leader`, `deposit:ledger:leader`, `xtracker:leader`, `kolscan:warm:leader` | SET NX, some Lua CAS | L | **K8s** `Lease`, home cluster only | never per region: N regions = N leaders |
| `ai:mint_lock:{u}` [main] | SET NX + Lua renew/release | L | **PG** advisory lock or row claim | per-user exclusivity on a money-adjacent path |
| `wt:recon:lock:{wallet}` | SET NX EX 900 + CAS delete, fail closed | L | **PG** row claim (`SKIP LOCKED`) | durable exclusivity, fails safe |
| `coord:adm:{mint}` (`ADMIT_LUA`) | st-botd; live in prod (INFERENCE from ciphertext length); single engine so dedups nothing cross-node today | L/Y | **PG** unique claim if more than one engine ever runs; otherwise delete | load-bearing only with > 1 engine |

### 3.3 Money state and idempotency

| Key | Today | Class | Target | Why |
|---|---|---|---|---|
| `swap:idem:{scope}{u}:{key}` | `SET NX EX 900`; **claim fails OPEN** (`swap_idempotency.rs:202-253`); black-hole **hangs** | ID ($) | **PG** `order_intents` unique key (prior plan-of-record P0); in Stage 0 fail closed until moved | "when Redis fills, `swap:idem` permits a double execution on the real trade path" |
| `swap:intent:{u}:{intent}` | sole copy of a prepared client-signed swap (900 s); store failure fatal to prepare; **loss ⇒ landed trade never recorded** | $ + S | **PG** intent row written at prepare | a landed trade must be recordable from a durable store |
| `swap:intent:lock:{u}:{intent}`, `swallet:nonce:{u}` (GETDEL), `ai:live_confirm*`, `ai:spawn_key*` | short SET NX claims | ID | **PG** row claims (money-adjacent) | short-lived, but on the money path; one fewer store to fail |
| `tracker:wspub:*`, `wt:warm:*` | short SET NX claims | ID | **rt** | display/warming claims; loss is harmless |
| `botcmd:{region}` stream, group `botd` (`XAUTOCLAIM` min-idle 0, XACK on Ok **or** Err; seq fence RAM-only; manual buy/sell have no healer) | AOF off ⇒ empty restart silently drops the PEL; RDB restore replays ≤15 min (30 s age gate is the only guard) | Q + $ + S | **PG queue** (`bot_commands` table, `FOR UPDATE SKIP LOCKED`, attempts + dead-letter state, command id dedupe at apply); an optional `rt` notify as a wake-up hint | a money command must exist durably before delivery; volume is tiny (~41 entries today, D §3) |
| `walletfree/walletinflight/walletfloor/walletseq:{u}` (8 Lua scripts) | code exists; **dormant in prod** (`WALLET_LEDGER_BACKEND` unset ⇒ in-memory, INFERENCE) | $ + S | if ever enabled: **PG** (row-locked headroom per user wallet), never Redis | the hardest multi-region constraint the day it is switched on |

### 3.4 Rate limits and budgets

| Key | Today | Class | Target | Why |
|---|---|---|---|---|
| `rl:user:{subject}:{group}` (user, `authip`, `pubip`, `addr`, `refreship`, `authuser`) | ZSET window; **fails open**; black-hole hangs | RL | **rt** per region with deadlines; on error **degrade to an in-process limiter** (per-pod budget = global budget ÷ pods) rather than fail open or closed; money routes are served from home only, so their counters are effectively global; plus Cloudflare edge limits | a rate limit is not a double-spend guard (intents are); a Redis loss must not halt trading |
| `wt:recon:budget:{day}`, `wt:recon:user:*`, `wt:prewarm:user:*` | EVAL counters, fail closed | RL / cost budget | **PG** daily budget row (low rate) | paid-provider spend is global and must survive a Redis wipe |
| `alert:rl:*` | best-effort | RL | **rt** | — |

### 3.5 Derived-state checkpoints and sole copies (the "accidental database" set)

| Key | Today | Class | Target | Why |
|---|---|---|---|---|
| `registry:snapshot` (hash, gzip JSON per card, 820 MB prod / 779 MB ft-1) | indexer fenced 1 s dirty flush + hourly rewrite; read by indexer hydrate **and st-api `wallet_scan` price rung + order_executor**; ft tenants copy staging's hash via `redis-seed-replica` | C / warm-failover state | **ST** checkpoint (PVC + Blob mirror, ADR-011); st-api reads scalar `{chain}:price:{token}` from **rt** (written by st-state) or st-market | a 1 GB derived database on a `noeviction` Redis at its ceiling; the 2026-08-11 incident lost 465,945 cards |
| `registry:ledger` (239 MB prod) | holder-ledger books "survive restart without re-walking chain history" | K / S-ish | **ST** | same |
| `registry:meta` | resume watermark for hydrate | K | **ST** (cursor in checkpoint) | cursor belongs with the state |
| `registry:closed_mints` | SET, **no TTL, no SREM: unbounded**; loss resurrects closed mints | S | **ST** (tombstones in checkpoint) + `Evict/Close` events in **LOG** | sole copy of a correctness fact |
| `registry:cpmm_watch` | CPMM pool + cursor per mint; loss → slow reconcilers | K | **ST** | — |
| `backfill7d:{program}:*` (cursor/done/tip/shard plan) | best-effort `kv_set`, errors discarded; loss ⇒ **full 7-day re-walk (Helius credit burn)** | K (sole) | **PG** `backfill_cursors` | provider-credit-bearing progress must be durable |
| `heal:2026-07-usdq-damm:*` | one-shot heal generation state | K | **PG** (or DEL once the heal is retired) | — |
| `backfill:trade_pending` | SET queue (SADD/SPOP); loss drops queued mints | Q + S | **PG** work table (or backfill topic on **LOG**) | a work queue whose loss is silent |
| `leaderboard:{…}{daily,weekly,monthly,alltime}` | `ZINCRBY` result discarded, **no reconciler**; period rankings unrecoverable | S | **PG** award log (source) → **rt** zsets rebuilt from it | points are user-visible value |
| `wallet:created:{creator}` | ZSET, cap 500 / 30 d, **no backfill** (99.9 % of ft-1 keys) | C without backfill | **CH** (`creates` ordered/projected by creator) served by st-market; **DEL** from Redis | an index of chain facts belongs next to the facts |
| `kols:leaderboard:*` | st-api writer (7 d), indexer reader | C | **rt** | rebuildable |

### 3.6 Caches (keep, on `redis-rt`)

`chain:blockhash` (money-path cache, ≤4 s freshness, RPC fallback), `pumpswap:pools` / `meteora:pools` (+`:rank`; **no TTL, unbounded** → add size bound or move to st-state-served lookup), `dbc:curve_params*`, `price:SOL_USD` (now written by st-indexerd, so st-api has no SOL price after 30 s if the indexer is down → write from `st-state` and from a second source), `fee:recommendation`, `security:full:*`, `chain:sol/spl:*` (slot CAS), `portfolio:*`, `trackers:*`, `supply:*`, `das:*`, `tokens:watchlist_count:*`, `x:top_subscriptions`, `rewards:*`, `sol_usd_backfill:complete:*` (→ PG), `botd:status:{region}` / `botd:watching*` (E, liveness), `ops_view:enabled` (Y, fails closed). **DEL:** `cache:*` (dead `st-cache` crate), `tokens:meta:*` / `tokens:vol:*` / `tokens:txs:*` (dead pumpportal writer).

All are **C/E** and stay in `redis-rt` with TTLs and client-side flush-on-disconnect rules. Money-path caches (`chain:blockhash`, pool books) keep mandatory deadlines and on-chain re-validation, which they already have.

### 3.7 Interest and sync signals

| Key | Today | Class | Target | Why |
|---|---|---|---|---|
| `robinhood:holders:wanted` [rh] (ZSET token→last-want unix s) | evm-api `ZADD` (60 s throttle) → evm-indexer `ZREVRANGEBYSCORE LIMIT 500` **awaited inline on the main loop with no timeout** (a Redis hang stalls ingest); empty Redis ⇒ immediate `set_wanted([])` ⇒ older ledgers retired | Y (soft state) | **rt** `{chain}:interest:holders`, written by st-market, read by `st-state` (not ingest) on its own task with a deadline; empty read ≠ authoritative empty | an interest set is exactly what Redis is for; the defect is placement on the ingest loop and the missing timeout |

---

## 4. Responsibilities that belong to a durable log, database or object store

These are the responsibilities Redis holds today that are **not** Redis's job. Each is a Stage 0 or Stage 3 migration item.

| # | Responsibility | Currently | Belongs in | Stage |
|---|---|---|---|---|
| 1 | Derived-state checkpoint (cards, holder ledgers, tombstones, CPMM cursors, resume watermark) | `registry:*` hashes/sets | **`st-state` checkpoint** (PVC + Blob mirror), keyed by chain cursor | 3 |
| 2 | Trigger input for bots; copy-trade and wallet-balance inputs | `signals:trades`, `grpc:wallet:*`, `grpc:botwallet:*` pub/sub | **canonical log** (`evt.{chain}`) | 2–3 |
| 3 | Bot notifications and gamification awards | `bots:events:critical` pub/sub, `leaderboard:*` zsets | **Postgres** rows first, Redis as hint/cache | 0 (awards) / 3 |
| 4 | Swap idempotency and prepared-swap intents | `swap:idem`, `swap:intent` | **Postgres** `order_intents` | 0 |
| 5 | Bot control commands in flight | `botcmd` stream without AOF | **Postgres** queue (`SKIP LOCKED`) | 0 (command rows written first) / 3 (stream retired) |
| 5b | Leader leases and fencing epochs | `*:leader` keys, unfenced or Lua-fenced | **Kubernetes `Lease`** + **Postgres** epoch sequence | 3 |
| 6 | Backfill and heal progress; backfill work queue | `backfill7d:*`, `heal:*`, `backfill:trade_pending` | **Postgres** control tables | 3 |
| 7 | Creator → created-tokens index | `wallet:created:*` | **ClickHouse** `creates` by creator | 3 |
| 8 | "What happened on the wire" values (`stats`, `bar`, `cohort_update`, `status` on EVM) | pub/sub only | **`st-state`** (recomputable) + ClickHouse rollups for history | 3 |
| 9 | Testing-environment seed data | `redis-seed-replica` copying staging's 1.4 GB keyspace | **raw spool / canonical log** replay (ADR-013) | 2 |

---

## 5. Failure posture: today vs target

Target = after Stage 3: Redis is `redis-rt` only. **In no target row does a Redis failure halt trading or lose data.**

### 5.1 Redis process dead (fast connection errors)

| Class | Today (B §B2 3.1, §B1 6) | Target |
|---|---|---|
| Bus | ws planes silent, no replay; bot fills lost on the wire; st-botd receives no signals and **stops buying**; indexer loses lease and **exits 70**; new pods of st-api/ws/botd **cannot boot** | frames STALE, ws clients resync from st-market snapshot on return; **ingest, log, sink, state keep running**; bots unaffected (read the log); every service boots without Redis and reports degraded |
| Leases | indexer exits; st-api sticky leaders keep running; followers stay followers | unaffected (Kubernetes `Lease`; epochs in PG) |
| Money | `/prepare` fails; `swap:idem` **fails open** (retry can double-execute); rate limits fail open; manual buy/sell commands lost | unaffected: intents, idempotency and `bot_commands` in PG; rate limits degrade to in-process limiters |
| Checkpoints | snapshot/ledger flush fails; checkpoints unreachable | n/a — none in Redis |
| Caches | fall through to RPC / DexScreener / Jupiter (credit + latency) | same, with per-chain provider budgets and circuit breakers |

### 5.2 Redis restarts empty (PVC lost, or staging/testing with no persistence)

| Class | Today (B §B2 3.2, §B1 6) | Target |
|---|---|---|
| Bus | fine after reconnect | same |
| Leases | brief multi-leader race; sticky st-api leader keeps leading | n/a (not in Redis) |
| Money | `botcmd` group recreated at `$` ⇒ **PEL silently gone**; `swap:intent` lost ⇒ **landed trade never recorded**; in-flight `swap:idem` claims vanish ⇒ retry re-executes; (wallet ledger, if enabled, over-credits headroom) | n/a (not in Redis) |
| Checkpoints / sole copies | snapshot partial ≤1 h; `closed_mints` lost ⇒ closed mints resurrect; `backfill7d:*` lost ⇒ full 7-day re-walk (Helius credits); `backfill:trade_pending` lost; `registry:ledger` lost ⇒ cohort re-walk; `cpmm_watch` cursors lost; period and all-time **leaderboards gone permanently**; `wallet:created` empty for historical creators | nothing to lose: checkpoints in `st-state`, cursors/queues/awards in PG, creator index in CH. An empty restart is the **normal** restart of `redis-rt` |
| Interest sets | EVM wanted set read as empty ⇒ ledgers of older tokens retired immediately | `st-state` treats an empty read after a Redis restart as "unknown", keeps its current set until TTL |

### 5.3 Redis restored from RDB (prod default today, ≤15 min stale)

| Class | Today (B §B2 3.3 — not analysed anywhere in the repo before) | Target |
|---|---|---|
| Money | `botcmd` last-delivered-id rewinds ⇒ **up to 15 min of commands re-delivered**; only the RAM seq fence (if st-botd did not restart) and a 30 s age gate on manual orders protect it | n/a: `redis-rt` is never restored; commands are PG rows deduped by id |
| Checkpoints | `registry:snapshot` resurrects ≤15 min stale and must be overwritten | n/a |
| Leases | expired keys discarded on load | n/a |
| Idempotency | stale `swap:idem` outcomes replay correctly | n/a (PG) |

### 5.4 Partition / black-hole (packets dropped; node live-migration class)

| Class | Today (B §B2 3.4) | Target |
|---|---|---|
| All | **no response timeouts**: every Redis await hangs for minutes; fail-open and fail-closed postures **never fire**; st-api requests stall holding tasks; all `botcmd` XADDs queue behind one `AsyncMutex`; EVM ingest main loop stalls on the wanted-set read | every call has a deadline (§6); a timeout is an error; bus consumers go STALE, limiters go local |
| Leases | sticky st-api leader + a new leader on the reachable side ⇒ **double leader, no fencing** | Kubernetes `Lease` renew with deadline; step down on renew failure; every leader-gated writer carries the PG-minted epoch and is refused on mismatch (event producer epoch, PG epoch column) |
| Bots | status keys expire ⇒ st-api marks engine offline while it may still trade | bot liveness from PG heartbeat (`bot_engine_heartbeat` exists) with Redis as cache |
| Regions | (hypothetical) splitting the single Redis per region breaks `swap:idem`, `swap:intent:lock`, `coord:adm`, 6 st-api leader locks, `rl:*`, `wt:recon:budget` | none of these live in Redis any more; each region's `redis-rt` is independent by design |

---

## 6. Client rules (every service, enforced in a shared `st-redis` wrapper)

1. **Timeouts.**
   - Response timeout 250 ms for commands; connect timeout 2 s.
   - Every `.await` on Redis is under a deadline; a timeout counts as an error.
2. **Bounded push consumers.**
   - Subscriptions use RESP3 push (or `get_async_pubsub` with a forwarding task).
   - Frames go into a **byte-bounded** channel (budget per subscription, e.g. 8–32 MB).
   - On overflow: drop, meter `redis_push_dropped_total{channel}`, and mark the subscription as owing a resync.
   - **No unbounded buffers anywhere** (the OOM class).
3. **Resync contract.**
   - Every bus channel carries `(epoch, seq|tick)`.
   - A gap, a reconnect or a dropped frame triggers a resync from the owner (st-market snapshot for boards and rooms; PG `since_id` for user events).
   - A ws-server subscriber reconnect **owes a resync to its sessions**; today it sends none (A §3b).
4. **Boot.** No service exits because Redis is unreachable; it boots degraded.
5. **Money never depends on Redis.** Idempotency, intents, commands, leases and epochs are not in Redis. A Redis error on a money route only degrades rate limiting to the in-process limiter.
6. **One subscriber per plane per pod.** No service subscribes to a firehose to extract one scalar (st-api `price_publisher` today).
7. **Namespacing.** `{chain}:…` for chain-scoped keys and channels; Solana gets `solana:` in new code, with unprefixed aliases for one release.
8. **Security.** ACL user per service and TLS in-cluster (`security-and-isolation.md`); no persistence means no on-disk data to protect.
9. **Metrics** per client: command latency histogram, timeouts, reconnects, push drops, local-limiter fallbacks, bytes in/out per channel family.

---

## 7. Per-region implications

- **Never replicate Redis across regions.** A replica ships the entire bus (losing interest filtering). Each region — home and edges — runs an **independent `redis-rt`**, filled locally (home: `st-state` publishes; edges: the `rt.{chain}` consumer, `multi-region-architecture.md`).
- **No coordination keys exist in any Redis**, so there is nothing to keep home-only in Redis. Leadership is a Kubernetes `Lease` per cluster; epochs come from the single Postgres, so a standby-home promotion in another cluster still mints a strictly higher epoch.
- **Rate limits:** per region on `redis-rt` with local fallback, plus Cloudflare edge limits. Money routes are home-pinned (`multi-region-architecture.md`), so their limits are effectively global; paid-provider budgets live in Postgres.
- **Money is never split:** intents, idempotency and `bot_commands` are Postgres rows with one writer.
- **`REGION` is renamed** (`BOT_SHARD`) before any geographic region variable is introduced. Today it means bot shard and defaults to `us-east` in Frankfurt (C §4), so a geographic `REGION` would silently re-route `botcmd:{region}`.

---

## 8. Migration steps, in order

Stage mapping follows `migration-plan.md`: Stage 0 = safety floor; Stage 2 = durable boundary; Stage 3 = split monolith, Redis reduced to `redis-rt` only.

| Step | Stage | What | Depends on | Validation | Rollback |
|---|---|---|---|---|---|
| **R1** | 0 | **Stop publishing aggregate `bots:events`** (st-botd `spawn_bot_events_publisher`, st-api `publish_dual`, `portfolio_pnl::publish_bots_event`); delete the 11 dead subscriptions and the dead `birdeye:sub_ref` write; delete `st-cache` | nothing (no prod consumer, B §B2 2.2) | measure ingress before/after. **The effect is unquantified**: the claim that bot fan-out dominates the 44.7 MB/s ingress is INFERENCE from a truncated 10 s sample (≥ 1.36 MB/s aggregate + ~1.1 MB/s per-bot measured; ~5.8 k msg/s from code trace), and lifetime averages (in 37.4 / out 56.0 MB/s) do not match that split; per-user ws delivery unchanged | re-enable flag |
| **R2** | 0 | Client timeouts + byte-bounded push consumers in a shared wrapper, all `get_async_pubsub` sites; st-api `price_publisher` stops draining `pulse:events` on non-leader replicas; ws subscriber reconnect owes a resync | nothing | 24 h soak with a 5× publish burst: RSS flat on st-api/ws; black-hole drill (iptables drop to redis) ⇒ timeouts fire in < 2 s, fail postures observed | per service flag |
| **R3** | 0 | Prod Redis capacity, **without AOF**: raise the container memory limit **3.5 Gi → 5 Gi and `maxmemory` 2000mb → 2.9 GB together**, preserving the repo invariant `maxmemory ≤ limit / 1.7` (RDB-fork copy-on-write must never trip the OOM killer; `k8s/frankfurt/data/redis.yaml` comments); change the `RedisLimitMaxmemoryDrift` / `RedisMaxmemoryNotManifest` alert-rule constant **in the same PR**; confirm node headroom (dataarm8 ~17 GiB free, D §6.1); pin image tag; set `client-output-buffer-limit pubsub` explicitly; restore ft-1/staging persistence (`save 900 1`) because those instances still carry sole copies until Stage 3. **Do not enable AOF now**: the 820 MB snapshot hash is rewritten every second (≈ 1.8 MB/s of AOF, DERIVED from 1,345 hset/s × ~1.37 KB), onto an 8 Gi PVC, on the node shared with the indexer (review C14) | nothing | **Stage 0 exit criterion for Redis: no `maxmemory` hit and 0 `client_output_buffer_limit_disconnections` increments for 7 d.** (A "≥ 40 % headroom" criterion is unreachable until the 1.06 GB snapshot + ledger leave in Stage 3; review C13) | limit + maxmemory + alert constant reverted together |
| **R4** | 0 | `swap:idem` fail-closed immediately; then move idempotency and prepared intents to PG `order_intents` (prior P0) | money track; Postgres budget (T18) | fault injection: Redis down/black-holed during swap ⇒ 0 duplicate submits, 0 unrecorded landed trades | `ORDER_INTENTS=off` (idem stays fail-closed) |
| **R5** | 0 | Bot control commands written as PG rows before `XADD`; st-botd dedupes by command id; dead-letter after N failures | nothing | RDB-restore drill replays 0 commands | flag |
| **R6** | 0 | Leaderboard awards to a PG award log; zsets rebuilt from it | nothing | rebuild drill: wipe zsets ⇒ identical rankings | dual-write kept one release |
| **R7** | 0 (EVM hygiene) | EVM wanted-set read moved off the ingest main loop with a deadline; empty-after-restart treated as unknown | nothing | Redis black-hole on ft-1 ⇒ `behind=` stays 8 | revert |
| **R8** | 3 | **Leadership off Redis**: Kubernetes `Lease` for `ingest-{chain}`, `state-{chain}`, st-api writers and the other leader loops; fencing epoch from a PG sequence at acquisition, stamped on events and leader-gated PG writes; **`botcmd` stream retired** in favour of the `bot_commands` PG queue (`SKIP LOCKED`); money-route rate limits get the in-process fallback | R5; Kubernetes RBAC for Lease objects | lease-holder kill ⇒ new leader ≤ 15 s with a strictly higher epoch; partition drill ⇒ stale-epoch writes rejected; Redis killed during trading ⇒ 0 refused trades | re-enable Redis leader keys (flag) |
| **R9** | 3 | `st-state` publishes `{chain}:board`, `{chain}:room:events`, scalar `{chain}:price:{token}`; st-api price rung reads scalar keys, not `registry:snapshot` | `st-state` (ADR-011) | st-api price-read parity 7 d | flag `PRICE_SOURCE=snapshot` |
| **R10** | 2–3 | Bots, copy-trade and wallet-balance consumers read the canonical log; `signals:trades`, `grpc:botwallet:*` retired; `grpc:wallet:*` display-only | canonical log (Stage 2) | paper-bot decision parity vs pub/sub 7 d; 0 duplicate intents | `BOT_INPUT=pubsub` |
| **R11** | 3 | Notifications Postgres-first; `bots:events:critical` becomes a hint | nothing | notification rows = `bot_trades` rows per day | revert |
| **R12** | 3 | `registry:snapshot`/`ledger`/`meta`/`closed_mints`/`cpmm_watch` writes disabled then deleted; `backfill7d:*`, `heal:*`, `backfill:trade_pending`, `wt:recon:budget:*` to PG; `wallet:created:*` served from CH; `redis-seed-replica` and tenant snapshot seeding removed (tenants replay from log/spool); **all Redis persistence switched off** (it is now `redis-rt`) | `st-state` checkpoint; R8, R9 | Redis wiped ⇒ no state lost, boards converge from checkpoint + log in ≤ 60 s; backfill cursor survives Redis wipe | `STATE_SOURCE=inline` for one release |

R1–R7 need no new platform component and close the incident classes Redis has actually caused (OOM from unbounded consumers; `maxmemory` corruption; fail-open money; silent command loss). R8–R12 make "Redis down = staleness, never loss, never a trading halt" true.

---

## 9. Sizing after migration

| Instance | Holds | Estimate | Basis |
|---|---|---|---|
| `redis-rt` (home) | bus channels (no memory beyond client output buffers), scalar hot state `{chain}:price:{token}` etc. (~50 B × live tokens: 858 k Solana cards → ~43 MB), caches with TTL, interest sets, non-money rate-limit windows | **~0.5–1 GB** for today's chain set, dominated by TTL caches | DERIVED: 858,000 × 50 B ≈ 42.9 MB; caches measured within today's 1.46 G minus 1.06 G checkpoint |
| `redis-rt` (edge) | client output buffers + scalar state for served chains + caches | **< 256 MB** | no caches of user data at edges beyond TTL reads |
| Postgres additions | `bot_commands`, `order_intents`, epochs, award log, backfill cursors, recon budgets | row rates in `scaling-and-capacity-model.md` (T18) | commands ~41 in flight today; intents ≈ orders/day; epochs per lease acquisition |

Scaling: `redis-rt` shards by chain (separate instance per heavy chain) when it exceeds ~50 % of one core or ~100 k msg/s.

---

## 10. What Redis must never become again

- The persistence of anything that is not rebuildable from the canonical log, the raw spool, ClickHouse or Postgres.
- A transport for a consumer that must not lose messages (bots, copy-trade, balance truth, notifications, awards).
- A guard for money in any form: idempotency, intents, command delivery, leases or fencing epochs.
- Replicated across regions.
- A dependency that a service must reach to **boot**, or that trading must reach to **trade**.
- A client with unbounded buffers or no timeouts.
- A place where traffic is published without a consumer, or where one service drains a firehose for one scalar.
- Larger than its `maxmemory ≤ limit/1.7` invariant while any persistence remains (until Stage 3).
