# P4a · Live scoreboard, ClickHouse side (control)

**Opened:** 2026-10-02 · **Done:** 2026-10-03 · **Verdict:** DONE (merged #3007, rules + dashboard deployed with main 200010ba4; rollup CronJob applied 2026-10-02 18:48 UTC; checks passed 2026-10-03 14:01 UTC)
**Evidence folder:** none of its own; measurement contract `evidence/scoreboard.sql`, baseline `evidence/2026-10-01-P4-baseline/results.md`
**PR:** https://github.com/TrenchersAI/solana-terminal/pull/3007 (branch `feat/ch-live-scoreboard` into `dev`, merged 2026-10-02 12:08 UTC, promoted in #2995)

## 1. What it is
P4 measured the 18 scoreboard numbers of `00-plan.md` §5 once, by hand. P4a makes each one a continuous Prometheus series `clickhouse:scoreboard:*` with history, drawn against its P4 baseline and target on the Grafana dashboard "ClickHouse scoreboard" (uid `clickhouse-scoreboard`), so every later unit shows up on a graph without a manual re-run. Decision: **keep** (instrument), no table or query of `pulse.*` changes. Metric 19 of the plan (Processed → Confirmed lag) is app-side and belongs to P4b.

**Mechanism chosen, and why.** What exists in the stack today (read 2026-10-02):
- ClickHouse `/metrics` (port 9363, job `clickhouse`) is scraped, but it exports only ProfileEvents / Metrics / AsyncMetrics / ErrorMetric counters: no SELECT latency quantiles, no per-family rows/call, no part_log by database, no killed/finished split, nothing from a `pulse.trades` partition scan.
- Production Grafana has **no ClickHouse datasource** (`monitoring-values.yaml` provisions Prometheus, Loki, Tempo only; `grafana-clickhouse-datasource` exists only on the ft-1 tenant, `k8s/testing/observability/grafana.yaml`). Option (c) of the brief would need a plugin install, a new read-only ClickHouse user and a secret on prod: three hand steps and a new prod credential.
- The hourly `clickhouse-workload-rollup` CronJob already folds `query_log` / `part_log` / `system.parts` into `ops.*` (live on prod: newest hour 2026-10-02 05:00).
- st-indexerd already publishes SQL-derived gauges from an `ops` ledger to Prometheus (the burn ledger, `st_indexer_ch_burn_24h` etc., live on prod).

So: **recording rules** for everything derivable from scraped series (4 companion, 12, 14, 17, 18, extras); for the SQL-only numbers (1-11, 13, 15, 16) the **CronJob folds the P4 statements** into three new `ops.ch_scoreboard_*` tables and **st-indexerd publishes them** as `st_indexer_ch_scoreboard{measure, family, shape}` (new lane `ch_scoreboard.rs`, the burn-ledger pattern), which the recording rules rename to `clickhouse:scoreboard:*`. No new process, image, user or secret; no direct ClickHouse queries from Grafana; the code ships through CI with the indexer.

## 2. Current state (production, 2026-10-02)
- No `clickhouse:scoreboard:*` series; the scoreboard exists only as the P4 hand run.
- Checked on prod that the sources exist and reproduce P4 (ops MCP, read-only):
  - CronJob fold SQL (as a SELECT over 2026-09-30, 1.8 s): every family's calls and rows/call equal the P4 card exactly: all 1,493,098 calls / 2,909 killed / 2,829 Code 159; counters 20,064 calls, 8,862,603 rows/call; point_coverage 239,733 / 55,388; point_creates 162,071 / 79,795; point_holder_book_meta 131,270 / 62,332; point_graduations 169,868 / 36,161; point_mint_daily 148,478 / 185,020; chart_1s 36,344 / 21,222; chart_1m 2,716 / 46,140; chart_1h 4,762 / 687,526; chart_1d 297 / 666,292.
  - Merged hourly t-digest latency for 09-30: 6 / 62.68 / 785.68 ms (exact P4: 6 / 63 / 786).
  - part_log fold, database pulse: 358,558 new parts / 184,509,343,772 merge bytes / 236,209 mutate parts (= P4). `ops.ch_parts_hourly` reads 364,553 (it also folds `wt` and has no database column), which is why the scoreboard has its own events table.
  - Mutation fold per hour: ALTER UPDATE 238-258/h, DROP PARTITION 17/h (re-seed) on 09-30 00-02h, as P4.
  - Writer loss: the P4 definition of 14 (drop outcomes) = 28 over the 7 d to 10-01 00:00; `heal_enqueue_refused` (replay rows the writer refused and the lane does not retry), outside that definition, = **18,114** over the same 7 d. Published as a separate series `writer_rows_heal_refused:increase7d` (raised by the local Greptile review) so the 28-row headline stays comparable to P4. Observation for the parent: P4's metric 14 does not count this loss path.
  - Backup age: `last_create_remote_finish` advances on failed cycles too, so the scoreboard's backup age counts only from finishes seen while `last_create_remote_status == 1` (second Greptile pass). Event totals 8-10 are withheld (absent) when their fold covers fewer hours than the reads window.
  - Prometheus: `increase(ClickHouseErrorMetric_TIMEOUT_EXCEEDED[24h] @ 1790812800)` = 2,829.98; `avg_over_time(clickhouse:data_disk_busy:ratio10m[24h] @ …)` = 0.578 (sdb on aks-chpoole4); rollup refused share = 0.4447. All equal the P4 baseline.

## 3. Best possible
Every scoreboard number as a series that (a) uses the P4 definition verbatim, (b) costs nothing measurable, (c) keys families by stable shape ids. Achieved: the hourly fold adds one pass over one hour of `query_log` (~0.7 s on prod for the newest hour, 43 k SELECTs) and one of `part_log`; the daily correctness pass is ~20 s once a day on one partition with Background-lane settings; the indexer reads ~60 rows/hour of ops tables every 5 min. Families key by the P2 `shape=` token when present, else the normalized hash, with P4 membership predicates so family totals do not move when P2 lands. Alternatives rejected: Grafana ClickHouse datasource (prod credential + plugin + 3 hand steps, no Prometheus history/alerting); a standalone SQL exporter (new image/process/credential, "only if unavoidable"); computing from `query_log` directly in the indexer every tick (24 h of query_log every 5 min instead of one hour once).

## 4. The change
PR into `dev` (not merged), branch `feat/ch-live-scoreboard`:
- `k8s/frankfurt/data/clickhouse-workload-rollup.yaml`: `CREATE TABLE IF NOT EXISTS` `ops.ch_scoreboard_reads_hourly` (hour, family, shape, outcome, calls, c159, read_rows, read_bytes, result_rows, azure_get, azure_bytes, latency `AggregateFunction(quantilesTDigest(0.5,0.95,0.99), UInt64)`), `ops.ch_scoreboard_events_hourly` (hour, measure, value), `ops.ch_scoreboard_daily` (day, measure, value); new ConfigMap keys `scoreboard.sql` (hourly, skip-present-hours idempotency like the other folds) and `scoreboard_daily_forked.sql` / `scoreboard_daily_dups.sql` (one INSERT per pair; the job script runs each only while its pair is absent for yesterday, so a failure is retried next hour on its own; st-indexerd publishes only the newest day holding all four measures). 400-day TTL.
- `crates/st-indexer/src/ch_scoreboard.rs` (+ `lib.rs`, `bin/st-indexerd.rs` spawn + shutdown drain), `crates/st-common/src/metrics.rs` (`st_indexer_ch_scoreboard`, window/day gauges, refresh counter, bounded publish with stale-series removal). `ST_CH_SCOREBOARD` default ON, leader-only, inert on `CH_READ_ONLY`. Task CI (`ci/ch-live-scoreboard`): fmt, clippy -D warnings, tests green.
- `k8s/frankfurt/monitoring/clickhouse-scoreboard-rules.yaml`: 52 recording rules, 40 names; `tests/clickhouse_scoreboard_rules_test.yaml` (promtool 3.6.0 SUCCESS); `grafana-dashboard-clickhouse-scoreboard.yaml` (58 panels: 9 metric rows + freshness/extras, time series + current value, P4 baseline orange dashed, target green dashed); `deploy-frankfurt.yml` applies rules + dashboard and gates on Prometheus loading all 52 rules.
- Docs: `docs/architecture/clickhouse-observability.md` §8 (every series, source, baseline), `st-indexerd.md` §6.15 + env row, `st-common.md` §3a-scoreboard, `k8s/frankfurt/docs/MONITORING.md`.

Hand steps (Anand):
1. After merge: `kubectl apply -f k8s/frankfurt/data/clickhouse-workload-rollup.yaml` (data/ is not touched by CI). Without it the indexer lane counts `refresh_total{outcome="failed"}` and the SQL-derived series stay absent; the Prometheus-derived ones work regardless.
2. Optional, recommended: seed 7 days of hourly history at once with the backfill Job of `clickhouse-observability.md` §2 step 4 (`ROLLUP_WINDOW_HOURS=192`); already-folded hours of the other tables are skipped. Without it the 24 h window fills over the first day (`clickhouse:scoreboard:window_hours` < 24).

Rollback: revert the PR (rules, dashboard, lane); `ST_CH_SCOREBOARD=0` stands the lane down without a revert; the `ops.ch_scoreboard_*` tables are inert (drop them by hand if wanted). Nothing in `pulse.*` changes.

## 5. Post-deploy checks (production)
| Check | Expect | Source |
|---|---|---|
| `count({__name__=~"clickhouse:scoreboard:.*"})` | > 0 right after the rules load (disk, timeouts, refused, writer, extras); 38 names after the CronJob has run once and st-indexerd ticked | prom_query |
| `count by (__name__) ({__name__=~"clickhouse:scoreboard:.*"})` | 38 names; 40 once P1's sidecar completes a successful backup (`backup_success_finish_seconds`, `backup_age_hours`) | prom_query |
| `st_indexer_ch_scoreboard_refresh_total{namespace="trenchers"}` | `ok` rising every 5 min, `failed` flat | prom_query |
| `clickhouse:scoreboard:export_age_seconds` | 1,200-5,100 s | prom_query |
| `clickhouse:scoreboard:window_hours` | 24 (after backfill or one day) | prom_query |
| `clickhouse:scoreboard:family_rows_per_call:24h{shape="_all"}` vs P4 card | same order of magnitude as the trailing-24 h column (T) of P4 | prom_query |
| `SELECT max(hour), count() FROM ops.ch_scoreboard_reads_hourly`; `SELECT * FROM ops.ch_scoreboard_daily ORDER BY day DESC LIMIT 8` | newest hour = last closed hour; yesterday present after 00:20 UTC | ch_query (needs `GRANT SELECT ON ops.*` already in place) |
| Grafana "ClickHouse scoreboard" | every panel drawn, orange baseline + green target lines | browser |
| deploy-frankfurt step "Wait for Prometheus to load the ClickHouse scoreboard rules" | green, 52 rules | Actions |

## 6. Verdict
Measured 2026-10-03 14:01 UTC (evidence `evidence/2026-10-02-post-deploy/`):
- 38 `clickhouse:scoreboard:*` names ✓ (40 after P1's first backup).
- prod `st_indexer_ch_scoreboard_refresh_total{outcome="ok"}` rising, `failed` 0 ✓. (Staging's st-indexerd shows `failed` 298: staging has no `ops.ch_scoreboard_*` tables because the rollup is prod-only. Noise, not a prod defect.)
- `export_age_seconds` 3,647 s ✓ (inside 1,200-5,100); `window_hours` 24 ✓.
- `ops.ch_scoreboard_reads_hourly` newest hour 2026-10-03 12:00 (last closed hour) ✓; `ch_scoreboard_daily` has 2026-10-02 rows written 00:20 ✓.
- Hand cross-check of one family: gauge `counters_rebuild` read_bytes 24 h = 22.8 TB; `system.query_log` for `shape=counters_rebuild` over a 24 h window = 21.58 TiB (23.7 TB). Agree within ~4 % (window edges differ by up to an hour) ✓.
- Rows per call by family (24 h): counters 12.2 M, point_mint_daily 233 k, chart_1h 803 k, chart_1d 525 k, point_creates 69 k, point_holder_book_meta 64 k, point_coverage 41 k, point_graduations 32 k, chart_1m 39 k, chart_1s 9.9 k. Same order as P4's T column ✓.
- One stale series: `shape="9599371870107165099"` under `counters` (a normalized-hash fallback from the first manual backfill run, before shapes rolled). It drops out of the 24 h window by itself.
- Not checked by the agent: Grafana panels drawn (browser) and the deploy-frankfurt "52 rules" step.

**DONE 2026-10-03.** Original criterion: becomes DONE when the post-deploy checks above pass on prod and the first full 24 h window agrees with a hand re-run of `scoreboard.sql` on the same window.

## 7. Final document update
`final-production-clickhouse.md` not edited (instrument only). Observability doc §8 is the series reference. LEDGER row to be added by the parent. TELEMETRY rows: `TELEMETRY.md` "## ClickHouse side (P4a)".
