# ADR-007: Multi-region strategy

**Status:** Accepted 2026-09-12

## Context
One region today (GWC/Frankfurt). Competitors: Axiom runs nine user-selectable GCP-named WS regions and a bare-EC2 write path off the CDN; GMGN runs one anycast host with server-side routing; BullX six fee-gated edges. Vendors: Keeper cannot span regions; Redis replication is async and lossy; Azure inter-region $0.02/GB vs global VNet peering $0.07/GB. Measured: a region needs ~37–100 KB/s of derived frames per chain; per-session egress (118 KB/s at 34 sessions) is 7–17× the design target; RTT for non-EU users is dominated by first-paint fixes and the Cloudflare routing already done.

## Decision
- **Home region per chain** for ingestion, log, sink, builder, ClickHouse writer, backfill, execution, money and coordination. Never regional ingestion, never multi-writer.
- **Edge region = a kit**: JetStream leaf mirroring `rt.{chain}.*` → independent local Redis leaf → ws relays + `st-serve-{chain}` (local snapshot copies) + read-only st-api (writes proxied home; Postgres read replica later); optional ClickHouse read replica fed by its own sink group later. No truth at the edge.
- **Control plane global and static** (registry, placement map, Cloudflare steering, secrets, flags); the data plane keeps running on its last config.
- **Routing**: Cloudflare geo/proximity steering per hostname with health checks; path routing by chain inside a region; every write goes home.
- **Order of work before the first edge**: per-session bytes → per-key fan-out index → CDN broadcast shards, because egress, not RTT, breaks first. First edge on trigger (CDN shards deployed **and** non-EU p75 > 300 ms); standby home per chain as an HA investment (P3).

## Alternatives considered
- Regional ingestion + global aggregation: duplicated feeds for worse data; money multi-writer; rejected.
- Replicating home Redis to edges: ships the whole bus, loses interest filtering, duplicates money keys; rejected.
- Stretched ClickHouse/Keeper: unsupported beyond ~20 ms RTT; rejected.
- User-selectable regions (Axiom): a product decision deferred until geo steering is measured insufficient.

## Why
A region should be a consumer of derived frames, not a copy of the platform; that keeps truth single-writer, makes regions cheap (single-digit $/month of mirror traffic) and makes losing one harmless.

## Consequences
Builders publish `rt.*` subjects; st-api gets a region-aware write proxy; the kit is rehearsed on the testing cluster; region evacuation is drilled before a standby home is relied on.

## Revisit when
A chain's provider/leader geography makes a non-EU home better (then that chain's home moves — supported by design); or a product requirement for edge-local history reads fires the replica trigger.
