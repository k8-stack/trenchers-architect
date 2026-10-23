# E — Runtime building blocks for account deletion (TRE-3503)

Researcher E. Scope: deployment topology, durable-job patterns, cross-service signalling,
rate limiting, auditing, existing user-lifecycle features, observability, migration/test
conventions, config/secrets/vendor clients, performance envelope.

Sources (read-only):
- backend `/home/anand/TrenchersAI/st-wt-deldesign` @ origin/dev `49d07600f` (paths below are relative to it)
- ops `/home/anand/TrenchersAI/trenchers-ops` @ `ca56fc5` (prefixed `ops:`)
- live prod, read-only: `kubectl get hpa,deploy` and Supabase MCP `SELECT`s against `pg_settings`, `pg_class`, `pg_stats`, `pg_constraint` (marked **LIVE**)

Legend: **VERIFIED** = read in code or config, or observed live. **INFERRED** = my reasoning or external knowledge that is not in the repo.

---

## 0. Summary

1. **There is no generic durable job queue in the Rust backend.** The closest real
   templates are the **tuner scheduler** (`tuner_runs` rows, partial-unique-index mutex,
   deadline reaper, leader-gated 60s tick, freshness-stamp alerts) and the
   **intent → submitted → confirmed + reconciler** ledgers (`bot_funding`, `rakeback_claims`).
   The only `FOR UPDATE SKIP LOCKED` worker queue (st-support, Python) has the classic
   "claim commits, then the lock is released, and a crash leaves `running` forever" bug.
2. **st-api already loads the `users` row on every authenticated request**
   (`session_admitted`), so a deleted or tombstoned user can be refused at **zero extra
   DB cost**. Once the row is gone, st-api already returns 401. st-ws-server, and st-api's
   own `/ws`, check **only the JWT signature**. A 24h token keeps working there.
3. **Bots stop through Postgres, not events.** st-botd re-reads `state='active'` every 10s
   and stops orphan tasks. The `botcmd:{region}` Redis Stream is only the fast path.
   `botd:status:{region}.running_bot_ids` gives a way to *verify* the stop before purging.
4. **A template already exists for pushing a revocation into a Postgres-less service:**
   the ops "view-as" kill switch. It uses a Redis mirror written as a lease, a pub/sub
   announce, and a 15s reconciliation sweep that drops sockets on st-ws-server.
5. **Sharp edges that break a naive design:**
   - Re-login silently creates a new account.
   - The FK graph both blocks and orphans a plain `DELETE FROM users`.
   - Heavy users have millions of rows, against a 120s `statement_timeout` on a Micro DB.
   - The rate limiter fails open.
   - Nothing writes a durable user-action audit trail.
   - st-api holds only *ingest* keys for PostHog and Mixpanel, and has no Privy delete call.

---

## 1. Deployment topology

### 1.1 Replicas (prod, Frankfurt AKS)

| Service | Replicas | How pinned | Evidence |
|---|---|---|---|
| st-api | **2 live** (HPA min 2 / max 3) | HPA, RollingUpdate maxSurge 1 / maxUnavailable 0 | LIVE `kubectl get hpa`; `k8s/frankfurt/apps/hpa.yaml:34,50`; `st-api.yaml:25-29`. The manifest comment "min 1, max 4" at `st-api.yaml:12` is stale. VERIFIED |
| st-ws-server | **2 live** (HPA 2–3) | HPA, no session affinity | LIVE; `hpa.yaml:75-76`; `st-ws-server.yaml:1-4`. VERIFIED |
| st-botd | **1** | `replicas: 1`, `strategy: Recreate`, no HPA/PDB; refuses multi-replica at boot | `st-botd.yaml:2-17`; `crates/st-botd/src/main.rs:14-21` (`assert_wallet_ledger_safe`, `REPLICA_COUNT=1`). VERIFIED |
| st-ai (Python) | 1 | Deployment | `st-ai.yaml:34`. VERIFIED |
| st-indexerd | 1 (leader lock) | not in HPA | `hpa.yaml` tail comment. VERIFIED |
| Redis | 1 StatefulSet, **AOF off**, RDB `save 900 1`, **`noeviction`**, 2000mb | — | `k8s/frankfurt/data/redis.yaml:1-15,87-88,95-96,146-149`. VERIFIED |

What this means for deletion (INFERRED): st-api is always ≥2 replicas, so any st-api work
must be multi-replica safe. Redis is a single non-durable node, so up to about 15 minutes
of writes can be lost on restart. Any revocation state kept in Redis must therefore be
re-derivable from Postgres.

### 1.2 Where background work runs

- st-api's `main.rs` spawns every background loop in-process. Some are gated on the
  shared writers-leader: fee mirrors `:365-391`, snapshot/sol-usd `:1531-1565`,
  notification writer `:1725-1789`, PostHog capture `:1808-1860`, J5 parity `:2317`,
  tuner `:2332-2342`, arena `:2351-2361`, gamification `:2377-2433`.
- Several are **not leader-gated** and run on every replica, relying on idempotent guarded
  UPDATEs: `order_executor` `:1978`, `rakeback_accrual_sweep` `:2281`,
  `bot_wallet_reconciler` `:2291-2294`, `accounting_metrics` `:2299`, `tier_pass` `:2307`.
  VERIFIED.
- Some tasks keep their **own** Redis locks: `deposit:ledger:leader`
  (`deposit_ledger.rs:228,796-830`), `portfolio:pnl:leader`, `xtracker:leader`,
  `walletstream:leader`, `kolscan:warm:leader` (`leader.rs:17-20`). VERIFIED.
- CronJobs: `treasury-sweep` runs the st-api image binary with `ONESHOT=1`,
  `concurrencyPolicy: Forbid`, and audits into a `treasury_sweeps` table
  (`k8s/frankfurt/apps/treasury-sweep.yaml:1-30`). `st-ai-summary-prewarm` is suspended
  because its code was deleted (`st-ai-summary-prewarm.yaml:1-40`). VERIFIED.
- st-botd runs the bot engine: per-bot tasks, the `botcmd` consumer, the 10s DB reconcile,
  and the funding watcher. VERIFIED (see §3).

### 1.3 Leader election — `crates/st-api/src/leader.rs`

- One key `st-api:writers:leader`, `SET NX EX 15`, renewed every 5s (`:45,48,51`), cached in
  an `AtomicBool` (`:56-67`). VERIFIED.
- **Stated guarantee is availability-first and sticky.** A Redis error keeps the last-known
  state (`:24-33,104`). There is **no fencing** (`:31-33`). VERIFIED.
- **Sharp edge — renew is not a compare-and-swap.** The code does `GET`, then a plain
  `SET key id EX` if the value matched (`:133-149`). If the key expires between those two
  calls and a peer's `SET NX` wins, this replica's `SET` overwrites the peer's lock. Both
  replicas act as leader until the next tick. The mint lease does this correctly with a
  Lua CAS (`live_confirm.rs:596-620`). VERIFIED code; the race window is INFERRED.
- The k8s manifest admits a "transient DOUBLE during a Redis fault" (`st-api.yaml:104-112`).
  The leader doc still says "prod runs 1 replica" (`leader.rs:28`,
  `docs/architecture/st-api.md:9598-9600`), which is stale. VERIFIED.
- **Implication (INFERRED):** a deletion job may use the leader to *schedule* ticks.
  Correctness must come from a Postgres row claim or lease, never from `is_leader()`.

### 1.4 `supervise()` and graceful shutdown

- `supervise` (`crates/st-api/src/main.rs:1644-1658`) only **logs** when a task exits or
  panics. There is **no restart** ("Future work: add restart logic", `:1642`).
  - A clean exit logs at `warn!`, so it never reaches GlitchTip. Only `error!` does
    (`docs/architecture/st-obs.md:19`).
  - A dead job loop is therefore silent unless a freshness metric exists. VERIFIED.
- The shutdown sequence (`main.rs:2471-2533`) runs in this order:
  1. axum HTTP drain
  2. post-submit swap drain (35s)
  3. trading-gate pause
  4. funding watcher stop
  5. bot engine drain (30s)
  6. bots:events publisher drain

  `terminationGracePeriodSeconds: 120` (`st-api.yaml:40-49`). **Supervised background
  tasks get no cancellation or drain.** They die with the runtime. st-botd uses Recreate,
  a 40s grace, and the same engine drain (`st-botd/src/main.rs:460-487`). VERIFIED.
- **Implication (INFERRED):** a deletion step can be killed mid-way on any deploy, and
  prod deploys are frequent. Every step must be idempotent and resumable from a durable
  cursor.
- Prod deploy is `workflow_dispatch`-only. Merge to main does not deploy
  (`.github/workflows/deploy-frankfurt.yml:35-44`). VERIFIED.

---

## 2. Durable job / queue patterns already in the repo

### 2.1 Inventory

| Pattern | Where | Claim | Lease / heartbeat | Stuck recovery | Retry | Alerting |
|---|---|---|---|---|---|---|
| **Tuner runs** (best fit) | `crates/st-db/src/repo_tuner.rs:895-957`, `crates/st-api/src/tuner/scheduler.rs` | `INSERT … 'running' … ON CONFLICT DO NOTHING RETURNING id`. The **partial unique indexes** `idx_tuner_runs_one_running` / `_per_owner` (`migrations/20260908000001_tuner.sql:178-184`) are the mutex, so the database closes the check-then-insert window | none; row age only | `reap_stale_running(deadline)` → `failed` (`repo_tuner.rs:1308-1325`), run every tick (`scheduler.rs:350-358`) | backoff ladder 60s / 5m / 30m / 6h, derived from durable state (`tuner/trigger.rs::backoff_until`, alert text `monitoring-alerts.yaml:1054`) | `tuner_scheduler_is_leader`, `tuner_scheduler_last_tick_timestamp_seconds` (seeded when leadership is acquired; `tuner/metrics.rs:117,129,180-200`), `TunerSchedulerNoLeader` / `TickStale` / `MetricsAbsent` (`monitoring-alerts.yaml:1103-1120`). VERIFIED |
| **tier_job mold** | `crates/st-api/src/tier_job.rs:26-62,203-213` | per-user `FOR UPDATE` row lock inside a transaction (`:75-147`) | — | re-run next tick (6h) | — | none. VERIFIED. The tuner's doc calls this "the background-job mold: interval const, testable `run_once`, `supervise`-wired, gated on the shared writers leader" (`scheduler.rs:3-8`), yet `tier_job::spawn` itself is **not** leader-gated (`tier_job.rs:204-213`) |
| **Intent ledgers** (external side effect) | `rakeback_claims` (`repo_rakeback_claims.rs:1-12,98-150,229-312`), `bot_funding` + reconciler (`routes/bot_wallet.rs:2068,2267-2276`; doc `st-api.md:8261-8288`) | `INSERT pending` guarded in one statement (claimable re-derived) → `sent` with the signature → `confirmed` / `failed` | none | reconciler every 60s over rows older than 90s. `intent` / `submitted` older than 600s become `failed`. An RPC error **skips** the row; it never ages it (`st-api.md:8263-8278`) | next tick | log-only. VERIFIED |
| **Order claim** | `repo_orders.rs:187-215` (`try_claim_triggered`: `pending → triggered` conditional UPDATE), `:409-440` (announce claim), `:486-513` (`reap_stranded_dca`) | single conditional UPDATE | none | sweep, age-floored so it cannot steal a healthy row (`:444-461`) | never auto-retries a `triggered` row | log + metric. VERIFIED |
| **Redis claim / lease** | `crates/st-api/src/live_confirm.rs` | `SET NX EX` spawn key: Fresh / InFlight / Replay (`:421-470`); single-use token via `GETDEL` (`:318-366`) | mint lease: **Lua CAS renew and release**, heartbeat every TTL/3, Drop guard releases on cancellation (`:77-84,169-230,596-660`) | TTL expiry | release on failure (`:489-510`) | fails **closed** (503) when Redis is down (`:30-37`). VERIFIED |
| **Swap idempotency** | `st-api.md:11834-11925`, `swap_idempotency.rs:213` | `SET NX` state machine | TTL | TTL | failed attempt is remembered, not released | an unreadable held claim → Concurrent. VERIFIED |
| **botcmd Stream** | `crates/st-botd/src/control.rs:1-48,534-750` | consumer group `botd`, `XREADGROUP` + `XAUTOCLAIM` min-idle 0 | — | redelivery on reconnect | ACK on Ok **or** Err; the 10s DB reconcile heals failures | `botd_control_applied_total`, `botd_reconcile_*` (`st-common/src/metrics.rs:598-646`). VERIFIED |
| **st-support jobs** (Python, own Postgres) | `crates/st-support/src/st_support/pipelines/worker.py:1-124` | `SELECT … FOR UPDATE SKIP LOCKED LIMIT 1`, then `UPDATE status='running', attempts+1`, then **COMMIT**, then the handler runs **outside** the transaction | **none** | **none**: a crash mid-handler leaves `running` forever (no reaper anywhere in st-support; grep empty) | linear backoff 60s × attempts, max 3, then `failed` | `JOBS_PROCESSED` counter. VERIFIED. **This is the "claim commits then releases the lock" pitfall.** |

Other precedents:
- **Idempotency keys:** the swap key is `[A-Za-z0-9_-]{1,64}` namespaced by user, stored
  with a payload fingerprint (`st-api.md:11903-11915`). The Privy wallet create uses the
  `privy-idempotency-key` header (`st-signing/src/privy.rs:190-194`). VERIFIED.
- **Per-user money serialization:** `user_advisory_lock_key(user_id)`
  (`crates/st-db/src/repo_bots.rs:1560-1572`) is taken **first** by `paper_allocate`,
  `restore_admit`, `live_allocate`, and retire, together with `SET LOCAL lock_timeout='5s'`
  (`MONEY_LOCK_TIMEOUT`, `:1575-1600`; doc `st-db.md:3826-3890`). `55P03` maps to
  `AppError::Busy` (409). VERIFIED. **A deletion step that touches money rows should take
  this same lock** (INFERRED).

### 2.2 Recommended template for the deletion job (INFERRED design, built from verified parts)

Take the tuner scheduler's shape and harden its claim:

1. **Row = job.** One `account_deletions` row per request, carrying `step` and `status`.
   A partial unique index `(user_id) WHERE status IN (<active states>)` is the
   one-active-deletion-per-user mutex. This is the tuner pattern (`tuner.sql:178-184`) and
   the database holds the invariant, not the code.
2. **Claim in ONE statement, with a lease** (fixes the st-support pitfall):
   `UPDATE … SET lease_owner=$me, lease_expires_at=now()+$ttl, attempts=attempts+1
   WHERE id=(SELECT id … WHERE status NOT IN (terminal) AND next_attempt_at<=now()
   AND (lease_expires_at IS NULL OR lease_expires_at<now())
   ORDER BY next_attempt_at FOR UPDATE SKIP LOCKED LIMIT 1) RETURNING *`.
   - Run it from a leader-gated tick (the tuner `start()` shape, `scheduler.rs:303-345`).
   - The **lease**, not the leader flag, is the authority. This covers the leader
     double-leader window (§1.3).
3. **Heartbeat** with a guarded renew, `WHERE id=$1 AND lease_owner=$me`. This is the SQL
   analogue of `renew_mint`'s CAS (`live_confirm.rs:596-620`).
   - Every step transition is guarded: `WHERE id=$1 AND step=$from AND lease_owner=$me`.
   - A lost lease aborts the step.
4. **Idempotent steps with a durable cursor.** Batch deletes need a resumable watermark
   because shutdown does not drain background tasks (§1.4).
5. **External calls** (Privy / PostHog / Mixpanel / Chatwoot) follow the intent-ledger
   rules (§2.1 rows 3 and 6):
   - Record intent before calling.
   - Treat a 404 or already-gone answer as success.
   - An unknown result is retried, never assumed done.
   - An outage skips the row and never ages it into failure (`st-api.md:8268-8271`).
   - Inline retry follows the repo standard, exponential backoff + jitter with max 3
     (`CLAUDE.md` Error Handling; `privy.rs:190-212`).
   - Job-level retry uses a capped ladder like the tuner's.
6. **Reaper / SLA sweep** every tick. It does not flip rows to failed. It exports
   "oldest non-terminal age" and "rows past SLA" gauges.
7. **Metrics and alerts** (tuner shape; §7):
   - Metrics: `account_deletion_is_leader`, `account_deletion_last_tick_timestamp_seconds`
     seeded at acquisition, `account_deletions_total{outcome,step}`, and
     `account_deletion_oldest_pending_seconds`.
   - Alert rules: `…NoLeader`, `…TickStale`, `…Stuck`, and `absent()`, labelled `tier: app`.
   - `error!` on every step failure, which reaches GlitchTip and then the Linear bridge.

Alternative runner: a CronJob using the `treasury-sweep` pattern (st-api image binary,
`ONESHOT=1`, `concurrencyPolicy: Forbid`). It gives process isolation from the API and a
free singleton. The cost is minute-level latency and a second place to wire alerting
(`treasury-sweep.yaml:1-30`). VERIFIED pattern; the choice is INFERRED.

---

## 3. Cross-service signalling

### 3.1 Channels that exist

| Mechanism | Kind / guarantee | Producers → consumers | Evidence |
|---|---|---|---|
| `st-bus` `BusEvent` on `grpc:wallet:{w}`, `grpc:botwallet:{pk}`, … | Redis pub/sub, **at-most-once, no replay**, bounded mpsc after decode, callers own reconnect | st-indexerd → st-api / copytrade / sniper / ws-server. **Market data only; no user-lifecycle events** | `docs/architecture/st-bus.md:37-98`. VERIFIED |
| `wallets:control` | pub/sub `{"action":"add"\|"remove","wallet"}` | st-api WalletTracker, CopyTradeEngine → st-indexerd | `st-bus.md:65-71`; `st-copytrade/src/engine.rs:45,110-127`. VERIFIED |
| `botcmd:{region}` | **Redis Stream**, at-least-once, MAXLEN ~10k, per-bot seq fence | st-api `BotControl::Remote` → st-botd | `crates/st-api/src/botd_control.rs:1-60,173-193`; `st-botd/src/control.rs:1-48`. VERIFIED |
| `botd:status:{region}` | Redis key doc every ~2s, stale after 6s | st-botd → st-api (`BotdStatusReader`) | `crates/st-common/src/bot_channels.rs:430-490`. **`running_bot_ids`** lists live tasks. VERIFIED |
| `bots:events`, `bots:events:{user}`, `bots:events:critical` | pub/sub `TradingEvent`, **no replay** | st-botd / st-api → st-ws-server (per-user subscribe on first session, unsubscribe after last) and st-api (critical only) | `bot_channels.rs:41,68,93`; `st-api.yaml` env `BOTS_PER_USER_CHANNELS`, `ST_API_BOT_EVENTS_CHANNEL`; `st-ws-server.md:1095-1115`; `redis_bridge.rs:1496`. VERIFIED |
| `ops_view:control` + `ops_view:enabled` mirror | pub/sub announce plus a Redis **lease-mirror** (TTL 60s, refreshed every 15s) plus a **15s reconciliation sweep** | st-api → st-ws-server | `crates/st-common/src/ops_view.rs:1-60`; `crates/st-ws-server/src/redis_bridge.rs:370-470`; `ws_route.rs:196-238`; `st-ws-server.md:175-200`. VERIFIED |

- **User-level events: none exist.** There is no `AccountDeleted`, `SessionRevoked`, or
  user-disabled signal anywhere. The `TradingEvent` variants are
  bot/order/price/tracked-wallet only (`crates/st-common/src/types.rs:2319+`). VERIFIED.
- **No "user disabled" state exists.** There is no `deleted_at`, `disabled_at`, or `banned`
  column (grep over `migrations/` and `crates/` is negative).
  - The only per-user off-switches are `users.live_trading_enabled`, which only blocks
    **new** live bots (`admin_users.rs:193-211`), and the login allow-list.
  - The allow-list is enforced per request but keyed on email / external wallet, not
    user id (`middleware.rs:81-104`). VERIFIED.

### 3.2 Delivery behaviour and OOM history

- Pub/sub is fire-and-forget. The docs say outright that "pub/sub has no replay"
  (`st-ws-server.md:1106`; `st-api.yaml` comment near `BOTS_PER_USER_CHANNELS`). VERIFIED.
- **OOM history:** redis-rs async pub/sub delivers through an **unbounded** channel. A slow
  consumer grows memory until the pod dies. This happened to st-api via `alerts.rs` and
  to ws-server via the `bots:events` flood on 2026-09-10 (`st-api.yaml` critical-channel
  comment; memory notes). The ops_view control subscriber opens its **own dedicated
  connection per channel** (`connect_channel(&url, CHANNEL)`, `redis_bridge.rs:428-435`),
  so a low-rate control channel is isolated from firehose backlog. VERIFIED code; OOM
  history from memory/manifest comments.

### 3.3 How each service learns about a bot or user change today

- **st-botd (bots):** the database is the source of truth.
  - `reconcile_once` runs every **10s** (`RECONCILE_CADENCE`,
    `crates/st-sniper/src/bot_engine.rs:335`). It diffs `list_active_in_region`
    (`SELECT … FROM bots WHERE state='active' AND region=$1`,
    `crates/st-db/src/repo_bots.rs:534-549`) against live tasks and **stops orphans**
    (`bot_engine.rs:2571-2584`).
  - The `botcmd` Stop from archive/pause/delete is only the low-latency hop.
  - A deleted `bots` row also leaves the desired set, so reconcile stops its task.
    VERIFIED.
- **Confirming a stop:** poll `botd:status:{region}` until a fresh doc (heartbeat under 6s)
  no longer lists any of the user's bot ids in `running_bot_ids`
  (`bot_channels.rs:430-459`). VERIFIED fields; using them this way is INFERRED.
- **st-api replicas (per-replica in-memory state that never re-reads Postgres):**
  - `OrderManager` (rehydrated at boot). Cancel updates the DB plus the **local** manager
    only (`routes/orders.rs:376-420`). Execution is DB-claim-guarded
    (`try_claim_triggered`), so a stale copy on another replica cannot fire a deleted
    order: 0 rows means no swap. Safe, but it leaks memory until restart.
  - `WalletTracker` registry. The code documents it: "built by `rehydrate()` at BOOT plus
    the adds that replica itself performed, and nothing re-reads Postgres afterwards"
    (`crates/st-api/src/wallet_tracker.rs:1937-1947`). A deleted user's tracked wallets
    keep producing `TrackedWalletActivity` on other replicas until restart.
  - `CopyTradeEngine` registry. Paper-only today (`st-copytrade/src/engine.rs:477-493`).
  - `XTracker` registry (`xtracker.rs:76`).
  - `PrivySigner.wallets` `DashMap<user_id, PrivyWalletRef>`. It has **no remove method**,
    only `register_wallet` (`crates/st-signing/src/privy.rs:168,258`).

  VERIFIED.
- **st-ws-server:**
  - It has **no Postgres**. It verifies HS256 JWT only (`crates/st-ws-server/src/auth.rs:1-80`;
    `ws_route.rs:169-174`). st-api's own `/ws` is signature-only too (`routes/ws.rs:72`).
  - `WsManager` has `disconnect(session_id)` (`crates/st-ws/src/manager.rs:2529`) and the
    close code `4001 session_expired` (`:62`).
  - Its user index is only a **count** (`user_sessions: DashMap<UserId, usize>`, `:1305`).
    There is no by-user disconnect API; one needs a scan of `sessions` by `user_id`.
    VERIFIED.
- **JWT lifetime:** 24h access token, refreshable for 30 days from `iat`
  (`crates/st-users/src/jwt.rs:15-17`). Refresh re-loads the user row and 401s if it is
  missing (`routes/auth.rs:585-589`). VERIFIED.

### 3.4 Recommended signalling path per service (INFERRED)

| Target | Path |
|---|---|
| **st-api (all replicas)** | Refuse in `require_auth` / `session_admitted` from the `users` row that is already loaded (`middleware.rs:122-146`). Either the row is gone (already 401) or a `deletion_*` state column is added to `USER_COLUMNS`. Zero extra round-trips. Same check in `/auth/refresh` (`auth.rs:585`) and `/auth/privy` (`verify_privy` branch 1, `st-users/src/auth.rs:137-158`). For per-replica registries, either accept the leak until restart (orders are safe, §3.3) or add a `user:control` pub/sub message that each replica applies (unregister trackers, drop the signer entry). The message must not be the correctness path. |
| **st-botd** | Postgres FSM first: pause or archive every bot through the existing transition path (`routes/bots.rs` transition handler, `BotLifecycle::transition` `st-sniper/src/bot_lifecycle.rs:662`). Then `BotControl::stop_bot` (`botd_control.rs:173-193`). **Verify** through `botd:status` `running_bot_ids` before any bot-row purge. The reconcile bounds the wait at about 10s. |
| **st-ws-server** | Clone the ops_view mechanism, keyed per user. st-api keeps a lease-mirrored Redis set or key of revoked user ids, re-derived from Postgres by a sweep because Redis is non-durable (§1.1). It announces on a dedicated `user:control` channel. ws-server then does two things. (a) At handshake it refuses or downgrades a token whose `sub` is revoked (one `SISMEMBER`/`GET`; today this cost is paid only for `ro` tokens, `ws_route.rs:176-183`). (b) On the message plus a sweep, it scans sessions for that `user_id` and disconnects them with a close frame. Needs a new `WsManager` method. |
| **st-ai** | Reached only through the st-api gateway (`routes/ai.rs` is a pure forwarder, `CLAUDE.md:60-70`), so st-api's 401 blocks it. Its Redis rate-limit keys `rl:user:{uuid}:ai_chat` are TTL'd (`rate_limit.rs:134-139`). |
| **st-indexerd** | `wallets:control remove` for tracked or copy wallets, but only once no other user tracks the wallet. The payload has no refcount (`st-bus.md:65-71`). |

---

## 4. Rate limiting — `crates/st-api/src/rate_limit.rs`

- Redis sorted-set sliding window, key `rl:user:{subject}:{suffix}` (`:146-182,198-204`).
  VERIFIED.
- Groups and budgets (`:85-109`):

  | Group | Budget |
  |---|---|
  | `trade` | env, default 30/60s, prod 60 (`st-api.yaml` `TRADE_RATE_LIMIT_MAX`) |
  | `read` | 60/60 |
  | **`export` 3/3600** | shared by `/wallets/export` (private key, `routes/wallets.rs:104-111`), trackers export, and X export |
  | `paper_request` | 5/3600 |
  | `prepare_warm` | 24/60 |
  | `fleet_stats` | 120/60 |
  | `auth_attempt` | 20/60 |
  | `refresh_ip` | 120/60 |

  VERIFIED.
- **Adding a group** means a new enum variant plus a `params()` arm. The key is automatic.
  Budgets are pinned by tests (`:77-83`). Keying on IP for unauthenticated routes has a
  precedent (`auth.rs:553-574`). VERIFIED.
- **Sharp edges:**
  - (a) **Fails OPEN** on a Redis error (`decide`, `:290-330`; doc `st-api.md:452`). For
    deletion, a mint-and-confirm step that must fail closed should use the `live_confirm`
    posture instead (`live_confirm.rs:30-37`).
  - (b) `ZADD` runs before the count, so rejected calls also occupy the window (`:156-168`).
  - (c) Do not reuse the shared `Export` bucket.
  - (d) Concurrency caps are per router group (`protected` 20, `money` 10, ops-token 5;
    `router.rs:723-724,767-768,1040`).

  VERIFIED.
- **Typed confirmation precedent:** "the money line" (live-bot creation) already does
  **type-to-confirm → server-minted single-use token** in Redis:
  - The token is bound to the user, has a 5-minute TTL, is capped at 5 per user, is
    redeemed with `GETDEL`, and fails closed.
  - Doc: `crates/st-api/src/live_confirm.rs:1-50,57-70,289-366`; `st-api.md:9037`.
  - It is the closest reusable building block for "type DELETE to confirm". VERIFIED.
- **RBAC:** `Role::User` is **not** granted `(OwnProfile, Delete)`
  (`crates/st-privacy/src/rbac.rs:89-112`). A self-delete route needs an RBAC change, and
  the Greptile `privacy-invariants` rule applies (`.greptile/config.json`). VERIFIED.

---

## 5. Auditing

| Store | What it is | Written by | Durable? | Evidence |
|---|---|---|---|---|
| `enforce()` → `AccessLog::emit()` | `tracing::info!(target:"audit", accessor, resource, action, ip, …)` | 17+ handlers | **Loki only, 7-day retention** | `crates/st-api/src/audit.rs:34-54`; `st-privacy/src/access_log.rs:47-62`; `k8s/frankfurt/monitoring/loki-values.yaml:19,30`. VERIFIED |
| `access_logs` table | "immutable append-only for privacy auditing" | **nobody** (no `INSERT INTO access_logs` anywhere) | — | `migrations/20260405_000001_initial_schema.sql:176-185`. VERIFIED |
| `admin_audit` table | "every admin action" (sweeps, **user suspensions**, kill-switch flips) | **nobody**: `repo_admin.rs:185` insert exists but has no callers outside st-db | — | `migrations/20260427000001_bots_and_admin.sql:350-370`. VERIFIED |
| `trade_audit` | append-only compliance log of every trade attempt; `user_id NOT NULL` with **no FK** (survives a user delete) | `st-engine/src/trade_service.rs` | yes; REVOKE UPDATE/DELETE is recommended but not applied | `migrations/20260416000003_trade_audit.sql` header; `crates/st-db/src/repo_trade_audit.rs:1-20`. VERIFIED |
| `runtime_config_audit`, `bot_config_history`, `order_events` | config / order lifecycle trails | st-api | yes | `bots_and_admin.sql:123,296-318`; `st-api.md:7413`. VERIFIED |
| ops `AuditLog` (Prisma) | every ops console / MCP mutation (`LIVE_TRADING_ENABLE`, `WL_*`, `MCP_PLATFORM_CALL`, `DESK_*`…) | trenchers-ops `audit()` | yes (ops DB) | `ops:prisma/schema.prisma:255-274`; `ops:src/lib/audit.ts:5-76`; e.g. `ops:src/lib/mcp/tools/platform.ts:101-131`. VERIFIED |
| `x-ops-actor` header | operator email on ops-token calls; logged in spans / tracing | st-api admin routes | Loki/Tempo only | `routes/admin_arena.rs:83-90`; `router.rs:895`. VERIFIED |

Implications (INFERRED):
- There is **no durable per-user action audit** in the platform DB. A deletion audit needs
  its own table, or finally wire up `admin_audit` / `access_logs`.
- That table must survive the purge (no FK to `users`) and store a pseudonymous key.
- It conflicts with GDPR erasure. The Greptile privacy rule requires the access log to stay
  append-only.
- Tracing identity is also PII held elsewhere: Loki 7d, Tempo 48h
  (`tempo-values.yaml:17`), GlitchTip events 30d (`glitchtip-values.yaml:64-65`),
  Slack/Linear alert text via `BotUserTradeFailure` labels (`alerting.md:192-236`).

---

## 6. Existing user-lifecycle features

- **Delete, disable, ban, or data export for a user: none exist.** There is no GDPR or
  export-my-data endpoint. The `/me*` routes are get/onboarded/username/settings/x-verify
  (`router.rs:182-201`). Per-feature exports exist (trackers, X subscriptions, tax
  schedule, wallet private key; `router.rs:201,605,690,706`). VERIFIED.
- **Bot deletion:**
  - `POST /bots/{id}/archive`: FSM archive. It refuses while positions are open, dispatches
    the engine stop, then runs the **synchronous termination sweep** of the per-bot Privy
    wallet (≤30s confirm; `submitted` hands off to the reconciler). Failure never
    un-archives (`routes/bots.rs:19-23,3030-3070,3259-3300`).
  - `DELETE /bots/{id}`: hard delete. Refused if the bot is `Active`. In one transaction:
    lock `bot_wallets`, require `retired`, refuse in-flight `bot_funding`, delete funding
    then wallet then bot. RESTRICT maps to a clean 409
    (`routes/bots.rs:3363-3393`; `crates/st-db/src/repo_bot_wallets.rs:427-490`).

  VERIFIED. **This is the per-bot sub-routine a deletion job should call per bot.**
- **AI chat "delete"** is an **archive** (soft) in st-ai: `true archives (soft-delete)`
  (`crates/st-ai/src/st_ai/api/routes_conversations.py:65`). VERIFIED.
- **Wallet retire:** agents-wallet retirement latch `privy_wallets.retired_at`
  (`crates/st-api/src/privy_wallets.rs:57-60,177`; `st-api.md:8591`). VERIFIED.
- **Tracker / copy target removal** publishes `wallets:control remove`
  (`st-copytrade/src/engine.rs:279-310`; `wallet_tracker.rs:746-756`). VERIFIED.
- **Admin user tools (st-api):**
  - Ops-token stack `/admin/users*`: list/search, `PATCH` live-trading, `/flags`,
    `/plus-tier`, `/paper-seed`, `/view-token` (read-only view-as JWT with `x-ops-actor`)
    (`router.rs:865-1040`; `routes/admin_users.rs:1-30`).
  - JWT admin stack (`ADMIN_USER_IDS`): trading pause/resume, live-trading, accounting,
    runtime config (`router.rs:818-859`; `middleware.rs:201-240`).

  VERIFIED.
- **trenchers-ops:**
  - MCP tools `platform_users`, `platform_set_live_trading`, `platform_whitelist_*`,
    `platform_set_user_flag`, `platform_api_write` (escape hatch, audited as
    `MCP_PLATFORM_CALL`) (`ops:src/lib/mcp/tools/platform.ts:78-620`).
  - Transport `opsCall` with `x-ops-token` (`ops:src/lib/whitelist-api.ts:62-120`).
  - Mutating tools are tagged `mutates: true` and the operator is asked to confirm first.

  VERIFIED.
- **The ops DB keeps copies of platform user data** that a deletion must also purge
  (VERIFIED schema):
  - `ChatTurn` holds full user and assistant text, email, and username, mirrored from
    `/admin/ai-interactions` (`ops:prisma/schema.prisma:336-375`; `st-api.md:775`).
  - `ChatDaySummary`, `ChatIssueOccurrence` (`:405-462,622-646`).
  - `PaperSolRequest` (`:157-188`).
  - `DeskContact` / `DeskNote` / `DeskEmail` / `DeskEvent` hold email, wallet, and
    PostHog activity (`:1045-1180`).
  - st-support has its own Postgres with user memory (`ops` MCP `support_user_memory`;
    `k8s/frankfurt/chatwoot/support-postgres.yaml`).
  - Chatwoot's contact `identifier` is the st user id (`routes/support.rs:30-33`).

---

## 7. Observability conventions

- **Metric naming:**
  - Suffixes: `_total` counters, `_seconds` histograms, `_lamports_total`.
  - **Never use user_id or bot_id as a label** (`crates/st-common/src/metrics.rs:18-28`;
    `alerting.md:236`, "identity lives in logs, not metrics").
  - Two registration styles:
    - Module-level `Lazy` statics in st-common with `record_*` helpers (`metrics.rs:1-17`).
    - Crate-local `OnceLock<Option<…>>` where a duplicate name degrades to "no metric"
      and never panics (`tuner/metrics.rs:1-30`).
  - Materialize outcome series at boot so `absent()` and `increase()` work (J5,
    `st-api.md:12549`).

  VERIFIED.
- **Leader-owned gauges:**
  - Zero them on loss of leadership, but **never zero a timestamp gauge**; seed it at
    acquisition.
  - Rules aggregate with `max by` / `sum by` (`monitoring-alerts.yaml:1011-1023`).

  VERIFIED.
- **Alert rules** live in `k8s/frankfurt/monitoring/monitoring-alerts.yaml` (Prometheus)
  and `loki-alerts.yaml` (logs). Each group carries a header doc, plus an entry in
  `docs/architecture/alerting.md`. VERIFIED.
- **Routing:**
  - `tier: app` gets `for: 0s` and no inhibition (`alerting.md:55-150`).
  - Phone and push only fire on explicit `pager: call` / `pager: push` labels with a
    namespace guard (`monitoring-values.yaml:248-280`).
  - The app-tier Slack/email route has been **muted to null since 2026-08-23**. Alerts
    still reach `ops-webhook` and `glitchtip-bridge` (`alerting.md:127-139`).

  VERIFIED.
- **Source of truth for alerts:**
  1. Prometheus/Loki → Alertmanager → `glitchtip-bridge` → GlitchTip `infra-alerts`
     (`k8s/frankfurt/error-tracking/glitchtip-bridge.yaml:1-15`).
  2. Backend `error!` → GlitchTip `trenchers-backend` (`st-obs.md:19,37-44`).
  3. GlitchTip new-issue webhook → `alert-linear-bridge` → one Linear issue (Alerts
     project) plus a Slack line (`monitoring/alert-linear-bridge.yaml:1-30`).
  4. GlitchTip notifies **once per issue**, never on recurrence (`alerting.md:157-190`).

  VERIFIED.
- **How a stuck deletion should page (INFERRED from the tuner group):**
  - A freshness rule (`…TickStale`: `time() - max(last_tick) > N`).
  - A no-leader rule and an `absent()` rule.
  - A stuck-row rule on `oldest_pending_seconds` past SLA.
  - Label `tier: app` plus `severity: critical`, and add `pager: push` if the business
    wants a phone for a legal SLA.
  - Each step failure logs `error!` with the job id (not the email) so GlitchTip opens a
    Linear ticket.
  - The tuner group's warning applies: a *level* alert repeats every 1m once the app mute
    lifts, so it needs a `repeat_interval` carve-out (`monitoring-alerts.yaml:1033-1040`).

---

## 8. DB migration and test conventions

- **Naming:** `YYYYMMDD0000NN_name.sql`. Two collision guards:
  - `scripts/check-migrations.sh` (duplicates plus cross-branch vs merge target; `:1-35`).
  - `scripts/check-migrations-vs-db.sh` against the target DB before rollout
    (`deploy-frankfurt.yml:101,514`).

  The Greptile rule `migration-version-collision` requires migrations to be forward-only
  and safe while the previous release still runs. VERIFIED.
- **`-- no-transaction`** as the first line for `CREATE INDEX CONCURRENTLY`, one statement
  per file, and **no `IF NOT EXISTS` on concurrent builds**. The boot sweep flags invalid
  indexes (`migrations/20260824000003_tier_plus_index_concurrent.sql:1-20`;
  `crates/st-db/src/pool.rs:171-200`; `st-db.md:2376-2390`). Use CONCURRENTLY only on large
  write-hot tables; reflexive use wedged a deploy (`st-db.md:404-408`). VERIFIED.
- **Migrations run on one dedicated session connection** with `lock_timeout 60s`
  (`pool.rs:111-160`). Down files live in `migrations/reversals/`. VERIFIED.
- **Tests:**
  - `#[sqlx::test(migrations = "../../migrations")]` plus `#[ignore]`
    (`CLAUDE.md:127-137`; example `crates/st-db/src/repo_tier_claims.rs:126-160`).
  - **CI runs ignored tests only when the binary is named explicitly** in
    `.github/workflows/ci.yml` (`:210-240`, "an #[ignore] test CI never runs protects
    nothing") and in `scripts/gate-check.sh`.
  - Test names follow `should_…`. HTTP mocks use `wiremock`.
  - Bugfix PRs must add a test attribute, or carry the `no-regression-test` label
    (`.github/workflows/regression-test-guard.yml:1-40`).

  VERIFIED.
- **Gate check** (`CLAUDE.md:155-177`): fmt, clippy -D warnings, `cargo test --workspace`,
  migration tests (needs `DATABASE_URL`), the Python arm, and greps for no `.unwrap()`, no
  `f64` money, and no secrets. VERIFIED.
- **Docs discipline:** every crate change updates `docs/architecture/<crate>.md` in the
  same PR (`CLAUDE.md:283-292`). This is enforced by the Greptile rule
  `arch-doc-updated-with-crate`. Other Greptile rules: `change-traces-to-issue`,
  `out-of-scope-breaks-callers` (Redis keys, channels, metrics, and manifests all count
  as shared surface), and `acceptance-criteria-unmet` (`.greptile/config.json`). The PR
  must name TRE-3503. VERIFIED.

---

## 9. Config, secrets, vendor clients

- **Secrets:** SOPS + Azure Key Vault, `k8s/frankfurt/secrets/secrets.enc.yaml`, applied by
  CI into Secret `trenchers-secrets`, consumed through `envFrom`
  (`k8s/frankfurt/docs/SECRETS.md:1-30`; `st-api.yaml:76-78`).
  - Keys present: `JWT_SECRET`, `PRIVY_APP_ID`, `PRIVY_APP_SECRET`, `OPS_SERVICE_TOKEN`,
    `SUPPORT_NOTIFY_TOKEN`, `POSTHOG_API_KEY`, `MIXPANEL_TOKEN`, … (`secrets.example.yaml`).
  - Env overlay in `crates/st-config/src/lib.rs:809-833`.

  VERIFIED.
- **Privy:**
  - The `PrivySigner` REST client (basic auth app id + secret, 10s timeout, instrumented
    HTTP) exposes `POST /v1/wallets`, `GET /v1/wallets/{id}`, `/v1/wallets/{id}/rpc`,
    `GET /v1/key_quorums/{id}`, and `GET /v1/users/{did}` with a retry classifier (5xx and
    transport retry; 429 is **not** retried because Privy's limit is per app)
    (`crates/st-signing/src/privy.rs:190-212,288-330,680-760`).
  - **There is no user-delete call.** VERIFIED.
  - The DID is stored in `users.privy_user_id` (`st-users/src/auth.rs:137-138,210-216`).
  - Privy's `DELETE /v1/users/{did}` endpoint is INFERRED from vendor docs, not in the repo.
- **PostHog / Mixpanel:** `Analytics` is **capture-only**, with fire-and-forget POSTs
  (`crates/st-api/src/analytics.rs:1-19,43-66`). The config holds only the **ingest**
  token: `phc_…` from `POSTHOG_API_KEY`, and `MIXPANEL_TOKEN`
  (`st-config/src/lib.rs:501-512,538-549`). VERIFIED.
  - Person or GDPR deletion needs a PostHog personal API key and a Mixpanel
    service-account or OAuth credential. **Neither is in cluster secrets.** Per memory they
    live on the laptop (`~/.bashrc`, `~/.mixpanel-sa`). INFERRED.
- **Chatwoot / st-support:** st-api has no Chatwoot client. It only receives
  `/internal/support/notifications` from chatwoot-bot (`routes/support.rs:1-15`). VERIFIED.
- **Ops → st-api:** `X-Ops-Token` shared secret, constant-time compare, 503 if unset
  (`middleware.rs:236-285`). This is the natural channel for an ops-initiated deletion.
  VERIFIED.

---

## 10. Performance envelope

- **Per-request auth cost today:**
  - Signature decode.
  - `users` SELECT by PK (`repo_users.rs:622-631`).
  - Allow-list `EXISTS` (`repo_whitelist.rs:86-116`), which is enforced in prod
    (default-deny; `st-api.md:1008-1020`).

  That is **2 Postgres round-trips per authenticated request**, through PgBouncer. `ro`
  tokens add a flag read (`middleware.rs:57-78`). There is no Redis read per request.
  VERIFIED.
  - **A "deleted or revoked" check piggybacks on the same `users` row at no added cost**
    (INFERRED).
- **Pools:**
  - st-api: 18 max / 6 min per replica (`st-api.yaml:249-252`), `acquire_timeout 5s`
    (`pool.rs:48-66`).
  - Default 20 / 5 (`config/default.toml:92-93`), used by st-botd, which sets no override
    (INFERRED).
  - st-ai asyncpg 10 (`crates/st-ai/src/st_ai/settings.py:36-44`).
  - The pooler allows 200 max clients on the Micro tier. st-api HPA max was cut to 3
    because **Micro query throughput** saturated on 2026-08-23 (`hpa.yaml:36-49`).

  VERIFIED.
- **Prod Postgres settings (LIVE, `pg_settings`):**
  - `statement_timeout = 120000ms` (config file)
  - `lock_timeout = 0`
  - `idle_in_transaction_session_timeout = 0`
  - `log_lock_waits = on` (`st-db.md:3851` still says not set; it is now on)
  - `max_connections = 160`

  `SET LOCAL` is the only safe way to scope timeouts through transaction-mode PgBouncer
  (`repo_bots.rs:1595-1600`; `repo_alerts.rs:256`). VERIFIED.
- **Data volume (LIVE, estimates):**

  | Table | Est. rows | Size |
  |---|---|---|
  | `tracked_wallet_trades` | 11.2M | 11 GB |
  | `bot_notifications` | 1.95M | 1.4 GB |
  | `bot_trades` | 0.99M | 971 MB |
  | `portfolio_snapshots` | 630k | — |

  Per-user skew from `pg_stats.most_common_freqs`: the top user holds about 67% of
  `tracked_wallet_trades` (~7.5M rows), about 18% of `bot_notifications` (~340k), and
  about 7% of `bot_trades` (~70k). A single-transaction delete for a heavy user will
  exceed the 120s `statement_timeout`, hold row locks, and push heavy WAL onto a Micro DB.
  **The purge must be batched** (for example, bounded `DELETE … WHERE ctid IN (SELECT …
  LIMIT n)` per step, with a cursor). VERIFIED numbers; approach INFERRED.
- **FK graph (LIVE `pg_constraint`):**
  - About 30 `ON DELETE CASCADE` FKs to `users(id)`.
  - `bot_wallets.user_id` has **NO ACTION**, so a `DELETE FROM users` fails while any
    `bot_wallets` row exists.
  - Toward `bots`: `bot_funding`, `bot_wallets`, `arena_entrants`, and
    `arena_clone_origins` are **RESTRICT**. Everything else cascades, except
    `rakeback_*`, which is SET NULL.
  - **Not FK-linked to users at all** (orphaned by a cascade): `bot_notifications`,
    `tracked_wallet_trades`, `ai_interactions`, `ai_conversations`, `ai_sessions`,
    `trade_audit`, `bot_tx_attempts.user_id`.
  - `referral_earnings.source_user_id` is **CASCADE**, so deleting user A deletes rows
    that make up *other users'* referral earnings.

  VERIFIED (LIVE).

---

## 11. Top risks (ranked)

1. **Account resurrection on re-login.** `verify_privy` branch 3 creates a brand-new user
   for any verified Privy DID without a row (`crates/st-users/src/auth.rs:207-270`). The
   allow-list is keyed on email / external wallet, not user id, so the entry survives.
   After deletion the FE sees 401, "clears the token and re-authenticates"
   (`middleware.rs:96-100`), and it can silently mint a fresh empty account. The design
   must either delete the Privy user (or its linked accounts), or keep a durable tombstone
   of the DID / email hash that `/auth/privy` checks. VERIFIED code; outcome INFERRED.
2. **A purge of a heavy user cannot run as one transaction:** millions of rows, a 120s
   statement timeout, `lock_timeout 0`, and a Micro compute tier (§10). The RESTRICT /
   NO ACTION FKs make a naive `DELETE users` fail, and the non-FK tables (notifications,
   tracked trades, AI history, `trade_audit`) would be silently left behind. VERIFIED.
3. **Collateral cascade into other users' money ledgers.** `referral_earnings`
   (`source_user_id` CASCADE) and `rakeback_*` (bot SET NULL) change derived claimable
   balances for referrers. This needs a funds/accounting decision. VERIFIED FK; impact
   INFERRED.
4. **Live bots and in-flight trades write after purge.** Reconcile stops tasks within 10s,
   and post-submit swap tasks run up to 35s. The job must quiesce: FSM, then Stop, then
   verify through `botd:status`, then wait for in-flight. Only then purge. Otherwise bot
   tasks hit FK errors mid-trade. VERIFIED mechanisms.
5. **Sockets outlive deletion.** st-ws-server and st-api `/ws` validate the JWT signature
   only. The token lasts 24h and there is no by-user disconnect. A new revocation path is
   required (§3.4). VERIFIED.
6. **Job-runner fragility.**
   - `supervise` never restarts and logs a clean exit at `warn!`.
   - Shutdown does not drain background tasks.
   - The leader renew is not a CAS (double leader).
   - The only SKIP LOCKED worker in the repo strands `running` rows.

   Design around a Postgres lease plus a freshness alert. VERIFIED.
7. **No durable audit, and an erasure-vs-append-only conflict.** `access_logs` and
   `admin_audit` are never written, and the `audit` target lives 7 days in Loki.
   `trade_audit` is compliance-append-only with no FK. Greptile enforces the access log as
   append-only. VERIFIED.
8. **Vendor deletion credentials and clients are missing.** There is no Privy delete call,
   only ingest-only PostHog and Mixpanel keys, no Chatwoot or st-support client, and the
   ops DB mirrors PII (ChatTurn, Desk). GlitchTip (30d), Tempo (48h), and Loki (7d) hold
   `user_id`. VERIFIED / INFERRED as marked in §9.
9. **The rate limiter fails open,** and the `Export` bucket is shared across routes. Use a
   dedicated group, plus the fail-closed `live_confirm` token for the confirm gesture.
   VERIFIED.
10. **Redis is non-durable** (AOF off, one replica), so a Redis-only revocation list can
    vanish on restart. Mirror it from Postgres with a lease, as ops_view does. VERIFIED.
11. **Per-replica in-memory registries** (WalletTracker, XTracker, PrivySigner, OrderManager)
    keep a deleted user's entries until restart. Orders are DB-claim-safe. The trackers
    emit notifications for a missing user. VERIFIED.
12. **Test blind spot:** `#[ignore]` DB tests do nothing unless named in `ci.yml` and
    `gate-check.sh`. VERIFIED.

---

## 12. Open questions

1. Hard delete vs soft tombstone. Which tables fall under legal or financial retention
   (`trade_audit`, `fee_ledger`, `wallet_deposits`, `rakeback_*`, `referral_earnings`)?
   Should they be kept pseudonymized rather than deleted?
2. Should Privy's user be deleted (it destroys the embedded wallets and any funds a user
   later sends there), or only unlinked? What is the tombstone key against re-signup:
   DID, email hash, or wallet?
3. Who owns vendor-deletion credentials (PostHog personal key, Mixpanel SA), and should
   those calls run from st-api, from trenchers-ops, or as a manual ops checklist?
4. Runner choice: an in-process leader-gated tick (latency, shared alert plumbing) vs a
   CronJob `ONESHOT` (isolation). Where does the ops-DB purge run (trenchers-ops has its
   own DB and no platform write access)?
5. SLA: how long may a request sit in `pending` (grace or undo window) before purge? Does
   a stuck deletion warrant `pager: push`?
6. What happens to a user's wallets listed in other users' trackers or copy targets, and
   to `wallets:control remove` refcounting?
7. Should st-ws-server gain a Redis read on every authenticated handshake, or only a
   message plus sweep? Reconnect storms after a deploy multiply that cost.
8. Arena: `arena_entrants` and `arena_clone_origins` RESTRICT bot deletion. What happens
   to a deleted user's arena entrants and clones?
