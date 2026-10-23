# B-part: Redis — user-linked key inventory for account deletion (TRE-3503)

Source: `/home/anand/TrenchersAI/st-wt-deldesign` @ origin/dev 49d07600f (all paths below relative to `crates/` unless noted), `/home/anand/TrenchersAI/trenchers-ops` @ ca56fc5. Read-only. Tags: **V** = VERIFIED in code/config, **I** = INFERRED.

## 0. Deployment facts that frame everything

- Prod Redis is ONE `redis:7-alpine` StatefulSet pod (`replicas: 1`), **AOF off, RDB `save "900 1"`** to an 8Gi PVC, `maxmemory 2000mb`, `noeviction` — `k8s/frankfurt/data/redis.yaml:6-15,23,87-95,146-149,229` (V). There's no prod replica (the staging `redis-seed-replica` is staging-only, `k8s/staging/apps/redis-seed-replica.yaml:1-35`) (V). I found no Velero/VolumeSnapshot backup of the Redis PVC in `k8s/frankfurt` (I: Azure-level disk snapshots not checked). **Consequence:** a `DEL`/`ZREM` leaves the on-disk `dump.rdb` at the next RDB rewrite (≤15 min after the change). Nothing else keeps a copy.
- The header comment says: "no durable money state lives here — that's in Postgres" (`redis.yaml:7-9`). That holds for user data too: **no Redis key is the system of record for any user fact.** Everything is cache, lease, rate window, dedup guard, ephemeral pub/sub, or a derived ranking.
- **No auth or session state lives in Redis.** JWTs are stateless HS256 (access 24h, refresh window 30d: `st-users/src/jwt.rs:15,17`). Every authenticated request re-loads the user row. `require_auth` → `session_admitted` → `user_repo.get_by_id` returns 401 when the row is missing (`st-api/src/middleware.rs:80-106,122-127`). `/auth/refresh` does the same (`st-api/src/routes/auth.rs:582-587`). So once the Postgres row is gone (or `get_by_id` filters it), **a still-valid JWT can't re-create any per-user Redis key through the REST API** (V). Exception: **st-ws-server has no Postgres, only Redis** (`st-common/src/ops_view.rs:6`). A deleted user's open socket, or a new handshake with an unexpired JWT, is not existence-checked there (I: ws-server code not read in depth). Nothing is persisted, but the socket can stay subscribed to `bots:events:{uuid}` and any wallet streams for up to 24h. There's **no per-user WS kick mechanism** (grep for kick/revoke/disconnect_user found only slow-client logic, V). The `ops_view:control` "drop sessions" pattern (`st-common/src/ops_view.rs:18-21`) is the template to copy.
- **st-ai** (Python) uses Redis for exactly one thing: the AI-chat sliding window `rl:user:{uuid}:ai_chat` (`st-ai/src/st_ai/api/limits.py:118`, EXPIRE window+1 at `:105`) (V).
- **trenchers-ops has no Redis client.** There's no redis dependency in `package.json`. `src/` only reads `redis_*` Prometheus metrics (`src/lib/infra-day.ts:709-715`), and `src/lib/alert-events.ts:5` says "in-process is enough; multi-instance would need Redis" (V).
- `st-cache` (`cache:{prefix}:{k}`) has **zero consumers** (no crate depends on it) (V). `st-users`, `st-support`, `st-privacy`, `st-signing` and `st-wallet-tracking` have no Redis usage (V).
- No Redis key is built from an **email, Privy DID, username or X handle**. A grep for `format!("...{email|did|handle|username...}")` came back empty (V). User linkage is always the **user UUID**, a **bot UUID**, or a **Solana wallet address**.

## 1. Key inventory (user-linked families only)

TTL "NONE" = durable. "Erase" = what a deletion job would have to do.

### 1a. Keyed by user UUID — exact key known

| Key pattern | Type | Content / user data | TTL | Writer → reader | Erase |
|---|---|---|---|---|---|
| `rl:user:{uuid}:{group}` (groups trade/read/export/paper_request/prepare_warm/fleet_stats), `rl:user:{uuid}:ai_chat` | ZSET of `{ts}:{rand}` | only the UUID in the key | window+1s: max **3601s** (export/paper_request) — `st-api/src/rate_limit.rs:66-88,170-172,204`; ai_chat `st-ai/.../limits.py:105,118` | st-api rate limiter, st-ai | age out |
| `rl:user:authuser:{uuid}:auth_attempt` | ZSET | UUID | 61s — `routes/auth.rs:634,673` | st-api `/auth/*` | age out |
| `swallet:nonce:{uuid}` | string | nonce | **300s** — `st-api/src/session_wallets.rs:144,147,184` | st-api | age out |
| `ai:live_confirm:{uuid}:{token}`, `ai:live_confirm_ix:{uuid}` (ZSET of tokens) | string / ZSET | mint time | **300s**, index re-EXPIREd 300s — `st-api/src/live_confirm.rs:64,98,102,808` | st-api live-trade confirm | age out |
| `ai:spawn_key:{uuid}:{key}` (also used by arena clone `arena-clone:{key}` — `routes/arena_clone.rs:210,321`) | string | bot_id replay | **300s** — `live_confirm.rs:76,109,448-449` | st-api | age out |
| `ai:mint_lock:{uuid}` | string lease | token | **30s** — `live_confirm.rs:82,117,551` | st-api | age out |
| `swap:intent:{uuid}:{intent}`, `swap:intent:lock:{uuid}:{intent}` | string (JSON intent: wallet, mint, amounts, blockhash) | wallet addr + trade params | **900s** (speculative 200s) — `st-api/src/client_signing.rs:1119,1133,1454,1460,1500-1506` | st-api client-signing | age out |
| `swap:idem:{[prep:]}{uuid}:{key}` | string state machine (replayed swap outcome) | trade outcome | **900s** — `st-api/src/swap_idempotency.rs:69,197,230` | st-api `/trade/swap` | age out |
| `rewards:v1:{uuid}` | string (JSON rewards summary) | reward balances | **60s** — `routes/rewards.rs:72,75,464`; DEL helper at `:967,:1080` | st-api | age out (or reuse DEL) |
| `alert:rl:{uuid}:{alert_type}` | string | none beyond key | **60s** — `st-api/src/alerts.rs:73,585,591`; `portfolio_snapshot.rs:43,641,647` | st-api alerts | age out |
| `trackers:balrefresh:{uuid}` | string guard | — | **45s / 300s** (laserstream) — `routes/trackers.rs:102-103,153` | st-api | age out |
| `trackers:transfers:{uuid}` | string (JSON transfers of the user's tracked wallets) | tracked wallet addrs, amounts | **60s** — `trackers.rs:285,423` | st-api | age out |
| `trackers:monitor:{uuid}`, `:fresh`, `:backfilled` | string (JSON Monitor cards; may include user-assigned wallet labels = free text, I) | tracked wallets, positions | **300s / 45s / 3600s** — `trackers.rs:562-581` | st-api | age out |
| `trackers:scan:{uuid}:{wallet}`, `trackers:scancore:{uuid}:{wallet}`, `trackers:scan:balance:{uuid}:{wallet}` | string JSON | wallet scan | **300s / 30s / 60s** — `trackers.rs:796-806,1237,1359,1532` | st-api | age out |
| `tracker:bf:{uuid}:{wallet}` | string one-shot guard | UUID+wallet in key | **6h** — `st-api/src/wallet_tracker.rs:2066-2074`; DEL helper `release_backfill_guard` `:2021-2031` | st-api | age out (≤6h) |
| `tracker:wspub:{wallet}:{sig}:{uuid}` | string dedup | — | **120s** — `wallet_tracker.rs:598,1991` | st-api | age out |
| `wt:recon:user:{day}:{uuid}`, `wt:prewarm:user:{day}:{uuid}` | counter | — | **172800s (2d)** — `st-api/src/wallet_ledger/reconcile.rs:1477-1489,1525-1535` | st-api wallet ledger | age out (≤2d) |
| **`walletfree:{uuid}`, `walletinflight:{uuid}` (HASH `reservation_id→state:amount`), `walletseq:{uuid}`, `walletfloor:{uuid}` (HASH `bot_id→lamports`)** | string/hash | balance, reservations, bot ids | **NONE** — `st-sniper/src/wallet_ledger.rs:1307-1320`; the only DEL is test cleanup `:2844-2853` | st-sniper engine inside st-botd (`bot_engine.rs:3400`) | **DEL 4 exact keys** after bots are stopped. **Prod probably has none:** the backend defaults to InMemory (`st-sniper/src/wallet_ledger_bootguard.rs:67-71`), and the prod `trenchers-secrets` has no `WALLET_LEDGER_BACKEND` key (V, key-name listing 2026-09-12). Stale keys from earlier experiments are possible (I). |

### 1b. User UUID as a MEMBER inside a shared structure (needs ZREM/SREM, not DEL)

| Key | Type | Member | TTL / self-cleaning | Erase |
|---|---|---|---|---|
| **`leaderboard:alltime`, `leaderboard:manual:alltime`, `leaderboard:bots:alltime`** | ZSET, score = gold×10^10 | user UUID | **NONE — "Never expires"** — `st-gamification/src/leaderboard.rs:93,209` | **MUST ZREM** from all 3 |
| `leaderboard:{,manual:,bots:}daily:{YYYY-MM-DD}` | ZSET | UUID | EXPIRE **2d**, refreshed on every write — `leaderboard.rs:87,201` | ZREM (today + yesterday) or let age out |
| `leaderboard:{,manual:,bots:}weekly:{GGGG-Www}` | ZSET | UUID | **14d** — `:88-90,204` | ZREM current + 2 prior weeks |
| `leaderboard:{,manual:,bots:}monthly:{YYYY-MM}` | ZSET | UUID | **62d** — `:92,207` | ZREM current + 2 prior months |
| `swap:intent:open` | ZSET, score = blockhash expiry | `{uuid}:{intent_id}` | no key TTL. Members are swept by `close_open_intent`/sweeper (`client_signing.rs:1466-1471,1521-1526,1646-1656,1776-1784`), so they self-drain in minutes | age out |
| `portfolio:active` | ZSET, score = expiry | UUID | no key TTL; members pruned by `ZREMRANGEBYSCORE` every ticker pass, **90s** logical — `st-api/src/portfolio_pnl.rs:90,93,205,228` | age out |
| `portfolio:pnl:dirty` | SET | UUID | no TTL; `SPOP`-drained every 2s tick by the leader (`portfolio_pnl.rs:130,1120,1239-1247`). Lingers only if the leader is down | age out (optional SREM) |

The leaderboard is **public and unauthenticated**. `/leaderboard/{period}` sits in the public router (`st-api/src/router.rs:173-175`), and `get_top_on` returns raw `user_id` UUIDs with gold (`leaderboard.rs:219-256`, `routes/gamification.rs:291-302`). `attach_point_split` only enriches from Postgres and **doesn't filter out UUIDs whose user row is gone** (`routes/gamification.rs:46-64`) (V). So without an explicit ZREM, a deleted account keeps a permanent public rank slot (an orphan UUID with a score) on the all-time boards.

### 1c. Keyed by bot UUID (owner linkage via Postgres only)

| Key | Content | TTL | Erase |
|---|---|---|---|
| `botd:watching:{bot_id}`, `botd:watching_doc:{bot_id}` | watch candidates (mints), buys-paused state | **15s** (`st-common/src/bot_channels.rs:253,275,490`); DEL'd when emptied (`st-botd/src/status.rs:300-330`) | age out once the bot is stopped |
| `botd:status:{region}` | `running_bot_ids`, `buys_paused` map (`bot_channels.rs:432-453`) | **120s**, rewritten every 2s (`:487`) | self-heals when the bot stops |
| `coord:adm:{mint}` | ZSET members `{bot_id}|sol|priority` | sliding-window PEXPIRE (`st-sniper/src/coordinator.rs:326,344`) | age out |
| **`botcmd:{region}` (Redis STREAM)** | `ControlCommand` JSON: **user_id**, bot_id, action, mint, delta_lamports, size override, client_attempt_id (`bot_channels.rs:285-363`) | **no TTL; `XADD MAXLEN ~ 10000`** (`st-api/src/botd_control.rs:52,708-712,827-831`); consumer group `XREADGROUP`/`XACK` (`st-botd/src/control.rs:12,610`) | ages out by **volume, not time** (the last ~10k lifecycle commands). SHOULD: either accept it, or `XRANGE` + `XDEL` the entries whose payload carries the user_id (≤10k entries, cheap). The deletion flow's own `stop` commands will carry the user_id too |

### 1d. Keyed by wallet address (could be the user's own Privy/funding wallet)

These are caches of **public on-chain data**. A wallet address is personal data only through the account link, which lives in Postgres.

| Key | Content | TTL |
|---|---|---|
| `chain:sol:{wallet}`, `chain:spl:{wallet}`, `chain:spl:gen:{wallet}` | balances / token accounts | 15s/30s logical ×4 physical = **60s/120s**, gen 240s (`st-api/src/wallet_chain_cache.rs:58,64,69,72-93,188,1191`). Helper: `invalidate(redis, wallet, durable)` `:1214` / `invalidate_spl` `:1178` |
| `wallets:solbal:{wallet}` | lamports | **10s** (`routes/wallets.rs:275,302`) |
| `rl:user:addr:{wallet}:read` | rate window | 61s (`routes/wallets.rs:311`) |
| `portfolio:swaphist:{wallet}` / `portfolio:transfers[:v2]:{wallet}` | swap / transfer history pages | 90s×3=**270s** / 60s×3=**180s** (`routes/portfolio.rs:583,594,692,4015,4064-4065`) |
| `trackers:transfersw:{addr}`, `trackers:scanw:{addr}`, `trackers:scanwcore:{addr}` | wallet scans | 60s / 300s / 30s (`trackers.rs:520,822,1397`) |
| `tracker:balrefresh:wallet:{wallet}` | 30s debounce | `wallet_tracker.rs:1590-1591` |
| `wt:recon:lock:{wallet}` | lock | 900s (`reconcile.rs:1342,1388`) |
| `wt:warm:{wallet}` | cooldown | 300s default (`reconcile.rs:159,1548`) |
| `ai:market:walletwarm:{wallet}` | guard | 300s (`routes/internal_ai.rs:3200,3209`) |
| `wallet:created:{creator}` | ZSET of mints the wallet launched | **30d** (`providers/pumpportal_subs.rs:674-679`; `st-indexer/src/fanout/wallet_index.rs:109-116`). Public on-chain creator data, platform-wide, not account data → RETAIN |

### 1e. Pub/sub channels carrying user ids / wallets (no retention)

Redis pub/sub keeps nothing: a message not delivered to a live subscriber is dropped. Nothing to erase, but these are the paths to stop publishing for a deleted user:

- `bots:events` (aggregate), `bots:events:{uuid}` (per-user), `bots:events:critical` — full `TradingEvent` JSON with user_id/bot_id/wallet (`bot_channels.rs:41,68,93,205`; producer `st-botd/src/events.rs:452-502`). Stops once the user's bots stop.
- `grpc:wallet:{wallet}`, `grpc:botwallet:{pubkey}`, `grpc:account:{pubkey}` — indexer → st-api/copytrade (`st-bus/src/events.rs:227-230`, `fanout.rs:332`).
- `wallets:control` — `{"action":"add|remove","wallet":…}` to st-indexerd (`st-api/src/wallet_tracker.rs:67,640-655`; `st-copytrade/src/engine.rs:45,121`; consumer `st-indexer/src/bin/st-indexerd.rs:11534`). **The indexer's tracked, own and bot wallet sets are IN-MEMORY and reseeded from Postgres every ~60s** (`st-indexerd.rs:9737-9770`; `wallet_tracker.rs:660`) (V). Deleting the Postgres rows (tracked_wallets / privy_wallets / bot_wallets / copy_targets) removes the wallets from the LaserStream filter within about 60s. An explicit `remove` publish makes it immediate.
- `x:events` (public tweet text per handle), `x:control` (`{action, handle_id}`) — `st-api/src/xtracker.rs:36,38,128-145`. `x:top_subscriptions` is an aggregate of handles with counts, no user ids, 60s (`routes/x.rs:45,618-637`).

### 1f. Not user data (checked and excluded)

Token and market state: `registry:*`, `tokens:*`, `pumpswap:*`, `meteora:*`, `dbc:*`, `hs:*`, `price:*`, `fee:*`, `supply:*`, `das:*`, `security:full:*`, `kols:leaderboard:*` / `kols:pnl:day:*` (public KOL data from kolscan), `heal:*`, `backfill:*`. Plus leader locks (`indexer:leader`, `walletstream:leader`, `portfolio:pnl:leader`, `xtracker:leader`, `deposit:ledger:leader`, `kolscan:warm:leader`) and `ops_view:enabled`/`ops_view:control` (a global flag mirror, `st-common/src/ops_view.rs:22-33`).

## 2. Durable keys that would keep a deleted user's id forever

1. **`leaderboard:alltime`, `leaderboard:manual:alltime`, `leaderboard:bots:alltime`**: no TTL, publicly served, no removal code anywhere (`grep ZREM` in st-gamification and st-api finds none for leaderboards) (V). **This is the one real MUST in Redis.**
2. The periodic leaderboards (daily/weekly/monthly) do expire, but only 2d/14d/62d **after the last write to that period** (the TTL is re-applied on every ZINCRBY). A user deleted mid-month stays on that month's public board for up to ~3 months.
3. `walletfree/walletinflight/walletseq/walletfloor:{uuid}`: durable, but most likely unused in prod (InMemory backend). DEL them defensively.
4. `botcmd:{region}` stream: no TTL. Bounded at ~10k entries, so the user_id disappears once enough later commands arrive.
5. `swap:intent:open`, `portfolio:active`, `portfolio:pnl:dirty` have no key TTL but self-drain within seconds to minutes.

Everything else carries a TTL of **≤ 6h**, except the wt budget counters (2d) and `wallet:created` (30d, public chain data).

## 3. Erase mechanics

- **Exact-key DEL is enough** for every per-user key in §1a. It isn't needed for correctness, though: all of them except the 4 sniper ledger keys expire within 6h (2d for wt counters), and REST can't re-create them after the Postgres row is gone. Recommendation: **don't SCAN `*{uuid}*`**. Prod has ~668MB+ of mostly registry keys (`redis.yaml:144-146`), so a full-keyspace SCAN MATCH is O(keyspace) for no benefit.
- **ZREM with computed key names** for the leaderboard: 3 boards × (alltime + daily today/yesterday/day-before + weekly cur/-1/-2 + monthly cur/-1/-2) ≈ 30 `ZREM leaderboard:… {uuid}` in one pipeline. ZREM on a missing key is a no-op, so it's idempotent and safe to retry. Key-name logic is in `Period::redis_key_for` (`leaderboard.rs:84-95`), which should be made `pub` (or get a new `LeaderboardEngine::purge_user(uuid)`) so the formats can't drift.
- **Order dependency / re-population:** ZINCRBY re-adds the UUID on any later gold award. Sources are the user's own manual trades and bot trades (`st-gamification/src/points.rs:259,340,387`) and **referral commissions to the user as referrer** (`st-gamification/src/referral.rs:328,348`, where `c.referrer_id` is resolved from the Postgres referral chain). So the Redis purge has to run **after** bots are stopped and after the referral linkage is removed or guarded. Otherwise a referee's next trade writes the deleted referrer back onto the boards (I: depends on whether deletion hard-deletes or soft-deletes the referral rows).
- **Durable/retried step?** Redis writes are best-effort everywhere in this codebase, and the leaderboard ZREM is idempotent. Put it in the durable deletion job (outbox/retry) rather than inline in the HTTP handler: a Redis blip would otherwise leave the public all-time rank in place with nothing to retry it. The same step should DEL the 4 sniper ledger keys and optionally `XDEL` the user's `botcmd` entries.
- **Existing helpers to reuse:** `wallet_chain_cache::invalidate(redis, wallet, durable)` (`wallet_chain_cache.rs:1214`), `rewards` cache DEL (`routes/rewards.rs:967`), `release_backfill_guard` (`wallet_tracker.rs:2021`), `close_open_intent` (`client_signing.rs:1646`), and `WalletTracker::publish_control("remove", wallet)` (`wallet_tracker.rs:640`) plus its copytrade twin. **There's no per-user Redis purge helper today** (V: the full DEL/ZREM/SREM call-site list is in §5).
- **Disk:** after the purge, the next RDB save (≤15 min) rewrites `dump.rdb` without the data. No AOF and no replica (§0).

## 4. Verdicts

| Family | Verdict |
|---|---|
| All-time leaderboards (3 ZSETs) | **MUST erase** (ZREM). Public, durable, keyed by account id |
| Periodic leaderboards | **SHOULD erase** (ZREM). Public, survives up to ~3 months |
| Sniper wallet ledger (4 keys/user) | **SHOULD erase** (DEL). Durable, likely empty in prod |
| `botcmd:{region}` stream entries | **SHOULD pseudonymise/XDEL, or accept volume-based ageing** (document it) |
| Everything in §1a other than the ledger, plus §1b self-draining sets | **OK to age out**: TTL ≤6h (wt counters 2d), not recreatable once the Postgres row is gone |
| Wallet-keyed caches (§1d) | **OK to age out** (≤15 min, except 30d `wallet:created` = public chain data → RETAIN) |
| Pub/sub channels | Nothing stored. Stop producers: stop bots, remove tracked/copy/own wallets from Postgres (indexer reseeds in 60s) or publish `wallets:control remove` |
| ws-server live sockets | Not storage, but a gap: no existence check and no per-user kick. Model a kick on `ops_view:control` |

## 5. Appendix: every DEL/ZREM/SREM call site in st-api (proves there is no user purge)

`kol_scan_warmer.rs:181`, `das_verdict.rs:170`, `wallet_chain_cache.rs:1195,1266-1267`, `live_confirm.rs:347,468,520,737,796`, `wallet_tracker.rs:2030`, `client_signing.rs:1606,1648,1777`, `wallet_ledger/reconcile.rs:1408`, `providers/pumpportal_subs.rs:1032-1033`, `routes/rewards.rs:967,1080`. Plus `st-botd/src/status.rs:302,327-328` (watching keys) and `st-sniper/src/wallet_ledger.rs:2852` (test only).

## 6. Not verified live

A read-only `kubectl exec redis-cli` for aggregate counts (ZCARD of the all-time boards, XLEN of `botcmd:us-east`, EXISTS on `walletfree:*`) was **denied by the permission classifier** (production reads). Live cardinalities and how many days the 10k-entry `botcmd` window spans are therefore unknown. Also not verified: the Azure-level disk-snapshot policy on the Redis PVC.
