# 01 - Architecture understanding (Deliverable A)

Audit of st-botd at origin/main **e761296ac** (2026-10-25, prod). Audit only; no code changed.
Every path:line is at e761296ac. Detailed evidence lives in 02, 02b, 03, 03b, 03c, 03d; this file is the map.
Legend: **C** confirmed in code, **H** hypothetical (reasoned), **U** unknown.

## 1. What st-botd is

One Rust process (crates/st-botd, PID 1 in the container, docker/Dockerfile:164-167) that hosts a `BotEngine`
(crates/st-sniper/src/bot_engine.rs, 69,293 lines). The engine runs one tokio task per Active bot in its REGION
(`REGION` env, default `us-east`, crates/st-botd/src/lib.rs:235). Prod runs exactly one replica with
`strategy: Recreate` (k8s/frankfurt/apps/st-botd.yaml:15-17). Everything below assumes, and depends on, that singleton.

```
                 st-api (HPA 1..4 pods)                      st-botd (1 pod, Recreate)
  user/MCP/AI -> FSM write bots.state ------------------>  Postgres  <---- reconcile every 10 s (list_runnable_in_region)
              -> XADD botcmd:{region} (fire-and-forget) -> Redis stream, group "botd", consumer "{region}-{pid}"
              <- botd:status:{region} (SET EX 120 s, every 2 s) ------- heartbeat task
              <- bots:events / bots:events:{user} pub/sub, bots:facts stream <- events publisher
  indexer ----> grpc:botwallet:* pub/sub ---------------------------> wallet_balance_consumer (every replica)
  Solana RPC <- funding_watcher polls every 10 s; executor sends swaps via Cannon rail race
```

## 2. Process layout (C)

| Component | Where | Cadence / shape | Replica-safe today? |
|---|---|---|---|
| Control consumer | crates/st-botd/src/control.rs:903-1098 | XAUTOCLAIM(min-idle 0) then XREADGROUP BLOCK 5000 COUNT 64; ACK after apply Ok or Err | No: same consumer name on every pod (PID 1), per-process seq fence (:905), commands land on one arbitrary consumer |
| Reconcile loop | bot_engine.rs:3231 (`reconcile_once`), cadence :492 | every 10 s: desired = all Active+running bots in region; live = local tasks; spawn the difference, stop orphans | No: every replica spawns every bot (03 §G) |
| Dormancy sleeper/sweeper | crates/st-sniper/src/dormancy.rs, bot_engine.rs:3040-3166, :3355 | every 30 s; lists all dormant bots in region; wakes by DB CAS | Row CAS yes; which replica spawns is a race (03c §B) |
| Funding watcher | crates/st-sniper/src/funding_watcher.rs:54, wired lib.rs:428 | every 10 s, region-scoped; Draft->Funded via unconditional UPDATE | No leader; N writers, N BotFunded (03c §B) |
| Wallet balance consumer | wallet_balance_consumer.rs:107 | PSUBSCRIBE grpc:botwallet:*; writes observed_balance | Idempotent, duplicated work |
| Heartbeat / status | crates/st-botd/src/status.rs:57, :143-190 | single key botd:status:{region}, every 2 s | No: last-writer-wins |
| Fleet stats | status.rs:62, :251-372 | every 5 s; botd:watching:{bot} TTL 15 s | per-replica partial sums |
| Events publisher | crates/st-botd/src/events.rs:144-196 | two 4096 queues, batched pipeline, 5 s drain | pub/sub fine; facts and user-seq already multi-producer (03 §F) |
| Executor | crates/st-engine/src/executor.rs (38,801) built once in lib.rs:211 with `.with_bot_sell_recovery()` | Cannon rail race, confirm_and_settle, resign loop for buys | per-process; see 02/02b |

## 3. Bot task lifecycle (C)

1. **Spawn** (`spawn_bot` bot_engine.rs:6239-6709): takes the in-process `lifecycle_locks` mutex (:4301), checks the local `tasks` map (:6267), re-reads the row (state Active :6301, region :6312, run_state running :6322-6342), picks the executor (paper at :6362 else live signer), unseals the signer once (:7983-8008), selects the wallet ledger (:4830-4985), rehydrates positions from `bot_positions`, registers the task in the local map (:4687). **Writes nothing to Postgres or Redis to claim the bot.**
2. **Run** (`run_bot_task`, returns on Stop :10442-10446): reacts to `grpc:new_tokens`/watch frames, decides buys and sells, awaits swaps inline inside the task loop, writes `bot_trades` -> `bot_positions` -> `fee_ledger` after confirm (`record_buy` :24737-24808, three statements, no transaction).
3. **Stop** (`stop_bot` :6804-6950): local lock, remove from map, `try_send(Stop)`, drop per-bot ledger, drop per-user ledger if last local task of that user (:6936). Does not sell. Positions stay in `bot_positions`.
4. **Sleep / wake** (dormancy): task exits itself; `put_to_sleep` :5261 does a DB CAS; `wake_bot` :5106 does a DB CAS then local spawn.
5. **Drain on SIGTERM** (main.rs:495 -> `drain_bot_engine` lib.rs:621-640): pause trading gate, stop funding watcher (5 s), `shutdown(30 s)` sends Stop to every task (:7856), events drain 5 s; k8s grace 40 s. No wait for in-flight confirmation beyond the task finishing its current step.

## 4. The five kinds of state and where each lives

| State | Durable truth | Process RAM copy | Who else writes it |
|---|---|---|---|
| Bot FSM `bots.state` | Postgres, unconditional UPDATE (repo_bots.rs:1567); CAS variant :1585 only via MCP header | `tasks` map | st-api routes, archive coordinator, account deletion (commit.rs:339), funding watcher |
| Engine axis `bots.run_state` | Postgres, conditional UPDATEs (:2484, :2606-2631, :1312) | `dormant`, `blocked`, `dormant_wallets` maps (:4386-4416, :5352) | only botd |
| Ownership (which process runs bot B) | **none** (03 §C.1; no owner, lease, epoch, instance id in any migration, 03b §A) | `tasks`, `lifecycle_locks` | n/a |
| Spendable SOL (per user, shared custodial wallet) | Redis ledger exists (`walletfree/walletinflight/walletseq/walletfloor:{user}`, wallet_ledger.rs:1437-1449) but prod backend is InMemory by default (bootguard :67-72; no env in manifests) | `WalletLedger` per user (:4322), per-bot-wallet ledgers ALWAYS in RAM (:4800-4815), paper ledgers in RAM (:4338) | st-api writes `bot_wallets` and allocations; chain is the real truth |
| Open positions / trades / fees | `bot_positions`, `bot_trades` (dedupe only on (bot,mint,side,slot) WHERE slot NOT NULL), `fee_ledger` (no unique key), `bot_tx_attempts` PK signature, `bot_sell_claims` PK (bot,mint,sell_epoch) | `open_positions` per task, `RebuyGuard` per task (rebuy_guard.rs:12-14) | st-api write-off (repo_bots.rs:4586), correct_buy_fill, tx_cost_resolver |

## 5. Money path in one paragraph (C, detail in 02 and 02b)

A buy reserves SOL in the in-RAM wallet ledger, admits the mint through the per-mint coordinator (in-memory unless
`CONTENTION_BACKEND=redis`; prod value U), builds and signs (Privy `signMessage` only, or custodial keypair in RAM),
records the signature in `bot_tx_attempts` fire-and-forget (:23589-23608), races the same bytes across rails
(`cannon::race`), then `confirm_and_settle`. A blockhash expiry on a BUY triggers a searched status read whose
NotFound includes HTTP errors, 429s and processed-only (client.rs:2575-2633), then up to 3 re-signs with a NEW signature
(executor.rs:7096-7223). A sell writes a durable `bot_sell_claims` row BEFORE the swap and never re-signs; it waits up to
120 s for evidence and keeps the claim on ambiguity. "All landing rails failed" (incl. 10 s HTTP timeouts) is classified
did-not-land and refunds the reservation (cannon.rs:124-127, classifier bot_engine.rs:16607) even though a timed-out rail
may have forwarded the tx. After confirm, `record_buy` writes three rows non-atomically; an ambiguous buy now writes a
zero-cost `bot_positions` row (B:16045) so a restart rehydrates it.

## 6. What makes the single replica safe today (C)

- `replicas: 1` + `Recreate` is the ONLY thing preventing two engines in one region. No code-level fence exists.
- The boot guards (wallet_ledger_bootguard.rs:100-111; grounding guard bot_engine.rs:1040-1105) key off `REPLICA_COUNT`,
  which defaults to 1 and is not set in any manifest. Scaling the Deployment to 2 **passes both guards**; the heartbeat
  cross-check (lib.rs:262-280) only logs an error.
- Everything per-bot is serialized by in-process locks and maps; everything per-user is a single RAM ledger.
- Sells are the one money path already hardened for a second replica (`bot_sell_claims`, migration 20260626000002 names
  "a second engine replica" as the threat). Buys are not.

## 7. Scaling drivers (from the 2026-10-24 incident, memory)

botd ran 1.5 -> 3.3 cores on a 4 vCPU node when a dormancy sweep woke ~190 paper bots (~5.5 millicores per task).
The pressure is CPU per task, which argues for sharding bots across processes, not for running the same bots twice.

## 8. Unknowns that affect the design (U)

- Prod values of `WALLET_LEDGER_BACKEND`, `WALLET_LEDGER_GROUNDING_MODE` (SOPS; 20-byte ciphertext fits
  `shared_wallet_native`), `CONTENTION_BACKEND` (5-byte ciphertext fits `redis`), `EXPIRY_RETRY`.
- Real frequency of "all landing rails failed" with a timeout, and of buy re-signs after a weak NotFound (needs Loki).
- Whether Privy refuses to sign for a `sweeping` bot wallet.
- TTLs of `rt:useq`, `bots:facts`, `writers:leader`.
