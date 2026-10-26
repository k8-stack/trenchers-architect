# 08 - Test strategy (brief §11)

Commit e761296ac. Today there is NO test that runs two engines, two consumers or two status writers against shared
Postgres and Redis (03 §I); Redis tests `skip_if_no_redis!` pass silently without Redis (wallet_ledger.rs:3017); 12 DB
tests in st-sniper/tests/lifecycle_db.rs are `#[ignore]`. The first job is a harness that makes these run in CI.

## Harness
- `crates/st-sniper/tests/two_engine/` using testcontainers (Postgres + Redis), building two `BotEngine`s via
  `st_botd::build_bot_engine` with distinct instance ids, fake RPC (`MockSolanaRpc` with scripted per-call outcomes:
  ok / 429 / timeout-after-body / finalized-height) and fake rails.
- CI: Task CI job with Postgres and Redis services; `skip_if_no_redis!` replaced by a hard failure when `CI=1`.

## Invariants (explicit, from 06 §1) and the tests that prove them

| Id | Invariant | Test |
|---|---|---|
| I-OWN | at most one task per bot across engines | T9, T10, T15 |
| I-WALLET | one process per custodial user wallet | T15, T16 |
| I-INTENT | durable row before bytes leave | T3, T11 |
| I-UNKNOWN | unknown outcome never refunded / re-signed / released | T1, T2 |
| I-ATOMIC | fill rows commit together | T4 |
| I-ROUTE | commands applied only by owner | T12, T13 |
| I-DRAIN | drain waits for in-flight, releases leases | T6, T14 |

## Tests by phase

**Phase 1**
- T1 `resign_requires_proven_absence`: original confirmed at height h; requery returns 429 then history NotFound with context.slot < finalized; assert no second `Signed`, outcome ambiguous, zero-basis position persisted.
- T2 `rail_timeout_after_body_is_ambiguous`: rail reads body then hangs; assert error text "may still land", no `release`, sell claim kept.
- T3 `attempt_row_committed_before_submit`: kill the executor right after `Signed`; assert `bot_tx_attempts` row present for the signature.
- T4 `record_buy_is_atomic`: inject failure at each of the three statements; assert either all rows or none; fee unique index rejects duplicate.
- T5 `persist_retry_until_success`: DB down for 3 attempts then up; assert position row appears, no RAM-only flag.
- T6 `drain_waits_for_inflight`: buy in confirm window at SIGTERM; assert task not aborted until confirm returns; trade recorded; drain under grace.

**Phase 2**
- T7 `second_engine_refused_by_heartbeat`: seed fresh heartbeat for instance A; boot B; assert B spawns nothing and exits non-zero.
- T8 `status_per_instance_merge`: two writers; reader reports union and marks a bot offline when its owner doc is stale.

**Phase 3**
- T9 `exactly_one_task_per_bot_across_engines`: two engines, 50 bots, both reconcile loops; assert each bot has one task, lease owner matches.
- T10 `zombie_cannot_write_after_lease_loss`: engine A loses lease (clock jump); A attempts record_buy with old epoch; assert rejected; B owns and writes.
- T11 `buy_intent_conflict_skips`: two engines try the same (bot, mint, epoch); exactly one intent row, one swap.
- T12 `command_forwarded_to_owner`: Stop lands on non-owner consumer; assert forwarded, applied once on owner, ACKed on both streams.
- T13 `archive_fence_rejected_on_non_owner`: ArchiveFence to non-owner; assert `engine_fenced_at` NOT written; forwarded; owner acks with epoch.
- T14 `drain_releases_leases_and_peer_takes_over`: SIGTERM A; assert leases released after in-flight settle; B spawns within one reconcile tick; no overlap window where both have a task.

**Phase 4**
- T15 `placement_keeps_user_on_one_instance`: user with 5 bots; assert all 5 on the same instance; kill that instance; all 5 move together.
- T16 `shared_wallet_last_sol_race_across_engines_impossible`: with placement, the two-bot last-SOL race is single-process (existing test `should_reject_second_bot_when_two_race_for_last_sol` W:2033 still passes); assert no cross-engine reservation ever exists for one user.
- T17 `dormancy_wake_lands_on_placed_owner`: bot dormant; deposit; both sweeps run; assert exactly one spawn, on the placed instance.

**Phase 5 game day (staging then prod runbook)**
- T18: kill -9 one pod mid-buy; SIGTERM during sell recovery; pause Postgres 20 s; pause Redis 20 s; scale 2->3->2. After each: orphan report delta zero, `bot_lease_violations_total` zero, every active bot has one owner, status shows all instances.

## Chaos cases to script (mock RPC)
- 429 on confirm poll for 30 s then confirmed; 429 on history requery.
- Rail accepts then times out; rail returns AlreadyProcessed.
- Block height jumps past lvbh while original is `processed`.
- DB write fails after bot_trades insert; after position upsert.
- SIGTERM at +1 s after submit; k8s grace expiry.
- Lease renew fails once (transient) vs persistently (fail closed).
