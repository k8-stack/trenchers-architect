# 03c - Paper, dormancy, funding watcher, config, wallet, stop/archive (botd scaling audit)

Date 2026-10-26. Audit only.

## 0. SOURCE BASELINE WARNING (read first)

The local checkout `/home/anand/TrenchersAI/solana-terminal` is on branch `main` at **fe287fe63 (2026-09-01)**,
46 days behind `origin/main` **e761296ac (2026-10-25, PR #3956)**, which is what prod runs. The local tree has
NO dormancy code at all (`grep -i dormant crates/st-sniper/src/bot_engine.rs` = 0 hits; bot_engine.rs is 28,949
lines locally vs **69,293** on origin/main). The line counts in BRIEF-CONTEXT.md match the STALE tree.
**Commit cited: e761296ac.** Every path:line below is verified against the worktree `/home/anand/TrenchersAI/st-wt-botd-audit` (HEAD e761296ac, same lines as `git show origin/main:<path>`).
Sibling helpers using the local tree are reading code that is not in prod.

Shorthand: `BE` = crates/st-sniper/src/bot_engine.rs, `RB` = crates/st-db/src/repo_bots.rs, `FW` = crates/st-sniper/src/funding_watcher.rs,
`BL` = crates/st-sniper/src/bot_lifecycle.rs (all origin/main e761296ac).

## A. Paper bots

**Divergence point (CONFIRMED).** There is no separate paper code path for decisions; paper and live share the
whole task loop. The split is the executor chosen at spawn: `BE:6362` `if bot.paper_mode { PaperBotTradeExecutor }
else { live signer + entitlement gate }`. `BE:11640-11645` comment: paper bots run the BUY path, write `bot_trades`
and emit Bot* events; "the executor is the only difference". Further `ctx.paper_mode` branches are accounting
only (fees `BE:15247`, `BE:15264`, outflow `BE:15082`, timing `BE:14922`). `PaperBotTradeExecutor` at `BE:23879`
returns synthetic results with signature `paper:<rand u64 hex>` (`BE:23977-23981`). Optional
`with_landing_executor` (`BE:6368-6372`) lets a paper fill read real landing quotes (`paper_landing_from_executor`).

**Paper balance model (CONFIRMED).** DB is truth, RAM is a cache:
- Truth = `free_balance_query!` (`RB:2398-2418`): `GREATEST(0, allocated_lamports + SUM(pnl - fees) FROM bot_trades
  - SUM(sol_cost) FROM bot_positions - SUM(cost_lamports>0) FROM bot_tx_attempts)`. Pure derivation, no stored balance.
- `PaperBalanceSource` (`crates/st-sniper/src/paper_balance_source.rs:23-37`) reads it via `PgBotsRepo::free_balance_lamports`.
- RAM: per-bot paper ledger in `paper_ledgers: DashMap<Uuid, PaperLedgerEntry>` seeded at spawn (seed-read failure seeds 0,
  test `BE:61136`), re-grounded every resync tick by `paper_resync_tick_once` (`BE:998-1017`, unconditional, reservation-aware).
- `adjust_paper_allocation` (`BE:5086`, body `BE:5011-5033`) only credits/debits the RAM ledger, then `wake_bot(..,"allocation")`.
  The DB write of `allocated_lamports` is done by the caller (st-api) via `RB:3148`/`RB:3648` (`allocated_lamports + $2`).
- Fills are written through `BotTradePersist::record_buy` / `record_sell` (trait `BE:23118`, Pg impl `BE:24668`, `BE:24853`):
  `bot_trades.try_insert` (`RB:6691`, ON CONFLICT DO NOTHING) then `bot_positions` row, same tables as live. Modeled
  fees go into `bot_trades.fees_lamports` (`BE:15247-15270`).

**Two replicas running the same paper bot (HYPOTHETICAL, mechanism CONFIRMED).**
- Same trigger (same mint+slot): second `bot_trades` insert is swallowed by
  `uniq_bot_trades_mint_slot_bot_side (bot_id,mint,side,slot) WHERE slot IS NOT NULL`
  (`migrations/20260428000001_bot_trades_idempotency.sql:25-27`); paper auto-buys carry the trigger slot
  (`BE:15386` `slot: (slot != 0).then_some(slot)`), so they ARE covered. Manual buys use slot 0 -> NULL -> NOT covered.
  The swallow is reported as a duplicate, not success (`BE:24740-24755`, `swallowed_buy_outcome`).
- Different mints: each replica gates on its OWN RAM ledger seeded from the same DB free balance, so both can spend the
  full allocation before the next resync tick -> paper over-allocation (DB free clamps to 0 at read, `GREATEST(0, ..)`).
- Also the per-mint admission guard (`coordinator.rs:15-22`, `try_admit_buy` idempotent over (mint,bot_id)) is only
  cross-process when `CONTENTION_BACKEND=redis`; default is `in_memory` (`crates/st-botd/src/lib.rs:224`). Prod/staging
  set it in SOPS (`k8s/frankfurt/secrets/secrets.enc.yaml:28`, `k8s/staging/secrets/secrets.enc.yaml:25`); ciphertext is
  5 bytes, consistent with `redis` not `in_memory` (9) -> HYPOTHETICAL until decrypted.

**Points / gamification side effects (CONFIRMED).** botd does not award points. st-api consumes `BotTradeOpened` /
`BotTradeClosed` from its event broadcast (`crates/st-api/src/main.rs:2760-2820`), leader-gated (`gam_leader.is_leader()`),
and calls `trade_hooks::credit_bot_leg` -> `PointsEngine::award_bot_points` (`crates/st-gamification/src/points.rs:381`).
The comment at `main.rs:2771-2774` says award is "non-atomic read-modify-write ... with no per-trade dedup".
`LegacyReceipts` + `RedisFrameClaims` (`main.rs:2764-2767`) record receipt per frame. So if two botd replicas each
execute AND each emit a BotTradeOpened for different trade ids, points double; a duplicate-swallowed buy emits
no opened event (`record_bot_buy_duplicate`, `BE:15610`). No paper filter seen in `trade_hooks.rs` (grep "paper" = 0 hits)
-> paper bots earn points (CONFIRMED by absence; intent UNKNOWN).

## B. Funding-gated dormancy

**States (CONFIRMED).** Two axes on `bots`: `state` (draft/funded/active/paused/archived ...) and `run_state`
(`running` | `dormant` | `blocked`) with `run_reason` (`paper_spent`, `unfunded`, `below_exit_floor`, off-hours, pnl-limit),
`run_since`, `run_needed_lamports`. Constants: grace 60 s, sweep cadence 30 s (`crates/st-sniper/src/dormancy.rs:97,107`).

**Free balance.** Paper: the `free_balance_query!` body above. Live: `bots.observed_balance_lamports`
(written by FW poll + stream consumer). `MARK_DORMANT_SQL` (`RB:2482-2490`) and `LIST_DORMANT_IN_REGION_SQL`
(`RB:2449-2470`) embed the SAME body, so sleep and wake agree.

**Going dormant (CONFIRMED).** The task decides in RAM (`observe_dormancy` `BE:20415`), sends a `SleepRequest`, and
EXITS. `put_to_sleep` (`BE:5261`) takes the per-bot lifecycle lock, checks the request's task token is still the
registered one (`BE:5313-5318`, `Arc::ptr_eq`), registers the wallet in in-RAM `dormant_wallets` BEFORE the write
(`BE:5352-5361`), then a **DB CAS**: `mark_dormant` / `mark_dormant_live` / `mark_dormant_off_hours` / `mark_dormant_pnl_limit`
(`RB:1041-1130`). Paper SQL: `WHERE id=$1 AND state='active' AND run_state='running' AND paper_mode AND NOT EXISTS
bot_positions AND free < $3` (`RB:2482-2490`). On `Ok(false)` the engine respawns immediately (`BE:5292-5299`).
So the transition is a DB state change guarded by a conditional UPDATE; the RAM `dormant` map is a mirror.

**Wake (CONFIRMED).** `wake_bot` (`BE:5106-5150`): under the local lifecycle lock, `mark_running` /
`mark_running_for_funds` = `UPDATE bots SET run_state='running' ... WHERE id=$1 AND state='active' AND run_state IN
('dormant','blocked')` (`RB:2606-2631`); only on rows_affected=1 does it `spawn_bot`. Triggers: sweep (`BE:3617`),
stream frame via `dormant_wallets`, allocation credit (`BE:5086`), control (`wake_and_spawn_bot` `BE:5219`), manual buy
(`BE:5171`, `mark_running_if_reason`).

**Sweep (CONFIRMED).** Loop at `BE:3088-3165`, every 30 s or on `sweep_now`. `dormancy_sweep_once` (`BE:3355`) lists
ALL dormant rows of the REGION (`list_dormant_in_region`, filter `run_state='dormant' AND state='active' AND region=$1`),
NOT rows owned by this process; batched `getBalance` for live wallets (100/batch, `BE:3499`, `BE:3755`); wakes funded ones.
`dormancy_clock_sweep_once` (`BE:3407`) does the off-hours wakes. The sweep loop also runs the 10-minute `blocked` retry.

**Two replicas sweeping (HYPOTHETICAL, mechanism CONFIRMED).** The wake CAS is safe: only one replica gets rows=1.
But the WINNER spawns the task, and the winner is whichever replica's sweep ticked first, so dormancy wake is a
de-facto ownership re-assignment with no owner check. If the other replica's reconcile then lists the row as running
(`list_runnable_in_region`, region-scoped) and does not have it in its `tasks`, it spawns too (reconcile plan is
set-difference only, `BE:3250-3285`). The stream-frame wake only fires on the replica that slept the bot
(`dormant_wallets` is per process, `BE:5352`); other replicas fall back to the 30 s sweep. RPC `getBalance`
load doubles per replica. The lifecycle lock is a process-local `DashMap` mutex (`BE:5062`), so it does not
serialize across replicas.

**Funding watcher (CONFIRMED).** `FW:1-35`: polls bot wallets every 10 s (`FW:54`), stale sweep every 30 ticks (`FW:61`),
region-scoped `list_funding_views_in_region` (`FW:476-481`). Writes: `bots.observed_balance_lamports` via
`update_observed_balance` (`RB:1931-1945`, value-change guarded, last-writer-wins, no slot ordering) and
Draft -> Funded via `lifecycle.transition` (`FW:794` walletless, `FW:867` observed). `transition` (`BL:808-838`) reads state, validates, then
`update_state` = UNCONDITIONAL write (`RB:1567` -> `write_state(.., None)` `RB:1594`): NOT a CAS. It emits
`TradingEvent::BotFunded` + `FundingEvent` broadcast (`FW:796`, `FW:869`; FundingEvent `FW:835`). Spawned unconditionally in every botd
process (`crates/st-botd/src/lib.rs:428-435`), no leader gate. With N replicas: N x RPC polls, N x BotFunded events
per deposit, and a read-then-write window where a Draft->Funded write can overwrite a concurrent user Start
(Funded->Active) (HYPOTHETICAL; exists at 1 replica vs st-api but widens with N).
The stream consumer (`crates/st-sniper/src/wallet_balance_consumer.rs:5-16, 182`) PSUBSCRIBEs `grpc:botwallet:*`, so every
replica receives every frame; slot-staleness is checked against a per-process `last_slot` map (`:168, :272`) only,
so DB writes between replicas are last-writer-wins (agreeing observers; regress risk HYPOTHETICAL).

## C. Config changes

**Mechanism (CONFIRMED).** Config is a spawn-time snapshot: `BE:6954-6957` "`BotTaskContext.config` is a spawn-time
snapshot, so a config write is invisible to a running task until its next spawn". A config save in st-api
(`reload_engine_config`, `crates/st-api/src/routes/bots.rs:3343-3353`) calls `BotControl::restart_bot`
(`crates/st-api/src/botd_control.rs:205-225`): in Remote mode it XADDs an ordered Stop+Spawn pair to the botcmd stream;
botd runs `restart_bot` = `stop_bot` then `spawn_bot` (`BE:6966-6969`), and spawn re-reads the row and re-derives spend cap,
ledger seed, signer, buy outflow. No read-per-frame, no hot reload.

**Mid-flight (CONFIRMED).** Stop is a mailbox message (`BE:6883`); a buy already inside the executor finishes with the OLD
buy amount; the new task starts after. `run_bot_task` returns on Stop (`BE:10442-10446`).

**Stale config risk (CONFIRMED in code, consequences HYPOTHETICAL).** Reconcile (`BE:3250-3285`) plans on id SETS only
(`plan_reconcile(&desired_set, &live_set, ..)`); it does NOT compare the running task's `active_config_version`
(`BE:6642`) with the row's `config_version`. `control.rs:545-547` states it: "a dropped restart is UNHEALED (DB=active +
task running reads as converged to reconcile)". With N replicas, a restart pair that lands on a replica that does not
hold the task stops nothing there and spawns a second task (spawn on that replica sees no local task), while the owner keeps
running the OLD config indefinitely. `mark_blocked` IS fenced on `config_version` (`RB:1312`, `BE:5531-5536`).

## D. Wallet changes

**Wallet address is immutable per bot (CONFIRMED by absence).** No `UPDATE ... SET wallet_pubkey` and no address
update on `bot_wallets` in `crates/st-db/src` (grep). `bot_wallets.state` moves only by CAS: `created -> delegated`
(`crates/st-db/src/repo_bot_wallets.rs:591`), `delegated -> sweeping` (`:611`), `sweeping|created -> retired`
(`:680, :733, :835`, with `FOR UPDATE`). Sweep start (`crates/st-api/src/routes/bot_wallet.rs:2790-2831`) calls itself
"the trading kill-switch" but only for st-api intents (fund/withdraw/migrate).

**Signer resolution (CONFIRMED).** Once per spawn: `unseal_signer_for` (`BE:7983-8008`) -> `resolve_privy_signer`
(`BE:1990`, delegated `bot_wallets` row -> `PrivySigner::scoped_to(user_id, privy_wallet_id, address)` `BE:2061-2070`)
else custodial `unseal_bot_signer` (keystore unseal of the encrypted key blob, `BE:8080-8091`). Held in the task for its
life: the Signer (custodial: unsealed keypair in RAM), `signer_identity`, `bot_wallet_mode` (`BE:6355-6361`), and the
per-bot `bot_wallet_ledgers` entry (removed at stop, `BE:6922`).
**Gap (CONFIRMED by absence):** `bot_engine.rs` never reads `bot_wallets.state` after spawn (no `sweeping` hits), so a
running task keeps signing after its wallet flips to `sweeping`, unless Privy/st-signing refuses (UNKNOWN, not read).

## E. coordinator.rs and engine.rs

- `coordinator.rs` (1913 lines) is NOT legacy: it is the per-mint buy admission idempotency guard used by every bot buy
  (`coordinator.rs:15-22`; imported `BE:139-142`). Backends: `InMemoryContentionTracker` (`coordinator.rs:352`) or Redis Lua
  (`coordinator.rs:593-620`), chosen by `CONTENTION_BACKEND` in botd (`crates/st-botd/src/lib.rs:224`, default `in_memory`).
  `in_memory` gives ZERO cross-replica protection. Also hosts the "Buy anyway" click claim (`BUY_ANYWAY_CLAIM_TTL` `:199`).
  It spawns nothing.
- `engine.rs` (891 lines) = legacy `SniperEngine` (per-user sniper on `grpc:new_tokens`, `engine.rs:1-10`). Constructed only
  by st-api (`crates/st-api/src/main.rs:1486`) and its tests; no reference from `crates/st-botd` (grep). Not a botd concern.

## F. Stop and archive

**stop_bot (CONFIRMED).** `BE:6804-6950`: under the local lifecycle lock, removes the `tasks` entry, `try_send(Stop)`,
drops watch/buys-paused snapshots and the per-bot wallet ledger, and drops the per-USER `WalletLedger` if no other task of
that user remains in THIS process (`BE:6936`). It does NOT sell. Open positions stay in `bot_positions`; a later spawn
rehydrates them. The exited task is parked in `exiting` and joined later. With N replicas the "last task of this user"
check is per process: two replicas each hold a separate per-user ledger for the same user (HYPOTHETICAL double-spend;
see sibling report on wallet ledger guards).

**archive (CONFIRMED).** Durable, generation-scoped workflow in `bot_archive_requests` (phases fencing/selling/quiescing/
settling/complete; `crates/st-sniper/src/archive.rs`). botd's part: `archive_fence_bot` (`BE:6973-7027`) sends
`ArchiveFence` to the local task's mailbox and acks (`archive.rs:50-75`, CAS on generation+phase);
`archive_quiesce_bot` (`BE:7030`) joins the stopped task and acks quiescence. Liquidation and wallet sweep are driven
outside botd (st-api `bot_wallet.rs` sweep).
**Multi-replica defect (CONFIRMED logic):** on a replica that does NOT hold the task, `mailbox` is None and
`wait_exited_ended` returns true at once because `exiting.get(bot_id).is_none_or(..)` is true for an unknown bot
(`BE:5799` `wait_exited_ended`). It then writes `engine_fenced_at` (`archive.rs:62-64`). The archive coordinator
believes the engine is fenced while the owning replica's task can still buy. Same shape for quiesce. Safe only with 1 replica
or owner-routed commands.

## G. State transitions

| From | To | Trigger | Writer (path:line) | Atomic/CAS? | Safe with N replicas? |
|---|---|---|---|---|---|
| run_state running | dormant (paper) | task idle + free < threshold, after 60 s grace | `put_to_sleep` BE:5261 -> `mark_dormant` RB:1041, SQL RB:2482 | Yes: conditional UPDATE (active, running, paper, no positions, free<$3) | Row CAS safe. Task-token check BE:5313 is per process. CONFIRMED |
| running | dormant (live unfunded / below_exit_floor) | same, live | `mark_dormant_live` RB:1062 | Yes: conditional on observed balance + own wallet + positions rule | Row safe; stream wake only on sleeping replica (BE:5352). CONFIRMED |
| running | dormant (off_hours / pnl_limit) | trading window closed / PnL trip | `mark_dormant_off_hours` RB:1088, `mark_dormant_pnl_limit` RB:1115 | Yes | Row safe. CONFIRMED |
| dormant/blocked | running | sweep, stream frame, allocation, control, manual buy | `wake_bot` BE:5106 -> `mark_running*` RB:1135/1154/1263/1276, SQL RB:2606-2631 | Yes: `run_state IN ('dormant','blocked')` | Wake CAS safe; WHICH replica spawns is a race, and other replicas' reconcile may also spawn. HYPOTHETICAL double task |
| running | blocked | structural spawn refusal | `block_bot` BE:5531 -> `mark_blocked` RB:1312 | Yes: fenced on config_version | Row safe. CONFIRMED |
| draft | funded | balance >= threshold, or walletless | `FundingWatcher::apply_*` FW:794/867 -> `BL:808 transition` -> `update_state` RB:1567 | NO: read-then-unconditional UPDATE | N watchers write + N BotFunded events; can overwrite concurrent Start. HYPOTHETICAL |
| observed_balance X | Y | poll / stream frame | RB:1931 / RB:1994 | Value-guarded, last-writer-wins, no slot in DB | Agreeing observers; stale-overwrite possible. HYPOTHETICAL |
| task (config v) | task (config v+1) | config save -> Stop+Spawn pair | st-api botd_control.rs:205 -> BE:6966 | No (two lifecycle ops; local lock only) | Unhealed if the pair misses the owner (control.rs:545). CONFIRMED gap |
| task running | stopped | pause / stop | `stop_bot` BE:6804 (DB state written by st-api) | Local lock only | Only stops the local task. HYPOTHETICAL orphan on other replica |
| archive fencing | engine_fenced_at set | archive workflow | `archive_fence_bot` BE:6973 -> archive.rs:62 | CAS on generation+phase | NO: non-owner acks without fencing. CONFIRMED logic |
| paper RAM ledger | DB free | resync tick | `paper_resync_tick_once` BE:998 | Reservation-aware resync | Each replica has its own ledger -> over-allocation between ticks. HYPOTHETICAL |
| bot_wallets created/delegated/sweeping/retired | next | delegate / sweep / archive | repo_bot_wallets.rs:591/611/680/733/835 | Yes (CAS, FOR UPDATE) | Row safe; running task never re-reads it. CONFIRMED gap |

## Not verified
- CONTENTION_BACKEND real value in prod (SOPS-encrypted; length suggests `redis`).
- Whether Privy refuses signing for a `sweeping` wallet.
- How botcmd stream commands are routed to replicas (consumer group vs fan-out) - sibling report.
- Docs `docs/architecture/st-botd.md` L1184-1249 not read; code read instead.
