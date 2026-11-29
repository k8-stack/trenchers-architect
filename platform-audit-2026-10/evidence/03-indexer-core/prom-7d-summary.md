# Raw Prometheus/Loki results, stream 03 (read-only; transcribed from MCP prom_query / prom_query_range / logs_query)
Window: 2026-10-22T17:42Z .. 2026-10-29T18:02Z unless stated. Incident window from 2026-10-29T17:40Z is only the last sample.
Cluster franktrench-production, ns trenchers, job st-indexerd-metrics. Tool prom_query_range windows end "now" (~18:02Z).

## Pods seen in the 7d window: 21 distinct st-indexerd pods (one per rollout). sum(increase(kube_pod_container_status_restarts_total[7d])) = 8.1.
last_terminated_reason=OOMKilled (7d): st-indexerd-b5bdc979-rh2zz, -b9dd9c46b-6szbw, -b9dd9c46b-qphhn, -c9456db4-zxjvr, -d7c67844f-lvqn2 (5 pods).
max(st_indexer_memory_lifetime_highwater_bytes[7d]) = 19.97 GiB (limit 20 GiB).
Max CPU throttled/periods ratio (1h samples, 7d) = 0.0011.

## st_indexer_card_count (6h samples, max per pod window)
pods run 372k-424k cards on 10-22..10-27; 473k 10-27 17:42; 498-515k 10-27 23:42..10-28 05:42; 529k->580k over 10-28 11:42..10-29 05:42 (pod fb9d7bddd);
590k 10-29 11:42; 600,092 at 10-29 17:42 (pod 6f7b9b46f-692q4). Cap CARD_STORE_MAX=600000 (st_indexer_card_store_max). 1-min series 17:01-18:01Z: 600,014-600,269, saw-tooth +50/min then -230 (batch evict) every 5-10 min.

## st_indexer_memory_current_bytes (GiB, 6h samples)
10-22 17:42 17.4; 18.8; 19.3 (pod 776565c7f9-npzd2) ; 10-23 17:42 17.4..19.9 (c4b764d49); 10-24 17:42 16.4..18.9; 10-25 17:42 16.9..19.3; 10-26 17:42 13.0..17.7;
10-27 11:42 9.3 (c9456db4, after OOM), 12.0 (10-27 17:42), 13.9 (23:42), 15.1 (10-28 05:42); 10-28 11:42 10.9 -> 14.2 -> 15.4 -> 16.7 (10-29 05:42); 10-29 11:42 13.4; 17:42 14.64 (pod 692q4).
Current pod 692q4 @18:03Z: memory.current 16.09e9 B; st_heap_live_bytes 9.09e9 B; cards 600,158 => 15.2 KB live heap/card (all heap incl. non-card), RSS/live = 1.77.
st_indexer_memory_burst_cap_bytes 1 GiB; burst_reserved 0; burst_denials_total 0.

## Ingest lanes (4 lanes; ST_INGEST_WORKER_LANES default 4)
Queue depth max per lane (6h samples): lane0 24 (10-24 05:42), 8 (10-25 17:42), 2; lane1 2; lane2 11; lane3 0. Queue cap 4096/lane -> depth never above 24 in samples. (sampled only every 6h: peaks between samples unseen)
sum(increase(st_indexer_ingest_queue_saturated_total[6h])): 0 most windows; 119 (10-23 11:42), 56 (10-24 17:42), 21, 66 (10-26 11:42), 31, 5,028 (10-27 11:42), 32,553 (10-27 17:42), 6,898 (10-27 23:42), 14,522 (10-28 11:42), 0 after.
Handler busy (cores) per lane, max of 5-min rate over 7d / mean over 7d: lane0 0.958 / 0.182; lane1 0.307 / 0.078; lane2 0.232 / 0.086; lane3 0.180 / 0.071.
Lane0 6h-window max busy: 0.33 .. 0.84 (10-24 17:42 window), 0.74 (10-23 23:42, 10-27 17:42), 0.70 (10-29 17:42 window, incident start).
Handler updates/s (offset 1h => 16:04-17:04Z 10-29): total 602; lane0 261, lane1 126, lane2 128, lane3 86. tx route classes /s: single_mint 399, multi_mint 117, no_mint 17.
Allocator (same window): st_heap_alloc_ops 1.89M/s; allocated bytes 1.56 GB/s (process-wide, not handler-only). => 3,140 allocs and 2.6 MB per handler update (upper bound).
p99 ingest lag (st_indexer_ingest_lag_ms, 10-min p99 max per 6h): baseline 2.4 s (bucket edge); 4.7 s (10-23 23:42); 25.6 s (10-25 11:42); 4.5; 23.0 s (10-26 11:42); 117 s (10-27 05:42, 11:42); 296 s (10-27 17:42); 296 s (10-28 11:42 = knob flip handover). 
p99 queue wait max over 7d: 5000 ms (top finite bucket).

## Tokio runtimes (max_over_time 7d, per pod)
runtime=ingest alive_tasks max 1,208..3,264 (typ. 2.5-2.9k); global_queue_depth max 0..1,933.
runtime=board alive_tasks 1.
runtime=read alive_tasks typ. 211-854, BUT 5 pods hit 45,859 / 51,029 / 73,123 / 101,942 (read) with global_queue_depth 44-100k: the OOMKilled pods (b9dd9c46b-6szbw, c9456db4, d7c67844f, b5bdc979; 10-26..10-27).
st_indexer_tokio_runtime_workers: ingest 6, read 1, board 1 (pod 692q4; split_worker_threads(7)=(6,1)).

## Evictions (7d, sum increase): budget 8,167; cold 276; emergency 419,777.
## Side maps (pod 692q4 @18:03Z): bc_pda_cache 611,584; uncarded_fill_slots 100,013; windows 73,169; holders 20,108; signals 20,034; pumpswap_pools 13,209; pumpswap_pool_orientation 12,118; canonical_ps_pool_cache 11,188; pumpswap_pool_quote 10,123; proven_pumpswap_pools 8,172; paired_by_quote 3,120; birth_pools 17; closed_mints 3; estimated_launch_creators 0.

## Handovers ("handover: first stream frame ...", Loki 7d, 24 lines). freeze_ms / gap_slots:
10-23 06:13 6130/88; 06:24 6232/0; 08:22 130880/0; 12:42 6108/0; 10-24 09:23 18676/0; 13:31 7115/163; 10-25 07:56 8422/0; 10:09 5201/145; 11:50 6881/0;
10-26 11:27 5333/0; 16:40 5372/79; 10-27 11:49 160840/0; 12:29 4452/78; 12:36 3647/0; 13:02 4821/112; 15:26 5573/87; 18:43 93932/0;
10-28 06:50 4477/0; 08:12 4523/0; 08:29 7074/0; 08:54 420/0; 11:18 268840/0 (knob flip); 10-29 05:52 5589/0; 12:00 24930/0 (current pod; boot_ms=228,602).
Median freeze ~5.6 s; 7/24 handovers had gap_slots 78-163; 5/24 freeze > 18 s.
