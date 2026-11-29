# Queries used (all read-only; window W1 = @ 1793295000 for 72 h)

PromQL (cluster franktrench-production, namespace trenchers):
- `sum(increase(st_indexer_stream_tx_frames_total[72h] @ 1793295000))` = 113,387,799 (doc 05)
- `sum by (class) (increase(st_indexer_ingest_tx_route_total[72h] @ 1793295000))` single 87,540,396; multi 21,439,538; no_mint 4,591,940
- `sum(increase(st_indexer_ingest_handler_updates_total[72h] @ ...))` = 130,498,588; `st_indexer_blockmeta_frames_total` = 1,211,480
- `sum by (venue,stage) (increase(st_indexer_decode_funnel_total{stage=~"parsed|registry|writer_sent|stored"}[72h] @ ...))` -> funnel-by-venue.tsv
- `sum by (venue) (increase(st_indexer_ingest_dust_dropped_total[72h] @ ...))` total 4,983,302
- `sum by (producer) (increase(st_indexer_ch_ingest_freshness_seconds_count[72h] @ ...))` live 61,344,446; gap_heal 8,393; catch_up 27
- `sum by (table) (increase(st_indexer_ch_insert_rows_sum{table=~"holder_state|trades|transfers"}[72h] @ ...))` holder_state 78,647,635; trades 61,383,240; transfers 12,798,895
- holder_state app inserted by window (increase(...inserted[12h] @ t)): 10-27 00-12Z 13,834,054 (CH 16,607,709); 10-27 12-24Z 15,770,386 (CH 15,703,377); 10-26 17:30-10-27 00:00 7,642,818 (CH 7,595,966); 10-29 00:00-17:30 18,029,909 (CH 19,983,089)
- `sum by (job,hop,event_type) (increase(rt_events_total[72h] @ ...))`, `rt_events_dropped_total (> 0)`, `rt_events_transformed_total`
- `sum by (verdict) (increase(ws_room_frames_total[72h] @ ...))`; `ws_room_seq_gap_total` = 0
- `sum(sum_over_time(up{job="st-ws-server-metrics"}[72h] @ ...)) * 30 / 259200` = 2.194
- `sum by (service,channel,outcome) (increase(bot_events_publish_total[72h] @ ...))`
- `sum by (writer,fact) (increase(bot_trade_facts_received_total[72h] @ ...))`, `bot_trade_facts_published_total`, `bot_trade_rows_total`
- `st_indexer_signals_stream_mirrored_total` 51,626,789; `signals_dispatched_total` 28,213,143; `signals_dispatcher_dropped_total` 23,230,411
- `botd_control_applied_total` by outcome and action
- `st_indexer_ingest_queue_saturated_total` 58,853; `max_over_time(st_indexer_ingest_queue_depth_lane[72h] @ ...)` 4096
- `count({namespace="trenchers",job=~"st-.*-metrics"})` = 59,077 series; labels `mint`, `user_id`, `bot_id`, `user`, `wallet`, `chain` present on: only `rt_canary_token_info{mint}` (10 series)

ClickHouse (ch_query, pulse.* and system.part_log / system.query_log):
- `SELECT count(), sum(expected_txs), sum(expected_rows), sum(committed_rows) ... FROM pulse.slot_expected WHERE flushed_at in W1` -> 1,203,516 slots; 113,291,325; 57,486,896; 61,326,753; short 68,904 rows in 1,832 slots; over 3,908,761
- `pulse.ingest_breaks` grouped by kind,status for breaks detected in W1 (argMax over updated_at)
- `SELECT ohlc_side_pool, count() FROM pulse.trades WHERE block_time in W1 GROUP BY 1` -> 0: 55,444,226; 1: 6,065,060
- `SELECT multiIf(event_index>=14000,...) ... ` -> ge14000 9,423,798 (side-pool 5,800,959); lt14000 52,085,488 (side-pool 264,101)
- `part_log NewPart` rows: trades 61,510,345; holder_state 86,216,880; transfers 12,863,704
- `query_log` Insert into pulse.holder_state: one user, 54,425 queries, 86,575,496 written_rows, max 117,013 rows per insert
- 1 h sample 10-28 12:00Z trades: 753,487 rows = 753,487 unique (slot,signature,event_index); slot_expected same hour expected_rows 697,075, committed 753,731
