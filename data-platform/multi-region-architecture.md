# Multi-region architecture

*Design for user-facing infrastructure in multiple regions without duplicating truth. Grounded in what competitors actually do (`research/competitors-and-data-infra.md`: Axiom's nine user-selectable GCP-named WS regions with a bare-EC2 write path; GMGN's single anycast host with server-side routing; BullX's six fee-gated edges), what the vendors document (`research/streaming-redis-multiregion-ingestion.md` §C: Keeper cannot stretch, Redis replication is async and lossy, Azure inter-region $0.02/GB vs global VNet peering $0.07/GB), and what we measured (a region needs ~37–100 KB/s of derived frames, not a 150 GB/day firehose).*

---

## 1. Control plane vs data plane

| | Control plane | Data plane |
|---|---|---|
| Contains | chain registry + placement map; region registry; Cloudflare hostnames, geo steering, rate rules; secrets per environment; image SHAs; feature flags; allow-lists | adapters, logs, sinks, builders, ClickHouse, Redis leaves, relays, serve/api pods |
| Changes | rarely, by humans/CI, versioned in git | continuously, by traffic |
| Availability goal | may be down for minutes; the data plane keeps running on its last config (**static stability**) | seconds |
| Replication | everywhere, as config | per region kit; truth per chain home |
| Failure blast radius | a bad config is fenced by deploy gates; the running plane is untouched | one chain / one region |

The lesson we borrow verbatim is Cloudflare's 2023 post-mortem: nominal redundancy that one facility silently anchors is not redundancy; the control plane must not be a runtime dependency of the data plane. Concretely: `/chains` is cached at the edge and embedded in builds; Cloudflare steering is static; a region that loses the ops box, GitHub or the home region's API keeps serving what it has.

## 2. Locality, decided per concern

| Concern | Where | Why |
|---|---|---|
| Chain ingestion | **home region per chain** (Solana, Robinhood: Frankfurt/GWC) | one provider subscription per chain; Solana leaders are ~67 % EU; a second ingest region duplicates a ~$900–1,300/mo feed for worse data |
| Log, sink, state builder, ClickHouse writer, backfill | home | single writer per chain |
| Postgres (money), Redis money keys, leader locks | **home, one global** | a split idempotency store is a double-spend |
| Execution (bots, signing, submission) | home, near the leader/sequencer | the latency that matters is to the block producer, not the user; Axiom's write path is bare EC2 in Singapore with no CDN, separate from its read apex |
| WebSocket termination, board/room delivery | home now; **edge kit** on trigger | user RTT |
| Cacheable reads (board, cards, candles, search) | home now; edge from local snapshot copies on trigger | RTT and cache hit rate |
| History reads (ClickHouse) | home; edge read replica fed by its own sink group on a later trigger | ClickHouse cannot stretch; a region is a consumer, not a replica |
| User data reads | home; Postgres read replica at the edge later | — |
| Static assets, `/chains` | CDN | — |

**Data that never crosses regions**: raw provider frames, `evt.*` log traffic (only `rt.*` derived frames do), money keys, `botcmd`, ClickHouse replication traffic. **Metadata replicated globally**: the registry, placement map, JWT public material/secrets per environment, feature flags, image SHAs.

## 3. Home region per chain

A chain's home is a registry field. Everything that writes for that chain runs there. Two chains may have different homes (e.g. an APAC-native chain homed in Singapore) without any cross-region write coordination, because chains share no mutable state. "Region evacuation" for a chain means: promote a standby adapter + builder in another region against a mirrored log, repoint the placement map, re-steer. That is a small, testable operation (Netflix's "region evacuation in < 10 minutes" is the shape), and it is the HA investment, not the scaling one (P3).

## 4. The edge region kit

Applying a region is applying this, parameterised by `REGION` and the set of chains it serves:

```
edge-{region}/
  jetstream-leaf         leaf node connected to home; mirrors rt.{chain}.* for served chains (≈40–100 KB/s per chain)
  redis-leaf             independent Redis (pub/sub + scalar state cache), NEVER a replica of home
  relay-sink             consumes the mirror → publishes into the local Redis leaf (the pulse-fanout shape, hardened)
  st-ws-server ×N        stateless; needs REDIS_URL + JWT_SECRET only (verified: the only two env vars it requires)
  st-serve-{chain} ×N    reads the local snapshot copy (fed by rt.{chain}.snapshot) + proxies history to home (or a local replica later)
  st-api ×N              read routes local (Postgres read replica when present); every write and the money router proxied home
  ingress + Cloudflare   hostnames per region; geo steering; health checks
  optional later:        ClickHouse read replica (own Keeper, own sink group on the mirrored evt.* — only if history locality is required)
```

What the kit does **not** contain: an adapter, a log leader, a state builder leader, a sink writer, a Postgres writer, money keys. That is what makes it safe to lose and cheap to add.

Cost per region (Azure list, INFERRED): 2–3 × D4ps_v6 (~$250–370) + cross-region mirror traffic (0.1 MB/s ≈ 260 GB/mo ≈ **$5 at $0.02/GB inter-region**; never over global VNet peering at $0.07/GB) + client egress, which is the real line and is identical wherever the relay sits (`scaling-and-capacity-model.md` §5).

## 5. Routing

- **Users → region**: Cloudflare geo/proximity steering per hostname with origin health checks; failover is DNS-free (anycast + pool health), unlike Azure Traffic Manager which is DNS-only. The FE needs no change: endpoints are build-time constants resolved by Cloudflare.
- **Region → chain**: path routing `/{chain}/…` to the region's `st-serve-{chain}`; a region that does not serve a chain returns a redirect/302 to the nearest that does (from the placement map).
- **Requests → correct data**: derived frames and snapshots are local; history is home (or local replica); user reads local replica; **every write goes home** (`X-Trenchers-Home: gwc` on the proxied request, region-aware idempotency keys).
- **Read-after-write for user actions**: the FE's own write goes home and returns the fact; the edge's replica catches up in the background; the WS `user_resync` lane covers the gap (the rev-5 `since_id` rehydrate).

## 6. Failure

| Event | Behaviour |
|---|---|
| Edge region dies | Cloudflare re-steers on health checks; clients reconnect with cursors/snapshot; nothing authoritative was there |
| Edge loses the link to home | boards `STALE` (the relay's lifecycle: READY ⇄ STALE with `stale_after` 5 s); reads served from cache with age headers; writes fail fast (no silent local acceptance) |
| Home region of chain X dies | chain X `STALE` everywhere; bots halt (intents settle on return, no double-execution); other chains unaffected if homed elsewhere; recovery = region evacuation (P3) or wait |
| Network partition between regions | as "edge loses link" — money is never at the edge, so there is nothing to reconcile |
| Cross-region mirror lag | edge frames age; the relay drops readiness when lag > 5 s; nothing is lost (the mirror resumes by sequence) |

## 7. How much cross-region traffic

Per chain per edge: `rt.{chain}.board` (~67 KB/s measured for the Solana board plane), room frames for hot rooms (bounded by cadence), scalar state updates (~50 B × changes), snapshots (~360 KB on relay warm-up). **≈ 0.1–0.3 MB/s per chain** ⇒ tens of GB/month ⇒ single-digit dollars. The number that scales is **client egress from the edge**, which is why the CDN broadcast shard tier precedes any edge region.

## 8. Adding a region is a repeatable pattern

1. Registry: add the region (id, cloud region, hostnames, served chains).
2. Provision: a small AKS (or equivalent) with the kit's node pool; apply the kit with `REGION=` and the served chain set.
3. Wire: JetStream leaf credentials to home; Redis leaf; Postgres read replica endpoint (when present); Cloudflare pools + health checks; secrets (JWT, service tokens).
4. Validate: mirror lag, relay READY, snapshot parity vs home (`board_shadow`-style comparison), synthetic session RTT from the region.
5. Steer: add the region to the geo pool at low weight; ramp.
6. Observe: per-region SLOs (`observability.md`).

The testing cluster already implements steps 2–5 for *environments* (`spawn.sh`, per-tenant pools, DNS, seed jobs); the kit is the same mechanics with a different unit.

## 9. What we do not do

- Multi-writer anything (no CRDT Redis, no active/active Postgres, no stretched ClickHouse or Keeper).
- Regional ingestion or regional adapters (until the HA trigger).
- Replicating home Redis to an edge (ships the entire bus, loses interest filtering, duplicates money keys).
- A region before: per-session bytes at the rev-5 target, the per-key fan-out index, and CDN broadcast shards — because those three change the egress slope and a region does not.
- User-selectable regions (Axiom's model) at first; geo steering (GMGN's model) is enough until latency is a product feature.

## 10. Triggers

| Action | Trigger |
|---|---|
| CDN broadcast shards (one stream per board group/hot room fanned out inside the CDN) | client egress > 50 MB/s sustained, or a single room > 10 k viewers, or non-EU p75 time-to-first-board > 300 ms after the Cloudflare/terminal-snapshot fixes |
| First edge region (kit) | CDN shards deployed **and** non-EU p75 room/user-fact latency > 300 ms |
| Edge ClickHouse read replica | edge history query p95 > 500 ms with home round-trips, sustained |
| Second home region for a chain (standby adapter + builder + mirrored log) | a provider/region outage > 15 min recurs after provider failover exists |
| Region evacuation drill | before the second home region is relied on |

## 11. Diagram

```mermaid
flowchart TB
  subgraph CP["Control plane (global, static)"]
    REG["registry + placement map"]; CFC["Cloudflare steering + rate rules"]; SEC["secrets per env"]
  end
  subgraph HOME["Home: GWC (solana, robinhood)"]
    AD["adapters"] --> LOG[["evt.* (never leaves)"]] --> SINK["sinks"] --> CH[("ClickHouse")]
    LOG --> STB["state builders"] --> RLH[("Redis leaf")] --> WSH["ws relays"]
    STB --> RT[["rt.{chain}.* derived frames"]]
    PG[("Postgres writer")]; APIH["st-api RW"]
  end
  subgraph EDGE1["Edge: US-East (kit)"]
    L1["JetStream leaf (mirror rt.*)"] --> RS1["relay-sink"] --> RL1[("Redis leaf")] --> WS1["ws relays"]
    RL1 --> SV1["st-serve-{chain}"]; API1["st-api RO"]; PGR1[("PG read replica")]
  end
  subgraph EDGE2["Edge: APAC (kit)"]
    L2["JetStream leaf"] --> RS2["relay-sink"] --> RL2[("Redis leaf")] --> WS2["ws relays"]
  end
  RT -.->|"~0.1–0.3 MB/s per chain"| L1 & L2
  API1 -.->|"writes proxied home"| APIH
  SV1 -.->|"history reads"| CH
  PG -.-> PGR1
  U(["users"]) --> CFC --> WSH & WS1 & WS2 & SV1 & API1
  CP -.-> HOME & EDGE1 & EDGE2
```
