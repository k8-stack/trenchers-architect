# ADR-031: Raw spool and canonical log: only after E9 and a replay requirement; the tap never blocks the socket

**Status:** Proposed (audit 2026-10; accepted when the owner signs)  
**Date:** 2026-10-30  
**Stream:** platform audit 2026-10, document 17 (`../17-target-architecture-roadmap.md`)  
**Supersedes:** nothing; defers ADR-003 and ADR-013  
**Relates to:** ADR-018, ADR-019; doc 14 E9, E10; doc 15 section 7 (C1-C3); PA-15-04  
**Rev-2 position:** Defers ADR-003 (durable ingestion boundary: raw spool + canonical log at the adapter) and ADR-013 (raw spool). Keeps the design as the plan if T-det fires. Rev 2 called both required before a multi-chain UI; this audit relabels them trigger-gated.

## Context
- The adapter-side log needs 'normalise before the log' (ADR-003), which requires a parse stage independent of registry state; the code does not have it (doc 03 5.2).
- Replay determinism of the fold has never been tested (E9); parse arms read mutable registry maps; exact counters read a ClickHouse base; `minimal_filters` mode has a wall-clock fallback.
- Provider replay is conditional (anchored boot only), 24 h vs 48 h inconsistent, and replays older than about 20 min are finalized-only (PA-02-01, PA-02-06).
- Raw provider bytes are 446 GB/day (3.12 TB per 7 days uncompressed); spool cost $55-165/month (Modelled); tee tap exists (`laser.rs:2146-2149`) and is a 25% sample on staging.
- For Robinhood the provider is already a complete block-addressed replay source; the spool is less valuable there.

## Decision
1. No spool and no log are built in Phases 0-3 unless T-det fires.
2. S1 (`event_id` dual compute), S5 (`DecodeContext`) and the E9 harness are done regardless; they make a later spool/log cheap.
3. If built: the spool is a **best-effort, droppable tap** written from the socket tap; it never blocks the socket and never back-pressures the fold; height-bundled frames per chain in Blob, 7 d hot / 30 d cool (ADR-010 retention).
4. The log (if any) is produced in shadow first (C1-C3), reconciled with funnel `stored` and ClickHouse inserts hourly; no consumer depends on it until reconciliation holds.
5. Enrichment (Pyth, metadata, EVM USD price) must be logged as events or their inputs recorded so a rerun is deterministic.

## Alternatives considered
- Build the spool now for replay insurance: 446 GB/day of write for an unproven consumer.
- Rely on provider replay forever: conditional on an anchored boot; long outages skip bands (PA-16-10).
- Log as the only buffer: ADR-023 uses a bounded spill instead.

## Consequences
- Positive: no storage or write-path cost until a requirement exists; seams stay cheap.
- Negative: no replay beyond the provider window; a 6 h outage is either a 2-3 h replay or a skipped band refilled into ClickHouse only.
- Negative: backfill-tenant or replay-tenant requirements would have a lead time.

## Invariants at risk
- W6: the tap must never block the socket; D6/E9: the spool is only canonical if the fold is deterministic.

## Rollback
- The tap is droppable; disabling it has no effect on ingest. Nothing reads the spool until E9 passes.
- Retention is a lifecycle rule on the bucket; deletion is immediate.

## How to validate safely in production
- Socket stall time and frame-loss counters must be zero with the tap on (P1).
- Retention and cost measured on a 1 h recording before any 7-day commitment.
- Replay a spooled hour twice and compare per-card digests (E9) before any consumer reads it.

## Evidence
- PA-15-04, PA-02-01, PA-02-06, PA-14-07, PA-16-10; doc 14 section 4.5 (E9); doc 03 5.2; ADR-003, ADR-013 in rev 2.

## Acceptance criteria
- E9 run and recorded: per-card digests, list of non-deterministic fields.
- If built: socket stall time and frame-loss counters zero with the tap on; storage cost measured on a 1 h recording.
- Shadow reconciliation within 0.1% for 7 days.

## Revisit when
- T-det: E9 passes and a replay requirement exists.
- The provider changes replay semantics or window.
- A Solana outage > 1 h shows the skipped-band cost is unacceptable in practice.
