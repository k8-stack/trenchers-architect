# Observability infra — node & pods (obsd4)

Runbook + record for the observability/support node-pool consolidation done
**2026-08-22**, plus the **2026-08-23** Prometheus-disk expansion and the
`azure-alert-bridge` addition. Scope: the `obsd4` node pool only (the whole
observability + support tier). Lives at `TrenchersAI/infra/` (outside the code
repo). Companion files: `solana-terminal/k8s/frankfurt/NODEPOOL-MIGRATION.md`
(the how — order of ops, patches, rollback), the helm values + manifests it
touches (`monitoring-values.yaml`, `loki-values.yaml`, `tempo-values.yaml`,
`glitchtip-values.yaml`, `phoenix*`, `chatwoot/*`, …), and the separate
**`azure-alerting.md`** (the new Azure phone-call alerting that the
`azure-alert-bridge` pod belongs to).

> **Status (2026-08-23): DONE and healthy.** Consolidation from 2× `obsarm`
> (D2ps_v6) to 1× `obsd4` (D4ps_v6) succeeded; all obs+support workloads Running
> on `obsd4`, 0 restarts. Prometheus data disk expanded 32Gi→48Gi today after a
> critically-full alert. No open action. Binding ceiling to watch is **`maxPods`
> = 60** (§6 glossary), not CPU or RAM.

---

## TL;DR

- The old `obsarm` pool ran on **two** nodes for one reason only: it was
  **pod-count bound**. The old pool had a **30-pods-per-node cap** and hit
  **31/30** once CronJob pods (backups, treasury-sweep) piled up, leaving Phoenix
  `Pending` with "Too many pods". CPU was ~10% — **the second node was bought for
  pod slots, not for CPU/RAM.**
- The real *resource* driver is **memory**, not CPU: ~5.7 GiB committed and
  **~7.1 GiB peak** across the two old nodes. That is why the consolidation target
  is the **16 GB** `D4ps_v6`, **not** the cheaper low-mem `D4pls_v6` (which would
  OOM at ~99% of a 7.17 GiB peak). CPU is a non-issue for this tier.
- Fix was **one bigger node with a bigger pod cap**: 1× `obsd4`
  (`Standard_D4ps_v6`, 4 vCPU / 16 GB, ARM64) created with **`--max-pods 60`**.
  The whole obs + support stack (~28–31 pods across `monitoring` / `chatwoot` /
  `holmes`) now lives on it.
- **Live (2026-08-23 ~16:34 UTC):** CPU **~11%**, memory **~34%** (avail-based) /
  **41%** (allocatable-based), **39 / 60 pods**, all Running / 0 restarts, node
  PSI effectively zero (CPU-PSI 3.5%, MEM-PSI ~0%, IO-PSI 0.14%).
- **Result of the consolidation:** one node in place of two, **~$61/mo saved**
  (one whole D2 node banked).
- **Trade-off (accepted):** single node ⇒ **no observability/alerting failover on
  a reboot**. The obs tier is off the trade path, so this is fine — but a reboot
  briefly takes in-cluster alerting down with it.
- **Today (2026-08-23):** Prometheus data PVC **online-expanded 32Gi→48Gi** after
  it hit 87% and fired `ObservabilityVolumeCriticallyFull` (a full Prometheus
  disk stops Prometheus and takes in-cluster alerting down); `managed-premium`
  supports online expansion, no restart. New **`azure-alert-bridge`** pod added
  to the node (part of Azure phone-call alerting — see `azure-alerting.md`).

---

## 0. Node snapshot (2026-08-23 ~16:34 UTC)

**`obsd4`** · `Standard_D4ps_v6` (4 vCPU / 16 GiB, **ARM64**) ·
`aks-obsd4-14494213-vmss000000` · IP `10.224.0.129` · Mode **User** ·
label `purpose=monitoring` · **created with `--max-pods 60`** · age ~31h ·
**0 restarts** across all pods.

| Live signal | Reading | Source |
|---|---|---|
| CPU | **11.4%** | node-exporter (`10.224.0.129:9100`) |
| CPU (pool view) | **10%** | `infra_cluster` cpuPct |
| Memory | **33.6%** (MemAvailable-based) | node-exporter |
| Memory (pool view) | **41%** | `infra_cluster` memPct (allocatable-based) |
| CPU-PSI (node) | **3.5%** | `node_pressure_cpu_waiting` |
| MEM-PSI (node) | **~0.001%** | `node_pressure_memory_waiting` |
| IO-PSI (node) | **0.14%** | `node_pressure_io_waiting` |
| Pods on node | **39 / 60** | `kube_pod_info` count |

**Pod count is the binding number here — 39 of the 60-slot cap.** CPU/RAM have
huge headroom; the ceiling that can actually stop a schedule is `maxPods`.

### Pods on the node (39 total, by namespace: monitoring 18, kube-system 12, chatwoot 8, holmes 1)

**`monitoring` (18) — the observability stack**

| Pod | Kind | Placement set via | Notes |
|---|---|---|---|
| **prometheus-…-prometheus-0** | StatefulSet | **Prometheus CR** (operator-managed) | 2/2; metrics TSDB. Data PVC expanded to 48Gi today |
| **alertmanager-…-alertmanager-0** | StatefulSet | **Alertmanager CR** (operator-managed) | 2/2; in-cluster alert routing |
| monitoring-kube-prometheus-operator | Deployment | nodeSelector | reconciles the two CRs above |
| monitoring-grafana | Deployment | nodeSelector | 3/3 (grafana + 2 sidecars) |
| monitoring-kube-state-metrics | Deployment | nodeSelector | cluster object metrics |
| monitoring-prometheus-node-exporter | DaemonSet | (per-node) | this node's copy = `…-2rccw` |
| loki-0 | StatefulSet | nodeSelector | 2/2; log store, 16Gi PVC |
| tempo-0 | StatefulSet | nodeSelector | traces, 10Gi PVC |
| promtail | DaemonSet | (per-node) | this node's copy = `…-tt5wg` |
| glitchtip-web | Deployment | nodeSelector | error tracking (Sentry-compatible) |
| glitchtip-pg-0 | StatefulSet | nodeSelector | GlitchTip Postgres, 10Gi PVC |
| glitchtip-valkey | Deployment | nodeSelector | GlitchTip queue/cache |
| glitchtip-bridge | Deployment | nodeSelector | GlitchTip → chat bridge |
| phoenix | Deployment | nodeSelector | LLM tracing/eval (Arize Phoenix) |
| phoenix-pg-0 | StatefulSet | nodeSelector | Phoenix Postgres, 5Gi PVC |
| slack-thread-bridge | Deployment | nodeSelector | alert → Slack threads |
| alert-linear-bridge | Deployment | nodeSelector | alert → Linear issues |
| **azure-alert-bridge** | Deployment | nodeSelector | **added 2026-08-23**; Azure phone-call alerting (`azure-alerting.md`) |

**`chatwoot` (8) — the support stack**

| Pod | Kind | Notes |
|---|---|---|
| chatwoot-web | Deployment | support inbox UI/API |
| chatwoot-worker | Deployment | background jobs |
| chatwoot-bot | Deployment | automation bot |
| chatwoot-discord-bridge | Deployment | Discord ↔ Chatwoot |
| chatwoot-redis | Deployment | Chatwoot queue/cache |
| chatwoot-postgres-0 | StatefulSet | Chatwoot Postgres, 10Gi PVC |
| st-support | Deployment | agentic support AI service |
| support-postgres-0 | StatefulSet | st-support Postgres, 10Gi PVC |

**`holmes` (1)**

| Pod | Kind | Notes |
|---|---|---|
| holmes-api | Deployment | HolmesGPT investigation API |

**`kube-system` (12)** — DaemonSets + system pods (kube-proxy, cloud-node-manager,
azure-cns, azure-ip-masq, csi drivers, …). Housekeeping; not part of the obs tier
but they count against the 60-pod cap too.

### Monitoring/support PVCs on this tier (2026-08-23 ~16:34 UTC)

All unzoned (`managed-premium` / `managed-csi` / `default`) — see the §1 feasibility gate.

| PVC | Namespace | Capacity | Used | Used % | StorageClass |
|---|---|---|---|---|---|
| prometheus-…-prometheus-0 (data) | monitoring | **48 GiB** | 27.6 GiB | **59%** | managed-premium |
| storage-loki-0 | monitoring | 16 GiB | 11.6 GiB | **75%** | managed-premium |
| storage-tempo-0 | monitoring | 10 GiB | 1.0 GiB | 10% | default |
| data-glitchtip-pg-0 | monitoring | 10 GiB | 1.29 GiB | 13% | managed-csi |
| data-phoenix-pg-0 | monitoring | 5 GiB | 0.36 GiB | 7% | managed-csi |
| pgdata-chatwoot-postgres-0 | chatwoot | 10 GiB | 75 MiB | 1% | managed-csi |
| pgdata-support-postgres-0 | chatwoot | 10 GiB | 67 MiB | 1% | managed-csi |

**7 PVCs**, all zone-unpinned — the property that made a single-node consolidation
feasible (§1.0). Loki (75%) and Prometheus (59% post-expansion) are the two to
watch.

---

## 1. What we did (2026-08-22)

### 1.0 Feasibility gate (checked FIRST)

Before anything else: **can one node hold every disk?** Both `obsarm` nodes were
in zone `0` (non-zonal) and all 7 PVCs use unzoned classes
(`managed-csi` / `managed-premium` / `default`), so a single node in any zone can
attach every one of them. **Had any PVC been zone-pinned, one node could not hold
them all** and the consolidation would have been impossible without moving data.
This gate passed → proceed.

### 1.1 Diagnosis (measured, prod Prometheus)

| Signal | Value | Meaning |
|---|---|---|
| Pods on old pool | **31 / 30 cap** | **over the per-node cap** — Phoenix stuck `Pending` "Too many pods" |
| Trigger | CronJob pods (backups, treasury-sweep) piling up | pushed the count over 30 |
| CPU | ~10% | **not** the constraint |
| Memory committed | ~5.7 GiB | — |
| Memory **peak** | **~7.1 GiB** (7.17 GiB) across both nodes | **the real resource driver** |

**Conclusion:** the old pool was **pod-count bound, not CPU/RAM bound** — the 2nd
node existed purely for pod slots. Consolidate onto **one node with a higher pod
cap and enough RAM for the ~7.1 GiB peak.** That rules out the low-mem `D4pls_v6`
(8 GB — a 7.17 GiB peak sits at ~99%, OOM risk) and points at the **16 GB
`D4ps_v6`**.

### 1.2 The move

| | Before (`obsarm`) | After (`obsd4`) |
|---|---|---|
| Nodes | **2×** | **1×** |
| VM SKU | Standard_D2ps_v6 | **Standard_D4ps_v6** |
| Shape | 2 vCPU / 8 GB (ARM) each | **4 vCPU / 16 GB** (ARM) |
| Mode | User | User |
| Label | `purpose=monitoring` | same |
| **Pod cap** | **30 / node** (the binding limit) | **60** (`--max-pods 60`) |
| Why 2 nodes | **pod-count bound** (31 > 30) | one node, 60-slot headroom |

Pool created imperatively (documented in `provision-azure.sh`); PVCs are
regional/non-zonal so they re-attach to the new node (see §1.0).

### 1.3 Placement mechanics — plain workloads vs operator-managed

Two different mechanisms, because Prometheus and Alertmanager are **operator-
managed**:

- **~20 plain Deployments/StatefulSets** (Grafana, Loki, Tempo, GlitchTip*,
  Phoenix*, the bridges, Chatwoot*, st-support, holmes-api, kube-state-metrics,
  operator): patched the pod `nodeSelector` `agentpool: obsarm → obsd4` directly.
- **Prometheus + Alertmanager:** a StatefulSet `nodeSelector` patch is **reverted
  by the prometheus-operator**. Placement must be set on the **CRs** instead:
  ```bash
  kubectl -n monitoring patch prometheus monitoring-kube-prometheus-prometheus \
    --type=merge -p '{"spec":{"nodeSelector":{"agentpool":"obsd4"}}}'
  # …and the same for the alertmanager CR
  ```
  The helm values (`monitoring-values.yaml`) carry the same `nodeSelector` so a
  helm upgrade stays consistent.

### 1.4 Order of operations

1. Create `obsd4` pool (`--max-pods 60`, label `purpose=monitoring`).
2. Cordon both `obsarm` nodes.
3. Patch `nodeSelector` `obsarm → obsd4` on all ~20 plain Deployments/StatefulSets.
4. Patch the **Prometheus** and **Alertmanager** CRs (§1.3).
5. Verify every pod Running on `obsd4`.
6. Delete both `obsarm` nodes (banks the saving).

### 1.5 Manifest / repo changes

- `agentpool: obsarm → obsd4` in every helm values file (`monitoring-values.yaml`,
  `loki-values.yaml`, `tempo-values.yaml`, `glitchtip-values.yaml`) and manifest
  (`phoenix*`, `glitchtip-*`, `slack-thread-bridge`, `chatwoot/*`).
- `provision-azure.sh` + README topology updated; **`--max-pods 60` documented**.
- Full how/rollback in `NODEPOOL-MIGRATION.md`.

---

## 2. Before → After

| Metric | Before (2× `obsarm`) | After (1× `obsd4`) |
|---|---|---|
| Nodes | 2 | **1** |
| VM SKU | 2× D2ps_v6 (2c/8GB) | **1× D4ps_v6 (4c/16GB)** |
| Pod cap / node | 30 | **60** |
| Pod count | 31 (over cap → Phoenix `Pending`) | **39 / 60** (live 2026-08-23) |
| Bounded by | **pod slots** | pod slots (huge headroom) |
| CPU | ~10% | **~11%** (non-issue either way) |
| Memory peak | ~7.1 GiB across 2 nodes | fits the 16 GB node (~34–41% live) |
| Consolidation result | — | one node, **~$61/mo saved** |
| Failover on reboot | 2 nodes (some spread) | **none** (accepted trade-off) |

At the moment of the migration the node settled at **~13% CPU / ~28% mem,
31/60 pods**; live today (after adding Chatwoot/support workloads and
`azure-alert-bridge`) it is **~11% CPU / ~34–41% mem, 39/60 pods**.

---

## 3. Update 2026-08-23 — Prometheus disk expansion + azure-alert-bridge

### 3.1 Prometheus data PVC: 32Gi → 48Gi (online, no restart)

The Prometheus data PVC hit **87% full** and fired
**`ObservabilityVolumeCriticallyFull`**. This matters because **a full Prometheus
disk stops Prometheus — which takes in-cluster alerting down with it** (Prometheus
evaluates the alert rules). `managed-premium` supports **online expansion**, so
the PVC was grown **32Gi → 48Gi with no pod restart**. Live post-expansion:
**48 GiB, 27.6 GiB used, 59%** — comfortable again.

> Watch also **Loki at 75%** (`storage-loki-0`, 16Gi) — next most likely to fire
> the same alert. Same online-expansion path applies (`managed-premium`).

### 3.2 azure-alert-bridge added

The new **`azure-alert-bridge`** Deployment now runs on `obsd4` (started
2026-08-23 13:32 UTC, 1/1, 0 restarts). It is part of the **Azure phone-call
alerting** work — documented separately in **`azure-alerting.md`**, not here.

---

## 4. Cost (Germany West Central, Azure list, 2026-08-23)

| Item | Spec | $/mo |
|---|---|---|
| **obsd4 VM** | `Standard_D4ps_v6`, 4 vCPU / 16 GB, ARM, on-demand | **≈ $123** |
| **Total (this node)** | | **≈ $123/mo** |

Consolidation math (approximate):

- **Before:** 2× `D2ps_v6` @ ~$61/mo each ≈ **$122/mo**.
- **After:** 1× `D4ps_v6` ≈ **$123/mo**.
- **Net saving ≈ $61/mo** — one whole D2 node banked. (The single D4 costs about
  the same as the two D2s it replaced *combined*, so the saving is the second
  node's price.)
- PVCs (managed-premium/csi disks) bill separately as Azure managed disks; small
  and unchanged by the consolidation.

---

## 5. Operating rules & rollback

### 5.1 Before adding any obs/support workload — check the pod cap FIRST

The binding ceiling is **`maxPods` = 60**, fixed at pool creation and **not
changeable in place**. CPU/RAM are not the constraint. Check the count before
scheduling anything new:

```bash
kubectl get pods -A --field-selector spec.nodeName=aks-obsd4-14494213-vmss000000 | wc -l
```

If this approaches 60, you need a **new/bigger-cap pool** (or a second node), not
more CPU/RAM. **Pod slots, not compute, are the ceiling.**

### 5.2 Never patch the Prometheus/Alertmanager StatefulSet nodeSelector directly

The prometheus-operator reverts it. Patch the **CRs** (§1.3). Same for any future
move of this tier.

### 5.3 Rollback (re-add obsarm)

1. Re-add `obsarm` (2× `D2ps_v6`, label `purpose=monitoring`).
2. Revert the PR (restores `agentpool: obsarm` in values/manifests).
3. Re-patch the **Prometheus** and **Alertmanager** CRs back to `obsarm`.
4. Let workloads reschedule; verify Running.
5. Delete `obsd4`.

> Rollback re-introduces the original **pod-count** problem (30/node cap) — only
> viable if the CronJob-pod pressure that caused 31/30 is also addressed.

---

## 6. Plain-English glossary (for anyone reading this later)

- **`maxPods` (per-node pod cap)** — the maximum number of pods the kubelet will
  schedule onto one node. On AKS it is **fixed when the pool is created** and
  cannot be changed in place. It is a *count* limit, entirely separate from
  CPU/RAM: a node can sit at 10% CPU and still refuse a pod because it is at its
  pod cap. That is exactly what bit the old `obsarm` pool — **31 pods against a
  30-cap** left Phoenix `Pending` "Too many pods" even though CPU was ~10%. `obsd4`
  was created with **`--max-pods 60`** to give the whole tier room; the number to
  watch is the pod count, not utilisation.
- **operator-managed CRD (why you patch the CR, not the StatefulSet)** — Prometheus
  and Alertmanager are not managed as raw StatefulSets. The **prometheus-operator**
  owns a `Prometheus` / `Alertmanager` **Custom Resource (CR)** and continuously
  *reconciles* the StatefulSet to match it. So if you edit the StatefulSet directly
  (e.g. its `nodeSelector`), the operator **overwrites your change back** within
  seconds. To move these pods you must edit the **CR** (`kubectl patch prometheus
  …`), which the operator then propagates down. The helm values hold the same
  setting so a `helm upgrade` doesn't fight the live patch.
- **zonal vs non-zonal disks / PVC attachment** — an Azure managed disk (and the
  PVC bound to it) can be **pinned to one availability zone**; a pod using it must
  land on a node in *that* zone. A **non-zonal / regional** disk can attach to a
  node in any zone. This is why the **feasibility gate** (§1.0) came first: all 7
  of this tier's PVCs are zone-unpinned, so **one** node can attach every disk. If
  even one disk had been zone-pinned to a different zone than the others, no single
  node could mount them all and the consolidation would have been impossible.
- **OS page cache** — Linux keeps recently-read files in spare RAM so the next read
  comes from memory, not disk. It is why a node can report a chunk of "memory used"
  with no memory *problem*: page cache is reclaimable (handed back instantly if a
  program needs the RAM). Relevant here only as background — this tier is nowhere
  near memory-bound (MEM-PSI ~0), so the page cache is doing its quiet job with
  room to spare.
- **single-node failover trade-off** — with the whole observability + support tier
  on **one** node, a reboot / node rotation takes **all** of it down at once:
  Prometheus, Alertmanager, Grafana, Loki, the bridges, Chatwoot, st-support. There
  is no second node to keep alerting alive during that window. This was **accepted**
  because the obs tier is **off the trade path** (a trader-facing outage does not
  depend on it), and consolidating banked a whole node (~$61/mo). The cost is:
  during an `obsd4` reboot you are briefly **blind** — in-cluster alerting is down
  with everything else. (Azure phone-call alerting via `azure-alert-bridge` is a
  partial out-of-band mitigation — see `azure-alerting.md`.)
- **PSI (Pressure Stall Information)** — % of wall-time tasks were *stalled waiting*
  on a resource (CPU / memory / IO). It is the app-facing "is this resource
  actually hurting me?" signal, more meaningful than raw utilisation. On `obsd4`
  all three are effectively zero (CPU-PSI 3.5%, MEM-PSI ~0%, IO-PSI 0.14%) — the
  node is not resource-stressed; its only real limit is the **pod count**.
