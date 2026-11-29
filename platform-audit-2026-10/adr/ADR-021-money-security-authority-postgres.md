# ADR-021: Money and security state authority is Postgres; Redis guards fail closed; sequenced after pool budgets

**Status:** Proposed (audit 2026-10; accepted when the owner signs)  
**Date:** 2026-10-30  
**Stream:** platform audit 2026-10, document 17 (`../17-target-architecture-roadmap.md`)  
**Supersedes:** nothing; sequences and tightens ADR-002 decisions 2 and 4  
**Relates to:** ADR-022, ADR-034, ADR-035; doc 06 section 6 and 9 option 4; doc 09 invariants I1-I12; doc 12 cascades 1 and 4; PA-15-08  
**Rev-2 position:** Confirms ADR-002 (money idempotency and intents, `botcmd` queue, leader epochs and fencing in Postgres) and strengthens it with measurements; adds the ordering constraint ADR-002 lacked (pool budget first) and drops ADR-002's move of leadership to Kubernetes Lease from the near-term plan (the Lua fence + Postgres epoch is correct as designed).

## Context
- `swap_idempotency::claim` returns `Execute` on any Redis error; `noeviction` makes `SET NX` an error when full (9.12 M `-OOM` replies since last restart); TTL 900 s means a Redis restart inside a retry window drops the claim (PA-06-02, FM-RM-02, P0).
- `auth:revoked:{user}` is a security tombstone in volatile Redis with a 15-minute RDB horizon, refused at write when full; ws-server has no Postgres client (PA-06-04, FM-RM-04).
- `botcmd` is a stream without AOF, group at `$`, best-effort publisher (182 XADD rejections on 10-29); manual open/close repair by reconcile was not shown (PA-06-07).
- Second botd replica double-runs every bot: single replica is enforced by the manifest alone, `REPLICA_COUNT` unset, ledger `in_memory` (PA-09-07, FM-BX-15).
- Redis-full is a single common cause of at least four guard failures; none has a counter for 'failed open' (PA-12-01).
- Sequencing constraint: moving authority to Postgres before the pool is budgeted converts cascade 4 (pool collapse) into a money-guard failure (PA-15-08); pool: 176-254 client connections over 20 server connections (PA-07-06).
- Volumes are trivial for Postgres: `botcmd` 2,270 entries/day (0.026/s); `swap:idem` at trade rate; `auth:revoked` rare.

## Decision
1. The authority for `swap:idem`/`swap:intent` is a Postgres `order_intents` row with a unique claim; `auth:revoked` is `account_state` in Postgres (Redis is a cache with TTL); `botcmd` is a Postgres queue (`FOR UPDATE SKIP LOCKED`) with Redis as a wake-up only; sole-copy cursors (`backfill7d:*`, `heal:*`, `registry:closed_mints`, `cpmm_watch`) move to Postgres control tables; period leaderboards to a Postgres award log; bot ownership is a Postgres lease row in addition to `replicas:1`.
2. Order of work: (a) R-03 gives Redis headroom; (b) **6a**: `swap:idem` fails closed on Redis error behind a flag, with a refusal counter, only after headroom exists; (c) R-05 pool budgets; (d) **6b**: shadow-claim in Postgres while Redis stays authoritative, count disagreements, then flip.
3. ws-server gets a small dedicated Postgres read pool (budgeted in ADR-034) for the revocation lookup at upgrade; Redis is a cache in front. Behaviour on authority error: refuse the upgrade (fail closed). The product acceptability of refused upgrades during a Postgres outage is an owner decision (unresolved question 9).
4. Money rate-limit groups continue to refuse on Redis error; non-money groups fail open. The in-process limiter fallback for manual swaps (ADR-002 item 4) remains an option if refusal is judged too severe.
5. A counter `ev_rejected{stage=publish|consume,reason=fail_closed}` and `swap_idem_claim_failed_open_total` (must be 0) are added so the guard state is visible.
6. Leader locks stay in Redis; the Postgres epoch is the arbiter (ADR-022).

## Alternatives considered
- AOF on the shared Redis: rejected, an 820 MB hash rewritten each second on an 8 Gi PVC and the 2026-06 OOM cause.
- Persistent `redis-coord` with Sentinel: rejected in rev 2 (async replication repeats fencing epochs; failover windows halt money paths).
- A ledger/intents microservice: not justified (doc 07 Part C); the existing repos are adequate once pooled correctly.
- Fail closed immediately without headroom: would block every manual swap whenever Redis is full, which has happened three times in 18 days.

## Consequences
- Positive: closes P0 rows FM-RM-02 and (with R-07) FM-BX-02/-08/-15; Redis restart or fullness stops being a money event.
- Positive: durable, auditable record of every claim, revocation and command.
- Negative: more state on the 20-connection pool; a Postgres outage refuses manual swaps and ws upgrades (bounded by ADR-034).
- Negative: ws-server gains a Postgres dependency and a pool.
- Negative: botcmd as a Postgres queue changes the delivery latency path (Redis wake-up preserves it in the common case).

## Invariants at risk
- I1 (no double execution), I6 (commands at most once, in order), I7 (funds reserved before spend), I12 (persist atomic per fill), D4 (security state fails closed).
- Availability: fail-closed turns a Postgres outage into refused manual swaps (accepted, bounded by ADR-034 budgets).
- I4 (one owner per bot): the lease row becomes the enforcement, not the manifest.

## Rollback
- Each guard has a flag selecting Redis or Postgres authority; shadow claims leave the Postgres rows in place.
- 6a (fail-closed on Redis error) is a flag; reverting restores fail-open only with an explicit owner decision recorded here.

## How to validate safely in production
- P7 shadow claim: write to Postgres while Redis stays authoritative; count disagreements; flip only at zero for an agreed period.
- P8 canary by user flag for `auth:revoked` and `botcmd`.
- Kill Redis on the lab cluster: no swap executes twice, no revoked session opens a WebSocket, no command is lost.

## Evidence
- PA-06-02, PA-06-04, PA-06-07, PA-06-03, PA-12-01, PA-09-07, PA-15-08, PA-07-06, PA-17-03, PA-17-05; FM-RM-02, FM-RM-03, FM-RM-04, FM-BX-15.
- Doc 06 sections 6, 9; doc 09 sections 3, 5.4, 13; doc 12 cascade 1.

## Acceptance criteria
- `swap_idem_claim_failed_open_total` = 0 and the old path removed only after zero shadow disagreements for the agreed period.
- Lab-cluster Redis kill: no duplicated swap, no revoked session opens a WebSocket, no lost command.
- `botcmd` publish never rejected under Redis fullness; 182-per-day class of rejections disappears.
- Second-replica drill: the lease refuses the second instance.
- Pool budget (ADR-034) shows idle > 0 under the added load for 14 days.

## Revisit when
- Postgres pool fails despite budgets: move authority to a dedicated small Postgres (not back to Redis).
- The owner decides manual-swap refusal is unacceptable (then use the in-process limiter with a stricter confirm).
- A product requirement for multi-region writes arrives (rev-2 ADR-007).
