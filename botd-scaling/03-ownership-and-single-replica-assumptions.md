# 03 — Ownership and single-replica assumptions in st-botd (audit, 2026-10-26)

Scope: every place the code assumes ONE botd process, and what breaks with N replicas. Facts only, no target architecture.

## 0. Source tree used (READ FIRST)

- The local checkout `/home/anand/TrenchersAI/solana-terminal` is at `fe287fe63` (2026-09-01) and is **11,155 commits behind origin/main**. The line counts in BRIEF-CONTEXT.md (bot_engine.rs 28,949; control.rs 1,521) describe that stale tree.
- This audit reads **origin/main `e761296ac` (2026-10-25)** = production, extracted read-only with `git show origin/main:<path>` (no checkout, no git writes). On origin/main: bot_engine.rs = 69,293 lines, control.rs = 2,635, events.rs = 4,434, status.rs = 707, lib.rs = 761, main.rs = 544, wallet_ledger.rs = 4,111, bot_lifecycle.rs = 2,228.
- **All path:line refs below are origin/main `e761296ac` lines** unless marked `(local fe287fe63)`.
- `crates/st-botd/src/ledger_drift.rs` does NOT exist on origin/main (no file, no `ledger_drift` symbol in crates/). New on main: `crates/st-botd/src/presence_gate.rs`, `gate_stats.rs`, `crates/st-sniper/src/dormancy.rs` (1,585 lines).

Legend: **C** = CONFIRMED in code; **H** = HYPOTHETICAL (reasoned, not observed); **U** = UNKNOWN.

## A. Boot guards

1. **C** `crates/st-sniper/src/wallet_ledger_bootguard.rs` is byte-identical between local and origin/main (227 lines).
   - `WalletLedgerBackend::from_env()` reads `WALLET_LEDGER_BACKEND`; only `redis` (case-insensitive) → `Redis`, everything else incl. unset → `InMemory` (`wallet_ledger_bootguard.rs:67-72`).
   - `replica_count_from_env()` reads `REPLICA_COUNT`; unset or unparseable → **defaults to 1 with a warn** (`:135-158`). So the static guard cannot see a real multi-replica deploy unless an operator injects REPLICA_COUNT.
   - `signing_enabled_from_env()` = `BOT_SIGNER_MODE==privy` OR `BOT_BUY_GATE_MODE==blocking` (`:119-127`).
   - `assert_wallet_ledger_safe` refuses ONLY when all three hold: InMemory AND replica_count>1 AND signing_enabled (`:100-111`). Redis at any count, or signing off, passes (tests `:186-199`).
2. **C** Call site: `crates/st-botd/src/lib.rs:247-256` (hard `?` boot failure). Secondary runtime cross-check `lib.rs:262-280`: if InMemory && signing, `heartbeat_repo.list_alive(45)` (`crates/st-db/src/repo_engine_heartbeat.rs:65`) and **only logs `error!`** if >1 alive engine in region. Not enforcing.
3. **C** Grounding-mode guard: `GroundingMode::from_env` reads `WALLET_LEDGER_GROUNDING_MODE` (`crates/st-sniper/src/bot_engine.rs:570`); `assert_grounding_mode_safe` (`bot_engine.rs:1040-1105`):
   - `Disabled` → always OK (`:1050`).
   - `OwnWalletNative` → refuses if `replica_count != 1` (`:1052-1054`) or not one-bot-per-user.
   - `SharedWalletNative` → refuses if `replica_count != 1` (`:1078-1080`, message: "multi-replica needs the deferred per-user fenced lease + cross-process reservation (R23, NOT built)") and if a user has >=2 custodial bots.
   - `SharedWalletReconciled` → always refused while `SHARED_WALLET_RECONCILE_WIRED = false` (`:595`, `:1095`).
   - Called at engine start `bot_engine.rs:2763`, using REPLICA_COUNT (`:2713`) and the cohort from `list_active_in_region` (`:2701`). Same REPLICA_COUNT default-1 weakness.
4. **C** Other single-region/single-process switch: `CONTENTION_BACKEND` defaults `in_memory` (`crates/st-botd/src/lib.rs:224-233`); `redis` builds `RedisContentionTracker`. No boot guard ties it to replica count.
5. **Prod config:**
   - **C** `k8s/frankfurt/apps/st-botd.yaml` has NO `REPLICA_COUNT`, `WALLET_LEDGER_BACKEND`, `BOT_SIGNER_MODE` or `BOT_BUY_GATE_MODE` literal; env comes from `envFrom: secretRef trenchers-secrets` (`:53-55`). `git grep` on origin/main finds `WALLET_LEDGER_BACKEND` and `REPLICA_COUNT` in no deploy yaml → in prod **backend = InMemory, REPLICA_COUNT = 1 (defaulted)** unless set in a secret.
   - **C/H** `WALLET_LEDGER_GROUNDING_MODE` is set in `k8s/frankfurt/secrets/secrets.enc.yaml:15` (SOPS encrypted). The ciphertext is 20 bytes, which matches `shared_wallet_native` (20 chars), and `crates/st-botd/src/main.rs:17-19` (local tree) documents prod as `shared_wallet_native` + in_memory + REPLICA_COUNT=1. Value itself is **U** (not decrypted).
   - Consequence (**H**): scaling the Deployment to 2 without also setting REPLICA_COUNT=2 passes BOTH guards (both see 1) → only the heartbeat `error!` log fires. Setting REPLICA_COUNT=2 with grounding `shared_wallet_native` refuses boot regardless of WALLET_LEDGER_BACKEND.
6. **RedisWalletLedger exists and looks complete (C)** — `crates/st-sniper/src/wallet_ledger.rs`:
   - Trait `WalletLedgerStore` (reserve/commit/confirm/release/credit/set_bot_floor/resync/reap_orphans/free/floor/is_grounded/inflight_count) (`wallet_ledger.rs:244`).
   - `RedisWalletLedger` implements it with Lua scripts over keys `walletfree:{user}`, `walletinflight:{user}` (HASH), `walletseq:{user}` (INCR), `walletfloor:{user}` (HASH bot→floor) (module doc `wallet_ledger.rs:19-30`; `RESYNC_LUA` `:1259`).
   - RAM-only parts even on Redis backend: the `grounded` latch and free/floor/inflight hint live in a per-process `cache: Arc<Mutex<LedgerCache>>` (`wallet_ledger.rs:1337-1343`, `mark_grounded` `:1469`). With N replicas each replica keeps its own "grounded" flag (H: harmless for money, but un-grounded replicas fall back to getBalance per the `is_grounded` doc).
   - Wiring: `select_wallet_ledger_at_spawn` builds `RedisWalletLedger::new(redis, user_id)` + `seed_if_absent` when backend=Redis (`bot_engine.rs:4830`, `:4952-4968`). **Fallback trap (C, `bot_engine.rs:4970-4985`):** backend=Redis but no Redis manager wired → warn and FALL BACK to InMemory, while the BootGuard already passed because backend=Redis. st-botd always calls `.with_redis(redis.clone())` (`lib.rs:325`), so not reachable from st-botd today.
   - Never enabled in any manifest (C, see A.5). Production behaviour of the Redis backend is **U** (no evidence it has ever run).
   - **Per-bot-wallet bots ignore the backend (C):** the doc at `bot_engine.rs:4800-4815` (line `:4809`) says per-bot (delegated `bot_wallets`) ledgers are always in-process because "one engine per bot is enforced by region ownership (single-replica st-botd ...)". So Redis backend does NOT protect a bot that is double-run.

## B. WalletLedger: keying, lifetime, grounding, RAM-only state

1. **C Keying.** Live non-bot-wallet bots get ONE ledger per `user_id` (`select_wallet_ledger_at_spawn`, `bot_engine.rs:4830`; `wallet_ledgers.entry(user_id)` `:4968`). Delegated per-bot-wallet bots get a per-`bot_id` entry in `bot_wallet_ledgers` (removed in `stop_bot` `:6922`, backstop `remove_if` `:11319`). Paper bots get a per-bot `paper_ledgers` entry (struct field `:4338`).
2. **C Lifetime.** Created lazily on the first `spawn_bot` for that user on THIS engine. Dropped in `stop_bot` when no remaining task on this engine has that user_id (`bot_engine.rs:6936`, "drop-on-last-stop"). The scope is "tasks on this process", not "bots of this user in the fleet". With the Redis backend only the Rust handle is dropped; the Redis keys stay (no DEL/TTL seen).
3. **C Grounding / resync.** Resync ticker every `WALLET_LEDGER_RESYNC_CADENCE` = 60 s (`bot_engine.rs:252`); orphan reaper TTL 45 s, alert-only (`:237`). Per-user target wallet = "first-task-wins" among this engine's tasks (guard text `:1071-1093`).
4. **C Chain-balance inputs are broadcast, not owned.**
   - `wallet_balance_consumer.rs` pattern-subscribes `grpc:botwallet:*` (pub/sub, `:107`). It writes `bots.observed_balance_lamports` (idempotent write-through, header `:2-15`) and calls `engine.on_wallet_frame` (`:234`) and `on_wallet_stream_connected` (`:195`). Every replica gets every frame.
   - `funding_watcher.rs` polls every 10 s (`:54`) and does Draft→Funded transitions + `observe_balance`. Its own header says these are idempotent (`:34`).
   - **H:** with N replicas both are duplicated work. They are not double-spend risks: writes are idempotent and the transitions go through the FSM.
5. **C RAM-only per-process state on `BotEngineInner`** (struct at `bot_engine.rs:4210`): `tasks` `:4290`, `lifecycle_locks` `:4301`, `wallet_ledgers` `:4322`, `paper_ledgers` `:4338`, `bot_wallet_ledgers` `:4347`, `dormant` `:4386`, `dormant_clears` `:4397`, `blocked` `:4411`, `exiting` `:4416`, `buys_paused_snapshots` `:4277`, `pnl_limit_trips` `:4284`, `trade_clock_carry` `:4269`, `watch_snapshots` `:4251`. Plus per-task `RebuyGuard` (`crates/st-sniper/src/rebuy_guard.rs:12-14`, "owned by the bot task") and `open_positions`.
6. **ledger_drift.rs:** UNKNOWN / not present on origin/main.
7. **Wallet-truth spend gate (docs):** the doc on origin/main is 3,619 lines, so the brief's L1666-1782 range no longer applies. Not re-read. Code-side facts are covered by A.6 and B.3.

## C. Bot ownership (who runs bot B)

1. **C There is NO persisted owner, lease, instance id or fencing token for a bot.**
   - `git grep` of migrations, st-db, st-sniper and st-botd for owner/lease/instance/claimed_by/fencing finds only unrelated tables (`falcon_tier_claim`, a ClickHouse writer_epoch).
   - `spawn_bot` (`bot_engine.rs:6239`) writes NOTHING to the DB to claim the bot. Its checks are:
     - the in-process per-bot `lifecycle_lock` (`:6246`);
     - `task_is_live` on the local `tasks` DashMap (`:6267`);
     - fresh DB `state == Active` (`:6301`);
     - `bot.region == engine.region` (`:6312`);
     - `run_state == "running"` (`:6322-6342`);
     - live entitlement;
     - then `register_task_if_absent` on the LOCAL map (`:4687`, called `:6709`).
2. **C** The `lifecycle_locks` DashMap (`:4301`) is a `tokio::sync::Mutex` per bot in RAM. It serializes only callers sharing this in-process map (spawn_bot comment `:6240-6246`), i.e. one process. Test `two_concurrent_spawns_yield_one_task_and_one_ledger` (`:60898`) is single-process.
3. **C Region is the only partition key.**
   - `list_active_in_region`: `WHERE state='active' AND region=$1` (`crates/st-db/src/repo_bots.rs:936-947`; wrapper `bot_lifecycle.rs:980`).
   - `list_runnable_in_region` adds `AND run_state='running'` (`repo_bots.rs:963-975`; wrapper `bot_lifecycle.rs:999`).
   - Region comes from env `REGION`, default `us-east` (`crates/st-botd/src/lib.rs:235`). Two replicas in one region select the identical set.
4. **C FSM SQL.**
   - `BotLifecycle::transition` = `get()` then `update_state` (`bot_lifecycle.rs:808-826`). That is read-then-write, no `FOR UPDATE`.
   - `update_state` = plain `UPDATE bots SET state=$1 WHERE id=$2` (`repo_bots.rs:1567`).
   - A CAS variant `transition_expecting`/`update_state_expecting` exists (`bot_lifecycle.rs:849`, `repo_bots.rs:1585`).
   - Dormancy run_state flips ARE conditional:
     - sleep `... WHERE id=$1 AND state='active' AND run_state='running'` (`repo_bots.rs:2484-2486`);
     - block `:1320-1322`;
     - wake `... AND run_state='dormant' AND run_reason = ANY($2)` (`:1284-1287`).
   - **None of these is held while a task runs.** No DB state stops a second replica from spawning an Active+running bot.
5. **C Sells are cross-replica deduped; buys are not (as far as found).**
   - `bot_sell_claims` PK `(bot_id, mint, sell_epoch)`, `INSERT ... ON CONFLICT DO NOTHING` before `execute_swap` (`migrations/20260626000002_bot_sell_claims.sql:1-30, 80`). Its header explicitly names "a second engine replica" as the threat.
   - Manual sell clicks are admitted in DB (`manual_sell_clicks`, `bot_engine.rs:7206`).
   - Buy-side: duplicate protection found is per-task RAM (`RebuyGuard`, open_positions, the 45 s manual double-buy guard `bot_engine.rs:7343`).
   - **No pre-swap durable BUY claim found (U: not exhaustively searched in st-engine/executor.rs).** Docs §4 lists "durable buy-claim" as NOT built (`docs/architecture/st-botd.md:380-398`).

## D. Control plane (`crates/st-botd/src/control.rs`)

1. **C Names.**
   - Stream `botcmd:{region}` (`crates/st-common/src/bot_channels.rs:230-231`).
   - Group `botd` (`bot_channels.rs:214`), created with `XGROUP CREATE ... $ MKSTREAM`, BUSYGROUP tolerated (`control.rs:957-967`).
   - **Consumer name = `format!("{region}-{}", std::process::id())`** (`control.rs:903`).
   - **H (high confidence):** `docker/Dockerfile:167` is exec-form `CMD ["st-botd"]` with no init wrapper, so st-botd is PID 1 in every pod. Every replica would therefore use the SAME consumer name `us-east-1`, which makes all replicas one consumer as far as Redis PEL accounting goes.
2. **C Read order.**
   - On every (re)connect the consumer first runs `XAUTOCLAIM` with `AUTOCLAIM_MIN_IDLE_MS = 0` from `0-0` (`control.rs:93`, `:995-1006`). The comment says this is safe because it is "single-consumer, so any pending entry is ours from a previous crashed run" (`:90-92`).
   - It then blocks on `XREADGROUP >` (BLOCK 5000 ms, COUNT 64; `:87-89`).
3. **C ACK after apply, on Ok OR Err** ("LOCKED" policy, `control.rs:30-35`; `XACK` at `:1098`).
   - A failed spawn is not redelivered; the DB reconcile loop heals it.
4. **C Idempotency (`control.rs:18-28`).**
   - (1) spawn/stop are no-ops if already in the target state.
   - (2) A per-bot `last_applied_seq` fence held in a local `HashMap` inside the consumer task (`:905`). The doc says verbatim "RAM-only is sufficient single-replica" (`:26`).
   - (3) The DB reconcile backstop.
   - Manual sells are additionally deduped in DB by `client_attempt_id` admission (`:596-625`).
5. **C Freshness-bounded actions:** `ClosePosition | OpenPosition | AdjustAllocation | SetPositionHold` (`control.rs:126-134`), max age `MANUAL_COMMAND_MAX_AGE_SECS` (`:110`).
   - **Routing:** there is none. The engine looks the bot up in its LOCAL `tasks` map (`bot_engine.rs:7241-7247`). With no local task it takes the no-task branch (dormant or not running), and the command is reported dropped to the user (`notify_manual_command_dropped`, doc `control.rs:136-160`) and ACKed.
6. **H What N consumers in group `botd` do.**
   - Redis delivers each entry to exactly ONE consumer. A `Spawn(B)`, `Stop(B)`, `ClosePosition(B)` or `SetMintRejected(B)` lands on an arbitrary replica, not the one running B.
   - **Spawn:** the receiving replica spawns B, while another replica may already run B (double-run).
   - **Stop:** only the receiving replica stops its copy. Another replica's copy keeps trading until ITS reconcile sees B non-Active (≤10 s).
   - **Manual close/open:** fails with "dropped" whenever it lands on a non-owner.
   - **Fence:** the `last_applied_seq` map is per-process, so the out-of-order fence does not hold across replicas.
   - **Restart theft:** if names differ, a restarting replica's `XAUTOCLAIM min_idle=0` steals every other replica's in-flight pending entries and re-applies them (duplicate apply). Spawn/stop survive that; a manual open/close is guarded by age and by DB admission for sells only.

## E. Status (`crates/st-botd/src/status.rs`)

1. **C One key per REGION:** `botd:status:{region}` (`bot_channels.rs:242-243`). No instance component.
   - Heartbeat task writes it every 2 s (`status.rs:57`, `spawn_heartbeat_writer` `:217`) with `SET EX BOTD_STATUS_TTL_SECS` = 120 s (`status.rs:143,190`; `bot_channels.rs:593`).
   - The doc carries `running_bot_ids` = THIS engine's local `tasks` keys, plus `buys_paused`, `dormant_bot_ids`, `dormant_reasons` and `blocked_bots` from local RAM (`status.rs:160-180`).
2. **C** Fleet-stats task every 5 s (`status.rs:62`, `:251`). It writes Prometheus gauges from DB counts over the LOCAL running set (`:258-296`) and per-bot `botd:watching:{bot}` / `botd:watching_doc:{bot}` with TTL, DEL-ing emptied ones (`:312-372`).
3. **C st-api reader** (`crates/st-api/src/botd_control.rs`):
   - It treats the doc as fresh if `engine_present && now - heartbeat_ts <= BOTD_STATUS_STALE_SECS (6)` (`:1528-1530`; `bot_channels.rs:565`).
   - It says "engine offline" only past `BOTD_STATUS_OFFLINE_SECS = 45` (`botd_control.rs:1653-1661`; `bot_channels.rs:582`).
   - Per-bot "running" = `running_bot_ids.contains(bot_id)` (`botd_control.rs:1690`, `:1741`).
   - `crates/st-api/src/ai_spawn_adapter.rs:566` also reads the key.
4. **H Two writers:** last-writer-wins every 2 s. Each bot flips between running and not-running depending on which replica wrote last, the dormant/blocked/buys_paused sets are partial, and the fleet gauges are per-replica partial sums. Liveness looks fine as long as ANY replica is alive, which hides a dead replica.
   - Per-bot watching keys are written only by the replica holding the task. A double-run bot gets two writers.

## F. Events (`crates/st-botd/src/events.rs`)

1. **C Pub/sub publishing.**
   - Channels `bots:events` (aggregate), `bots:events:critical` and `bots:events:{user}` (`events.rs:144`, `:3499-3500`, `:3892`).
   - Two-stage pipeline with BULK and CRITICAL queues of 4096 each (`:155`, `:164`), plus a critical mpsc lane of 4096 (`:196`).
   - Shed counts: `botd_events_dropped_total{reason=queue_full|queue_full_critical|publish_failed}` (module doc `:13-75`).
   - Shutdown drain 5 s (`:190`).
2. **C Per-user sequence is already multi-producer safe.**
   - `BOTS_USER_SEQ` uses an atomic Lua `INCR rt:useq:{user}` + PUBLISH (`crates/st-common/src/user_seq.rs:11-27, 62`).
   - It was written for "two producers (st-botd and st-api)" (`:26-27`).
3. **C Facts stream `bots:facts`** (`events.rs:338-342`, `:4068`) with a per-publish token `bots:facts:tok:{token}` (`:4060`).
   - Consumed by st-api `facts_stream.rs`: ONE consumer group across st-api replicas, `XAUTOCLAIM` after idle, and XACK only after durable effects (`crates/st-api/src/facts_stream.rs:1-30`).
   - Effects are idempotent on the fact id: `bot_notifications.fact_key`, `bot_points_awards (user,trade,leg)`, and the PostHog uuid.
   - This is **correctness-bearing for bells and points**, not for money. It is safe with N botd producers because dedupe is per fact.
   - **H:** a double-run bot produces two DIFFERENT real trades, hence two facts, both legitimately recorded.
4. **C st-api pub/sub subscriber** (`botd_control.rs:1801-1848`) re-broadcasts into its in-process `event_tx` for its WS clients and the four backend consumers (notification writer, analytics, gamification, alert tap; comment `:1814-1824`). st-ws-server subscribes for WS fan-out (per the module doc `events.rs:9-11`; not re-verified in st-ws-server code).
   - **Classification:** WS fan-out is informational. Bells and points are correctness for UX/points, deduped by fact id. **No money or settlement write was found that is driven by bots:events.** Trades and fees are written by the engine/executor itself (U: executor.rs not re-read here).

## G. Reconcile loop + dormancy

1. **C Reconcile.**
   - Every `RECONCILE_CADENCE` = 10 s (`bot_engine.rs:492`).
   - `reconcile_once` (`:3231`) reads `list_runnable_in_region(region)` (`:3233`), diffs it against the LOCAL `running_bot_ids()`, then calls `spawn_bot` for every desired-but-not-local id and `stop_bot` for every local-but-not-desired id.
   - Boot rehydrates `list_active_in_region` and spawns each (`:2701`, rehydrate loop after the reconcile spawn).
   - **CONFIRMED by code shape:** with 2 replicas in one region, each replica's desired set is ALL runnable bots of the region and its live set is only its own tasks. Within ≤10 s EVERY replica runs EVERY bot. Nothing in `spawn_bot` consults another replica (C.1).
   - Reconcile is enabled only in st-botd (`.with_reconcile_loop(enable_reconcile)`, `crates/st-botd/src/lib.rs:330`).
2. **C Dormancy** (`crates/st-sniper/src/dormancy.rs`, wired in `bot_engine.rs:3040-3166`). It runs only where reconcile is enabled (`dormancy_enabled = self.reconcile_enabled`, `:2627`).
   - Loops: `dormancy_sleeper`, `dormancy_sweeper` every `DORMANCY_SWEEP_CADENCE` = 30 s (`dormancy.rs:107`, `dormancy_sweep_once` `bot_engine.rs:3355`), and `dormancy_clock_sweeper` (`:3407`).
   - Engine-owned axis `bots.run_state` ∈ {running, dormant, blocked}, plus `run_reason`, `run_since` and `run_needed_lamports`. The writes are CAS UPDATEs (C.4).
   - Wake: `wake_bot` (`bot_engine.rs:5106`) flips the row under the local lifecycle lock, then spawns locally.
   - **H at N>1:** the DB CAS makes the sleep/wake TRANSITION single-winner. The wake's local spawn plus every other replica's reconcile then spawns the bot everywhere (G.1). A sleep CAS on replica A does not stop B's task until B's reconcile sees run_state≠running (≤10 s). The in-RAM `dormant`/`blocked` maps are per-replica, so the status doc (E) is partial.

## H. SIGTERM drain + manifests

1. **C** `main.rs:495-516` → `drain_bot_engine` (`crates/st-botd/src/lib.rs:621-640`):
   - pause the trading gate (stragglers refuse to submit);
   - stop the funding watcher (5 s);
   - `BotEngineHandle::shutdown(30 s)` (`bot_engine.rs:7856`): sends `Stop` to every task and waits ≤30 s. Its doc says "remaining tasks are aborted — they may have been mid-swap and the on-chain side may still land; reconciliation catches stragglers at next boot";
   - events publisher drain 5 s.
   - **There is no explicit wait-for-in-flight-tx-confirmation.** Each task finishes its current loop step before handling Stop (H).
2. **C Prod** `k8s/frankfurt/apps/st-botd.yaml`:
   - `replicas: 1` (`:15`), `strategy: Recreate` (`:17`), `terminationGracePeriodSeconds: 40` (`:28`);
   - header says "SINGLETON ... NOT autoscaled, NO PDB" (`:1-8`);
   - resources requests cpu 3 / memory 4Gi, limits cpu 4 / memory 6Gi (`:285-292`);
   - no REPLICA_COUNT env.
3. **C Staging** `k8s/staging/apps/st-botd.yaml`: replicas 1 (`:17`), Recreate (`:19`), grace 40 (`:33`), 500m/512Mi → 1500m/1Gi (`:129-130`).
4. **C Testing** `k8s/testing/apps/st-botd.yaml`: replicas 1 (`:18`), Recreate (`:23`), grace 40 (`:33`).
5. **H** Recreate is what prevents two pods overlapping during a deploy today. A RollingUpdate or a second replica gives overlap with no lease.

## I. Tests inventory (origin/main)

- **`bot_engine.rs`** (795 `#[test]`/`#[tokio::test]`). Single-replica concurrency and ownership related:
  - `two_concurrent_spawns_yield_one_task_and_one_ledger` `:60898`
  - `stop_racing_reconcile_respawn_ends_stopped` `:60944`
  - `spawn_bot_noop_paths_prune_lifecycle_lock` `:61029`
  - `reconcile_spawns_missing` `:60699`
  - `reconcile_stops_orphan` `:60708`
  - `reconcile_leaves_a_running_bot_whose_row_stopped_decoding_alone` `:60722`
  - `reconcile_respawns_panicked_task` `:60746`
  - `reconcile_classifies_structural_spawn_failures` `:60760`
  - `reconcile_noop_when_in_sync` `:60776`
  - `reconcile_handles_simultaneous_spawn_and_stop` `:60786`
  - `two_concurrent_try_sell_same_bot_mint_yield_exactly_one_onchain_swap` `:39213`
  - `slot_collision_no_longer_hides_double_sell` `:39308`
  - `grounding_mode_disabled_is_default_and_never_grounds` `:59541`
  - `should_resync_refuse_own_wallet_native_when_multi_replica_or_multi_bot` `:59554`
  - `shared_wallet_native_allows_multi_bot_single_replica_refuses_multi_replica` `:59774`
  - dormancy wake/sleep tests: `:47443-48846`, `:67953-68125`.
- **`crates/st-sniper/tests/lifecycle_db.rs`** (DB, `#[sqlx::test]`):
  - `create_persists_drawdown_stop` `:86`
  - `should_round_trip_bot_lifecycle_state_transitions` `:117`
  - `new_bot_provisions_privy_without_custodial_keypair` `:241`
  - `paper_bot_provisions_no_wallet` `:323`
  - `should_persist_buy_then_partial_sell_then_full_exit` `:381`
  - `should_list_active_only_in_matching_region` `:730`
  - `should_surface_funding_views_for_draft_and_funded_bots` `:805`
  - `should_reject_withdraw_for_privy_bot` `:905`
  - `should_reject_withdraw_to_unlisted_destination` `:945`
  - `should_include_archived_bots_in_any_state_list` `:1000`
  - `should_allow_withdraw_to_verified_destination` `:1068`
- **`crates/st-botd/src/control.rs`** (53 tests):
  - `stale_seq_is_dropped` `:1433`
  - `duplicate_spawn_same_seq_is_dropped_by_fence` `:1452`
  - `fence_advances_on_err_so_redelivery_is_dropped` `:1466`
  - `per_bot_fence_is_independent` `:1510`
  - `open_does_not_advance_fence_so_concurrent_restart_survives` `:1767`
  - `close_does_not_advance_fence_so_concurrent_restart_survives` `:1785`
  - `archive_commands_validate_generation_and_advance_lifecycle_fence` `:1392`
  - sell-admission tests `:2016-2145`
  - `every_fenced_manual_close_notifies_fresh_or_stale` `:2235`
  - `stale_close_after_newer_lifecycle_command_is_fenced` `:2346`
- **`status.rs`** (6): heartbeat cadence/doc tests `:495-691`.
- **`lib.rs`** (3): supervisor restart tests `:656`, `:699`.
- **`wallet_ledger_bootguard.rs`**: `startup_refuses_unsafe_multireplica_config` `:167`, backend parse `:203`.
- No `crates/st-botd/tests/` dir.
- **GAP (C): no test anywhere runs two engines / two consumers / two status writers against shared Redis/PG.**

## Summary table

| Assumption | Where (path:line) | Why safe today | What breaks at N>1 | Fix class |
|---|---|---|---|---|
| One process owns every bot in a region | `bot_engine.rs:6239-6709` (spawn checks local map only), `repo_bots.rs:936-975` | replicas:1 + Recreate (`k8s/frankfurt/apps/st-botd.yaml:15-17`) | Reconcile (`bot_engine.rs:3231`) spawns ALL region bots on EVERY replica in ≤10 s → every bot double-runs | coordination (lease/shard) + DB owner column (redesign) |
| Per-bot lifecycle lock serializes spawn/stop | `bot_engine.rs:4301`, `:5062` | one DashMap = one process | No cross-process exclusion; spawn/stop races across replicas | coordination (fenced lease) |
| Per-user WalletLedger in RAM | `bot_engine.rs:4830-4985`, bootguard `wallet_ledger_bootguard.rs:100-111` | single process; guard refuses InMemory+N>1+signing | Each replica has its own ledger → double-spend of shared wallet; guard bypassed if REPLICA_COUNT not injected (`:135-158`) | code (Redis backend exists) + config + guard hardening |
| Per-bot-wallet / paper ledgers in RAM regardless of backend | `bot_engine.rs:4800-4815` | "one engine per bot" | Double-run bot double-buys from its own wallet even with Redis backend | coordination (ownership) |
| GroundingMode SharedWalletNative needs REPLICA_COUNT=1 | `bot_engine.rs:1071-1093`, prod secret `k8s/frankfurt/secrets/secrets.enc.yaml:15` | REPLICA_COUNT defaults 1 | Hard boot refusal once REPLICA_COUNT>1 set; silent pass if not set | redesign (R23 fenced lease + cross-process reservation, per guard text) |
| Contention tracker in-memory | `crates/st-botd/src/lib.rs:224-233` | one process | admit decisions not shared | config (`CONTENTION_BACKEND=redis` exists) |
| Control consumer name unique / single consumer | `control.rs:903`, `:90-93` | one pod | Same name `us-east-1` on all pods (PID 1, H); commands land on a random replica; XAUTOCLAIM min-idle 0 steals peers' pending | code (pod-name consumer, per-owner routing) + redesign (per-shard streams) |
| Out-of-order fence in RAM | `control.rs:23-26`, `:905` | one consumer | Fence not shared → stale stop/spawn reorder across replicas | code/DB (persisted seq) |
| Manual commands reach the task's process | `bot_engine.rs:7241-7247` | the only process has the task | Close/Open dropped when routed to non-owner | coordination (owner-addressed routing) |
| `botd:status:{region}` single writer | `bot_channels.rs:242`, `status.rs:57,143-190` | one writer | Last-writer-wins flapping of running set; dead replica hidden | code (per-instance keys + merge in st-api `botd_control.rs:1528-1741`) |
| Dormancy maps/status per process | `bot_engine.rs:4386-4416`, `3040-3166` | one process | Partial dormant/blocked view; wake spawns everywhere | code + ownership |
| Shutdown has no handover | `lib.rs:621-640`, `bot_engine.rs:7856`, Recreate | Recreate = no overlap | Rolling/scale events overlap with no lease; aborted mid-swap tasks | coordination (lease with drain handover) |
| FSM transition read-then-write | `bot_lifecycle.rs:808-826`, `repo_bots.rs:1567` | low concurrency, single engine | Lost-update across replicas (CAS variant exists `:849`) | DB constraint/CAS |
| Sell dedupe | `migrations/20260626000002_bot_sell_claims.sql:80` (PK) | — already cross-replica safe | Nothing (C) | none |
| Buy dedupe | RebuyGuard `rebuy_guard.rs:12-14`, `bot_engine.rs:7343` (RAM) | one task per bot | Two tasks buy same mint twice | DB constraint (durable buy-claim, listed NOT built in `docs/architecture/st-botd.md:380-398`) |
| Facts / user-seq producers | `user_seq.rs:11-27`, `facts_stream.rs:1-30` | designed multi-producer | Nothing (C) | none |
