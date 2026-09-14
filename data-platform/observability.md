# Observability (rev 2)

*Rev 2, 2026-09-14, updated after the independent review (`architecture-review.md` §2). This document defines what "healthy" means per plane, the metrics that measure it, and the gates each migration stage must hold for 7 days.*

*Changes after review: Postgres SLIs and T18–T20 signals (§3.6); completeness-marker and `sink_batches` ledger metrics (§3.2, §5); read-model tick monotonicity and pod ready time (§3.4); broker quota usage (§3.2); `redis-coord` removed, replaced by Kubernetes Lease plus Postgres epoch-mint metrics (§3.5); reconciliation trimmed and drills reduced to three (§5, §8); Stage 0 gates now include 0.9–0.11 and Stage 1 includes st-market (§8).*

*Evidence:*
- *Existing metric names: B §Q10.*
- *Gaps: A §11, D access notes.*
- *Pipeline SLO practice: F §6.*

---

## 1. Today's gaps

| Gap | Evidence | Consequence |
|---|---|---|
| **The EVM lane exports no metrics at all.** evm-indexer declares no ports. evm-api `/healthz` is a constant `"ok"`. `RUST_LOG` has no effect because no tracing subscriber is installed. | A §1, §11; D §4 | Lag is visible only as `behind=` log lines and per-token `/status`. The 392 M holder rows/day went unnoticed until measured by hand (D §2.3). |
| **The testing cluster (`ft-1`, `ft-2`, `ft-3`) has no Prometheus.** The ops MCP exposes only prod and staging. | D access notes | Every ft measurement is kubectl, system tables or logs. Testing cannot gate migration stages. |
| **No ClickHouse insert-latency metric.** The writer HTTP client has no explicit timeout. | B risk 6, §Q10 | Write slowness becomes drops before anyone sees it (8,696 flush errors in 7 d). |
| **Freshness measures the pipeline, not the product.** `st_indexer_ingest_lag_ms` exists, but nothing measures "newest row a user can see" per surface. Chain halts and pipeline stalls look the same. | B §Q10; F §6 | Incidents are found by users. |
| **Staging was dropped from metrics.** Logs only. | memory: staging-dropped-from-observability | Staging cannot gate either. Stage gates run on prod shadow paths and the testing cluster once it has a scrape agent. |
| **Redis failure signals are not alerted.** Output-buffer disconnects (104) and a `maxmemory` peak (1.96 G vs 1.95 G) exist only as INFO counters. | D §7 | The bus is losing subscribers silently. |
| **Provider burn is visible only at cycle end.** Helius reached 134 % of plan. | D §9 | Cost incidents are discovered too late. |
| **Postgres (Supabase) has no SLI in the platform.** Saturation on 2026-08-23 surfaced as st-api 500s; the response was an HPA cap (6 → 3), not an alert. | `k8s/frankfurt/apps/hpa.yaml:42-49`; C §1.1 | The user-axis bottleneck is invisible until users hit it. |
| **The board's Postgres epoch mint fails silently.** A failed mint leaves the term unfenced and the board publishes nothing. | B risk 15 | A fencing failure looks like a quiet board. |

---

## 2. Label contract

Every data-plane series carries:

| Label | Values | Notes |
|---|---|---|
| `chain` | registry id (`solana`, `robinhood`, …) | mandatory on every data-plane metric (Stage 1 gate) |
| `region` | registry region id (`gwc`, …) | mandatory on serving and edge metrics |
| `role` | `ingest`, `state`, `sink`, `market`, `ws`, `api` | from binary |
| `commitment` | `processed`, `confirmed`, `final` | on event and lag metrics |
| `config_version` | bundle version | as an info metric per pod (`dp_config_info`), not a label on hot series |

Cardinality rules:
- Never label by token, wallet or user.
- Per-token diagnostics go to logs, traces or ClickHouse.
- `venue` is allowed on ingest metrics; the registry bounds it.

---

## 3. SLIs and SLOs per plane

SLO windows are 28 days unless stated. "Target" values apply once the component exists (see the stage in §8). Today's values are MEASURED (D) where they exist.

### 3.1 Ingest plane

| SLI | Definition | Metric (existing / proposed) | SLO target | Today |
|---|---|---|---|---|
| **Chain head age** | now − timestamp of the newest head seen from the chain, per provider (liveness of the chain and of providers) | proposed `dp_chain_head_age_seconds{chain,provider}` | alert if > `3 × block_time + 5 s` for 1 min | not measured |
| Provider head lag | our head vs max head across providers, in heights | proposed `dp_provider_head_lag_heights{chain,provider}` | < 5 heights p99 | not measured |
| **Ingest lag** | now − block time, at canonical-event emit | existing `st_indexer_ingest_lag_ms` (Solana); proposed `dp_ingest_lag_seconds{chain,commitment}` histogram | processed p99 < 3 s (Solana), < 2 s (EVM) | Solana p50 1.57 s, p99 2.49 s (D §6.2); EVM block → CH p50 2.44 s, p99 3.54 s (D §2.6) |
| Event rate | canonical events produced per second | proposed `dp_events_produced_total{chain,kind,commitment}`; existing `st_stream_a_venue_tx_total{venue}`, `st_indexer_ingest_handler_updates_total` | anomaly: < 30 % of 7-day same-hour baseline for 10 min | Solana 491–595/s avg, 1,279/s 7 d peak |
| Dedupe drops | events dropped as duplicates, by layer and reason (`overlap`, `race`, `replay`, `epoch`) | proposed `dp_dedupe_dropped_total{chain,layer,reason}` | informational; spike alert | not measured (no registry dedupe, B §5.3) |
| Coverage gaps | heights declared missing, and gap backfill completion | proposed `dp_coverage_gap_heights_total{chain,source}`, `dp_coverage_gap_open_heights{chain}` | open gap heights = 0 within 15 min of declaration | gaps implicit (resume disabled, B §1.2) |
| Reorgs | depth of each detected fork/undo | proposed `dp_reorg_depth{chain}` histogram; `dp_height_markers_total{chain,status}` | depth p99.99 < 50 % of registry depth | Solana phantoms 11,879 / 7 d (`st_indexer_recount_phantom_rows_total`), not true depth |
| Decode failures | per venue | proposed `dp_decode_failures_total{chain,venue}`; `dp_venue_circuit_open{chain,venue}` | 0 open circuits | not measured |
| Resume outcome | per restart: `cursor`, `live_edge_refused`, `window_exceeded` | proposed `dp_resume_outcome_total{chain,outcome}` | — | kill switch pinned |
| Producer spool | bytes queued locally because the broker is slow or unavailable | proposed `dp_producer_spool_bytes{chain}` | 0 in steady state; alert > 0 for 5 min | n/a |
| **Raw spool completeness** | finalized heights present in the spool / finalized heights produced, over ranges older than 1 h | proposed `dp_raw_spool_completeness_ratio{chain}`, `dp_raw_spool_bundles_total{chain,outcome}` | ≥ 0.9999 daily | n/a |
| Provider credits burn | credits used / pro-rated plan to date | existing ops `helius_usage`; proposed `dp_provider_credits_used_ratio{provider}` (exported daily) | alert > 0.9 of pro-rated plan by day 20 | 1.344 at cycle end (D §9) |

### 3.2 Log plane

| SLI | Definition | Metric | SLO target |
|---|---|---|---|
| Produce latency | producer send → broker ack | proposed `dp_log_produce_latency_seconds{chain,topic}` histogram (librdkafka stats) | p99 ≤ 50 ms (ADR-004 gate) |
| Throttling | `ServerBusy` / throttle responses | proposed `dp_log_throttled_total{chain}` | < 0.1 % of produce requests per hour |
| **Consumer lag, in time** | now − `observed_at` of the last committed event, per group | proposed `dp_consumer_lag_seconds{chain,group}` | sink p99 < 10 s; state p99 < 1 s; edge rt p99 < 2 s |
| **Consumer status** (Burrow-style state machine, F §6) | over a sliding window of the last 10 commits: `OK` if any lag sample is 0 or decreasing; `WARNING` if offsets advance but lag never decreases; `STALLED` if the committed cursor does not move while lag grows; `STOPPED` if no commit for longer than the window span | proposed `dp_consumer_status{chain,group}` gauge (0 OK, 1 WARNING, 2 STALLED, 3 STOPPED) | ticket on WARNING for 30 min; page on STALLED or STOPPED for 5 min (sink, state) |
| Retention headroom | oldest consumer cursor age vs topic retention | proposed `dp_consumer_retention_headroom_seconds{chain,group}` | > 3 days |
| **Height completeness** | for each `HeightMarker{Confirmed}`, time until every partition has delivered its `events_per_partition[]` count to a consumer | proposed `dp_height_incomplete_seconds{chain,group}` histogram; `dp_height_incomplete_open{chain,group}` gauge | p99 < 2 s; any height incomplete > 60 s ⇒ ticket (sink and cross-token state outputs are blocked on it) |
| **Completeness mismatches** | a consumer's received count or `event_id` XOR for a complete height disagrees with the marker | proposed `dp_marker_count_mismatch_total{chain,group}`, `dp_marker_xor_mismatch_total{chain,group}` | 0; any occurrence pages (data loss or duplicate on the log path) |
| Epoch rejections | events discarded as lower-epoch **with cursor > handover cursor**, per partition | proposed `dp_epoch_rejected_total{chain,group,partition}` | 0 outside a handover window |
| **Broker quota usage** | hubs per namespace ÷ quota (Standard 10; Premium 100 per PU); partitions ÷ quota (Standard 32 per hub; Premium 200 per PU at namespace); TUs/PUs in use | proposed `dp_broker_hubs_ratio{namespace}`, `dp_broker_partitions_ratio{namespace}`, `dp_broker_capacity_units{namespace}` (exported from Azure Monitor / ARM) | < 0.8 (T6) |
| Per-partition throttling | throttled produce requests per partition; producer spool bytes attributable to one partition | proposed `dp_log_partition_throttled_total{chain,partition}`, `dp_producer_spool_partition_bytes{chain,partition}` | 0; T20 signal |

### 3.3 State and real-time plane

| SLI | Definition | Metric | SLO target | Today |
|---|---|---|---|---|
| State apply lag | now − block time of the last applied event | proposed `dp_state_apply_lag_seconds{chain}` | p99 < 1 s beyond ingest lag | fold inside the indexer; not separable |
| Checkpoint age | now − last successful checkpoint | proposed `dp_state_checkpoint_age_seconds{chain}`; `dp_state_checkpoint_verify_failures_total` | < 120 s | Redis snapshot every 1 s; flush failures 76 k / 7 d in the prior review |
| Cards and RSS | live cards; memory | existing `st_indexer_card_count`, `st_indexer_memory_current_bytes`; generalise with `chain` | RSS < 60 % of node (ADR-011 trigger) | 857,558 cards, 14.1 GB (D §6.2) |
| Board plane bytes | bytes published per second | existing `st_indexer_board_tick_bytes_total` | informational (capacity) | 54 KB/s |
| Publish lag | fold → bus publish | existing `st_indexer_publish_lag_ms` | p99 < 700 ms | p99 620 ms |
| Board fallback windows | term windows published unfenced or suppressed | existing `st_indexer_board_fallback_term_windows_total` | 0 | hidden Postgres-epoch coupling (B risk 15) |
| Redis memory headroom | `used_memory / maxmemory` (`redis-rt` is the only Redis role in the target) | redis_exporter memory used/max, label `role=rt` | < 0.6 (after Stage 3 snapshot removal); interim Stage 0 gate uses the raised 2.9 GB `maxmemory` | 1.46 G used, peak 1.96 G of 1.95 G (D §7) |
| Redis limit invariant | container memory limit ÷ `maxmemory` | redis_exporter + kube-state-metrics (existing `RedisLimitMaxmemoryDrift` alert) | ≥ 1.7 (RDB-fork copy-on-write must never trip the OOM killer; `k8s/frankfurt/data/redis.yaml`) | 3584 Mi ÷ 2000 MB = 1.79 |
| Output-buffer disconnects | INFO `client_output_buffer_limit_disconnections` (confirm the exporter's metric name) | redis_exporter | 0 per day | 104 lifetime |
| Push drops | bounded push-consumer drops by channel | proposed `redis_push_dropped_total{service,channel}` | informational; spike alert | unbounded buffers today |
| **WS delivery lag** | now − frame source timestamp at session send | existing `ws_pulse_age_seconds`, `ws_event_loop_lagged_total`; proposed `dp_ws_delivery_lag_seconds{chain,region,plane}` | p99 < 1 s at home, < 1.5 s at edge | — |
| WS sessions, egress | per region | existing `ws_active_connections`, `ws_egress_bytes_total` | egress per session ≤ 18 KB/s (rev-5 target) | 34 sessions, ~100 KB/s/session (D §8) |

### 3.4 Serving and query plane

| SLI | Definition | Metric | SLO target |
|---|---|---|---|
| **Serving freshness** (the product SLI) | now − event time of the newest item visible on a surface, per surface (`board`, `terminal_trades`, `candles_live`, `candles_history`, `search`), sampled by an in-process synthetic reader | proposed `dp_serving_freshness_seconds{chain,region,surface}` | board and live candles p99 < 3 s; history candles p99 < 15 s; search < 30 s. **Always shown next to `dp_chain_head_age_seconds`**, so "chain halted" is not read as "pipeline stalled" (F §6) |
| Read-model staleness | now − timestamp of the last applied `(epoch, tick)` in st-market | proposed `dp_read_model_staleness_seconds{chain,region}`; `dp_read_model_resync_total{reason}`; `dp_read_model_digest_mismatch_total` | p99 < 1 s at home, < 2 s at edge |
| **Monotonic reads** | responses served with an `X-Tick` older than one already served to the same client id (sticky routing) or rejected for being older | proposed `dp_read_model_tick_regression_total{chain,region}`, `dp_read_model_tick_rejected_total{chain,region}` | regressions = 0 |
| **Pod ready time** | st-market pod start → ready with all served chains' read models loaded | proposed `dp_market_pod_ready_seconds{chain_pool}` histogram; `dp_read_model_bytes{chain}` vs registry `read_model_budget_bytes` | ready p99 ≤ 30 s (Stage 1.7 gate at today's Solana size); read model ≤ budget |
| Snapshot bootstrap | bytes and source (`blob_checkpoint` / `state_rpc`) per bootstrap | proposed `dp_read_model_bootstrap_bytes_total{chain,source}` | Blob source after Stage 3; informational for cross-region cost |
| Route latency | p95 / p99 per route template | existing `http_request_duration_seconds` (st-api); new equivalent on st-market with `route`, `chain` | board < 100 ms p95; terminal open < 300 ms p95; candles < 300 ms p95; search < 200 ms p95 |
| Load shed | requests shed, by reason | proposed `http_shed_total{service,route,reason}` | < 0.1 % |
| **ClickHouse timeouts rate** | query timeouts / SELECTs per ClickHouse user | exporter over `system.query_log` → proposed `ch_queries_total{user,outcome}`, `ch_query_duration_seconds{user}` | timeouts < 0.1 % per user (ADR-012 trigger) | 0.23 % (2,476 / 1.08 M per day, D §6.3) — **fired** |
| ClickHouse read cost | rows and bytes read per query, per user | same exporter: `ch_read_rows_total{user}`, `ch_read_bytes_total{user}` | per-route budget (e.g. ≤ 1 M rows for public routes) |
| ClickHouse memory kills | code 241 per user | `ch_queries_total{outcome="memory_limit"}` | 0 on the `sink` user |
| Insert latency | sink batch insert duration | proposed `dp_sink_insert_duration_seconds{chain,table}` | p99 < 2 s |
| Sink lag | now − event time of the newest confirmed row committed | proposed `dp_sink_lag_seconds{chain,table}`; existing `st_indexer_ch_last_insert_timestamp_seconds{table}` | p99 < 10 s |
| Replication delay | per replica | `system.replicas.absolute_delay` exported | < 5 s |
| Parts pressure | max active parts per partition / `parts_to_throw_insert` | `ch_parts_ratio{table}` | < 0.5 |
| Paid RPC on public paths | provider calls triggered by user requests | proposed `dp_request_rpc_calls_total{route,provider}` | 0 uncached (ADR-008) |

### 3.5 Money and coordination (touch-points only)

There is no `redis-coord` in the target. Leadership is a Kubernetes `Lease` per singleton (`ingest-{chain}`, `state-{chain}`, st-api writers); the fencing epoch is minted from a Postgres sequence at acquisition; `botcmd` is a Postgres queue; money rate limits degrade to an in-process limiter on Redis error (ADR-002 after review).

| SLI | Metric | Target |
|---|---|---|
| Money guard refusals | proposed `money_guard_refused_total{guard,reason}` | alert on any refusal not explained by a Postgres incident |
| Lease holder and renewals | proposed `dp_lease_holder_info{component,chain,pod}`, `dp_lease_renew_failures_total{component,chain}`, `dp_lease_transitions_total{component,chain}` | transitions only on deploy or failover; renew failures ticket |
| **Epoch mint** | proposed `dp_epoch_mint_total{component,chain,outcome}` (`ok`, `timeout`, `error`); `dp_lease_epoch{component,chain}` | **any mint failure pages**: a component without a minted epoch must refuse to publish (replaces today's silent unfenced board, B risk 15) |
| Local limiter fallback | proposed `rate_limit_local_fallback_total{service,group}` | informational; ticket if sustained > 10 min |
| Bot control queue (Postgres) | proposed `botcmd_queue_depth`, `botcmd_claim_lag_seconds`, `botcmd_dead_letter_total` (Stage 3); existing `botd_control_consume_lag_seconds` until then | claim lag p99 < 1 s; dead letters 0 |

### 3.6 Postgres (Supabase) and user-axis triggers

| SLI | Definition | Metric | SLO / trigger | Today |
|---|---|---|---|---|
| **Postgres CPU** | compute utilisation of the Supabase primary | Supabase metrics endpoint scraped into Prometheus (proposed `pg_cpu_ratio`) | T18: > 0.6 for 1 h ⇒ ticket | TO MEASURE (Micro saturated under a 6-replica spike, 2026-08-23) |
| IO wait | share of CPU in IO wait | proposed `pg_iowait_ratio` | informational; correlate with T18 | TO MEASURE |
| **Pooler wait p99** | Supavisor client wait before a server connection | proposed `pg_pooler_client_wait_seconds` histogram | T18: p99 > 50 ms ⇒ ticket | TO MEASURE |
| Top statement mean time | `pg_stat_statements` top 20 by `total_exec_time`, sampled every 5 min (exporter) | proposed `pg_statement_mean_seconds{queryid}` (bounded to top 20), `pg_db_time_seconds_total` | FREE_BALANCE share < 20 % of DB time after the index fix | FREE_BALANCE ≈ 47 % of DB time (memory) |
| **st-api auth lookup latency** | `require_auth` Postgres check duration, and session-cache hit ratio | proposed `st_api_auth_lookup_seconds` histogram, `st_api_session_cache_hit_ratio` | p99 < 20 ms; cache hit ≥ 95 % after Stage 0.9 | every authenticated request hits Postgres (C §1.1) |
| PG-saturation 5xx | 5xx on PG-backed routes with a DB timeout cause | existing `http_request_duration_seconds` + proposed `http_errors_total{route,cause="db"}` | T18: burst ⇒ ticket (page if user-visible fast-burn) | incident 2026-08-23 |
| **Interest-driven provider load** (T19) | wanted-set size vs cap; stream-B mints vs `HOLDER_STREAM_MAX_MINTS` (800); RPC credits attributable to user requests | proposed `dp_interest_set_size{chain}`, `dp_interest_set_cap{chain}`, `dp_stream_b_mints{chain}`, `dp_request_rpc_credits_total{chain,route}` | > 80 % of cap for 1 h, or user-read credits > 25 % of daily credits ⇒ ticket | Robinhood wanted set 569 of 500 + budget (D §3); stream B cap 800 (B §1.3) |
| **Hot key** (T20) | share of a chain's events from one token over 10 min | proposed `dp_hot_key_share{chain}` (max over tokens, computed in-adapter; token id only in logs) | > 0.2 for 10 min ⇒ ticket with salting action | not measured |

---

## 4. Tracing across the log

Messaging semantic conventions are still Development status (F §6), so this is pragmatic, not dogmatic:

1. **Sampling happens at the adapter.** For 1 in N heights per chain (default N = 1,000 slots or 10,000 EVM blocks), the adapter starts a trace. It stores the W3C `traceparent` in the event header (Kafka record header) of every event from that height, plus the marker.
2. **Consumers** (state, sink, bots, edge) create a CONSUMER span with a **span link** to the producer context. They never make the producer span the parent, because batches mix heights.
3. **Span attributes** are `chain`, `height`, `commitment`, `consumer_group`, and `batch_size` for sink batches.
4. **End-to-end latency for sampled heights:** provider receipt → emit → broker ack → state apply → bus publish → ws send, and emit → sink commit → first visible in a st-market history response.
5. **Backend:** the existing Tempo (memory: distributed-tracing-tempo, 100 % sampling today for request traces). Log-plane traces use the adapter sampling above so volume stays bounded.

---

## 5. Reconciliation jobs as observability

Jobs and schedules are in `reliability-and-failure-model.md` §11. Each exports:
- `dp_reconcile_ranges_checked_total{chain,pair}`
- `dp_reconcile_mismatch_total{chain,pair}`
- `dp_reconcile_last_success_timestamp{chain,pair}`

**Before multi-chain, only two pairs run** (review adjudication): `log_ch` and `state_ch`. `spool_log`, `provider_provider`, `finalized_recount` and `testing_vs_prod` are added later: at high scale, or when a consumer depends on them (standby home, tenant seeding).

**`log_ch` uses the `sink_batches` ledger, not scans.** The sink writes one ledger row per committed batch: chain, cursor range (a complete-height boundary), per-kind counts and `event_id_xor`. Reconciliation compares ledger rows with the `HeightMarker{Confirmed}` counts and XORs over the same heights. No job scans fact partitions to prove presence, so neither the restart probe nor the hourly check reads ~20 M-row day partitions.

Ledger metrics: proposed `dp_sink_batches_total{chain,outcome}` (`committed`, `pending`, `rebuilt`), `dp_sink_ledger_gap_heights{chain}`, `dp_rollup_rebuilds_total{chain,table,reason}` (`replay`, `redrive`, `decoder_version`, `deep_correction`).

Alert when there has been no successful run for 3 × schedule, or any unexplained mismatch persists across 2 consecutive runs.

---

## 6. Alert routing

| Class | Examples | Route |
|---|---|---|
| **Page** (user-visible now, or data at risk) | serving freshness SLO fast-burn (2 % of budget in 1 h); sink or state consumer `STALLED`/`STOPPED` > 5 min; producer spool > 50 % capacity; ClickHouse cluster down or Keeper quorum lost; epoch mint failure or lease held by no pod > 1 min; marker count/XOR mismatch; Postgres saturation fast-burn (5xx on PG-backed routes); deep reorg contradiction; venue circuit open on a top-5 venue; money guard refusals outside failover; raw-spool completeness < 0.99 with the provider window closing | on-call voice/Slack pager (existing GlitchTip → Linear + Slack bridge; memory: alert-linear-bridge) |
| **Ticket** (degradation, capacity, correctness drift) | slow-burn SLO; consumer `WARNING`; decode failures without an open circuit; reconciliation mismatch; dedupe spikes; checkpoint age; ClickHouse read timeouts > 0.1 %; Redis headroom and limit invariant; height incomplete > 60 s; broker quota > 0.8; read-model tick regressions; **all ADR-012 scaling triggers (T1–T20, including T18 Postgres, T19 interest load, T20 hot key)** | Linear ticket to the platform owner, infra Slack channel |
| **Info** | deploy markers, config version changes, lease handovers, provider rotation | dashboards and annotations only |

Rules:
- Every page links a runbook id from `reliability-and-failure-model.md` §10.
- **Drills now: three only** (ClickHouse restore, `redis-rt` loss, ingest leader failover). Other runbook drills are scheduled at high scale.
- Trigger alerts never page.
- Alerts are generated per chain from the registry, so a new chain has alerts on day one.

---

## 7. Dashboards generated from the registry

A generator reads `chains.toml` and `regions.toml` (ADR-016) and emits Grafana dashboards (sidecar ConfigMap label `grafana_dashboard=1`; memory: grafana-node-dashboards):

| Dashboard | Scope | Panels |
|---|---|---|
| **Chain overview** (one per chain) | chain | head age by provider; ingest lag; event rate by kind vs baseline; dedupe; reorg depth; coverage gaps; spool completeness; consumer lag and status per group; state apply lag, cards, RSS; sink lag and insert p99; serving freshness per surface and region; provider credits |
| Platform | all chains | the same SLIs as a chain × SLI heatmap; broker PUs/TUs, hub and partition quota usage, per-partition throttling, retention headroom; height completeness; ClickHouse per-user timeouts, read cost, parts, replication delay; `redis-rt` headroom, limit invariant and disconnects; lease holders and epoch mints |
| Postgres | home | CPU, IO wait, pooler wait p99, top statements, auth lookup latency and session-cache hit ratio, PG-saturation 5xx, new-table row rates (`scaling-and-capacity-model.md` §4.4) |
| Region | region | ws sessions and egress per session; read-model staleness, tick regressions, pod ready time; route latency; shed; cross-region consumer lag and bootstrap bytes |
| Migration stage gates | stage | the §8 gate metrics with 7-day pass/fail |
| Cost | all | provider credits vs plan; broker PU-hours; Blob GB and operations; ClickHouse disk; egress GB |

---

## 8. Gates per migration stage

A stage is complete when every gate holds for **7 consecutive days**, measured in production (or in the testing cluster where noted), with the stage's alerts inert.

| Stage | Gate (all must hold 7 days) |
|---|---|
| **0 Safety floor & convergence** | **0.11 first:** the testing cluster has a Prometheus scrape agent feeding the ops Prometheus (no testing-cluster gate below can be evaluated without it). **0.1** a ClickHouse backup to a separate storage account restored into scratch with row-count parity (drill logged); system-log TTLs applied on every ClickHouse. **0.3** ClickHouse timeouts < 0.1 % per user. **0.2** Redis: aggregate `bots:events` publish = 0 msg/s; every Redis client has response timeouts; container limit 5 Gi with `maxmemory` 2.9 GB (limit ÷ maxmemory ≥ 1.7) and no `maxmemory` hit (peak used/max < 0.8, since today's 1.96 GB peak is 0.68 of 2.9 GB; the < 0.6 headroom target applies after Stage 3 removes the snapshot); zero output-buffer disconnects; **no AOF gate** (AOF deferred). **0.5** EVM lane exports metrics (ingest lag, walk lag, insert duration, RPC errors by method). **0.6** `ST__SERVER__ENVIRONMENT` set and verified on every service. **0.4** robinhood reconciled onto `main` with the migration-collision CI guard green. **0.9** Postgres SLIs (§3.6) live; st-api session/auth cache hit ≥ 95 %; T18 not firing for 7 d after the Supabase compute step. **0.10** Alpenglow / 200 ms-slot readiness: the Solana adapter runs on a testnet or devnet cluster with Alpenglow active with ingest lag and commitment tiers correct, and no hard-coded 400 ms slot or vote-transaction assumptions remain (checked by test) |
| **1 Abstraction in-process + st-market** | `chain` label on 100 % of data-plane series; canonical events emitted in-process on both lanes with `dp_events_produced_total` parity against ClickHouse confirmed rows per height range = 100 %; completeness markers emitted (`events_per_partition`, `event_id_xor`) with mismatch = 0; dedupe metrics live; an induced reconnect produces zero over-counts (state vs confirmed facts reconciliation = 0); finality markers flowing with a reorg histogram per chain; resume by cursor re-enabled with `dp_resume_outcome_total` showing no `live_edge_refused` loops. **1.7 st-market** (fed by indexer snapshot RPC + existing Redis bus): indexer deploys show zero 5xx on market routes; pod ready p99 ≤ 30 s at today's Solana size; `dp_read_model_tick_regression_total` = 0; read-model staleness p99 < 1 s; read model ≤ `read_model_budget_bytes` |
| **2a Raw spool** | best-effort tap live for stream A, stream B and oracle frames with manifest (Blob index) and gap records; re-decode of a 24 h range reproduces the identical `event_id` set where enrichment events are logged; Blob cost matches the capacity model ± 50 %. (The 0.9999 completeness SLO and automated gap-fill are deferred to high scale.) |
| **2b Log bake-off (Standard vs Premium) + dual-emit** | produce p99 ≤ 50 ms and consume lag p99 ≤ 250 ms at 5× peak (synthetic) **for both tiers**, including the bot lane p99 (≤ 25 ms or the direct in-region lane is built); zero loss in broker failover and producer-kill drills; spool drain tested; consumer status machine live; `dp_height_incomplete_seconds` p99 < 2 s; broker quota ratio < 0.8; the testing tenant consumes the log instead of the tee |
| **2c st-sink cutover** | `log_ch` reconciliation via the `sink_batches` ledger: 0 unexplained mismatches; sink lag p99 < 10 s; ClickHouse stopped 30 min → 0 lost rows after catch-up; every non-live insert (replay beyond the dedup window, redrive, `decoder_version` bump) recorded in `dp_rollup_rebuilds_total`; direct writer disabled (not merely unused) |
| **2d Testing tenants on log/spool** | tenant trades/day parity with prod ≤ 0.1 %; tee has no consumers |
| **3 Split monolith; Redis = rt only** | deploys of ingest and state each show zero 5xx on market routes; `state_ch` reconciliation 0 mismatches; state failover ≤ 15 s in drill with digest equality at complete-height boundaries; **`redis-rt` wipe drill** converges ≤ 60 s; **ingest leader failover drill** (Kubernetes Lease) with epoch minted from Postgres and 0 lost or duplicated events; epoch mint failure causes refuse-to-publish (tested); `botcmd` on Postgres with claim lag p99 < 1 s; `registry:snapshot` and `registry:ledger` absent from Redis |
| **4 Storage HA** | replication delay < 5 s; reads continue with one replica stopped; Keeper-loss drill (tables read-only, sink lags, recovers); **ClickHouse restore drill** ≤ RTO; history route p95 within SLO on the read replica |
| **5 Additional chains** | a new chain's dashboards, alerts and `log_ch`/`state_ch` reconciliation exist from registry generation on day one; its onboarding diff touches only `chains.toml`, decoders and generated manifests; broker quota ratio < 0.8 after adding its topics; per-chain SLOs hold; no regression on existing chains' SLIs |
| **6 Regions** | edge kit on the testing cluster: rt consumer lag p99 < 2 s, read-model digest parity, tick monotonicity, pod ready ≤ 30 s from the Blob checkpoint, synthetic RTT; evacuation drill; per-region egress per session ≤ 18 KB/s; cross-region bytes (rt 0.4–1.2 MB/s per class-A chain + bootstrap bytes) within the model ± 50 %; edge st-api auth served from the regional session cache (auth-miss rate < 5 %) |
