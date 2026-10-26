# 04 - Edge-case matrix (Deliverable C)

Commit **e761296ac**. Audit only. Each scenario carries the 11 required fields. Short paths:
`B` crates/st-sniper/src/bot_engine.rs, `E` crates/st-engine/src/executor.rs, `C` crates/st-solana/src/client.rs,
`R` crates/st-db/src/repo_bots.rs, `F` crates/st-db/src/repo_fee_ledger.rs, `W` crates/st-sniper/src/wallet_ledger.rs,
`K` crates/st-botd/src/control.rs, `L` crates/st-botd/src/lib.rs, `BL` crates/st-sniper/src/bot_lifecycle.rs.

Severity: **CRITICAL** = real SOL duplicated, lost or spent twice. **HIGH** = funds untracked or stuck, or a safety
invariant silently void. **MEDIUM** = bounded operational or UX damage. **LOW** = noise.
Status tags: **C** confirmed in code, **H** hypothetical (path confirmed, trigger not observed), **U** unknown.
"Blocker" = must be fixed before st-botd runs with more than one replica. "Today" = exists at one replica.

## Index

| # | Scenario | Sev | Today? | Blocker? |
|---|---|---|---|---|
| S1 | Buy re-sign after weak NotFound duplicates a landed buy | CRITICAL | yes | yes (worse at N) |
| S2 | "All landing rails failed" with transport timeout refunds a possibly-sent tx | CRITICAL | yes | yes |
| S3 | record_buy / record_sell non-atomic; crash between writes never repaired | HIGH | yes | yes |
| S4 | Landed buy whose persist fails is RAM-only; tokens untracked after restart | HIGH | yes | yes |
| S5 | No durable buy intent before send; attempt insert is fire-and-forget | HIGH | yes | yes |
| S6 | SIGTERM drain can abort a task after its buy landed, before it is recorded | HIGH | yes | yes |
| S7 | Committed-pending reservations never cleared; free shrinks until restart | MEDIUM | yes | no |
| S8 | Full-exit sell persist failure keeps claim and RAM position; 600 s takeover re-sells | HIGH | yes | no |
| S9 | Realised fee INSERT has no unique key and runs inside pool retry | MEDIUM | yes | no |
| S10 | Custodial withdraw signs the drain before telling the engine | HIGH | yes | no |
| S11 | Per-bot-wallet withdraw has no bot-state or open-position check | HIGH | yes | no |
| S12 | Write-off deletes a position the running task still holds in RAM | MEDIUM | yes | no |
| S13 | Dropped config restart pair leaves stale config running forever | MEDIUM | yes | yes (worse at N) |
| S14 | Funding watcher Draft->Funded is read-then-unconditional-write | MEDIUM | yes | yes (N writers) |
| S15 | Running task never re-reads bot_wallets.state (sweeping) | MEDIUM | yes | no |
| S16 | seq is wall-clock micros per st-api pod; clock skew inverts stop/spawn | MEDIUM | yes | no |
| M1 | Reconcile spawns every runnable bot on every replica within 10 s | CRITICAL | no | **yes** |
| M2 | Double-run shared-wallet bot: two RAM ledgers spend one wallet | CRITICAL | no | **yes** |
| M3 | Double-run own-wallet bot: per-bot ledger always RAM, even with Redis backend | CRITICAL | no | **yes** |
| M4 | Boot guards pass at N replicas because REPLICA_COUNT defaults to 1 | HIGH | no | **yes** |
| M5 | Control consumer: same name on every pod, commands land on a random replica | HIGH | no | **yes** |
| M6 | XAUTOCLAIM min-idle 0 steals peers' pending entries on restart | MEDIUM | no | yes |
| M7 | Per-process seq fence lets stale stop/spawn reorder across replicas | MEDIUM | no | yes |
| M8 | Single status key: running set flaps, dead replica hidden | MEDIUM | no | yes |
| M9 | Archive fence acked by a non-owner; sweep races the owner's buys | CRITICAL | no | **yes** |
| M10 | Dormancy wake winner spawns; other replicas' reconcile spawns too | HIGH | no | yes |
| M11 | Double-run paper bot over-allocates and double-awards points | MEDIUM | no | yes |
| M12 | Rebuy guard, open_positions and manual double-buy guard are per task | HIGH | no | yes |
| M13 | Stop lands on one replica; the other copy trades for up to 10 s | HIGH | no | yes |
| M14 | Rolling update or scale event overlaps two engines with no handover | HIGH | no | yes |
| M15 | BOTS_IN_API=1 on an HPA-scaled st-api boots N engines | HIGH | no | config |
| M16 | Grounding mode shared_wallet_native refuses boot at REPLICA_COUNT>1 | n/a | no | design |

## Single-replica scenarios (exist in prod today)

### S1. Buy re-sign after weak NotFound duplicates a landed buy (CRITICAL, C path / H frequency)
- **Execution path:** `confirm_with_rebroadcast` E:6671 polls with errors ignored (E:6687) -> BlockhashExpired E:6743-6754 -> `confirm_and_settle` buy branch -> `signature_status_searched` C:2550 -> NotFound (includes HTTP error C:2575-2578, non-2xx/429 C:2582-2588, parse error C:2592-2595, processed-only C:2629-2633) -> re-sign same message, NEW signature, up to 3 times E:7093-7232.
- **Current behavior:** if the original landed but the requery failed, a second tx with a fresh blockhash is broadcast. Both land. Only the last signature is tracked by the trade; `bot_tx_attempts` holds both (B:23604-23612).
- **Financial impact:** user buys the position twice; the second fill is recorded as the trade, the first is charged by tx_cost_resolver as "cost" (crates/st-botd/src/tx_cost_resolver.rs:65-77) and its tokens are untracked.
- **Reproduction:** mock RPC: confirm poll returns errors for 30 s, `getBlockHeight` > lvbh, `getSignatureStatuses` with history returns 429, while the first tx is actually confirmed. Assert two signatures land.
- **Existing protection:** shutdown gate E:7038-7048; MAX_RESIGN_ATTEMPTS 3 (E:6906); sells use same-signature recovery (E:6945-7019) and are not affected.
- **Missing protection:** NotFound is conflated with "status unknown"; no finalized-height proof before re-sign (sells have it, E:6866-6879).
- **Required fix:** split `NotFound` into `NotFoundProven` (history read after finalized height > lvbh, context.slot >= finalized) and `StatusUnknown`; re-sign only on proven; otherwise treat as ambiguous (commit, persist zero-basis row). Reuse `resolve_bot_sell` logic for buys.
- **Test:** executor contract test "resign_requires_proven_not_found_429_is_ambiguous"; property: never two `Signed` notifications for one trade_id unless a prior sig is proven absent at finalized height.
- **Scaling blocker:** yes. A second replica multiplies the window (two tasks, two confirm loops).

### S2. All-rails-failed with transport timeout refunds a possibly-sent tx (CRITICAL, C path / H frequency)
- **Execution path:** rails time out (10 s HTTP) -> `SolanaRpc("..http error")` crates/st-solana/src/submission.rs:297-307 -> `cannon::race` aggregates `TransactionFailed("all landing rails failed")` crates/st-engine/src/lander/cannon.rs:124-127 -> expiry_retry returns it untouched (expiry_retry.rs:104-105) -> classifier B:16607-16680 says did-not-land -> buy `release` B:15818-15824 / sell `release_sell_claim` B:19918-19960.
- **Current behavior:** reservation refunded; sell claim deleted; task may buy or sell again immediately. If a rail forwarded the tx before timing out, it lands anyway.
- **Financial impact:** double buy (second attempt after refund) or double sell (claim released, re-sold); first fill untracked.
- **Reproduction:** rail stub accepts the tx then stalls past the client timeout; chain stub lands it. Assert reservation state and claim state.
- **Existing protection:** the code recognises the risk for the SECOND send only (expiry_retry.rs:14-16, test B:42583-42588). `AlreadyProcessed` counts as success.
- **Missing protection:** transport-level timeout on a rail that received bytes is not distinguished from a pre-send rejection.
- **Required fix:** in `cannon::race`, classify per-rail outcomes: connection refused / DNS / TLS before request body = not sent; timeout or reset after request body sent = "may still land". If any rail is in the second class, return an ambiguous error (text contains "may still land") so the classifier commits instead of releasing.
- **Test:** cannon unit test with a rail that reads the body then hangs; assert error is ambiguous; engine test asserts no release and zero-basis persist.
- **Scaling blocker:** yes (same multiplication as S1).

### S3. record_buy / record_sell non-atomic (HIGH, C)
- **Execution path:** `record_buy` B:24668-24836: `try_insert` bot_trades (R:6691) -> `positions.get` -> `upsert_open` (R:3981) -> fee insert (F:94 or F:105). `record_sell` B:24853-24988 same shape. No transaction except `write_off` (R:4586-4680) and pending fees (F:116-189).
- **Current behavior:** crash after step 1: replay sees row, no position -> Err -> RAM-only position (B:24750-24758), never repaired. Crash after step 3: fee row never written.
- **Financial impact:** position invisible to the UI and to rehydration (tokens stranded in the wallet after restart); platform fee never booked.
- **Reproduction:** `#[sqlx::test]` that kills the pool between statements (fault-injecting repo wrapper).
- **Existing protection:** detection only (`swallowed_buy_outcome` B:23087-23115); fee-only recovery worker (B:6122) fixes amounts on existing rows, not missing rows.
- **Missing protection:** atomicity, and a repair path for "trade row without position".
- **Required fix:** one Postgres transaction for trades + positions + fee (extend the pattern at F:116-189); make the fee insert `ON CONFLICT (trade_id, kind) DO NOTHING` with a unique index; a boot/periodic repair that upserts a position for any buy row lacking one.
- **Test:** fault-injection test per statement boundary; invariant query "every buy bot_trades row has a position or a later sell".
- **Scaling blocker:** yes. Two writers make partial states more frequent and the "replay" path runs on a different process.

### S4. Landed buy, persist fails, RAM-only position (HIGH, C)
- **Execution path:** B:15642-15703 `persist_buy_failed`: log, metric, RAM position, floor adopted, no retry, no durable row. Rehydrate reads only `bot_positions` (B:10525-10540, B:23306-23315).
- **Current behavior:** the task sells it correctly while alive; after restart the tokens are orphaned. tx_cost_resolver books the SOL as cost.
- **Financial impact:** tokens stranded; user sees a loss equal to the buy.
- **Reproduction:** DB outage during record_buy, then SIGTERM.
- **Existing protection:** none durable. `bot_tx_attempts` row may exist (if the spawned insert won the race).
- **Missing protection:** retry queue for persist; orphan adoption from `bot_tx_attempts` vs `bot_trades`.
- **Required fix:** persist retry with backoff while the task is alive; on boot, for every `bot_tx_attempts` row with a settled negative delta and no `bot_trades` row, read the fill and upsert a position (adoption job, read-only report first).
- **Test:** two-phase test: persist fails, process restarts, position present.
- **Scaling blocker:** yes (adoption must be owner-scoped or it double-adopts).

### S5. No durable buy intent before send (HIGH, C)
- **Execution path:** trade_id `Uuid::new_v4()` B:14858 in RAM; `Signed` hook `tokio::spawn`s `record_tx_attempt` B:23593-23612 (R:6440-6450) while the executor already submits (E:9679 -> E:9707).
- **Current behavior:** nothing in Postgres says "bot B is buying mint M with trade T" until after confirm. Crash between sign and record = on-chain buy with no row of any kind if the spawned insert lost the race.
- **Financial impact:** same as S4 plus no evidence for forensics.
- **Reproduction:** kill -9 right after `Signed`; check `bot_tx_attempts` empty.
- **Existing protection:** sells have `bot_sell_claims` (R:7748); buys have nothing.
- **Missing protection:** `bot_buy_intents` (or reuse `bot_tx_attempts` awaited) written and committed before the bytes leave.
- **Required fix:** await the attempt insert before submit (fail closed on DB error); add state column intent->submitted->settled; this row is also the cross-replica buy claim (see 06).
- **Test:** crash test proves a row exists for every signature that reached a rail.
- **Scaling blocker:** yes. It is the only place a durable per-buy claim can live.

### S6. SIGTERM drain aborts after landing (HIGH, C mechanism / H timing)
- **Execution path:** main.rs:524-536 -> L:621-636: pause gate, funding watcher 5 s, `shutdown(30 s)` B:7856-7935; first confirm window 30 s has no shutdown check (E:4870, E:6671-6770); then requery + fill read + record_buy inline (B:11666 etc.); k8s grace 40 s (k8s/frankfurt/apps/st-botd.yaml:28).
- **Current behavior:** a buy submitted 1 s before SIGTERM can still be in its confirm window when the 30 s drain expires; the task is aborted with "signatures may still land"; the tx lands; nothing is recorded.
- **Financial impact:** S4 outcome on every deploy that coincides with a buy.
- **Reproduction:** staging: submit buy with a slow confirm stub, send SIGTERM at +1 s, observe abort log then landed tx.
- **Existing protection:** pause gate stops NEW submissions; `mark_stopping` B:7869-7881.
- **Missing protection:** drain does not wait for in-flight confirmations; grace is shorter than confirm + recovery (sells can block 150 s).
- **Required fix:** drain phases: pause gate -> wait until `inflight_count()==0` or hard cap -> stop tasks; raise `terminationGracePeriodSeconds` to cover confirm (30 s) + persist; with S5 in place an aborted buy becomes recoverable.
- **Test:** engine test "shutdown_waits_for_inflight_confirm_then_stops"; manifest check grace >= drain budget.
- **Scaling blocker:** yes (handover between replicas is the same drain).

### S7. Committed-pending reservations never cleared (MEDIUM, C)
- **Path:** W:72-78, resync W:670-678 subtracts outstanding; only `confirm` clears; reaper W:679-697 alert-only.
- **Behavior:** each persist-failure or ambiguous buy lowers `free` by its outflow until restart.
- **Impact:** conservative under-buying; no loss.
- **Repro:** force an ambiguous buy, read `free` after resync.
- **Existing:** restart re-grounds. **Missing:** settlement of committed-pending once the chain delta is observed.
- **Fix:** tx_cost_resolver settlement should `confirm` the ticket. **Test:** ledger test "resolver_settles_committed_pending". **Blocker:** no.

### S8. Full-exit sell persist failure (HIGH, C)
- **Path:** B:19515-19556: claim kept, RAM position kept, DB row kept, no credit; stale takeover after 600 s (R:7694, R:7777-7783).
- **Behavior:** position shows open for 10 min; after takeover another sell is attempted on a balance that is likely zero (U: sizing from chain not verified).
- **Impact:** phantom open position; possible failed sell spam; accounting gap for the exit.
- **Repro:** DB outage during record_sell.
- **Existing:** claim prevents concurrent double sell. **Missing:** persist retry.
- **Fix:** retry persist from the kept claim; size takeover sells from the on-chain balance. **Test:** two-phase persist test. **Blocker:** no.

### S9. Realised fee INSERT not idempotent under pool retry (MEDIUM, C)
- **Path:** F:191-215 inside `with_pool_retry`; no unique index (migrations/20260427000001:242-244).
- **Behavior:** committed-but-reply-lost first attempt plus retry = two fee rows.
- **Impact:** platform fee double-counted.
- **Fix:** unique (trade_id, kind) + ON CONFLICT. **Test:** concurrent insert test. **Blocker:** no.

### S10. Custodial withdraw signs before stop (HIGH, C)
- **Path:** crates/st-api/src/routes/bots.rs:4511 -> `withdraw_to_main` BL:1141 (allowed Funded|Active|Paused) -> sign/send bots.rs:4552 -> `stop_bot` fire-and-forget :4568.
- **Behavior:** an Active bot can be mid-buy while its wallet is drained.
- **Impact:** buy fails for insufficient funds (benign) or lands before the drain and the drain fails; worst case the engine's ledger believes SOL exists that is gone.
- **Fix:** require Paused (or run pause + ack first) before signing; CAS the state. **Test:** route test rejects Active. **Blocker:** no (owner-independent).

### S11. Per-bot-wallet withdraw lacks bot-state check (HIGH, C)
- **Path:** crates/st-api/src/routes/bot_wallet.rs:1829; only Delegated check :1863; "all" = balance minus fee :650. Sweep path does `ensure_bot_not_running` (:237, :2066) but withdraw does not.
- **Behavior:** user drains a running own-wallet bot during a buy.
- **Impact:** same as S10 for delegated wallets.
- **Fix:** `ensure_bot_not_running` + no open positions + no pending archive. **Test:** route test. **Blocker:** no.

### S12. Write-off vs running task (MEDIUM, H)
- **Path:** st-api writeoff.rs:851 -> R:4586 deletes `bot_positions`; no engine command; task keeps `open_positions` in RAM.
- **Behavior:** task may sell a position the DB already wrote off; `record_sell` then re-creates rows.
- **Fix:** write-off sends ClosePosition/forget command or requires Paused. **Blocker:** no.

### S13. Dropped config restart pair unhealed (MEDIUM, C)
- **Path:** restart = Stop+Spawn pair XADD fire-and-forget (botd_control.rs:205-225); reconcile diffs ids only (B:3250-3285); K:545-547 admits "UNHEALED".
- **Behavior:** stale config runs until the next lifecycle event.
- **Impact:** wrong buy size or stop-loss for an unbounded time.
- **Fix:** reconcile compares `active_config_version` (B:6642) with the row's `config_version` and restarts on mismatch. **Test:** reconcile test. **Blocker:** yes at N (pair can land on a non-owner and spawn a second task).

### S14. Funding watcher Draft->Funded unconditional (MEDIUM, C)
- **Path:** funding_watcher.rs:794/867 -> BL:808 -> R:1567 (no CAS); watcher spawned in every process L:428.
- **Behavior:** at 1 replica, a race with a user Start can regress Active->Funded; at N, N writers and N BotFunded events.
- **Fix:** use `update_state_expecting` (R:1585) from the watcher; leader-elect or shard the watcher. **Test:** CAS test. **Blocker:** yes (N writers).

### S15. Task never re-reads bot_wallets.state (MEDIUM, C by absence)
- **Path:** signer resolved once at spawn (B:7983-8008); `sweeping` never read in bot_engine.rs.
- **Behavior:** a running task keeps signing after the wallet flips to sweeping (U: Privy may refuse).
- **Fix:** sweep start sends Stop and waits for ack (archive already does); task checks wallet state before each buy. **Blocker:** no.

### S16. Per-pod wall-clock seq (MEDIUM, H)
- **Path:** `now_seq()` routes/bots.rs:587-588; st-api HPA 1..4 (k8s/frankfurt/apps/st-api.yaml:12); fence K:905.
- **Behavior:** clock skew between pods can make a later Stop carry a smaller seq than an earlier Spawn; fence drops it; reconcile heals spawn/stop in <=10 s, not manual commands.
- **Fix:** seq from `bots.config_version`/a DB sequence, or Redis INCR. **Blocker:** no (but fence must also be durable, see M7).

## Multi-replica scenarios (appear at replicas >= 2)

### M1. Reconcile spawns every bot on every replica (CRITICAL, C by code shape)
- **Path:** `reconcile_once` B:3231: desired = `list_runnable_in_region` (R:963-975), live = local tasks; `spawn_bot` B:6239 checks only local maps and writes no claim. Cadence 10 s (B:492).
- **Behavior:** within one reconcile tick every replica runs every Active bot of the region. No log, metric or guard notices.
- **Impact:** every live bot trades N times; drives M2, M3, M11, M12.
- **Repro:** two engines, one Postgres, one Redis, one Active bot; assert two tasks.
- **Existing:** `replicas: 1` + `Recreate` only. Sells deduped by PG claim.
- **Missing:** any ownership record.
- **Fix:** persisted fenced lease per bot (see 06); reconcile desired set = bots this instance owns or may claim.
- **Test:** two-engine integration test "exactly_one_task_per_bot_across_engines".
- **Blocker:** **yes, the root blocker.**

### M2. Double-run shared-wallet bot double-spends the user wallet (CRITICAL, C)
- **Path:** per-user `WalletLedger` in RAM (B:4322, B:4830-4985); prod backend InMemory (bootguard :67-72, no env in k8s/); rebuy guard RAM.
- **Behavior:** two tasks each believe the full free balance is theirs; both buy (same mint if contention is in_memory, different mints otherwise).
- **Impact:** over-spend of a user's custodial wallet; exit-gas floor can be breached; two positions for one intent.
- **Existing:** Redis ledger code exists (W:1337) and would serialize reservations across processes for shared-wallet bots if enabled; contention backend may be Redis in prod (H).
- **Missing:** ownership; backend enablement; boot guard that sees real replica count.
- **Fix:** ownership first (M1); keep per-user ledger single-process by partitioning on user_id (06); Redis ledger as defense in depth.
- **Test:** two-engine test with one user, two bots, last-SOL race: exactly one reservation succeeds.
- **Blocker:** **yes.**

### M3. Double-run own-wallet bot ignores the ledger backend (CRITICAL, C)
- **Path:** B:4873-4884 always `InMemoryWalletLedger::for_user` for delegated bot wallets ("one engine per bot is enforced by region ownership").
- **Behavior:** even with WALLET_LEDGER_BACKEND=redis, two tasks for one own-wallet bot double-buy.
- **Impact:** user's delegated wallet over-spent; floor breached.
- **Fix:** ownership (M1). Redis backend does NOT help here.
- **Test:** same as M2 for a delegated wallet.
- **Blocker:** **yes.**

### M4. Boot guards blind to real replica count (HIGH, C)
- **Path:** `replica_count_from_env` wallet_ledger_bootguard.rs:135-158 default 1; `assert_wallet_ledger_safe` :100-111; grounding guard B:1040-1105; heartbeat cross-check L:262-280 logs only; no REPLICA_COUNT in any manifest (03b §B).
- **Behavior:** `kubectl scale --replicas=2` passes both guards. Only an `error!` line fires.
- **Impact:** the guards promise a safety they cannot deliver.
- **Fix:** derive replica count from `bot_engine_heartbeat.list_alive` at boot and periodically; refuse to SPAWN (not just log) when alive > allowed and no lease model is active; inject REPLICA_COUNT via Downward API as belt and braces.
- **Test:** boot test with a seeded second heartbeat row refuses.
- **Blocker:** **yes** (first thing to fix, protects against accidental scale).

### M5. Control consumer name collision and random routing (HIGH, C name / H PID)
- **Path:** consumer `format!("{region}-{pid}")` K:903; Dockerfile exec CMD without init (docker/Dockerfile:164-167) so PID 1 everywhere; group `botd` delivers each entry once.
- **Behavior:** Spawn lands on a random replica (double-run), Stop stops only the local copy (M13), ClosePosition/OpenPosition on a non-owner are reported dropped (B:7241-7247) and ACKed.
- **Impact:** lost manual trades; delayed stops; duplicate tasks.
- **Fix:** consumer name = pod name (Downward API); route by owner: consumer checks lease owner and either applies or re-XADDs to `botcmd:{region}:{owner_instance}` (or st-api XADDs straight to the owner stream after reading the lease).
- **Test:** two consumers, one command, asserted applied exactly once on the owner.
- **Blocker:** **yes.**

### M6. XAUTOCLAIM min-idle 0 steals peers' pending (MEDIUM, C)
- **Path:** K:90-93, :995-1006.
- **Behavior:** a restarting replica takes every pending entry of the group, including ones another live replica is applying, and re-applies them.
- **Fix:** min-idle >= 2x apply budget, claim only own consumer's PEL on boot, or per-instance streams. **Blocker:** yes.

### M7. Per-process seq fence (MEDIUM, C)
- **Path:** K:26, :905 "RAM-only is sufficient single-replica".
- **Behavior:** stale Stop applied on replica B after a newer Spawn on replica A.
- **Fix:** persist `last_applied_seq` on the bots row (conditional UPDATE) or in Redis per bot. **Blocker:** yes.

### M8. Single status key (MEDIUM, C)
- **Path:** `botd:status:{region}` bot_channels.rs:242, writer status.rs:143-190 every 2 s; reader botd_control.rs:1528-1741.
- **Behavior:** last-writer-wins; UI flips running/not running every 2 s; a dead replica is masked by a live one; fleet gauges are partial.
- **Fix:** `botd:status:{region}:{instance}` with TTL plus a reader that merges by instance and treats a missing owner as offline. **Blocker:** yes (operability).

### M9. Archive fence acked by a non-owner (CRITICAL, C logic)
- **Path:** `archive_fence_bot` B:6973-7027; `wait_exited_ended` B:5799 returns true for an unknown bot; ack writes `engine_fenced_at` (crates/st-sniper/src/archive.rs:62-64); coordinator then sells, quiesces, waits 300 blocks and sweeps (crates/st-api/src/bot_archive.rs:500-662, :756).
- **Behavior:** the fence is believed while the owning replica keeps buying; the sweep can run against a wallet that still trades.
- **Impact:** sweep sends SOL out while a buy is in flight: failed sweep, stranded tokens, or a buy from a wallet the user believes archived.
- **Fix:** ack must carry the lease epoch and be rejected unless the acker owns the bot; non-owner forwards. **Test:** two-engine archive test. **Blocker:** **yes.**

### M10. Dormancy wake race (HIGH, C mechanism)
- **Path:** sweep lists all dormant bots in region (B:3355), wake CAS (R:2606-2631) single-winner, winner spawns locally; other replicas' reconcile sees running and spawns too (M1).
- **Fix:** wake = CAS + lease claim in one statement; sweep only own shard. **Blocker:** yes (via M1).

### M11. Double-run paper bot (MEDIUM, C mechanism)
- **Path:** paper ledgers RAM (B:4338), resync 60 s; dedupe only on (bot,mint,side,slot) so same-trigger buys collapse but different-mint buys both land; points awarded per BotTradeOpened with no per-trade dedup (st-api main.rs:2771-2774).
- **Impact:** paper over-allocation, double points. Not real SOL.
- **Fix:** ownership (M1). **Blocker:** yes (points are a user-facing currency).

### M12. Per-task RAM guards (HIGH, C)
- **Path:** `RebuyGuard` rebuy_guard.rs:12-14; `open_positions` per task; 45 s manual double-buy guard B:7343; docs §4 lists durable buy claim as not built (docs/architecture/st-botd.md:380-398).
- **Fix:** durable buy intent keyed (bot_id, mint, epoch) as the cross-process guard (S5). **Blocker:** yes.

### M13. Stop applied on one replica only (HIGH, C)
- **Path:** `stop_bot` B:6804 is local; other copy stops when its reconcile sees state != Active (<=10 s).
- **Impact:** up to 10 s of trading after the user pressed Pause; manual Close after Pause can be dropped. **Fix:** owner routing (M5) + lease release. **Blocker:** yes.

### M14. Rolling update / scale overlap with no handover (HIGH, C)
- **Path:** today `Recreate` prevents overlap; any RollingUpdate, HPA or second replica overlaps engines; drain (S6) does not hand over.
- **Fix:** lease with explicit release at drain end and `lease_until` expiry; new owner waits for release or expiry before spawning; `maxSurge: 1, maxUnavailable: 0` only after the lease exists. **Blocker:** yes.

### M15. BOTS_IN_API=1 (HIGH, C config)
- **Path:** st-api main.rs:114-115, 1357-1382; pinned "false" only by manifest env (frankfurt st-api.yaml:371-372); no guard refuses it while st-botd runs.
- **Fix:** boot refusal when BOTS_IN_API=1 and a botd heartbeat exists in the region; remove the flag once ownership lands. **Blocker:** config hygiene.

### M16. shared_wallet_native refuses REPLICA_COUNT>1 (design, C)
- **Path:** B:1078-1080 "multi-replica needs the deferred per-user fenced lease + cross-process reservation (R23, NOT built)".
- **Note:** this is correct behavior. It means the grounding model itself assumes one engine per user wallet. The recommended partition key (user_id) preserves that invariant without R23; the guard text must change from "REPLICA_COUNT==1" to "this instance owns every custodial bot of the user".

## Unknowns that change severities (U)
- Prod `CONTENTION_BACKEND` (5-byte ciphertext; if `redis`, same-mint double buys across processes are blocked, different-mint are not).
- Prod `WALLET_LEDGER_BACKEND` (absent from k8s => InMemory) and `WALLET_LEDGER_GROUNDING_MODE`.
- Frequency of S1/S2 in Loki ("all landing rails failed", "resigned with fresh blockhash", searched-status 429).
- Whether tx_cost_resolver runs once per process (would double-settle attempts at N). Not read.
- Whether Privy refuses to sign for a `sweeping` wallet (S15).
