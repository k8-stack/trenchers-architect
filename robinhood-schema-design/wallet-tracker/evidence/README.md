# Wallet tracker audit: evidence

Production was read on 2026-11-23 with `clickhouse-client --readonly 1`, read-only `kubectl get`, and the ops console's Prometheus tool. Nothing was changed. Code was read at commit `7541a10fc9` through git objects only.

## Production measurements

| File | Source | What it holds |
|---|---|---|
| `wt_statements_6d.tsv` | `system.query_log`, 2026-11-17 to 11-22 | Every wallet tracker statement: calls, bytes, rows, latency (average, p50, p95, p99), CPU, memory, parts, granules, columns read, failures by type |
| `wt_statements_by_day.tsv` | `system.query_log`, 11-17 to 11-23 | The same per day, with 11-23 split at the 10:17 UTC deploy |
| `wt_statement_sql.tsv` | `system.query_log`, 11-22 and 11-23 | The real SQL text and the columns ClickHouse read, per statement |
| `wt_statement_locations.tsv` | code | Source file and line that defines each statement |
| `wt_inserts_6d.tsv` | `system.query_log` | Inserts per table: count, rows, bytes, latency, CPU, whether a deduplication token was sent |
| `wt_concurrency_1122.tsv` | `system.query_log`, 11-22 | Peak and 99th percentile of queries running at once, per database user |
| `wt_failures_6d.tsv` | `system.query_log` | Failures per user and error code |
| `wt_profiles.tsv` | `system.settings_profile_elements` | The limits of each tracker database user |
| `wt_tables_now.tsv` | `system.tables`, `system.parts` | Engine, keys, granule, merge cap, TTL, rows, bytes, parts per table |
| `wt_part_log_1122.tsv`, `wt_merges_now.tsv` | `system.part_log`, `system.merges` | New parts, merges and removals per table for one day; merges running at the time |
| `wt_column_usage_6d.tsv` | `system.query_log` | How many SELECTs a day touched each column, and which statements |
| `wt_cardinality_wallet_tx_sample.txt`, `wt_cardinality_legs_sample.txt` | one part of each table | Value ranges and distinct counts |
| `page_repeat_breakdown_1122.tsv` | `system.query_log`, 11-22 | How many times each page statement ran, by whom, and how far apart |
| `explain_plans_representative.md` | `EXPLAIN indexes = 1` | Full plans of nine statements |
| `prometheus_counters.md` | Prometheus | The tracker's own counters: summary writes, catch-ups, lineage builds, seeds, rebuilds, jobs, fold cache, queues, pods |
| `my_oversized_query_cost.txt` | `system.query_log` | The cost of one of my own queries that was too heavy: 145.75 GiB read in 175 s. See below |

Also used, from the earlier phases: `../../evidence/phase1/columns.tsv` and `ddl.tsv`, `../../evidence/phase2/reads_by_user_6d.tsv` and `wt_per_wallet_1122.tsv`, `../../evidence/phase3/explain_wt_statements.tsv`, `wt_parts_detail.tsv`, `wallet_size_distribution.tsv`, `merge_cost_6d.tsv`, `raw_tx_wallet_by_wallet_1122.tsv`, `deploy_history.txt`, `wt_commit_deploy_map.txt`.

## Code research

| File | What it holds | Written by |
|---|---|---|
| `architecture-and-workers-code-trace.md` | The lifecycle end to end, every loop, queue, cache and provider, scheduling, cursors, retries, backpressure, restarts | helper agent |
| `column-meaning-code-trace.md` | The meaning of each of 391 columns from the code that writes and reads it; JSON structures; version encodings; type guarantees | helper agent |
| `../../evidence/phase2/code-query-inventory-wallet-tracker.md` | The 69 statements defined in the code, with SQL templates and callers | helper agent |
| `../../evidence/phase3/wallet-tracker-logic-and-correctness.md` | Why each read exists, per-trade state, corrections, limits, changes 11-14 to 11-23 | helper agent |

## Generated tables

| File | Built by |
|---|---|
| `schema_tables_fragment.md` | `build_schema_tables.py`: measured sizes and usage merged with traced meanings |
| `sql_audit_table.md`, `sql_audit_sql_blocks.md` | `build_sql_audit.py` |

## What I verified in the source myself

- The raw archive statement, its page size and the re-parse page loop (`service/store/ch_queries.rs:1154`, `service/history/rederive.rs:87`, `:470-632`)
- The raw body being the serialized normalized transaction, one row per wallet (`service/writer.rs:505-519`)
- The summary head read before a write and the existence check in front of it (`service/store/card_ch.rs:365-373`, `:1112-1132`), and "no compare-and-set" (`:24`)
- The count pair and its use as a memory guard, and the capped seed read (`service/store/ch_queries.rs:366-392`, `service/events/task.rs:1395-1420`)
- The version probe and where it is used (`service/store/ch_queries.rs:480`, `service/api/pnl.rs:1168`)
- The per-trade path skipping rows that are not from the live stream (`service/events/task.rs:564-566`)
- A late key dropping the in-memory state (`service/events/hot.rs:1360-1370`)
- The 16 GiB merge cap being added by the schema applier, and the design document's reason for it (`service/store/schema.rs:714`, `docs/architecture/st-wallet-tracker.md` section 7.2 and 7.3)

Everything else from the helper agents is marked CODE in the reports.

## The query that was too heavy

To measure value ranges I ran one aggregate over the whole `wallet_tx` table (1.6 billion rows, many columns). It was a mistake: it read 145.75 GiB and ran for 175 seconds on a production server that has 4 CPUs. I stopped it on my side after two minutes, but a read-only session cannot kill a server query, so it ran to the end. I then took the same measurements from a single part of 5.8 million rows, which is what the reports use. No data was changed. For scale, the tracker itself reads about 23,800 GB a day.
