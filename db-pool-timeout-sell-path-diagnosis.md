# DB Pool Timeout on the Sell Path — End-to-End Diagnosis

**Date:** 2026-09-02
**Scope:** The `sell-intent claim failed … pool timed out while waiting for an open connection` signal in `st-botd`, its true blast radius, and the connection-pool architecture behind it.
**Trigger:** Item 2 of the 2026-09-02 Azure `crit-prometheus-critical-firing` triage.
**Status:** **Diagnosis only. No code, config, manifest or production state was changed by this investigation.** Every recommendation in §9 is a proposal awaiting a decision.
**Environments:** prod = `franktrench-production` / namespace `trenchers`; staging = namespace `staging` in the *same* AKS cluster. Postgres = Supabase `bynujapzlohulagszxoe` (PG 17.6, Frankfurt).

---

## 0. Retraction — the claim that opened this investigation was wrong

The triage note that prompted this document said:

> **DB pool timeout on the sell path — the one genuinely ours.** `sell-intent claim failed; skipping this sell attempt — database error: pool timed out while waiting for an open connection`, 5× in 45 min in st-botd. That **silently drops** user sells. Transient (st-botd's pool is 19/20 idle now), but it's a miss on the money path.

Three of its four factual claims do not survive checking.

| Claim | Verdict | What is actually true |
|---|---|---|
| "5× in 45 min in st-botd" (read as production) | **False — wrong environment** | Those lines were **staging**. The originating query was `{app="st-botd"}` with **no namespace selector**, and staging st-botd shares the cluster and the `app` label. Production logged **2** such lines in the entire 7-day Loki retention. Staging logged **1,735** claim failures and **20,023** pool give-ups in 4 days. |
| "5× in 45 min" (as an ongoing rate) | **False — not ongoing** | Both production lines occurred inside a **single 20-second span** on 2026-08-30 (15:07:15 and 15:07:35 UTC). There have been **zero** since. |
| "silently drops user sells" | **False — not silent, not dropped** | The failure path logs a `WARN`, emits `TradingEvent::BotError { kind: "sell_claim_failed", recoverable: true }` to the user over WS, and the engine's 2 s re-decide tick retries. See §4. |
| "a miss on the money path" | **Directionally true, but the mechanism is different** | Sells were **delayed ~3 minutes**, not lost. Prod traded 0 rows in the 15:07 minute and cleared the backlog by 15:10. See §7. |

The real production event is a **56-second Postgres restart during the planned Supabase Small→Large compute resize**, and it is fully explained in §6. The genuinely open problems this uncovered are architectural, not incidental, and are in §8.

---

## 1. Question under investigation

1. Is the sell-path pool timeout an ongoing production problem? → **No.**
2. What caused the occurrences that do exist? → **A planned DB restart, plus a pooler behaviour that extended it.**
3. Did any user sell get lost? → **No. Delayed by up to ~3 minutes.**
4. What weaknesses does this expose that are still live today? → **Four. §8.**

---

## 2. Method and evidence sources

| Source | How it was reached | Caveat |
|---|---|---|
| Loki (LogQL) | Instant + range queries via the Grafana pod's `curl` against `loki.monitoring.svc:3100`, tenant `fake` | **Retention is 168 h (7 d).** Anything before ~08-26 14:00 is unavailable. A `[14d]` range silently returns only 7 d. |
| Prometheus | `db_pool_connections_{open,max}`, `st_db_pool_connections{state=…}` | `max by (namespace)` over a 2 h step reports the max of instantaneous scrapes, not a duration |
| Production Postgres | `pg_postmaster_start_time()`, `pg_stat_activity`, `bot_trades` | `pg_stat_statements_info` does not exist on this instance; per prior audit, pgss was reset 08-31 20:36 so it cannot speak to 08-26/08-30 |
| Source | `solana-terminal` @ `origin/dev` (`0710683c`) | — |
| Kubernetes | `kubectl --context franktrench-production` | — |

**One method trap, recorded because it caused the §0 error:** a Loki selector on `{app="…"}` or `{container="…"}` **without `namespace=`** silently merges production and staging, because staging runs in the same cluster with the same workload labels. Staging's failure volume exceeds production's by ~400×, so any un-namespaced query is dominated by staging and reads as a production incident. **Always pin `namespace="trenchers"`.**

---

## 3. The pool architecture as built

### 3.1 Pool construction — `crates/st-db/src/pool.rs`

```rust
PgPoolOptions::new()
    .max_connections(config.max_connections)   // env, default 20
    .min_connections(config.min_connections)   // env, default 5
    .acquire_timeout(Duration::from_secs(5))   // HARDCODED, not configurable
    .idle_timeout(config.idle_timeout_secs)    // default 600
    .max_lifetime(config.max_lifetime_secs)    // default 1800
```

`acquire_timeout` is deliberately 5 s rather than sqlx's 30 s default, so "a stalled write surfaces quickly and can be retried rather than blocking a bot task for half a minute." That trade-off is sound for a burst; §6 shows what it does against a 56-second outage.

The DSN points at the Supabase **Dedicated Pooler (PgBouncer, transaction mode)**, chosen because it supports `max_prepared_statements > 0` and so tolerates sqlx's protocol-level prepared statements. This choice matters in §6.2.

### 3.2 Who actually holds a pool

Verified by counting `create_pool` / `PgPoolOptions` references per crate, **not** by reading deployment env vars — the env vars are misleading.

| Service | Replicas | Real main pool | Max conns | Notes |
|---|---|---|---|---|
| **st-api** | 3 | `st_db::create_pool` | **54** (3 × 18) | `ST__DATABASE__MAX_CONNECTIONS=18`, `MIN=6` → holds ≥18 idle |
| **st-botd** | 1 | `st_db::create_pool` | **20** | Uses the default 20/5; no env override |
| **st-ai** | 1 | `asyncpg.create_pool`, no size args | **10** | asyncpg defaults `min_size=max_size=10` → holds 10 permanently |
| **st-indexerd** | 1 | **none** — 6 ad-hoc `PgPoolOptions` pools of 1–2 conns | **≤10** | Never calls `create_pool`; its `ST__DATABASE__MAX_CONNECTIONS` default is **inert** |
| **st-ws-server** | 3 | **none — no `sqlx` dependency at all** | **0** | Its `ST__DATABASE__MAX_CONNECTIONS` default is **entirely inert** |

**Application-side ceiling ≈ 94.** Postgres `max_connections = 160`, `superuser_reserved_connections = 3` → **157 usable**. Observed server-side backends at the time of writing: **32** (PgBouncer multiplexes app connections onto fewer backends).

> A naive reading of the deployment env vars suggests 174 connections (counting st-ws-server's 3 × 20 and st-indexerd's 20). Both are fictional. There is **no connection overcommit** against Postgres today.

### 3.3 The retry layer — `crates/st-db/src/retry.rs`

`with_pool_retry` retries **only** `sqlx::Error::PoolTimedOut`, up to 3 attempts, backoff 50 ms then 100 ms plus 0–49 ms jitter. The reasoning is precise and correct: a `PoolTimedOut` means the query *never reached Postgres*, so re-running is safe even for a non-idempotent `INSERT`.

Two consequences that matter enormously:

**(a) A logged give-up means ~15 s of continuous starvation.** For a protected call site, worst case is 5 s + 50 ms + 5 s + 100 ms + 5 s ≈ **15.15 s**. Every `sell-intent claim failed … pool timed out` line therefore represents fifteen seconds during which the pool could not produce a connection — not a momentary blip.

**(b) Every other error class is deliberately not retried.** Documented as: "Every other error … is returned immediately and never retried." This is right for correctness, and it is why the retry layer was **inert during the longer half of the 08-30 event** (§6.2).

### 3.4 Retry coverage is ~1.3% of query sites

| Measure | Count |
|---|---|
| `with_pool_retry` call sites | **9** (7 in `repo_bots.rs`, 2 in `repo_fee_ledger.rs`) |
| `sqlx::query` sites in `st-db` | 587 |
| `sqlx::query` sites in `st-api` | 97 |
| **Coverage** | **9 / ~684 ≈ 1.3%** |

This is confirmed independently by log evidence, not just by grepping. Over 4 days:

- `st-api`: **472** give-ups, **0** `db pool acquire timed out; retrying` WARNs → st-api's failing paths are **entirely unprotected**.
- `st-botd`: 50 give-ups, **6** retry WARNs → consistent with only the handful of protected sites retrying (2 claim give-ups × 2 WARNs each, plus fee-ledger sites).

The sell-intent claim (`PgBotSellClaimsRepo::try_claim`) **is** one of the 9 protected sites.

---

## 4. The sell-intent claim path, end to end

`bot_engine.rs:9362`. The claim exists to guarantee a single writer per sell decision, so two concurrent triggers of one decision dedup to one on-chain dump.

```
engine tick (2 s)
  └─ exit decision reached
       └─ try_claim(bot_id, mint, sell_epoch, trade_id, allow_stale_takeover)
            │  INSERT INTO bot_sell_claims … ON CONFLICT DO UPDATE … WHERE (stale)
            │  RETURNING (xmax <> 0) AS took_over
            │  wrapped in with_pool_retry  ← 3 attempts / ~15 s
            ├─ Ok(Fresh)      → proceed to swap
            ├─ Ok(TakenOver)  → WARN, proceed (stale claim re-taken; full exits only)
            ├─ Ok(Lost)       → another trigger owns it; abort cleanly, no swap
            └─ Err(e)         → ★ the path under investigation
```

The `Err` branch, verbatim in intent:

> The claim store is unreachable. We **CANNOT prove we are the single writer**, so we **MUST NOT dump on-chain** (a failed claim is fail-safe, not fail-open). Recoverable: the next tick retries the sell.

It then does three things:

1. `warn!("sell-intent claim failed; skipping this sell attempt (will retry)")`
2. `emit_error_for_mint(ctx, "sell_claim_failed", …, recoverable: true, …)` → `emit_error_inner` → `ctx.event_tx.send(TradingEvent::BotError { … })` → **delivered to the user over WS**
3. `return` — the 2 s tick re-decides and re-attempts

**This is a correct, conservative design.** Refusing to sell when single-writer cannot be proven is the right call on a money path: the alternative is a duplicate on-chain dump. The failure is announced to the user and self-healing. My "silently drops user sells" characterisation was wrong on both counts.

The residual exposure is **latency, not loss**: a stop-loss or take-profit that wanted to fire *now* fires one or more ticks later, at a price that has moved. That is real economic exposure, and it is the honest statement of the risk.

---

## 5. What the production data actually shows

All prod pool give-ups (`namespace="trenchers"`), across the full 7-day retention, bucketed at 30 min:

| When (UTC) | st-api | st-botd | st-indexerd |
|---|---|---|---|
| 08-26 15:30 → 08-27 21:30 | **894** across ~21 separate bursts | 47 | 0 |
| 08-28 (all day) | **0** | **0** | 0 |
| 08-29 (all day) | **0** | **0** | 0 |
| **08-30 15:30 bucket** | **472** | **50** | 2 |
| 08-31 → 09-02 13:45 | **0** | **0** | 0 |
| **7-day total** | **1,366** | **97** | **2** |

Three distinct regimes:

**Phase 1 — chronic (≤ 08-27).** Recurring exhaustion, peaking at 369 st-api give-ups in one 30-min bucket (08-27 20:00). Prometheus shows prod pool utilisation pinned at **1.0 (100% checked out)** through nearly every 2-hour bucket from 08-26 through 08-28 05:44. This is the tail of the "DB slow" period already documented: an undersized (Small) instance plus the four pathological query patterns filed as **TRE-1849 … TRE-1852**.

**Phase 2 — resolved (08-28 → 08-29).** Zero give-ups. Utilisation drops to 0.44–0.78. The fixes for those query patterns merged to `main` in exactly this window — `#1735` (TRE-1849 notif index), `#1741` (TRE-1851 st-ai token identity index), `#1742` (TRE-1852 bots lock timeout), plus `#1748` (isolate money path) and `#1745` (trader-agg serve cooldown). **Correlation is strong and the timing is exact, but this is not proof of causation** — I have no pre-08-26 baseline (retention) and no historical `pg_stat_statements` (reset 08-31).

**Phase 3 — the 08-30 event.** One 3-minute window. Fully explained in §6.

**Phase 4 — since (08-31 → now).** Zero give-ups in ~3 days. Utilisation still *touches* 1.0 regularly — including 09-01 07:44/09:44/15:44/17:44 and 09-02 13:44 — but connections are returned fast enough that no acquire exceeds 5 s. **The pool still runs at its edge; it simply no longer tips over.** That is the standing risk in §8.4.

---

## 6. The 08-30 event — root cause

### 6.1 Root cause: planned Supabase compute resize restarted Postgres

```sql
select pg_postmaster_start_time();
-- 2026-08-30 15:07:48.198465+00
```

Postgres started at **15:07:48**. The give-up burst ran **15:06:52 → 15:07:50**. The Small→Large compute resize was performed on 2026-08-30. The correlation is exact: the application's failure window is the database's downtime window, ending 2 seconds after the postmaster accepted connections.

**This was a planned maintenance action, and it took the money path down for ~56 seconds.** Nothing about the pool was misconfigured; a 5 s `acquire_timeout` and a 15 s retry budget simply cannot span a 56 s outage.

### 6.2 Aggravating cause: PgBouncer's cached login failure extended the outage past recovery

Splitting the same 10-minute window by error class:

| Error class | st-api | st-botd | st-indexerd | Total | When |
|---|---|---|---|---|---|
| `pool timed out while waiting for an open connection` | 472 | 50 | 2 | **524** | 15:06:52 → 15:07:50 (**Postgres down**) |
| `server login has been failing, cached error: connect failed (server_login_retry)` | 234 | 106 | 4 | **344** | 15:07:47 → 15:08:02+ (**Postgres already up**) |
| `connection closed` / `connection reset` | 0 | 0 | 0 | 0 | — |
| **Total failed operations** | **706** | **156** | **6** | **868** | 15:07 → 15:09 |

`connect failed (server_login_retry)` is PgBouncer's own error: once server logins fail, it **caches the failure and refuses to retry** for `server_login_retry` seconds, rejecting clients instantly in the meantime. So:

- Postgres was ready at **15:07:48**.
- The pooler kept rejecting until at least **15:08:02** — roughly **14 additional seconds** of outage after the database was healthy.
- Per-minute, the **peak was 15:08 (758 failures), *after* recovery** — not 15:07 (60) during the actual downtime.

Two hard consequences:

1. **`st-botd` took more damage in the recovery phase (106) than in the outage phase (50)**, because during downtime each attempt burned a full 5 s acquire timeout, whereas afterwards the pooler rejected instantly and the engine's 2 s tick burned through attempts fast.
2. **The retry layer was inert for this class by design.** `server_login_retry` arrives as a database-returned error, not `sqlx::Error::PoolTimedOut`, so `with_pool_retry` correctly refuses to retry it. Of the 25 production sell-intent claim failures, **23 were this un-retryable class** and only 2 were the retryable one.

Every production sell-intent claim failure in the whole retention window:

```
08-30 15:07:15  pool timed out while waiting for an open connection
08-30 15:07:35  pool timed out while waiting for an open connection
08-30 15:07:47  server_login_retry   ┐
   … 21 more …                       │ 23 lines, 15:07:47 → 15:08:02
08-30 15:08:02  server_login_retry   ┘
```

`Total: 25. Two retryable, twenty-three not. All within 47 seconds. None since.`

---

## 7. Money-path outcome — delayed, not lost

`bot_trades` in production, per minute, around the event:

| Minute (UTC) | Buys confirmed | Sells confirmed |
|---|---|---|
| 15:04 | 1 | 38 |
| 15:05 | 0 | 3 |
| 15:06 | 0 | 11 |
| **15:07** | **0** | **0** ← total trading blackout |
| 15:08 | 0 | 1 |
| 15:09 | 35 | 0 |
| **15:10** | 4 | **34** ← backlog clears |
| 15:11 | 27 | 5 |

Findings:

- **15:07 is a complete blackout** — zero trades of any side. Consistent with the DB being unavailable for the whole minute.
- **Recovery is real and fast.** The 15:10 sell count (34) is ~3× the pre-event baseline (~5–11/min), which is the deferred sells landing.
- **No `failed`-status rows** appear in the window; every row is `confirmed`.
- **No evidence of a lost sell.** The fail-safe design plus the 2 s re-decide worked exactly as documented.

**Caveat, stated plainly:** absence of a lost *row* is not proof no user was harmed. A sell deferred ~3 minutes in a live memecoin market can execute materially worse, and that loss would be invisible in this data — it looks like a normal confirmed sell at a worse price. Quantifying it would need per-position price reconstruction across the window, which I have not done. **I am not claiming zero user impact; I am claiming zero lost sells.**

---

## 8. Standing weaknesses (live today, independent of the 08-30 event)

### 8.1 No DB-restart resilience anywhere in the stack — **highest severity**

A ~56 s planned restart produced **868 failed operations**, including money-path ones. The configured budget is 5 s per acquire and ~15 s across 3 retries, on 1.3% of call sites. Nothing in the stack can ride out a minute-long DB restart.

This **will recur**: Supabase compute resizes, minor-version upgrades, and failovers all restart the postmaster. It is a routine, foreseeable event that currently reads as an incident.

### 8.2 The pooler's `server_login_retry` window is unhandled and un-retryable

It added **344 failures in ~15 s against 524 in the ~56 s outage** — a failure *rate* of 22.9/s versus 9.4/s, i.e. **2.4× faster than while the database was actually down**, because the pooler rejects instantly whereas a real outage costs a full 5 s acquire timeout per attempt. For `st-botd` specifically it did more absolute damage than the outage (**106 vs 50**). It is invisible to `with_pool_retry` by design. Whether Supabase exposes `server_login_retry` for tuning on the Dedicated Pooler is **unknown and needs checking** — if not, the mitigation has to be application-side.

### 8.3 Retry coverage is ~1.3% and unevenly placed

The 9 protected sites are well chosen (money path, fee ledger), and st-api's 472 give-ups with 0 retry WARNs shows the other 675 sites have no protection at all. Affected user-facing routes in the 08-30 window included `/portfolio/holdings` (73), `/trackers/tokens-meta` (36), `/bots/{id}/trades` (17), `/bots/{id}/positions` (10), `/bots/{id}/stats` (10) — plus 112 `failed to persist tracked wallet trades; FIFO cost-basis/PnL` and 93 `position card: trade fetch failed`.

Note that broad retry is **not** automatically the right answer — the current narrow scope is a deliberate correctness decision, since blind retry of a non-idempotent write that *did* reach Postgres would double-write. Any widening must preserve that distinction.

### 8.4 st-api's pool runs at its ceiling as normal operation

Prod pool utilisation still reaches **1.0** several times a day. Today it does not tip over; it also has no headroom. A modest query regression converts routine saturation straight back into Phase-1 give-ups. `max_connections=18` per pod × 3 pods = 54 against 157 usable Postgres connections and only 32 backends in use — **the binding constraint is the app-side pool, not the database.**

### 8.5 Staging is drowning, and it corrupts triage

Staging st-botd: **20,023** pool give-ups and **1,735** sell-intent claim failures in 4 days, on a pool of `max_connections=5`. It is not user-facing, but it has two real costs:

1. **It caused the §0 misdiagnosis.** Un-namespaced Loki queries are numerically dominated by staging, so a staging pathology reads as a production incident.
2. Staging is the only environment with logs but no metrics/alerts, so it is the environment most often read via raw log queries — precisely where this trap is most likely to be hit again.

---

## 9. Recommendations — proposals only, nothing applied

Ranked by value over risk. **None of these has been implemented.**

| # | Proposal | Rationale | Risk |
|---|---|---|---|
| **1** | Decide the intended behaviour for a **planned DB restart** and build to it. Options: raise `acquire_timeout` (currently hardcoded 5 s) for non-interactive callers; add a bounded circuit-breaker/backoff that rides out ~90 s; or accept the outage and make it *loud and expected* rather than 868 scattered errors. | §8.1. This is a design decision, not a tweak, and it should be made deliberately. | Raising `acquire_timeout` re-introduces exactly the half-minute task blocking the 5 s value was chosen to avoid. **Do not change it without addressing that.** |
| **2** | Confirm whether Supabase exposes `server_login_retry` on the Dedicated Pooler; if not, handle the class application-side. | §8.2 — the larger half of the failures. | Low to investigate. |
| **3** | Extend retry to the **`server_login_retry` / transient-connect** class specifically — it is provably pre-execution (the login never succeeded), so it is as safe to retry as `PoolTimedOut`. | Closes the gap that produced 23 of 25 claim failures. | Must be narrowly matched on that error, not on "any database error", to preserve the no-double-write invariant. |
| **4** | Add a Prometheus alert on pool-acquire failures. There is currently **no metric-backed alert** for this; the 08-30 event was only visible in logs and via a generic `StApiErrors` page. | 868 failed ops produced no dedicated signal. | Low. |
| **5** | Raise staging st-botd's pool above 5, or accept and document it. | §8.5. | Low. |
| **6** | Delete the inert `ST__DATABASE__MAX_CONNECTIONS` / `MIN_CONNECTIONS` env vars from **st-ws-server** and **st-indexerd**. | They imply 60 and 20 connections that do not exist, and they misled this investigation's first pass at the budget. | Very low; cosmetic but prevents a repeat mis-read. |
| **7** | Reconsider st-ai's asyncpg pool: no size args means `min_size=max_size=10`, so it **holds 10 connections permanently** whether idle or not. | Minor waste; relevant if the budget ever tightens. | Low. |
| **8** | Pin `namespace=` in every saved Loki query, dashboard and runbook. | §2, §8.5 — the trap that caused §0. | None. |

**Explicitly NOT recommended:**

- **Do not** widen `with_pool_retry` to all error classes. The current narrowness is a correctness property.
- **Do not** raise st-api's `max_connections` as a first move. It is not currently connection-starved against Postgres (32 of 157 backends in use); saturation at 18/pod is a *symptom* of query duration. Fix duration first, or the extra connections just move the queue.
- **Do not** treat the sell-path claim failure as a bug to be "fixed". Refusing to sell when single-writer cannot be proven is correct. The target is the DB availability underneath it.

---

## 10. Open questions

1. **Was Phase 2's resolution actually caused by the TRE-1849…1852 fixes?** Timing is exact but unproven. Loki retention (7 d) and the 08-31 pgss reset destroyed the evidence that would settle it.
2. **Is `server_login_retry` tunable on Supabase's Dedicated Pooler?** Unknown; determines whether #2 or #3 is the fix.
3. **What did the ~3-minute sell deferral cost users in realised price?** Not quantified (§7 caveat). Needs per-position price reconstruction.
4. **Why does prod pool utilisation still reach 1.0 daily?** Not investigated here. Worth knowing which queries hold connections longest, given §8.4.
5. **Was the 08-30 resize announced/planned with a maintenance window?** If planned maintenance can be scheduled, #1 becomes partly procedural rather than purely technical.

---

## 11. Bottom line

The reported sell-path pool timeout is **not an ongoing production problem** — it happened twice, three days ago, inside a 20-second span of a planned database restart, and has not recurred.

The investigation nonetheless found something worth fixing, just not what was reported: **a routine 56-second Supabase restart takes down 868 operations across the money path, and they fail 2.4× faster *after* the database recovers than while it is down**, because PgBouncer caches the login failure and that error class is deliberately outside the retry layer. That will happen again on the next resize, upgrade or failover.

The sell-claim design itself is sound and should not be touched.

---

*Method note: the §0 error was caused by a Loki selector without a `namespace` label, in a cluster where staging shares workload labels with production and fails ~400× more often. Recorded here because the same query shape appears in ad-hoc triage constantly.*
