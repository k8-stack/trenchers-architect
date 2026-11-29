# 01 — Verified service inventory (Phase 0)

Status: DRAFT · 2026-10-29 · stream 01 · Sources: `st-wt-audit-main @ d0dc05d9a`, `fe-wt-audit-main @ 96fd1238a`, live read-only `kubectl --context franktrench-production-admin` taken 2026-10-29 ~17:55–18:10Z (INCIDENT WINDOW: the cluster state is real, but every CPU/memory reading below is an incident-window reading, not a baseline), ops MCP `infra_storage` / `prom_query` at 18:05Z. Raw outputs: `evidence/01-inventory/`.

## Summary

- [Verified] One AKS cluster (`franktrench-production`, Germany West Central, k8s v1.34.8) holds prod (`trenchers`), the whole staging stack (`staging`), observability (`monitoring`, `holmes`), support (`chatwoot`). 12 nodes, 9 pools. Prod and staging share the control plane, VNet, LB subnet and the Prometheus. A separate `trenchers-staging` kube context exists in ops tooling (East US) and is unreachable from here (`infra_storage` error: DNS NXDOMAIN); it is not inventoried. [Unknown]
- [Verified] Deployed images: core services (`st-indexerd`, `st-api`, `st-ws-server`, `st-botd`, `st-ai`, `st-rt-canary`) at `5a5c9f8a6`; `st-mcpd`, `st-labd`, `st-wallet-tracker{,-api,-walker}`, `alt-fleetd`, `st-support` at `b02340a44`. `b02340a44` is **103 commits behind main** (`git rev-list --count b02340a44..d0dc05d9a`), and it is an ancestor of `5a5c9f8a6` (0 commits between). `5a5c9f8a6` is 5 commits behind main, all st-botd (startup-probe window + healthz-before-rehydrate, #4106/#4107).
- [Verified] Every singleton on the money/data path is a single replica with no standby: `st-indexerd` (1), `st-botd` (1, Recreate), `clickhouse` (1 pod, 1 TiB disk, no backup CronJob in the cluster), `redis` (1 pod, `appendonly no`, `save 900 1`, `noeviction`, 3.98 GB maxmemory, no replica), Supabase Postgres (single project; pooler :6543).
- [Verified] Prod data stores and the Redis hot path sit on tainted single-node pools: `chpoole4` (CH), `dataarm8` (indexerd + redis), `botdf8` (botd). Loss of any node = loss of that capability until reschedule; PDB for clickhouse is `minAvailable 1` with 1 replica, so `disruptionsAllowed = 0` (blocks voluntary drain).
- [Verified] The stateless tier is 2 nodes (`apparm` ×2, D4pls_v6, 7.3 GiB allocatable each, 30 pods/node cap). Memory *limits* on these nodes are 254–299% of allocatable (`describe nodes`). HPA max replicas (st-api 3, ws 3, mcpd 4) cannot all fit if burst.
- [Verified] Four ingress points are public `LoadBalancer` Services restricted to Cloudflare CIDRs (`st-api`, `st-indexerd`, `st-mcpd`, `st-ws-server`). Four other LBs have **no** source ranges: Grafana, GlitchTip, Chatwoot web, `st-support-public` (PA-01-05). There are no Ingress objects and **no NetworkPolicies in any namespace** (PA-01-04).
- [Verified] One shared Secret `trenchers-secrets` (89 keys) is `envFrom`-ed by 7 prod Deployments including `st-ws-server`, `st-ai` and `alt-fleetd`; it holds treasury/keystore/Privy secrets (key names only reviewed) (PA-01-03).
- [Verified] Several health findings in the observability tier: Tempo `CrashLoopBackOff` (OOMKilled, 4129 restarts over 43 d), glitchtip-pg PVC 92% full, and Phoenix (`PHOENIX_OTLP_ENDPOINT` points to `phoenix…monitoring.svc`) has no pod in `monitoring`.
- [Verified] Manifest drift: `k8s/frankfurt/data/clickhouse.yaml` at main targets an E8ps_v6 node (48 Gi request, `max_server_memory_usage 40e9`); live is E4ps_v6, 24 Gi, `20e9`. Applying main's file as written would leave CH unschedulable (PA-01-02). `wbf-import` Jobs run an image from a commit that is not on main (PA-01-07).

## Scope and method

Namespaces covered: `trenchers`, `staging`, `monitoring`, `chatwoot`, `holmes`; `default`, `aks-command`, `ci-deployers`, `kube-system` have no application workloads (empty pod lists for the first three). Exports (secret values never fetched into files; `env-redacted.tsv` carries literal values and secret *references* only):

| File | Content |
|---|---|
| `evidence/01-inventory/<ns>/{deploy,sts,ds,cronjob,hpa,pdb,svc,ingress,networkpolicy,pvc,job}.json` | full object JSON, managedFields stripped |
| `<ns>/pods.txt`, `top-pods-<ns>.txt`, `top-nodes.txt`, `describe-nodes-summary.txt`, `nodes.txt`, `nodes-alloc.tsv`, `nodes.json` | live placement, usage, requests/limits per node |
| `<ns>/env-redacted.tsv` | first container's env per workload |
| `trenchers/secret-trenchers-secrets-keynames.txt` | **names** of the 89 keys in `trenchers-secrets` |
| `priorityclasses.txt`, `storage.txt` | priority classes, storage classes and PVs |

Hosts of DB/Redis/CH URLs were read from the Secret in memory only and are reported as host class (pooler vs direct), never as strings with credentials; the Supabase project ref is shown truncated (`izmd…`). An in-pod `redis-cli` `exec` was denied by the session permission layer and was not retried; Redis figures below come from the StatefulSet args and Prometheus.

## 1. Cluster and node pools

[Verified] `kubectl get nodes` + `nodes-alloc.tsv` + `describe nodes` (2026-10-29 ~17:55Z). Requests/limits percentages are of allocatable.

| Pool | Nodes | SKU (arch) | Alloc CPU / mem | Taint | CPU req / lim | Mem req / lim | Live CPU / mem (top) | Tenants |
|---|---|---|---|---|---|---|---|---|
| `apparm` | 2 (`…006` 58 d, `…009` 47 h) | D4pls_v6 (arm64) | 3.86 / 7.0 GiB | none | 68% / 353%; 60% / 299% | 65% / 299%; 54% / 254% | 23%/62%; 14%/49% | st-api ×2, st-ws ×2, st-mcpd ×2, st-wt-api ×2, st-wt, walker, st-ai, st-labd, alt-fleetd, rt-canary, venue-idl-watch, CronJobs |
| `dataarm8` | 1 | D8ps_v6 (arm64) | 7.82 / 30.5 GiB | `workload=data` | 46% / 123% | 54% / 112% | 63% / 64% | st-indexerd, redis-0 |
| `botdf8` | 1 (2 d 22 h) | F8als_v6 (**x86**) | 7.82 / 14.9 GiB | `workload=botd` | 81% / 116% | 30% / 106% | 64% / 40% | st-botd |
| `chpoole4` | 1 | E4ps_v6 (arm64) | 3.86 / 30.5 GiB | `workload=clickhouse` | 62% / 132% | 80% / 104% | 51% / 72% | clickhouse-0 |
| `labdchpool` | 1 | E2ps_v6 (arm64) | 1.9 / 14.9 GiB | `workload=clickhouse-lab` | 74% / 164% | 90% / 140% | 12% / 84% | clickhouse-lab-0 |
| `obsd4` | 1 | D4ps_v6 (arm64), max-pods 60 | 3.86 / 14.3 GiB | none | 49% / 389% | 45% / 167% | 12% / 53% | monitoring, chatwoot, holmes, GlitchTip |
| `stagingarm` | 1 | D4ps_v6 (arm64) | 3.86 / 14.9 GiB | `staging=true` | 51% / 262% | 45% / 171% | 21% / 55% | staging app tier + staging PG + staging redis |
| `stgdata` | 1 | E4ps_v6 (arm64) | 3.86 / 30.5 GiB | `workload=staging-data` | 89% / 171% | 83% / 133% | 86% / 76% | staging CH, staging indexerd, redis-seed-replica |
| `wbfimp` | 3 (7 h old) | D4pls_v6 (arm64) | 3.86 / 7.0 GiB each | `workload=wbf-import` | 36% / 54% each | 28% / 140% each | 24–29% / 33–34% | `wbf-import-*` Jobs only |

Sources: `evidence/01-inventory/describe-nodes-summary.txt`, `top-nodes.txt`, `nodes-alloc.tsv`. Zone label is `0` on every node (single logical zone label as reported by the provider; real zone spread [Unknown]: `topology.kubernetes.io/zone` is `0`, not a zone id).

**What `wbfimp` runs** [Verified]: 12 `Job`s named `wbf-import-<epochA>-<epochB>` in namespace `trenchers`, labels `app=wbf-import`, `purpose=wallet-backfill-2026`, image `st-wallet-tracker:b4109070e…`, command `st-wallet-tracker backfill-import --input /data --wallets /data/wallets.csv --epochs A-B`, init container `fetch` (blob download, secret `wbf-blob-sas`), `emptyDir` volumes, `parallelism 1`, `backoffLimit 0`, requests 1 CPU / 1.5 Gi, limits 1 CPU / 2 Gi. 3 running, 9 completed at 17:55Z. Env: `WT_CLICKHOUSE_WALKER_PASSWORD`, `WT_CLICKHOUSE_PASSWORD`, `WT_DATABASE_URL`, `HELIUS_API_KEY` (all `secretKeyRef`). Log tail (17:52Z): `walker lane is paused by the governor; waiting`, `backfill epoch 40 claimed`. So the backfill writes to **prod** ClickHouse (`WT_CLICKHOUSE_URL` is the prod `clickhouse` Service in the sibling deployments) and the prod wallet-tracker Postgres role while the incident is active. There is no manifest for these Jobs in `k8s/frankfurt` (`git grep wbf-import` finds nothing in the pinned tree) and the image commit `b4109070e` is **not** an ancestor of main `d0dc05d9a` (PA-01-07). Cost context: three D4pls_v6 nodes ≈ 3 × $108–126/mo (per `apparm.md` price for the same SKU) [Inferred].

**Pool docs vs reality** — see §9 for the drift list.

## 2. Workload inventory — `trenchers` (prod)

Columns: replicas = live (manifest / HPA); QoS/limits; PC = priorityClassName; probes R=readiness L=liveness S=startup. Source: `trenchers/deploy.json`, `sts.json`, `hpa.json`, `pdb.json`, `cronjob.json`, `svc.json`; manifests `k8s/frankfurt/apps/*.yaml`, `data/*.yaml @ d0dc05d9a`.

### 2.1 Deployments

| Workload | Image SHA vs main | Replicas live (manifest; HPA) | Req → limit (CPU / mem) | Pool, toleration, PC | PDB | Probes | Ports / exposure |
|---|---|---|---|---|---|---|---|
| `st-indexerd` | `5a5c9f8a6`; 5 behind main (botd only: no indexerd change) | 1 (1) RollingUpdate maxSurge 1/maxUnavail 0 (transitioned from Recreate by CI guard) | 3 → 7 / 13.5 Gi → 20 Gi | `dataarm8`, `workload=data`, `prod-critical` | none | R `/readyz` L S | 8082 http, 8092 metrics, 50052 tee gRPC; **public LB** (CF-only) :80; `st-indexerd-tee` ClusterIP |
| `st-api` | `5a5c9f8a6` | 2 (1; HPA 2–3, CPU 65%, now 32%) | 0.5 → 1 / 1 Gi → 1.75 Gi | `apparm`, `prod-default`, soft anti-affinity | maxUnavailable 1 | R `/health/live` L S | 8080, 9090; **public LB** (CF-only) |
| `st-ws-server` | `5a5c9f8a6` | 2 (unset; HPA 2–3, now 58%) | 0.3 → 1 / 512 Mi → 1.25 Gi | `apparm`, `prod-default`, topologySpread hostname maxSkew 1 **DoNotSchedule** | maxUnavailable 1 | R `/ready` L | 8081; **public LB** (CF-only) |
| `st-botd` | `5a5c9f8a6` (probe fixes #4106/#4107 on main, **not deployed**) | 1 (Recreate) | 6 → 8 / 4 Gi → 8 Gi | `botdf8`, `workload=botd`, `prod-default` | none | R `/healthz` L S | 8083 ClusterIP |
| `st-ai` (Python) | `5a5c9f8a6` | 1 | 0.1 → 1 / 512 Mi → 1 Gi | `apparm`, `prod-default` | none | R `/health` L | 8000 ClusterIP |
| `st-mcpd` | `b02340a44` | 2 (unset; HPA 2–4) | 0.1 → 1 / 128 → 512 Mi | `apparm`, `prod-default` | maxUnavailable 1 | R `/livez` L S; tgp 170 s | 8080, 9090; **public LB** (CF-only), `mcp.trenchers.ai` |
| `st-labd` | `b02340a44` | 1 (Recreate) | 0.25 → 1 / 512 Mi → 1 Gi | `apparm`, `prod-default` | none | R `/healthz` L S | 8084 ClusterIP |
| `st-wallet-tracker` (writer) | `b02340a44` | 1 (Recreate) | 0.5 → 2 / 1 → 3 Gi | `apparm`, `prod-default` | none | R `/healthz` L S | 8085 metrics, 8086 |
| `st-wallet-tracker-api` | `b02340a44` | 2 | 0.25 → 1 / 512 Mi → 2 Gi | `apparm`, soft anti-affinity | maxUnavailable 1 | R L S | 8086 ClusterIP |
| `st-wallet-tracker-walker` | `b02340a44` | 1 (Recreate) | 0.25 → 1 / 512 → 1.5 Gi | `apparm`, `prod-default` | none | R L S | 8085 |
| `alt-fleetd` | `b02340a44` (st-api image) | 1 (Recreate) | 50m → 250m / 64 → 256 Mi | `apparm`, **no PC** | none | none | metrics 9090 |
| `st-rt-canary` | `5a5c9f8a6` (st-ws-server image) | 1 (Recreate) | 20m → 250m / 48 → 192 Mi | `apparm`, `prod-default` | none | R `/ready` L | 9102 metrics |
| `venue-idl-watch` | `python:3.13-alpine` + ConfigMap script | 1 (Recreate) | 5m → 200m / 48 → 256 Mi | `apparm`, `prod-default` | none | R `/healthz` L | 9108 metrics |

[Verified] against `kubectl get deploy -o json`. HPA current replicas 2/2/2, `disruptionsAllowed` 1 for each PDB. `st-rt-canary` is a second binary in the ws-server image. Manifest `replicas: 1` for `st-api` with live 2 is expected: CI step "Release HPA-owned replica counts from last-applied" (`deploy-frankfurt.yml:777`).

### 2.2 StatefulSets and data

| Workload | Image | Replicas | Req → limit | Pool | Storage | Notes |
|---|---|---|---|---|---|---|
| `clickhouse` | `clickhouse-server:24.8.14.39` | 1 | 2 → 4 CPU / 24 → 24 Gi | `chpoole4` `workload=clickhouse`, **no PC** | PVC 1 Ti `managed-premium`, PV `clickhouse-data-restored-pv` **Retain**; 593.0 GB used (55%) at 18:05Z | PDB `minAvailable 1` => 0 disruptions allowed. Live `max_server_memory_usage 20e9` (live ConfigMap). Env includes `AZURE_BLOB_ACCOUNT/KEY` (cold storage policy). No backup CronJob exists in `trenchers` (CronJobs: workload-rollup, ai-lab-cycle, ai-prewarm, treasury-sweep) |
| `clickhouse-lab` | `25.3.8.10042.altinitystable` | 1 | 1 → 2 CPU / 13 → 13 Gi | `labdchpool`, no PC | 256 Gi `managed-csi-premium` Retain; 162.6 GB (60%) | tuner lab; single writer `st-labd` |
| `redis` | `redis:7-alpine` + `redis_exporter:v1.86.0` | 1 (OnDelete) | 0.25 → 1.5 CPU / 2.75 → 6.5 Gi | `dataarm8`, no PC | 8 Gi `managed-premium`, **Delete** reclaim; 3.88 GB used (46%) | args: `--appendonly no --save "900 1" --maxmemory 3800mb --maxmemory-policy noeviction`; `redis_memory_max_bytes` = 3 984 588 800 at 18:05Z. 1 restart in 60 d. Used by st-api/ws/botd/indexerd/mcpd/labd/canary/tracker via `REDIS_URL` host `redis:6379` |

Redis: [Verified] memory 3.5 GiB (pod RSS from `top`) vs maxmemory 3.98 GB vs limit 6.5 Gi; 8 Gi disk holds the RDB. Single instance, no replica, no AOF: a restart loses up to 15 min of keys whose last change count is below the `900 1` rule [Verified from args; effect Inferred]. Follow-ups on exhaustion are in doc 06.

### 2.3 CronJobs and Jobs

| Name | Schedule | Suspended | Image | Note |
|---|---|---|---|---|
| `clickhouse-workload-rollup` | `20 * * * *` | no | CH 24.8.14.39 | hourly; reads ConfigMap SQL; pool `apparm` |
| `treasury-sweep` | `10 */3 * * *` | no | st-api `5a5c9f8a6` | treasury sweep every 3 h; pinned by CI `kubectl set image` |
| `st-ai-lab-cycle` | `0 3 * * *` | **yes** | st-ai | prod tuner cycle off |
| `st-ai-summary-prewarm` | `*/15 * * * *` | **yes** | st-ai | off |
| `st-wallet-tracker-probe` (Job) | – | n/a | tracker | kept suspended/created by CI |
| `st-replay-parity-*` (Jobs) | – | – | – | two completed replay-parity Jobs, ConfigMaps `st-replay-parity-{input,compare}` |

## 3. Namespace `staging` (same cluster, isolated pools)

[Verified] Pods run on `stagingarm` (taint `staging=true`) and `stgdata`; priority class `staging-lowest` (-10, `preemptionPolicy: Never`) on all except the three StatefulSet/arena exceptions. Images are `cd6002c41` (2026-10-28, 48 commits behind main) except `st-labd` `60fc27790`.

| Workload | Replicas | Req → limit | Notes |
|---|---|---|---|
| st-api / st-ws-server / st-botd / st-mcpd / st-labd / st-ai / st-wallet-tracker (+walker) / st-rt-canary | 1 (ws 2) | e.g. st-api 100m → 1 / 256 Mi → 1 Gi | one replica each; public LB per service (api, ws, mcpd, indexerd, arena-gateway-public) |
| st-indexerd | 1 on `stgdata` | 1.5 → 3 CPU / 8 → 10 Gi | `st-indexerd-tee` is a **LoadBalancer on an internal IP** (`10.224.0.207`:50052): this is the endpoint prod can tee to (`ST_TEE_ENABLE=true`, `ST_TEE_BIND_ADDR=0.0.0.0:50052` in **prod** env; the prod Service `st-indexerd-tee` is ClusterIP) |
| clickhouse (staging) | 1 | 1.5 → 2 CPU / 15 → 18 Gi | 256 Gi, Retain |
| postgres (staging, timescaledb 2.28.2-pg17) | 1 | 50m → 1 / 2 → 4 Gi | 8 Gi Retain; **separate from the prod Supabase** [Verified: StatefulSet in `staging`] |
| redis (+ `redis-seed-replica`) | 1 + 1 | 50m → 0.5 / 2 → 5 Gi | `redis-seed-ingress` internal LB `10.224.0.208`:6379 |
| arena-gateway | 1 (2 containers) | 100m → 500m / 64 → 128 Mi | `trenchers-arena-backend` image by digest + nginx TLS sidecar; public LB `:443`; no `.github` or `k8s/frankfurt` manifest located in this audit [Unknown] |
| `alt-fleetd`, `pulse-relay` | 0 | – | scaled to zero |
| CronJobs | `st-ai-lab-cycle` (03:00, 2 `Error` pods at 17:55Z), `st-ai-summary-prewarm` (hourly :07), `treasury-sweep` (suspended) | – | – |

[Verified] Staging `st-ai` restarted once in 27 h. Staging memory limits on `stagingarm` are 171% overcommitted and `stgdata` is at 89% CPU requests / 86% live CPU. A 25% sampled tee from prod to staging exists as an environment contract (`staging-indexerd-tee-sample-25` memory note, st#3429) [Inferred from env `ST_TEE_ENABLE` in prod and the Service shapes; sampling rate not read].

## 4. Observability, support and tools

| Namespace | Workload | Replicas | Req → limit | Storage | Exposure | Findings |
|---|---|---|---|---|---|---|
| monitoring | Prometheus (kube-prometheus-stack chart 86.2.3 pinned in CI) | 1 | 100m → 1.5 / 640 Mi → 2 Gi | 48 Gi `managed-premium`, 27.1 GB (54%) | ClusterIP | single replica, single node; PV reclaim policy Delete |
| monitoring | Alertmanager | 1 | 5m → 100m | – | – | |
| monitoring | Grafana (+2 sidecars without limits) | 1 | 25m → 300m / 256 → 512 Mi | – | **LB `9.141.1.24`, no source ranges** (behind CF DNS per `cloudflare-dns.md`) | PA-01-05 |
| monitoring | Loki | 1 | 50m → 0.5 / 384 Mi → 1 Gi | 16 Gi, 19% | – | 4 restarts in 68 d |
| monitoring | **Tempo** | 1 (0 ready) | 50m → 750m / 1 → 2 Gi | 10 Gi `default` | – | **CrashLoopBackOff, OOMKilled, 4129 restarts / 43 d**; last OOM kill 2026-10-29 18:02Z (PA-01-06) |
| monitoring | otel-collector | 2 | 100m → 0.5 / 192 → 512 Mi | – | ClusterIP :4318 | app `OTEL_EXPORTER_OTLP_ENDPOINT` → this Service (host redacted to class); exports to dead Tempo |
| monitoring | Phoenix | **no pod** | – | – | – | `PHOENIX_OTLP_ENDPOINT` in `trenchers-secrets` points to a `phoenix…monitoring.svc` host; no such Deployment/Service in `monitoring` at 17:55Z (PA-01-06) |
| monitoring | GlitchTip web, valkey, `glitchtip-pg` | 1 each | pg 25m → 0.3 / 192 → 512 Mi | **pg 30 Gi, 92% used (29.0 GB)** | web **LB `20.113.8.92`, no source ranges** | PVC `managed-csi` Delete reclaim; `glitchtip-web` 4 restarts / 67 d (PA-01-08) |
| monitoring | kube-state-metrics (6 restarts / 68 d), operator, node-exporter DS ×12, promtail DS ×12 (1 with 7 restarts / 30 d), `alert-linear-bridge`, `azure-alert-bridge`, `glitchtip-bridge`, `slack-thread-bridge` (6 restarts) | 1 | tiny | – | – | single replica bridges: if the bridge pod is down the alert-to-Linear/Azure-call path is down [Inferred] |
| chatwoot | chatwoot web/worker/redis, `chatwoot-postgres` (10 Gi), `support-postgres` (10 Gi), `st-support` (`b02340a44`, deployed by the prod CI), `chatwoot-bot`, `chatwoot-discord-bridge`; CronJobs `chatwoot-backup` 22:00, `support-backup` 22:30 | 1 each | web 200m → 1.5 / 768 Mi → 1.5 Gi | 10 Gi ×2 `managed-csi` Delete | `chatwoot-web` **LB `20.79.125.62`** and `st-support-public` **LB `9.141.151.255`**, no source ranges | these are the only prod-tier stores with a nightly backup CronJob; target and restore test not examined [Unknown] |
| holmes | `holmes-api` 0.34.0 | 1 | 25m → 0.5 / 192 Mi → 1 Gi | – | ClusterIP | AI incident-RCA backend for ops MCP |

[Verified] everything in `monitoring`, `chatwoot`, `holmes` runs on the single node `obsd4`. A reboot of that node takes alerting, logs, traces, support and error tracking down together (also stated in `obsd4.md`, accepted).

[Verified] The ops control plane itself (trenchers-ops MCP, daily checks, alert webhook) runs on a separate Azure VM outside this cluster (memory index: ops box `74.162.155.245`; not re-verified here) [Inferred].

## 5. Dependencies declared in workload env

Source: `evidence/01-inventory/trenchers/env-redacted.tsv`, `secret-trenchers-secrets-keynames.txt`, host-class lookup of the Secret (not values). Config for most Rust services comes from `envFrom: trenchers-secrets` plus `config/default.toml` (`database.max_connections = 20`, `redis.max_connections = 10` defaults, `config/default.toml:110,114 @ d0dc05d9a`), so a literal env list under-reports dependencies.

| Dependency | Consumers [Verified from env/Secret key] | Endpoint class |
|---|---|---|
| Redis `redis:6379` (in-cluster, Service `redis`) | st-api, st-ws-server, st-botd, st-indexerd, st-mcpd, st-labd, st-ai, st-rt-canary, st-wallet-tracker + api | single instance |
| ClickHouse `clickhouse:8123` (prod) | indexerd (writer), st-api via `CLICKHOUSE_URL`, wallet-tracker (`WT_CLICKHOUSE_URL`), st-ai (`ST_AI_CH_RO_PASSWORD`), wbf-import Jobs | single instance; separate SQL users per tenant (`WT_CH_*_PASSWORD`, 5 tenant passwords) |
| ClickHouse lab `clickhouse-lab:8123` | st-labd only (`LAB_CLICKHOUSE_URL`, `LAB_CLICKHOUSE_{USER,JOBS_USER}`) | single |
| Postgres (Supabase project `izmd…`) via `DATABASE_URL` | st-api, st-botd, st-indexerd, st-ws-server, st-ai (`ST_AI_DATABASE_URL`), alt-fleetd, CronJobs | **dedicated pooler `db.<ref>.supabase.co:6543`** (transaction mode, per `hpa.yaml:36` comment) |
| Postgres direct via `MIGRATION_DATABASE_URL` | CI migration job; present in the shared Secret | `:5432` direct |
| Postgres direct via `WT_DATABASE_URL`/`WT_SHARED_DATABASE_URL` (Secret `st-wallet-tracker-secrets`) | wallet-tracker writer/api/walker, wbf-import | `WT_DATABASE_URL` host class checked: `db.<ref>.supabase.co:5432` **direct, not pooler**; walker `WT_PG_POOL_MAX=2` |
| Helius RPC / LaserStream / Sender | RPC: `HELIUS_RPC_URL`, `RPC_URL` (`main…helius-rpc.com`), Sender `fra-…helius-rpc.com`; indexerd: LaserStream with fallback `laserstream-mainnet-ams.helius-rpc.com` (`LASERSTREAM_FALLBACK_NAME=helius-ams`), `HELIUS_RPC_MAX_RPS` key; st-api and indexerd `WALLET_SOURCE=laserstream`; wallet-tracker `HELIUS_API_KEY` (walker daily credits 1 000 000) | external |
| Solana public RPC | indexerd `CH_CONFIRMED_GATE_RPC_URL=https://api.mainnet-beta.solana.com` | external, unauthenticated |
| Privy | `PRIVY_APP_ID`, `PRIVY_APP_SECRET`, `PRIVY_AUTHORIZATION_KEY`, `PRIVY_VERIFICATION_KEY` (in shared Secret; used by st-api/botd per code, not traced here) | external |
| Jupiter | `JUPITER_API_KEY`, `DFLOW_API_KEY`, `ASTRALANE_API_KEY` (sender/aggregators) | external |
| LLM providers | `ANTHROPIC_API_KEY`, `AZURE_OPENAI_*`, `AZURE_FOUNDRY_*`, `FIREWORKS_API_KEY`, `FIRECRAWL_API_KEY` | external, st-ai |
| In-cluster st-api | st-ai (`ST_API_INTERNAL_URL=http://st-api`), st-mcpd (`ST_API_INTERNAL_URL`, `MCP_GATEWAY_TOKEN`) | ClusterIP |
| st-ai from st-api | `ST_AI_SERVICE_URL=http://st-ai:8000` | ClusterIP |
| wallet-tracker from st-api | `ST_WALLET_TRACKER_URL=http://st-wallet-tracker-api…:8086`, flags `WT_TRACKER_READS/CARD/STRICT` | ClusterIP |
| rt-canary | `ws://st-ws-server…/ws`, `http://st-indexerd…` | ClusterIP |
| Prometheus | indexerd `ST_CH_BURN_LEDGER_PROM_URL` (reads Prometheus in `monitoring`) | cross-namespace |
| Azure Blob | CH cold storage (`AZURE_BLOB_*`), `ST_IMAGE_STORE_PUT_BASE=https://trenchersimg.blob.core.windows.net/token-images` + `ST_IMAGE_STORE_SAS` (indexerd), `wbf-blob-sas` | external |
| Telemetry | Sentry/GlitchTip DSN, OTLP → otel-collector → Tempo (dead), Phoenix OTLP (no pod), PostHog, Mixpanel | |
| Ops webhooks | `OPS_REQUEST_WEBHOOK_URL/TOKEN`, `OPS_SERVICE_TOKEN`, `SUPPORT_NOTIFY_TOKEN` | to ops box |

**Connection-pool and concurrency knobs** [Verified env unless noted]:

| Knob | Value | Where | Consequence |
|---|---|---|---|
| `ST__DATABASE__MAX_CONNECTIONS` / `MIN` | 18 / 6 | st-api only | 2–3 replicas → 36–54 client connections to the pooler. `hpa.yaml:36-40` states the pooler max-clients is 200 on Micro and that the 2026-08-23 incident was Postgres compute, not client count |
| default `database.max_connections` | 20 | every other service using `DATABASE_URL` (config/default.toml:110) [Inferred that no env override exists: only st-api has one in the env list] | st-botd, st-indexerd, st-ws-server, alt-fleetd, CronJobs add up to a further ≥ 20 each if they open pools; the pooled total is not bounded by any one manifest |
| `WT_PG_POOL_MAX` | 2 | walker | direct :5432 |
| `WT_CH_API_PERMITS` | 12 | wallet-tracker api | CH read concurrency |
| `WT_WALK_CONCURRENCY` / `WT_WALK_LANES` | 4 / 4 | walker | |
| `CH_QUERY_LANES` / `CH_QUERY_MEM_BYTES` | 1 / 4 GB | indexerd | one CH query lane per process; CH live `max_memory_usage` 4 GB, `max_memory_usage_for_user` 12 GB (`clickhouse.yaml:440,450`) |
| `TRADE_BACKFILL_MAX_INFLIGHT` | 1 | indexerd | |
| `MCP_MAX_INFLIGHT` | 8 | st-api | |
| `TRADE_RATE_LIMIT_MAX` | 60 | st-api | |
| `GLIBC_TUNABLES` arena_max | 2 (api, ws), 8 (indexerd) | | prior memory-ratchet fixes (see `architect/` st-api memory notes) |
| `BOTS_IN_API` | `false` | st-api | bots run only in st-botd |

## 6. Edge, ingress and CI deploy path

**Edge** [Verified]: no Ingress objects in any namespace; no ingress controller. Exposure is `Service type=LoadBalancer`. Prod: `st-api` `4.182.3.94`, `st-indexerd` `4.182.101.29`, `st-mcpd` `9.141.149.91`, `st-ws-server` `20.113.126.88`; each has `loadBalancerSourceRanges` = Cloudflare's published IPv4 ranges (15 CIDRs), `externalTrafficPolicy: Cluster`, `tcp-idle-timeout 30` min, health probe path per service. Staging: api `20.170.70.19`, ws `20.79.94.251`, indexerd `4.182.168.161`, mcpd `4.182.83.160`, arena-gateway-public `20.113.112.98:443`. Other LBs without source ranges: Grafana, GlitchTip, Chatwoot, st-support-public (PA-01-05).

`k8s/frankfurt/docs/cloudflare-dns.md @ d0dc05d9a` lists hostnames `api-staging/ws-staging/pulse-staging.trenchers.ai` with IPs `52.191.235.194`, `52.146.24.197`, `20.62.244.39`; none of those IPs matches a live Service IP (drift, §9). It says the zone SSL mode is Full, backends serve **HTTP:80 only**, and a Configuration Rule forces Flexible for the listed hostnames, so Cloudflare→origin traffic is plaintext (acknowledged long-term fix: origin TLS). `loadBalancerSourceRanges` limits who can reach the origin to Cloudflare, which does not authenticate the caller as Cloudflare: any Cloudflare customer can proxy to those IPs [Inferred; no Authenticated Origin Pulls or shared header found in the Service/Deployment env at this level; not traced in app code].

**Frontend**: Vercel project from `fe-wt-audit-main @ 96fd1238a` (`vercel.json`: `buildCommand pnpm build`, CSP report-only with `connect-src` for `*.trenchers.ai`, `wss://*.trenchers.ai`, Helius, Privy, Jito); a `wrangler.toml` (`name trenchers-web`, `pages_build_output_dir dist`) exists in the repo, so a Cloudflare Pages path is also configured in code; which one serves production is [Unknown] (check Vercel project list and CF Pages). Not exposed: the Vercel project's own stage environments.

**Supabase**: one project (`izmd…`), pooler `:6543` for the app, direct `:5432` for migrations and wallet-tracker. Tier: `hpa.yaml:36-45` says Micro compute, "upgrading is the durable fix" (2026-08-23). Current tier is [Unknown] (needs Supabase dashboard or `get_project`).

**CI deploy path** (`.github/workflows/deploy-frankfurt.yml @ d0dc05d9a`, 2135 lines):

- Trigger `workflow_dispatch` only (`:42-43`); merge to main never deploys. Single concurrency group, no cancel.
- Jobs: `build` (arm64: builds `st-api`, `st-ws-server`, `st-indexerd`, `st-botd`, `st-labd`, `st-mcpd`, `st-wallet-tracker`, `st-ai`, `st-support`), `build-botd-amd64` + `merge-botd` (multi-arch manifest, because `botdf8` is x86), `deploy` (environment `production`, kubeconfig of `ci-deployers/gh-deploy-prod` which is **cluster-admin** per header comment `:15-16`), `deploy-monitoring`.
- **Applied by CI**: namespace, priority classes, rendered per-service Deployments for st-api, st-ws-server, st-indexerd, st-botd, st-ai, st-rt-canary, st-ai-lab-cycle (image and `SENTRY_RELEASE` pinned in one rollout), `services.yaml`, `hpa.yaml`, `pdb.yaml`, `treasury-sweep`, `st-ai-summary-prewarm`; secrets decrypted from SOPS (Azure Key Vault `franktrench-prod-kv`) for `trenchers-secrets` and alertmanager; guarded steps for `alt-fleetd` (only if authority key exists), `st-mcpd` (only if secrets exist), `st-support` (chatwoot ns), `st-labd` (only if its inputs changed by `git diff`), `st-wallet-tracker` + api + walker roles (only if image present); monitoring: helm `kube-prometheus-stack` 86.2.3, GlitchTip helm, alert rules, ServiceMonitors, dashboards.
- **Applied by hand / out of band**: `ghcr-pull-secret`, ClickHouse static restored-disk PV (`workflow header :27-29`); data StatefulSets (`data/redis.yaml`, `clickhouse.yaml`, `clickhouse-static-pv.yaml`) "applied once at cluster setup, never on deploy" (`k8s-drift-check.yml` header); `clickhouse-lab` (rendered by `scripts/render-clickhouse-lab.py`); node pools (`provision-azure.sh`, `NODEPOOL-MIGRATION.md`); `wbf-import` Jobs; `venue-idl-watch` (manifest present, I found no apply step in the workflow `grep` for the name) [Inferred]; Chatwoot, Loki, Tempo, otel, Phoenix, Holmes.
- Drift detection: `k8s-drift-check.yml` runs `kubectl diff --server-side` nightly and on PR touching `k8s/**`, but **excludes** the data StatefulSets (documented). The ClickHouse `resources` drift in §9 is therefore invisible to the gate by design; the compensating control is only Prometheus rules for Redis.
- Image gap: deploy renders 7 services with `sed` to `${TAG}`; `st-mcpd`, `st-labd`, `st-wallet-tracker*`, `alt-fleetd` are guarded and can lag. Observed: they lag 103 commits. The workflow prints no "skipped" failure, so a lagging guarded service is silent [Inferred from structure; the cause for this lag (inputs unchanged vs secrets absent) was not determined].

## 7. Sharing and isolation

| Resource | Shared by | Isolated |
|---|---|---|
| `apparm` (2 nodes) | all stateless prod apps incl. api, ws, mcpd, tracker, ai, labd, CronJobs; no taint, so any untolerated pod can land (e.g. `coredns`, system pods) | – |
| `dataarm8` | indexerd + redis | tainted |
| `botdf8`, `chpoole4`, `labdchpool` | one tenant each | tainted, single tenant |
| `obsd4` | monitoring + chatwoot + holmes + support + GlitchTip (all) | untainted, 60 pods |
| Cluster/VNet/control plane | prod + staging + obs | only node pools, namespaces, PCs separate; no NetworkPolicy |
| Secret `trenchers-secrets` | 7 prod Deployments + CronJobs (`envFrom`) | wallet-tracker has its own secret for 5 keys; `clickhouse-lab-secrets`, `st-indexerd-secrets` (2 keys), `venue-idl-watch` (3) |
| Postgres | one Supabase project: app + ops data; `st-wallet-tracker` roles on the same project (direct) | staging PG separate |
| ClickHouse prod | indexerd, st-api, tracker (5 SQL users), st-ai, wbf-import | lab CH separate; staging CH separate |
| Redis prod | all realtime, bus, card cache, state, tracker | staging redis separate; chatwoot redis separate |
| Prometheus | prod + staging scrape | – |

## 8. Single points of failure

| # | SPOF | Evidence | Backup / replica | Impact | Severity |
|---|---|---|---|---|---|
| 1 | `clickhouse-0` (and `chpoole4` node) | sts replicas 1; PDB 0 disruptions; 593 GB on one 1 Ti disk | none in cluster (no backup CronJob; memory index "NO backups"; `clickhouse-backup-restore.md` describes a design; execution not verified) | analytics, cards, candles, trade history reads unavailable; data loss if disk lost | P1 |
| 2 | `redis-0` | sts 1, `appendonly no`, `save 900 1`, noeviction, 46% of 8 Gi disk | none | realtime bus, caches and state; loss of RDB window; pods hit memory limit as writes fail (noeviction) | P1 |
| 3 | `st-indexerd` + `dataarm8` | replicas 1, singleton leader-lock | `ST_STANDBY_SHADOW=1` shadow exists in env; no live standby pod in prod | ingestion halts; handover gap measured 4–5 min on env flip (memory note) | P1 |
| 4 | `st-botd` + `botdf8` | replicas 1 Recreate; x86 single node | none; also unavailable if node cordoned | bots/trade engine; startup was probe-killed at 10-29 (fix on main, not deployed) | P1 |
| 5 | Supabase project `izmd…` | single DB/project, Micro-class per 08-23 comment | managed PITR [Unknown] | all auth, users, trade persistence (`PersistTradeFailed` firing 10-29 17:48Z) | P0/P1 |
| 6 | `obsd4` node | all monitoring/support on 1 node | none (accepted in `obsd4.md`) | alerting dead during reboot | P2 |
| 7 | Prometheus single replica | 1, 48 Gi | none | alerting and all ops telemetry | P2 |
| 8 | `apparm` pair | 2 nodes, 7 GiB each, limits 254–299% | autoscaler min 1 max 3 per `apparm.md`, live count 2 (node `…009` age 47 h = a replacement) | one node loss displaces ~half of api/ws/mcpd and singletons (tracker, labd, ai, alt-fleetd, canary) | P1 |
| 9 | `ci-deployers/gh-deploy-prod` cluster-admin kubeconfig as GitHub secret | workflow header | – | CI compromise = cluster admin | P1 (security, see security audit) |
| 10 | Cloudflare account/zone (separate account) | `cloudflare-dns.md` | – | every public endpoint | P2 |
| 11 | Helius (single vendor for stream, RPC, sender) | env | AMS LaserStream fallback in the same vendor | ingestion and trade submission | P1 |
| 12 | Ops box VM (outside cluster) | memory index | – | MCP, alert webhook | P2 |
| 13 | `trenchers-secrets` single Secret | §7 | – | one key rotation touches everything; one leak = all | P1 |

## 9. Documentation drift (docs vs deployed)

| Doc | Claim | Live / main | Drift |
|---|---|---|---|
| `architect/apparm.md` | `apparm` = 1× D4pls_v6, autoscaler 1–3; runs api/ws/ai | 2× D4pls_v6 (age 58 d, 47 h); also runs mcpd, tracker ×4, labd, canary, alt-fleetd, idl-watch, CronJobs | scope grew ~3×; memory limits 254–299% of allocatable; no doc of autoscaler state live [Unknown] |
| `architect/botdf.md` | pool `botdf` = F2als_v6 2 vCPU/4 GiB, st-botd ~0.58 core/415 MiB | pool `botdf8` F8als_v6 7.8 CPU/14.9 GiB; botd requests 6 CPU/4 Gi, limits 8/8 Gi; live 4.97 CPU / 4.47 GiB | pool renamed and 4× larger; botd uses ~8.6× CPU of the doc figure. Node CPU requests 81% |
| `architect/dataarm4.md` | `dataarm4` D4ps_v6 4 vCPU/16 GB; indexerd 2.5 CPU/10 Gi; redis 2 Gi/2000mb | `dataarm8` D8ps_v6 7.8/30.5 GiB; indexerd 3→7 CPU, 13.5→20 Gi; redis 2.75→6.5 Gi, `3800mb` | pool replaced; indexerd live 16.5 GiB of 20 Gi (82%) at 17:55Z |
| `architect/obsd4.md` | 39/60 pods; ~28–31 pods on node; Phoenix on node; Tempo healthy | Phoenix absent; Tempo crash loop; glitchtip-pg 92% | docs predate current state |
| `k8s/frankfurt/cluster/NODEPOOL-MIGRATION.md:47` | expected pools `app×2 (amd64), chpoolarm, obsarm, stagingarm` | `apparm`, `dataarm8`, `botdf8`, `chpoole4`, `labdchpool`, `obsd4`, `stagingarm`, `stgdata`, `wbfimp` | stale; pool `wbfimp` documented nowhere |
| `k8s/frankfurt/docs/cloudflare-dns.md` | only 3 `*-staging` hostnames, IPs `52.191.235.194`, `52.146.24.197`, `20.62.244.39`, GlitchTip `20.113.8.92` | prod LB IPs differ (`4.182.3.94`, `20.113.126.88`, `4.182.101.29`); GlitchTip IP matches; no `mcp.trenchers.ai`, `trenchers.ai`, `ops`, `grafana` rows | stale table |
| `k8s/frankfurt/data/clickhouse.yaml` | 48 Gi / 8 CPU limit, `max_server_memory_usage 40e9`, E8ps_v6 "O2/O4" step | live 24 Gi / 4 CPU limit, ConfigMap `20e9`, E4ps_v6 node; no E8 pool exists | manifest is ahead of a migration that never happened; applying it yields an unschedulable pod (PA-01-02) |
| `.github/workflows/deploy-frankfurt.yml:65` comment | st-botd "runs alone on the F2als_v6 botdf node" | F8als_v6 `botdf8` | comment stale |
| `.github/workflows/deploy-frankfurt.yml:90-96` comment | prod pods on `dataarm` (E2ps_v6) + `servearm` (D2ps_v6) | `dataarm8` (D8) + `apparm` | stale |
| `hpa.yaml` | st-api `maxReplicas 3`, pool 18 (`3 × 18 = 54`) | matches live | consistent |
| `redis.yaml` (main) vs live | main now equals live resources (2.75 Gi / 6.5 Gi, `3800mb`) | same | consistent (the st#4104 change reached main) |
| `docs/architecture/st-botd.md` etc. | not individually re-checked here | – | owners: stream 09/10 |
| `README` set-up in `00-README.md` | "st-botd 1 … ClickHouse 1, clickhouse-lab 1, redis 1" | matches; also 12 nodes | consistent |

## 10. Dependency diagram (control plane only)

```mermaid
flowchart LR
  CF[Cloudflare proxy] --> LBapi[LB st-api]
  CF --> LBws[LB st-ws-server]
  CF --> LBidx[LB st-indexerd]
  CF --> LBmcp[LB st-mcpd]
  FE[Vercel FE] --> CF
  LBapi --> API[st-api x2]
  LBws --> WS[st-ws-server x2]
  LBidx --> IDX[st-indexerd x1]
  LBmcp --> MCP[st-mcpd x2]
  MCP --> API
  API --> AI[st-ai]
  API --> WTA[wallet-tracker-api x2]
  API --> PG[(Supabase PG pooler 6543)]
  WTA --> PGD[(Supabase PG direct 5432)]
  API --> RD[(redis x1)]
  WS --> RD
  IDX --> RD
  BOT[st-botd x1] --> RD
  IDX --> CH[(ClickHouse x1)]
  API --> CH
  WTA --> CH
  IDX --> PG
  BOT --> PG
  HEL[Helius] --> IDX
  HEL --> BOT
  LAB[st-labd] --> CHL[(clickhouse-lab)]
  CI[GitHub Actions deploy] -.-> API
  PROM[Prometheus] -.-> API
  IDX -.->|tee 25% internal LB| STG[staging indexerd]
  OTEL[otel-collector] -.-> TEMPO[Tempo CrashLoop]
```

Legend: solid = verified from manifests/env/Services at the listed SHA/time; dashed = inferred (CI reach, scrape, staging tee rate, telemetry flow). Edges for Privy, Jupiter, Jito, LLM vendors omitted (edge plane, doc 09/10).

## Findings table

| ID | Severity | Status | One line | Evidence |
|---|---|---|---|---|
| PA-01-01 | P1 | Open | Prod core runs `5a5c9f8a6`, guarded services run `b02340a44` (103 commits behind main). Botd probe fixes on main are not deployed while a restart-gap incident is active | `git rev-list`, `kubectl get deploy` 17:55Z |
| PA-01-02 | P1 | Open | `data/clickhouse.yaml` on main requests 48 Gi / 8 CPU / `40e9`; live is 24 Gi / 4 CPU / `20e9` on E4ps_v6. Any apply of the main file strands CH. Excluded from drift gate | `clickhouse.yaml:1-28 @ d0dc05d9a`; `sts.json` |
| PA-01-03 | P1 | Open | One 89-key Secret (`trenchers-secrets`) `envFrom`-ed by st-ws-server, st-ai, alt-fleetd etc.; contains treasury seed, keystore master key, Privy secret (names only inspected) | `secret-trenchers-secrets-keynames.txt`, `deploy.json` envFrom |
| PA-01-04 | P1 | Open | Zero NetworkPolicies and zero Ingress objects in all namespaces; staging, prod and obs share one flat network | `<ns>/networkpolicy.json` empty |
| PA-01-05 | P1 | Open | Grafana, GlitchTip, Chatwoot web, `st-support-public` are LoadBalancers with no `loadBalancerSourceRanges`; backends are HTTP-only behind CF Flexible SSL | `svc.json`, `cloudflare-dns.md` |
| PA-01-06 | P2 | Open | Tempo OOM crash loop for 43 d (4129 restarts); Phoenix endpoint configured but no Phoenix pod; OTLP exports go nowhere | `describe pod tempo-0`; `pods.txt` |
| PA-01-07 | P2 | Open | `wbf-import` pool (3 nodes) and Jobs are unmanaged by repo; Jobs run image `b4109070e`, not on main; write to prod CH + PG during the incident | `job.json`, `git merge-base` |
| PA-01-08 | P2 | Open | `glitchtip-pg` volume 92% (29.0 / 30 GB), Delete reclaim; error tracking will stop on full | `infra_storage` 18:05Z |
| PA-01-09 | P1 | Open | CH (593 GB), Redis (no AOF, no replica) and indexerd are single-instance with no backup/standby in the cluster; PDB blocks CH drains | §2.2, §8 |
| PA-01-10 | P2 | Open | Memory limits 254–299% of allocatable on `apparm`, 140% on `labdchpool`; botd node 81% CPU requests, indexerd 82% of limit | `describe-nodes-summary.txt`, `top-pods-trenchers.txt` |
| PA-01-11 | P2 | Open | st-api HPA max 3 x pool 18 = 54 pooled conns; other services default to 20 each with no env override; wallet-tracker uses the direct DB host | §5 |
| PA-01-12 | P3 | Open | Docs drifted: apparm/botdf/dataarm4/obsd4 md, NODEPOOL-MIGRATION.md, cloudflare-dns.md, workflow comments | §9 |
| PA-01-13 | P2 | Open | CI uses a cluster-admin kubeconfig; guarded services (mcpd, labd, tracker, alt-fleetd) can silently skip a roll | `deploy-frankfurt.yml` header, steps |
| PA-01-14 | P2 | Open | st-ai `lab-cycle` + `summary-prewarm` suspended in prod; staging lab-cycle has 2 `Error` pods | `cronjob.json` |

## Measurements not available (and the safe way to collect each)

- Live Redis config/clients/memory fragmentation: `exec redis-cli` was denied; use `prom_query` (`redis_*` series) over a post-incident window.
- Postgres connection use vs pooler limit, Supabase tier and PITR: `db_query` on `pg_stat_activity` (SELECT) and the Supabase dashboard.
- Actual cluster-autoscaler state per pool: `az aks nodepool show` (read) by owner.
- Per-service pooled DB connections: `pg_stat_activity` grouped by `application_name`/user.
- Vercel vs Cloudflare Pages serving: Vercel project list and CF Pages dashboard.
- Which backups exist for CH/Redis/PG: owner check of Azure Backup, blob container, Supabase dashboard.
- Baseline CPU/memory: re-measure after the incident window ends (all `top` here is 2026-10-29 ≥17:50Z).

## Unresolved questions

1. Is the 103-commit lag of mcpd/labd/tracker/alt-fleetd deliberate (inputs unchanged) or a skipped step?
2. Who owns the `wbf-import` pool and image `b4109070e`, and when does it end?
3. Is `arena-gateway` (staging) in scope and where is its manifest?
4. Which cluster is `trenchers-staging` (East US) in ops tooling and what runs there?
5. Does anything outside Cloudflare verify origin identity (Authenticated Origin Pulls or secret header)?
6. Is `venue-idl-watch` applied by CI or by hand?

## Reproducible commands/queries (read-only)

```
kubectl --context franktrench-production-admin get nodes -o wide -L agentpool
kubectl --context franktrench-production-admin -n trenchers get deploy,sts,cronjob,hpa,pdb,svc -o json | jq ...
kubectl --context franktrench-production-admin describe nodes | grep -E "^Name:|Allocated resources|cpu  |memory  |Taints"
kubectl --context franktrench-production-admin -n trenchers top pods --containers      # expect 25 rows, incident window
kubectl --context franktrench-production-admin get pv -o json                          # reclaim policies
git -C st-wt-audit-main rev-list --count b02340a44..d0dc05d9a                          # 103
git -C st-wt-audit-main rev-list --count 5a5c9f8a6..d0dc05d9a                          # 5
prom_query redis_memory_max_bytes{namespace="trenchers"}                               # 3984588800 at 18:05Z
infra_storage                                                                           # PVC used bytes
```
