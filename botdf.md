# botd infra — dedicated trade-engine node (botdf)

Runbook + record for the **st-botd** node migration done **2026-08-21**: moving
the automated trading bot engine off the shared ARM app node onto its own
**dedicated x86 compute-optimised** node pool. Scope: `botdf` pool and st-botd
only. Lives at `TrenchersAI/infra/` (outside the code repo). Companion file in the
code repo: `solana-terminal/k8s/frankfurt/cluster/NODEPOOL-MIGRATION.md` (the how),
plus `deployments.yaml` and `provision-azure.sh` (the config).

> **Status (2026-08-23): DONE and healthy.** st-botd runs alone on `botdf`,
> **0 restarts**, node **2d** old, Ready. No open action required.

---

## TL;DR

- st-botd is the **trade hot path** — decide → sign → Jito submit — a
  **CPU-bound, latency-sensitive** loop. On the shared 2-vCPU ARM `servearm` node
  it contended for cores with st-api/st-ws and had no blast-radius isolation.
- Fix was **dedicated fast cores + isolation**: moved it onto its own
  **`Standard_F2als_v6`** node (2 vCPU / 4 GB, **x86/amd64, compute-optimised
  F-series**), **tainted `workload=botd:NoSchedule`** so nothing else lands there.
- Because the rest of the fleet is arm64, this required building a **multi-arch
  (arm64 + amd64) container image** for st-botd — the x86 kubelet on `botdf`
  pulls the amd64 variant automatically.
- **Live (2026-08-23 16:34 UTC):** node **CPU ~35% / MEM ~49%**, node
  **CPU-PSI 4.6% / IO-PSI ~0.07%**; st-botd container **~0.58 core** (of 2),
  **~415 MiB** working set, pod **CPU-PSI 3.7% / MEM-PSI 0%**. Plenty of headroom.
- **Cost:** node `F2als_v6` ≈ **$107/mo** on-demand. This is the price of
  isolating the trade engine on dedicated fast cores — a deliberate trade-path
  reliability investment. **A single-replica trade engine must NOT run on Spot.**

---

## 0. Node snapshot (2026-08-23 16:34 UTC)

**`botdf`** · `Standard_F2als_v6` (2 vCPU / 4 GiB) · x86 / amd64 · **User** mode ·
tainted **`workload=botd:NoSchedule`** · node `aks-botdf-15749684-vmss000000`
(internal IP `10.224.0.207`) · Ready, age 2d · dedicated to st-botd only ·
now **CPU 35% / MEM 49%**.

### What runs on the node
| Pod | Type | Node | Notes |
|---|---|---|---|
| **st-botd** | Deployment | botdf | the automated trading bot engine — the **only** real workload here |
| promtail / csi-* / kube-proxy / cloud-node-manager / node-exporter / azure-ip-masq / azure-cns | DaemonSets | botdf | housekeeping only |

Nothing else schedules here: the `workload=botd:NoSchedule` taint repels every pod
that lacks a matching toleration, and st-botd carries a matching
`nodeSelector`/toleration (`workload=botd`), so it is the sole tenant.

### st-botd live behaviour (2026-08-23 16:34 UTC)
| Dimension | Reading | Verdict |
|---|---|---|
| Container CPU | **~0.58 core** of 2 | comfortable headroom |
| Container memory (working set) | **~415 MiB** of 4 GiB node | light |
| Pod CPU-PSI | **3.7%** | benign |
| Pod MEM-PSI | **0%** | no memory pressure |
| Node CPU busy | **~35%** | fits 2 cores with room |
| Node memory | **~49%** | fine |
| Node CPU-PSI | **4.6%** | no core starvation |
| Node IO-PSI | **~0.07%** | not disk-bound |
| Restarts | **0** | stable |

---

## 1. What we did (2026-08-21)

### 1.1 Why move it

st-botd is the **trade hot path**: it decides a trade, signs it, and submits via
Jito — a tight, latency-sensitive loop where per-core speed and freedom from
noisy-neighbour contention directly affect execution quality. On the shared
2-vCPU **ARM** `servearm` node it ran **alongside st-api and st-ws** and fought
them for the same two cores. It needed:

- **Dedicated, fast compute cores** for the signing/submit path.
- **Isolation from the rest of the app tier** — blast-radius separation so a spike
  in the API/WS tier can't steal cycles from the trade engine (and vice-versa).

### 1.2 Why x86 (F-series), not ARM

The **F-series `alsv6`** SKUs are **compute-optimised** with **high per-core
performance**, which is what the latency-sensitive signing/submit path wants —
versus the general-purpose D-series the rest of the fleet uses. Choosing x86 for
this one node is what forced the multi-arch image (§1.4).

### 1.3 The move

| | Before (`servearm`) | After (`botdf`) |
|---|---|---|
| VM SKU | Standard_D2ps_v6 | **Standard_F2als_v6** |
| Shape | 2 vCPU / (ARM), **shared** | **2 vCPU / 4 GB (x86/amd64)**, dedicated |
| Family | general-purpose (D) | **compute-optimised (F)** |
| Co-tenants | st-api, st-ws (+ st-botd) | **st-botd only** |
| Isolation | none (shared pool) | **`workload=botd:NoSchedule` taint** |
| Mode | — | User |

After the move, `servearm` was left running only the lighter st-api/st-ws/st-ai
(which were themselves later moved to `apparm` — see `apparm.md` /
`NODEPOOL-MIGRATION.md`).

### 1.4 Manifest changes (`deployments.yaml` / `provision-azure.sh`)

| Setting | Before | After | Why |
|---|---|---|---|
| st-botd `nodeSelector` | `agentpool=servearm` | **`workload=botd`** | pins onto the tainted `botdf` node (matching toleration) |
| st-botd resources | ~200m / 1 | **bumped** | give the trade loop real, guaranteed cores |
| container image | arm64-only | **multi-arch (arm64 + amd64)** | the x86 `botdf` kubelet pulls the amd64 variant automatically |
| pool provisioning | — | **`botdf` pool added** | `provision-azure.sh` creates the `F2als_v6` User pool with the `workload=botd:NoSchedule` taint |

---

## 2. Order of operations (⚠️ this matters)

The **multi-arch image must exist BEFORE** st-botd's rollout targets `botdf`. If
the pool or the amd64 image isn't ready when the rollout starts, st-botd has
nowhere it can run (no arm64 node matches the new selector, no amd64 image for the
new node) → the pod goes **Pending / unschedulable** → the deploy fails.

Correct sequence:

1. **Build + push** the multi-arch (arm64 + amd64) st-botd image.
2. **Create the pool:**
   ```bash
   az aks nodepool add \
     --cluster-name franktrench-production \
     --name botdf \
     --node-vm-size Standard_F2als_v6 \
     --node-count 1 \
     --mode User \
     --node-taints workload=botd:NoSchedule
   ```
3. **Roll st-botd.** Its `Recreate` strategy tears down the old pod and schedules
   the new one onto `botdf`; the amd64 image is pulled automatically.
4. **Verify** st-botd is `Running` on `aks-botdf-*`.

---

## 3. Rollback

Fully reversible; the arm64 image still exists, so st-botd can run on `servearm`
immediately again:

1. **Revert the PR** — restores the arm64-only build, the `agentpool=servearm`
   nodeSelector, and the old resource requests/limits.
2. **Redeploy** — st-botd schedules straight back onto `servearm`.
3. **Delete the pool** once healthy:
   ```bash
   az aks nodepool delete --cluster-name franktrench-production --name botdf
   ```

---

## 4. Cost (Germany West Central, Azure list, 2026-08-23)

| Item | Spec | $/mo |
|---|---|---|
| **botdf VM** | `Standard_F2als_v6`, 2 vCPU / 4 GB, x86, on-demand | **≈ $107** |

Context:
- This is a **deliberate trade-path reliability investment** — the cost of giving
  the trade engine dedicated, fast, isolated compute rather than letting it fight
  the app tier for cores on a shared node.
- **Do NOT run this on Spot.** st-botd is a **single-replica** trade engine; a
  Spot eviction would drop the trade hot path. Stay on-demand.
- No managed data disk is attached to this pool (st-botd is stateless / CPU-bound),
  so there is no disk line item.

---

## 5. Plain-English glossary (for anyone reading this later)

- **Node taint + toleration** — a **taint** on a node (here
  `workload=botd:NoSchedule`) is a "keep out" sign: the scheduler won't place a pod
  on it unless that pod carries a matching **toleration** (a permission slip).
  Paired with a `nodeSelector`/label (`workload=botd`), it means st-botd is the
  *only* app pod that can land on `botdf`, and it lands *nowhere else* — that's how
  we get a dedicated, isolated node.
- **Multi-arch container image** — one image tag that bundles builds for multiple
  CPU architectures (here **arm64** and **amd64**). When a node pulls it, its
  kubelet automatically selects the variant matching the node's CPU. The rest of
  the TrenchersAI fleet is arm64, but the `botdf` node is x86 (amd64), so st-botd
  had to become multi-arch — otherwise the x86 node would have no image to run and
  the pod would be stuck Pending.
- **Compute-optimised (F) vs general-purpose (D) vs memory-optimised (E)** — Azure
  VM families tuned for different ratios. **F-series** (used here) has the highest
  CPU-per-GB and fast cores — best for CPU-bound, latency-sensitive work like the
  trade loop. **D-series** is a balanced default (the rest of the app fleet).
  **E-series** is memory-heavy — used for ClickHouse, which needed RAM for page
  cache (see `clickhouse.md`). Same idea, opposite pick: botd is compute-bound, so
  it went to F; ClickHouse was memory-bound, so it went to E.
- **Trade hot path** — the latency-critical sequence st-botd runs on every trade:
  **decide → sign → Jito submit**. Every millisecond and every stolen CPU cycle
  here can affect whether a trade lands well, which is why it gets its own fast,
  uncontended cores.
- **Blast-radius isolation** — putting the trade engine on its own node so a
  problem elsewhere (a traffic spike on st-api/st-ws, a memory leak, an OOM) can't
  spill over and degrade trading — and vice-versa. The taint is the mechanism that
  enforces it.
- **PSI (Pressure Stall Information)** — % of wall-time a workload's tasks were
  *stalled waiting* on a resource. **CPU-PSI** = waiting for a free core,
  **MEM-PSI** = waiting on memory, **IO-PSI** = waiting on disk. It's the
  app-facing "is this resource actually hurting me?" signal. For st-botd today all
  three are low (pod CPU-PSI 3.7%, MEM-PSI 0%; node IO-PSI ~0.07%) — the dedicated
  node gave it the cores it was missing on the shared one.
