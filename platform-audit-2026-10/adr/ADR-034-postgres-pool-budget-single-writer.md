# ADR-034: Postgres: per-service pool budgets, single writer per table, bounded statements, append-only logs out

**Status:** Proposed (audit 2026-10; accepted when the owner signs)  
**Date:** 2026-10-30  
**Stream:** platform audit 2026-10, document 17 (`../17-target-architecture-roadmap.md`)  
**Supersedes:** nothing; new (precedes ADR-021)  
**Relates to:** ADR-021, ADR-029; doc 07 Part B and C; doc 10 PA-10-01..04; PA-15-08  
**Rev-2 position:** New. Rev 2 treated Postgres as adequate and listed it as the capacity model's T18; the audit shows the pool is tail-bound and already failing.

## Context
- App pool maxima total 176 client connections (254 at HPA maximum) over 20 PgBouncer server connections: st-api 2x18, ws-server 2x20, mcpd 2x20, botd 20, indexerd 20, labd 20 (st-ai unknown); acquire timeout 5 s; no per-service budget (PA-07-06, PA-01-11).
- The mean demand is 0.6 busy connections for st-api (8.5 req/s x 73 ms); the pool fails on tails: one position-card statement returns up to 99,786 rows, runs 19 s median and 120 s at timeout, held 5.4 of 36 pooled connections for 42 min, with `TRACKED_TRADE_DB_WRITES=0` (PA-10-01, PA-16-12).
- Auth makes two uncached reads per request before any handler, so money routes fail at the auth step when the pool is empty (PA-10-02).
- No handler timeout; `statement_timeout` 120 s, `idle_in_transaction_session_timeout` 0, `lock_timeout` 0 for the st-api role (PA-10-03, PA-07-22).
- botd persistence shares the pool: 577 bot tasks (567 paper); idle fell to 0 at 15:32Z and 17:51Z; eight or more paper bots persisted the same signal and all hit `PoolTimedOut` (PA-09-02).
- The tuner scheduler runs a full-history window query per active bot every 60 s (385 slow runs in 42 min) (PA-10-04).
- Postgres restarted 2026-10-29 14:54:14Z (cause unknown); 653 GiB read in 3 h against a 27 GB database; `tracked_wallet_trades` (51.9% hit) and `bot_trades` (65 sequential scans) dominate (PA-07-05).
- All of st-api, botd, mcpd, labd reach the bot tables through the same pooler (doc 07 Part C).

## Decision
1. **Per-service budgets** (a written table of max client connections per service and a reserved share for money paths: auth, swap prepare, orders, bot persistence); services enforce them in config (P3).
2. **One writing service per table:** botd owns bot ledger writes; st-api owns notifications and user-facing state; wallet-tracker owns tracked-wallet history; other services read.
3. **Bound the statements:** paginate or aggregate the position-card recompute; add a short handler timeout and a `statement_timeout` per role (5 s default for request paths); set `idle_in_transaction_session_timeout`; move the tuner scan to a bounded window with an index.
4. **Auth cache:** TTL cache for the `users` and `login_whitelist` reads; revocation stays authoritative via `account_state` (ADR-021) and is checked on every request or invalidated on write.
5. **Append-only logs out:** `tracked_wallet_trades` history to the second ClickHouse server (keep a recent window), `bot_trades_accounting_audit` and `portfolio_snapshots` to ClickHouse/Parquet; `bot_gate_stats` aggregated in memory in botd with periodic flush (172 updates/s today).
6. **Table hygiene:** lower fillfactor and aggressive autovacuum for `wallet_balances`, `wallet_token_accounts`, `tracked_wallets` (9.5-22 KB/row); trim `bot_notifications` retention and its 10 indexes; fix seq scans on small hot tables.
7. **Observability:** per-pod `idle == 0` alert; application-role view of `pg_stat_activity` (the observation role is blind, PA-07-23); pool gauges per service.
8. ws-server's revocation read pool (ADR-021) is counted in the budget; HPA for st-api considers pool use, not only CPU (PA-10-10).
9. Whether to ask Supabase for a larger pooler or a dedicated pooler tier is an owner decision informed by these budgets, not a substitute for them.

## Alternatives considered
- Raise the pooler size: moves the cliff; the tails remain (120 s statements).
- A new database for the trading ledger or a ledger microservice: not justified (doc 07 Part C).
- Let each service keep its own default (20): the arithmetic does not close.
- Move bot writes to ClickHouse: loses ACID and unique constraints needed for I1/I2/I12.

## Consequences
- Positive: removes the trigger of cascade 4 (pool collapse to auth to money routes) and makes ADR-021's authority move safe.
- Positive: single-writer ownership gives each table one place to reason about transactions.
- Negative: services must be re-plumbed to read through the owner or a read path; some latency.
- Negative: budgets may be wrong until measured with the application-role view.
- Negative: the budget must also accommodate EVM bots later (ADR-029).

## Invariants at risk
- I12 (persist atomic): transactions must not span pool exhaustion; D4 (auth cache must not extend revoked sessions).

## Rollback
- Pool sizes and the auth cache are environment settings per service (P3).

## How to validate safely in production
- Supabase logs and Prometheus pool gauges per service; roll one service at a time.
- Application-role read access to `pg_stat_activity` to see sessions (the observation role is blind).

## Evidence
- PA-07-05, PA-07-06, PA-07-17..23, PA-10-01..04, PA-10-10, PA-09-02, PA-01-11, PA-16-12, FM-PS-09, FM-PS-10, FM-PS-14, FM-BX-13, PA-15-08.

## Acceptance criteria
- Pool idle never 0 for 14 days in any service; p99 acquire < 100 ms; no statement above 5 s on the request role.
- `StApiErrors` pool-timeout count 0 and `PersistTradeFailed` pool-timeout class 0.
- Position-card recompute returns at most the page size; tuner query uses an index and a bounded window.
- An auth-cache test: a revoked session is rejected on the next request.
- Written budget table exists and a CI/lint check compares env values with it.

## Revisit when
- A pool failure recurs despite budgets (then a dedicated small Postgres for authority, not Redis).
- HPA max replicas change (PA-10-10) or a new service connects.
- EVM bots go live (re-size).
