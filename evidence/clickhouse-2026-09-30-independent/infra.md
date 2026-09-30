# Production ClickHouse infra: independent re-measurement (2026-09-30)

Collected 2026-09-30 14:18Z to 14:50Z (all timestamps UTC). Independent of, but mapped against, `/home/anand/TrenchersAI/architect/evidence/clickhouse-2026-09-30/audit-infra.md` (collected 12:57-13:09Z the same day). Each number below carries the exact command / PromQL and window. Status tags: **VERIFIED** = matches prior within rounding; **DIFFERS** = materially different; **NEW** = not in prior map; **UNKNOWN** = not obtainable with this access.

Access used: `az` CLI as `harsh@trenchers.ai` on subscription `9f6c9d94-284e-4dcf-81d0-c03949964b49` ("Azure subscription 1", tenant `harshtrenchers.onmicrosoft.com`); read-only ops MCP `trenchers-ops-ro` (context `franktrench-production`); public Retail Prices API; repo `/home/anand/TrenchersAI/solana-terminal` (checkout is `main` at `fe287fe63`, 2026-09-01, 5,214 commits behind origin/main; `k8s/frankfurt/data/clickhouse.yaml` last touched locally 2026-08-26 but already contains the backup-sidecar block and the `ch-backup-api-auth` ServiceMonitor comment). No kubectl against prod; no ClickHouse SQL on prod. kubectl WAS used on the testing cluster (`trenchers-testing/staging`) as allowed.

**Note on the "30 d" windows:** Prometheus retention is 45 d (`prometheus_tsdb_retention_limit_seconds`=3,888,000) but the oldest stored sample for the ClickHouse node/pod series is 2026-09-06 (a `[30d:5m]` subquery returns 7,013 points = 24.4 days; `offset 25d`/`offset 30d` on `kubelet_volume_stats_used_bytes` return nothing, `offset 20d` works). Every "30 d" figure below is therefore really **24.4 d (2026-09-06 05:40Z to 2026-09-30 14:25Z)**.

---

## Headline (independent) findings

1. **VERIFIED: no backup exists.** 0 Recovery Services vaults, 0 DataProtection vaults, `ch-backups` container `exists: false`, live pod has 1 container (sidecar in manifest not deployed; StatefulSet generation 12 = observedGeneration 12). Prometheus operator is actively rejecting the `monitoring/clickhouse-backup` ServiceMonitor because secret `ch-backup-api-auth` does not exist (event at 14:10:38Z today). Only snapshots: `ch-pre-949-20260727` (2026-07-27, 128 GiB incremental, **65 d old**) and `ch-snap-fra` (2026-06-15, 32 GiB). **RPO today = 65 days for hot data, infinite for Blob.**
2. **VERIFIED: Blob `ch-cold` has zero protection** (soft delete off, versioning null, no lifecycle policy, LRS, firewall `defaultAction: Allow`, shared-key not disabled).
3. **VERIFIED: cluster + 8/9 node pools `provisioningState: Failed`**, only `labdchpool` Succeeded; power state Running; k8s 1.34 / 1.34.8.
4. **VERIFIED, slightly refined: the P20 is over its provisioned line ~35-42% of the time.** 7 d sdb: IOPS avg 2,012 / p50 1,909 / p95 3,313 / max 7,366 (P20 = 2,300); **712/2,016 five-minute samples (35.3%) > 2,300 IOPS**; throughput avg 140.6 MB/s / p50 133.8 / p95 243.5 / max 349.6 (P20 = 150 MB/s); **843/2,016 (41.8%) > 150 MB/s**; io_time util avg 64.9% / p95 86.6% / max 99.3%. Last 24 h is worse: avg 165.2 MB/s, **54.2% of samples > 150 MB/s**, util avg 61.2% / p95 88.3%. It only works because both disks are attached `caching: ReadOnly` (host cache 18,000 IOPS / 250 MB/s). Average read latency 0.26 ms (cache hits) but **write latency avg 13.1 ms** (writes go to the uncached path of a saturated disk).
5. **VERIFIED: memory has no headroom in the cgroup sense but is mostly page cache.** Working set 7 d avg 22.97 GB / p50 23.21 / p95 24.43 / **max 25.25 GB = 98.0% of the 25.77 GB (24Gi) limit**; RSS avg 5.82 GB / p95 6.73 / max 11.33 GB; page cache avg 18.90 GB (**82% of working set**). ClickHouse `MemoryTracking` 7 d avg 5.87 GB / p95 6.70 / **max 18.99 GB = 95% of the 20 GB `max_server_memory_usage`** (30 d max 19.11 GB). Node MemAvailable never dropped below 19.75 GB (of 33.59 GB) in 30 d; memory PSI "some" avg 2.3%, max 17.5%.
6. **DIFFERS (slightly): hot volume growing 4.1-4.8 GB/day, not accelerating as much as the prior 5.55.** kubelet used bytes: 09-10 185.43 GB → 09-16 213.24 → 09-23 237.63 → 09-30 270.96 GB (50.1% of 540.79 GB). 20 d rate 4.28 GB/d, 14 d 4.12, 7 d 4.76, last 24 h 4.15. Runway to the `move_factor 0.10` cold-eviction line (54.1 GB free) = 215.7 GB / 4.76 = **~45 d (~2026-11-14)**; 100% full ~57 d.
7. **VERIFIED: Blob read storm 09-08..09-19, and it is coming back.** Egress/day: 0.6-0.8 TB (08-31..09-07) → 3.3-6.5 TB (09-08..09-18) → 0.6-1.1 TB (09-20..09-26) → **1.55 / 2.08 / 2.51 TB on 09-27/28/29** and 1.32 TB in the first 14 h of 09-30. 30 d egress sum 75.2 TB against a 188.8 GB object set. **NetworkError = 1,585,793 of 51,367,588 transactions in 30 d (3.09%)**; 7 d 193,023 / 8,198,028 (**2.35%**), peak 2,848/hour. Availability 100%, server latency avg 23-25 ms, E2E avg 35-37 ms (7 d hourly max 141 ms). ClickHouse-side `ReadBufferFromAzureRequestsErrors` = 0 and `AZURE_BLOB_STORAGE_ERROR` = 0, so the 1.6M NetworkErrors are client-side connection resets/aborts that ClickHouse retries silently (not surfaced as errors).
8. **NEW: the filesystem (blob) cache is effectively write-through-disabled.** 7 d: 42.45 TB served from cache vs 10.06 TB read from Blob (80.8% byte hit) but only **22 GB written into the cache in 7 days** (`CachedReadBufferCacheWriteBytes` 6.6 GB/d falling to 0.7-0.9 GB/d) with identical eviction. So >99% of the 10 TB of Blob misses are NOT admitted to the 45 GiB cache; the cache is frozen at 48.28 GB with 13.6k segments. Needs SQL-side confirmation (`read_from_filesystem_cache_if_exists_otherwise_bypass_cache`, `enable_filesystem_cache_on_write_operations`, segment size vs part size).
9. **NEW: READONLY (8,539) and CANNOT_PARSE_INPUT_ASSERTION_FAILED (9,092) errors are recent, not chronic.** Per-day increases: READONLY 0/0/0 (09-23..25) → 566 / 659 / 70 / 0 / **7,243** (09-26..30); CANNOT_PARSE 144 / 863 / 7 / 0 / 999 on the same days. They coincide with the InsertedRows spikes of 1.06 G (09-26) and 1.37 G rows (09-30) and with `PartsActive` climbing 6,030 → 7,253 (max 8,787) and `MaxPartCountForPartition` 293 → 321. 85% of all READONLY errors since the 08-26 restart happened in the last 24 h.
10. **NEW: the chpoole4 node was cordoned 8 times (16 flag changes, ~3.8 h cordoned in total) between 2026-09-06 and 2026-09-16**, with zero reboots (`node_boot_time` unchanged since 2026-08-20T17:53Z), zero NotReady and the pod never rescheduled (PDB `minAvailable: 1` on a 1-replica StatefulSet makes any drain impossible). Consistent with repeated failed AKS operations, which would also explain `provisioningState: Failed`.
11. **NEW: 1,144 detached parts, unchanged for 7 d** (VERIFIED); `MarkCacheBytes` pinned at the 2 GiB cap since 09-26.
12. **Cost (Sponsorship sub, bills in INR): VERIFIED.** ClickHouse footprint last 30 d re-measured at **36,281 INR = $379.8** (VM $177.0, P20 $81.4, VM internet egress $52.9, Blob reads $22.0 + stored $3.2, OS disks $24.3, intra-region egress $11.3, snapshots $7.6); ~$296 of that is list-price infrastructure, the rest is traffic. Subscription `quotaId: Sponsored_2016-01-01` (**Sponsorship credits, so reservations/savings plans are not purchasable**). Whole-sub MTD $7,898 (MCP), of which Foundry Models $2,831, GitHub $1,661, VMs $1,645, Storage $520, Bandwidth $503; `franktrench-production` cluster $5,523 MTD. July 2026 had a one-off **$349 Blob bill on `trenchchcold`** (vs $41 Aug, $25 Sep).
13. **Benchmark access: YES.** Testing cluster `staging` (RG `trenchers-testing`, k8s 1.34.10, provisioningState Succeeded) is reachable with the current login; kubeconfig written to `/tmp/claude-1000/-home-anand-TrenchersAI/e09fbba2-23e4-4b3f-94dd-070f8e65a8f2/scratchpad/kube-testing`; RBAC allows `pods/exec` and `patch statefulsets` in `ft-1`. **But both ClickHouse StatefulSets in `ft-1` are scaled to 0** (Altinity 25.3.8.10042 + clickhouse-backup 2.8.0 sidecar) on a 0-1 autoscaled `ft1data` pool (Standard_D4ps_v6, 4 vCPU / 16 GiB, StandardSSD `managed-csi` PVCs 128 Gi + 64 Gi). Version and `pulse.trades` sorting key on that copy: **UNKNOWN until scaled up** (recipe in section 10). Prod `clickhouse-lab-0` (Altinity 25.3.8.10042 on `labdchpool`, E2ps_v6, 256 Gi P15, 3% used, up since 2026-09-29T07:37Z) exists but was not touched.

---

## 1. Node & pod

### Cluster / node pool

Commands: `az aks list -o table`; `az aks nodepool list -g franktrench-production --cluster-name franktrench-production -o table`; `az vmss show / list-instances -g MC_franktrench-production_franktrench-production_germanywestcentral -n aks-chpoole4-36914366-vmss`; `az vm list-skus -l germanywestcentral --size Standard_E4ps_v6 --resource-type virtualMachines`; MCP `infra_cluster(franktrench-production)`; PromQL `kube_node_info`, `kube_node_status_capacity`, `kube_node_spec_taint`, `node_uname_info`, `node_boot_time_seconds` (all instant at 14:19Z).

| Item | Value | vs prior |
|---|---|---|
| Cluster | `franktrench-production`, germanywestcentral, k8s 1.34 (running 1.34.8), **provisioningState Failed**, powerState Running, MC RG `MC_franktrench-production_franktrench-production_germanywestcentral` | VERIFIED |
| Node pools | 9; **8 Failed**, `labdchpool` Succeeded (stagingarm D4ps_v6, chpoole4 E4ps_v6, apparm D4pls_v6 x2 System, obsd4 D4ps_v6, stgdata E4ps_v6, dataarm8 D8ps_v6, botdf4 F4als_v6, tunerchpool D2ps_v6, labdchpool E2ps_v6) | VERIFIED |
| chpoole4 pool | Standard_E4ps_v6, count 1, no autoscaler (`az aks nodepool list` shows no min/max), taint `workload=clickhouse:NoSchedule`, label `workload=clickhouse`, **zones: null** (VMSS `zones: null`, `platformFaultDomainCount: 1`), Uniform orchestration, VMSS provisioningState Succeeded, accelerated networking true, not Spot | VERIFIED |
| Node | `aks-chpoole4-36914366-vmss000000`, 10.224.1.38, Ubuntu 22.04.5, kernel 5.15.0-1118-azure, aarch64, containerd 1.7.34-2, kubelet v1.34.8, **boot 2026-08-20T17:52Z (40.85 d), 0 reboots in 30 d** (`changes(node_boot_time_seconds[30d])`=0) | VERIFIED |
| Capacity | 4 CPU; memory 33,587,027,968 B (31.28 GiB); ephemeral 132,992,909,312 B; pods 30 | VERIFIED |
| VM SKU caps | vCPUs 4, MemoryGB 32, Arm64 (Cobalt), **UncachedDiskIOPS 6,400 / 212 MB/s**, **CombinedTempDiskAndCachedIOPS 18,000 / 250 MB/s**, MaxDataDiskCount 12, PremiumIO true; SKU available in zones 1,2,3 of the region with no restrictions (so a zonal pool is possible) | VERIFIED + NEW (zones) |
| E8ps_v6 / E16ps_v6 in region | 8 vCPU/64 GiB, uncached 12,800 IOPS / 424 MB/s; 16 vCPU/128 GiB, 25,600 IOPS / 848 MB/s; both in zones 1,2,3, no restrictions | NEW |
| OS disk | Premium_LRS (P10 per cost meters), `caching: ReadOnly`, size not exposed on the VMSS profile (prior: 128 GB) | VERIFIED |
| Data disk (lun 0) | `clickhouse-data-restored`, Premium_LRS, **caching ReadOnly** | VERIFIED |

### Pod `clickhouse-0`

Commands: MCP `k8s_pod_detail(trenchers, clickhouse-0)` 14:19Z; PromQL `kube_pod_container_info`, `kube_pod_container_status_restarts_total`, `kube_poddisruptionbudget_status_current_healthy`, `kube_statefulset_metadata_generation` / `_status_observed_generation`, `ClickHouseAsyncMetrics_Uptime`.

| Item | Value | vs prior |
|---|---|---|
| Image | `docker.io/clickhouse/clickhouse-server:24.8.14.39` @ `sha256:1ffa82ed...` | VERIFIED |
| Containers | **1** (`clickhouse`). No `clickhouse-backup` sidecar. StatefulSet `clickhouse` generation 12 = observedGeneration 12, replicas ready 1 | VERIFIED |
| Requests / limits | cpu 2 / 4; memory 24Gi / 24Gi (25,769,803,776 B) | VERIFIED |
| Started | pod 2026-08-26T07:02:16Z, container 07:02:22Z, Ready 07:02:42Z; `Uptime` 3,050,959 s = **35.31 d** at 14:28Z | VERIFIED |
| Restarts | 0 (kube-state-metrics) | VERIFIED |
| Scheduling | nodeSelector `workload=clickhouse`; tolerations workload=clickhouse:NoSchedule, not-ready/unreachable 300 s, memory-pressure | VERIFIED |
| PDB | `clickhouse` minAvailable 1, currentHealthy 1 (also st-api 2, st-ws-server 2) | VERIFIED |
| Events | none on the pod | VERIFIED |
| Sidecar secret | ServiceMonitor `monitoring/clickhouse-backup` rejected: `secrets "ch-backup-api-auth" not found` (k8s event 14:10:38Z) | NEW |

### PV / PVC / disk

Commands: MCP `infra_storage` 14:19Z; PromQL `kube_persistentvolume_info{persistentvolume=~".*clickhouse.*"}`, `kubelet_volume_stats_*`; `az disk show -g MC_... -n clickhouse-data-restored`; `az disk list -g MC_...`.

| Item | Value | vs prior |
|---|---|---|
| PVC | `clickhouse-data-clickhouse-0` (trenchers), Bound, `managed-premium`, RWO, age 106 d; PV `clickhouse-data-restored-pv`, static, **reclaim Retain**, csi handle `.../disks/clickhouse-data-restored` | VERIFIED |
| Capacity / used | 549,755,813,888 B nominal; kubelet capacity 540,788,023,296 B; **used 270,959,480,832 B = 50.1%** at 14:25Z; `ClickHouseAsyncMetrics_DiskUsed_default` 271,002,636,288 B | VERIFIED |
| Azure disk | Premium_LRS, **tier P20**, `diskMBpsReadWrite` 150, `diskIopsReadWrite` null (documented 2,300), `burstingEnabled` null (off), **zones null**, created 2026-06-15T23:17Z from snapshot `ch-snap-fra` (createOption Copy), state Attached, EncryptionAtRestWithPlatformKey, publicNetworkAccess Disabled, networkAccessPolicy DenyAll | VERIFIED |
| Other disks in MC RG | 17 total incl. `staging-ch-disk` P15, coroot P10, prometheus P6, loki P3; no second disk for the ClickHouse node | VERIFIED |
| Region | germanywestcentral (Frankfurt) | VERIFIED |

---

## 2. Time series (24 h / 7 d / "30 d" = 24.4 d)

All via MCP `prom_query` at 14:25Z. Pattern: `X_over_time((<expr>)[<win>:5m])` for rate expressions, `X_over_time(<gauge>[<win>])` for gauges, `quantile_over_time(0.5|0.95, ...)` for p50/p95.

### CPU, container `clickhouse` (`sum(rate(container_cpu_usage_seconds_total{namespace="trenchers",pod="clickhouse-0",container="clickhouse"}[5m]))`)

| Window | min | avg | p50 | p95 | max | limit |
|---|---|---|---|---|---|---|
| 24 h | 0.58 | 1.29 | 1.11 | 2.27 | 2.48 | 4 |
| 7 d | 0.52 | **1.43** | 1.22 | **2.28** | **3.58** | 4 |
| 30 d (24.4) | 0.06 | 1.29 | 1.22 | 2.14 | 3.58 | 4 |

CFS throttling 7 d: 1,270 throttled of 6,047,531 periods = 0.021% (`increase(container_cpu_cfs_throttled_periods_total[7d])`). VERIFIED.

### Memory, container `clickhouse` (bytes; limit 25,769,803,776)

| Metric | Window | min | avg | p50 | p95 | max | max/limit |
|---|---|---|---|---|---|---|---|
| working set | 24 h | | 22.52 GB | | 24.39 GB | 25.16 GB | 97.6% |
| working set | 7 d | 16.48 GB | **22.97 GB** | 23.21 GB | 24.43 GB | **25.25 GB** | **98.0%** |
| working set | 30 d | 11.82 GB | 22.47 GB | 23.00 GB | 24.37 GB | 25.25 GB | 98.0% |
| RSS | 24 h | | 5.80 GB | | | 9.66 GB | |
| RSS | 7 d | 5.16 GB | **5.82 GB** | 5.73 GB | 6.73 GB | **11.33 GB** | 44% |
| RSS | 30 d | | 4.92 GB | | | 11.33 GB | |
| page cache (`container_memory_cache`) | 24 h / 7 d / 30 d | | 18.94 / **18.90** / 19.80 GB | | | 19.86 GB (7 d) | |

Page-cache share of working set (7 d avg) = 18.90 / 22.97 = **82%**. VERIFIED (prior: ws max 25.25 GB, RSS avg 5.82, cache avg 18.9).

### ClickHouse `ClickHouseMetrics_MemoryTracking` (cap `max_server_memory_usage` 20,000,000,000)

| Window | min | avg | p50 | p95 | max | max/cap |
|---|---|---|---|---|---|---|
| 24 h | | 5.85 GB | | | 8.13 GB | 41% |
| 7 d | 2.49 GB | 5.87 GB | 5.78 GB | 6.70 GB | **18.99 GB** | **95%** |
| 30 d | | 4.99 GB | | 6.37 GB | **19.11 GB** | 96% |

Now: MemoryTracking 6.56 GB, `MemoryResident` 6.41 GB, `OSMemoryCached` 19.71 GB, `OSMemoryAvailable` 25.27 GB. Node `node_memory_MemAvailable_bytes` min 7 d = min 30 d = 19.75 GB (of 33.59 GB). Memory PSI some (`rate(node_pressure_memory_waiting_seconds_total[5m])`) avg 2.3%, max 17.5% (7 d). VERIFIED.

### Data disk `sdb` (node-exporter instance `10.224.1.38:9100`)

`IOPS = rate(node_disk_reads_completed_total[5m]) + rate(node_disk_writes_completed_total[5m])`; `MB/s = rate(node_disk_read_bytes_total[5m]) + rate(node_disk_written_bytes_total[5m])`; `util = rate(node_disk_io_time_seconds_total[5m])`; share = `count_over_time((expr > threshold)[win:5m]) / count_over_time((expr)[win:5m])`.

| Window | IOPS min/avg/p50/p95/max | **% samples > 2,300 IOPS** | MB/s min/avg/p50/p95/max | **% samples > 150 MB/s** | util avg/p50/p95/max |
|---|---|---|---|---|---|
| 24 h (288 samples) | - / 2,021 / - / 3,191 / 4,099 | **34.7%** (100) | - / **165.2** / - / 280.0 / 343.1 | **54.2%** (156) | 61.2% / - / 88.3% / 92.6% |
| 7 d (2,016) | 362 / **2,012** / 1,909 / **3,313** / **7,366** | **35.3%** (712) | 17.8 / **140.6** / 133.8 / **243.5** / **349.6** | **41.8%** (843) | **64.9%** / 65.1% / **86.6%** / **99.3%** |
| 30 d (7,013) | - / 1,741 / 1,617 / 3,411 / 7,366 | **27.0%** (1,896) | - / 128.7 / 117.0 / 269.4 / **408.1** | **35.8%** (2,513) | 58.3% / - / 87.9% / 99.3% |

7 d split: read IOPS avg 1,973, write IOPS avg 39; read 135.3 MB/s, write 5.3 MB/s; totals read **81.76 TB**, written 3.23 TB (`increase(node_disk_read_bytes_total{device="sdb"}[7d])`), matching ClickHouse `OSReadBytes` 7 d 81.73 TB. Samples > 90% util: 33 of 2,016 (1.6%). Queue depth (`rate(node_disk_io_time_weighted_seconds_total[5m])`) avg 1.09, max 8.49. Latency: read avg 0.263 ms, max 1.59 ms; **write avg 13.1 ms** (NEW). Node iowait avg 0.149 cores, max 0.635; IO PSI some avg 4.7%, max 21.0%. OS disk `sda` util avg 1.0%. VERIFIED vs prior (prior used >140 MB/s: 46.8%; at the exact P20 line of 150 MB/s it is 41.8%).

### Network

`sum(rate(container_network_receive|transmit_bytes_total{namespace="trenchers",pod="clickhouse-0"}[5m]))` and `rate(node_network_*_bytes_total{instance="10.224.1.38:9100",device="eth0"}[5m])`.

| Metric | 7 d avg | 7 d p95 | 7 d max | 7 d total | 24 h total | 30 d avg / max |
|---|---|---|---|---|---|---|
| Pod rx | **19.1 MB/s** | 54.6 MB/s | **116.2 MB/s** | **11.59 TB** | 2.99 TB | 37.1 MB/s / **289.3 MB/s** (storm) |
| Pod tx | 0.19 MB/s | 0.30 MB/s | 8.65 MB/s | 115.8 GB | 26.5 GB | |
| Node eth0 rx / tx | 19.2 / 0.30 MB/s | | 115.6 / 8.89 MB/s | | | |

VERIFIED. Receive is Blob reads (7 d `ReadBufferFromAzureBytes` 10.06 TB of 11.59 TB rx); peak 0.93 Gbps vs 12.5 Gbps NIC.

### PVC used % and growth (`kubelet_volume_stats_used_bytes{persistentvolumeclaim="clickhouse-data-clickhouse-0"}`, range 14 d step 1 d at 14:25Z, plus `offset 20d`)

| Date | GB | | Date | GB |
|---|---|---|---|---|
| 09-10 (offset 20d) | 185.43 | | 09-24 | 239.14 |
| 09-16 | 213.24 | | 09-25 | 243.54 |
| 09-17 | 217.48 | | 09-26 | 250.42 |
| 09-18 | 219.57 | | 09-27 | 256.25 |
| 09-19 | 221.30 | | 09-28 | 261.01 |
| 09-20 | 225.89 | | 09-29 | 266.81 |
| 09-21 | 230.31 | | 09-30 | **270.96 (50.1%)** |
| 09-22 | 234.46 | | | |
| 09-23 | 237.63 | | | |

Growth: 20 d 4.28 GB/d; 14 d 4.12; 7 d **4.76**; 24 h 4.15. Day-to-day range 1.5-6.9 GB. DIFFERS slightly from prior (prior 4-day 5.55 GB/d; the 09-26..27 days were the fast ones, 09-30 is back to 4.15). FS cache (`FilesystemCacheBytes`) 48.28 GB flat, so growth is MergeTree data. Runway: eviction line at 10% free = 54.08 GB → 486.71 GB used → **215.7 GB / 4.76 = 45 d (~2026-11-14)**; full at 57 d.

---

## 3. ClickHouse exporter (7 d, per day; `prom_query_range` step 86400, points are the 24 h ending at 14:29Z of the labelled day; `increase(...[1d])` for counters, `avg/max_over_time(...[1d])` for gauges)

| Day (24 h to 14:29Z) | 09-23 | 09-24 | 09-25 | 09-26 | 09-27 | 09-28 | 09-29 | 09-30 |
|---|---|---|---|---|---|---|---|---|
| InsertedRows (M) | 210.8 | 215.3 | 199.5 | **1,055.8** | 488.3 | 288.7 | 241.0 | **1,372.5** |
| InsertedBytes (GB) | 43.8 | 44.4 | 41.5 | 231.1 | 110.3 | 64.3 | 53.3 | 327.8 |
| SelectedBytes (TB) | 66.5 | 75.1 | 71.4 | 85.5 | 69.6 | 107.0 | **125.7** | 67.6 |
| SelectedRows (G) | 1,117 | 1,275 | 1,155 | 1,289 | 986 | 1,274 | 1,651 | 783 |
| MergedRows (G) | 19.1 | 18.4 | 21.6 | 19.9 | 19.7 | 22.4 | 21.9 | 20.1 |
| MergedUncompressedBytes (TB) | 1.05 | 1.01 | 1.07 | 1.13 | 1.66 | 1.75 | 1.67 | 1.32 |
| Query (M) | 1.92 | 1.98 | 1.90 | 2.14 | 1.95 | 1.74 | 1.61 | 1.78 |
| SelectQuery (M) | 1.70 | 1.77 | 1.69 | 1.90 | 1.65 | 1.41 | 1.29 | 1.48 |
| InsertQuery (k) | 211 | 209 | 209 | 231 | 298 | 323 | 322 | 283 |
| FailedQuery | 1,653 | 1,942 | 1,979 | 3,023 | 3,253 | 2,722 | 2,214 | **10,398** |
| FailedInsertQuery / DelayedInserts / RejectedInserts | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| PartsActive avg / max | 6,031 / 6,186 | 6,033 / 6,129 | 6,199 / 6,381 | 6,349 / 6,586 | 6,679 / 8,094 | 6,976 / 8,655 | 7,164 / **8,787** | 7,253 / 7,469 |
| MaxPartCountForPartition max | 293 | 293 | 301 | 301 | 305 | 305 | 305 | **321** |
| Merge active avg / max | 0.07 / 5 | 0.07 / 4 | 0.09 / 6 | 0.08 / 4 | 0.21 / 11 | 0.41 / 13 | 0.42 / 13 | 0.12 / 13 |
| BackgroundMergesAndMutationsPoolTask avg / max | 0.07 / 5 | 0.07 / 4 | 0.09 / 6 | 0.08 / 4 | 0.21 / 13 | 0.42 / 13 | 0.44 / 13 | 0.12 / 13 |
| Concurrent `Query` max | 9 | 13 | 21 | 28 | 14 | 23 | 19 | 12 |
| DetachedParts | 1,144 | 1,144 | 1,144 | 1,144 | 1,144 | 1,144 | 1,144 | 1,144 |
| FilesystemCacheBytes avg (GB) | 48.28 | 48.28 | 48.28 | 48.28 | 48.28 | 48.28 | 48.28 | 48.28 |
| MarkCacheBytes avg (GB) | 2.03 | 2.09 | 2.14 | 2.147 | 2.147 | 2.147 | 2.147 | 2.147 (cap) |
| AzureGetObject (M) | 0.76 | 0.86 | 0.93 | 1.32 | 1.19 | 1.61 | 1.07 | 1.23 |
| ReadBufferFromAzureBytes (TB) | 0.59 | 0.62 | 0.69 | 1.04 | 0.90 | **2.34** | 1.79 | **2.68** |
| ReadBufferFromAzureRequestsErrors | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| AzureUpload | 153 | 1,208 | 2,833 | 108 | 3,337 | 1,043 | 564 | 432 |
| CachedReadBufferReadFromCacheBytes (TB) | 6.32 | 6.99 | 6.44 | 5.34 | 4.79 | 6.41 | 8.79 | 3.68 |
| CachedReadBufferCacheWriteBytes (GB) | 6.6 | 5.6 | 3.5 | 2.7 | 0.67 | 1.29 | 0.73 | 0.89 |
| FilesystemCacheEvictedBytes (GB) | 6.6 | 5.6 | 3.5 | 2.7 | 0.67 | 1.29 | 0.73 | 0.90 |

7 d totals (`increase(...[7d])` at 14:30Z): InsertedRows **3.86 G**; MergedRows **143.97 G (37x)**; SelectedBytes **601.9 TB**; Query 13.09 M; FailedQuery 25,534 (0.195%); AzureGetObject 8.21 M; ReadBufferFromAzureBytes **10.06 TB**; CachedReadFromCache 42.45 TB (**80.8% byte hit**); OSReadBytes 81.73 TB. VERIFIED vs prior. Instant: PartsActive 7,209, MaxPartCountForPartition 321, TotalBytesOfMergeTreeTables 409.55 GB, TotalRows 3.060 G.

Error metrics, daily `increase(ClickHouseErrorMetric_*[1d])`:

| Error | 09-23 | 09-24 | 09-25 | 09-26 | 09-27 | 09-28 | 09-29 | 09-30 | cumulative since 08-26 (14:28Z) |
|---|---|---|---|---|---|---|---|---|---|
| ALL | 1,807 | 2,117 | 2,170 | 3,481 | 4,451 | 3,167 | 2,576 | **11,764** | 156,414 |
| TIMEOUT_EXCEEDED | 1,499 | 1,714 | 1,817 | 1,974 | 2,251 | 2,334 | 2,073 | 2,806 | 73,465 |
| TOO_MANY_ROWS | 28 | 57 | 31 | 186 | 145 | 141 | 55 | 174 | 18,233 |
| TOO_MANY_BYTES | 6 | 28 | 19 | 124 | 80 | 136 | 97 | 202 | 23,676 |
| MEMORY_LIMIT_EXCEEDED | 63 | 62 | 67 | 220 | 127 | 8 | 0 | 40 | 3,089 |
| READONLY | 0 | 0 | 0 | 566 | 659 | 70 | 0 | **7,243** | 8,539 |
| CANNOT_PARSE_INPUT_ASSERTION_FAILED | 0 | 0 | 0 | 144 | 863 | 7 | 0 | **999** | 9,092 |
| NETWORK_ERROR | 154 | 147 | 152 | 213 | 305 | 422 | 307 | 212 | 5,433 |
| SOCKET_TIMEOUT | 0 | 2 | 4 | 0 | 0 | 0 | 0 | 0 | (prior 7,122) |
| SETTING_CONSTRAINT_VIOLATION | 0 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | (prior 6,353) |
| AZURE_BLOB_STORAGE_ERROR | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |

NEW vs prior (prior had only cumulative; per-day was rejected by the proxy). Per-metric daily `increase` works.

`up{job="clickhouse",pod="clickhouse-0"}`: 20,160 / 20,160 samples = 1 over 7 d, 70,138 samples avg 1 over 24.4 d; **no scrape gaps** (the 5,000+-error proxy limit is why prior could not compute this). VERIFIED.

Recording rules (exist; `prom_query_range` 14 d step 1 d, `avg_over_time`/`max_over_time(rule[1d])`):

| Day | parts_created:rate15m avg / max | blob_get_object:rate1h avg / max | timeouts:increase6h max | selected_rows_per_select:5m avg / max (M) | merged_rows:rate1h avg / max (k) |
|---|---|---|---|---|---|
| 09-17 | 11.8 / 13.0 | 32.2 / 54.9 | 1,407 | 1.37 / 4.99 | 254 / 510 |
| 09-18 | 12.0 / 13.2 | 27.4 / 39.9 | 1,031 | 2.02 / 4.69 | 269 / 502 |
| 09-19 | 12.0 / 13.2 | 25.8 / 37.4 | 1,495 | 1.83 / 4.30 | 262 / 507 |
| 09-20 | 12.0 / 13.2 | 23.9 / 45.5 | 1,219 | 0.97 / 3.23 | 261 / 515 |
| 09-21 | 12.1 / 18.0 | 17.6 / 35.5 | 396 | 1.06 / 2.75 | 266 / 505 |
| 09-22 | 7.5 / 13.5 | 18.8 / 46.3 | 422 | 0.74 / 4.61 | 247 / 512 |
| 09-23 | 4.5 / 4.6 | 8.8 / 16.6 | 430 | 0.67 / 1.61 | 214 / 483 |
| 09-24 | 4.5 / 5.5 | 10.0 / 14.4 | 475 | 0.72 / 1.47 | 212 / 476 |
| 09-25 | 4.5 / 5.5 | 10.3 / 31.7 | 674 | 0.70 / 3.43 | 252 / 526 |
| 09-26 | 5.0 / 7.8 | 15.5 / 32.9 | 775 | 0.73 / 1.45 | 228 / 509 |
| 09-27 | 8.9 / 14.0 | 14.0 / 31.0 | 793 | 0.64 / 1.39 | 233 / 498 |
| 09-28 | 9.4 / 17.5 | 18.6 / 43.4 | 735 | 0.98 / 2.19 | 256 / 497 |
| 09-29 | 9.2 / 11.4 | 12.5 / 21.8 | 605 | 1.34 / 2.29 | 255 / 514 |
| 09-30 | 6.6 / 11.0 | 14.0 / 23.5 | 812 | 0.57 / 2.07 | 234 / 512 |

Reading: parts_created halved on 09-22/23 (a deploy), rose again 09-27; timeouts/6 h fell from ~1,200-1,500 to ~400 on 09-21 and have crept back to ~800; selected rows per SELECT fell from 1.4-2.0 M to ~0.7 M after 09-20 but spiked to 1.34 M on 09-29.

---

## 4. st-indexerd

Commands: MCP `k8s_pods(search=indexer)`, `k8s_pod_detail(trenchers, st-indexerd-69ccc66f8-rjwxs)`; PromQL `kube_pod_container_resource_limits|requests{container="st-indexerd"}`, `sum(increase(kube_pod_container_status_restarts_total{container="st-indexerd"}[30d]))`, `count(count_over_time(kube_pod_info{created_by_name=~"st-indexerd.*"}[30d]))`, `max(container_memory_working_set_bytes{container="st-indexerd"})` stats.

| Item | Value |
|---|---|
| Pod | `st-indexerd-69ccc66f8-rjwxs` on `aks-dataarm8-40553639-vmss000005`, image `ghcr.io/trenchersai/solana-terminal/st-indexerd:99a7270d...`, **started 2026-09-30T14:04:29Z** (a whole-fleet rollout of `99a7270d` at 14:04Z: st-api, st-ws-server, st-botd, st-ai, st-labd, alt-fleetd, st-support all replaced), Ready 14:06:49Z after 7 startup-probe and 6 readiness-probe 503s |
| Requests / limits | cpu 3 / 7; memory 13,824 Mi (14.50 GB) / **20 Gi (21.47 GB)** |
| Restarts 30 d | **0 container restarts** across **48 distinct pods** (48 = deploys/replacements, none crash-loops); no `last_terminated_reason` series |
| Memory WS | 7 d avg 15.17 GB, p95 18.22 GB, **max 18.36 GB = 85.5% of limit**; 30 d avg 12.57 GB, max 18.36 GB; now 10.08 GB (fresh pod). Daily max (GB) 09-16..09-30: 12.57, 11.48, 13.23, 11.90, 12.80, 10.57, 11.85, 14.02, 14.76, 8.20, 11.69, **17.05, 17.33, 18.26**, 10.08 (rising plateau 09-27..29, reset by today's deploy) |
| CPU | 7 d avg 2.92 cores, max 4.60 (limit 7) |

### Metric names matching `st_indexer.*(ch|writer|dedup|phantom|slot|rollup|flush|channel|drop)` (`prom_discover search=st_indexer`, 593 names)

- ch: `st_indexer_ch_burn_24h`, `ch_burn_gauge_hour_seconds`, `ch_burn_hash_read_bytes_1h`, `_24h`, `_p95_7d`, `ch_burn_ledger_hours_total`, `ch_burn_ledger_missing_hours`, `ch_burn_ledger_newest_hour_seconds`, `ch_dedup_probe_failures_total`, `ch_flush_errors_total`, `ch_inserts_total`, `ch_last_insert_timestamp_seconds`, `ch_newest_data_slot`, `ch_newest_data_timestamp_seconds`, `ch_old_lane_dropped_total`, `ch_raw_read_total`, `ch_read_guard_tripped`, `ch_rows_total`, `ch_schema_ok`
- writer: `st_indexer_writer_slot_gate_armed`, `slot_ledger_late_writer_copies_total`
- dedup: `st_indexer_ch_dedup_probe_failures_total`
- phantom: `st_indexer_phantom_audit_skipped_slots_total`, `phantom_audit_slots_total`, `phantom_audit_windows_total`, `phantom_skipped_slot_rows`, `phantom_skipped_slot_rows_total`
- rollup: `st_indexer_rollup_answer_total`, `rollup_distrust_all`, `rollup_distrust_fallback_total`, `rollup_distrusted_mints`, `rollup_repair_ledger_overflow_total`, `rollup_repair_pending_cells`, `rollup_repair_total`, `rollup_shadow_last_rel_error`, `rollup_shadow_total`, `rollup_zero_disagreements_total`
- flush: `st_indexer_ch_flush_errors_total`, `snapshot_flush_failures_total`
- channel: none
- drop: `boosts_dropped_total`, `cutover_rows_dropped_total`, `exec_fee_inflated_send_dropped_total`, `holder_book_vault_rows_dropped_total`, `ingest_dust_dropped_total`, `ingest_slot_expected_dropped_total`, `ingest_slot_late_note_dropped_total`, `ingest_slot_partial_dropped_total`, `lane_marks_dropped_total`, `oracle_cold_trade_drops_total`, `pro_router_inbox_dropped_total`, `pro_router_set_full_dropped_total`, `pumpswap_deferred_dropped_total`, `pumpswap_deferred_dropped_in_scope_total`, `quote_price_log_dropped_total`, `shadow_trade_keys_dropped_total`, `unpriced_send_dropped_total`, `v4_undecodable_direction_drops_total`
- slot (selection): `blockmeta_slot_gaps_total`, `slot_audit_missing_slots_total`, `slot_ledger_{arm_pending,frontier_slot,frontier_stalls_total,sealed_slots_total,tracked_slots}`, `slot_rejudge_total`, `lane_barrier_slot`, `lane_blockmeta_slot`, `progress_slot`, `shadow_slot`, `heal_cursor_slot`, `restart_gap_{slots,open_slots}`, `watermark_{lag_slots,slots_behind}`, `live_frontier_slots_behind`, `gap_queue_slots`, `stream_late_frame_max_distance_slots`, `transfers_backfill_{cursor,durable}_slot`, `cutover_slot`, `event_index_band_cutover_slot`, `pumpswap_raw_index_cutover_slot`

### 7 d values (`sum(increase(metric[7d])) by (labels)` at 14:30Z; gauges instant)

Insert counts (`st_indexer_ch_inserts_total`, outcome=committed / failed):

| table | committed | failed | | table | committed | failed |
|---|---|---|---|---|---|---|
| trades | 425,620 | 0 | | dex_checked | 50,498 | 791 |
| trades_unpriced | 233,089 | 1,719 | | watermark | 41,204 | 144 |
| token_card | 227,954 | 1,777 | | wallet_links | 37,901 | 0 |
| slot_expected | 224,170 | 1,849 | | shed_ranges | 29,009 | 0 |
| creates | 213,200 | 1,815 | | holder_snapshots | 16,107 | 0 |
| fee_claims | 126,448 | 953 | | dex_orders | 3,838 | 668 |
| holder_book_meta | 124,924 | 0 | | token_boosts | 1,689 | 419 |
| holder_state | 122,028 | 0 | | wallet_transfers | 969 | 0 |
| cohorts | 94,693 | 1,266 | | exec_fee_inflated | 56,607 | 0 |
| transfers | 78,609 | 2 | | coverage | 53,351 | 0 |
| graduations | 52,835 | 1,059 | | **total** | **2,214,743** | **12,462 (0.56%)** |

`st_indexer_ch_flush_errors_total` 7 d: **14,783**. `ch_dedup_probe_failures_total` 7 d: 11. `ch_raw_read_total` 7 d: 572,130. `ch_old_lane_dropped_total` (reason past_retention): 0 on all 10 lanes. Gauges now: `ch_read_guard_tripped` 0, `ch_schema_ok` 1, last insert 20 s ago, newest data 22 s old, `writer_slot_gate_armed` 0, `ch_burn_24h` 68.5 TB, `ch_burn_hash_read_bytes_24h` 35.06 TB, `ch_burn_hash_read_bytes_p95_7d` 1.72 TB, `ch_burn_ledger_missing_hours` 0.

Rows (`st_indexer_ch_rows_total`, 7 d): inserted holder_state 337.5 M, **trades 224.1 M**, transfers 42.6 M, trades_unpriced 20.1 M, slot_expected 4.39 M, holder_book_meta 3.93 M, token_card 2.93 M, cohorts 1.50 M, creates 1.05 M, fee_claims 545 k, wallet_links 428 k, coverage 293 k, dex_checked 199 k, exec_fee_inflated 197 k, shed_ranges 115 k, graduations 64.8 k, watermarks 42.6 k, holder_snapshots 39.2 k, dex_orders 17.5 k, token_boosts 14.9 k, wallet_transfers 1.0 k (sum ~640 M app rows vs 3.86 G ClickHouse `InsertedRows`: MV fan-out ~6x). **Dropped: trades 5.70 M, trades_unpriced 709 k**, trades `heal_enqueue_refused` 18.1 k, `dropped_catchup_too_old` 28. **Dedup outcomes on trades: dedup_preexisting 4.92 M, dedup_in_batch 301.7 k, dedup_committed 35.8 k, dedup_boot_band 404.**

Ingest channel/queue: `ingest_queue_depth` now 0, **max 7 d 4,154**; `ingest_queue_saturated_total` 7 d **438,684**; `ingest_dust_dropped_total` 21.09 M; `ingest_slot_partial_dropped` 6,145; `ingest_slot_late_note_dropped` 38,042; `ingest_slot_expected_dropped` 0; `lane_marks_dropped` 0; `snapshot_flush_failures_total` **69,295**; `ingest_missing_rows` 972 k; `ingest_duplicate_band_rows` 7.11 M.

Rollup answers (`st_indexer_rollup_answer_total` by reason, 7 d): ok 716,926; **gate_closed 314,865**; zero_flag_off 204,702; zero_unanchored 1,762; query_error 11; all other reasons 0. `rollup_distrust_all` 0, `rollup_distrusted_mints` 0, `rollup_distrust_fallback` 1, `rollup_repair_*` 0, `rollup_repair_pending_cells` 0, `mint_daily_gate_open` 1, `mint_daily_inflated_days` 2, `mint_daily_worst_fold_ratio` 100, `mint_daily_drifted_backfill_days` 0.

Recount / phantoms (7 d): `recount_phantom_rows_total` **25,510**; `recount_missing_rows_total` 1,555,920; `recount_passes` ok 9 / replay_failed 4; `phantom_skipped_slot_rows_total` 2,009; `phantom_audit_slots_total` 1.64 M; `trade_duplicate_keys_total` 299,851; `trade_key_collisions_total` 45,567; `trade_fork_reinclusions_total` 3,001; `heal_inserted_rows_total` 1.28 M; `restart_gap_total` 281; `restart_gap_unhealed_rows` 222.

Read-side latency the indexer sees from ClickHouse (7 d): `candle_reads_total` ok 382,262 / error 532 (0.14%), `candle_read_seconds` p50 18.8 ms / p95 121 ms (`histogram_quantile` over `rate(...[7d])`); `terminal_http_requests_total` 1.44 M, p95 140 ms; `cold_card_reads` served 24,161 / absent 2,394 / neg_cached 1,760; `holder_book_read_outcomes` complete 102 / no_snapshot 3,662 / read_failed 9; `trades_recent_reads` off 12,490 (feature off).

### st-api / st-ws ClickHouse query latency or timeouts

**None exist.** `prom_discover search=st_api` (25 names) has only `st_api:availability_*`, `st_api_bot_events_critical_mode`, `st_api_order_fact_*`, `st_api_pg_pulse_parity_{checked,missing,probe_unbuildable_total,recheck_total,skipped}`, `st_api_token_identity_cache_total`; `st_ws_*` (4 names) is Solana RPC (`st_ws_rpc_requests_total` 7 d: ok 47,604 / upstream_error 110). The only per-query ClickHouse latency view is server-side (`ClickHouseErrorMetric_TIMEOUT_EXCEEDED`, `system.query_log`). UNKNOWN from the client side.

---

## 5. Blob `trenchchcold` / container `ch-cold`

Commands: `az storage account show -n trenchchcold`; `az storage account blob-service-properties show --account-name trenchchcold -g franktrench-production`; `az storage account management-policy show ...`; `az storage container list --account-name trenchchcold --auth-mode login`; `az storage container exists ... -n ch-backups`; `az monitor metrics list --resource <account id>[/blobServices/default] --metric ... --start-time 2026-08-31T00:00:00Z --end-time 2026-09-30T14:00:00Z --interval P1D` and `--start-time 2026-09-23T14:00:00Z --interval PT1H`, `--filter "ResponseType eq '*'"`.

| Property | Value | vs prior |
|---|---|---|
| Account | StorageV2, **Standard_LRS**, access tier **Hot**, germanywestcentral, created 2026-06-21T20:16Z, TLS1_2, HTTPS only, allowBlobPublicAccess false, **allowSharedKeyAccess null (allowed)**, publicNetworkAccess null (enabled) | VERIFIED |
| Network rules | **defaultAction Allow**, 0 IP rules, 0 VNet rules | VERIFIED |
| Blob soft delete | enabled **false**; container soft delete null; versioning null; change feed null; restore policy null; last-access tracking null | VERIFIED |
| Lifecycle policy | `ManagementPolicyNotFound` | VERIFIED |
| Containers | 1: `ch-cold` (2026-06-21T20:17Z). **`ch-backups` exists: false** | VERIFIED |
| Other accounts in sub | flowlogtrenchgwc01, trenchersimg, trenchsharesgwc01 (all Standard_LRS Hot) - none is a backup account | NEW |
| UsedCapacity | 164,653,913,863 B flat 08-31..09-07 → **188,795,191,171 B (188.8 GB) at 2026-09-30T00:00Z**; +24.1 GB since 09-08 (1.05 GB/d) but **only +1.46 GB in the last 5 days** (187.33 → 188.80), i.e. cold moves nearly stopped since 09-25 | VERIFIED / NEW |
| BlobCount (`az monitor metrics list --resource <id>/blobServices/default --metric BlobCount --interval P1D --aggregation Average`, 09-23..09-30) | 56,200 (09-23) → 56,716 → 59,554 → 60,392 → 62,430 → 64,687 → 65,233 → **65,633 (09-30)**: **+9,433 blobs in 7 d for only +4.6 GB of capacity = ~0.49 MB per new blob**, i.e. the cold moves since 09-23 are almost entirely tiny parts (small-part churn reaching Blob, not bulk tiering) | VERIFIED (prior 65,699) + NEW |
| Availability | 100.0% every day (30 d) and every hour (7 d) | VERIFIED |
| SuccessServerLatency | 30 d daily avg 23.2 ms (15.2-35.1); 7 d hourly avg 24.9 ms, max 42.2 ms | VERIFIED |
| SuccessE2ELatency | 30 d daily avg 34.5 ms (22.0-53.5); 7 d hourly avg 36.9 ms, **max 141.3 ms** | VERIFIED |

Transactions by ResponseType, 30 d (08-31..09-30 14:00Z): Success 49,781,727; **NetworkError 1,585,793 (3.09%)**; ClientThrottlingError 43; AuthenticationError 15; ClientOtherError 6; AuthorizationError 4; ServerBusyError 0; Throttling (server) 0. Total 51,367,588. 7 d hourly: Success 8,004,960 (max 110,338/h), **NetworkError 193,023 (2.35%, max 2,848/h)**, ClientThrottlingError 43 (one hour), others 2.

Daily Success / NetworkError: 08-31 930k/20.8k; 09-01 902k/21.4k; 09-02 925k/12.3k; 09-03 821k/13.9k; 09-04 866k/11.8k; 09-05 934k/14.7k; 09-06 1,071k/13.9k; 09-07 821k/10.5k; **09-08 1,425k/61.1k; 09-09 1,889k/73.4k; 09-10 1,572k/76.8k; 09-11 2,412k/106k; 09-12 3,374k/153k; 09-13 3,543k/125k; 09-14 2,823k/111k; 09-15 2,884k/112k; 09-16 2,871k/78.8k; 09-17 2,347k/92.5k; 09-18 2,330k/101k; 09-19 2,195k/50.2k**; 09-20 1,602k/15.4k; 09-21 1,910k/71.2k; 09-22 892k/34.8k; 09-23 802k/19.4k; 09-24 793k/15.9k; 09-25 1,200k/22.3k; 09-26 1,275k/22.6k; 09-27 1,254k/30.0k; 09-28 1,338k/34.9k; 09-29 1,171k/36.7k; 09-30 (14 h) 608k/22.1k.

Egress (TB/day): 08-31 0.67, 09-01 0.73, 02 0.73, 03 0.67, 04 0.71, 05 0.76, 06 0.81, 07 0.61, **08 3.28, 09 4.26, 10 4.26, 11 5.48, 12 6.51, 13 5.56, 14 4.94, 15 4.95, 16 4.40, 17 4.61, 18 5.27, 19 2.74**, 20 0.69, 21 1.00, 22 0.75, 23 0.62, 24 0.59, 25 0.97, 26 1.14, **27 1.55, 28 2.08, 29 2.51, 30 (14 h) 1.32**. 30 d sum **75.2 TB**. 7 d hourly: 10.47 TB, avg 62.3 GB/h, **max hour 245.3 GB (= 68 MB/s sustained)**. Ingress rounds to 0.00 TB every day (prior: 48.8 GB / 30 d). VERIFIED; the 09-27..30 rise is NEW-confirmed (matches `ReadBufferFromAzureBytes` 2.34 / 1.79 / 2.68 TB on 09-28/29/30).

---

## 6. Backups

Commands: `az snapshot list`; `az snapshot show -n <name>`; `az backup vault list`; `az resource list --resource-type Microsoft.DataProtection/backupVaults` and `Microsoft.RecoveryServices/vaults`; `az storage container exists -n ch-backups`; MCP `k8s_pod_detail`; PromQL `kube_statefulset_*`; k8s event stream; manifest grep.

| Check | Result | vs prior |
|---|---|---|
| Recovery Services vaults | 0 | VERIFIED |
| DataProtection vaults | 0 (both `az resource list` queries return 0) | VERIFIED |
| Disk snapshots | `ch-pre-949-20260727`: source `clickhouse-data-restored`, **2026-07-27T10:50Z (65 d old)**, incremental, Standard_LRS, **137,438,953,472 B (128 GiB, i.e. the pre-P20-expand disk)**; `ch-snap-fra`: source `ch-snap-src`, 2026-06-15T22:35Z, incremental, 34,359,738,368 B (32 GiB); `staging-ch-seed` (trenchers-testing, 2026-09-05, of `staging-ch-disk`) is not prod | VERIFIED + sizes NEW |
| `ch-backups` container | does not exist | VERIFIED |
| Sidecar manifest vs live | manifest `k8s/frankfurt/data/clickhouse.yaml` lines 1526-1700: `altinity/clickhouse-backup:2.8.0`, REMOTE azblob container `ch-backups`, `BACKUPS_TO_KEEP_LOCAL/REMOTE`, `WATCH_INTERVAL`, `FULL_INTERVAL`, ServiceMonitor with basicAuth secret `ch-backup-api-auth` (lines 1804-1887, comment at 1815-1865 says the secret does not exist yet). **Live pod: 1 container; StatefulSet gen 12 = observed 12; the ServiceMonitor IS applied and is being rejected every reconcile** (`secrets "ch-backup-api-auth" not found`, 14:10:38Z) | VERIFIED + NEW |
| Blob-side protection | none (section 5) | VERIFIED |
| PV reclaim | Retain | VERIFIED |
| **RPO today** | **65 d for hot data (and that snapshot predates the P20 expand, 128 GiB vs 272 GB used now); no copy of Blob cold data at all** | VERIFIED |

---

## 7. Cost

Sources: MCP `azure_cost` (14:09Z, USD); `az rest POST https://management.azure.com/subscriptions/<sub>/providers/Microsoft.CostManagement/query?api-version=2023-11-01` (type ActualCost; three bodies: granularity Monthly by ResourceGroupName 2026-07-01..09-30; granularity None by ResourceId + Meter 2026-08-31..09-30; granularity Monthly by ResourceId + MeterCategory 2026-07-01..09-30; all unfiltered - a body with an `or` of `In` + `Contains` dimension filters is rejected with BadRequest and the API also returns HTTP 429 when called more than ~3 times a minute). `az rest GET /subscriptions/<id>?api-version=2020-01-01` for the offer. The subscription bills in INR; the API's own `CostUSD` column is used for USD.

| Item | Value |
|---|---|
| Subscription offer | `quotaId: Sponsored_2016-01-01`, spendingLimit Off, state Enabled → **Azure Sponsorship (credits)**; bills in **INR** |
| Whole-sub MTD (MCP `azure_cost`) | **$7,898.27**; by service: Foundry Models 2,830.62, GitHub 1,660.56, Virtual Machines 1,644.63, Storage 520.47, Bandwidth 502.75, Load Balancer 357.13, Virtual Network 210.07, Log Analytics 121.88, Azure Monitor 26.82, Network Watcher 23.32 |
| By RG MTD (MCP) | franktrench-production 3,024.57; MC_franktrench-production 2,498.28; "" (GitHub/Foundry) 1,660.56; MC_trenchers-testing_staging 688.88; networkwatcherrg 23.32 |
| Cluster `franktrench-production` MTD (MCP `infra_cluster.costUSD`) | **$5,522.85** |
| Monthly by RG (Cost Mgmt, INR / USD) | **2026-07**: franktrench-production 33,242 / 352; MC RG 102,294 / 1,084; staging-eastus MC 6,537 / 69; networkwatcher 5,138 / 54 → ~147k INR / ~$1,559. **2026-08**: 31,231 / 327 (blank RG); franktrench-production 33,083 / 346; MC RG 133,122 / 1,392; networkwatcher 2,883 / 30 → ~200k INR / ~$2,095. **2026-09 (to date)**: blank RG 159,363 / 1,668; franktrench-production 290,266 / 3,038; MC RG 239,758 / 2,509; testing MC 66,111 / 692; networkwatcher 2,238 / 23; trenchers-testing 254 / 3 → **~758k INR / ~$7,933** (implied 95.5 INR/USD) |
| ClickHouse footprint, last 30 d (**re-measured**: `az rest` Cost Management query, ActualCost, Custom 2026-08-31..2026-09-30, granularity None, grouped by ResourceId + Meter, no filter (517 rows), client-side grep on chpoole4 / clickhouse-data-restored / trenchchcold / ch-pre-949 / ch-snap-fra; `CostUSD` column is the API's own conversion) | `aks-chpoole4-36914366-vmss` E4ps v6 **16,913.03 INR / $177.01**; same VMSS `Standard Data Transfer Out` (internet egress) 5,054.75 / $52.90; `Intra-Region Egress` 1,076.58 / $11.27, Ingress 6.73 / $0.07; `clickhouse-data-restored` **P20 LRS Disk 7,773.38 / $81.35**; chpoole4 OS disks P10: current `..os__1_386c51c2..` 2,092.46 / $21.90 + superseded `..7081ab7d..` 209.82 / $2.20 + **9 short-lived instance OS disks at 1.49-1.52 INR each** (`..20ba0d10, 3ed9d38d, 5fa25a58, 6c4709bc, 805b3e8b, 87cb5c8c, 9aa8bab9, a311701c, c4dcb853`) 13.5 / $0.18; `trenchchcold` Hot Read Operations **2,100.49 / $21.98**, Hot LRS Data Stored 306.30 / $3.21, Hot LRS Write Operations 6.25 / $0.07, DTO 0.29, list ops 0.01; snapshots `ch-pre-949-20260727` 617.44 / $6.46, `ch-snap-fra` 110.02 / $1.15 → **36,280.8 INR = $379.8 / 30 d**. (Not prod: `staging-ch-seed` snapshot 254.19 / $2.66.) **VERIFIED vs prior ($377).** Of the $380, $53 is internet egress attributed to the VM (ClickHouse pod tx is only 116 GB/7 d, so this is another workload on the node or the daemonsets: UNKNOWN which) |
| Same resources, 3 monthly buckets (Cost Mgmt, granularity Monthly, grouped by ResourceId + MeterCategory, INR / USD) | **2026-07**: `trenchchcold` Storage **32,932.73 / $348.89** (a one-off: 8.5x August; initial cold upload/restore or a read storm, UNKNOWN which), `clickhouse-data-restored` Storage 2,046.33 / $21.68 (= P10 then), snapshots 88.27 + 107.46 / $2.08. **2026-08**: chpoole4 VM 5,684.07 / $59.43 (node created ~08-20) + Bandwidth 1,356.16 / $14.18; OS disk 750.06 / $7.84; data disk 3,185.86 / $33.31 (P10 → P20 on 08-26); trenchchcold Storage 3,930.68 / $41.09; snapshots 611.94 + 108.89 / $7.54. **2026-09 (to 09-30)**: VM 16,408.00 / $171.73, Bandwidth 4,897.30 / $51.26, Virtual Network 1,083.31 / $11.34; OS disks 2,025.57 + 209.82 + 9 × ~1.5 / $23.6; **data disk P20 7,524.89 / $78.76**; trenchchcold Storage 2,363.10 / $24.73; snapshots 597.70 + 106.51 / $7.37 → **~$369 for September** |
| Same footprint at list price (section 8) | VM 160.6 + P20 80.54 + OS P10 21.68 + Blob (188.8 GB × 0.018 = 3.4; ~50 M reads × $0.0043/10k = 21.5) + snapshots (160 GiB × 0.05 = 8.0) = **~$296/mo** excluding the node's internet egress line |

---

## 8. Sizing options with list prices (Retail Prices API, `armRegionName eq 'germanywestcentral'`, `currencyCode=USD`, `priceType eq 'Consumption'`, fetched 14:22Z; month = 730 h)

| Item | List price | Query |
|---|---|---|
| Premium SSD v1 P10 / P15 / **P20** / P30 / P40 / P50 (LRS) | 21.68 / 41.81 / **80.54** / **148.68** / **284.94** / 545.10 per month | `productName eq 'Premium SSD Managed Disks'`, meter `P.. LRS Disk` |
| Premium SSD v2 (LRS) capacity | $0.00013 /GiB/h = **$0.0949 /GiB-month** | `contains(productName,'Premium SSD v2')`, meter `Premium LRS Provisioned Capacity` |
| Premium SSD v2 IOPS beyond 3,000 free | $0.000008 /IOPS/h = **$0.00584 /IOPS-month** | meter `Premium LRS Provisioned IOPS` |
| Premium SSD v2 MBps beyond 125 free | $0.000065 /MBps/h = **$0.0475 /MBps-month** | meter `Premium LRS Provisioned Throughput (MBps)` |
| PSSD v2 offered in region? | **Yes**: `az vm list-skus -l germanywestcentral --resource-type disks` (completed in the background run, ~200 s) lists `PremiumV2_LRS`, tier Premium, **zones 1,2,3, 0 restrictions**. PSSD v2 is zonal-only. **chpoole4 VMSS/pool has `zones: null`**, so PSSD v2 would need a **new zonal node pool** (E4ps_v6 is available in zones 1,2,3) plus a data migration; a non-zonal disk cannot be converted in place | NEW |
| Standard_E4ps_v6 / E8ps_v6 / E16ps_v6 Linux | **$0.22 / $0.441 / $0.882 per hour = $160.6 / $321.9 / $643.9 per month** | `armSkuName eq 'Standard_E?ps_v6'` (non-Spot, non-Windows) |
| Blob GPv2 flat namespace, Hot LRS | stored **$0.018 /GB-mo** (first 50 TB; 0.0188 / 0.0196 tiers exist in the other direction), **read $0.0043 /10k**, write $0.054 /10k, all-other ops $0.0043 /10k | `productName eq 'General Block Blob v2'` |
| Blob Cool LRS | stored **$0.01 /GB-mo**, **read $0.01 /10k**, write $0.10 /10k, data retrieval $0.01 /GB, early delete $0.01 /GB | same |
| (HNS accounts: Hot stored 0.018, read 0.0056/10k; Cool read 0.013/10k) | | `General Block Blob v2 Hierarchical Namespace` |
| Managed-disk snapshots | Standard HDD LRS **$0.05 /GB-mo** (what the two prod snapshots use); Premium LRS snapshots $0.145 /GB-mo | `contains(meterName,'Snapshot')` |
| Internet egress | first 100 GB free, then **$0.08 /GB** to 10 TB, 0.065 to 50 TB | `serviceName eq 'Bandwidth'` |

Note on Cool for `ch-cold`: at the 30 d run-rate of ~51 M reads/mo, Cool would cost 51 M/10k × $0.01 = $51/mo in reads + 75 TB × $0.01/GB retrieval = **$750/mo** vs Hot ~$22 reads + $3.4 storage. **Cool is a net loss by >20x for this access pattern; do not tier `ch-cold`.**

### Monthly cost table (list, USD; "today" base = VM 160.6 + P20 80.54 + OS P10 21.68 + Blob ~25 + snapshots ~8 = 296)

| Option | Delta vs today | Monthly | Notes |
|---|---|---|---|
| (a) Today: E4ps_v6 + P20 512 GiB | - | **~$296** (bill ~$377 incl. node egress lines) | P20 = 2,300 IOPS / 150 MB/s; observed p95 3,313 IOPS / 243 MB/s |
| (b) P30 1 TiB instead of P20 | +68.1 | **~$364** | 5,000 IOPS / 200 MB/s, but the VM uncached cap is 6,400 IOPS / 212 MB/s; p95 throughput 243 MB/s still relies on host cache. Online resize (disk grows to 1 TiB, no downtime beyond a fs grow) |
| (c) P40 2 TiB | +204.4 | **~$500** | 7,500 IOPS / 250 MB/s, both above the E4ps_v6 uncached cap → wasted on this VM |
| (d) PSSD v2 1 TiB, 5,000 IOPS, 200 MBps | 1,024 × 0.0949 = 97.2 + 2,000 × 0.00584 = 11.7 + 75 × 0.0475 = 3.6 = 112.4 → +31.9 | **~$328** | Cheapest way to 5k/200; **requires a zonal node pool + migration (new pool, new disk, snapshot-copy or restore)**; no host caching on PSSD v2 (ReadOnly cache unsupported), so the 18k-IOPS cached reads disappear and the disk must carry all 2-7k IOPS itself |
| (e) E8ps_v6 (same P20) | +161.3 | **~$457** | 8 vCPU / 64 GiB, uncached 12,800 IOPS / 424 MB/s; doubles RAM headroom (page cache) which is where 82% of working set lives; disk line unchanged |
| (f) Replica: second E4ps_v6 + P30 + OS P10 | +160.6 + 148.7 + 21.7 = +331 | **~$627** | Needs Keeper (3 small pods) and Replicated* tables; also gives a real backup target |

---

## 9. AKS health

| Check | Result |
|---|---|
| provisioningState | cluster **Failed**, 8/9 pools Failed, `labdchpool` Succeeded (`az aks list`, `az aks nodepool list`) |
| k8s version | 1.34 (cluster), 1.34.8 (control plane and all kubelets); testing cluster 1.34.10 |
| Node reboots 30 d | 0 (`changes(node_boot_time_seconds{instance="10.224.1.38:9100"}[30d])`=0; boot 2026-08-20T17:52Z) |
| NotReady 30 d | 0 (`increase(kube_node_status_condition{node=...,condition="Ready",status="false"}[30d])`=0) |
| Cordon/drain 30 d | **16 changes of `kube_node_spec_unschedulable` = 8 cordon/uncordon cycles, 457 × 30 s = 3.8 h cordoned in total, all between 2026-09-06 and 2026-09-16** (`changes(...[30d])`=16, `sum_over_time(...[30d])`=457 of 70,149 samples; the 14 d hourly series is all 0). With 30-min sampling of `kube_node_spec_unschedulable offset 14d` the visible cordons are **2026-09-08 ~15:30-16:40Z (~1.5 h), 2026-09-11 ~16:40-17:10Z, 2026-09-13 ~03:10Z**; the other 5 cycles were shorter than 30 min. Pod never moved (PDB minAvailable 1 blocks eviction); every other node in the cluster has 0 changes. **Corroboration from billing: 9 short-lived chpoole4 OS disks (`..os__1_20ba0d10`, `3ed9d38d`, `5fa25a58`, `6c4709bc`, `805b3e8b`, `87cb5c8c`, `9aa8bab9`, `a311701c`, `c4dcb853`, ~1.5 INR each = a few hours of P10) plus stale instance names `vmss000003..00000a` in kube-state-metrics** → AKS repeatedly created replacement instances for this pool in early September and tore them down (surge node for an upgrade/reimage that could not drain the ClickHouse node), which is the most likely origin of `provisioningState: Failed` |
| Disk attach events | none in the current event window; k8s events retain ~1 h only (150 newest events all from 14:04-14:20Z today) |
| Events today (14:04-14:20Z) | fleet rollout of image `99a7270d` (st-api, st-ws-server, st-indexerd, st-botd, st-ai, st-labd, alt-fleetd, st-support, glitchtip-migrate); loki-0 OOMKilled on obsd4 at 14:13Z; ServiceMonitor `clickhouse-backup` rejected (missing secret); HPA st-api/st-ws-server metric errors during rollout |
| Monitoring dead-man | `monitoring_health` state ok, Watchdog age 42 s |

---

## 10. Benchmark access

| Item | Result |
|---|---|
| `az aks list` | `staging` in RG `trenchers-testing`, germanywestcentral, 1.34 / 1.34.10, **Succeeded**, fqdn `staging-trenchers-testin-9f6c9d-pb41owjh.hcp.germanywestcentral.azmk8s.io` |
| Credentials | `az aks get-credentials --resource-group trenchers-testing --name staging --file /tmp/claude-1000/-home-anand-TrenchersAI/e09fbba2-23e4-4b3f-94dd-070f8e65a8f2/scratchpad/kube-testing --overwrite-existing` → merged context `staging`; `kubectl auth can-i create pods/exec -n ft-1` = **yes**; `patch statefulsets` = yes |
| Namespaces | default, feed, ft-1, ft-2, ft-3, ingress-nginx, testing-system |
| ClickHouse pods | `kubectl get pods -A \| grep -i click` → **none running**. `kubectl get sts -A \| grep click` → `ft-1/clickhouse 0/0` (22 d) and `ft-1/clickhouse-evm 0/0` (21 d) |
| StatefulSet spec (`ft-1/clickhouse`) | image `altinity/clickhouse-server:25.3.8.10042.altinitystable` + sidecar `altinity/clickhouse-backup:2.8.0@sha256:d830170d...`; nodeSelector `workload=ft-1-data`; requests 1 CPU / 7 Gi, limits 2 CPU / 8 Gi. `clickhouse-evm`: same image, `workload=ft-1-evm`, 1.5/6 Gi req, 3/8 Gi lim |
| PVCs | `ft-1/ch-data-clickhouse-0` **128 Gi** `managed-csi` (Standard SSD) Bound (22 d); `ft-1/ch-data-clickhouse-evm-0` 64 Gi managed-csi (21 d). Data retained |
| Node pools (`az aks nodepool list -g trenchers-testing --cluster-name staging`) | `apptest` D2ps_v6 ×1 (only running node); `ft1data` **Standard_D4ps_v6 autoscale 0-1, currently 0**, taint/label `workload=ft-1-data`; `ft1evm` D4ps_v6 0-1; ft1app/ft2*/ft3* D2ps_v6 0-1 |
| Services / config | `svc/clickhouse` and `svc/clickhouse-evm` headless (8123, 9000); ConfigMaps `clickhouse-config`, `clickhouse-evm-config`, `clickhouse-workload-rollup-sql`, `grafana-dashboard-clickhouse-benchmark`, `grafana-dashboard-clickhouse-workload` |
| `SELECT version()` / `pulse.trades` sorting key on ft-1 | **UNKNOWN** - pods are scaled to 0, nothing to exec into. Image tag says 25.3.8.10042 |
| Prod `clickhouse-lab` (via `k8s_pods` only) | `trenchers/clickhouse-lab-0` Running 1/1 on `aks-labdchpool-63288350-vmss000000` (E2ps_v6, 2 vCPU / 16 GiB), image `altinity/clickhouse-server:25.3.8.10042.altinitystable@sha256:63ca6101...`, limits 2 CPU / 13 GiB, started 2026-09-29T07:37:33Z, 0 restarts, PVC `lab-data-clickhouse-lab-0` 256 Gi `managed-csi-premium` (P15) 6.80 GB used (3%). Not exec'd |

**Recipe for a benchmark agent (testing cluster only; nothing here touches prod):**

```
export KUBECONFIG=/tmp/claude-1000/-home-anand-TrenchersAI/e09fbba2-23e4-4b3f-94dd-070f8e65a8f2/scratchpad/kube-testing
# (or re-create: az aks get-credentials -g trenchers-testing -n staging --file $KUBECONFIG --overwrite-existing)
kubectl -n ft-1 scale sts/clickhouse --replicas=1          # autoscaler brings up 1x D4ps_v6 in pool ft1data (~3-5 min)
kubectl -n ft-1 rollout status sts/clickhouse --timeout=10m
kubectl -n ft-1 exec clickhouse-0 -c clickhouse -- clickhouse-client -q "SELECT version()"
kubectl -n ft-1 exec clickhouse-0 -c clickhouse -- clickhouse-client -q \
  "SELECT name, sorting_key, partition_key, total_rows, formatReadableSize(total_bytes) FROM system.tables WHERE database='pulse' AND name LIKE 'trades%' FORMAT PrettyCompact"
# when done:
kubectl -n ft-1 scale sts/clickhouse --replicas=0           # pool scales back to 0
```

Caveats for representativeness: ft-1 runs on **D4ps_v6 (4 vCPU / 16 GiB) + 128 Gi Standard SSD (500 IOPS / 60 MB/s class)** vs prod E4ps_v6 (32 GiB) + P20; it is fine for schema/plan/row-count comparisons and for measuring *relative* read amplification (bytes read per query), not for absolute latency or disk-saturation numbers. For a like-for-like IO benchmark, add a pool `az aks nodepool add -g trenchers-testing --cluster-name staging -n ft1chbench -s Standard_E4ps_v6 -c 1 --node-taints workload=ft-1-data:NoSchedule --labels workload=ft-1-data` and a `managed-premium` 512 Gi PVC (P20) or a `PremiumV2_LRS` StorageClass on a zonal pool (`--zones 1`).

---

## UNKNOWN / not obtainable

| Item | Why | Needed |
|---|---|---|
| Which pod/daemonset produces the $53/mo internet egress billed to the chpoole4 VMSS | no per-pod internet-egress metric; ClickHouse pod tx is 116 GB/7 d | NSG flow logs (`flowlogtrenchgwc01` account exists) / Hubble |
| What July's one-off $349 `trenchchcold` Storage charge was | needs the July per-meter split | `az rest` cost query for 2026-07 by Meter on that resource |
| ft-1 ClickHouse version / `pulse.trades` sorting key | StatefulSets scaled to 0 | run the recipe above |
| Why `CachedReadBufferCacheWriteBytes` is ~0.1% of Blob reads | needs `system.settings` / `system.filesystem_cache_settings` | SQL (other agent) |
| Source of the READONLY / CANNOT_PARSE bursts on 09-26/27/30 | needs `system.query_log` / `system.errors` | SQL (other agent) |
| What cordoned the chpoole4 node 8 times 09-06..09-16 | k8s events expired; activity log needs a >14 d query | `az monitor activity-log list --resource-group MC_... --start-time 2026-09-05` |
| Client-side ClickHouse query latency in st-api/st-ws | no such metrics exported | instrument (`st_api_ch_query_seconds` histogram) |
| E4ps_v6 NIC bandwidth | not in `list-skus` | documented 12,500 Mbps |

## Commands / tools used (reproducibility)

```
az account show ; az rest --method get --url https://management.azure.com/subscriptions/<sub>?api-version=2020-01-01
az aks list -o table ; az aks nodepool list -g franktrench-production --cluster-name franktrench-production -o table
az aks nodepool list -g trenchers-testing --cluster-name staging
az vmss show / list-instances -g MC_franktrench-production_franktrench-production_germanywestcentral -n aks-chpoole4-36914366-vmss
az vm list-skus -l germanywestcentral --resource-type virtualMachines [--size Standard_E4ps_v6]
az disk show -g MC_... -n clickhouse-data-restored ; az disk list -g MC_...
az snapshot list ; az snapshot show -g MC_... -n ch-pre-949-20260727 | ch-snap-fra
az backup vault list ; az resource list --resource-type Microsoft.DataProtection/backupVaults | Microsoft.RecoveryServices/vaults
az storage account show -n trenchchcold ; az storage account list
az storage account blob-service-properties show --account-name trenchchcold -g franktrench-production
az storage account management-policy show --account-name trenchchcold -g franktrench-production
az storage container list --account-name trenchchcold --auth-mode login ; az storage container exists --account-name trenchchcold --auth-mode login -n ch-backups
az monitor metrics list --resource <trenchchcold id>[/blobServices/default] --metric UsedCapacity|BlobCount|BlobCapacity|Transactions|Egress|Ingress|Availability|SuccessE2ELatency|SuccessServerLatency --start-time 2026-08-31T00:00:00Z --end-time 2026-09-30T14:00:00Z --interval P1D [--filter "ResponseType eq '*'"] ; same with --start-time 2026-09-23T14:00:00Z --interval PT1H
az rest --method post --url https://management.azure.com/subscriptions/<sub>/providers/Microsoft.CostManagement/query?api-version=2023-11-01 --body @{ActualCost; Monthly by ResourceGroupName 07-01..09-30 | None by ResourceId+Meter 08-31..09-30 | Monthly by ResourceId+MeterCategory 07-01..09-30}
curl -G https://prices.azure.com/api/retail/prices --data-urlencode "$filter=armRegionName eq 'germanywestcentral' and <serviceName/productName/armSkuName predicates> and priceType eq 'Consumption'" --data-urlencode currencyCode=USD
az aks get-credentials -g trenchers-testing -n staging --file <scratch>/kube-testing ; kubectl --kubeconfig <that> get pods -A | get pvc -A | get sts -A | get sts -n ft-1 clickhouse -o jsonpath | get nodes -o wide | auth can-i create pods/exec -n ft-1
MCP trenchers-ops-ro: monitoring_health, infra_cluster, infra_storage, k8s_pods, k8s_pod_detail, k8s_events, azure_cost, prom_discover, prom_query, prom_query_range
PromQL families: container_cpu_usage_seconds_total, container_cpu_cfs_*, container_memory_working_set_bytes|rss|cache, container_network_*, kubelet_volume_stats_*, node_disk_* (instance 10.224.1.38:9100 device sdb|sda), node_cpu_seconds_total{mode="iowait"}, node_pressure_*, node_memory_*, node_network_*{device="eth0"}, node_boot_time_seconds, node_uname_info, kube_node_*, kube_pod_*, kube_statefulset_*, kube_poddisruptionbudget_*, kube_persistentvolume_info, ClickHouseMetrics_*, ClickHouseAsyncMetrics_*, ClickHouseProfileEvents_*, ClickHouseErrorMetric_*, clickhouse:* recording rules, st_indexer_*, st_api_*, st_ws_*, up{job="clickhouse"}, prometheus_tsdb_retention_limit_seconds
Stats idiom: label_replace(min|avg|quantile(0.5|0.95)|max|count_over_time((<expr>)[<win>:5m]),"stat","<name>","","") or ... ; shares: count_over_time((<expr> > <thr>)[<win>:5m]) / count_over_time((<expr>)[<win>:5m])
Repo: /home/anand/TrenchersAI/solana-terminal k8s/frankfurt/data/clickhouse.yaml (grep for sidecar / cache / PDB / ch-backup-api-auth)
```
