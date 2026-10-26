# 05 - Scaling blockers (Deliverable D)

Commit e761296ac. Scenario ids refer to 04-edge-case-matrix.md. Three classes as the brief asks.

## D1. CONFIRMED blockers (seen in code; running 2 replicas today hits them)

| # | Blocker | Evidence | Scenarios |
|---|---|---|---|
| B1 | No ownership record of any kind. spawn_bot claims nothing durable; reconcile desired set is "every runnable bot in region". | B:6239-6709, B:3231, R:963-975; no owner/lease/epoch column in 96+ migrations (03b §A) | M1, M10, M13, M14 |
| B2 | Spendable-SOL state is per process. Per-user ledger InMemory in prod (no WALLET_LEDGER_BACKEND in k8s/); per-bot-wallet and paper ledgers are RAM regardless of backend. | bootguard :67-72; B:4873-4884; B:4338 | M2, M3, M11 |
| B3 | Buy-side duplicate protection is per task (RebuyGuard, open_positions, 45 s guard). Only sells have a durable claim. | rebuy_guard.rs:12-14, B:7343, R:7748 | M12 |
| B4 | Boot guards read REPLICA_COUNT (default 1, never set) and the heartbeat cross-check only logs. | wallet_ledger_bootguard.rs:135-158, L:262-280 | M4 |
| B5 | Control plane assumes one consumer: same consumer name on every pod (PID 1), per-process seq fence, XAUTOCLAIM min-idle 0, local-only routing of manual commands. | K:903, K:905, K:90-93, B:7241-7247, docker/Dockerfile:164-167 | M5, M6, M7, M13 |
| B6 | Archive fence/quiesce acks succeed on a replica that does not run the bot. | B:5799, B:6973-7027, archive.rs:62-64 | M9 |
| B7 | Status is one key per region, last-writer-wins. | bot_channels.rs:242, status.rs:143-190, botd_control.rs:1528-1741 | M8 |
| B8 | Background workers (funding watcher, dormancy sweep, clock sweep) run in every process with no leader or shard. | L:428, B:3355, B:3407 | S14, M10, M11 |
| B9 | Shutdown drain has no handover and can abort landed-unrecorded buys; k8s grace 40 s < confirm + persist. | L:621-636, B:7856-7935, E:4870, st-botd.yaml:28 | S6, M14 |
| B10 | Single-replica money defects that N replicas multiply: weak-NotFound buy re-sign; all-rails-failed refund; non-atomic persist; no durable buy intent. | E:7093-7232, C:2575-2633; cannon.rs:124-127; B:24668-24836; B:23604-23612 | S1, S2, S3, S4, S5 |

## D2. ARCHITECTURAL blockers (would survive a naive fix of D1)

| # | Blocker | Why it is structural |
|---|---|---|
| A1 | **The grounding model assumes one engine per user wallet.** `shared_wallet_native` is refused at REPLICA_COUNT>1 by design (B:1078-1080, "R23 NOT built"); per-user "first-task-wins" wallet selection (B:1071-1093). Any scheme that lets two processes run bots of one custodial user needs a cross-process reservation (R23) or must partition by user. |
| A2 | **Region is the only partition key** in every query (R:936-975, dormancy, funding watcher). There is no shard dimension; adding one touches every list query and every worker. |
| A3 | **Durable financial writes do not carry an epoch.** bot_trades, bot_positions, fee_ledger, bot_sell_claims, archive acks, state transitions have no fencing token, so a stale owner that wakes after a network partition can still write. A lease alone is not enough; writes must be conditional on the epoch. |
| A4 | **Control plane is a region-wide queue, not owner-addressed.** Commands have no target instance; st-api does not know owners. Routing must be added either at the producer (read lease) or at the consumer (forward). |
| A5 | **Status and fleet metrics are singletons by key design**; the reader has no notion of instances. |
| A6 | **Persist-then-confirm ordering in the task loop** means the only place a landed trade exists for up to tens of seconds is task RAM. Horizontal scale adds more processes that can die holding RAM-only money state; without durable intent (S5) every added replica adds exposure. |
| A7 | **Points/gamification dedupes per fact, not per intent** (st-api main.rs:2771-2774). Correct only if exactly one engine produces trades for a bot; it cannot detect double-run. |

## D3. NEEDS INVESTIGATION (cannot be settled from code at this commit)

| # | Question | How to settle | Blocks |
|---|---|---|---|
| I1 | Prod `CONTENTION_BACKEND`, `WALLET_LEDGER_BACKEND`, `WALLET_LEDGER_GROUNDING_MODE`, `EXPIRY_RETRY` values | `sops -d k8s/frankfurt/secrets/secrets.enc.yaml` (operator) or `secrets_reveal` on ops MCP | severity of M2, S1 |
| I2 | Frequency of S1 and S2 in production | Loki: `"all landing rails failed"` with `timeout`, `"resigned with fresh blockhash"`, `signature_status_searched` non-2xx warnings, last 30 days | priority order of Phase 1 |
| I3 | Does any post-submit leg return `SolanaRpc`/`ExternalApi`/`RateLimited` (classified did-not-land)? | trace every `Err` after `submit_with_expiry_retry` in executor.rs :9707-9740, :12199-12226, :15959-15986, :20265-20288 | S2 scope |
| I4 | Is tx_cost_resolver one per process? Would N replicas double-settle attempts? | read crates/st-botd/src/tx_cost_resolver.rs wiring in lib.rs | adoption design (S4) |
| I5 | Does Privy refuse `signMessage` for a `sweeping` wallet? | Privy API docs / staging test | S15 |
| I6 | How many bots per user in prod; max tasks of the heaviest user | SQL on bots grouped by user_id, state='active' | whether user_id sharding balances CPU |
| I7 | Current CPU per task and per-task memory at steady state vs during wake storms | Prometheus botd process metrics around 2026-10-24 incident | target replica count |
| I8 | TTLs of `rt:useq`, `bots:facts`, `writers:leader`; what `writers:leader` guards | events.rs:3891, :4060, :4220 | whether an existing leader primitive can be reused for B8 |
| I9 | Stale-takeover sell sizing: from chain balance or from RAM? | B:18743-18815 and the sell sizing it feeds | S8 |
| I10 | External MCP server: where operation ids and idempotency live | not in repo | none for botd |

## Ordering constraint

D1 items B1, B3, B5, B6 cannot be fixed independently; they are one feature (a fenced lease that every durable write and
every command honours). B4, B7, B9 and B10 can and should land first, at one replica, because they also remove
money risk that exists today.
