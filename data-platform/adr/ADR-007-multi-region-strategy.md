# ADR-007: Multi-region strategy

**Status:** Accepted, rev 2 (2026-09-14).

## Context
- **Footprint today:** one AKS cluster in Germany West Central, with no geo steering. `REGION` means bot shard ("us-east" in Frankfurt).
- **Origin leg:** Cloudflare to origin is plaintext (Flexible SSL).
- **Stores:** Redis, ClickHouse and the Supabase primary are single-region (C §4).
- **Load:** 34 sessions now, 47 peak. Egress is ~100 KB/s per session, against a 7–18 KB/s design target (D §8).
- **Latency** (F §5.5): Frankfurt to US-East 94 ms, Central India 139 ms, Southeast Asia 166 ms.
- **Transfer cost** (F §5.6): inter-region $0.02/GB within Europe or North America, $0.05/GB from Europe to other continents, $0.08/GB from Asia; inter-AZ is free.
- **Constraints:**
  - Supabase read replicas serve REST `GET` only; auth stays on the primary (F §5.4).
  - Azure Front Door WebSockets are capped at 2 h and 3,000 concurrent connections per profile (F §5.3).
- **Comparables** (E §3.9): Fumarole, LaserStream and Chainlink run independent regional clusters with client-side failover and replay by cursor. Axiom runs regional ws clusters with separate write hosts.

## Decision
1. **Home region per chain** for ingest, raw spool, log, state leader, sink, ClickHouse writer, execution and money. No regional ingestion.
2. **Control plane global** (registry, placement, steering, flags), pushed and cached last-known-good (ADR-016). **Data planes regional and independent**, with no synchronous cross-region calls on the request path except explicit write proxying to home.
3. **Edge region = kit:**
   - `rt.{chain}` consumer → local `redis-rt` → ws relays + st-market read models;
   - history reads proxied home through CDN-cacheable routes;
   - later, read-only st-api with a Postgres read replica and a session cache;
   - no money, no log writes, no ClickHouse writer.
4. **Routing:** Cloudflare geo steering with health checks on read and ws hostnames; writes always go to a home-pinned hostname; clients reconnect and resume by `(epoch, tick)` / cursor. No user-selectable regions until geo steering is measured insufficient.
5. **Cross-region payload = derived frames only.** Sized at **0.4–1.2 MB/s per Solana-class chain** (board, cards, rooms, tape, prices; D §3 channel rates) and far less for class C: ~$50–250/month per chain per region at list price (DERIVED in `architecture-review.md` §2 row 10), plus snapshot-bootstrap bytes per edge pod boot (edges bootstrap from the Blob checkpoint mirror).
6. **Standby home per chain** (HA, trigger-gated): same kit plus warm `st-state` from the log, a raw spool replica, and Event Hubs geo-replication (Premium). Promotion is a runbook with a Postgres-minted fencing epoch, drilled before it is relied on.
   - **RTO is split:** degraded read service ≤ 30 min; trading RTO = Supabase primary promotion (UNVERIFIED whether a read replica can be promoted).
   - A **home outside Germany West Central is a full home stack** (broker namespace, ClickHouse cluster + Keeper, backups). Money and execution stay bound to Supabase's primary latency while Postgres is single-primary.
7. **Prerequisites before any edge:**
   - origin TLS;
   - st-market out of the ingest singleton;
   - per-session egress at target;
   - per-key fan-out index;
   - CDN/edge WebSocket fan-out is a research item at > 10 k concurrent sessions, not a prerequisite;
   - `REGION` renamed (bot shard) so a geographic region variable cannot silently re-route `botcmd`.

## Alternatives considered
- **Regional ingestion with global aggregation:** duplicates the linear provider cost and makes money multi-writer. Rejected.
- **Replicating home Redis to edges:** ships the whole bus and duplicates money keys. Rejected.
- **Stretched ClickHouse or Keeper:** latency above guidance. Rejected.
- **Active-active multi-writer Postgres:** money double-execution risk. Rejected.
- **Azure Front Door for the ws tier:** limits disqualify it. Rejected.

## Why
A region should consume derived results, not duplicate the platform. That keeps truth single-writer, makes a region cheap, and makes losing one harmless.

## Consequences
- st-market read models must be bootstrappable from a remote snapshot plus `rt` deltas.
- st-api needs a read/write split and boot without migrations off-home.
- A region registry and steering-as-code are added to the control plane.

## Revisit when
- A chain whose leader or sequencer geography favours another home is added (that chain's home moves; supported by design).
- Non-EU p75 time-to-first-board exceeds 300 ms after CDN shards.
- A regulatory residency requirement appears.
