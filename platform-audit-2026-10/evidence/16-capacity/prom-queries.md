# New telemetry pulled for doc 16 (read-only, MCP trenchers-ops, 2026-10-29 18:35Z)

Window for 72 h quantiles: 2026-10-26 17:30Z to 2026-10-29 17:30Z (`@ 1793295000`). Quantities missing from doc 05: ClickHouse pod CPU and memory.

| ID | PromQL | Result |
|---|---|---|
| N1 | `quantile_over_time(0.5,(sum(rate(container_cpu_usage_seconds_total{namespace="trenchers",pod="clickhouse-0",container="clickhouse"}[5m])))[72h:5m] @ 1793295000)` | 0.939 cores |
| N2 | same with 0.99 | 3.098 cores |
| N3 | `max_over_time((sum(rate(...clickhouse...[5m])))[72h:5m] @ 1793295000)` | 3.767 cores (pod limit 4) |
| N4 | `max_over_time(container_memory_working_set_bytes{namespace="trenchers",pod="clickhouse-0",container="clickhouse"}[72h] @ 1793295000)` | 25.23e9 B (limit 24 Gi = 25.77e9 B; includes page cache) |
| N5 | `quantile_over_time(0.5,container_memory_working_set_bytes{...clickhouse...}[72h] @ 1793295000)` | 24.17e9 B |
| N6 | `kubelet_volume_stats_used_bytes{persistentvolumeclaim="clickhouse-data-clickhouse-0"}` instant 18:35:12Z | 597.157e9 B (590.8 at ~18:05Z in doc 05) |
| N7 | `redis_memory_used_bytes{namespace="trenchers"}` instant 18:35:12Z | 3.3928e9 B (maxmemory 3800 mb = 3.9846e9 B) |
| N8 | `helius_usage` tool 18:35:12Z | used 130,046,102 of 200,000,000; days to exhaustion 7.947; projected 264.06 M |
