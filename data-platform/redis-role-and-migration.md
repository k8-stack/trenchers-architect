# Redis: role and migration

*Every Redis usage in the platform is inventoried in `research/code-inventory-redis.md` (≈70 key patterns/channels with producer, consumer, role, down/wipe behaviour) and `research/code-trace-solana-lane.md` §3. This document decides what stays, what moves, and in which order. Facts from Redis's own documentation are in `research/streaming-redis-multiregion-ingestion.md` §B.*

---

## 1. Verdict

**Redis stays.** It is the right tool for the in-region real-time leaf, scalar current state, fenced coordination and rate limiting, and it is nowhere near a throughput limit (0.13 cores, 25.8 k cmd/s, 5.6 MB/s out in prod). Three responsibilities it holds today are wrong for it and move; two it holds are money-critical and are kept but hardened; the rest is fine.

What Redis is today (`current-state-analysis.md` §2 Q9): cache, state store, queue, primary data source, synchronization mechanism and buffer — **all six**. The prod manifest's own summary ("leader lock + registry snapshot + pub/sub") understates it: it is also a durable work queue (`botcmd:{region}`), an authoritative money ledger (`walletfree`/`walletinflight`), and the only copy of an unsigned swap between `/prepare` and `/complete` (`swap:intent`).

## 2. The role table

| Responsibility | Today | Target | Why |
|---|---|---|---|
| **Pub/sub leaf for derived frames** (`board:{chain}`, `{chain}:room:events`, `bots:events:{user}`, `price:updates`, `fee:updates`, `blockhash:updates`, `tip:updates`, `ops_view:control`, `config:invalidate:*`) | yes, at-most-once, unbounded redis-rs consumers | **keep**, in-region only; per-chain channel naming everywhere (`board_pulse(chain)`, `room_events(chain)`, `signals_trades(chain)` exist with zero call sites — wire them); every consumer on the RESP3 push path with a **bounded** sender; relays subscribe only to chains they serve | Redis's own docs: pub/sub is fire-and-forget and slow subscribers are disconnected at 32 MB / 8 MB-60 s — exactly the loss-with-repair contract rev 5 already implements. Both recorded OOM incidents are the unbounded-consumer class. |
| **Scalar current state** (`state:{chain}:{token}` hash: price, mc, liq, holders, phase, version) | st-api `HMGET`s five fields out of the 1.5 GB gzip-per-card `registry:snapshot` | **new**: written on change by the state builder, ~50 B/token; replaces st-api's reads of the snapshot | a scalar hash is a cache; a gzip-JSON-per-card hash of the whole fold is a database |
| **Fold persistence** (`registry:snapshot`, `registry:ledger`, `registry:meta`, `registry:closed_mints`, `registry:cpmm_watch`) | the **only** persisted form of derived state; 1.5 GB prod, 849 MB ft-1; flushed every 1 s; the 2026-08-11 `maxmemory`+`denyoom` incident lost 465,945 cards; ft tenants seed their board by copying staging's hash | **remove** — the state builder checkpoints to a local PVC (redb) with per-partition cursors and the dedupe window; boot = checkpoint + replay ≤ 1 min; standby tails the log | derived state must be rebuildable from the durable log, not from a store with ≤1 s durability and async replication; at 25 chains this is 20+ GB of Redis for no reason (`scaling-and-capacity-model.md` §6) |
| **Event transport for durable consumers** (`signals:trades` for bots, `grpc:wallet:*` for the wallet writer, `bots:events` for the notification writer) | pub/sub, lossy | **move** to the log (bots, wallet writer) and to Postgres-first facts (notifications: row first, then push, `since_id` rehydrate — the pattern st-api's order executor already uses) | a durable consumer on a lossy bus is the definition of accidental loss (37.9 % of bot events lost class-blind today, measured 2026-09-11) |
| **Leader locks with fencing** (`indexer:leader` + Lua write fence + Postgres epoch) | correct and shipped for the indexer | **keep** for adapters and state builders (`{component}:leader:{chain}`), home region only | fencing exists; the standby design (2.4) depends on it |
| **Leader locks without fencing** (`st-api:writers:leader`, `portfolio:pnl:leader`, `deposit:ledger:leader`, `walletstream:leader`, `xtracker:leader`, `kolscan:warm:leader`) | availability-first, sticky, brief double-leader accepted | **keep**, home region only; add a fencing epoch to `walletstream:leader` (it gates a publisher) | acceptable for idempotent/best-effort work; never per region (N leaders = N× writes) |
| **Money headroom ledger** (`walletfree`/`walletinflight`/`walletfloor`/`walletseq` Lua) | authoritative, single-writer, no Postgres mirror; wipe ⇒ transient over-credit; `RESYNC_LUA` re-grounds from chain every 60 s | **keep**, home only, **fail closed**; add AOF `everysec` on the home Redis (today AOF is off everywhere) so a restart does not wipe `walletinflight` | it is the cross-replica serialization point for one user's one wallet; a per-region split is a textbook double-spend |
| **Money idempotency** (`swap:idem` SET NX — **fails open**; `swap:intent` — sole copy of the unsigned message; `swap:intent:lock`) | Redis | **move** `swap:idem` to Postgres `order_intents` (the prior P0); `swap:intent` stays in Redis (short-lived, user-scoped) but with AOF and fail-closed reads | `client_signing.rs:1129-1133` says it: when Redis fills, `swap:idem` "permits a double execution on the real trade path" |
| **Control stream** (`botcmd:{region}` Redis Stream, group `botd`, `XAUTOCLAIM min-idle 0`, `XACK` on Ok or Err) | AOF off ⇒ unconsumed commands lost on restart; manual buy/sell have no healer by design; a redelivery inside 30 s can re-apply | **keep** as the control stream; AOF `everysec`; `client_attempt_id` dedupe traced end-to-end; dead-letter after N failures | Redis Streams are fine for a low-volume control queue; they are not a fact log (RAM-bound retention, ≤1 s durability) |
| **Rate limits and budgets** (`rl:user:*`, `authip:*`, `wt:recon:*`, `alert:rl:*`) | Rust fails open, Python fails the turn | **keep**, home only; document that a per-region Redis multiplies every limit by the region count, so edge st-api forwards rate-limited routes home or uses a local limiter with a divided budget | — |
| **Pool address books on the swap path** (`pumpswap:pools`, `meteora:pools`, `chain:blockhash`) | written by the indexer, read by st-engine with a mandatory deadline; miss ⇒ decline to Jupiter; v1 path falls to a 2.2 s `getProgramAccounts` | **keep** (they are caches re-validated on chain); written by the state builder | correct posture already |
| **Pure caches** (`supply:*`, `das:*`, `security:*`, `chain:sol:*`, `tokens:*`, `kols:*`, `price:SOL_USD`, …) | safe to lose | **keep**; chain-namespaced where per-chain | — |
| **Cache-only-in-name** (`wallet:created:*` — 99.9 % of ft-1's keys, no backfill; `leaderboard:*` zsets — no reconciler, per-period rankings unrecoverable) | authoritative by accident | `wallet:created` → derived from `pulse.creates` (`creator` gets a skip index or a projection); `leaderboard:*` → per-award log in Postgres, zsets rebuilt from it | two more accidental databases |
| **Dead** (`birdeye:sub_ref`, `whale:trades`, `grpc:pump_trades`, `grpc:raydium_pools`, `trenches:row_update*`, `st-cache` crate, `pf:state:*`) | subscribed or exported, never produced | delete | noise in every `PUBSUB CHANNELS` listing and every incident |

## 3. Failure posture after the migration

| Redis event | Today | Target |
|---|---|---|
| Down at boot | st-api, st-ws-server, st-botd **hard-fail**; evm-indexer boots and retries | every service boots; the leaf is optional for ingest/log/sink/state; serving degrades (STALE) |
| Down at runtime | indexer loses lease and **exits 70**; WS dark; `swap:idem` and rate limits fail **open**; bot inputs stop | adapters, log, sink, builders continue; builders stop *publishing* on lease loss (not the process); relays `STALE` → snapshot on return; money paths fail **closed** (no headroom, no intent lock ⇒ refuse) |
| Wiped | registry cold (hours to a board; ft tenants re-seed from another environment); `walletinflight` over-credit; leaderboards gone; `wallet:created` gone | state rebuilt from checkpoint + log in ≤ 1 min; `walletinflight` survives via AOF (or is re-derived from open intents in Postgres); leaderboards rebuilt from the award log; `wallet:created` from ClickHouse |
| Full (`maxmemory`, `noeviction`) | snapshot flush rejected 98× over 2.5 h, then `HDEL` corrupted the snapshot (2026-08-11); `swap:idem` fails open | no multi-GB hash exists; the leaf's memory is client output buffers and scalar state; `maxmemory ≤ limit/1.7` alert stays |
| Split per region | double-spend (`walletfree`), double swap (`swap:idem`), N leaders | never split: edges run an **independent** Redis filled by a relay of derived frames; money and coordination stay home |

## 4. Migration, in order

| Step | What | Depends on | Validation | Rollback |
|---|---|---|---|---|
| R1 | Bounded push consumers: redis-rs ≥ 1.x, RESP3 push, bounded `mpsc::Sender` at all 13 `get_async_pubsub()` sites; drops metered (`redis_push_dropped_total`) + `resync` | nothing | 24 h soak with a 5× publish burst: RSS flat | per service |
| R2 | AOF `everysec` on the home Redis; `swap:idem` fail-closed until it moves | nothing | restart drill: `botcmd` PEL and `walletinflight` survive | config |
| R3 | Delete dead channels/keys; wire `board_pulse(chain)` / `room_events(chain)` / `signals_trades(chain)`; relays subscribe per chain | nothing | Solana channel bytes identical (existing test) | per change |
| R4 | `swap:idem` → Postgres `order_intents` (prior P0 step 0.1) | money-safety work | fault injection: 0 duplicate orders | `ORDER_INTENTS=off` |
| R5 | Notifications Postgres-first (`bots:events` no longer a durable input) | nothing | notification rows = `bot_trades` rows per day | revert |
| R6 | `state:{chain}:{token}` hash written by the builder; st-api reads it instead of `registry:snapshot` | state builder exists (in-process is fine) | parity of st-api price reads vs snapshot 7 d | flag |
| R7 | Builder checkpoint on PVC; `registry:snapshot` write disabled, then deleted; ft tenants seed from the log mirror, not from staging's Redis | log + out-of-process builder | Redis killed 5 min ⇒ ingest flat, boards `STALE` then converge; leader kill ⇒ standby ≤ 10 s | `STATE_SOURCE=inline` |
| R8 | Bots and wallet writer consume the log; `signals:trades` retired | log | decision parity 7 d on paper bots | `BOT_INPUT=pubsub` |
| R9 | `wallet:created` from ClickHouse; leaderboard award log | nothing | Dev-Tokens tab parity; leaderboard rebuild drill | — |

R1–R3 and R5 need none of the platform work and close the two incident classes Redis has actually caused (OOM via unbounded consumers; corruption via `maxmemory`). R4 is money and is first regardless. R6–R8 are the ones that make "Redis down = staleness, not loss" true.

## 5. Sizing

Prod today: 1.5 GB used, of which the snapshot is ~1 GB. After R7 the home leaf holds scalar state (600 k tokens × ~50 B ≈ 30 MB), pub/sub buffers, locks, streams, caches: **well under 512 MB** for one chain and linear-but-small per chain. Per-region leaf: buffers only. Redis stays single-threaded and that is fine; shard by chain only at > 100 k msg/s per instance or CPU > 50 % of a core.

## 6. What Redis must never become again

- The persistence of anything that is not rebuildable from the log or Postgres.
- A transport for a consumer that must not lose messages.
- Replicated across regions (a replica ships the whole bus and loses interest filtering; the money keys must not exist in two places).
- Larger than its `maxmemory`/1.7 invariant, or without AOF where it holds a stream or a ledger.
