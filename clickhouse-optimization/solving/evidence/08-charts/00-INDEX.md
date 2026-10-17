# Evidence index · Issue 8 (1-second chart reads)

Issue file: `../../08-chart-1s-reads.md`. All reads were read-only: production ClickHouse `clickhouse-0` with `--readonly 1`, Prometheus through a port-forward (filter `namespace="trenchers"`), pod list with `kubectl get pods`, backend code via `git show ebd949373`, frontend via `git show origin/main` (`f9308dd92`).

Helpers: `chq.sh <file> < sql` (ClickHouse, readonly), `pq.sh <file> '<promql>' [time]` (Prometheus on localhost:19171).

| File | What it shows |
|---|---|
| `01-daily-trend.txt` | `chart_1s` and `chart_1m` calls, TB, rows per call, zero share and exceptions per day, 10-10 → 10-16 |
| `02-cost-per-hash.txt` | **the cost table:** per statement on 10-15 (S1 USD window, S2 SOL tail), with SQL samples |
| `03-callers.txt`, `03-pod-ips-now.txt` | calling addresses per statement; current pod IPs (the caller is st-indexerd) |
| `04-hourly.txt` | calls, GB, callers and tokens per hour, 10-14 → 10-16 (the 10-15 05:00Z jump) |
| `05-per-mint-cadence.txt` | window length and position against now, calls per token per hour, one hot token's call sequence |
| `06-prom-series.txt`, `06-prom.txt` | indexer chart counters: HTTP candles by unit, requests by resolution/source, ring hits/misses, coalescer flights/joins, hourly USD/SOL on 10-15 |
| `07-schemas.txt` | `candles_usd_1s` and `candles_1s` engines, keys, partitions, parts |
| `30-code-references.md` | **code map** (backend and frontend) of both statements, their triggers, caches, history 10-05 → 10-16, metrics, and the room-seed correction (written by a sub-agent; the USD-request count was cross-checked against Prometheus) |
| `40-recheck-2026-10-17.txt` | 2026-10-17 re-check: per statement 10-15 vs 10-16, hourly S1/S2 to 10-17 11Z, query_log completeness, S2 split seed-like vs one-off windows, writers of trades/candle tables, S1 shape, per-call MB and latency |
| `41-prom-2026-10-17.txt` | counters for the day to 10-17 00Z: candles by unit, 1S by source, ring, coalescer, candle reads by path, room seed/reload reads, hourly unit/seed/ring series, complete_to lag quantiles |
| `31-phase1-backend-code.md` | phase-1 code map at f16360f82: ring key/settle/invalidation (F3), USD writers and owned_from, USD route, coalescer key, room seed re-read (sub-agent) |
| `32-phase2-frontend-code.md` | FE code map (f9308dd92 + prod 4bdab71a3 via gh api): U3, USD memo re-ask (H6), cadence per leg, /ai-agent readers, phase 2 spec (sub-agent) |
