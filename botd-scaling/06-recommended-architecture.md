# 06 - Recommended architecture (Deliverable E)

Commit e761296ac. Options as named in the brief. Judgement is mine; evidence is in 02-05.

## 1. What scaling must achieve

The driver is CPU per bot task (~5.5 millicores each; 190 paper wakes took botd from 1.5 to 3.3 cores on a 4 vCPU
node on 2026-10-24). The goal is **more processes each running a disjoint subset of bots**, never the same bot in two
places. Redundancy (two engines standing by for one bot) is NOT a goal and would be the most dangerous design here.

Invariants any design must hold (used again in 08):
- **I-OWN** At most one process runs bot B at any instant; a second process can take over only after the first has
  released or its lease has expired AND its last epoch can no longer write.
- **I-WALLET** All tasks that spend from one custodial user wallet run in one process (or share a cross-process
  reservation, which does not exist: B:1078-1080 "R23 NOT built").
- **I-INTENT** No signed bytes leave the process before a durable row says which bot, mint, trade and epoch they belong to.
- **I-UNKNOWN** A tx whose outcome is unknown is never refunded, never re-sent with a new signature, and never released
  from its claim until a finalized-height proof says it did not land.
- **I-ATOMIC** A fill's trade, position and fee rows commit together or not at all.
- **I-ROUTE** A command for bot B is applied only by B's owner; non-owners forward or reject, never ack as done.
- **I-DRAIN** A process stops accepting new trades, waits for in-flight confirmations, persists, releases leases, then exits.

## 2. Options evaluated

| Option | What it is | Fit | Verdict |
|---|---|---|---|
| **A. Distributed ownership: leases + fencing tokens** | `bots.owner_instance`, `owner_epoch`, `lease_until` in Postgres; spawn claims by conditional UPDATE; every durable write carries epoch and is conditional on it. | Directly fixes B1, B3 (with intent rows), B6, B5 routing. Does not by itself fix I-WALLET (two users' bots on one process is fine; one user's bots on two processes is not). | **Required core.** |
| **B. Shared financial coordination in Postgres** | Move the spendable-SOL ledger and buy claims into Postgres rows (FOR UPDATE / unique keys). | Fixes I-INTENT and cross-process buy dedupe (needed anyway for S3-S5). Replacing the whole wallet ledger with Postgres would put a round trip on every reservation and is what R23 deferred. | **Adopt for intent/claims; reject for the hot ledger.** |
| **C. Partition by user / wallet / bot** | Deterministic shard function over live instances; each instance runs only its shard. | Partition by **user_id** keeps I-WALLET for free: the in-RAM per-user ledger stays correct, `shared_wallet_native` guard semantics survive ("owner of the user"). Partition by bot_id would break I-WALLET for multi-bot users. Partition alone has no fence against a slow rebalance or a zombie, so it needs A. | **Adopt, keyed on user_id, as the placement policy under A.** |
| **D. Separate execution coordinator** | One process signs and sends for all; engines only decide. | Re-creates the singleton on the money path, adds a hop and a new failure mode, and does not fix persistence atomicity or unknown-outcome handling. Future option if signing policy must be centralised. | **Reject for now.** |
| **E. Hybrid** | A + B(intent) + C(user_id). | Covers every blocker in 05 with the fewest moving parts. | **Recommended.** |

## 3. Recommended design (Option E)

### 3.1 Ownership (A)
- New columns on `bots`: `owner_instance TEXT NULL`, `owner_epoch BIGINT NOT NULL DEFAULT 0`, `lease_until TIMESTAMPTZ NULL`.
  Partial index `(region, owner_instance) WHERE state='active'`.
- `instance_id` = pod name (Downward API), also the control consumer name and the status key suffix.
- **Claim:** `UPDATE bots SET owner_instance=$me, owner_epoch=owner_epoch+1, lease_until=now()+$ttl WHERE id=$b AND state='active' AND run_state='running' AND (owner_instance IS NULL OR lease_until < now() OR owner_instance=$me) RETURNING owner_epoch`. Spawn proceeds only on RETURNING. The epoch is stored in `BotTaskContext`.
- **Renew:** one UPDATE per instance every ttl/3 for all its bots (`WHERE owner_instance=$me AND owner_epoch=$e`); if a renew returns 0 rows for a bot, the task is stopped immediately (lost lease).
- **Release:** stop_bot and drain set `owner_instance=NULL, lease_until=NULL WHERE owner_instance=$me AND owner_epoch=$e`.
- **Fencing:** `bot_buy_intents`, `bot_sell_claims`, `bot_trades`, `bot_positions`, `fee_ledger` writes and archive acks include `owner_epoch`; writes go through a helper that fails when `bots.owner_epoch != $e` (same transaction, `SELECT ... FOR SHARE`). A zombie after partition cannot write.
- Lease TTL: 30 s; the drain must release before exit, so takeover is normally immediate and at worst 30 s.

### 3.2 Placement (C)
- Shard key = `bots.user_id`. Live instances = `bot_engine_heartbeat.list_alive(45)` (already exists). Placement =
  rendezvous hash(user_id, instance) over live instances.
- Reconcile desired set = runnable bots in region whose placement is me, plus bots I already own (so a rebalance only
  moves a user after my lease is released). Reconcile stops bots whose placement moved away AND whose lease I can release
  cleanly (no in-flight trades). This gives rebalancing without overlap.
- Workers follow the same rule: funding watcher, dormancy sweep and clock sweep operate only on users placed on me.
  No separate leader election needed.
- Grounding guard: replace "REPLICA_COUNT==1" with "every custodial active bot of this user is owned by me" (query at
  spawn, under the lease). `shared_wallet_native` stays valid.

### 3.3 Durable intent and claims (B)
- `bot_buy_intents (bot_id, mint, buy_epoch, trade_id, owner_epoch, state intent|submitted|landed|not_landed|unknown, signature, created_at)` with PK (bot_id, mint, buy_epoch); `buy_epoch` derived like `sell_epoch`. Written and committed BEFORE sign; a conflict means another process (or an earlier crash) is buying: skip. This is the durable RebuyGuard and the restart adoption source.
- `bot_tx_attempts` insert awaited (fail closed) before submission; attempt rows reference the intent.
- Fill persistence in one transaction (trade, position, fee, intent->landed). Unique `(trade_id, kind)` on fee_ledger.
- Adoption job (owner-scoped): intents in `submitted|unknown` older than confirm budget are resolved from chain and the position is upserted or the intent closed.

### 3.4 Control plane
- st-api XADDs to `botcmd:{region}` as today. Consumer = pod name. On receipt the consumer reads the lease: owner is me -> apply; owner is another live instance -> `XADD botcmd:{region}:{owner}` and ACK; no owner -> lifecycle commands apply (claim), manual commands are reported dropped as today. Each instance also reads its own `botcmd:{region}:{me}` stream.
- Seq fence persisted: `bots.last_cmd_seq` updated conditionally in the same statement as the lease check.
- XAUTOCLAIM only from the consumer's own PEL on boot; min-idle 60 s for others.

### 3.5 Status
- `botd:status:{region}:{instance}` SET EX 120 s; st-api reader lists `botd:status:{region}:*` (SCAN or a registry set), merges running ids, and reports a bot offline when its lease owner has no fresh doc.

### 3.6 What stays as is
- Sells: `bot_sell_claims` plus same-signature recovery, extended with `owner_epoch`.
- Events, facts, user-seq: already multi-producer safe.
- Redis wallet ledger backend: not required under user_id placement; keep as optional defense in depth, never as the fence.
- Boot guards: keep, make them enforcing against live heartbeats (M4), and relax the REPLICA_COUNT check only once leases are active.

## 4. Why not just enable the Redis ledger and scale

It would protect only shared-wallet reservations, not per-bot-wallet or paper ledgers (B:4873-4884, B:4338), not the
rebuy guard, not control routing, not archive acks, and it would still let two tasks trade one bot. It also puts
Redis on the money path as the fence, which the brief forbids.

## 5. Residual risks after Option E
- Rendezvous placement moves users when instances come and go; each move is a stop + claim and can cost one missed signal. Acceptable; bounded by lease release.
- A user with hundreds of bots cannot be split across processes (I-WALLET). Needs I6 from 05 to confirm no single user dominates CPU.
- Postgres becomes the lease authority: a Postgres outage stops renewals and therefore stops trading within 30 s. That is the intended fail-closed behavior.
