# Evidence index · Issue 11 (trader analytics reads)

Issue file: `../../11-trader-analytics-reads.md`. All reads were read-only: production ClickHouse `clickhouse-0` with `--readonly 1` and code via `git show` / `gh api` at the deployed sha `a9494336b`.

Helpers: `chq.sh <file> < sql` (ClickHouse, readonly), `pq.sh <file> '<promql>' [time]` (Prometheus on localhost:19171).

| File | What it shows |
|---|---|
| `01-daily-trend.txt` | calls, TB, rows per call, zero share and exceptions per shape per day, 10-14 → 10-20 |
| `02-cost-per-hash-1019.txt` | **the cost table:** per statement over 10-18 + 10-19, with SQL samples and calling address |
| `03-schemas.txt` | `trades`, `trader_pnl_daily`, `wallet_links` engines, keys, sizes, skip indexes |
| `04-repeats.txt` | calls vs distinct statements per hash on 10-19 |
| `05-kol-cadence.txt` | the KOL chunk on 10-19: 2 distinct statements, 144 runs of today's chunk |
| `sample-7046848772306471556.sql`, `sample-11767490714079191069.sql` | full KOL chunk and funders statements |
| `30-code-references.md` | **code map**: top traders (7-day read + lifetime full refresh), funders, KOL sweep and Redis day cache, pro-trader hydrate and classifier; flags, triggers, metrics, the 10-18 traffic rise (written by a sub-agent; KOL and funders claims checked against the measurements, the 20 s refresh claim left open as U2) |
