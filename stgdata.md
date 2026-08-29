# Staging data pool infra — ClickHouse + indexer node (stgdata)

Runbook + record for the **`stgdata`** node pool in the TrenchersAI production
AKS cluster (`franktrench-production`, Germany West Central / Frankfurt). Scope:
the **dedicated staging data pool** that runs the staging ClickHouse
(`clickhouse-0`) and the staging chain indexer (`st-indexerd`). Lives at
`TrenchersAI/infra/` (outside the code repo). Companion files in the code repo:
`solana-terminal/k8s/staging/data/clickhouse.yaml`,
`solana-terminal/k8s/staging/apps/st-indexerd.yaml`, and
`solana-terminal/k8s/staging/cluster/resourcequota.yaml`. Sister doc:
[stagingarm.md](stagingarm.md) (the app-tier half of the staging split).

> **Status (2026-08-25): DONE and verified healthy.** New pool created, both
> pods relocated onto it with prod-parity sizing, namespace quota raised to fit,
> and the indexer flipped from a 25% tee sample to **100% of prod's tee**. Both
> pods run on `aks-stgdata-33022371-vmss000000`, Ready, 0 restarts. Shipped as
> PR **#1581** (merged to `dev`). Watch-triggers in §6.

---

## TL;DR

- Staging's **data tier** — **clickhouse-0** (analytics store) and **st-indexerd**
  (the chain indexer) — moved off the shared 16 GB `stagingarm` node onto their
  own dedicated **`stgdata` / `Standard_E4ps_v6` (4 vCPU / 32 GB, ARM64)** node,
  **mirroring prod's `chpoole4`** pattern ([clickhouse.md](clickhouse.md)).
- **Why:** on the shared 16 GB node ClickHouse was memory-starved (a 5Gi limit /
  4GB cap) and the indexer had to sample the prod tee at **25%** to avoid an OOM
  loop. A 32 GB dedicated node removes both constraints at once.
- **Prod-parity sizing** (derived from `chpoole4`'s proven ratios, scaled to a
  shared node): ClickHouse **15 GB server cap** under an **18Gi** pod limit
  (~78% ratio, same as prod's 20/24), the memory **request set = the server cap**
  (15Gi) so its tracked memory is guaranteed; indexer **8Gi req / 10Gi limit**.
- **100% tee:** with the memory headroom in place, `ST_TEE_SAMPLE_BPS` went
  `2500 → 10000`, so staging now carries prod's **full mint set**. The tee is an
  internal prod→staging mirror, so this adds **no Helius credit cost**.
- **Node can't OOM:** limits sum **18Gi CH + 10Gi indexer = 28Gi** < the node's
  **30.55 GiB allocatable** — even both pods at their ceilings fit.
- **Live (2026-08-25, ~45m in, still warming):** node CPU **~29%** / mem **~27%**;
  CH 848m / 6.7 GiB (climbing as the OS page cache fills under the full feed),
  indexer 373m / 1.5 GiB; ingest lag ~1.5 s, `leader_lock=true`.
- **Cost:** `E4ps_v6` **$160.60/mo** on-demand + the 64 GiB CH data disk
  (`managed-premium`, ~$10/mo) ≈ **~$171/mo** — a new line, offset by nothing
  (the app pods stay on `stagingarm`).

---

## 0. Node snapshot (2026-08-25, ~45m post-creation — live)

**`stgdata`** · `Standard_E4ps_v6` (4 vCPU / 32 GB, ARM64) ·
`aks-stgdata-33022371-vmss000000` (IP `10.224.0.10`) · **User** mode, no
autoscale, no zone · **tainted `workload=staging-data:NoSchedule`** (label
`workload=staging-data`) · dedicated to the staging data tier · node age ~45m ·
**node CPU ~29% / MEM ~27%** (node-exporter). Allocatable **3860m CPU /
30.55 GiB** (of 32 GB).

### Pods on the node

| Pod | Type | CPU req→lim | Mem req→lim | Live (warming) | Notes |
|---|---|---|---|---|---|
| **clickhouse-0** | StatefulSet | 1500m → 2 | **15Gi → 18Gi** | 848m / 6.7 GiB | server cap 15 GB; req == cap so tracked mem is guaranteed |
| **st-indexerd** (`…-5h844`) | Deployment (singleton, leader-lock) | 1500m → 2 | **8Gi → 10Gi** | 373m / 1.5 GiB | 100% tee consumer; must NEVER be horizontally scaled |
| promtail / node-exporter / csi-* / kube-proxy / cloud-node-manager / azure-ip-masq / azure-cns | DaemonSets (tolerant) | ≤150m each | small | — | housekeeping only — tolerate the `workload=staging-data` taint |

### Fit check (the safety property)

| | Requests | Limits |
|---|---|---|
| CPU | 1500m + 1500m + DS ~30m = **~3.03 core** | 2 + 2 = 4 (= node; CFS shares) |
| Memory | 15Gi + 8Gi + DS ~0.4Gi = **~23.4 GiB** (of 30.55) | 18Gi + 10Gi = **28 GiB** < **30.55 GiB** → **node can never OOM** |

### ClickHouse memory model (18Gi cgroup limit)

```
15 GB   max_server_memory_usage  (hard internal ceiling; verified loaded = 13.97 GiB)
 6 GB   merge gate  ┐  gate + user budget = cap
 9 GB   user query budget  ┘   (no mutual eviction)
~3 GiB  headroom (18Gi − 15GB) = OS page cache + 1 GiB mark cache + largest merge transient
```

### Storage

`clickhouse-data-clickhouse-0`: **64 GiB `managed-premium`**, used **25 GiB
(39%)**, `ReadWriteOnce`, regional (non-zonal) so it re-attached to the new node
automatically on the move. (postgres/redis PVCs stayed on `stagingarm`.)

---

## 1. What we did (2026-08-25)

### 1.1 Background — the cramped shared node

Staging runs **inside** the prod cluster, and until this change its **entire**
namespace (app tier **and** data tier) lived on one `stagingarm` node
(`D4ps_v6`, 4 vCPU / **16 GB**). Two consequences the shared box forced:

- **ClickHouse was memory-boxed** at a 5Gi pod limit / 4GB server cap — enough
  to chronically OOM its candle-MV cascade (Code 241) until it was tuned down to
  survive, never enough to cache the hot set.
- **The indexer had to sample the prod tee at 25%** (`ST_TEE_SAMPLE_BPS=2500`) —
  that per-mint subset was *the* fix for a staging OOM loop on the 16 GB node.

### 1.2 The move — a dedicated E4ps_v6 data pool

| | Before (`stagingarm`, shared) | After (`stgdata`, data-dedicated) |
|---|---|---|
| VM SKU | `Standard_D4ps_v6` | **`Standard_E4ps_v6`** |
| Shape | 4 vCPU / 16 GB (ARM, balanced) | **4 vCPU / 32 GB** (ARM, memory-optimized) |
| Runs | everything (app + data) | **clickhouse + st-indexerd only** |
| Taint | `staging=true` | **`workload=staging-data`** |

Pool created imperatively:

```bash
az aks nodepool add -g franktrench-production --cluster-name franktrench-production \
  --name stgdata --node-vm-size Standard_E4ps_v6 --node-count 1 --mode User \
  --os-type Linux --labels workload=staging-data \
  --node-taints workload=staging-data:NoSchedule
```

E-series (memory-optimized, 8 GB/vCPU) is the right shape here for the same
reason prod's `chpoole4` is: ClickHouse's win is **RAM as OS page cache**, not
CPU — see [clickhouse.md](clickhouse.md) §1.1.

### 1.3 Sizing — derived from prod's proven ratios

Both pods were re-sized from prod's `chpoole4` config, scaled to a **shared**
node (prod gives ClickHouse the whole 32 GB; staging shares it with the indexer,
so CH is Burstable but pinned so its tracked memory sits inside its guaranteed
request).

**ClickHouse** (`k8s/staging/data/clickhouse.yaml`):

| Setting | Before | After | Basis |
|---|---|---|---|
| pod req → lim | 150m/2Gi → 2/5Gi | **1500m/15Gi → 2/18Gi** | req = server cap → tracked mem guaranteed |
| `max_server_memory_usage` | 4 GB | **15 GB** | ~78% of the 18Gi limit (prod = 20/24) |
| `mark_cache_size` | 256 MB | **1 GiB** | ~prod's 10%-of-cap ratio, less data |
| `merges_mutations_memory_usage_soft_limit` | 1.6 GB | **6 GB** | 40% of cap (staging keeps this; prod omits — no cold tier here) |
| per-query `max_memory_usage` | 512 MB | **2 GB** | matches prod |
| `max_memory_usage_for_user` | 2.4 GB | **9 GB** | cap − merge gate = cap |
| spill `external_group_by`/`sort` | 400 MB | **1 GB** | half of per-query (2× rule) |
| temp-disk caps | 2Gi/4Gi | **unchanged** | disk-bound, not RAM-bound |

**Indexer** (`k8s/staging/apps/st-indexerd.yaml`):

| Setting | Before | After |
|---|---|---|
| pod req → lim | 250m/2560Mi → 2/8Gi | **1500m/8Gi → 2/10Gi** |
| `CH_QUERY_MEM_BYTES` | 512 MB | **2 GB** (lockstep with CH per-query cap) |
| `ST_TEE_SAMPLE_BPS` | 2500 (25%) | **10000 (100%)** — see §2 |

`nodeSelector`/`tolerations` on both pods repointed to `workload=staging-data`.

### 1.4 The namespace quota had to be raised (the one non-obvious step)

A pre-existing `ResourceQuota staging-memory` capped the **whole namespace** at
**12Gi requests / 24Gi limits** — sized for the single 16 GB node. ClickHouse's
new 15Gi/18Gi footprint alone blew it, so `clickhouse-0` was
**`FailedCreate: exceeded quota`** and never scheduled.

Raised to **32Gi req / 40Gi lim** (`k8s/staging/cluster/resourcequota.yaml`),
because staging now spans **two** nodes:

```
requests = ~6.6Gi app pods (stagingarm) + 15Gi CH + 8Gi indexer  = ~29.6Gi -> 32Gi
limits   = ~5.3Gi app pods (stagingarm) + 18Gi CH + 10Gi indexer = ~33.3Gi -> 40Gi
```

The quota's original "staging growth can never squeeze prod" intent still
holds: `stgdata` is dedicated to staging and the app-pod footprint on
`stagingarm` is unchanged.

### 1.5 Cutover incidents (both benign, both self-healed)

1. **`clickhouse-0` FailedCreate** — the quota block above. Fixed by §1.4; the
   StatefulSet controller retried and created the pod automatically once the
   quota was raised.
2. **Indexer boot crash-loop (6 restarts)** — every restart was the same benign
   boot-ordering exit: `ClickHouse schema ensure failed: dns error / Name or
   service not known`. The indexer boots faster than ClickHouse, so the
   `clickhouse` Service had no ready endpoint to resolve yet. It self-healed the
   instant CH went Ready. Not a config fault.

### 1.6 100% tee flip

Once both pods were healthy on the 32 GB node, `ST_TEE_SAMPLE_BPS` went
`2500 → 10000` and the indexer rolled. Verified live: env `=10000`, source
`tee`, full firehose (events ~2000/5s), `ingest_lag ~1.5 s`, `leader_lock=true`.
See §2.

---

## 2. The tee: 25% → 100%

`st-indexerd` consumes the **production** indexer's tee (`ST_INGEST_SOURCE`
resolves to `tee` via the ops toggle; the direct-Helius alternative is `helius`).
The consumer samples per-mint with a **deterministic FNV-1a** hash, controlled by
`ST_TEE_SAMPLE_BPS` (basis points; `10000`/`0`/unset = 100%, `2500` = 25%).

- The **25%** subset was the OOM-loop fix on the old 16 GB node — it kept a
  *coherent* quarter of mints (deterministic, so a mint is either fully in or
  fully out, never half-observed).
- On the 32 GB node the memory constraint is gone, so **100%** gives staging
  prod's full mint set. Registry grows ~4× (~217k → ~870k mints, well inside the
  10Gi indexer limit).
- **No credit cost:** the tee is an internal prod→staging gRPC mirror
  (`st-indexerd-tee.trenchers:50052`), not a Helius subscription. Staging still
  runs `ST_PAID_RPC=off` — every paid RPC lane stays disabled.

---

## 3. Before → After

| | Before (`stagingarm`, shared) | After (`stgdata`, dedicated) |
|---|---|---|
| Node for data tier | shared 16 GB `D4ps_v6` | dedicated 32 GB `E4ps_v6` |
| CH pod limit / server cap | 5Gi / 4 GB | **18Gi / 15 GB** |
| CH mark cache | 256 MB | **1 GiB** |
| Indexer limit | 8Gi | **10Gi** |
| Tee sample | **25%** | **100%** |
| Namespace quota | 12Gi / 24Gi | **32Gi / 40Gi** |
| Node OOM risk | data + app crowded on 16 GB | limits 28Gi < 30.55Gi alloc → none |

---

## 4. Cost (Germany West Central, Azure list, 2026-08-25)

| Item | Spec | $/mo |
|---|---|---|
| **stgdata VM** | `Standard_E4ps_v6`, 4 vCPU / 32 GB, ARM, on-demand | **$160.60** |
| CH data disk | 64 GiB `managed-premium` (used 25 GiB) | ≈ $10 |
| **Total (this node)** | | **≈ $171/mo** |

Context / deltas:

- This is a **net-new** line (~$171/mo) — the app pods stay on `stagingarm`, so
  nothing is retired. It buys prod-parity staging data + 100% tee fidelity.
- `E4ps_v6` is the **cheapest** 4 vCPU / 32 GB shape in the region — the x86
  equivalents (`E4as_v6` / `E4s_v6`) cost 30–45% more (see [clickhouse.md](clickhouse.md) §7).
- A **1-yr reserved instance** would cut ~35% (~$104/mo). **Spot** (~$30/mo) is
  off-limits: a single-replica stateful DB must not run evictable.

---

## 5. Design notes

- **ClickHouse is Burstable here, not Guaranteed.** Prod gives CH the whole node
  (req == lim == 24Gi, Guaranteed). Staging shares the node with the indexer, so
  req (15Gi) ≠ lim (18Gi). The protection is preserved a different way: the
  memory **request equals the 15 GB server cap**, so CH's *tracked* memory is
  always inside its guaranteed floor and the ~3Gi burst gap is reclaimable OS
  page cache the kernel drops before any OOM.
- **The indexer must never be scaled.** Same singleton + leader-lock design as
  prod's `st-indexerd` ([dataarm4.md](dataarm4.md) §5): exactly one instance
  holds the lock; a second replica only contends and a lock bounce forces
  exit 70 + restart. Scale it by making its node bigger, never by adding
  replicas.
- **Merge gate diverges from prod on purpose.** Staging **sets**
  `merges_mutations_memory_usage_soft_limit` (prod deliberately omits it) because
  staging has no cold tier and no OPTIMIZE partition-collapse runbook — the gate
  is safe backpressure here, harmful there.

---

## 6. Watch-triggers / open follow-ups

- [ ] **Indexer memory under 100% tee** — the registry grows ~4× (~217k → ~870k
      mints) as the full stream fills in. Confirm working-set plateaus well under
      the 10Gi limit (it hydrated from the old 25% snapshot, so it climbs
      gradually, not instantly).
- [ ] **ClickHouse disk growth** — 4× the trade-insert rate means the 64 GiB CH
      volume fills faster. Currently **39% (25 GiB)**; TTLs bound it long-term,
      but watch during the initial catch-up. Upgrade lever if needed: same as
      prod ([clickhouse.md](clickhouse.md) §4), Premium SSD v2.
- [ ] **Cluster-autoscaler `min1/max2`** on `stgdata` so a node rotation
      self-heals — a single-node data pool has zero headroom on rotation (the
      2026-08-19 `dataarm` lesson, [dataarm4.md](dataarm4.md) §2).
- [ ] Fold `stgdata` into the parked cluster-PSI Grafana dashboard (node CPU/mem
      + IO/CPU/MEM-PSI, CH parts/page-cache-hit, indexer ingest-lag).

---

## 7. Plain-English glossary

- **Tee / tee sampling** — the production indexer "tees" a copy of its parsed
  chain feed to staging over an internal gRPC channel, so staging never pays for
  its own chain subscription. The consumer can take a **deterministic per-mint
  sample** (`ST_TEE_SAMPLE_BPS`): 2500 bps = a coherent 25% of mints, 10000 bps =
  all of them. Deterministic means a mint is wholly in or wholly out — you never
  get half a token's trades.
- **Server cap vs pod limit (why 15 GB under 18Gi)** — the **pod limit** (18Gi)
  is the hard cgroup ceiling the kernel enforces; the **server cap**
  (`max_server_memory_usage`, 15 GB) is ClickHouse's *own* internal ceiling. It
  sits below the pod limit on purpose: the gap is OS page cache (reclaimable), and
  keeping CH's own usage under the cgroup limit lets it shed load gracefully
  instead of being OOM-killed by the kernel.
- **Request = server cap (guaranteed floor)** — a Burstable pod can be reclaimed
  down to its memory *request* under node pressure. By setting the request equal
  to the 15 GB server cap, ClickHouse's actively-tracked memory is always inside
  the amount Kubernetes guarantees it, so it is never the node's first eviction
  candidate.
- **ResourceQuota** — a namespace-wide ceiling on total requests/limits across
  **all** pods. Once it sets memory, every new pod must declare memory
  requests+limits or admission rejects it. It's why raising per-pod sizing alone
  wasn't enough — the namespace total also had to move (§1.4).
- **The `p` in the SKU** — `E4ps_v6` = **ARM64 (Ampere)** silicon; staging images
  are built arm64-only, so the pool must be ARM.
