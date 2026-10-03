# P2 · Query attribution: `log_comment` shape ids on every statement

**Opened:** 2026-10-01 · **Done:** 2026-10-03 · **Verdict:** DONE (merged #2967, live on prod since main 200010ba4 at 13:22 UTC 2026-10-02; measured 2026-10-03 14:00 UTC). Original note: the comment appears on production with the first st-indexerd / st-api deploy after merge, the rollup column with the next hand `kubectl apply` of the rollup manifest)
**Evidence folder:** `evidence/2026-10-01-verification/` (current state: `verify-review-prod.md`, `verify-review-code.md`); post-deploy numbers go in `evidence/<deploy date>-P2/`

## 1. What it is
A **control**, not a table or a query family: every ClickHouse statement names the family it belongs to, so the query catalogue (Stage Q), the hourly rollup and every per-shape alert key on a stable id instead of `normalized_query_hash`, which changes whenever the SQL text does.

- Format: `log_comment = 'shape=<id> lane=<lane>'`; `<id>` `^[a-z0-9_]+$`; `<lane>` one of `interactive | background | writer | ops | ai`. Writers append fixed labels after the lane, never a per-statement value: `shape=trades_insert lane=writer writer=<live|old_partition> table=trades [fold=mint_daily] producer=<row lane>`. The AI market query: `shape=ai_market_sql lane=ai conversation=<uuid>`.
- Who writes it (code): vocabulary + formatters in `crates/st-common/src/ch_shapes.rs` (single source of truth, imported by both services); st-indexer glue `crates/st-indexer/src/ch_shape.rs` (`Shaped` trait over `Query` / `Client` / `Insert` / `Inserter`, `client.query(sql).shape(shape::X, Lane::Y)`); `trade_backfill::guarded_query` now takes the shape id; st-api `clickhouse_trades.rs` `ChConfig::query_raw(shape, lane, sql)` and siblings send it as a URL parameter.
- Who reads it: `ops.ch_query_shapes_hourly.shape` (rollup CronJob, `k8s/frankfurt/data/clickhouse-workload-rollup.yaml`), the Stage Q catalogue, the per-shape alerts the P3 card deferred (`ClickHouseInteractiveP95`, `ch_query_duration_quantile{lane,shape}`).
- Decision: **build**. It is the prerequisite of Stage Q and of every per-shape SLO in `final-production-clickhouse.md` §L / §O.

**HARD RULE carried by the change.** The comment is a URL option (`with_option("log_comment", ...)`; raw HTTP `log_comment=` parameter), never in-SQL `SETTINGS log_comment = ...`: clickhouse-rs 0.13 POSTs a statement > 8 KiB with `readonly=1` and an in-statement `SETTINGS` then fails with Code 164 (production 2026-09-29 18:00 → 09-30 14:06 UTC, F-159). No touched path puts it in SQL; a wiremock test pins the URL parameter on both clients.

## 2. Current state (production, dated)
- **100 % of reads anonymous**: `log_comment = ''` on every SELECT (`final-production-clickhouse.md` §B.1 "no read carries a log_comment", §F row "100 % anonymous reads"; re-verified for the 2026-10-01 verification pass, `evidence/2026-10-01-verification/verify-review-code.md` §log_comment and `verify-review-prod.md`).
- Only writer INSERTs carry a comment: `st-indexer writer=<w> table=trades [fold=..] lane=<producer> rows=N` (since 2026-09-20, #2488). `rows=N` makes every INSERT its own `log_comment` group; `lane=` there means the producer, not the query lane.
- The AI market query carries `st-ai query conversation=<uuid>` (no shape, no lane token).
- The rollup groups only by `normalized_query_hash` (`shape_hash`); `lane` is inferred from `user` and `Settings['priority']`, with st-api's whole request path `unlaned`.
- st-ws-server, st-botd and st-ai open no ClickHouse connection (they go through st-indexerd / st-api); st-labd (lab ClickHouse) and st-replay (offline tool) are out of scope.

## 3. Best possible
Every statement attributable to one named family with zero anonymous reads, by construction rather than by review: (a) every `Client::default()` in st-indexer carries a client-level comment (its module family, e.g. `shape=redrive lane=background`, or the safety net `shape=unattributed lane=<lane>` on the shared `trade_backfill::read_client` and the writer client); (b) the call sites that know their family override it per query (a query-level option replaces the client one in clickhouse-rs 0.13.3, `query.rs:199`); (c) st-api's single `exec_as` choke point makes `(shape, lane)` a required argument, so a new raw-HTTP call cannot compile without one. Alternatives rejected: in-SQL `SETTINGS` (Code 164, above); a `query_id` prefix (not grouped by `query_log`, collides with the writer's dedup `query_id`s); keying the rollup on the hash only (the problem this unit exists to fix).

## 4. The change
- PR https://github.com/TrenchersAI/solana-terminal/pull/2967 to `dev` (branch `feat/ch-query-shape-ids`), task CI green: https://github.com/TrenchersAI/solana-terminal/actions/runs/36843465415. 118 shape ids; st-indexer ~250 `.shape(` sites (per-query or client-level), 30 st-api raw-HTTP call sites (wallet ledger 7, AI routes 16, consistency parity 3, KOL leaderboard 3, identity 1), writer INSERT comment reshaped (`rows=N` dropped, producer moved to `producer=`).
- Rollup: `ops.ch_query_shapes_hourly` gains `shape LowCardinality(String) DEFAULT ''` (in the CREATE and as an idempotent `ALTER ... ADD COLUMN IF NOT EXISTS`), filled with `if(extract(log_comment,'shape=(\\w+)') = '', toString(normalized_query_hash), extract(...))`; the INSERT now names its columns; `shape_hash` and the ORDER BY are unchanged. Old hours read `''`.
- Docs: `docs/architecture/clickhouse-observability.md` §8 (format, URL-option rule, vocabulary table, verification SQL); writer / AI formats updated in `st-indexerd.md`, `st-api.md`, `st-ai.md`.
- Tests: every id `^[a-z0-9_]+$` and unique; lane alphabet; read and writer comment formats parse back; the shaped `Query` sends `log_comment` as a URL parameter (wiremock, st-indexer) and `ChConfig` does too (wiremock, st-api); the trade-INSERT comment format.
- Hand step for Anand after merge (rollup is a hand-applied `data/` manifest): `kubectl apply -f k8s/frankfurt/data/clickhouse-workload-rollup.yaml`.
- Rollback: revert the PR; the comment is metadata only (no query result, plan or permission depends on it). The added rollup column is harmless if left.
- Consequence for existing evidence queries: `verify-review-prod.md` §d measured rows fan-out from `extract(log_comment,'rows=([0-9]+)')` and filtered `log_comment LIKE '%lane=live%'`; after the deploy the filter is `producer=live` and the per-INSERT trade-row count needs another source (the writer's own row counters or `system.query_views_log`).
- Not attributed per call site (carry the client-level family or `shape=unattributed`, never empty): the schema DDL and probes in `persistence/clickhouse.rs` (on `schema_boot` / `schema_gate` / writer clients), the module-internal reads of `slot_ledger`, `redrive`, `consistency_jobs`, `ch_burn_ledger`, `gap_queue`, `recount`, `cold_export`, `token_card_backfill` (each on its module's family), the one-shot `bin/*` repair tools (`repair_bin`). The second verification query lists whatever still reads `unattributed`.

## 5. Measured after (production, dated)
Measured 2026-10-03 14:00 UTC over 2026-10-02 14:00 → now (~24 h after deploy), admin kubectl `--readonly 1`; raw output in `evidence/2026-10-02-post-deploy/``clickhouse.txt`. Queries as run the day after the deploy:

```sql
-- 1. Anonymous reads: expect 0.
SELECT countIf(log_comment = '') AS anonymous, count()
FROM system.query_log
WHERE event_date = today() AND query_kind = 'Select' AND type = 'QueryFinish';

-- 2. Families and their SQL variants (an `unattributed` row = call sites still to name).
SELECT extract(log_comment, 'shape=(\\w+)') AS s, uniqExact(normalized_query_hash)
FROM system.query_log
WHERE event_date = today()
GROUP BY s ORDER BY 2 DESC LIMIT 30;
```

| Measure | Before | After | Source |
|---|---|---|---|
| SELECTs with `log_comment = ''` (share) | 100 % | **0.08 %** (1,273 of 1,545,668), all human: `ops_mcp_ro` 1,083 + `clickhouse-client` 191; app statements 0 | query 1 |
| families visible by name (top 30) | 0 | **91 shape ids seen**; top by calls `terminal_completeness` 287 k, `persist_insert` 205 k, `chart_1s` 166 k, `token_card_lookup` 163 k | query 2 |
| statements reading `shape=unattributed` | n/a | **1,617 of 1.81 M (0.09 %)**, 7 SQL variants; `other` 0 | query 2 |

## 6. Verdict
**DONE 2026-10-03.** Both conditions hold on prod: no app SELECT is anonymous, and `unattributed` is 0.09 %. Follow-up (small, not blocking): name the 7 `unattributed` variants. Original criterion: DONE when query 1 returns 0 on production and query 2 shows named families with `unattributed` a small remainder.

## 7. Final document update
None yet (no edits outside this card in this unit). After the measurement: §B.1 / §F rows "no read carries a log_comment" / "100 % anonymous reads" in `final-production-clickhouse.md`, and a LEDGER row.
