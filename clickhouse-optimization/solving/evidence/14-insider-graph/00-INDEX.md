# Evidence index · Issue 14 (insider graph)

Issue file: `../../14-insider-graph.md`. All reads were read-only: production ClickHouse `clickhouse-0` with `--readonly 1`, Prometheus through a port-forward (filter `namespace="trenchers"`), code via `git show` / `gh api` at the deployed sha `98d9c5dac`. No Helius calls were made.

Helpers: `chq.sh <file> < sql` (ClickHouse, readonly), `pq.sh <file> '<promql>' [time]` (Prometheus on localhost:19171).

| File | What it shows |
|---|---|
| `01-prom-series.txt` | Helius and insider metric names |
| `02-prom-1d.txt` | 1 day to 10-21 00:00: Helius credits and calls by lane and method; insider walks, rule wallets, shape events, blank guard |
| `03-prom-totals.txt` | total estimated and billed credits; insider-graph credits per day 10-08 → 10-20; walks per day |
| `04-wallet-links.txt` | `pulse.wallet_links` size and rows per day; the 10-20 writes against what was already stored (53 % known, 28 % identical, 7,853 changed funders) |
| `30-code-references.md` | **code map**: sweep trigger, one mint walk, caches and warm-load, the 2-page cap and fee-payer funder, consumers (shape rule vs walk), flags, git log, missing metrics (written by a sub-agent; matches `04-…`) |
