# Staging app pool infra — staging environment node (stagingarm)

Runbook + record for the **`stagingarm`** node pool in the TrenchersAI production
AKS cluster (`franktrench-production`, Germany West Central / Frankfurt). Scope:
the node that hosts the **`staging` namespace** — the full staging environment,
which runs *inside* the prod cluster on its own tainted pool. Lives at
`TrenchersAI/infra/` (outside the code repo). Companion files in the code repo:
everything under `solana-terminal/k8s/staging/`. Sister doc:
[stgdata.md](stgdata.md) (the dedicated data node the DB + indexer split off to).

> **Status (2026-08-25): healthy, and now app-tier only.** Until 2026-08-25
> `stagingarm` ran the **entire** staging namespace (app **and** data). On
> 2026-08-25 the data tier (`clickhouse-0` + `st-indexerd`) was split off onto a
> dedicated [stgdata](stgdata.md) `E4ps_v6` node, leaving `stagingarm` to run the
> app tier (api / ws / botd / ai) plus the staging Postgres + Redis. Node is
> Ready, comfortably under-utilised (~17% CPU / ~25% mem). Watch-triggers in §5.

---

## TL;DR

- Staging is **not a separate cluster** — it's the `staging` namespace running
  inside `franktrench-production`, isolated onto a **tainted** ARM64 pool:
  `stagingarm` / `Standard_D4ps_v6` (4 vCPU / **16 GB**), taint
  `staging=true:NoSchedule`, label `workload=staging`.
- Since the **2026-08-25 data-tier split** ([stgdata.md](stgdata.md)),
  `stagingarm` runs the **app tier only**: `st-api`, `st-ws-server`, `st-botd`,
  `st-ai`, plus the staging **`postgres-0`** and **`redis-0`** StatefulSets and
  the `st-ai-summary-prewarm` CronJob.
- Removing ClickHouse (5Gi) + st-indexerd (8Gi) freed **~13 GiB** of the 16 GB
  node, so the app tier now sits on it with large headroom.
- The whole namespace is governed by one `ResourceQuota staging-memory`
  (**32Gi req / 40Gi lim** as of 2026-08-25) spanning **both** staging nodes —
  raised from 12/24 in the split so the data pods fit on `stgdata`.
- **Staging cost policy is "no burn":** `ST_PAID_RPC=off`, `WALLET_SOURCE=off`,
  history/heal/backfill lanes pinned off — nobody trades on staging, so it must
  not spend Helius/provider credits. The indexer takes its feed from prod's tee
  ([stgdata.md](stgdata.md) §2), not its own subscription.
- **Live (2026-08-25):** node CPU **~17%** / mem **~25%**; every app pod tiny
  (largest is st-botd at 227m / 160 MiB). Deliberate headroom.
- **Cost:** `D4ps_v6` ≈ **$123/mo** on-demand + two small 8 GiB PVCs.

---

## 0. Node snapshot (2026-08-25 — live)

**`stagingarm`** · `Standard_D4ps_v6` (4 vCPU / 16 GB, ARM64) ·
`aks-stagingarm-20473397-vmss000000` (IP `10.224.0.187`) · **User** mode ·
**tainted `staging=true:NoSchedule`** (label `workload=staging`) · hosts the
staging app tier · node age ~2d5h · **node CPU ~17% / MEM ~25%** (node-exporter).
Allocatable **3860m CPU / 14.85 GiB**.

### Pods on the node (app tier)

| Pod | Type | CPU req→lim | Mem req→lim | Live | Notes |
|---|---|---|---|---|---|
| **postgres-0** | StatefulSet | 50m → 1 | 2Gi → 4Gi | 34m / 481 MiB | staging Postgres; PVC `pgdata-postgres-0` |
| **redis-0** | StatefulSet | 50m → 500m | 512Mi → 2Gi | 39m / 483 MiB | staging cache; PVC `redis-data-redis-0` |
| **st-api** (`…-ndqq7`) | Deployment | 100m → 1 | 256Mi → 1Gi | 93m / 453 MiB | HTTP API |
| **st-botd** (`…-br6bd`) | Deployment | 200m → 500m | 128Mi → 512Mi | 227m / 160 MiB | trade engine |
| **st-ai** (`…-48xv5`) | Deployment | 100m → 500m | 128Mi → 512Mi | 2m / 292 MiB | Python AI service |
| **st-ws-server** (`…-l5shh`) | Deployment | 50m → 500m | 64Mi → 256Mi | 66m / 13 MiB | WebSocket push |
| **st-ai-summary-prewarm** | CronJob | 50m → 250m | 128Mi → 256Mi | (Completed) | periodic prewarm job |
| promtail / node-exporter / csi-* / kube-proxy / … | DaemonSets (tolerant) | ≤150m each | small | — | housekeeping — tolerate the `staging` taint |

> `clickhouse-0` and `st-indexerd` **used to** run here too — they moved to
> [stgdata](stgdata.md) on 2026-08-25.

### Storage on this node

| PVC | Capacity | Class | For |
|---|---|---|---|
| `pgdata-postgres-0` | 8 GiB | `managed-premium` | staging Postgres |
| `redis-data-redis-0` | 8 GiB | `managed-premium` | staging Redis |

(ClickHouse's 64 GiB PVC moved with it to `stgdata`.)

---

## 1. What runs here, and why it's a tainted pool

Staging shares the prod cluster to save the cost/ops of a second control plane,
but it must never contend with prod workloads for a node. The
**`staging=true:NoSchedule` taint** (with the matching toleration only on staging
pods + tolerant daemonsets) guarantees:

- staging pods land **only** on `stagingarm` (and now `stgdata`), never on a prod
  node, and
- prod pods never land on the staging nodes.

Staging images are built **arm64-only**, so the pool is ARM (`D4ps_v6`). The
`workload=staging` label is the `nodeSelector` target; app pods also pin
`kubernetes.io/arch: arm64` where relevant.

---

## 2. The 2026-08-25 data-tier split (why this node changed)

Until 2026-08-25 this single 16 GB node ran the **whole** staging namespace —
app tier plus `clickhouse-0` and `st-indexerd`. That crowding forced two
compromises: ClickHouse capped at a 5Gi limit / 4GB server cap (chronic Code 241
OOMs), and the indexer sampling prod's tee at only **25%** to avoid an OOM loop.

The fix was to give the **data tier its own node**
([stgdata.md](stgdata.md), `E4ps_v6` 32 GB) and repoint those two pods'
`nodeSelector`/`tolerations` to `workload=staging-data`. Effect on `stagingarm`:

| | Before split | After split |
|---|---|---|
| Tenants | app tier **+** clickhouse **+** indexer | **app tier only** |
| Mem requests used | ~11.3 GiB (near the old 12Gi quota) | **~3.1 GiB** |
| Node mem | crowded | **~25%**, large headroom |

The namespace `ResourceQuota staging-memory` was raised **12Gi/24Gi → 32Gi/40Gi**
in the same change (it spans both nodes now — see [stgdata.md](stgdata.md) §1.4).

---

## 3. Staging "no-burn" policy (why the app tier is cheap to run)

Nobody trades on staging, so it is pinned to spend **zero** provider credits —
this is why the pods are so small:

- **`ST_PAID_RPC=off`** — every paid RPC lane resolves no endpoint and takes its
  keyless path.
- **`WALLET_SOURCE=off`**, **`HOLDER_SOURCE=off`**, and the
  history/heal/backfill lanes (`TRADE_BACKFILL`, `CATCHUP`, `GAP_HEAL`,
  `HISTORY_HEAL`, `COHORT_BACKFILL`) pinned **off**.
- The indexer's chain feed comes from **prod's tee**, not a Helius subscription
  ([stgdata.md](stgdata.md) §2).

Cost of the cut: staging cards keep provisional ages/cohorts and blank holder
stats — display-only degradation, acceptable for a non-trading environment. Flip
any single lane back on temporarily to test it, then flip back.

---

## 4. Cost (Germany West Central, Azure list, 2026-08-25)

| Item | Spec | $/mo |
|---|---|---|
| **stagingarm VM** | `Standard_D4ps_v6`, 4 vCPU / 16 GB, ARM, on-demand | **≈ $123** |
| postgres PVC | 8 GiB `managed-premium` | cents/day |
| redis PVC | 8 GiB `managed-premium` | cents/day |

The data-tier split **added** a node ([stgdata.md](stgdata.md), ~$171/mo) rather
than moving cost off this one — `stagingarm` keeps running the app tier. Net
staging footprint is now two nodes (~$294/mo) for prod-parity data fidelity.

---

## 5. Watch-triggers / open follow-ups

- [ ] With the data tier gone, `stagingarm` is **~75% idle**. If it stays that
      way, consider a smaller SKU (e.g. `D2ps_v6`, 2 vCPU / 8 GB, ~$61/mo) — but
      confirm the app-tier peak (deploy-time image pulls + st-ai + botd) fits 8 GB
      first, and that a single-node pool can absorb a rotation.
- [ ] Cluster-autoscaler `min1/max2` so a rotation self-heals (same single-node
      lesson as the other data pools — [dataarm4.md](dataarm4.md) §2).
- [ ] Fold `stagingarm` into the parked cluster-PSI Grafana dashboard.

---

## 6. Plain-English glossary

- **Namespace, not a cluster** — "staging" here is a Kubernetes *namespace*
  (`staging`) living inside the production cluster, isolated by a node taint, not
  a separate cluster. It shares the control plane and networking but never the
  compute nodes.
- **Taint / toleration** — the `staging=true:NoSchedule` taint is a "keep out"
  sign on the staging nodes; only pods carrying the matching toleration may land
  there. It's what keeps staging and prod workloads from ever sharing a node in
  the shared cluster.
- **App tier vs data tier** — the split this doc records. The **app tier**
  (api / ws / botd / ai, stateless, small) stays on `stagingarm`; the **data
  tier** (ClickHouse + the indexer, stateful, memory-heavy) moved to the
  dedicated [stgdata](stgdata.md) node so each can be sized for its own shape.
- **No-burn policy** — staging deliberately runs with all paid RPC/provider lanes
  off and takes its chain feed from prod's tee, because no real trading happens
  there and provider credits are the fleet's biggest variable cost.
- **The `p` in the SKU** — `D4ps_v6` = **ARM64 (Ampere)** silicon; staging images
  are arm64-only, so the pool must be ARM.
