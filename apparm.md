# apparm infra — app-tier node pool (apparm)

Runbook + record for the **app-tier node-pool migration** done **2026-08-22**
(`servearm` → `apparm`), and the **autoscaler fix** applied **2026-08-23** after a
single-node scale-up incident. Scope: the `apparm` System pool only — the node that
runs the stateless app tier (`st-api`, `st-ws-server`, `st-ai`). Lives at
`TrenchersAI/infra/` (outside the code repo). Companion file in the code repo:
`solana-terminal/k8s/frankfurt/cluster/NODEPOOL-MIGRATION.md` (the how) and
`solana-terminal/k8s/frankfurt/.../deployments.yaml` (the config).

> **Status (2026-08-23): DONE and healthy.** The migration gave us zero-downtime
> deploys; the 2026-08-23 `Pending`-pod incident is fixed by enabling the
> cluster-autoscaler (min 1 → max 3). No open action required; watch-triggers in §5.

---

## TL;DR

- The app tier (`st-api`/`st-ws-server`/`st-ai`) was on **`servearm`** — 2×
  `Standard_D2ps_v6` (2 vCPU / 8 GB ARM). With the right-sized `st-api` (CPU request
  = 1 core), a 2-core node was **full**, forcing `st-api` to deploy with
  `maxSurge 0 / maxUnavailable 1` (terminate-then-create) = a **downtime gap on
  every deploy** (it hung the 2026-08-01 deploys).
- Fix was **cores, not RAM**: moved to **`apparm`** — 1× `Standard_D4pls_v6`
  (**4 vCPU / 8 GB ARM**, "low-mem" D-series). 4 cores leave ~1.9 free after
  app+system, enough for a **surge pod on the same node**, so `maxSurge 1 /
  maxUnavailable 0` now gives **zero-downtime deploys**.
- Chose **D4pls (low-mem, 2 GB/vCPU)** over D4ps (balanced, 4 GB/vCPU): the app tier
  is **memory-light** — it needed cores, not RAM.
- **Incident (2026-08-23):** the single-node design gave zero-downtime deploys but
  **no scale-up room**. `st-api`'s HPA (min 1 / max 6) scaled up under load; one
  D4pls (~3.86 cores allocatable) could not fit 6 `st-api` + `st-ws` + `st-ai` +
  system → **2 pods `Pending`, app tier degraded** until caught.
- **Fix (2026-08-23):** `--enable-cluster-autoscaler --min-count 1 --max-count 3`
  on `apparm`. HPA scale-up now triggers a new node, `Pending` clears, scales back
  to 1 when quiet. Also buys **node-failure HA** whenever at ≥2 nodes.
- **Cost:** `D4pls_v6` in Germany West Central ≈ **$108–126/mo per node** on-demand
  (baseline ~1 node ≈ **$126/mo**; scales with demand up to 3 nodes — see §6).

---

## 1. Node snapshot (live, 2026-08-23)

**`apparm`** · `Standard_D4pls_v6` (4 vCPU / 8 GiB, ARM64, "low-mem" D-series) ·
`aks-apparm-36946382-vmss000002` (internal IP `10.224.0.179`) · **Mode: System** ·
cluster-autoscaler **min 1 / max 3** · node age ~13h · **Ready, 0 restarts**.

### Live readings (Prometheus, franktrench-production, 2026-08-23)
| Dimension | Reading | Note |
|---|---|---|
| Node CPU | **~36% instant / ~33% 1h-avg** | elevated — HPA has `st-api` at **3 replicas** right now (see below) |
| Node memory | **~27%** (MemAvailable-based) | low — the pool is memory-light by design |
| CPU-PSI (node) | **~4.7%** | benign, no core starvation |
| MEM-PSI (node) | **~0.002%** | none |
| IO-PSI (node) | **~0.04%** | none (stateless tier, no data disk) |
| Quiet baseline (per migration record) | CPU ~11% / mem ~21% | steady-state when HPA is at 1 replica |

The **~36% CPU right now is the design working as intended**: the `st-api` HPA has
scaled to **3 replicas**, all co-resident on this single node, and they still fit.
CPU is dominated by the app tier, not system overhead.

### Pods on the node (live 2026-08-23)
| Pod | Type | ~CPU (5m) | Notes |
|---|---|---|---|
| **st-api** ×3 | Deployment (HPA min1/max6) | 0.37 / 0.34 / 0.30 c | HPA scaled to 3 under load |
| **st-ws-server** | Deployment | 0.15 c | websocket fan-out |
| **st-ai** | Deployment | ~0.002 c | idle at read time |
| promtail / metrics-server / csi-* / kube-proxy / node-exporter / azure-ip-masq / azure-cns / cloud-node-manager | DaemonSets + system | ≤0.014 c each | kube-system housekeeping |

Sum of app-tier CPU ≈ **1.2 cores of 4** at read time ⇒ the observed ~30–36% node
CPU. Memory stays low throughout — this pool trades RAM for cores on purpose.

---

## 2. What we did — the migration (2026-08-22)

### 2.1 Why move off `servearm`
`servearm` was 2× `D2ps_v6` (2 vCPU / 8 GB ARM). After `st-api` was right-sized to a
**1-core CPU request**, a 2-core node had no room for a **second (surge) `st-api`
pod** during a rolling deploy. Kubernetes therefore had to deploy `st-api` with
`maxSurge 0 / maxUnavailable 1` — **terminate the old pod first, then create the new
one** — which opens a **downtime gap on every deploy**. This hung the **2026-08-01**
deploys. A 4-core node leaves ~1.9 cores free after app + system, enough to schedule
the surge pod **on the same node**, unlocking `maxSurge 1 / maxUnavailable 0` =
**zero-downtime deploys**.

### 2.2 Why `D4pls` (low-mem) not `D4ps` (balanced)
The app tier is **memory-light** — it was CPU-request-bound, not RAM-bound. `D4pls_v6`
is the "low-mem" D-series at **2 GB/vCPU** (8 GB on 4 vCPU) vs `D4ps_v6`'s **4 GB/vCPU**
(16 GB). Same 4 cores, half the RAM, lower price — the right trade for a tier that
needs **cores, not RAM**.

### 2.3 Why `--mode System`
`servearm` was the cluster's **only System pool**. `apparm` was created `--mode System`
to **take over that role before `servearm` was deleted** (a cluster must keep at least
one System pool for kube-system).

### 2.4 The move
| | Before (`servearm`) | After (`apparm`) |
|---|---|---|
| VM SKU | `Standard_D2ps_v6` | **`Standard_D4pls_v6`** |
| Shape | 2 vCPU / 8 GB (ARM) | **4 vCPU / 8 GB (ARM, low-mem)** |
| Node count | 2 | **1** (later autoscale 1→3, see §4) |
| Mode | System | **System** (role transferred) |
| Runs | app tier + kube-system | **app tier + kube-system** |

### 2.5 Manifest changes (`deployments.yaml`)
| Setting | Before | After | Why |
|---|---|---|---|
| `st-api` nodeSelector | `servearm` | **`apparm`** | move to the 4-core node |
| `st-ws-server` nodeSelector | `servearm` | **`apparm`** | " |
| `st-ai` nodeSelector | `servearm` | **`apparm`** | " |
| `st-api` deploy strategy | `maxSurge 0 / maxUnavailable 1` | **`maxSurge 1 / maxUnavailable 0`** | **zero-downtime deploys** (surge pod fits) |
| `st-ws-server` memory req→lim | 384Mi → 768Mi | **512Mi → 1Gi** | headroom |
| `st-ai` CPU limit | 500m | **1** | more burst |
| `st-ai` memory req→lim | 128Mi → 512Mi | **512Mi → 1Gi** | headroom |

---

## 3. The incident — single-node had no scale-up room (2026-08-23)

The 1-node design delivered zero-downtime deploys but **not scale-up headroom**.

- `st-api`'s **HPA is min 1 / max 6**. Under load it scaled up.
- A single `D4pls_v6` has **~3.86 cores allocatable**. It **cannot fit 6 `st-api`
  replicas + `st-ws-server` + `st-ai` + kube-system**.
- Result: **2 `st-api` pods sat `Pending`** (unschedulable), and the app tier ran
  **degraded** until caught.

Root cause: an HPA that can request more replicas than a fixed single node can hold,
with **no node-level autoscaler** to add capacity.

---

## 4. The fix — enable the cluster-autoscaler (2026-08-23)

Applied live and mirrored to the repo:

```
az aks nodepool update \
  --cluster-name franktrench-production \
  --resource-group franktrench-production \
  --name apparm \
  --enable-cluster-autoscaler --min-count 1 --max-count 3
```

| | Before | After |
|---|---|---|
| apparm node count | fixed **1** | **autoscale 1 → 3** |
| HPA scale-up under load | pods stuck **`Pending`** | autoscaler **adds a node**, `Pending` clears |
| Quiet state | 1 node | scales **back to 1** |
| Node-failure HA | none (single node) | **yes whenever at ≥2 nodes** |

**Why `max-count 3`, not 2:** `st-api`'s HPA max is **6**. Three `D4pls` nodes give
headroom for **6 replicas + a deploy surge**; two nodes would re-hit the `Pending`
wall at peak.

**Prevention:** the new Azure **"pods Pending / unschedulable"** infra alert now pages
the instant this recurs.

The autoscaler (adds/removes **nodes** to fit pods) works **with** the HPA (adds/removes
**pods** to fit load): HPA scales `st-api` replicas up → autoscaler notices `Pending`
pods → adds a node → `Pending` clears; load drops → HPA scales replicas down →
autoscaler drains and removes the extra node.

---

## 5. Open follow-ups / watch-triggers
- [ ] Confirm the autoscaler actually adds a 2nd/3rd node under the **next** real HPA
      peak (watch for `Pending` `st-api` pods clearing within the scale-up window).
- [ ] Keep the **"pods Pending / unschedulable"** Azure alert active — it is the
      canary for this failure mode recurring.
- [ ] If `st-api`'s HPA `max` is ever raised above 6, re-check that `max-count 3`
      still covers `6×st-api + st-ws + st-ai + system` (or bump `max-count`).

---

## 6. Cost (Germany West Central, Azure list, 2026-08-23)

| Item | Spec | ~$/mo |
|---|---|---|
| **apparm node** | `Standard_D4pls_v6`, 4 vCPU / 8 GB, ARM, on-demand | **~$108–126** |
| **Baseline (1 node)** | autoscaler floor `min-count 1` | **≈ $126/mo** |
| **Peak (up to 3 nodes)** | transient during HPA scale-up | up to ~3× the per-node rate **while scaled** |

Notes:
- Cost **scales with demand**: the pool sits at 1 node most of the time and only adds
  nodes during load spikes, so the **effective** monthly cost is near the 1-node
  baseline plus the cost of the hours spent scaled up.
- Compared to the old `servearm` (2× `D2ps_v6`), the app tier now runs on a single
  larger node at quiet times — the win is **zero-downtime deploys + scale-up HA**, not
  a raw cost cut.
- Figures are **approximate** Azure list prices; treat as ballpark, not billing.

---

## 7. Rollback

If the migration must be reversed:

```
# 1. Re-create the old System pool
az aks nodepool add \
  --cluster-name franktrench-production --resource-group franktrench-production \
  --name servearm --mode System --node-vm-size Standard_D2ps_v6 \
  --enable-cluster-autoscaler --min-count 1 --max-count 2
# 2. Revert the deployments.yaml PR (nodeSelector servearm, maxSurge 0/maxUnavailable 1, old resources)
# 3. Redeploy the app tier
# 4. Delete apparm
```

---

## 8. Plain-English glossary (for anyone reading this later)

- **Low-mem vs balanced D-series (`D4pls` vs `D4ps`)** — Azure's D-series comes in
  RAM ratios. **`D4pls_v6`** is the **low-memory** variant: 4 vCPU with **2 GB/vCPU =
  8 GB**. **`D4ps_v6`** is the **balanced** variant: same 4 vCPU but **4 GB/vCPU =
  16 GB**. Same cores, different RAM (and price). The app tier is memory-light, so we
  picked the low-mem `pls` to pay for **cores, not RAM**.
- **`maxSurge` / `maxUnavailable` & zero-downtime deploys** — the two knobs on a
  Kubernetes rolling update. **`maxSurge`** = how many **extra** pods it may create
  above the desired count while rolling; **`maxUnavailable`** = how many existing pods
  it may take down at once. `maxSurge 1 / maxUnavailable 0` = **create the new pod
  first, wait for it Ready, then remove the old** → no gap (**zero-downtime**). The
  opposite, `maxSurge 0 / maxUnavailable 1`, **terminates first, then creates** → a
  **downtime gap**. You can only afford `maxSurge 1` if the node has room for the
  extra pod — which is exactly why the app tier needed a 4-core node.
- **Cluster-autoscaler vs HPA** — two different autoscalers that work together. The
  **HPA (Horizontal Pod Autoscaler)** adds/removes **pod replicas** to match load
  (here `st-api` min 1 / max 6). The **cluster-autoscaler** adds/removes **nodes**
  to make sure those pods have somewhere to run (here `apparm` min 1 / max 3). Without
  the cluster-autoscaler, the HPA can ask for more pods than a fixed node can hold →
  pods stuck **`Pending`** (the 2026-08-23 incident).
- **System vs User node pool** — every AKS cluster needs at least one **System**
  pool, which is allowed to host the critical **kube-system** pods (CoreDNS, metrics,
  etc.). **User** pools host only application workloads. `apparm` was created
  `--mode System` to inherit that role from `servearm` before `servearm` was deleted,
  so the cluster never lost its System pool.
- **PSI (Pressure Stall Information)** — % of wall-time a node's tasks were *stalled
  waiting* on a resource. **CPU-PSI** = waiting for a free core, **MEM-PSI** =
  waiting on memory, **IO-PSI** = waiting on disk. It's the app-facing "is this
  resource actually hurting me?" signal — more meaningful than raw utilisation %.
  On `apparm` all three are near zero (§1), i.e. the node is comfortable even at ~36%
  CPU with 3 `st-api` replicas.
