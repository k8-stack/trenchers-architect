# ClickHouse Grafana board (`/d/clickhouse-preview`)

`clickhouse-preview.json` is the live board as of 2026-10-30 (Grafana version 5).
Grafana in prod runs on an `emptyDir`: a pod restart deletes the board. Re-push with:

```bash
kubectl --context franktrench-production-admin -n monitoring port-forward svc/monitoring-grafana 13000:80 &
U=$(kubectl --context franktrench-production-admin -n monitoring get secret monitoring-grafana -o jsonpath='{.data.admin-user}' | base64 -d)
P=$(kubectl --context franktrench-production-admin -n monitoring get secret monitoring-grafana -o jsonpath='{.data.admin-password}' | base64 -d)
jq '{dashboard: (. | .id = null), overwrite: true}' clickhouse-preview.json \
  | curl -s -u "$U:$P" -H 'Content-Type: application/json' -X POST http://127.0.0.1:13000/api/dashboards/db --data-binary @-
```

Needs the `clickhouse-ops` datasource (grafana-clickhouse-datasource plugin, CH user `grafana_ro`).

## 2026-10-30 fix
"Every query, biggest reader first" joined `ops.ch_query_shapes` (ReplacingMergeTree, 783 unmerged
duplicate hashes) directly, so some shapes counted twice (tape_page 13.3 TB vs real 6.66 TB on 10-29,
shares summed past 100 %). It now joins `argMax(normalized, last_seen) ... GROUP BY shape_hash`.
Also: Queries / Different queries / Share stats show decimals; "Failed reads" (SELECT only) vs
"Failed queries (reads and writes)" are labelled. Data source `ops.ch_query_shapes_hourly` verified
equal to `system.query_log` per day (10-24..10-29) with no duplicate keys.

## 2026-10-30 v6
"Every failing query" Failure rate divided failures by failed rows only (always 100%). Now divides by all
calls of that shape that day. Durable copy moves to solana-terminal `k8s/frankfurt/monitoring/grafana-dashboard-clickhouse.yaml` (TRE-8637).
