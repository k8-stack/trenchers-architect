# Production ClickHouse host / infra inventory (READ-ONLY audit)

Collected 2026-09-30 12:57Z to 13:09Z. All timestamps UTC.
Identity: `az` default account = harsh@trenchers.ai, subscription "Azure subscription 1" `9f6c9d94-284e-4dcf-81d0-c03949964b49`, tenant harshtrenchers.onmicrosoft.com (this is the sub that holds `franktrench-production`; the `~/.azure-prakhar` SP sees a different, empty sub `22464ed9-...`). Prometheus/K8s reads via the `trenchers-ops-ro` MCP (cluster context `franktrench-production`). kubectl was not used (RBAC-forbidden). No ClickHouse SQL was run.
Manifest read: `/home/anand/TrenchersAI/st-wt-chaudit2/k8s/frankfurt/data/clickhouse.yaml` (worktree HEAD `99a7270df`; file last changed by merge `4a1a31f3d` 2026-09-20, PR #2527 `feat/phase0b-clickhouse-backups`) and `clickhouse-static-pv.yaml`.

Headline findings (details in sections below):
1. **No usable backup exists.** No Recovery Services / DataProtection vault, no disk backup instance, `ch-backups` container does not exist, and the `clickhouse-backup` sidecar in the manifest is **not deployed** (live pod has 1 container, StatefulSet revision `clickhouse-675675b474`, gen 12 = observed 12, zero `clickhouse_backup_*` series). Only two ad-hoc snapshots of the data disk exist: `ch-pre-949-20260727` (2026-07-27, 65 days old) and `ch-snap-fra` (2026-06-15, the disk's origin). Effective RPO today = 65 days.
2. **Azure Blob `ch-cold` has no protection at all**: soft delete off, container soft delete off, versioning off, change feed off, no lifecycle policy, LRS only, and the account firewall default action is `Allow` (no IP/VNet rules; shared-key access not disabled).
3. **The AKS cluster and 8 of 9 node pools are in `provisioningState: Failed`** (power state Running; cluster SKU Free tier, no uptime SLA). Only `labdchpool` reports Succeeded.
4. **The P20 data disk is running above its uncached ceiling by relying on host cache**: 7-day sdb throughput avg 140 MB/s, p95 243 MB/s, max 350 MB/s vs P20's 150 MB/s / 2,300 IOPS provisioned; 46.8% of 5-min samples exceed 140 MB/s; IOPS avg 2,010, p95 3,313, max 7,366; util avg 65%, p95 87%, max 99%. It works only because the data disk is attached with `caching: ReadOnly` (VM cached limit 18,000 IOPS / 250 MB/s).
5. **Memory working set peaks at 98% of the 24Gi limit** (max 25.25 GB of 25.77 GB); ClickHouse tracked memory peaked at 18.99 GB of the 20 GB `max_server_memory_usage` in the last 7 days. RSS is only ~5.8 GB avg; the rest is page cache (reclaimable), so no OOM yet, but there is no headroom.
6. **Hot volume growing ~4.9 GB/day (accelerating to ~5.5 GB/day over the last 4 days)**: 270.9 GB used of 540.8 GB. The `move_factor 0.10` cold-eviction line (54 GB free) is reached in ~44 days (~mid-Nov 2026) at the current rate; disk full in ~55 days.
7. **Blob read storm 2026-09-08..18**: 4.3-6.4 TB/day egress from `trenchchcold` (74.7 TB in 30 days against a 188.8 GB object set = each byte read ~13x/day on average over the month). 1.58M `NetworkError` responses (3.1% of 50.8M transactions) in 30 days. Read-op cost tripled during the storm. Rising again 09-27..29 (1.9-2.7 TB/day).
8. **1,144 detached parts** sitting on the server (constant across 7 days) and `MaxPartCountForPartition` 293-319 (parts_to_delay_insert default is 1000, throw 3000). 8,194 cumulative `READONLY` errors and 9,028 `CANNOT_PARSE_INPUT_ASSERTION_FAILED` since the 08-26 restart need SQL-side explanation (other agent).

---

## 1. AKS cluster and node pools

Source: `az aks list -o table`, `az aks show -g franktrench-production -n franktrench-production`, `az aks nodepool list --cluster-name franktrench-production -g franktrench-production`, MCP `infra_cluster(name=franktrench-production)` at 12:57Z.

| Item | Value |
|---|---|
| Cluster | `franktrench-production`, RG `franktrench-production`, germanywestcentral, node RG `MC_franktrench-production_franktrench-production_germanywestcentral` |
| Kubernetes | 1.34 (current 1.34.8); kubelet v1.34.8 on all nodes; containerd 1.7.34-2 |
| SKU / tier | Base / **Free** (no uptime SLA) |
| provisioningState | **Failed** (powerState Running). `az monitor activity-log list --status Failed` over 14d returned nothing, so the failure predates 2026-09-16 |
| Network | Azure CNI, networkPolicy none, Standard LB, no authorized API IP ranges, not private |
| Upgrade | upgradeChannel null (no auto-upgrade), nodeOsUpgradeChannel NodeImage |
| Disk encryption set | none (platform-managed keys) |
| Namespaces | aks-command, chatwoot, coroot, default, holmes, kube-system, monitoring, staging, trenchers |
| Cluster cost (MCP infra_cluster, azure source) | $5,508.56 USD month-to-date |

Node pools (all Ubuntu Linux, Managed OS disk, mode User unless noted, no availability zones on any pool, no autoscaler except apparm):

| Pool | VM size | vCPU | RAM GiB | Count | Zones | OS disk | Taints | Labels | provisioningState | live CPU/mem % (MCP) |
|---|---|---|---|---|---|---|---|---|---|---|
| apparm (System) | Standard_D4pls_v6 | 4 | 8 | 2 (autoscale 2-3) | none | 128 GB | none | none | Failed | 12 / 52 |
| botdf4 | Standard_F4als_v6 | 4 | 8 | 1 | none | 128 GB | workload=botd:NoSchedule | workload=botd | Failed | 29 / 43 |
| **chpoole4** | **Standard_E4ps_v6** | **4** | **32 (31 usable)** | **1** | **none** | **128 GB Premium_LRS (P10), caching ReadOnly** | **workload=clickhouse:NoSchedule** | **workload=clickhouse** | **Failed** | **31 / 67** |
| dataarm8 | Standard_D8ps_v6 | 8 | 32 | 1 | none | 256 GB | workload=data:NoSchedule | none | Failed | 54 / 62 |
| labdchpool | Standard_E2ps_v6 | 2 | 16 | 1 | none | 128 GB | workload=clickhouse-lab:NoSchedule | workload=clickhouse-lab | Succeeded | 17 / 21 |
| obsd4 | Standard_D4ps_v6 | 4 | 16 | 1 | none | 128 GB | none | purpose=monitoring | Failed | 29 / 68 |
| stagingarm | Standard_D4ps_v6 | 4 | 16 | 1 | none | 128 GB | staging=true:NoSchedule | workload=staging | Failed | 16 / 39 |
| stgdata | Standard_E4ps_v6 | 4 | 32 | 1 | none | 128 GB | workload=staging-data:NoSchedule | workload=staging-data | Failed | 73 / 66 |
| tunerchpool | Standard_D2ps_v6 | 2 | 8 | 1 | none | 128 GB | workload=clickhouse-lab-staging:NoSchedule | workload=clickhouse-lab-staging | Failed | 90 / 72 |

### The ClickHouse node

Source: `az vmss list-instances -g MC_... -n aks-chpoole4-36914366-vmss`, `az vmss show`, MCP `k8s_pod_detail`, Prometheus `kube_node_info`, `kube_node_status_*`.

| Item | Value |
|---|---|
| Node | `aks-chpoole4-36914366-vmss000000`, internal IP 10.224.1.38, age 40d (MCP), VMSS Uniform, instance 0, no zone, not Spot |
| OS | Ubuntu 22.04.5 LTS, kernel 5.15.0-1118-azure, aarch64 |
| Capacity / allocatable | 4 CPU / 3.86 CPU; 33,587,027,968 B (31.28 GiB) / 32,800,595,968 B (30.55 GiB) allocatable; ephemeral 132.99 GB |
| Pods on node | 12 (clickhouse-0 + daemonsets) |
| OS disk | Premium_LRS, caching ReadOnly, 128 GB (P10) |
| Data disk (lun 0) | `clickhouse-data-restored`, Premium_LRS, **caching ReadOnly** |
| Accelerated networking | true |

`Standard_E4ps_v6` SKU capabilities (`az vm list-skus -l germanywestcentral --size Standard_E4ps_v6 --resource-type virtualMachines`, no restrictions in this region):

| Capability | Value |
|---|---|
| vCPUs / arch | 4 / Arm64 (Cobalt 100), 1 vCPU per core |
| MemoryGB | 32 |
| UncachedDiskIOPS | **6,400** |
| UncachedDiskBytesPerSecond | **212,000,000 (212 MB/s)** |
| CombinedTempDiskAndCachedIOPS | 18,000 |
| CombinedTempDiskAndCachedReadBytesPerSecond / Write | 250,000,000 / 250,000,000 (250 MB/s) |
| MaxDataDiskCount | 12 |
| MaxNetworkInterfaces | 2 |
| PremiumIO | True; EphemeralOSDiskSupported False; MaxResourceVolumeMB 0 (no temp disk) |
| Network bandwidth | NOT exposed by `list-skus`. Microsoft's Epsv6 sizes page documents **12,500 Mbps** for E4ps_v6 (documented figure, not measured here). |

So the VM's uncached ceiling (6,400 IOPS / 212 MB/s) is NOT the binding limit; the **P20 disk's own 2,300 IOPS / 150 MB/s** is (see section 3), except that ReadOnly host caching lifts effective reads toward the 18,000 IOPS / 250 MB/s cached limit.

---

## 2. The clickhouse-0 pod

Source: MCP `k8s_pod_detail(namespace=trenchers,pod=clickhouse-0)` at 12:57Z; Prometheus (`prom_query`, `prom_query_range` 7d step 3600s) at 13:01-13:06Z.

| Item | Value |
|---|---|
| Image | `docker.io/clickhouse/clickhouse-server:24.8.14.39` (`sha256:1ffa82edee000a42c09313bd9f1293d94c570aee74babc1b3ca9983a35fa597b`) |
| Containers running | **1** (`clickhouse`). The `clickhouse-backup` sidecar (`altinity/clickhouse-backup:2.8.0@sha256:d830170d...`, `server --watch`, REMOTE_STORAGE azblob, container `ch-backups`, FULL_INTERVAL 24h, BACKUPS_TO_KEEP_REMOTE 180, port 7171) is present in the manifest but **not in the live pod** |
| StatefulSet | `clickhouse`, replicas 1, current = update revision `clickhouse-675675b474`, generation 12 = observedGeneration 12 (live object is fully rolled out and does NOT contain the sidecar; the post-#2527 manifest was never applied) |
| Requests / limits | cpu 2 / 4, memory 24Gi / 24Gi (Burstable QoS) |
| Ports | 8123 http, 9000 native, 9363 prometheus |
| Scheduling | nodeSelector `workload=clickhouse`; tolerations workload=clickhouse:NoSchedule, not-ready/unreachable 300s, memory-pressure |
| ServiceAccount | default |
| Volumes | `clickhouse-data` (PVC), `clickhouse-config` (ConfigMap), token |
| Started | pod 2026-08-26T07:02:16Z, container 07:02:22Z, Ready 07:02:42Z (= P20 expand restart). ClickHouse `Uptime` 3,045,859 s = 35.25 d at 13:03:52Z |
| Restarts | 0 (kube_pod_container_status_restarts_total = 0; 7d increase 0) |
| Events | none |
| PDB | `clickhouse` minAvailable 1 (from manifest; blocks node drain) |

CPU usage, container `clickhouse` (`sum(rate(container_cpu_usage_seconds_total{namespace="trenchers",pod="clickhouse-0",container="clickhouse"}[5m]))`, 7d window 09-23 13:01Z to 09-30 13:01Z):

| Stat | cores |
|---|---|
| min (5m) | 0.52 |
| avg | 1.43 |
| p95 | 2.28 |
| max (5m) | 3.58 (limit 4) |
| CFS throttled periods 7d | 1,261 of 6,047,632 (0.02%) |

Hourly means: 0.56-1.5 cores 09-23..09-27 07:00, then a sustained **2.0-2.46 core plateau from 09-27 08:00Z to 09-29 19:00Z (~60 h)**, back to 0.8-1.0 on 09-30.

Memory (`container_memory_working_set_bytes` etc., 7d):

| Stat | bytes | GiB |
|---|---|---|
| working set min | 16,480,194,560 | 15.35 |
| working set avg | 22,966,291,139 | 21.39 |
| **working set max** | **25,246,699,520** | **23.51 (98% of the 24Gi = 25,769,803,776 limit)** |
| RSS avg / max | 5,815,181,746 / 11,334,008,832 | 5.42 / 10.56 |
| page cache avg (container_memory_cache) | 18,908,305,276 | 17.61 |

Hourly working-set samples sit at 20-24.8 GB almost continuously; the hourly series never dropped below 17.7 GB. The limit is effectively "24Gi of which ~18 GiB is reclaimable page cache".

---

## 3. Disks

### PVC / PV / Azure disk

Source: MCP `infra_storage` (12:57Z), Prometheus `kube_persistentvolume_info`, `kubelet_volume_stats_*`, `az disk list -g MC_...`, `az disk show -n clickhouse-data-restored`, `az vmss list-instances`.

| Item | Value |
|---|---|
| PVC | `clickhouse-data-clickhouse-0` ns trenchers, Bound, storageClass `managed-premium` (disk.csi.azure.com), RWO, age 106d |
| PV | `clickhouse-data-restored-pv`, **static**, reclaimPolicy **Retain**, csi handle `.../MC_franktrench-production_.../disks/clickhouse-data-restored` |
| Capacity | 549,755,813,888 B = 512 GiB (kubelet `capacity_bytes` 540,788,023,296 after ext4 overhead = 503.6 GiB) |
| Used (kubelet, 13:03Z) | 270,858,567,680 B = **252.2 GiB, 50.1%**; available 269,911,425,024 B; inodes 272,737 / 33,554,432 |
| Azure disk | `clickhouse-data-restored`, Premium_LRS, **tier P20**, created 2026-06-15T23:17Z from snapshot `ch-snap-fra` (createOption Copy), state Attached, encryption EncryptionAtRestWithPlatformKey, publicNetworkAccess Disabled, networkAccessPolicy DenyAll, no zone, bursting not enabled (null) |
| Provisioned perf | `diskMBpsReadWrite` **150** (from `az disk show`); IOPS field null in the API, documented P20 = **2,300 IOPS / 150 MB/s** (Premium SSD v1 tier table). Bursting for P20 is on-demand only (not enabled) |
| Host caching | **ReadOnly** (VMSS instance `dataDisks[0].caching`; managed-premium CSI class default) |
| Second disk for blob cache | **None.** The blob cache lives on the same PVC at `/var/lib/clickhouse/blob_cache/`, `max_size` 45Gi (manifest); live `FilesystemCacheBytes` 48,284,404,397 B = 44.97 GiB (at cap). So hot MergeTree data is ~270.9 - 48.3 = ~222.6 GB of the used space |
| OS disk | separate P10 (128 GB), sda, util avg 1% |

### 7-day disk actuals (node-exporter, device `sdb` on instance 10.224.1.38:9100 = the P20)

Query pattern: `avg_over_time((rate(node_disk_reads_completed_total{instance="10.224.1.38:9100",device="sdb"}[5m]) + rate(node_disk_writes_completed_total{...}[5m]))[7d:5m])` etc. Window ends 13:06Z.

| Metric | min | avg | p95 | max | notes |
|---|---|---|---|---|---|
| IOPS (r+w) | 362 | **2,010** | **3,313** | **7,366** | P20 provisioned 2,300; reads avg 1,971 / writes avg 39 |
| Throughput (r+w) | 17.8 MB/s | **140.3 MB/s** | **243.4 MB/s** | **349.6 MB/s** | P20 provisioned 150 MB/s; reads avg 135.0 MB/s, writes avg 5.3 MB/s |
| Utilisation (io_time) | 21.4% | **64.9%** | **86.6%** | **99.3%** | 33 of 2,016 five-minute samples >90% |
| Samples with >140 MB/s | | | | **944 / 2,016 = 46.8%** | i.e. nearly half the week runs above the P20 uncached cap (served from ReadOnly host cache) |
| Queue depth (io_time_weighted) | | 1.09 | | 8.49 | |
| Read latency | | 0.26 ms | | 1.59 ms | cache-hit dominated |
| 7d totals | reads 1,191.7M ops / **81.59 TB**; writes 23.76M ops / 3.23 TB | | | | matches ClickHouse `OSReadBytes` 7d 81.49 TB |
| Last 24h | read avg 163.6 MB/s, util 62.8% | | | | |

Instant at 13:03:52Z: sdb read 1,842 IOPS / 141.0 MB/s, write 52.8 IOPS / 4.7 MB/s, util 56.9%.

Node CPU iowait avg 0.15 core per CPU (0.6 of 4 cores), max 0.62-0.66 per CPU; IO PSI "some" avg 4.7%, max 21.0%.

### Volume growth (kubelet_volume_stats_used_bytes, PVC clickhouse-data-clickhouse-0)

Prometheus retention is 45 d (`prometheus_tsdb_retention_limit_seconds` 3,888,000) but the lowest stored timestamp is 2026-09-05T06:00Z, and this PVC series only has points from **2026-09-16** (offset 30d returned nothing). 30-day kubelet growth is therefore UNKNOWN; 14-day is available.

| Date (13:06Z) | used bytes | GB |
|---|---|---|
| 2026-09-16 | 212,635,934,720 | 212.6 |
| 2026-09-19 | 221,180,162,048 | 221.2 |
| 2026-09-23 | 236,802,547,712 | 236.8 |
| 2026-09-26 | 248,743,636,992 | 248.7 |
| 2026-09-28 | 260,240,871,424 | 260.2 |
| 2026-09-30 | 270,937,751,552 | 270.9 |

| Window | growth | rate |
|---|---|---|
| 14 d (09-16 to 09-30) | +58.3 GB | **4.16 GB/day** |
| 7 d (09-23 to 09-30) | +34.1 GB | **4.88 GB/day** |
| 4 d (09-26 to 09-30) | +22.2 GB | **5.55 GB/day** (accelerating) |

Runway at 4.9 GB/day: `move_factor` 0.10 eviction trigger at 10% of 540.8 GB = 54.1 GB free → 215.8 GB headroom → **~44 days (~2026-11-13)**; 100% full ~55 days. The blob cache is already at its 45Gi cap so it is not part of the growth.

---

## 4. Azure Blob: storage account `trenchchcold`, container `ch-cold`

Source: `az storage account show -n trenchchcold`, `az storage account blob-service-properties show`, `az storage account management-policy show`, `az storage container list --auth-mode login`, `az storage container exists -n ch-backups`, `az monitor metrics list` on the account and on `/blobServices/default` (13:00-13:07Z).

| Property | Value |
|---|---|
| Account | StorageV2, **Standard_LRS** (single-region, no geo copy), location germanywestcentral, RG franktrench-production, created 2026-06-21T20:16Z |
| Access tier | **Hot** (all 65,699 blobs are Hot BlockBlobs per the `Tier`/`BlobType` metric dimensions) |
| Containers | **1: `ch-cold`** (created 2026-06-21T20:17Z). **`ch-backups` does not exist** (`exists: false`) |
| Blob soft delete | **disabled** (`deleteRetentionPolicy.enabled=false`, allowPermanentDelete false) |
| Container soft delete | none (null) |
| Versioning | not enabled (null); change feed none; point-in-time restore none; last-access tracking none |
| Lifecycle management policy | **none** (`ManagementPolicyNotFound`) |
| Network | `networkRuleSet.defaultAction: Allow`, 0 IP rules, 0 VNet rules; publicNetworkAccess null (= enabled); allowBlobPublicAccess false; allowSharedKeyAccess null (= shared key allowed; the CH pod authenticates with the account key); TLS 1.2 min; HTTPS only |
| Size | `UsedCapacity` / `BlobCapacity` **188,797,448,993 B = 188.8 GB (175.8 GiB)** at 2026-09-30T12:07Z; **BlobCount 65,699**; ContainerCount 1 |
| Growth | UsedCapacity 164,653,913,863 B (2026-08-31T13:03Z) → 188,788,155,536 B (2026-09-29T13:03Z) = +24.13 GB / 29 d = **0.83 GB/day** |
| Availability / latency (30 d daily avg) | Availability 100.0%; SuccessE2ELatency avg 34.7 ms (21-54); SuccessServerLatency avg 23.3 ms (14.5-33.7) |

30-day account metrics (`--interval P1D --aggregation Total`, 2026-08-31 to 2026-09-30):

| Metric | 30-day total | max day |
|---|---|---|
| Transactions | **50,776,493** | 4,180,764 |
| Egress | **74,707,575,513,126 B = 74.71 TB** | 6.41 TB |
| Ingress | 48,801,962,531 B = 48.8 GB | 3.09 GB |

By API (blobServices, `ApiName` dimension, 30 d): GetBlob 50,763,218; PutBlob 11,257; PutBlock 879; PutBlockList 47; ListBlobs 19; ListContainers 9; GetBlobServiceProperties 8; Unknown 15.
By response type: Success 49,197,446; **NetworkError 1,577,940 (3.1%)**; ClientThrottlingError 43; AuthenticationError 15; AuthorizationError 4; ClientOtherError 5.

Daily blob Egress (TB): 08-31 0.71, 09-01 0.72, 09-02 0.69, 09-03 0.75, 09-04 0.73, 09-05 0.76, 09-06 0.71, 09-07 1.63, **09-08 4.28, 09-09 3.89, 09-10 5.31, 09-11 5.59, 09-12 6.39, 09-13 5.02, 09-14 4.27, 09-15 5.03, 09-16 4.85, 09-17 5.24, 09-18 4.58**, 09-19 0.89, 09-20 0.64, 09-21 1.04, 09-22 0.62, 09-23 0.66, 09-24 0.63, 09-25 1.11, 09-26 1.05, **09-27 2.36, 09-28 1.88, 09-29 2.72**.
Daily Ingress fell from ~2.9 GB/day (09-16..18) to ~0.55-1.3 GB/day (09-24..29).

Cross-check from the ClickHouse side (ProfileEvents, 7 d to 13:08Z): `ReadBufferFromAzureBytes` 9.95 TB (avg 16.6 MB/s, max 104.9 MB/s), `AzureGetObject` 8.17M, `AzureUpload` 9,487; last 24 h Azure reads 2.64 TB of the pod's 2.96 TB received.

---

## 5. Network

Source: Prometheus `container_network_*` for pod clickhouse-0 and `node_network_*` eth0 on 10.224.1.38:9100, 7 d to 13:03Z.

| Metric | now (5m) | 7d avg | 7d max (5m) | 7d total |
|---|---|---|---|---|
| Pod receive | 34.8 MB/s | **18.9 MB/s** | **116.2 MB/s** | **11.48 TB** |
| Pod transmit | 0.15 MB/s | 0.19 MB/s | 7.97 MB/s | 113.1 GB |
| Node eth0 receive | | 19.0 MB/s | 115.6 MB/s | |
| Node eth0 transmit | | 0.30 MB/s | 8.89 MB/s | |
| Last 24 h | rx 2.96 TB (of which Azure Blob reads 2.64 TB), tx 23.9 GB | | | |

Peak 116 MB/s = 0.93 Gbps, far below the documented 12.5 Gbps NIC limit. Receive is almost entirely Blob cold reads; transmit (query results to st-api/indexer) is tiny. ClickHouse's own `NetworkReceiveBytes`/`NetworkSendBytes` (client protocol only) are 0.17 / 0.04 MB/s.

---

## 6. ClickHouse Prometheus exporter (built-in `:9363/metrics`, ServiceMonitor `clickhouse`, 30 s)

Series available for pod clickhouse-0: **300 `ClickHouseMetrics_*`, 233 `ClickHouseAsyncMetrics_*`, 693 `ClickHouseProfileEvents_*`, 600 `ClickHouseErrorMetric_*`** (1,826 total). No `clickhouse_backup_*` series (sidecar absent). No `DiskUsed_blob*` / `DiskTotal_blob_cached` async metrics are exported (only `*_default`).

Current values at 2026-09-30T13:03:52Z (`prom_query` instant; rates are `rate(...[5m])` at 13:06:20Z):

| Group | Metric | Value |
|---|---|---|
| Parts | `ClickHouseMetrics_PartsActive` | 7,278 |
| | `ClickHouseMetrics_PartsOutdated` | 4,507 |
| | `ClickHouseAsyncMetrics_TotalPartsOfMergeTreeTables` | 7,068 |
| | `ClickHouseAsyncMetrics_MaxPartCountForPartition` | **319** |
| | `ClickHouseAsyncMetrics_NumberOfDetachedParts` | **1,144** (NumberOfDetachedByUserParts 0) |
| Merges | `ClickHouseMetrics_Merge` (active) | 0 |
| | `ClickHouseMetrics_BackgroundMergesAndMutationsPoolTask` | 0; `MergeTreeBackgroundExecutorThreadsActive` 48 |
| | `Merge` events/s | 2.71 |
| | `MergedRows`/s | 96,633; `MergedUncompressedBytes`/s 12.57 MB/s |
| | `BackgroundMovePoolTask`, `Move`, `PartMutation` | 0 / 0 / 0 |
| Inserts | `InsertedRows`/s | **2,454** (InsertedBytes 0.59 MB/s, InsertQuery 3.13/s) |
| | `DelayedInserts` (gauge and rate), `RejectedInserts` | 0 / 0 / 0 |
| Selects | `SelectQuery`/s | 20.97; `Query`/s 24.20; `FailedQuery`/s 0.156 |
| | `SelectedBytes`/s | **624.6 MB/s**; `SelectedRows`/s 6.55M |
| | `ClickHouseMetrics_Query` (concurrent) | 0; `Read` 2, `Write` 0 |
| Memory | `ClickHouseMetrics_MemoryTracking` | 5,732,601,936 B = 5.34 GiB (cap 20 GB) |
| | `MemoryResident` / `MemoryVirtual` / `MemoryShared` / `MemoryCode` | 5.73 GB / 53.0 GB / 213 MB / 250 MB |
| | `OSMemoryTotal` / `OSMemoryAvailable` / `OSMemoryCached` | 33.59 GB / 25.91 GB / 23.72 GB |
| | `TotalPrimaryKeyBytesInMemory` | 24.25 MB |
| Mark cache | `MarkCacheBytes` / `MarkCacheFiles` | 2,147,483,424 B (full, cap 2 GiB) / 7,067,482 |
| | hits/s, misses/s | 643.7 / 3.84 → **99.4% hit rate** (7d: 844.66M hits / 2.50M misses = 99.71%) |
| Uncompressed cache | `UncompressedCacheBytes` / `UncompressedCacheCells` | 0 / 0 (not enabled) |
| | hits/s, misses/s | 8.9 / 252.0 (7d 0.93M / 738.9M = 0.13%; the cache is effectively off) |
| Query cache | `QueryCacheBytes` / `QueryCacheEntries` | 0 / 0 |
| Filesystem (blob) cache | `FilesystemCacheBytes` = `FilesystemCacheSize` | 48,284,404,397 B = **44.97 GiB (at the 45Gi cap)**; `FilesystemCacheFiles`/`Elements`/`CacheFileSegments` 13,607; download queue 0; delayed cleanup 0 |
| | `CachedReadBufferReadFromCacheBytes`/s | 22.80 MB/s |
| | `CachedReadBufferReadFromSourceBytes`/s (= `ReadBufferFromAzureBytes`/s) | 14.35 MB/s → instantaneous byte hit rate 61%; 7d: 42.67 TB from cache vs 9.95 TB from Blob = **81.1%** |
| | `CachedReadBufferCacheWriteBytes`/s, `FilesystemCacheEvictedBytes`/s | **0 / 0** (misses at sample time were not being admitted to the cache; consistent with a bypass-cache reader or a full probation segment; needs SQL confirmation) |
| Azure disk ops | `AzureGetObject`/s 14.3; `AzureUpload`, `AzureListObjects`, `AzureDeleteObjects` /s | 0 / 0 / 0 |
| OS IO (server-wide) | `OSReadBytes`/s 86.0 MB/s; `OSWriteBytes`/s 3.82 MB/s; `OSIOWaitMicroseconds` 0 | |
| Connections | `HTTPConnection` 12; `TCPConnection` 0; `InterserverConnection` 0; `HTTPThreads` 27; `TCPThreads` 1; `MySQLThreads`/`PostgreSQLThreads` 0 | |
| Replication / Keeper | `ReplicatedFetch` 0, `ReplicatedSend` 0, `ReplicatedChecks` 0, `ReadonlyReplica` 0, `ReplicasMaxQueueSize` 0, `ReplicasSumQueueSize` 0, `ReplicasMaxAbsoluteDelay` 0, `ZooKeeperSession` 0, `ZooKeeperRequest` 0, `ZooKeeperInit` total 0, `ZooKeeperTransactions`/s 0, `ReplicatedPartFetches` total 0, `DistributedSend` 0 | **none** |
| Catalog | `NumberOfDatabases` 10; `NumberOfTables` 250; `TotalRowsOfMergeTreeTables` 3,051,455,373; `TotalBytesOfMergeTreeTables` 408,915,028,165 B (408.9 GB compressed, hot+cold) | |
| Disk (default volume) | `DiskTotal_default` 540,788,023,296; `DiskUsed_default` 270,876,598,272 (50.1%); `DiskAvailable_default` = `DiskUnreserved_default` 269,911,425,024; `FilesystemMainPathUsedINodes` 272,737 | |
| Spill | `TemporaryFilesForSort` 0, `TemporaryFilesForAggregation` 0 | |
| Misc | `Uptime` 3,045,859 s (35.25 d); `LoadAverage1` 1.15, `LoadAverage15` 1.56; `CompiledExpressionCacheCount` 230; `Jitter` 26 µs | |

7-day ranges (window ends 13:06-13:08Z; rates are 5-minute `rate()` sampled every 5 min via `min_over_time/avg_over_time/max_over_time(...[7d:5m])`; gauges via `..._over_time(metric[7d])`):

| Metric | min | avg | max | 7d total |
|---|---|---|---|---|
| InsertedRows/s | 1,540 | **6,363** | **156,803** | 3.84G rows |
| InsertQuery/s | 1.11 | 3.08 | 6.53 | |
| SelectQuery/s | 7.06 | 18.48 | 46.18 | |
| Query/s | | | | 13.09M queries |
| FailedQuery | 0 | | | 25,109 (0.19% of queries); FailedInsertQuery 0 |
| Parts (TotalPartsOfMergeTreeTables) | 5,834 | 6,491 | **8,675** | |
| MaxPartCountForPartition | 293 | 301.9 | 319 | |
| Merges active (`ClickHouseMetrics_Merge`) | 0 | 0.20 | **13** | BgMergePoolTask avg 0.21, max 13 |
| MergedRows/s | 26,751 | **238,437** | 610,915 | 144.86G rows merged vs 3.84G inserted (**~38x row write amplification**) |
| SelectedBytes/s | 292.4 MB/s | **996.2 MB/s** | **3.87 GB/s** | 602.7 TB |
| ReadBufferFromAzureBytes/s | | 16.6 MB/s | 104.9 MB/s | 9.95 TB |
| FilesystemCacheBytes | 48.25 GB | 48.28 GB | 48.32 GB | pinned at cap all week |
| MemoryTracking | 2.49 GB | 5.86 GB | **18.99 GB (95% of the 20 GB cap)** | |
| MemoryResident | 5.22 GB | 5.86 GB | 11.38 GB | |
| Concurrent queries | 0 | 2.23 | **28** (cap 56) | |
| HTTPConnection | | 9.7 | 38 | TCPConnection max 1 |
| DetachedParts | 1,144 | | 1,144 | unchanged all week |
| DelayedInserts gauge max | | | 0 | RejectedInserts 7d 0 |
| OSReadBytes / OSWriteBytes | | | | 81.49 TB / 2.75 TB |

Error counters (`ClickHouseErrorMetric_*`, cumulative since the 2026-08-26 start; a 7-day `increase()` over the 600 series was rejected by the Prometheus proxy with HTTP 422, so per-week deltas are UNKNOWN):

| Error | count |
|---|---|
| ALL | 155,820 |
| TIMEOUT_EXCEEDED (159) | 73,321 |
| TOO_MANY_BYTES (307) | 23,676 |
| TOO_MANY_ROWS (158) | 18,229 |
| CANNOT_PARSE_INPUT_ASSERTION_FAILED | 9,028 |
| READONLY (164) | 8,194 |
| SOCKET_TIMEOUT | 7,122 |
| SETTING_CONSTRAINT_VIOLATION (452) | 6,353 |
| NETWORK_ERROR | 5,423 |
| MEMORY_LIMIT_EXCEEDED (241) | 3,087 |
| UNKNOWN_IDENTIFIER | 456 |
| ILLEGAL_AGGREGATION | 279 |

---

## 7. Cost, last 30 days (2026-08-31 to 2026-09-30)

Source: Azure Cost Management `POST /subscriptions/{sub}/providers/Microsoft.CostManagement/query?api-version=2023-11-01` via `az rest`, type ActualCost, grouped by ResourceId + Meter + MeterCategory (the `az costmanagement` extension is not installed; MCP `azure_cost` gives USD by RG/service only, no per-resource split). **The subscription bills in INR.** USD conversion below uses **95.97 INR/USD**, derived from the same API's MonthToDate total 756,570.58 INR vs the MCP `azure_cost` MonthToDate 7,883.47 USD (fetched 13:03:57Z); treat USD as approximate.

| Resource | Meter | INR (30 d) | USD (30 d) |
|---|---|---|---|
| `aks-chpoole4-36914366-vmss` | E4ps v6 (Virtual Machines) | 16,870.99 | **175.8** |
| `aks-chpoole4-36914366-vmss` | Standard Data Transfer Out (Bandwidth, internet egress) | 5,046.17 | 52.6 |
| `aks-chpoole4-36914366-vmss` | Intra-Region Egress / Ingress (Virtual Network) | 1,076.58 / 6.73 | 11.2 / 0.1 |
| chpoole4 OS disk(s) | P10 LRS Disk (current `..os__1_386c51c2...` 2,086.71 + a superseded `..7081ab7d..` 209.82 + 10 short-lived instance OS disks ~1.5 each) | 2,311.5 | 24.1 |
| `clickhouse-data-restored` | **P20 LRS Disk** | 7,752.00 | **80.8** |
| `ch-pre-949-20260727` snapshot | LRS Snapshots | 615.74 | 6.4 |
| `ch-snap-fra` snapshot | LRS Snapshots | 109.57 | 1.1 |
| `trenchchcold` | **Hot Read Operations** | 2,097.25 | **21.9** |
| `trenchchcold` | Hot LRS Data Stored | 305.38 | 3.2 |
| `trenchchcold` | Hot LRS Write Operations | 6.25 | 0.07 |
| `trenchchcold` | Standard Data Transfer Out / In, list ops, other | 0.29 / 0 / 0.01 / 0 | ~0 |
| **Production ClickHouse total** | | **36,198.5** | **~377 / month** |
| (not prod) `staging-ch-seed` snapshot in trenchers-testing | LRS Snapshots | 253.34 | 2.6 |

Blob egress is not billed (same-region traffic into the VNet; DTO on the account was 0.29 INR). What the read storm costs is **read transactions**: `Hot Read Operations` ran 34-43 INR/day (~$0.40) before 09-08, 60-154 INR/day (~$0.6-1.6) during 09-08..09-21, and 33-57 INR/day since. The `Standard Data Transfer Out` line on the chpoole4 VMSS (5,046 INR) is internet egress from that node; ClickHouse's own pod transmit is only 113 GB/7 d, so most of that line is likely another workload or the node's daemonsets (UNKNOWN which; needs per-pod egress attribution).

Whole-subscription context from MCP `azure_cost` (USD, MTD): total 7,883.47; Virtual Machines 1,640.69; Storage 518.69; Bandwidth 502.07; Foundry Models 2,823.25; GitHub 1,660.56; RG franktrench-production 3,016.90; MC node RG 2,491.66.

---

## 8. Backups

Source: `az snapshot list`, `az backup vault list`, `az dataprotection backup-vault list`, `az resource list --resource-type Microsoft.DataProtection/backupVaults` and `Microsoft.RecoveryServices/vaults`, `az storage container exists -n ch-backups`, Prometheus (`clickhouse_backup_*`, `kube_statefulset_*`), manifest + git log.

| Check | Result |
|---|---|
| Recovery Services vaults | **none** in subscription |
| DataProtection (Backup) vaults | **none** |
| Azure Disk Backup instances | **none** (no vault to hold them) |
| Managed-disk snapshots | 2 relevant: `ch-pre-949-20260727` (Standard_LRS, source `clickhouse-data-restored`, created **2026-07-27T10:50Z**, 65 days old, pre-dates the P20 expand and ~5 weeks of data) and `ch-snap-fra` (Standard_LRS, created 2026-06-15T22:35Z, a copy of the eastus `ch-snap-src`; this is what the live disk was created from). Plus `staging-ch-seed` (2026-09-05, of `staging-ch-disk`, staging only) |
| `ch-backups` blob container | **does not exist** (`az storage container exists` → false; account has only `ch-cold`) |
| clickhouse-backup sidecar | In manifest since PR #2527 (merged 2026-09-20, `feat/phase0b-clickhouse-backups`: altinity/clickhouse-backup 2.8.0, watch 1h / full 24h, keep 180 remote, azblob `ch-backups/backup`, `UPLOAD_MAX_BYTES_PER_SECOND` 20 MiB/s, ServiceMonitor `clickhouse-backup` with basic-auth secret `ch-backup-api-auth`). **Not running**: live pod has one container; StatefulSet current/update revision `clickhouse-675675b474` with generation 12 = observedGeneration 12 (nothing pending); no `clickhouse_backup_*` metrics; the pod has not restarted since 2026-08-26, i.e. the sidecar-bearing manifest was never applied |
| Blob-side protection of `ch-cold` (the only copy of >30-day data) | none: soft delete off, versioning off, LRS, no lifecycle policy |
| PV reclaim | Retain (deleting the PVC/StatefulSet will not delete the disk) |
| Disk network access | publicNetworkAccess Disabled, DenyAll (good) |

Net: **there is no backup of production ClickHouse today.** RPO = 65 days for hot data (the Jul-27 snapshot), and zero protection for cold data in Blob (a single `DELETE` or account-key misuse is unrecoverable). Whether `CH_BACKUP_API_USER/PASSWORD` keys exist in `trenchers-secrets` is UNKNOWN (needs secret read access).

---

## 9. Keeper / ZooKeeper / replication

| Check | Result |
|---|---|
| Keeper/ZooKeeper pods in ns `trenchers` | none (MCP `infra_cluster` workload list: clickhouse-0, clickhouse-lab-0, redis-0, st-* only). The `coroot` namespace runs its own `coroot-clickhouse-keeper` + `coroot-clickhouse-shard-0` for Coroot's telemetry; it is unrelated to `pulse` and must not be confused with it |
| Manifest | no `<zookeeper>`/`<keeper_server>` config in `clickhouse-config`; single replica StatefulSet |
| Metrics (35 d uptime) | `ZooKeeperSession` 0, `ZooKeeperRequest` 0, `ZooKeeperInit` 0, `ZooKeeperTransactions` 0/s, `ReplicatedFetch/Send/Checks` 0, `ReplicatedPartFetches` 0, `ReplicasMaxQueueSize` 0, `ReadonlyReplica` 0, `InterserverConnection` 0 |
| Conclusion | **single node, no Keeper, no Replicated\* tables in use** (confirmation via `system.replicas`/`system.zookeeper` is SQL and belongs to the other agent). Note the 8,194 `READONLY` errors are therefore not replica-readonly; they need a SQL-side look (e.g. a read-only user/profile or `readonly` setting) |

---

## UNKNOWN / not obtainable with this access

| Item | Why | Access needed |
|---|---|---|
| Per-week deltas of `ClickHouseErrorMetric_*` | Prometheus proxy returns HTTP 422 for `increase()` over the 600-series family | direct Prometheus API or per-metric queries |
| 30-day PVC growth from kubelet | series present only from 2026-09-16 (Prom lowest ts 2026-09-05) | Grafana/Loki history or ClickHouse `system.parts` (other agent) |
| Blob `ch-cold` size split by table/partition and the 09-08..18 read-storm source | needs `system.part_log` / `query_log` | SQL (other agent) |
| Whether `trenchers-secrets` holds `CH_BACKUP_API_*` keys | secret read | kubectl/secrets access |
| Which pod produced the 5,046 INR internet egress on the chpoole4 node | no per-pod internet-egress metric | flow logs / NSG flow / Cilium/Hubble |
| E4ps_v6 NIC bandwidth | not in `az vm list-skus` output | documented 12,500 Mbps (Microsoft sizes page) |
| Root cause of AKS/nodepool `Failed` provisioning state | activity log (14 d) has no failed operations | `az aks show` operation history / support ticket; reconcile via a no-op `az aks update` when ready (not done: read-only) |
| Live ConfigMap/users.d contents (vs manifest) | no kubectl | kubectl get cm, or SQL `system.server_settings` (other agent) |

## Commands / tools used (for reproducibility)

```
az account show
az aks list -o table ; az aks show -g franktrench-production -n franktrench-production
az aks nodepool list -g franktrench-production --cluster-name franktrench-production
az vm list-skus -l germanywestcentral --size Standard_E4ps_v6 --resource-type virtualMachines
az vmss list-instances / show -g MC_franktrench-production_franktrench-production_germanywestcentral -n aks-chpoole4-36914366-vmss
az disk list -g MC_... ; az disk show -g MC_... -n clickhouse-data-restored
az storage account show -n trenchchcold ; az storage account blob-service-properties show --account-name trenchchcold
az storage account management-policy show --account-name trenchchcold -g franktrench-production
az storage container list --account-name trenchchcold --auth-mode login ; az storage container exists -n ch-backups
az monitor metrics list --resource <trenchchcold id>[/blobServices/default] --metric UsedCapacity|BlobCapacity|BlobCount|ContainerCount|Transactions|Egress|Ingress|Availability|SuccessE2ELatency|SuccessServerLatency [--filter "ApiName eq '*'" | "ResponseType eq '*'" | "Tier eq '*'" | "BlobType eq '*'"]
az snapshot list ; az backup vault list ; az dataprotection backup-vault list ; az resource list --resource-type Microsoft.DataProtection/backupVaults | Microsoft.RecoveryServices/vaults
az monitor activity-log list --resource-id <aks id> --status Failed --start-time <14d ago>
az rest --method post --url https://management.azure.com/subscriptions/<sub>/providers/Microsoft.CostManagement/query?api-version=2023-11-01 (ActualCost, Custom 2026-08-31..2026-09-30, grouping ResourceId+Meter+MeterCategory; MonthToDate total; Daily by Meter filtered to trenchchcold)
MCP trenchers-ops-ro: infra_cluster, infra_storage, k8s_pod_detail, azure_cost, prom_query, prom_query_range
PromQL families: container_cpu_usage_seconds_total, container_memory_working_set_bytes|rss|cache, container_cpu_cfs_*, container_network_receive|transmit_bytes_total, kubelet_volume_stats_*, node_disk_* (instance 10.224.1.38:9100, device sdb), node_cpu_seconds_total{mode=iowait}, node_pressure_io_waiting_seconds_total, node_network_*{device=eth0}, node_uname_info, kube_node_*, kube_pod_*, kube_statefulset_*, kube_persistentvolume_info, ClickHouseMetrics_*, ClickHouseAsyncMetrics_*, ClickHouseProfileEvents_*, ClickHouseErrorMetric_*, prometheus_tsdb_*
Manifest: k8s/frankfurt/data/clickhouse.yaml (ConfigMap memory/prometheus/logs/storage/users-limits, StatefulSet incl. backup sidecar, volumeClaimTemplates 512Gi managed-premium, PDB, Service, ServiceMonitors), clickhouse-static-pv.yaml
```
