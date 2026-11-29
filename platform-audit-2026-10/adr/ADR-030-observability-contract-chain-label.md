# ADR-030: Observability contract (doc 13 Part 7, verbatim) and the chain label on every metric and alert

**Status:** Proposed (audit 2026-10; accepted when the owner signs)  
**Date:** 2026-10-30  
**Stream:** platform audit 2026-10, document 17 (`../17-target-architecture-roadmap.md`)  
**Supersedes:** nothing; new for this package  
**Relates to:** ADR-018, ADR-023, ADR-032, ADR-020; doc 13 Part 7; PA-13-19, FM-SO-09; rev-2 `observability.md`  
**Rev-2 position:** New. Adopts doc 13 Part 7 unchanged as the baseline for every stage in the target; relates to rev-2 observability.md (kept as background).

## Context
- Five independent counts of rows committed to `pulse.trades` agree within 0.30% at the commit end, and provider frames to lane-routed txs within 0.16%: the ends close; the middle does not (doc 13 summary 1).
- 15.3% of `pulse.trades` (9.42 M rows) bypasses `writer_sent` (side-pool early return and RPC pool-poll direct send): the funnel's -16% is a metric bug (PA-13-02).
- About 18.7 M PumpSwap fills (45% of parses) and about 6.6 M other fills have no recorded reason (PA-13-03).
- No `chain` label anywhere in Prometheus; alerts cannot be attributed to a chain (PA-13-01, FM-SO-09).
- No `persisted` hop in the realtime ledger; the browser leg is 4.8% sampled; no producer-side command counter; no per-channel publish counter (PA-13-08, -10, -12, -13).
- Tempo is down (4,129 restarts); traces go nowhere (PA-01-06).

## Decision
1. Adopt doc 13 Part 7 verbatim: labels `chain`, `adapter`, `plane`, `stage`, `reason`, `lane` as closed sets; counters `ev_in_total`, `ev_out_total`, `ev_rejected_total{reason}`, `ev_dup_total{where}`, `ev_lost_total{reason}`, gauge `ev_inflight`, info gauge `ev_unit_ratio_info`; pre-initialised to 0 for every label set at boot.
2. Invariant per (chain, plane, stage), checked by a recording rule: `increase(ev_in) = increase(ev_out) + increase(ev_rejected) + increase(ev_dup) + increase(ev_lost) + delta(ev_inflight)` within a stated tolerance.
3. Rules: `ev_out` increments at the same code point for every lane (no early return may skip it); `commit` counted from the store's reply (CH `written_rows`, Postgres `rows_affected`), not at buffer accept; every `reason` is a closed enum; fan-out counts messages and `ev_fanout_recipients_total` counts PUBLISH replies; counters come from the registry, not hand-written text.
4. Histograms `ev_stage_latency_seconds`, `ev_e2e_latency_seconds{from}`, `ev_batch_events`.
5. Ids and envelopes: every event carries `(chain, block_ref, tx_id, event_index)` with a versioned `event_index` registry; every delivered frame carries `(chain, stream, epoch, seq)` (ADR-032); per-block dual-entry ledger for every plane (`ledger_block`); producer-side command counter and consumer-side apply counter with the same `action` label.
6. Adapter requirements (7.6): `adapter_connected`, `adapter_last_block`, `adapter_reconnects_total`, `adapter_replay_requests_total{kind}`, `adapter_expected_blocks_total`/`adapter_received_blocks_total`, the provider's own claim, unit conversion and identity as info gauges, an `rpc_sample_reconcile` job at 1 in N blocks, rows tagged `chain`, `adapter`, `lane`, fail closed on unknown chain.
7. Traces: a 1-in-10,000 hash-sampled trace written to Loki or ClickHouse because Tempo is not usable.
8. Alerts enabled: stage conservation (> 0.1% for 30 min), unlabelled loss (`reason=other` > 0.5%), seq holes by class, delivery coverage, command conservation, ledger offset.
9. Start with the trade plane `parse -> registry -> write -> commit`, then signal, delivery, command planes.

## Alternatives considered
- Per-entity metric labels (mint, user, wallet): cardinality explosion; per-entity questions go to ledgers and traces.
- Fix Tempo and rely on distributed tracing: not usable today and not sufficient for loss accounting.
- Only a chain label, no conservation rule: leaves loss unstated.

## Consequences
- Positive: loss becomes a stated number per stage and chain; every later gate in this plan has an instrument.
- Positive: 59,077 series today; the contract adds label sets bounded by <= 8 chains.
- Negative: touches many code paths; wrong placement of `ev_out` makes alerts lie.
- Negative: pod churn multiplies series (17 pods in 72 h); counter resets bound error to <= 0.19% lost tails.

## Invariants at risk
- Metrics-only, but the invariant `in = out + rejected + dup + lost + dInflight` is only true if every lane increments `ev_out` at the same code point; a wrong placement makes the alert lie.
- Cardinality: labels are closed sets (<= 8 chains); a mint/user/wallet label would break Prometheus.

## Rollback
- Counters are additive and recording rules can be removed; no behaviour change.

## How to validate safely in production
- Shadow the recording rules for 7 days against the slot ledger and `part_log`; the +6.8% committed-over-expected offset must be explained, not masked.
- Code-level test: one increment per `try_send` success on every lane.

## Evidence
- PA-13-01..08, PA-13-10..13, PA-13-19, PA-01-06, FM-SO-09, FM-RM-05, FM-WS-04; doc 13 Part 7 (7.1-7.7).

## Acceptance criteria
- Conservation alert silent on the trade, signal and delivery planes for 14 days; the 18.7 M PumpSwap parses have reasons.
- Every new series has `chain`; alerts have `chain`; dashboards filter by chain.
- `ev_out` has exactly one increment per `try_send` success (unit test on every lane).
- A synthetic loss (drop one frame class in the lab) trips the relevant alert within the stated window.
- Hash-sampled traces available in Loki/ClickHouse for the trade plane.

## Revisit when
- Series count exceeds 150 k or scrape cost becomes material.
- A third chain family changes the `plane` set.
- Tempo is restored and sampling policy is revisited.
