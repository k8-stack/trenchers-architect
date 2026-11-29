# ADR-023: Overload policy per stage: spill, written shed order, never shed the money path

**Status:** Proposed (audit 2026-10; accepted when the owner signs)  
**Date:** 2026-10-30  
**Stream:** platform audit 2026-10, document 17 (`../17-target-architecture-roadmap.md`)  
**Supersedes:** nothing; new  
**Relates to:** ADR-018, ADR-024, ADR-030, ADR-032; doc 14 sections 5.2 and 9; PA-14-07, PA-03-02, PA-14-08  
**Rev-2 position:** New. Rev 2 had no per-stage overload policy; the in-code policy at the lane queue is 'never drop' (`laser.rs:2152-2172`), implemented as a blocking send.

## Context
- A full 4,096-item lane queue blocks the single recv task, which stalls every lane and the socket; lag grows 0.18-0.70 s per second of burst (PA-03-02, PA-14-03). The 10-27/28 saturation (59,001 events, p99 ingest lag 117-296 s) was replay load after restarts, not a hot token.
- Shedding without a repayment source is data loss for the registry: `gap_heal` writes ClickHouse only, never the registry (PA-14-07, doc 02 section 6).
- The ClickHouse writer already has the right pattern: 100,000-entry queue plus 48 GiB WAL, overflow drops with a frontier note (PA-03-16).
- 54% of indexer-produced events are room frames (3.96 per fill) for 29 viewed rooms and 2,000 pre-warm rooms; they are the first thing to shed (PA-14-08).
- At R2 the overload excess is 2,070 - 1,750 = 320 frames/s x 11.8 KB per frame = 3.8 MB/s: 2.3 GB per 10 min, 13.6 GB per hour [Modelled], inside the WAL class of disk.
- Broadcast receivers lag every day (5.14 M drops in 7 d); each lag sends a global resync to every browser (PA-04-08).

## Decision
1. Every stage has one bound, one overload policy and one lag metric (table in doc 17 section 2).
2. Stage 1 (receive): a byte-bounded ring; on full, **spill** to a bounded disk spill (WAL pattern); the socket never blocks; if the global spill budget is exhausted, pause the socket read (provider buffers) rather than drop.
3. **Shed order** under pressure: (1) pre-warm room folds and publication; (2) replaceable publication classes (coalesced per ADR-032); (3) nothing else. **Never shed:** trade fills, card updates feeding bots, money-path updates, per-user facts, control frames, the confirmed-slot gate inputs.
4. Spill replay is ordered per partition and honours I5: items older than a configured age are replayed to the fold but are marked `stale` and do not drive bot entries.
5. The repayment source for anything the registry did not see is the spill itself (primary) and `from_slot` replay (secondary, conditional on an anchored boot); the registry is never repaid from ClickHouse healers.
6. Every shed and spill is counted: `ev_rejected{reason=shed_*}`, `ev_inflight{stage=receive}`, `spill_bytes`, `spill_age_seconds` (ADR-030).
7. The writer stage pauses on `CH_*` DDL and spools to the WAL; the fold keeps running (S2).

## Alternatives considered
- Plain drop at the lane queue: registry state diverges permanently from ClickHouse.
- Unbounded in-memory buffering: converts a stall into an OOM (5 OOMKills in 7 d, 19.97 of 20 GiB highwater).
- Pause everything on full (today): global lag from a local overload.
- A durable log as the buffer: gated by ADR-019/ADR-031.

## Consequences
- Positive: overload becomes bounded lag on the affected mints instead of a socket stall.
- Positive: the same policy covers publication (broadcast) and persistence (writer).
- Negative: spill sizing at R2 is a Modelled upper bound until E1 measures bytes per frame at overload.
- Negative: replayed spill after a long stall can create a second catch-up burst on ClickHouse (ADR-033 must have headroom first).

## Invariants at risk
- D1 (stored exactly once), W3 (dropped row noted, repaid), W6 (fold never blocks on the writer), I5 (old frames replayed after spill), W4 (exact counters).
- Money-path updates must never be in the shed set: I2 and I3.

## Rollback
- Flag per policy; the previous behaviour (`send().await`) is retained until the exit criteria are met.
- Spill files are bounded by bytes and can be deleted after the registry is repaid from the frontier/replay.

## How to validate safely in production
- P1 fault injection: stall the fold; spill depth stays bounded; drain order correct; card digests equal an unstalled run (P6).
- Shed counters per reason (`ev_rejected{reason=shed_*}`) appear in the conservation rule (ADR-030).
- Rehearse a `CH_*` flip on ft-1: `gap_slots` stays 0.

## Evidence
- PA-14-07, PA-14-08, PA-03-02, PA-03-16, PA-04-08, PA-04-09, PA-14-03, PA-15-09; FM-IX-06, FM-IX-12, FM-IX-13.
- Doc 14 sections 2.3, 2.4, 5.2; doc 15 S4 and A6.

## Acceptance criteria
- Fault injection (stall the fold for 5 min at 2x mean): spill depth bounded by the configured bytes; socket never blocks; after release the fold drains in the modelled time; card digests equal an unstalled run.
- No money-path item appears in any `shed_*` counter.
- I5 gate demonstrated: stale replayed frames do not open positions in paper.
- Writer pause on a rehearsed `CH_*` flip: `gap_slots` = 0.
- Conservation rule silent for 14 days with spill enabled.

## Revisit when
- E1 shows bytes per frame at overload differ materially from the 11.8 KB mean.
- A decoupled consumer needs lossless fan-out (then it belongs on a log, ADR-019).
- Spill exceeds 50% of the disk budget in normal operation.
