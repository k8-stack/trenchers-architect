# ADR-019: No broker until a named trigger fires; shadow-first if one is built

**Status:** Proposed (audit 2026-10; accepted when the owner signs)  
**Date:** 2026-10-30  
**Stream:** platform audit 2026-10, document 17 (`../17-target-architecture-roadmap.md`)  
**Supersedes:** nothing; defers ADR-004 (not reversed)  
**Relates to:** ADR-018, ADR-031, ADR-004; doc 06 section 9 option 7; doc 15 PA-15-03, PA-15-11  
**Rev-2 position:** Defers. ADR-004 chose a Kafka-protocol broker (Event Hubs Standard/Premium by bake-off, Redpanda fallback). This ADR keeps that choice as the preferred design if a broker is ever built, but removes it from the near-term plan; the quotas and prices in ADR-004 have not been re-verified since 2026-09-14.

## Context
- Measured load gives no throughput reason: Redis 8.9 k commands/s, 27.8 MB/s in, main thread 16.5% of one core, 78 pub/sub clients, 0 reconnects in 7 d; ws-server 0.15-0.18 core per pod; indexer 2.52 of 7 cores (docs 05, 06, 08).
- Every pub/sub consumer already tolerates loss and repairs from `seq`/keyframes/resync; the money and security consumers are the ones that assume more than pub/sub gives, and those move to Postgres (ADR-021), not to a broker.
- The measured failure is restart/catch-up shaped; the 269 s freeze is a ClickHouse DDL coupling that a log does not remove better than a decoupled writer does (PA-15-09).
- Cost: Event Hubs Standard adds $725-935/month, Premium $1,550-1,660, plus $440 with a ClickHouse replica and Keeper (Modelled, list-price assumptions A-1..A-9); 25-57% of the $2.9k run-rate.
- Unverified sizing: 7 days at 1.32 MB/s = 798 GB retention versus Standard's per-TU storage allowance; 10-hub quota (2 chains per namespace at 4 topics each); broker hop latency has never been measured here (PA-15-11).
- Robinhood's provider is already a complete block-addressed replay source (doc 11 B4), so a log buys the EVM lane less than the Solana lane.

## Decision
1. Do not introduce a broker, NATS, Kafka/Strimzi or Redpanda in Phases 0-3 unless T-det, T-chain or T-pub fires.
2. T-pub: Redis input > 70 MB/s sustained or broadcast lag drops > 1 M/day: the first response is the publication stage (B5), not a broker.
3. T-det: E9 passes (>= 99.99% digests identical) **and** a product requirement for replay (backfill tenants, a second independent state consumer, RPO below the batch age): build C1-C4 (adapter-side event identity, spool tap, log produce in shadow, `st-sink` to scratch tables), not C5 (state out of process).
4. T-chain: >= 4 chains, any chain > 50% of Solana's rate, or a cross-chain incident: I2 for that chain; re-run the broker bake-off only if T-det also holds.
5. If a broker is built: produce in **shadow** first (C1-C3), reconcile produced events with funnel `stored` and ClickHouse inserts hourly, drill a broker outage with a producer spool, and apply ADR-004's bake-off gate (p99 produce <= 50 ms, consume lag p99 <= 250 ms at 5x peak) before any consumer depends on it.
6. The display and bot paths stay in-process or on the Redis bus; a broker hop is never put on the display path (ADR-017's premise that in-process hops are milliseconds is confirmed).

## Alternatives considered
- NATS JetStream: reversed in rev 2 (Jepsen); async-nats `subscription_capacity` 65,536 messages is unbounded in bytes.
- Redis Streams as the log: lost on crash without AOF; AOF was the 2026-06 OOM cause.
- Postgres LISTEN/NOTIFY as the bus: payload limit, primary connection budget.
- Build the broker now for optionality: sunk cost before first benefit, new stateful system, two delivery lanes per consumer.

## Consequences
- Positive: no new stateful system; operations stay with one fewer part.
- Positive: S1 (event identity), S5 (DecodeContext) keep a later log cheap.
- Negative: no cross-process replay beyond provider `from_slot` + `gap_heal`; a long outage can skip a band that only ClickHouse healers refill (PA-14-07).
- Negative: if a replay-tenant requirement arrives suddenly, the lead time to C1-C4 is real.

## Invariants at risk
- If built: W1 (row identity), W2 (confirmed gate), W3 (gap repay), D1 and D7 (identity) when the sort key moves from `(slot, signature, event_index)` to `event_id`; I4/I5/I6/I10 if bots change lanes (C6, the only step that touches bot ordering and ownership).
- D6: retiring the in-process fold (C7) is irreversible without a rebuild; do last, if ever.

## Rollback
- Shadow produce can be switched off at the producer; consumers do not depend on it until reconciled.
- C4 flips with the live writer still running for rollback; C5/C7 are the only non-trivially reversible steps and are not authorised by this ADR.

## How to validate safely in production
- Dual-compute `event_id` for 7 days and check 1:1 against the existing key before any schema change.
- Hourly reconciliation of produced events against funnel `stored` and ClickHouse inserts (existing reconciliation is 0.13%).
- Broker-outage drill with the producer spool on the lab cluster.

## Evidence
- PA-15-03, PA-15-04, PA-15-07, PA-15-11, PA-15-13; PA-06-17 (bus not the problem); doc 06 option 7 verdict 'No'; PA-14-07.
- Doc 15 section 7 (option C), 9.4, 12; ADR-004, ADR-017 in rev 2.

## Acceptance criteria
- A quarterly review records the five bus metrics (Redis input MB/s, main-thread share, broadcast lag drops/day, ws-server CPU, indexer CPU p99); none above its trigger.
- If a broker is built: shadow reconciliation within 0.1% of ClickHouse inserts for 7 days; outage drill passes with zero lost events.
- Doc 15 PA-15-11 retention/quota questions answered with current Azure documents before any purchase.

## Revisit when
- T-det, T-chain or T-pub fires.
- A replay-tenant, backfill-tenant or second independent state consumer becomes a product requirement.
- Measured broker hop latency in this region (bake-off) makes a log on the display path acceptable.
