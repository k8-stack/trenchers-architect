# Evidence index · Issue 7 (ATH lookups)

Issue file: `../../07-ath-lookups.md`. All reads were read-only: production ClickHouse `clickhouse-0` with `--readonly 1`, Prometheus through a port-forward (filter `namespace="trenchers"`), and code via `git show` at the deployed sha `ebd949373`.

Helpers: `chq.sh <file> < sql` (ClickHouse, readonly), `pq.sh <file> '<promql>' [time]` (Prometheus on localhost:19171).

| File | What it shows |
|---|---|
| `01-daily-trend.txt` | calls, TB, rows per call and exceptions per day for `ath_candle_floor` and `ath_seed`, 10-10 → 10-16 |
| `02-cost-per-hash-1015.txt` | **the cost table:** per statement hash on 10-15, with a sample of each SQL |
| `03-repeat-per-mint-1015.txt` | distinct tokens and reads per token for each hash; tokens per call |
| `04-schemas.txt` | engines, partition and sort keys, partition counts, skip indexes for `candles_1m`, `candles_1s`, `mint_price_summary`, `trades`, `mint_daily` |
| `05-A-sample-birth.txt` | first trading day of the tokens in one A batch, and that batch's cost |
| `06-A-equivalence.txt` | **A as it runs vs. day-bounded:** EXPLAIN and real runs; same 7 rows and hash, 12.6 M → 591 K rows |
| `07-B-seed-window.txt` | the `block_time` window B scans, against a token's first trading day; the newest B reads with their cost |
| `08-B-cross-day-repeat.txt` | tokens seeded on 1-4 different days (10-12 → 10-15); hash history of B |
| `09-prom-series.txt`, `10-prom-outcomes.txt` | ATH metrics: one-day outcome counters and the daily trend of read failures and seed outcomes |
| `A-sample.sql`, `B-sample.sql`, `C-sample.sql` | one full statement of each family |
| `30-code-references.md` | **code map** of every caller, its trigger, guard, use, flags, history 10-05 → 10-16, metrics, and the coverage/bot handling (written by a sub-agent from `git show ebd949373`; the requeue claim was re-checked by hand) |
