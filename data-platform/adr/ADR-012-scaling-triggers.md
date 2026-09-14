# ADR-012: Scaling by measured trigger

**Status:** Accepted, rev 2 (2026-09-14).

## Context
The platform must reach 10–100× without prematurely building a hyperscale system for a testing environment. The 2026-09-14 measurements show some triggers already fired:
- ClickHouse read timeouts are at 0.23 % against a 0.1 % rule;
- Redis is at `maxmemory`;
- Helius is at 134 % of plan.

EVM holder rewrites write ~300× the trade volume. Others are far away: 34 WS sessions, and a write path of ~275 KB/s.

## Decision
Every scale-out step is bound to a metric, a threshold, a duration, and a named action (table in `scaling-and-capacity-model.md` §9). Alerts for triggers route to the platform owner as tickets, not pages. A trigger that fires starts the pre-designed step; it does not start a redesign.

**Triggers already fired (Stage 0/1 actions):**
- ClickHouse read-path fixes and chproxy;
- ClickHouse backups;
- Redis bus/coord split and removal of the aggregate `bots:events` publish;
- provider plan and compression A/B;
- EVM holder write amplification (392 M holder rows/day for 1.3 M trades/day; D §2.3) → holder state into `st-state`, top-N snapshots to ClickHouse.

## Alternatives considered
- **Build to the 25-chain scenario now:** the premature complexity the brief warns against.
- **Scale reactively on incidents:** every step becomes an outage-driven redesign.

## Why
It makes "scale when necessary" an explicit policy with evidence, and keeps each step small and reversible.

## Consequences
- Every trigger metric must exist in Prometheus with a `chain` label before its stage.
- The capacity model is re-measured monthly.

## Revisit when
The trigger table fires more than twice per quarter for the same component: the scaling unit is wrong.
