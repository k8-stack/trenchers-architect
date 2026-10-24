# Evidence index · Issue 15 (tape page reads)

Issue file: `../../15-tape-page-reads.md`. All reads were read-only: production ClickHouse `clickhouse-0` with `--readonly 1`; code via `git show` at the deployed sha `b0aa816e5`; PR and deploy history via `gh` and `kubectl get rs`.

Helpers: `chq.sh <file> < sql` (ClickHouse, readonly), `pq.sh <file> '<promql>' [time]` (Prometheus on localhost:19171).

| File | What it shows |
|---|---|
| `01-trend-and-hash.txt` | `tape_page` per day 10-18 → 10-24; per hour 10-23 → 10-24 with caller address; per statement on 10-24 with SQL samples (the base read, the 72 h page read, the page counts) |
| `02-exceptions-and-repeats.txt` | today's exceptions (3,097 × 5 s timeouts); the most re-read tokens (132 base reads / 2 h, all timeouts); retry gap p50 35 s; EXPLAIN ESTIMATE of one base read (265 parts, 21 M rows) |
| `03-per-day-hash.txt` | per day and statement 10-21 → 10-24; the three mega-tokens behind the 10-22/10-23 page-read cost |

Code read (not copied here): `crates/st-indexer/src/terminal/trader_txns.rs` at `b0aa816e5` (module header, `build_page_counts_sql` :108, `build_base_sql` :127, `BASE_TRADERS_CAP` :63, `BASE_RETRY` :69, retry at :222 and :1049, `give_up_too_large` :898); `terminal/trades.rs` (`trades_max_secs` :399/:505, `build_tape_sql` :630, first stage :793). PR st#3738 (`sg7342`, merged to dev 2026-10-24 04:54Z); first prod image with it `b0aa816e5` (ReplicaSet 10-24 09:20Z).
