# Evidence index, stream 05 (workload baseline)

Collected 2026-10-29 17:59Z to 18:07Z through the trenchers-ops MCP (prom_query, prom_query_range, ch_query,
helius_usage, azure_cost). The MCP returns results to the caller only, so the files here are transcriptions of
the returned numbers, one record per query, with the exact PromQL/SQL. Nothing was computed outside the query
except the ratios stated in 05-workload-baseline.md section 3.

Window macro: `W72 = [72h] @ 1793295000` (end = 2026-10-29T17:30:00Z, start = 2026-10-26T17:30:00Z). The `@`
modifier pins the evaluation time, so results do not drift with wall clock. Rates use `rate(x[5m])`
sampled by a 5 min subquery step over W72 (864 points); scrape interval 30 s (monitoring-values.yaml:28,
servicemonitor-st-indexerd.yaml:56). Stats in `label_replace(...,"q",...)` unions are p50/p95/p99/max of that
864-point series.
Peak-hour end = 1793133674 (2026-10-27T20:41:14Z). OOM-flood window end = 1793106300 (2026-10-27T13:05:00Z),
length 95 min.

Files:
- queries.jsonl: id, source, window, promql_or_sql, result
- hourly_frames_2026-10-26_to_10-29.csv: hourly sum(increase(stream_tx_frames[1h])), point = hour ending at ts
- daily_trends_14d.csv: daily frames, trade rows, Redis in/out, indexerd cores, Redis memory
- ch_parts_by_table.csv: system.parts active, 2026-10-29 ~18:00Z
- ch_part_log_newpart_72h.csv: system.part_log NewPart, 72 h window
- ch_query_log_72h.csv: system.query_log Select by user, 72 h window
- ch_pvc_used_bytes.csv: kubelet_volume_stats_used_bytes, clickhouse-data-clickhouse-0, daily
- indexerd_pod_created.csv: kube_pod_created for st-indexerd pods seen in the window
- helius_azure.json: helius_usage and azure_cost payloads (azure cache fetchedAt 2026-10-29T00:18Z)
