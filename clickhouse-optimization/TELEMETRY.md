# ClickHouse optimization: telemetry ledger

One row per measured series: name, source, unit, why it exists, baseline, the unit that will move it.

## ClickHouse side (P4a)

**Status 2026-10-03: LIVE on prod** (rules + dashboard with main 200010ba4, rollup CronJob applied 2026-10-02 18:48 UTC; 38 series; checks in `ops/P4a-live-scoreboard.md` §5, evidence `evidence/2026-10-02-post-deploy/`).

Every series is a Prometheus recording rule (`k8s/frankfurt/monitoring/clickhouse-scoreboard-rules.yaml`), `namespace="trenchers"`, drawn on Grafana "ClickHouse scoreboard" (uid `clickhouse-scoreboard`). "ops fold" = `clickhouse-workload-rollup` CronJob → `ops.ch_scoreboard_*` → st-indexerd `st_indexer_ch_scoreboard` → rule (24 h rolling, hourly steps). Baselines = 2026-09-30 (P4 card). Card: `ops/P4a-live-scoreboard.md`.

| # | Name | Source | Unit | Why it exists | Baseline | Unit(s) that will move it |
|---|---|---|---|---|---|---|
| 1 | `clickhouse:scoreboard:select_read_bytes:24h{outcome=finished\|killed}` | ops fold (query_log, all users, Select) | bytes / 24 h | headline read volume; killed share = wasted reads | 44.88 TB + 15.53 TB | Q-F1, Q-R1a, Q-B1, Q-C1, Q-R2, Q-R1b, T trades re-sort |
| 1c | `clickhouse:scoreboard:select_calls:24h{outcome}` | ops fold | SELECTs / 24 h | denominator for 1-4 | 1,490,189 + 2,909 | Q-C1 (cache) |
| 2 | `clickhouse:scoreboard:rows_read_per_row_returned:24h` | ops fold, finished | ratio | read amplification fleet-wide | 9,175 | all Q units, T GRANULARITY, trades re-sort |
| 3 | `clickhouse:scoreboard:select_latency_ms:24h{quantile=0.5\|0.95\|0.99}` | ops fold, finished, merged t-digest | ms | user-visible latency | 6 / 63 / 786 | Q-R1b, T trades re-sort, W cadence (disk) |
| 4 | `clickhouse:scoreboard:select_code159:24h` | ops fold (`exception_code = 159`) | SELECTs / 24 h | kills = answers never delivered | 2,829 | Q-R1b (counters, -2,716/day), trades re-sort |
| 4c | `clickhouse:scoreboard:query_timeouts:increase24h` | `ClickHouseErrorMetric_TIMEOUT_EXCEEDED` | errors / 24 h | minute-resolution companion of 4 | 2,830 | same as 4 |
| 5 | `clickhouse:scoreboard:family_rows_per_call:24h{family="counters", shape}` | ops fold | rows / call | the single most expensive family | 8.86 M | Q-R1b (rollup), trades re-sort |
| 6 | same, `family=point_coverage\|point_creates\|point_holder_book_meta\|point_graduations\|point_mint_daily` | ops fold, user trenchers | rows / call | point reads that should read ~1 granule | 55 k / 80 k / 62 k / 36 k / 185 k | Q-C1 (cache), T point-lookup granularity |
| 7 | same, `family=chart_1s\|chart_1m\|chart_1h\|chart_1d` | ops fold, user trenchers | rows / call | chart cost per resolution | 21 k / 46 k / 688 k / 666 k | T candles_1m month partitions, C 1 h rung |
| 5-7c | `clickhouse:scoreboard:family_calls:24h`, `family_calls_killed:24h`, `family_read_bytes:24h`, `family_latency_p95_ms:24h` | ops fold | calls, bytes, ms | per-family context; per-shape breakdown by P2 shape id (hash until P2) | counters 20,064 calls / 2,634 killed | same as 5-7 |
| 8 | `clickhouse:scoreboard:new_parts:24h` | ops fold (part_log, database pulse) | parts / 24 h | parts pressure drives merges and disk | 358,558 | W small-table cadence, watermark → Redis |
| 9 | `clickhouse:scoreboard:merge_write_bytes:24h` | ops fold (part_log MergeParts) | bytes / 24 h | write amplification on the P20 | 184.5 GB | W cadence, T codecs/partitions |
| 10 | `clickhouse:scoreboard:mutations:24h{kind}`, `mutations_total:24h` | ops fold (query_log ALTER/DELETE, finished) | statements / 24 h | mutations rewrite parts | 5,999 + 0 + 222 = 6,221 | O txs_undecodable ledger, C repair by partition swap |
| 10c | `clickhouse:scoreboard:mutate_parts:24h` | ops fold (part_log MutatePart) | parts / 24 h | physical side of 10 | 236,209 | same as 10 |
| 11 | `clickhouse:scoreboard:select_blob_gets:24h{outcome}`, `select_blob_bytes:24h{outcome}` | ops fold (ProfileEvents in query_log) | GETs, bytes / 24 h | cold-tier reads from serving | 1.07 M / 2.31 TB (killed 77 % / 87 %) | trades re-sort, O Blob retirement |
| 12 | `clickhouse:scoreboard:disk_busy_avg:24h`, `disk_busy_p95:24h` (input `disk_busy:ratio5m`) | node-exporter, chpoole data disk | fraction | the shared bottleneck | 0.579 / 0.822 | W cadence, all Q units |
| 13 | `clickhouse:scoreboard:trades_bytes_on_disk{disk}`, `trades_rows`, `trades_parts`, `trades_bytes_per_row` | `ops.ch_storage_snapshot` (existing hourly) | bytes, rows, parts | size of the dominant table | 286.69 GiB, 1.775 G rows, 1,672 parts, 173.4 B/row | T trades re-sort (codecs), O 13-month TTL |
| 14 | `clickhouse:scoreboard:writer_rows_dropped:increase7d` | `st_indexer_ch_rows_total{outcome=~drop}` | rows / 7 d | counted writer loss (prod only) | 28 | W timeouts/drain/spill queue |
| 14c | `clickhouse:scoreboard:writer_rows_heal_refused:increase7d` | `st_indexer_ch_rows_total{outcome="heal_enqueue_refused"}` | rows / 7 d | replay rows refused by the writer and not retried; a loss path outside the P4 definition of 14 | 18,114 (7 d to 10-01) | W timeouts/drain/spill queue, gap-heal lane |
| 15 | `clickhouse:scoreboard:forked_signatures:1d`, `forked_rows:1d` | ops fold daily (yesterday's trades partition) | signatures, rows | phantom rows visible to readers | 270 / 567 | W confirmed-slot gate |
| 16 | `clickhouse:scoreboard:duplicate_rows:1d{key}` | ops fold daily | rows | duplicate folds into rollups | 271 (signature_event_index) / 0 (full_key) | W dedup tokens, confirmed-slot gate |
| 17 | `clickhouse:scoreboard:rollup_refused:ratio24h` | `st_indexer_rollup_answer_total` (state=unavailable over all; same set as P4 "reason != ok" on 09-30, but a trusted zero no longer counts) | fraction | rollup gate refusing answers → raw scans | 0.445 | Q-R1b, mint_daily gate fixes |
| 18 | `clickhouse:scoreboard:backup_age_hours` (input `backup_success_finish_seconds`) | `clickhouse_backup_last_create_remote_finish` while `..._status == 1` (finish alone advances on failed cycles) | hours | recovery point age | absent (no backup) | P1 |
| X | `clickhouse:scoreboard:active_parts`, `max_parts_per_partition`, `memory_tracking_peak:24h`, `server_errors:increase24h{code}` | ClickHouse `/metrics` | parts, bytes, errors | P4 extras | 5,318 / 330 / 9.73 GB / 2,830 · 5,080 · 744 | W cadence, O memory |
| F | `clickhouse:scoreboard:export_age_seconds`, `window_hours`, `day_age_seconds` | st-indexerd window gauges | s, hours | trust the SQL numbers only when fresh and complete | healthy: 1,200-5,100 s / 24 / 1-2 d | — |

## App side (P4b)

**Status 2026-10-03: LIVE on prod** (st-indexerd + st-api at main 200010ba4; 31 metric families; results in `ops/P4b-app-metrics.md` §5).

Source: PR https://github.com/TrenchersAI/solana-terminal/pull/3003 (unit P4b, card `ops/P4b-app-metrics.md`). Vocabularies in `crates/st-common/src/ch_metrics.rs`; contract `docs/architecture/st-common.md` "ClickHouse app-side scoreboard"; PromQL `docs/architecture/clickhouse-observability.md` §10. Per pod; no label is ever a mint, wallet or user.

| Metric | Labels | Source file | Unit | Question it answers | Unit that will move it |
|---|---|---|---|---|---|
| `st_indexer_ch_query_duration_seconds` | `shape` (P2 ids + `other`), `lane` (interactive, background, writer, ops, ai), `outcome` (ok, timeout, server_error, client_error, cancelled) | `crates/st-indexer/src/ch_shape.rs` (`ShapedQuery`) | seconds (histogram 1 ms .. 60 s, 150 s) | How long does each family take from the caller's side, and how often does the client give up where `query_log` may show nothing? | every Q unit (Q-F1, Q-R1a/b, Q-B1, Q-C1, Q-R2), T point-lookup granularity, C units (chart_*), trades re-sort |
| `st_indexer_ch_query_rows_returned` | `shape` | `crates/st-indexer/src/ch_shape.rs` | rows (histogram 0 .. 10 M) | Rows handed back per family; with `query_log` read_rows gives rows read per row returned per family (scoreboard metric 2) | Q-F1, Q-R1a (zero-result families), Q-B1 |
| `st_indexer_ch_query_failures_total` | `shape`, `lane`, `kind` (client_timeout, server_timeout, memory_limit, too_many_queries, readonly, server_other, network, decode, client_other, cancelled) | `crates/st-indexer/src/ch_shape.rs` (`failure_kind`) | count | Which family fails and why (client timeout vs server kill vs memory vs readonly) | Q-R1b (counters_rebuild kills), trades re-sort, O memory cap |
| `st_api_ch_query_duration_seconds` | `shape`, `lane`, `outcome` | `crates/st-api/src/clickhouse_trades.rs` (`ChConfig::exec_as`) | seconds | Same, for st-api's raw-HTTP statements (wallet ledger, KOL, AI, identity, parity) | T `trader_pnl_daily` projection, Q-C1 (identity negative cache), wallet units |
| `st_api_ch_query_rows_returned` | `shape` | `crates/st-api/src/clickhouse_trades.rs` | rows (body lines) | Rows st-api reads back per family | same |
| `st_api_ch_query_failures_total` | `shape`, `lane`, `kind` | `crates/st-api/src/clickhouse_trades.rs` | count | st-api failures by kind; `client_timeout` = reqwest's 150 s gave up | same |
| `st_indexer_ch_cache_requests_total` | `cache` (search_unknown_mint, chart_probe_negative), `result` (hit, miss, stale) | `crates/st-indexer/src/search_ch.rs`, `crates/st-indexer/src/terminal/candles.rs` | count | How many ClickHouse reads each in-process negative cache saves | Q-C1 (caches in st-indexer), Q-R1a (remove chart_trades_exist) |
| `st_api_ch_cache_requests_total` | `cache` (kol_day_chunk), `result` | `crates/st-api/src/providers/kol_leaderboard.rs` | count | Does the KOL day-chunk Redis cache spare the day scans? | api_kol_* units |
| `st_indexer_candles_request_duration_seconds` | `resolution` (14 TV tokens), `source` (ring, mv, raw, mixed, none, page, quote, error) | `crates/st-indexer/src/http_server.rs` (`handle_candles`) | seconds (0.5 ms .. 60 s) | What a chart waits at each resolution and which source answered | T `candles_1m` month partitions, C units (1 h rung, open bucket, FE polling) |
| `st_indexer_candles_rows_returned` | `resolution` | `crates/st-indexer/src/http_server.rs` | bars | Bars per chart request per resolution | C units |
| `st_indexer_ch_writer_channel_fill_ratio` | — | `crates/st-indexer/src/persistence/clickhouse.rs` (`writer_loop`) | ratio 0..1 | How close is the writer channel to full (hot path `try_send` failing)? | W unit 10 (timeouts, drain, spill) |
| `st_indexer_ch_insert_rows` | `table` | `crates/st-indexer/src/persistence/clickhouse.rs` (`note_table_commit_by`) | rows per INSERT | Rows per new part per table | W unit 9 (small-table cadence), scoreboard metric 8 (new parts/day) |
| `st_indexer_ch_flushes_total` | `table`, `reason` (rows, age, barrier, shutdown, old_partition) | `crates/st-indexer/src/persistence/clickhouse.rs` | count | What triggers each table's flushes | W unit 9, W unit 10 |
| `st_indexer_ch_ingest_freshness_seconds` | `producer` (10 `WriteLane` labels) | `crates/st-indexer/src/persistence/clickhouse.rs` (`flush_rows`) | seconds (0.25 s .. 1 d) | How old a live `pulse.trades` row is when its INSERT commits | W unit 12 (Confirmed-slot gate), W unit 10 |
| `st_indexer_ch_writer_abandoned_events_total` | `kind` (trade, other) | `crates/st-indexer/src/persistence/clickhouse.rs` (`count_abandoned_events`) | events | How many writer events were queued but never written at a stop (F-162 loss path, now counted) | W unit 10 (preStop drain, never drop) |

Reused, not duplicated (documented in clickhouse-observability.md §10.3): `st_indexer_terminal_http_seconds{route}` + `_requests_total{route,status_class}` (chart / tape / token / top traders / holders / search latency), st-api `http_request_duration_seconds{method,path,status_class}` (wallet / ledger, portfolio, KOL, AI market routes), `st_indexer_candle_reads_total` / `_read_seconds` (store per read), `st_indexer_candle_api_provisional_total{source}` (open bar room vs clickhouse), `st_indexer_candle_complete_to_lag_seconds` (candle freshness), `st_indexer_candle_ring_*` (ring cache), `st_api_token_identity_cache_total` (identity cache), `st_indexer_rollup_answer_total` (rollup answers), `st_indexer_ch_inserts_total` / `st_indexer_ch_rows_total` (writer outcomes).
