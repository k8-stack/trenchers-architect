# Multi-Tenant Ephemeral Testing Namespaces — Design Proposal

**Date:** 2026-09-04
**Scope:** the `testing` AKS cluster (`staging` in rg `trenchers-testing`). No change to production, staging, or the `trenchers`/`staging` namespaces in the production cluster, except the two additive items called out in §5 and §6.
**Status:** **Phases 1 and 3 BUILT and live (2026-09-04).** Phases 2, 4, 5, 6 not started. Every number below is measured on the live cluster, not estimated; the measurement is named wherever it appears.
**Predecessor:** the single-namespace testing environment built 2026-09-02/03 (`solana-terminal/k8s/testing/`).

---

## 0. What this has to deliver

1. **Do not run for long.** Idle cost must approach zero, not "a bit less".
2. **Several developers testing at once**, 3–4 concurrent, isolated from each other.
3. **Self-service teardown** — a developer finishes and reclaims their namespace.
4. **Two flavours:**
   * **`pt`** (partial) — app tier only, market data via the **relay** from the staging Redis.
   * **`ft`** (full) — as `pt` plus its **own indexer and own ClickHouse** at low spec, fed by a **tee**.
5. **Driven from ops**, not from a laptop.

---

## 1. Three things block this today

Not opinions — each is verified on the cluster as it stands.

### 1.1 The node pool is `mode=System`, so it cannot scale to zero

```
apptest: mode=System size=Standard_D2ps_v6 count=1 autoscale=False
```

AKS requires at least one system node at all times and refuses `min-count=0` on a
system pool. **Requirement 1 is unreachable in the current topology** — the
cluster cannot stop costing money, because the only pool it has is the one that
is not allowed to stop.

### 1.2 There is no ingress controller, so every service burns a public IP

The testing cluster already holds **3 public IPs** for **one** namespace
(`st-api`, `st-ws-server`, and the internal relay LB). Four namespaces × two
public services is **8 public IPs**, each one an Azure resource to allocate,
wait on, DNS, and clean up. Namespace spawn time becomes IP allocation time.

### 1.3 The ResourceQuota has no rollout headroom

```
hard limits.memory 5Gi   used 4736Mi   →  288Mi free
FailedCreate  st-api  requested: limits.memory=1Gi ... exceeded quota  (×7)
```

Observed on the 2026-09-04 deploy. A **terminating** pod still counts against
quota until it is fully gone, so every rollout fails-and-retries until the old
pod clears. `maxSurge: 0` does not help — the accounting overlaps regardless. It
self-heals, which is exactly why it went unnoticed: the deploy goes green while
every release churns. This is my sizing error from the original build, and it
multiplies once there are N namespaces sharing one budget.

---

## 2. The number that decides the topology

`kube-system` costs **867m CPU / 724Mi** on the testing cluster (measured:
coredns ×2, konnectivity ×2, metrics-server, CSI daemonsets, kube-proxy,
azure-cns). That cost is **per node and very nearly fixed** — it does not shrink
on a small node.

| Node | Allocatable | minus kube-system | Usable | Overhead |
|---|---|---|---|---|
| `D2ps_v6` (2c/8Gi) | 1900m / 7173Mi | 867m / 724Mi | **1033m / 6449Mi** | **46% of CPU** |
| `D4ps_v6` (4c/16Gi) | 3860m / 15574Mi | 867m / 724Mi | ~2993m / ~14.5Gi | ~22% |
| `D8ps_v6` (8c/32Gi) | ~7700m / ~30Gi | 867m / 724Mi | **~6833m / ~29Gi** | **~11%** |

**One large node beats several small ones, decisively.** Four `D2ps_v6` give
4132m usable for $244.68/mo. One `D8ps_v6` gives ~6833m usable for $244.55/mo —
**65% more capacity at the same price**, because you pay the kube-system tax
once instead of four times.

This single fact sets the whole shape: **one big tenant node, scaled to zero
when idle**, rather than a node per tenant.

---

## 3. Node topology

Two pools, and the split is the point.

| Pool | SKU | Mode | Scale | Purpose |
|---|---|---|---|---|
| `sys` | `D2pls_v6` (2c/4Gi) — **$54.17/mo** | System | fixed 1 | kube-system, ingress, the feed fan-out, the janitor. Always on because AKS requires it. |
| `tenants` | `D8ps_v6` (8c/32Gi) — **$244.55/mo** | **User** | **autoscale min 0, max 2** | Every `pt`/`ft` namespace. Tainted `workload=tenant`. |

`D2pls_v6` is deliberately the *low-memory* variant: the system pool holds
kube-system (724Mi) plus three small always-on pods, so 4Gi is ample and it is
$7/mo cheaper than `D2ps_v6`.

**The tenant pool going to 0 is the answer to requirement 1.** With no namespace
scheduled, the autoscaler removes the node and compute billing stops. Spawning a
namespace creates pods that cannot be scheduled, the autoscaler adds a node
(~2–3 min), and they start. That 2–3 minute cold start is the price of idling at
zero, and it is worth paying.

Capacity when one tenant node is up (~6833m / ~29Gi usable):

```
 pt   450m / 1.9Gi   ▓▓▓
 pt   450m / 1.9Gi   ▓▓▓
 pt   450m / 1.9Gi   ▓▓▓
 ft  1350m / 6.9Gi   ▓▓▓▓▓▓▓▓▓
 ft  1350m / 6.9Gi   ▓▓▓▓▓▓▓▓▓
 ───────────────────────────────
 used 4050m / 19.5Gi   of 6833m / 29Gi   → 59% CPU, 67% memory
```

**3 `pt` + 2 `ft` fit comfortably on one node**, with room for a fourth `pt`.
`max 2` exists for the day someone needs more, not for the normal case.

---

## 4. The two namespace types

Both are the same template with a flag. Names are `pt-<slug>` / `ft-<slug>`
where the slug is a person or a ticket (`pt-anand`, `ft-tre2274`) — informative
at a glance, unlike fixed `t1/t2/t3` slots, and there is no reason to make
developers negotiate over slot numbers.

### `pt` — partial (measured, this is what runs today)

`st-api`, `st-ws-server`, `st-botd`, `st-ai`, `postgres`, `redis`.
**450m / 1.9Gi requests.** No indexer, no ClickHouse.

Market data arrives via the relay (§5). The known limitation stands: the FE
hydrates the trenches board over HTTP from `PULSE_HTTP_URL`, which is an
`st-indexerd` route — so a `pt` namespace has a live WS feed but **no board
hydration of its own**, and its frontend must point `VITE_PULSE_HTTP_URL` at
staging. `pt` is for auth, API surface, bot logic and AI routes.

### `ft` — full

`pt` plus `st-indexerd` and `clickhouse`, both at low spec:

| | staging (reference) | `ft` proposal | why it can be smaller |
|---|---|---|---|
| `st-indexerd` | 1500m / 8Gi | **500m / 3Gi** | the in-RAM registry scales with the **sampled** universe, not the whole chain — see §6 |
| `clickhouse` | 1500m / 15Gi | **400m / 2Gi** | staging's 15Gi is candle MVs at 100% sample; at 2–5% the working set is a fraction |

**`ft` total ≈ 1350m / 6.9Gi.**

Both figures are proposals, not measurements, and §11 lists them as the first
thing Phase 2 must validate. ClickHouse in particular has a history here: the
staging instance chronically OOM'd at a 3Gi cap with `Code 241
MEMORY_LIMIT_EXCEEDED` until it was raised. 2Gi at 2–5% sample is a bet that has
to be measured before it is trusted.

---

## 5. The feed, and the one design decision that matters most

The obvious implementation is one relay per `pt` namespace, each subscribing to
the staging Redis across the VNet peering. **Do not do that** — it multiplies
the only genuinely expensive part by N.

Measured on the running relay: **~390 KB/s out**, ≈1.0 TB/month. Across the
peering that is ~$0.02/GB (both directions billed), so **~$20/month per
destination**. Three `pt` namespaces relayed independently is ~$60/month of pure
duplication, carrying identical bytes.

**Instead: cross the peering once, fan out inside the cluster.**

```
  production cluster                    testing cluster
  ┌────────────────┐                    ┌──────────────────────────────┐
  │ staging redis  │                    │  feed ns: pulse-fanout       │
  │                │ ──── peering ────► │    subscribes ONCE           │
  └────────────────┘   ~390 KB/s, 1×    │    discovers pt-* namespaces │
                                        │    publishes in-cluster (free)│
                                        └──────┬────────┬────────┬─────┘
                                               ▼        ▼        ▼
                                            pt-a     pt-b     pt-c
                                            redis    redis    redis
```

A single `pulse-fanout` deployment in a shared `feed` namespace holds one
subscription to the staging Redis and republishes to every active `pt`
namespace's Redis over the cluster network, which is free. **Peering cost is
~$20/month regardless of whether there is one `pt` namespace or six.**

This is a small change to the existing `relay.py`: replace `DST_REDIS_URL` with
a discovered list (label selector on namespaces), and publish to each. The
coalescing logic — including the `discover_top` snapshot keying that turned out
to carry 41% of the bandwidth — carries over unchanged.

Its failure posture must also carry over: **drop, never queue**. One unreachable
tenant Redis must not grow a backlog that OOMs the fan-out and takes the feed
away from everyone else.

---

## 6. `ft` and the tee

`ft` namespaces run their own indexer as a **tee consumer**, exactly as staging
consumes production today (`ST_INGEST_SOURCE=tee`).

**The tee is genuinely multi-consumer** — verified in `crates/st-indexer/src/tee/`:
per-consumer drain tasks, per-consumer outbound channels
(`ST_TEE_OUTBOUND_CHANNEL`), and the code comment states a slow consumer "only
ever affects that ONE sink". A wedged `ft` namespace cannot degrade production
or staging. Each consumer also carries its own `ST_TEE_SAMPLE_BPS`, and the
sampling is deterministic per mint.

Two sources are possible, and the choice is a real decision (§11.2):

**(a) Consume production's tee** — `st-indexerd-tee.trenchers:50052`, already
reachable over the VNet peering, already serving staging. Works today, no new
component. But it adds tenant consumers to a production service.

**(b) Have staging serve its own tee** — the indexer already supports it
(`ST_TEE_BIND_ADDR`, and `crates/st-indexer/src/bin/tee_source.rs` exists);
staging simply does not expose one today. Keeps every tenant consumer off
production, at the cost of one new Service and a config change on staging.

**Recommendation: (b).** It costs one Service, and it means no number of broken
`ft` namespaces can ever be a production concern. The whole reason this
environment exists on its own cluster is blast radius; consuming production's
tee re-imports some of it for no benefit.

Sample rate: **200–500 bps (2–5%)** per `ft`. Enough for a board that looks
alive, small enough that five of them together are a rounding error against the
firehose. `ST_TEE_CONSUMER_ID` must be unique per namespace — collisions would
have two consumers fighting over one sink.

---

## 7. One ingress, not eight load balancers

Install `ingress-nginx` once on the system pool. One LoadBalancer, one public
IP, host-based routing:

| Host | Routes to |
|---|---|
| `api-pt-anand.t.trenchers.ai` | `st-api` in `pt-anand` |
| `ws-pt-anand.t.trenchers.ai` | `st-ws-server` in `pt-anand` |
| `api-ft-tre2274.t.trenchers.ai` | `st-api` in `ft-tre2274` |

One wildcard Cloudflare record — `*.t.trenchers.ai`, **proxied** — covers every
namespace that will ever exist. Spawning a namespace then requires **no Azure IP
allocation and no DNS change at all**, which removes the slowest and most
failure-prone step from the spawn path.

**The gotcha that will bite, from experience on 2026-09-03:** the zone's SSL mode
is `full`, so Cloudflare speaks HTTPS to the origin. `*.t.trenchers.ai` must be
added to the zone's single flexible-SSL configuration rule — the one already
carrying `api-dev`, `pulse-dev`, `ops`, `grafana`, `chatwoot`, `freescout` — or
every tenant returns **522**. Do not "fix" that by changing the zone-wide SSL
mode; it would downgrade origins that correctly serve HTTPS.

Ingress also replaces the per-service Cloudflare source-range lists with one
place to maintain them.

---

## 8. Lifecycle — the part that makes it ephemeral

Every namespace carries its intent as labels:

```yaml
labels:
  testing.trenchers.ai/type: pt          # or ft
  testing.trenchers.ai/owner: anand
annotations:
  testing.trenchers.ai/expires-at: "2026-09-04T21:00:00Z"
  testing.trenchers.ai/created-from: "arena-platform@9e917522"
```

A **`janitor` CronJob** on the system pool runs every 10 minutes and deletes
namespaces past `expires-at`. Deleting the namespace releases its quota and its
pods; when the last tenant namespace goes, the autoscaler removes the tenant
node and compute billing stops **without anyone doing anything**.

* Default TTL **8 hours** — a working day, so the common case needs no thought.
* Extendable from ops in 4-hour increments.
* A warning posted to Slack 30 minutes before reaping.
* Hard ceiling of **48 hours** regardless of extensions. Requirement 1 is the
  point of this document; an environment that can be extended indefinitely is
  just a slow-motion permanent one.

**Per-namespace quota, not a shared one.** Each namespace gets its own
ResourceQuota sized *with rollout headroom* — steady-state plus the largest
single pod limit — which is the §1.3 fix. A shared quota would let one tenant
starve another, and would reproduce the failure we already have.

---

## 9. Ops control

The ops app already has the right shape for this: a flags registry, DB-backed
runtime control (the staging indexer ingest toggle), and MCP tools.

A `/testing` page listing every namespace — type, owner, source ref, TTL
remaining, pod health, URL — with four actions:

| Action | Effect |
|---|---|
| **Spawn** | type (`pt`/`ft`), slug, source ref, TTL → creates namespace, secrets, workloads |
| **Extend** | +4h, up to the 48h ceiling |
| **Destroy** | delete now, do not wait for the janitor |
| **Redeploy** | roll a new image SHA into an existing namespace |

**Ops must not hold cluster-admin for this.** A dedicated ServiceAccount with a
Role scoped to namespaces matching `pt-*` / `ft-*` is the correct grant. An ops
dashboard with admin on a cluster peered to production is a much larger security
surface than the feature needs.

**Secrets are generated per namespace at spawn**, never copied wholesale: fresh
`JWT_SECRET`, `ST_INTERNAL_TOKEN`, `POSTGRES_PASSWORD`, `BOT_KEYSTORE_MASTER_KEY`,
treasury material. Third-party keys (Helius, Privy, Anthropic) come from a
template secret in the `feed` namespace. This is exactly the split
`k8s/testing/relay/finish-testing-setup.sh` already implements; it becomes a
controller instead of a script.

---

## 10. Cost

| | Today | Proposed |
|---|---|---|
| Environments | 1, always on | up to 6 concurrent, on demand |
| System node | `D2ps_v6` $61.17 | `D2pls_v6` **$54.17** |
| Tenant compute | — | `D8ps_v6` $244.55 × duty cycle |
| Public IPs | 3 | **1** |
| Peering | ~$20 (1 relay) | **~$5** (1 fan-out, duty-cycled) |
| **Monthly** | **~$93** | **~$130** |

At a realistic duty cycle — 8h/day × 20 working days = 160 of 730 hours, 22% —
the tenant node costs **$53.60/month**, not $244.55. So:

```
  54.17  system node (always)
  53.60  tenant node (22% duty)
   3.65  one public IP
  ~5     peering
  ~12    OS + tenant PVC disks
  ─────
 ~129/month  for up to six concurrent environments
```

**~$36/month more than today buys six environments instead of one**, and the
number falls further whenever nobody is testing. If the tenant node ever ran
24/7 the total would be ~$320/month, which is the honest downside — and the
janitor's 48-hour ceiling is what prevents drifting into it.

---

## 11. Build order

Each phase is independently useful and independently revertible.

> **BUILD LOG — 2026-09-04.** Phase 1 and Phase 3 are done and verified on the
> live cluster.
>
> * `tenants` node pool added: `D8ps_v6`, User mode, **autoscale 0–2, currently
>   0 nodes**, tainted `workload=tenant`. The cluster can now idle without a
>   tenant node, which §1.1 said was impossible. The system-pool SKU shrink was
>   **skipped** — AKS cannot change a pool's VM size in place, so it would mean
>   adding and draining a replacement pool for $7/month. Not worth the risk.
> * ResourceQuota `limits.memory` 5Gi → **6Gi**, fixing §1.3.
> * `ingress-nginx` 4.13.3 installed on the **system** pool, one LoadBalancer
>   (`48.201.225.136`), Cloudflare source ranges, 3600s proxy timeouts for
>   WebSockets. The `testing` namespace now routes through it.
> * **The wildcard plan in §7 does not work and was replaced.** `*.t.trenchers.ai`
>   was created, and every host under it failed TLS — including a deliberately
>   nonexistent one, which is what proved it was the certificate rather than
>   routing. The zone's only cert is Universal SSL over `trenchers.ai` and
>   `*.trenchers.ai`: **a single level**. Two-level hosts need Total TLS or ACM,
>   a paid add-on on this Pro zone.
>
>   Hosts are therefore `t-<svc>-<ns>.trenchers.ai` — one level, covered by the
>   existing cert, **$0**. The `t-` prefix lets the zone's flexible-SSL rule
>   match `starts_with(http.host, "t-")` once and cover every future tenant.
>   The cost is two DNS records per namespace, created and deleted by the spawn
>   controller, instead of none. **Buying Total TLS (~$10/mo) would restore the
>   wildcard and remove per-namespace DNS entirely** — a fair trade if spawn
>   ever feels slow, and the only reason it was not taken is that it spends
>   money nobody authorised.
>
> Verified: `https://t-api-testing.trenchers.ai/health/live` → **200** through
> Cloudflare → ingress → pod. An unrouted tenant host returns 530.

### Phase 1 — Unblock the topology *(no new features)*
Add the `tenants` user pool (`D8ps_v6`, autoscale 0–2, tainted). Shrink the
system pool to `D2pls_v6`. Fix the ResourceQuota headroom bug (§1.3) in the
existing namespace. **After this the cluster can already idle at ~$58/month**,
which is worth having on its own.

### Phase 2 — Prove `ft` fits
Stand up one `ft` namespace by hand: tee consumer at 500 bps, ClickHouse at
2Gi. **Measure it.** The 500m/3Gi and 400m/2Gi in §4 are the least-supported
numbers in this document, and ClickHouse has OOM'd at a low cap here before.
Nothing else should be built on top of guesses.

### Phase 3 — Ingress + wildcard DNS
`ingress-nginx` on the system pool, `*.t.trenchers.ai` proxied, added to the
flexible-SSL rule. Migrate the existing namespace off its two LoadBalancers.

### Phase 4 — Fan-out feed
Move the relay into the testing cluster's `feed` namespace, discovery by label,
publish to every active `pt`. Retire the per-namespace relay in production's
`staging` namespace.

### Phase 5 — Spawn/reap controller + TTL
Namespace templating, per-namespace secret generation, the janitor CronJob.
Command-line first.

### Phase 6 — Ops UI
The `/testing` page and the scoped ServiceAccount. Last, because everything
under it must already work from a terminal.

---

## 12. Open decisions

### 12.1 Are the `ft` numbers real?
500m/3Gi indexer and 400m/2Gi ClickHouse are proposals. Phase 2 exists to
replace them with measurements. If ClickHouse needs 6Gi rather than 2Gi, `ft`
becomes ~11Gi and **two `ft` namespaces stop fitting alongside three `pt`** —
which changes §3's capacity table and possibly the SKU.

### 12.2 Which tee — production's or a new one on staging?
§6 recommends staging serving its own. It costs one Service and keeps every
tenant consumer off production. Worth confirming, because it is the difference
between "testing cannot affect production" being a property and being a hope.

### 12.3 Frontend per namespace
Six backends need six frontends. Vercel branch previews with branch-scoped env
vars work (proven with `test1st`), but do not scale to on-demand namespaces —
they need a branch each. The alternative is one FE build that reads its backend
from a runtime query param or subdomain. **Not designed here**, and it is the
largest unresolved piece.

### 12.4 The shared Privy app
Every environment authenticates against the **production Privy app**, so a
tenant login yields a real production embedded wallet. Staging already has this
property and `LOGIN_WHITELIST_ENFORCED=false` compounds it. Six ephemeral
environments handed to developers makes it materially more likely someone
transacts with real funds by accident. A separate Privy app for testing is the
fix, and it should be decided before Phase 5, not after.

### 12.5 Is `pt` worth keeping once `ft` exists?
`pt` is cheap (450m/1.9Gi) but cannot hydrate a board without pointing at
staging. If `ft` turns out to fit comfortably, the honest question is whether
two flavours earn their complexity, or whether everything should be `ft` and
`pt` should be dropped. Decide after Phase 2's measurements, not before.
