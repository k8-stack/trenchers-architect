# Phase 2 evidence

Production measurements were taken on 2026-11-23 from `clickhouse-0` with `clickhouse-client --readonly 1`. Only `system.query_log` was read, and one small count on `wallet_tracker.wallet_card` (17,855 rows). No large data table was scanned.

Code was read at commit `7541a10fc9` of `solana-terminal` (the commit deployed in production on 2026-11-23), through git objects only.

| File | Source | What it holds |
|---|---|---|
| `families_6d.tsv` | `system.query_log`, 2026-11-17 to 11-22 | Every query family: calls, bytes, rows, latency, CPU, memory, parts, granules, failures |
| `reads_by_user_6d.tsv` | same | The same totals per database user |
| `wt_shapes_1122.tsv` | `system.query_log`, 2026-11-22 | Wallet tracker statements for one day |
| `wt_sql_samples.tsv` | `system.query_log`, 2026-11-22 12:00 to 13:00 | Full SQL text, columns and settings of each wallet tracker statement |
| `wt_per_wallet_1122.tsv` | `system.query_log`, 2026-11-22 | Calls and bytes per wallet, per wallet tracker statement |
| `wt_daily_trend.tsv` | `system.query_log`, 6 days | Day by day calls and GB for five wallet tracker statements |
| `pulse_sql_samples_1122.tsv` | `system.query_log`, 2026-11-22 | The three heaviest statements of each market-data family: SQL text, columns, cost |
| `concurrency_1122.tsv` | `system.query_log`, 2026-11-22 | Average and peak-minute running queries per lane, from total query time |
| `code-query-inventory-pulse.md` | code | About 600 market-data statements with SQL, source line, feature, tables |
| `code-query-inventory-wallet-tracker.md` | code | The 69 wallet tracker statements with SQL, source line, trigger, feature |
| `october-research-recovered.md` | `architect/clickhouse-optimization/` | What the October program learned |
| `build_appendix.py` | script | Builds `02a-query-family-inventory.md` |

## Notes

- A family is the name in `log_comment`: `shape=<name>` for the indexer and the API, `wt:<name>` for the wallet tracker.
- Per-day figures are the 6-day total divided by 6.
- The wallet in `wt_per_wallet_1122.tsv` is taken from the query text by pattern match.
- The three research files were written by helper agents. Their key numbers were checked against production where this report uses them. The wallet tracker file's uncertain hash matches are superseded by the real names in `wt_shapes_1122.tsv`.
- The cause class per family in the appendix is a reading of the SQL and code, not a measurement.
