# Evidence index · Issue 9 (holder reads)

Issue file: `../../09-holder-reads.md`. All reads were read-only: production ClickHouse `clickhouse-0` with `--readonly 1`, Prometheus through a port-forward (filter `namespace="trenchers"`), the deployment env with `kubectl get deploy` (non-secret values only), and code via `git show` at the deployed sha `f16360f82`.

Helpers: `chq.sh <file> < sql` (ClickHouse, readonly), `pq.sh <file> '<promql>' [time]` (Prometheus on localhost:19171).

| File | What it shows |
|---|---|
| `01-daily-trend.txt` | calls, TB, rows per call and exceptions per holder shape per day, 10-11 → 10-17 |
| `02-cost-per-hash-1016.txt` | **the cost table:** per statement hash on 10-16, with SQL samples |
| `F1-sample.sql` | one full holder-flows statement |
| `03-F1-bound.txt` | the sample token's create time and first day; EXPLAIN of the read as it runs |
| `04-F1-equivalence.txt` | **as it runs vs. creation-time bound:** same 9 rows and hash, 9.37 M → 116 K rows; 0 transfers before the bound |
| `05-flows-mint-age.txt` | token age at call time for F1/F2 on 10-16 (93 % / 91 % under 48 h) |
| `06-meta-repeat.txt` | single-mint meta lookups: calls, tokens, repeats, zero share |
| `07-prom-series.txt`, `08-prom-outcomes.txt` | holder metrics: hydration outcomes (0 hydrated), trust verdicts and divergence, dev filled (0), snapshot hydrates, book sources, breaker |
| `30-code-references.md` | **code map** of every holder read: trigger, guard, consumer, time bound, flags, history, metrics; trust-pass and hydration status (written by a sub-agent; flags re-checked in the deployment spec) |
