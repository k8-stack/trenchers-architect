# 07 - Implementation roadmap (Deliverable F)

Commit e761296ac. Audit only: nothing here is implemented. Phases are ordered so that every phase is independently
shippable at ONE replica and reduces money risk on its own. Replicas stay at 1 until Phase 5 completion criteria pass.
Rule from the brief kept throughout: no boot guard is removed or weakened before the fence it stands in for exists.

## Phase 0 - Evidence and observability (1 replica, no behavior change)
- **Objective:** turn the UNKNOWNs of 05 §D3 into facts; add the metrics later phases gate on.
- **Files:** crates/st-engine/src/executor.rs (metrics only), crates/st-solana/src/client.rs:2550-2633 (metric per NotFound cause), crates/st-botd/src/tx_cost_resolver.rs, scripts/ (read-only SQL report).
- **Changes:** counter `bot_sig_status_searched_total{cause=http|429|parse|processed|absent}`; counter for "all landing rails failed" split by rail error class; read-only report "bot_tx_attempts with settled negative delta and no bot_trades row" and "bot_trades buy rows without position"; operator decrypts the four SOPS values (I1).
- **Invariants:** none new. **Tests:** metric emission unit tests.
- **Rollout:** normal deploy. **Rollback:** revert. **Deps:** none.
- **Done when:** 30-day Loki/Prometheus numbers for S1, S2 frequency are in 05 §D3 and the orphan report is run once.

## Phase 1 - Single-replica financial hardening (fixes S1-S6, S9)
- **Objective:** close the money defects that exist today and that N replicas would multiply.
- **Files:** executor.rs :6671-6770, :6824-6900, :7024-7235, :4404-4425; crates/st-solana/src/client.rs:2550-2633; lander/cannon.rs:100-140; lander/expiry_retry.rs; bot_engine.rs :16607-16680 (classifier), :24668-24988 (persist), :23542-23613 (attempt hook), :7856-7935 (shutdown); crates/st-db/src/repo_fee_ledger.rs; crates/st-botd/src/lib.rs:621-636; k8s/*/apps/st-botd.yaml:28; new migration (fee_ledger unique, bot_tx_attempts state).
- **Changes:**
  1. `signature_status_searched` returns `Absent{proven_at_height}` vs `Unknown{cause}`; buy re-sign only on proven absence (port `resolve_bot_sell` logic to buys).
  2. Cannon: per-rail outcome class; any "body sent then timeout/reset" makes the aggregate ambiguous.
  3. `record_tx_attempt` awaited before submit; fail closed.
  4. `record_buy`/`record_sell` in one transaction; fee_ledger unique `(trade_id, kind)` + ON CONFLICT; persist retry loop while task alive.
  5. Drain: pause gate -> wait `inflight_count()==0` (cap 90 s) -> stop tasks; grace 40 -> 120 s.
  6. tx_cost_resolver settlement confirms committed-pending tickets (S7).
- **Invariants:** I-UNKNOWN, I-ATOMIC, I-DRAIN, I-INTENT (partial: attempt row awaited).
- **Tests:** 08 §T1-T6. **Rollout:** staging 48 h with fault-injection rails, then prod. **Rollback:** revert PR; migrations are additive. **Deps:** Phase 0 numbers decide order within the phase.
- **Done when:** fault-injection suite green; zero "all landing rails failed" refunds with timeout class in 7 days of prod; orphan report delta is zero.

## Phase 2 - Replica awareness without scaling (fixes M4, M8, M6, M15)
- **Objective:** make the system notice and refuse a second engine, and make status per instance, while still at 1 replica.
- **Files:** wallet_ledger_bootguard.rs:100-158; crates/st-botd/src/lib.rs:247-280; status.rs:143-190; crates/st-common/src/bot_channels.rs:242; crates/st-api/src/botd_control.rs:1245-1741; control.rs:903, :90-93; k8s manifests (Downward API env POD_NAME).
- **Changes:** instance_id = POD_NAME; heartbeat cross-check becomes enforcing (refuse to spawn while another fresh heartbeat exists in region and no lease model active); status key per instance plus reader merge; consumer name = instance_id; XAUTOCLAIM own PEL only; st-api refuses BOTS_IN_API=1 when a botd heartbeat exists.
- **Invariants:** "a second engine cannot spawn" (pre-lease safety net). **Tests:** 08 §T7-T8.
- **Rollout:** deploy with 1 replica; verify a manual `kubectl scale --replicas=2` on STAGING makes the second pod refuse to spawn and crash-loop (then scale back). **Rollback:** revert. **Deps:** none.
- **Done when:** staging scale-to-2 experiment shows zero double tasks and st-api status shows both instances.

## Phase 3 - Fenced lease and durable buy intent (fixes M1, M3, M5, M7, M9, M12, M13, S13, S14)
- **Objective:** ownership in Postgres with epoch fencing on every durable write and owner-routed commands. Still 1 replica in prod.
- **Files:** new migrations (bots owner columns, bot_buy_intents, last_cmd_seq); crates/st-db/src/repo_bots.rs (claim/renew/release/fenced writes); bot_engine.rs spawn_bot :6239-6709, stop_bot :6804-6950, reconcile :3231-3285, wake_bot :5106, put_to_sleep :5261, archive acks :6973-7060, try_buy :14626-14858, record_* :24668-24988; control.rs apply path :1029-1098; crates/st-api/src/botd_control.rs publisher; funding_watcher.rs :794/867 (CAS + placement).
- **Changes:** per 06 §3.1, §3.3, §3.4. Reconcile also restarts on `config_version` mismatch (S13). Funding watcher uses `update_state_expecting` (S14).
- **Invariants:** I-OWN, I-ROUTE, I-INTENT, fenced writes. **Tests:** 08 §T9-T14 (two-engine harness).
- **Rollout:** ship in shadow mode first (lease written and checked, violations logged not enforced) for 7 days at 1 replica; then enforce. **Rollback:** feature flag `BOT_LEASE_MODE=off|shadow|enforce`; columns stay. **Deps:** Phase 1 (intent rows), Phase 2 (instance_id).
- **Done when:** 7 days enforce at 1 replica with zero lease violations and zero fenced-write rejections in prod; two-engine suite green in CI.

## Phase 4 - Placement by user_id and worker sharding (fixes M2, M10, M11, A1, A2, B8)
- **Objective:** make two instances run disjoint user sets; keep I-WALLET without R23.
- **Files:** bot_engine.rs reconcile desired-set query (R:963-975 gains placement filter), dormancy sweep :3355, clock sweep :3407, funding_watcher.rs:476-481, grounding guard :1040-1105 (owner-of-user semantics), repo_engine_heartbeat.rs (instance list).
- **Changes:** rendezvous hash over live heartbeats; workers filter by placement; grounding guard rewritten; REPLICA_COUNT guard retired ONLY here, replaced by lease + placement checks (never before).
- **Invariants:** I-WALLET, I-OWN under rebalance. **Tests:** 08 §T15-T17.
- **Rollout:** staging at 2 replicas for 7 days with chaos (kill -9, SIGTERM, Postgres pause, Redis pause); prod stays 1. **Rollback:** flag back to single-instance placement. **Deps:** Phase 3 enforce.
- **Done when:** staging soak shows zero double tasks, zero fenced rejections, every bot's lease owner equals its placement after convergence, dormancy wakes land on the placed owner.

## Phase 5 - Production scale-out
- **Objective:** prod `replicas: 2` (then 3) with rolling updates and handover.
- **Files:** k8s/frankfurt/apps/st-botd.yaml:15-28 (replicas, RollingUpdate maxSurge 1 maxUnavailable 0, grace 120), pdb.yaml (minAvailable 1), hpa.yaml stays absent (manual replica count only).
- **Changes:** manifest only. **Invariants:** all. **Tests:** game-day runbook in 08 §T18.
- **Rollout:** 2 replicas during low-volume hours with an operator watching lease metrics; 24 h; then 3. **Rollback:** `replicas: 1` + `Recreate`; leases converge to the survivor within 30 s. **Deps:** Phase 4 soak.
- **Done when:** 7 days at 2 replicas: zero double-run alerts, zero orphan-report deltas, p99 CPU per pod under 2 cores, manual close/open success rate unchanged.

## Explicitly out of scope / not recommended
- Redis locks as ownership. Redis stays for streams, status, pub/sub and per-mint admission.
- HPA for st-botd (rebalance churn moves users; manual replica count only).
- Option D execution coordinator.
- Any change to signing (Privy signMessage only) or to the sell recovery path, which is already correct.
