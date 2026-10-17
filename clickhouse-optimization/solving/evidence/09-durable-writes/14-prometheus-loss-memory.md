# Prometheus (prod, namespace trenchers), read 2026-10-17 ~13:00Z, port-forward svc/monitoring-kube-prometheus-prometheus

Retention: series start ~2026-10-07 (about 10 days). Day labels below are the END of a 24 h window ending "now" (so "10-17" = 10-16 ~13:00Z to 10-17 ~13:00Z).

## Rows dropped by the writer (st_indexer_ch_rows_total outcome=~"dropped|send_dropped|enqueue_dropped|dropped_catchup|dropped_catchup_too_old"), increase per 1d
| table | days with drops |
|---|---|
| trades | 10-07: 23, 10-08: 100, 10-13: 7, 10-15: 103, 10-17: 34,217 |
| trades_unpriced | 10-09: 73, 10-17: 2,827 |
| every other table (cohorts, coverage, creates, dex_*, fee_claims, graduations, holder_*, slot_expected, token_*, transfers, wallet_*, watermarks) | 0 |
scoreboard `clickhouse:scoreboard:writer_rows_dropped:increase7d` = 37,153 (7 d).
30 d outcomes (trades): dropped 34,217, dropped_catchup_too_old 233, dedup_committed 5,101, dedup_in_batch 19,909.

## st_indexer_ch_flush_errors_total per 1d: 10-09: 4, 10-17: 1,420 (30 d total 1,424)
## st_indexer_quote_price_log_lost_total 30 d: 2,688
## st_indexer_ch_writer_abandoned_events_total 30 d: 0; st_indexer_ch_old_lane_dropped_total: 0 all lanes; st_indexer_card_counters_lost_batches_total 0; st_indexer_trade_key_breaks_lost_total 0
## Restarts: st-indexerd containers 10-12: 1, 10-17: 2. clickhouse-0 container restarts 10-17 window: 17 (OOM, matches fold_proof RCA).

## st-indexerd memory (container_memory_working_set_bytes, container st-indexerd)
- limit 20 GiB (kube_pod_container_resource_limits)
- now 14.90 GiB (pod st-indexerd-54fdff895b-l5rkb)
- max over 7 d per pod: 19.59, 18.82, 18.49, 17.65, 17.48, 17.39 ... GiB  => headroom at peak ~0.4 GiB. The log must add ~no RAM and must not let page cache from log writes count as active working set.
- writer channel fill ratio max 7 d: 0.093 (pod 55b5dd9cdd, the 10-16 incident pod); others < 0.052.

## Node / storage (kubectl, prod)
- st-indexerd runs on aks-dataarm8-40553639-vmss000005, Standard_D8ps_v6, zone "0" (non-zonal), the ONLY node in pool dataarm8; nodeSelector agentpool=dataarm8; no affinity.
- Deployment: replicas 1, RollingUpdate maxSurge 1 maxUnavailable 0; no volumes today (no PVC).
- node-exporter root fs available: 20-210 GiB across nodes; dataarm8 allocatable ephemeral-storage 239,557,179,405 B.
- StorageClasses: managed-csi-premium / managed-premium (disk.csi.azure.com, WaitForFirstConsumer, expandable, Delete), managed-csi, default, azurefile*(SMB/NFS file). Existing PVCs: clickhouse 512Gi managed-premium, redis 8Gi managed-premium, lab 256Gi managed-csi-premium.
