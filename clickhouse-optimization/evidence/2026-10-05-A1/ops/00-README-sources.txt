Evidence index, unit A1 "ops / monitoring reads" (read-only, 2026-10-05). Nothing in prod or any repo was changed.

Lane rule: cm-rollup-sql__rollup.sql (ConfigMap trenchers/clickhouse-workload-rollup-sql, key rollup.sql), multiIf at top of first INSERT.
CronJob spec: cronjob-clickhouse-workload-rollup.yaml (schedule 20 * * * *, user from secret, clickhouse-client native, no log_comment).

Source matches
- user ops_mcp_ro (lane ops by USER rule): trenchers-ops repo src/lib/mcp/clickhouse.ts (runClickHouse; settingsFor(): max_execution_time=30,
  max_result_rows=501, readonly=2; proxyPost(): kube-apiserver service proxy) + src/lib/mcp/tools/clickhouse.ts (ch_tables / ch_schema / ch_query).
  query_log fingerprint: interface=2 (HTTP), empty UA, Settings max_execution_time=30 / max_result_rows=501 / readonly=2,
  initial_address 10.224.0.128 / 10.224.0.172 = kube-system konnectivity-agent pods (apiserver proxy tunnel).
  Caller: ops MCP mcp_stats (uptime 121,935 s at ~08:50Z 10-05): byCaller "This is for prakhar" 1693 calls, "testing" 33, "sahil" 13;
  ch_query 1386 calls, 44 errors. No per-read audit trail exists (audit_log covers mutating calls only).
- unlaned 10504654246073436660: 12-source-unlaned-10504654246073436660.txt (Claude Code session loop, 40 iterations).
- lane ai: solana-terminal origin/main crates/st-api/src/routes/internal_ai.rs lines 1348, 1574-1579, 1861-1864, 2546-2557
  (Lane::Ai; shapes in crates/st-common/src/ch_shapes.rs:433-439); 30-day trade window const at internal_ai.rs:1428, SQL at :1665.
- lane ops stamped by app: crates/st-indexer/src/ch_burn_ledger.rs:272 (shape ops_burn_ledger, Lane::Ops), TICK 300 s (:72).
- scoreboard exporter: crates/st-indexer/src/ch_scoreboard.rs (TICK 300 s :58; tables :65-68); its reads carry shape=unattributed.
- rollup CronJob: k8s/frankfurt/data/clickhouse-workload-rollup.yaml (last change 2026-10-02, commits 429d58c83, 726cd46c5, 3c6a95a29).
- curl/8.5.0 (6 statements, 2026-09-29 19:21-19:23, from 127.0.0.1): one-off candle_repair_queue seeding (migrations 0122/0127), 19-curl-ua-queries.txt.
- No clickhouse-exporter Deployment; ServiceMonitor monitoring/clickhouse scrapes the server's own metrics port (no SQL). Grafana datasources:
  prometheus, loki, tempo, alertmanager only; 0 of 42 dashboards use a ClickHouse datasource (18-, 20- files).
