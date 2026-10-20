# Issue 10 evidence index (durable ClickHouse write log)

All production reads were read-only and bounded (system tables, part_log/query_log by event_date + event_time, Prometheus via port-forward), 2026-10-17 ~11:00-13:00Z.

| File | What | Label |
|---|---|---|
| 01-insert-inventory.md | Every ClickHouse write path at origin/dev b8b7c54d9: writer task (30), st-indexerd outside the writer (33), binaries (5), other services (7), mutations, scripts; drop sites, RAM buffers, WriterEvent variants; per-path engine, window, token, MVs, replay verdict | MEASURED (code) / INFERRED where marked |
| 10-insert-rates-24h.tsv | system.query_log inserts per tables[1], 24 h (tables[1] of a trades insert is a view target; use 11) | MEASURED |
| 11-partlog-newparts-24h.tsv | system.part_log NewPart rows/parts/bytes per table, 24 h (client tables and MV targets) | MEASURED |
| 12-row-sizes.tsv | system.parts uncompressed/compressed bytes per row for the client tables | MEASURED |
| 13-insert-failures-daily.tsv | server-side insert exceptions per day (query_log keeps ~7 d) | MEASURED |
| 14-prometheus-loss-memory.md | writer drops by table/day, flush errors, restarts, st-indexerd memory vs limit, node/storage facts | MEASURED |
| 15-fio-premium-disk-fsync.txt | fio on ft-1 Premium SSD P6: fdatasync latency and rates | MEASURED |
| 16-tables-engines-windows.tsv | engine, dedup window, version column, MV dependencies of every pulse/wt MergeTree table | MEASURED |
| 17-insert-latency-24h.tsv | insert duration p50/p99/max per table, 24 h | MEASURED |
| 20-ft1-e2e.md | ft-1 end-to-end run (outage + restart during outage + recovery): exactly-once proof, memory, disk | MEASURED |
| 21-recheck-2026-10-20.md | live re-check 2026-10-20: deployed image, flag, PVC, PR state, 7-day losses (query_log, Prometheus, Loki), U1 by table, staging soak and fsync | MEASURED |

Peak-minute query (7 d, client tables): p99 186k rows/min, p99.9 348k, p99.99 472k; the 9.5M rows/min outliers are server-side INSERT ... SELECT repairs.
