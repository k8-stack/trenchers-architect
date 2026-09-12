# Observability

*The platform's strongest layer today is its Solana observability (222 `st_indexer_*` series, a rev-5 per-hop trace, Loki/Tempo/GlitchTip, an alert→Linear bridge). The two gaps are absolute: the EVM lane exports **nothing**, and the testing cluster scrapes **nothing**. This document defines what each new plane must export before it carries production traffic, keyed by `chain` so that "add a chain" adds its dashboards by template.*

---

## 1. Rules

1. **Every series carries `chain`** (and `region` once there is more than one). A dashboard row is a template over the registry; a new chain appears in every dashboard on deploy.
2. **No plane carries production traffic without its metrics, its parity check and its alert rule** in the same PR (the repo's documentation discipline extended to observability).
3. **Freshness is measured at the boundary users feel** (frame age at the relay, `X-Data-Age-Ms` at serve), not only at the source.
4. **Every drop is a counter with a reason label**; a silent drop is a bug.
5. **Parity audits are metrics** (J1, J7 recalibrated, log↔ClickHouse, board shadow), so correctness regressions page before users notice.

## 2. Metrics by plane

| Plane | Metrics (all `{chain}`; `{region}` where applicable) | Alert |
|---|---|---|
| Adapter | `adapter_ring_bytes`, `adapter_ring_pressure_ratio`, `adapter_events_total{venue,body}`, `adapter_dedupe_dropped_total{cause}`, `adapter_relanded_total`, `height_status_total{status}`, `gate_unknown_heights`, `coverage_gap_total`, `producer_epoch`, `adapter_head_lag_heights`, `adapter_walk_behind_blocks` (EVM), `adapter_undo_ranges_total` (EVM), `adapter_provider_active{provider}`, `adapter_provider_errors_total{provider,kind}`, `provider_credits_total{lane}` | ring > 80 %; any coverage gap; `UNKNOWN` > 60 s; epoch change; head lag > 30 s; provider switch |
| Log | per-stream bytes/s, messages/s, disk %, `jetstream_consumer_pending{consumer}`, `consumer_ack_pending`, `consumer_redelivered_total`, produce p99, Raft leader changes | consumer lag: bots > 2 s, sink > 60 s, builder > 1 s; disk > 60 %; redeliveries rising; leader churn |
| SlotGate (every consumer) | `gate_buffered_events`, `gate_tail_heights`, `gate_released_total{mode}`, `gate_discarded_total`, `gate_tail_overflow_total` | tail overflow |
| Sink | rows/s per table, batch size, insert p99, dedup hits, R12 probe drops, DLQ count, commit age, `settled_height` | DLQ > 0; commit age > 60 s; insert p99 > 2 s |
| ClickHouse | parts per partition vs `parts_to_throw_insert`, merge CPU, disk %, cache hit ratio (`blob_cached`), backup age, replication delay (with replica), query p95 by workload class, killed queries by user | parts > 50 % of throw; merge CPU > 60 % 6 h; disk > 70 %; backup age > 26 h; killed queries by `serve` > 0.1 % |
| State builder | apply lag (block time → applied) p50/p99, cards, evictions on `DEAD`, provisional card count, checkpoint age, standby lag, RSS vs limit, `board_tick`/`board_epoch`, tick window p95 (100 ms target) | apply lag p99 > 1 s; checkpoint age > 120 s; standby lag > 10 s; RSS > 70 % |
| Redis leaf | `redis_push_dropped_total{consumer}`, client output buffer bytes, `pubsub_channels`, memory vs `maxmemory` (invariant `≤ limit/1.7`), AOF status | drops > 0 sustained; memory > 80 %; AOF off where a stream/ledger lives |
| Relays | sessions per pod, fan-out CPU share, `ws_event_loop_lagged_total`, `ws_frames_dropped_total{reason}`, egress bytes by plane and chain, `ws_pulse_age_seconds`, `ws_pulse_state`, time-to-first-frame | lagged > 0; fan-out CPU > 30 %; STALE > 5 s; egress budget |
| Serve / API | request rate, p95 by route and chain, 5xx by reason, `X-Data-Age-Ms` histogram, cache hit ratio, chproxy per-user rejects | age p95 > 1 s; 5xx > 0.5 %; rejects rising |
| Correctness parity | log events vs fact rows per height; sampled card counters vs fact folds; `DEAD` count vs provider slot statuses; J7 recalibrated; board shadow mismatch | divergence > 0.01 % |
| Money (out of scope here, listed for completeness) | intents by state, non-terminal age, resolver outcomes | non-terminal > 5 min |
| Cost | provider credits by lane and chain (exists for Helius), log disk growth, egress by plane/region, cold-tier operations | plan > 90 % by day 20 |

## 3. Freshness SLOs (per chain)

| Signal | Target | Where measured |
|---|---|---|
| provider → adapter (ingest lag) | p50 < 2 s, p99 < 4 s (today p50 1.55 s / p99 2.48 s) | adapter |
| adapter → log produce | p99 < 20 ms | adapter |
| log → builder apply | p99 < 1 s | builder |
| builder → relay → client (board age) | p95 < 1 s | relay `ws_pulse_age_seconds`; client `diag` |
| log → ClickHouse settled | p95 < 5 s | sink `settled_height` vs head |
| terminal snapshot age | p95 < 1 s | serve `X-Data-Age-Ms` |
| history query | p95 < 500 ms | chproxy |

## 4. Tracing and logs

- Tempo is live with server spans and a service map; extend `traceparent` through the log (message header) so a trade's path adapter → sink → ClickHouse and adapter → builder → relay is one trace at a sampled rate; the rev-5 `diag` frame keeps the per-hop client view.
- Loki labels gain `chain` and `region`; the EVM lane's `println!` becomes `tracing` with the shared subscriber (its image-push counters are invisible today because no subscriber is installed).
- GlitchTip remains the alert source of truth; per-chain fingerprints so one chain's flood does not mask another's.

## 5. Dashboards

One dashboard per plane, templated by `chain` (and `region`), generated from the registry; a per-chain "chain health" row: provider active, head lag, ring pressure, log lag per consumer, settled lag, board age, DLQ, credits. The Grafana sidecar-ConfigMap pattern already used for node dashboards is the mechanism.

## 6. The testing cluster

Testing has no Prometheus, no Loki, no alerts by design (cost). Minimum for a tenant that runs a new chain: a `kube-prometheus-stack`-free scrape (a single Prometheus agent shipping to the production stack with `env=testing` labels and no alerting), so the same dashboards work and parity audits run on the tenant before promotion. This is small and it is the difference between "the lane has been soaking for a week" and "nobody knows".

## 7. What must exist before each migration stage (gates)

| Stage (`migration-plan.md`) | Observability gate |
|---|---|
| 1 abstraction | adapter metrics for both lanes incl. EVM; `chain` on every series |
| 2 durable boundary | log metrics + consumer lag alerts + log↔ClickHouse parity |
| 3 Redis demotion | `redis_push_dropped_total`; checkpoint age; builder standby lag |
| 4 scalable processing | board shadow parity; apply lag per builder |
| 5 distributed storage | replication delay; backup age; chproxy per-user metrics; workload class p95s |
| 6 regions | per-region freshness SLOs; mirror lag; relay STALE ratio |
| 7 chains | templated dashboards render for the new chain with no edit |
