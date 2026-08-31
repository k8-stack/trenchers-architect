# infra/

Infrastructure runbooks & records for TrenchersAI production (`franktrench-production`
AKS cluster, Germany West Central). Cross-cutting ops docs that don't belong to a
single code repo live here, outside `solana-terminal/`.

## Docs

### Node pools (one per production node pool — what runs there, why, and the migration record)
- **[apparm.md](apparm.md)** — app-tier node (`apparm`, D4pls_v6, 4c/8GB ARM,
  **System**, autoscale 1→3): runs st-api / st-ws-server / st-ai. The 2026-08-22
  move off `servearm` for **zero-downtime deploys**, and the 2026-08-23
  cluster-autoscaler fix after the HPA-scaled-up-into-Pending incident.
- **[botdf.md](botdf.md)** — trade-engine node (`botdf`, F2als_v6, 2c/4GB **x86**,
  tainted `workload=botd`): runs **st-botd only**. The 2026-08-21 move onto
  dedicated fast x86 cores + the multi-arch image, isolating the trade hot path.
- **[dataarm4.md](dataarm4.md)** — data node (`dataarm4`, D4ps_v6, 4c/16GB ARM,
  tainted `workload=data`): runs **st-indexerd** (singleton) + **redis**. The
  2026-08-19 contention incident and the 2026-08-21 redis re-co-location that
  deleted the old `dataarm` pool.
- **[obsd4.md](obsd4.md)** — observability node (`obsd4`, D4ps_v6, 4c/16GB ARM,
  `--max-pods 60`): runs the whole monitoring + support stack (Prometheus,
  Alertmanager, Grafana, Loki, Tempo, GlitchTip, Phoenix, Chatwoot, the bridges…).
  The 2026-08-22 **2→1 consolidation** (~$61/mo saved) + the 2026-08-23 Prometheus
  PVC 32→48Gi expansion.
- **[clickhouse.md](clickhouse.md)** — ClickHouse node/disk (`chpoole4`, E4ps_v6):
  the 2026-08-20 migration off the old 2c/8GB node, the warm re-check + disk
  decision, cost, and a plain-English glossary. **Status: done, healthy, disk on
  monitor-only.**
- **[stagingarm.md](stagingarm.md)** — staging environment node (`stagingarm`,
  D4ps_v6, 4c/16GB ARM, tainted `staging=true`): hosts the `staging` namespace's
  **app tier** (api / ws / botd / ai + staging Postgres/Redis). The 2026-08-25
  data-tier split that moved ClickHouse + the indexer off it, and the staging
  no-burn policy.
- **[stgdata.md](stgdata.md)** — **staging** data node (`stgdata`, E4ps_v6,
  4c/32GB ARM, tainted `workload=staging-data`): the 2026-08-25 dedicated pool for
  staging **clickhouse-0 + st-indexerd**, prod-parity sizing derived from
  `chpoole4`, the namespace-quota raise, and the **25%→100% prod-tee** flip.
  **Status: done, healthy (PR #1581 merged to dev).**

### Realtime (Rev 5)
- **[rev5-observability.md](rev5-observability.md)** — the Rev 5 realtime
- [rev5-implementation-and-benchmark-evidence.md](rev5-implementation-and-benchmark-evidence.md) — evidence/handoff: what was wrong, what Rev 5 changed, what the 2026-08-30 staging benchmark proved, what is still broken, what must happen before Phase 5
  **observability pass** (2026-08-30): the 24 decisions, the T0→T9 trace and
  `diag` frame, the full metric catalogue by hop (`metrics_rev5.rs`), the
  snapshot-mismatch classifier, overhead/memory evidence plan, the A–J bench
  ladder with the pre-P1 staging baseline, dashboard rows + the 12 inert-guarded
  alerts, and the honest gap list. **Status: instrumentation in progress on
  four working trees, monitoring PR #1699 open.**

### Alerting
- **[azure-alerting.md](azure-alerting.md)** — the 2026-08-23 Azure-native
  alerting build-out: the phone-call pager (2 Action Groups, 16 rules), the
  Prometheus→Azure bridge (crashloop/OOM/PVC-fill → phone), the kubelet-identity
  auth, cost, and the same-day fixes it surfaced (Prometheus disk, the Alertmanager
  mute reconciliation). **Status: live + verified (real call fired end-to-end).**

> **Current pools (franktrench-production, 2026-08-25):** apparm · botdf ·
> dataarm4 · obsd4 · chpoole4 · stagingarm · **stgdata**. The `app` (x64),
> `servearm`, `dataarm`, `chpoolarm`, and `obsarm` pools were all migrated away
> and deleted — the docs above are their record.

## Related (in the code repo)
- `solana-terminal/k8s/frankfurt/NODEPOOL-MIGRATION.md` — node-pool migration runbooks
- `solana-terminal/k8s/frankfurt/provision-azure.sh` — how the pools are created
- `solana-terminal/k8s/frankfurt/deployments.yaml`, `clickhouse.yaml` — the live manifests

## Conventions
- Prod is driven from the `solana-terminal` repo; **app deployments** apply via CI
  (`deploy-frankfurt.yml`), **data StatefulSets** (clickhouse, redis) apply
  **manually** (`kubectl apply -f` + pod delete). **Node pools** are imperative
  `az aks nodepool add`, documented in `provision-azure.sh`.
- Every imperative az/kubectl change must be mirrored into those manifests or it
  drifts / reverts on the next deploy.
- **Every infra change is documented here.** Any change to a node pool, disk/PVC,
  alerting, autoscaler, Alertmanager routing, or cluster config gets a
  runbook/record in this folder — create a new doc (one per node/topic) or add a
  dated section to the existing one, **as part of the same work**. Match the
  [clickhouse.md](clickhouse.md) format and ground it in real, measured data
  (never fabricate metrics). Update this index when adding a doc.
