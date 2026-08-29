# Data pool infra — indexer + redis node (dataarm4)

Runbook + record for the **`dataarm4`** node pool in the TrenchersAI production
AKS cluster (`franktrench-production`, Germany West Central / Frankfurt). Scope:
the dedicated data pool that runs the chain indexer (`st-indexerd`) and the trade
cache (`redis-0`). Lives at `TrenchersAI/infra/` (outside the code repo). Companion
file in the code repo: `solana-terminal/k8s/frankfurt/NODEPOOL-MIGRATION.md` (the
how — full command log), plus `deployments.yaml` (indexer) and
`k8s/frankfurt/data/redis.yaml` (the redis StatefulSet, applied manually).

> **Status (2026-08-23): DONE and verified healthy.** st-indexerd was moved to its
> own dedicated `dataarm4` (D4ps_v6) pool after the **2026-08-19** rotation
> incident, then redis was **re-co-located** onto it and the old shared `dataarm`
> pool **deleted** (2026-08-21). Both pods run on `aks-dataarm4-40860718-vmss000000`,
> Ready, 0 restarts, feed flowing (§0). One open follow-up: enable cluster-autoscaler
> min1/max2 so a rotation self-heals (§6).

---

## TL;DR

- Two stateful data workloads — **st-indexerd** (the chain indexer, a **singleton**
  with a leader-lock) and **redis** (the trade cache) — now share one dedicated,
  **tainted** ARM64 node: `dataarm4` / `Standard_D4ps_v6` (4 vCPU / 16 GB).
- They got here after a **2026-08-19 incident**: a rotation on the old single-node
  `dataarm` pool (2-vCPU `E2ps_v6`) evicted **both** pods, they could not both fit
  back on one 2-vCPU node → **redis-0 went Pending**, **st-indexerd returned 503**.
- **Durable fix:** move the CPU-heavier indexer onto its own **4-vCPU `dataarm4`**
  pool. Then (2026-08-21 **consolidation**) re-co-locate redis there too and delete
  the now-stranded `dataarm` pool — redis was alone on a whole `E2ps_v6` node
  (~$160/mo) using ~0.07 cores / 1.7 GiB, paying cross-node RTT to the indexer.
- **Fit check held:** indexer 2500m/10Gi + redis 250m/2Gi + daemonsets ≈ **3.05
  cores / 12.5 GiB** of the node's **3.86 cores / 14.85 GiB allocatable** — comfortable.
- The pool is **tainted `workload=data:NoSchedule`** (matching tolerations on
  indexer + redis) so ONLY those two (+ tolerant daemonsets) land there — this
  closes the "coredns / metrics-server squatting" class that had pushed pods
  Pending on rotations (the 2026-08-20 botd failure class).
- **Live (2026-08-23):** node CPU **~52%**, mem **~62%**; indexer ~1.74 cores /
  7.47 GiB, redis ~0.09 cores / 1.36 GiB; all PSI single-digit; ingest lag ~1.5 s (§0).
- **Cost:** `D4ps_v6` ≈ **$123/mo** on-demand. Consolidating redis here banked the
  stranded `E2ps_v6` node (~$160/mo) — net saving even after this node.

---

## 0. Node snapshot (2026-08-23, ~16:35 UTC — live)

**`dataarm4`** · `Standard_D4ps_v6` (4 vCPU / 16 GB, ARM64) · `aks-dataarm4-40860718-vmss000000`
(IP `10.224.0.42`) · **User** mode, **tainted `workload=data:NoSchedule`** · dedicated
to the indexer + trade cache · node age ~13h · **node CPU ~52% / MEM ~62%**
(node-exporter; infra pool reading 48% / 61%).

### Pods on the node

| Pod | Type | CPU req→lim | Mem req→lim | Notes |
|---|---|---|---|---|
| **st-indexerd** (`…-qcd6w`) | Deployment (singleton, leader-lock) | 2500m → — | **10Gi → 10Gi** | Guaranteed-**mem** QoS (req==lim); must NEVER be horizontally scaled |
| **redis-0** | StatefulSet | 250m → — | 2Gi → 2.5Gi | maxmemory ~2000mb; trade cache; PVC `redis-data-redis-0` |
| promtail / csi-* / kube-proxy / cloud-node-manager / node-exporter / azure-ip-masq / azure-cns | DaemonSets (tolerant) | ≤100m each | small | housekeeping only — tolerate the `workload=data` taint |

### Live behaviour (2026-08-23 ~16:35 UTC, prod Prometheus)

| Dimension | st-indexerd | redis-0 | Node |
|---|---|---|---|
| CPU usage | **~1.74 core** (of 4) | **~0.09 core** | ~52% (~2.08 core) |
| Memory working set | **7.47 GiB** (of 10Gi limit) | **1.36 GiB** (of 2.5Gi limit) | ~62% incl. page cache |
| CPU-PSI (pod) | 3.07% | 4.34% | — |
| Node PSI | — | — | CPU **4.5%** / IO **0.04%** / MEM **0%** |
| Health | Ready, 0 restarts | Ready, 0 restarts | Ready |
| Feed | ingest lag **~1.5 s** (1525 ms avg) | — | — |

Redis PVC `redis-data-redis-0`: **8 GiB `managed-premium`**, used **1.78 GiB (23%)**,
`ReadWriteOnce`, reattached to this node on the move.

> Node CPU/mem sit around half — headroom is deliberate, and the pod fit (§1.2)
> was sized so a rotation can reschedule both pods without paging.

---

## 1. What we did

### 1.1 Background — the shared `dataarm` starting point

The app→arm64 migration originally co-located **st-indexerd + redis together on a
shared `dataarm` pool** (`Standard_E2ps_v6`, 2 vCPU / 16 GB, memory-optimized). One
node, both stateful workloads, zero headroom.

### 1.2 The move — indexer onto its own `dataarm4`

| | Before (`dataarm`, shared) | After (`dataarm4`, indexer-dedicated) |
|---|---|---|
| VM SKU | `Standard_E2ps_v6` | **`Standard_D4ps_v6`** |
| Shape | 2 vCPU / 16 GB (ARM, mem-optimized) | **4 vCPU / 16 GB** (ARM, balanced) |
| Mode | User | User |
| Runs | indexer **+** redis | **indexer** (redis later re-joined — §1.4) |

**Fit check** (post-consolidation, both pods): indexer 2500m/10Gi + redis 250m/2Gi
+ daemonsets ≈ **3.05 cores / 12.5 GiB** of **3.86 cores / 14.85 GiB allocatable**.

### 1.3 Why D-series (balanced), not E-series (memory-optimized)

The old shared node was `E2ps_v6` (mem-optimized, 8 GB/vCPU) because both pods sat
on 2 vCPU and needed the RAM. Once the indexer is alone on its own node, the binding
constraint is **CPU** (it's the CPU-heavier of the two), so the right shape is the
**balanced D-series** (`D4ps_v6`, 4 GB/vCPU): 4 vCPU buys the headroom, and 16 GB is
ample for a 10Gi-capped indexer + a ~2 GiB redis.

### 1.4 Consolidation (2026-08-21) — re-co-locate redis, delete `dataarm`

After the indexer moved, **redis was stranded** alone on the old 2× `dataarm`
(`E2ps_v6`) pool: cross-node RTT to the indexer, and **~$160/mo for a pod using only
~0.07 cores / 1.7 GiB**. Fix: move redis back next to the indexer on `dataarm4` and
**delete the `dataarm` pool**.

**Order of operations** (live — protects the token feed):

1. Add the `workload=data` **toleration to st-indexerd FIRST** (one rollout, ~40 s
   feed blip) so it survives the taint about to be applied.
2. **Taint the pool:** `az aks nodepool update --name dataarm4 --node-taints workload=data:NoSchedule`.
3. **Move redis manually:** `kubectl apply -f k8s/frankfurt/data/redis.yaml` (with
   `nodeSelector` → dataarm4 + the toleration), then `kubectl delete pod redis-0` —
   it reschedules onto `dataarm4` and the PVC reattaches. *Note:* the recreate bounces
   the leader lock → indexer **exit 70 + restart** (planned, expected).
4. **Verify:** redis-0 + st-indexerd both on `aks-dataarm4-*`, feed flowing,
   `redis-cli ping` = **PONG**, ingest_lag ~1 s, `leader_lock=true`.
5. **Delete the `dataarm` pool** (banks the saving).

### 1.5 Manifest changes

| File | Change | Applied by |
|---|---|---|
| `deployments.yaml` | st-indexerd `workload=data` toleration | CI (Deployment) |
| `k8s/frankfurt/data/redis.yaml` | `nodeSelector` `dataarm→dataarm4` + toleration | **Manually (kubectl)** |
| `README` | topology diagram | doc |

> **NB — redis is a data StatefulSet:** applied **manually via `kubectl`**. CI
> never touches data StatefulSets (same rule as ClickHouse).

---

## 2. The incident (2026-08-19) — a rotation paged the shared pool

| | Detail |
|---|---|
| **Trigger** | Node rotation on the **single** `dataarm` node (`E2ps_v6`, 2 vCPU) |
| **Effect** | Rotation **evicted BOTH** st-indexerd and redis-0 at once |
| **Failure** | Both could not fit back onto one 2-vCPU node → **redis-0 Pending**, **st-indexerd 503** |
| **Immediate relief** | Scaled `dataarm` to `--node-count 2` — gave the two pods separate nodes |
| **Durable fix** | Move the CPU-heavier st-indexerd off the shared pool onto its own **4-vCPU `dataarm4`** (§1.2) |

**Lesson:** a **single-node data pool has zero headroom on a rotation** — evict the
pod(s) and there is nowhere to reschedule → it pages. Two mitigations followed:
(a) dedicate + right-size the pool (done); (b) a cluster-autoscaler **min1/max2** so
a rotation self-heals (open — §6).

**Related failure class (2026-08-20, botd):** on rotations, system pods
(coredns / metrics-server) would **squat** the data node's capacity and push the
data pods Pending. The **`workload=data:NoSchedule` taint** (with matching
tolerations only on indexer + redis + tolerant daemonsets) closes this class — only
the intended workloads can ever land on `dataarm4`.

---

## 3. Before → After

| | Before (`dataarm`, `E2ps_v6`) | After (`dataarm4`, `D4ps_v6`) |
|---|---|---|
| Shape | 2 vCPU / 16 GB (mem-optimized) | **4 vCPU / 16 GB** (balanced) |
| Nodes | 1 (paged on rotation; briefly 2) | 1 (autoscaler min1/max2 planned) |
| Tenants | indexer + redis, untainted | indexer + redis, **tainted `workload=data`** |
| Squatting risk | coredns/metrics-server could evict data pods | closed by taint+toleration |
| redis siting | stranded alone on its own `E2ps_v6` (~$160/mo, ~0.07c/1.7Gi) | co-located w/ indexer, cross-node RTT gone |
| indexer 503 on rotation | yes (2026-08-19) | no (dedicated CPU headroom) |

---

## 4. Cost (Germany West Central, Azure list, 2026-08-23)

| Item | Spec | $/mo |
|---|---|---|
| **dataarm4 VM** | `Standard_D4ps_v6`, 4 vCPU / 16 GB, ARM, on-demand | **≈ $123** |
| redis PVC | 8 GiB `managed-premium` (used 1.78 GiB) | cents/day |

Context / deltas:

- Consolidating redis onto `dataarm4` retired the **stranded `E2ps_v6` node
  (~$160/mo)** that redis had all to itself — so even after standing up this
  $123/mo node, the consolidation is **net cash-positive** vs the two-pool layout.
- A single-replica prod data pool must **not** run on Spot (evictable). Stay
  on-demand.

---

## 5. Why the indexer must never be scaled (design note)

`st-indexerd` is a **singleton guarded by a leader-lock**: exactly one instance may
hold the lock and write the chain feed. Running a second replica does not share load
— the loser either idles or fights for the lock, and a lock bounce forces the holder
to **exit 70 and restart** (as seen intentionally during the redis move, §1.4). So:

- **Never** `kubectl scale` it above 1, and never add an HPA.
- It runs **Guaranteed-memory QoS** (request == limit == 10Gi) so it can't be
  evicted for memory overcommit and gets a predictable OOM boundary.
- Capacity is added by **making its node bigger**, never by adding replicas — which
  is exactly why `dataarm4` is a 4-vCPU node for one pod + a small cache.

---

## 6. Open follow-ups

- [ ] Enable **`--enable-cluster-autoscaler --min-count 1 --max-count 2`** on
      `dataarm4` so a node rotation self-heals (the 2026-08-19 lesson — a single-node
      data pool has zero headroom on rotation).
- [ ] Fold `dataarm4` into the parked **cluster-PSI Grafana dashboard** (node CPU/mem
      + IO/CPU/MEM-PSI, indexer ingest-lag, redis mem) so the health signal is standing.

---

## 7. Plain-English glossary (for anyone reading this later)

- **Node taint / toleration** — a *taint* on a node (`workload=data:NoSchedule`) is a
  "keep out" sign: the scheduler won't place a pod there **unless** the pod carries a
  matching *toleration* ("I'm allowed in"). Here only st-indexerd, redis, and the
  housekeeping daemonsets tolerate it, so nothing else can ever squat this node —
  which is what stopped coredns/metrics-server from evicting the data pods on a
  rotation (§2).
- **Singleton + leader-lock** — some services must run as **exactly one** instance.
  `st-indexerd` writes the single source-of-truth chain feed, so it takes a
  distributed **leader-lock**; only the lock-holder runs. Add a second replica and it
  can't help — it just contends for the lock. That's why it must never be
  horizontally scaled; you scale it by giving its node more CPU/RAM instead.
- **Guaranteed QoS (request == limit)** — Kubernetes ranks pods for eviction by
  Quality of Service. When a container's **request equals its limit** for a resource,
  that resource is *Guaranteed*: it won't be reclaimed under node pressure and the pod
  is last to be evicted. The indexer runs Guaranteed on **memory** (10Gi == 10Gi) so a
  memory spike elsewhere can't knock the feed over.
- **Balanced (D-series) vs memory-optimized (E-series)** — Azure VM families differ in
  their RAM-per-vCPU ratio. **D-series** (`D4ps_v6`) is *balanced* at ~4 GB/vCPU;
  **E-series** (`E2ps_v6`) is *memory-optimized* at ~8 GB/vCPU. The shared pool used
  E-series because two pods crowded onto 2 vCPU needed the RAM; once the indexer is
  alone and CPU is the tighter resource, the balanced D-series (more vCPU per dollar)
  is the right shape. The `p` in the SKU = **ARM64 (Ampere)** silicon.
- **Zonal vs regional PVC reattachment** — a managed-disk PVC has a placement scope.
  A **regional** (non-zonal) disk can reattach to a new node **anywhere in the
  region**, so when redis-0 moved to `dataarm4` its `redis-data-redis-0` volume
  followed automatically; a **zonal** disk can only reattach to a node in the *same
  availability zone*, which can block a cross-zone reschedule. Keep data PVCs regional
  (or zone-pinned to the pool) so rotations and moves reattach cleanly.
