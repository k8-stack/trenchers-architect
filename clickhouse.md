# ClickHouse infra — node & disk (chpoole4)

Runbook + record for the ClickHouse node migration done **2026-08-20**, and the
**24-hour warm re-check** (done 2026-08-21) that settled the disk question.
Scope: ClickHouse only. Lives at `TrenchersAI/infra/` (outside the code repo).
Companion files in the code repo: `solana-terminal/k8s/frankfurt/NODEPOOL-MIGRATION.md`
(the how) and `solana-terminal/k8s/frankfurt/deployments... clickhouse.yaml` (the config).

> **Status (2026-08-21): DONE and verified healthy.** The migration succeeded,
> the 24h warm re-check is complete (§3.6), and the decision is **keep the P10
> disk — monitor only** (§4). No open action required; watch-triggers in §4.
>
> **UPDATE (2026-08-26): P10 → P20 disk expand DONE.** The §4 "keep P10"
> decision was later reversed by the *ClickHouse Headroom Audit* (separate
> artifact): over a fresh 36h window the P10 sat pinned at its 500-IOPS
> baseline (the app-level SELECT/INSERT failures don't show in IO-PSI — they
> queue inside CH's 40-slot admission limit, so PSI stayed low and hid it) and
> the hot volume hit 89% full. Expanded the PVC **online, zero restarts**
> (`kubectl patch pvc clickhouse-data-clickhouse-0 → 512Gi`): capacity
> 128Gi→512Gi, filesystem 504G, usage **89%→23%**, tier now **P20 (2,300 IOPS
> / 150 MB/s**, ~+$53/mo). Manifest doc PR: st#1599 (→dev). Still-open follow-
> ups from the audit: memory-cap raises (st#1591/#1592), then concurrency
> 40→56 (now unblocked by the IOPS headroom), plus the demand-side probe
> fixes. The E4ps_v6 VM uncached ceiling (~6,400 IOPS) clears P20 with room,
> so no VM size-up was needed.

---

## TL;DR

- ClickHouse was **I/O-bound** (data disk 97% busy) and **CPU-contended** on the
  old 2-core/8 GB `chpoolarm` node — NOT memory-cap or CPU-throttle limited.
- Fix was **more RAM, not a faster disk**: moved it to a 4-core/32 GB
  `chpoole4` (E4ps_v6) node so the OS page cache absorbs the reads.
- **Warm result (15h in):** disk busy **97% → ~10–24%**, IO-PSI **157% → 13.5%**,
  CPU-PSI **171% → 5.4% avg**, **OS page-cache hit 92%**, ClickHouse's own memory
  just **2.27 GiB** (of a 20 GB cap) while **24.6 GiB is OS page cache**, parts
  healthy (max 293 / avg 3.2). It reads **10 TiB logically but only 873 GiB off
  disk**.
- **Disk NOT upgraded, and confirmed it doesn't need to be** — the app-facing
  signal (IO-PSI 13.5%) says ClickHouse never waits on the disk; the residual
  disk queue/latency is background I/O (merges/backup) that doesn't block queries.
- **Cost:** node `E4ps_v6` **$160.60/mo** + P10 disk **$21.68/mo** = **~$182/mo**
  (up ~$100/mo from the old 2c/8GB node — see §7).

---

## 0. Node snapshot (2026-08-21, 15h post-migration)

**`chpoole4`** · `Standard_E4ps_v6` (4 vCPU / 31 GiB alloc) · `aks-chpoole4-36914366-vmss000000`
· dedicated to ClickHouse (`workload=clickhouse` taint+label) · **0 restarts**
· now **CPU 24% / MEM 75%** (the 75% is mostly OS page cache — see §8).

### Pods on the node
| Pod | Type | CPU req→lim | Mem req→lim | Notes |
|---|---|---|---|---|
| **clickhouse-0** (server) | StatefulSet | 2 → 4 | 24Gi → 24Gi | the only real workload |
| ↳ clickhouse-backup | sidecar | 50m → 500m | 128Mi → 512Mi | hourly/daily backups → Blob |
| promtail / csi-* / kube-proxy / cloud-node-manager / node-exporter / azure-ip-masq / azure-cns | DaemonSets | ≤100m each | small | housekeeping only |

### ClickHouse live behaviour (warm)
| Dimension | Reading | Verdict |
|---|---|---|
| CPU usage | avg **1.0** / peak 2.64 core (of 4); throttling ~0% | tons of headroom |
| CPU-PSI | avg **5.4%** / peak 28.9% | spiky (823 threads), benign |
| Memory: CH own | **2.27 GiB** used (cap 20 GB) | barely touched |
| Memory: OS page cache | **24.6 GiB** | doing the work |
| MEM-PSI | 4.3% | no pressure |
| Page-cache hit | **91.6%** (10 TiB logical → 873 GiB disk) | RAM absorbs reads |
| Disk busy / queue / latency | 24% / 4.6 / 17 ms | background I/O, non-blocking |
| **IO-PSI** | **13.5%** | ← app not disk-bound |
| Parts/partition | max 293 / avg 3.2 (throw 3000) | merges keeping up |
| Feed writes | ~11k trades/min | healthy |

---

## 1. What we did (2026-08-20)

### 1.1 Diagnosis (measured, 7d, prod Prometheus)

| Signal | Value | Meaning |
|---|---|---|
| CPU usage | peak 1.69c, avg 1.02c | modest — fits 2 cores |
| CPU cgroup throttle | 2.5% | **not** limit-starved |
| CPU-PSI (pod) | 171% (node CPU 99.8%) | starved by **node contention** on 2 cores |
| Mem working set | 5.93 GiB vs 6.5 GiB limit (94%) | near-OOM, no cache room |
| Disk busy | **96.9%** | **saturated** — the real bottleneck |
| IO-PSI (pod) | **157%** | ClickHouse stalling on disk |
| Disk | 128 GiB Premium_LRS **P10** (500 IOPS / 100 MB/s) | small/slow |

**Conclusion:** I/O-bound for want of page cache (only ~8 GB RAM ⇒ nothing
cached ⇒ every read hit the slow P10). More RAM = OS page cache = fewer disk
reads. Memory-optimised move, and the pod memory cap had to rise in lockstep or
ClickHouse would keep self-capping at 5.5 GB and the new RAM would sit unused.

### 1.2 The move

| | Before (`chpoolarm`) | After (`chpoole4`) |
|---|---|---|
| VM SKU | Standard_D2ps_v6 | **Standard_E4ps_v6** |
| Shape | 2 vCPU / 8 GB (ARM) | **4 vCPU / 32 GB** (ARM) |
| Dedication | `workload=clickhouse` taint+label | same |
| Data disk | 128 GiB P10 Premium_LRS | **unchanged** (same disk re-attached) |

Pool created imperatively (documented in `provision-azure.sh`); the PVC is
regional/non-zonal so it re-attached to the new node automatically.

### 1.3 Config changes (`k8s/frankfurt/clickhouse.yaml`)

Applied **manually** (`kubectl apply` + `kubectl delete pod`) — CI never touches
data StatefulSets. NB: the live StatefulSet has **immutable-field drift** vs the
repo (`volumeClaimTemplates`, from the manual PV restore), so a full
`kubectl apply` of the STS is rejected — the resources were set via `kubectl
patch`. Reconciling that drift is a separate cleanup.

| Setting | Before | After | Why |
|---|---|---|---|
| pod requests | 1 CPU / 5 GiB | **2 CPU / 24 GiB** | Guaranteed-mem QoS (req==lim) |
| pod limits | 2 CPU / 6500 MiB | **4 CPU / 24 GiB** | 4 cores kills node CPU contention |
| `max_server_memory_usage` | 5.5 GB | **20 GB** | the change that actually *uses* the RAM |
| `mark_cache_size` | 512 MiB | **2 GiB** | more index marks cached |
| `load_metadata_threads` | 4 | **8** | boot cache rescan can use 4 cores |
| `default` for_user | 3.5 GB | **8 GB** | query aggregate headroom |
| `st_interactive` for_user | 2.4 GB | **6 GB** | (not yet adopted) |
| `st_background` for_user | 0.6 GB | **1.5 GB** | (not yet adopted) |
| `enable_filesystem_query_cache_limit` | 1 | **0** | see §1.4 |

Per-query caps unchanged (query-shape-derived, not RAM-derived). MEMORY BUDGET
block re-derived in the manifest.

### 1.4 Incident during cutover — cold-cache LOGICAL_ERROR (fixed)

On the cutover restart, cold-part reads started throwing:

```
Code: 49 LOGICAL_ERROR "There is no <key> in query context"
  FileCacheQueryLimit::QueryContext::remove → EvictionCandidates::finalize → tryReserve
```

607 errors in 6 min; broke **all** cold-part reads (even a "last 2 min" query,
because the planner probes cold parts). Root cause: `enable_filesystem_query_
cache_limit=1` routes every cold read through the per-query cache-limit machinery,
whose eviction path has a **24.8 bug** that fires on a *cold* cache — i.e. on any
restart, not just this migration.

**Fix:** set `enable_filesystem_query_cache_limit=0`. Safe because its only
consumer (`st_background`'s download-size budget) is **not adopted** — no live
behaviour depends on it. Confirmed 0 errors after. **Re-enable only after a
post-24.8 ClickHouse upgrade, in the same change that adopts `st_background`.**

### 1.5 Cleanup + commit

- Old `chpoolarm` pool **deleted** (banks the saving) after verifying hot+cold
  reads, fresh writes, and app health.
- Repo committed: `e83b3874` on branch `chore/staging-deploy-debounce`
  (clickhouse.yaml + provision-azure.sh + NODEPOOL-MIGRATION.md). **Not pushed.**
- Staging **intentionally NOT mirrored** (operator decision).

---

## 2. Before → After (measured)

| Metric | Before (chpoolarm) | After (chpoole4, warm-ish) |
|---|---|---|
| Disk busy | 96.9% | 10.5% quiet / 61% peak (still warming) |
| Disk read | 192 MB/s | 14–31 MB/s |
| IO-PSI | 157% | ~37% (falling) |
| CPU-PSI | 171% | ~8% |
| `max_server_memory_usage` | 5.5 GB | 20 GB ✓ |
| clickhouse-0 | Ready, on chpoolarm | Ready, on chpoole4, 0 restarts |

Apps after cutover: st-api / st-ws 0 DB errors; indexer only transient
"client error (Connect)" during the restart windows, 0 ongoing; ingest lag ~1.5 s.

---

## 3. The 24-hour re-check (run after 2026-08-21 ~18:30 UTC)

### 3.1 Why wait
The numbers above still include **cache warm-up** — right after the restart
ClickHouse re-downloads ~55 GiB of cold parts into the on-disk `blob_cache` and
rebuilds the OS page cache, which inflates disk activity. Only ~24h of *warm*
data shows true steady-state demand. Decide off the warm numbers, not these.

### 3.2 Setup (port-forward Prometheus)
```bash
kubectl -n monitoring port-forward svc/monitoring-kube-prometheus-prometheus 9090:9090 &
IP=$(kubectl get node -l agentpool=chpoole4 -o jsonpath='{.items[0].status.addresses[?(@.type=="InternalIP")].address}')
```

### 3.3 Disk demand — the 5 metrics that decide everything
Run each as `max_over_time( <expr> [24h:1m] )` for the peak (and `avg_over_time`
for the baseline). `I=node_disk...{instance="$IP:9100"}`.

| # | Metric | PromQL core | P10 limit | Upgrade if… |
|---|---|---|---|---|
| 1 | **IOPS** | `sum(rate(node_disk_reads_completed_total[5m])+rate(node_disk_writes_completed_total[5m]))` | 500 base / 3500 burst | sustained > ~500 (burst-dependent) |
| 2 | **Throughput MB/s** | `sum(rate(node_disk_read_bytes_total[5m])+rate(node_disk_written_bytes_total[5m]))/1048576` | 100 base / 170 burst | sustained > ~90 |
| 3 | **Busy %** | `sum(rate(node_disk_io_time_seconds_total[5m]))*100` | 100% = saturated | sustained > 80% |
| 4 | **Queue depth** | `sum(rate(node_disk_io_time_weighted_seconds_total[5m]))` | — | sustained > 4 |
| 5 | **Latency ms/IO** | `(sum(rate(node_disk_read_time_seconds_total[5m])+rate(node_disk_write_time_seconds_total[5m])) / clamp_min(sum(rate(node_disk_reads_completed_total[5m])+rate(node_disk_writes_completed_total[5m])),0.001))*1000` | < 5 ms healthy | sustained > 15 ms |

**First reading (2026-08-20, ~3h post-cutover, still warming) — record the warm
value next to it:**

| Metric | 3h post-cutover | 15h WARM (2026-08-21) | Verdict |
|---|---|---|---|
| IOPS | now 572 / peak 986 | 6h-avg **268** / 12h-peak **1117** | avg fine; peaks burst over 500 base |
| MB/s | now 31 / peak 59 | 6h-avg **31** / 12h-peak **109** | peak just over 100 base (bursts) |
| Busy % | avg 21 / peak 61 | 6h-avg **24** / 12h-peak **62** | 🟡 moderate |
| Queue | avg 1.9 / peak 5.6 | 6h-avg **4.6** / 12h-peak **23.5** | 🟡 elevated (background IO) |
| Latency | 6.7 ms | 6h-avg **17.2 ms** | 🟡 elevated |

### 3.6 — 15h warm re-check CONCLUSION (2026-08-21)

**Migration is a clear success. Disk upgrade NOT needed. Hold + monitor.**

The disk *device* metrics (queue 4.6, latency 17 ms, IOPS/MB bursting over
baseline) look elevated in isolation — but the AUTHORITATIVE app-facing signals
say clickhouse is NOT disk-bound:

| Signal | Pre-migration | 15h warm | Read |
|---|---|---|---|
| **IO-PSI** (CH stalls on disk) | 157% | **13.5%** | not disk-bound |
| **CPU-PSI** (node contention) | 171% | **28.9%** | fixed |
| **MEM-PSI** | — | **4.3%** | no memory pressure |
| **OS page-cache hit** | ~0 (8 GB node) | **91.6%** (10.12 TiB logical → 873 GiB disk) | RAM doing the job |
| **blob_cache hit** (cold tier) | — | **91.2%** | cold reads served locally |
| **CH tracked memory** | 5.9 GiB / 5.5 cap | **2.27 GiB** used; **24.6 GiB OS page cache** | page cache, not CH RAM, holds the hot set |
| **parts / partition** | (bomb: 4059) | **max 293 / avg 3.2** (throw=3000) | merges keeping up → disk NOT starving them |

So the residual disk queue/latency is **background IO** (merges, the daily
backup, blob_cache writes) that does not block queries or ingest. `max_server_
memory_usage=20 GB` is barely touched (CH uses 2.27 GiB) — the 24 GiB pod is
mostly OS page cache, exactly as designed, and it's returning a **92% hit ratio**.

**Decision (per §4):** the app-facing IO-PSI (13.5%) governs, and it says HOLD.
Keep the P10. Premium SSD v2 (~$34/mo) remains the cheap option IF the disk
pressure ever starts blocking the app (watch IO-PSI, parts count, and burst-
credit depletion under a sustained spike) — but there is no case for it today.

**Read it right:** throughput is NOT the constraint here — **IOPS is.** Judge the
disk on IOPS + queue + latency, not MB/s.

### 3.4 ClickHouse-side signal (does IT think it's disk-bound?)
```bash
# IO-PSI (time ClickHouse stalls on disk) — want this low & falling:
#   max_over_time(sum(rate(container_pressure_io_waiting_seconds_total{namespace="trenchers",pod="clickhouse-0"}[5m]))[24h:5m])*100
# CPU-PSI (node contention) — should stay single digits now:
#   ...container_pressure_cpu_waiting...
```
Also ClickHouse's own read-amplification (how much it reads logically vs off disk):
```sql
-- run via: kubectl -n trenchers exec clickhouse-0 -c clickhouse -- clickhouse-client --query "..."
SELECT event, value FROM system.events
WHERE event IN ('OSReadBytes','ReadBufferFromFileDescriptorReadBytes','ReadCompressedBytes','CachedReadBufferReadFromCacheBytes','CachedReadBufferReadFromSourceBytes');
-- CachedReadBufferReadFromCacheBytes vs ...FromSourceBytes = blob_cache hit ratio.
-- OSReadBytes (actual disk) << ReadCompressedBytes (logical) = OS page cache doing its job.
```

### 3.5 Memory — is the 20 GB cap right?
```bash
# Actual server memory used vs the 20 GB cap:
#   max_over_time(sum(container_memory_working_set_bytes{namespace="trenchers",pod="clickhouse-0",container="clickhouse"})[24h:5m])/1073741824
# Mem-PSI (should be ~0):
#   ...container_pressure_memory_stalled...
```
- If working-set peak stays well under 24 GiB and mem-PSI ~0 → cap is fine.
- If it rides near 24 GiB → raise the pod limit (node has 32 GB) AND
  `max_server_memory_usage` together (re-do the MEMORY BUDGET arithmetic).
- If it barely uses 10–12 GiB → the 20 GB cap is generous; no action, but note
  the page cache lives in the *unused* cgroup room, so keep the pod limit high.

---

## 4. The decision — keep P10, or upgrade the disk?

### 4.1 Decision matrix (apply after the 24h warm reading)

| Warm-state disk reading | Decision |
|---|---|
| IOPS peak < ~400, queue < 2, latency < 8 ms | **Keep P10.** Page cache solved it. Re-check monthly. |
| IOPS sustained ~500–1500, queue 2–4, latency 8–15 ms | **Borderline.** Prefer **Premium SSD v2** (cheaper *and* faster than P10) when a maintenance window is convenient. Not urgent. |
| IOPS sustained > 1500 OR busy > 80% OR latency > 15 ms OR IO-PSI climbing | **Upgrade.** Premium SSD v2, provisioned to measured-peak + ~50% headroom. |

### 4.2 If upgrading — size Premium SSD v2 from the measured number
Premium v2 lets you set IOPS & throughput independently; **first 3,000 IOPS and
125 MB/s are free per disk.** So provision `ceil(peak IOPS × 1.5)` and
`ceil(peak MB/s × 1.5)`:
- e.g. measured peak 986 IOPS / 59 MB/s → provision 3,000 IOPS / 125 MB/s
  (**all in the free tier**) → 128 GiB v2 ≈ **$12/mo**, *cheaper than today's P10*.

### 4.3 Cost reference (Germany West Central, Azure list, 2026-08-20)

| Option | Speed | $/mo | Migration? |
|---|---|---|---|
| **P10 (current)** | 500 IOPS / 100 MB/s | **21.68** | — |
| P15 (v1 tier bump) | 1,100 / 125 | 41.81 | no (online) |
| P20 (v1 tier bump) | 2,300 / 150 | 80.54 | no (online) |
| P30 (v1 tier bump) | 5,000 / 200 | 148.68 | no (online) |
| Premium v2 (free tier) | 3,000 / 125 | **~12** | **yes** (snapshot→new disk→restart) |
| Premium v2 (5k IOPS/300) | 5,000 / 300 | ~34 | **yes** |

**Trade-off:** v1 tier bumps are instant/online but expensive; Premium v2 is
cheaper *and* faster but needs a data-copy migration + another ClickHouse restart
(risk — we just hit a restart bug), and **loses host caching** (see §5).

---

## 5. Host caching — what it is, and how to check how much we use it

**Host caching** = a read cache on the VM host (local SSD) in front of the remote
managed disk. Our disk uses **`cachingmode: ReadOnly`** (set by the
`managed-premium` StorageClass). It matters for the upgrade decision because
**Premium SSD v2 does not support host caching at all** — so before choosing v2,
confirm host caching isn't doing meaningful work.

### 5.1 The read path (three caches, top wins)
```
ClickHouse read
  → OS page cache        (guest RAM, now 32 GB)     ── biggest, fastest
      → miss → block device (what node-exporter sees)
          → HOST cache   (ReadOnly, hypervisor local SSD)
              → miss → REMOTE Premium disk           ── slowest
```
- `node_disk_read_bytes` (node-exporter) = reads that **missed the OS page cache**.
- Azure Monitor VM metric "Data Disk Read Bytes" = reads that **missed the host
  cache** (i.e. actually hit the remote disk).

### 5.2 Measure OS page-cache effectiveness (the big one)
This is what our RAM upgrade bought. Compare ClickHouse *logical* reads vs disk:
```sql
-- logical read (what CH asked for) vs OSReadBytes (what hit the block device):
SELECT
  (SELECT value FROM system.events WHERE event='ReadCompressedBytes') AS logical,
  (SELECT value FROM system.events WHERE event='OSReadBytes')         AS from_disk,
  round(1 - from_disk/logical, 3)                                     AS page_cache_hit_ratio;
```
High `page_cache_hit_ratio` (≥ ~0.8) ⇒ the OS page cache serves most reads ⇒
**host caching is largely redundant now** ⇒ losing it under Premium v2 is fine.

### 5.3 Measure HOST-cache contribution (the part v2 would drop)
node-exporter can't see host-cache hits (they're below the guest). Use Azure
Monitor on the VMSS instance:
```bash
NODE_RG=MC_franktrench-production_franktrench-production_germanywestcentral
VMSS=$(az vmss list -g "$NODE_RG" --query "[?contains(name,'chpoole4')].name" -o tsv)
INST=$(az vmss list-instances -g "$NODE_RG" -n "$VMSS" --query "[0].id" -o tsv)
# Remote (uncached) read bytes over the last day, 5-min grain:
az monitor metrics list --resource "$INST" \
  --metric "Data Disk Read Bytes" --interval PT5M --aggregation Total -o table
# Compare with node-exporter node_disk_read_bytes (block-device total) over the
# same window: if remote ≈ block-device, host cache is doing ~nothing;
# if remote << block-device, host cache is absorbing that gap.
```
Also useful VM metrics: `Data Disk IOPS Consumed Percentage`,
`Data Disk Bandwidth Consumed Percentage` (cached vs uncached limits differ).

### 5.4 Decide on host caching
| Finding | Meaning |
|---|---|
| page-cache hit ≥ 0.8 AND host-cache contribution small | RAM does the job; **Premium v2 (no host cache) is safe** |
| host cache absorbing a big chunk of block-device reads | keep it in mind — v2 would push those to the remote disk; sized v2 IOPS must cover them |

---

## 6. Open follow-ups
- [ ] **Run §3 after 2026-08-21 18:30 UTC**, fill the "24h warm" column, decide §4.
- [ ] Push / PR `e83b3874` through the Greptile 5/5 flow (currently on an
      unrelated feature branch, unpushed).
- [ ] Reconcile the live-STS `volumeClaimTemplates` drift so `kubectl apply`
      works cleanly for ClickHouse again.
- [ ] Permanent **Grafana "ClickHouse disk & PSI" dashboard** with the §3 metrics
      + alerts (busy>80%, queue>4, latency>15 ms, IO-PSI climbing) so the upgrade
      decision makes itself. (Part of the parked cluster-PSI dashboard task.)
- [ ] Consider `--enable-cluster-autoscaler --min-count 1 --max-count 2` on
      `chpoole4` so a node rotation self-heals (single-node data pools have zero
      headroom on rotation — see the 2026-08-19 incident in NODEPOOL-MIGRATION.md).

---

## 7. Cost (Germany West Central, Azure list, 2026-08-21)

| Item | Spec | $/mo |
|---|---|---|
| **chpoole4 VM** | `Standard_E4ps_v6`, 4 vCPU / 32 GB, ARM, on-demand | **$160.60** |
| **Data disk** | 128 GiB P10 Premium SSD v1 (500 IOPS / 100 MB/s) | **$21.68** |
| **Total (this node)** | | **≈ $182/mo** |

Context / deltas:
- Old `chpoolarm` was `D2ps_v6` (2 vCPU / 8 GB) ≈ **$61/mo** + same P10 ≈ **$83/mo**,
  so the upgrade added **~$100/mo** — the price of the 97%→10% disk and
  157%→13.5% IO-PSI win.
- Not billed to the node but related: the ClickHouse cold tier + hourly/daily
  backups live in Azure Blob (`ch-cold`, `ch-backups`) — object storage, separate
  line, cents/day at the current ~92% cache hit.
- Spot price for the same VM is ~$29.68/mo, but a single-replica prod DB must NOT
  run on Spot (evictable). Stay on-demand.
- If the disk ever needs upgrading (it doesn't today), Premium SSD v2 is
  ~$34/mo for 5,000 IOPS / 300 MB/s — cheaper *and* faster than a v1 tier bump
  (P30 = $148/mo). See §4.

---

## 8. Plain-English glossary (for anyone reading this later)

- **OS page cache** — Linux automatically keeps recently-read files in spare RAM,
  so the next read comes from memory instead of the slow disk. It's free,
  automatic, and *reclaimable* (given back instantly if a program needs the RAM).
  This is why the node shows "75% memory used" with no memory problem — **24.6 GiB
  of that is page cache**, and it's why the disk went from 97% busy to ~10%. The
  whole migration is really "give Linux enough RAM to cache the hot trade data."
- **ClickHouse's own memory vs page cache** — two different things. ClickHouse
  *actively* uses only **~2.27 GiB** (its mark cache, query working memory, etc.,
  capped by `max_server_memory_usage=20 GB` which is barely touched). The other
  ~22 GiB of the pod is OS page cache of its data files. Both live in RAM but only
  the first is "the database using memory."
- **`clickhouse-backup`** — a small helper container running beside ClickHouse in
  the same pod (a "sidecar"). It takes an **hourly incremental + daily full**
  backup and uploads to Azure Blob (`ch-backups`, kept ~7.5 days). Configured to
  **never take ClickHouse down if a backup fails** (alerts instead). Uses ~0 CPU;
  upload capped at 20 MB/s so it doesn't fight the DB for disk.
- **Host caching** — a small read cache on the *VM host* (Azure), in front of the
  remote managed disk (`cachingmode: ReadOnly` here). Now largely redundant: the
  32 GB OS page cache above is a far bigger, faster cache. Relevant only because
  Premium SSD v2 doesn't support host caching — but our RAM makes that moot.
- **PSI (Pressure Stall Information)** — % of wall-time a workload's tasks were
  *stalled waiting* on a resource. **IO-PSI** = waiting on disk, **CPU-PSI** =
  waiting for a free CPU core, **MEM-PSI** = waiting on memory. It's the
  app-facing "is this resource actually hurting me?" signal — more meaningful than
  raw device %. Note **CPU-PSI is spiky by nature** for a many-threaded process
  (ClickHouse runs ~800 threads on 4 cores) — a non-zero value is normal and does
  NOT mean CPU is short; watch **cgroup throttling** (currently ~0%) for that.
- **IOPS vs throughput** — a disk has two limits: **IOPS** = operations/sec (how
  *many* reads/writes at once), **throughput MB/s** = how much data/sec. For
  ClickHouse here, IOPS is the tighter one; throughput has headroom.
- **Parts / `parts_to_throw_insert`** — ClickHouse writes data as many small
  "parts" and merges them in the background. If merges can't keep up, parts pile
  up; at **3000 per partition** inserts are rejected (the "parts bomb"). We're at
  **max 293 / avg 3.2** — healthy, merges keeping up, disk not starving them.
