# Raw read-only Prometheus / ClickHouse / Helius results (stream 02)
Collected 2026-10-29 ~18:00-18:02Z via MCP prom_query / prom_query_range / helius_usage / ch_query.
Scrape: up{job="st-indexerd-metrics"} count_over_time[10m] = 20 samples => 30 s interval (pod st-indexerd-6f7b9b46f-692q4, ns trenchers).
prom_query_range ignores absolute start/end: window = last N minutes ending now (18:01Z), so 7d series include the 17:40Z+ incident tail.
Baseline expression used: increase(X[6d] offset 1d) = ~2026-10-22T18:00Z..2026-10-28T18:00Z.

## Baseline (6d, offset 1d), namespace=trenchers
stream_reconnects_total                 5.0
stream_resubscribes_total (6h buckets)  1 in bucket ending 10-23 00Z, 1 at 10-23 12Z, 1 at 10-28 18Z; 0 otherwise
stream_silence_stops_total              0 in every 6h bucket across 7d
stream_provider_failovers_total         no series (never incremented / not materialised)
stream_provider_active                  0 (primary) at 18:01Z
stream_tx_frames_total                  248,445,992  (~479/s avg)
ingest_handler_updates_total            282,378,782  (all update kinds, all lanes)
blockmeta_frames_total                  2,432,042    (~4.7/s: > 2.5 slots/s, probably per-lane broadcast or incl. replay; UNVERIFIED)
blockmeta_slot_gaps_total               7,003
ingest_dust_dropped_total               8,094,381
stream_late_frames_total                4,362
restart_gap_total                       68.5
gap_queue_enqueued_total                2,819
fork_orphan_slots_total                 1,123
resume_subscribes_total{from_slot}      3.0 ; {disabled} 0
frontier_resume_total (7d)              resumed_from_frontier 10.1, frontier_stale 1.0
p99 stream_wire_lag_ms                  66 ms
p99 ingest_queue_wait_ms                87 ms
p99 ingest_lag_ms                       2,451 ms
watermark_slots_behind (now)            205
ingest_queue_saturated_total per 6h     0..119 until 10-26; 5,026 (10-27 12Z) 32,553 (10-27 18Z) 6,889 (10-28 00Z) 14,501 (10-28 12Z) 73,131 (10-29 18Z bucket, incident)

## Credits
helius_credits_estimated_total (6d, offset 1d) total = 26,684,978 (4.45M/day)
 by lane: cohort_backfill 6.05M, st-api 4.75M, wt_walk 3.98M, holder_book 2.67M, transfers_backfill 2.45M, insider_graph 1.46M, alt_fleetd 1.16M, st-botd 0.72M, venue_reconciler 0.54M, deposit_ledger 0.53M; chain_catchup 0.315M, gap_heal 0.020M, damm_pool_origin 0.017M, wt_parity 0.016M, wt_finality 0.0005M, confirmed_gate_backup 0.0003M
rate now (1h, 18:01Z): sum 44.3/s (at offset 6h), st-api 39.5/s, cohort_backfill 6.6, holder_book 6.0, st-botd 2.9, insider_graph 2.6, alt_fleetd 2.2
alert RpcCreditBurnRateCeiling: sum(rate(helius_credits_estimated_total{namespace="trenchers"}[1h])) > 35 for 1h (monitoring-alerts.yaml:1571-1579 @ d0dc05d9a)
helius_usage (live 18:01:27Z, cycle 2026-10-15..11-14): used 130,046,102 / 200,000,000 (65.0%, cycle 49.2%); rpc 108,295,725 credits (47,585,703 requests); laserstreamGrpc 19,446,007 credits, 6.576 TB transfer; das 1.545M; enhancedApi 0.749M; projected 264.5M; daysToExhaustion 7.93

## ClickHouse pulse.ingest_breaks FINAL, detected 2026-10-22 17:40Z..2026-10-29 17:40Z
phantom_finalized open 1829 ; gap_queue resolved 786 (20,696 slots) ; restart_gap resolved 36 (5,814 slots) ; recount_delta open 13 ; slot_missing_rows open 8 + written_off 7 ; expected_lost open 3 (24 slots) ; pg_pulse_parity open 2

## Live deployment (kubectl get deploy -o json, read only)
image tag 5a5c9f8a62ef ; strategy RollingUpdate maxSurge 1 maxUnavailable 0 ; limits cpu 7 mem 20Gi, requests cpu 3 mem 13824Mi
env (non-secret): see live-indexerd-env.txt
