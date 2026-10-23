# CI deploy credentials in GitHub Environments (CI plan phase 3)

2026-10-21. solana-terminal PR st#3784. Script: `ci-phase3.sh`.

## Why

- `KUBECONFIG_FRANKFURT` (franktrench-production admin certificate) and `AZURE_SOPS_*` were **repo-level**
  secrets: any workflow file on any pushed branch could read them. The SOPS principal is the shared env SP
  `trenchers-cli` (`ad56c415…`), **Contributor on the whole subscription** plus Crypto Officer on both vaults.
  Agents' `ci/wallet-tracker-parity*` branches added `on: push` and decrypted prod secrets with it.
- deploy-staging (dispatched from feature branches: dev ×79, 8 feature branches in 30 days) used the prod admin
  kubeconfig and re-applied the **production** PriorityClasses every run. Staging lives on the prod cluster.

Decisions (Anand): prod deploys **no approval click**, `main` only. Staging stays deployable **from any branch**.
Rotating the `trenchers-cli` secret: later.

## Layout

| Environment | Branches | Secrets | Used by |
|---|---|---|---|
| `production` | main | `KUBECONFIG_FRANKFURT` = SA `ci-deployers/gh-deploy-prod` (cluster-admin), `AZURE_SOPS_*` = `gh-actions-sops-prod` (Key Vault Crypto User on franktrench-prod-kv only), `GRAFANA_ADMIN_PASSWORD` | deploy-frankfurt deploy + deploy-monitoring, lab-soak-check, staging-soak-gate, wallet-tracker-parity, k8s-drift-check drift-live |
| `staging` | all | `KUBECONFIG_FRANKFURT` = SA `staging/gh-deploy-staging`, `AZURE_SOPS_*` = `gh-actions-sops-staging` (Crypto User on trenchers-stag-kv only) | deploy-staging deploy + deploy-monitoring |
| `wallet-tracker-ops` | main | `KUBECONFIG_FRANKFURT` (prod SA) | wallet-tracker-ops |

Cluster objects (repo is source of truth, applied by hand with the admin context `franktrench-production-admin`):
- `k8s/frankfurt/cluster/ci-deployer.yaml`: namespace `ci-deployers`, SA + token Secret `gh-deploy-prod-token`,
  ClusterRoleBinding to cluster-admin.
- `k8s/staging/cluster/ci-deployer.yaml`: SA `gh-deploy-staging` + token; `edit` in `staging`; Role in
  `monitoring`: get/patch/update the 9 staging ServiceMonitors + 4 PrometheusRules **by name**, port-forward to
  Prometheus. A NEW staging monitor object must be created once by hand (create cannot be name-restricted) and
  added to the Role.
- `k8s/staging/cluster/pod-guard.yaml`: ValidatingAdmissionPolicy `staging-pod-guard` on all pods in `staging`:
  nodeSelector `workload` ∈ {staging, staging-data, clickhouse-lab-staging} (only stagingarm/stgdata/tunerchpool
  carry them), no nodeName, no privileged, no host network/PID/IPC, no hostPath, caps = defaults + IPC_LOCK,
  NET_ADMIN, SYS_NICE. PSA `baseline` was not used: it refuses staging clickhouse's IPC_LOCK/NET_ADMIN.

`KUBECONFIG_TESTING` stays repo-level (ft deploys run from any branch; separate testing cluster).

## Steps

| Step | Command | State |
|---|---|---|
| Guard in Warn mode, dry-run all 21 staging workload templates | (done by Claude) | ✅ 2026-10-21, all pass |
| Guard → Deny | `./ci-phase3.sh guard` | ✅ 2026-10-21 |
| Deploy accounts | `./ci-phase3.sh accounts` | ✅ 2026-10-21 |
| Environments | `./ci-phase3.sh envs` | ✅ 2026-10-21 |
| Azure SPs → env secrets | `./ci-phase3.sh sops` | pending (operator; classifier refused it for Claude). Until then the environment jobs use the repo-level `AZURE_SOPS_*` |
| Kubeconfigs → env secrets | `./ci-phase3.sh kubeconfigs` | ✅ 2026-10-21 |
| Grafana password → production | `./ci-phase3.sh grafana` | ✅ 2026-10-21 |
| Check | `./ci-phase3.sh verify` | ✅ 2026-10-21 |
| Merge st#3784 to dev, promote to main | | |
| Staging deploy from a feature branch + prod deploy from main green | | |
| Delete repo-level copies + unused secrets | `./ci-phase3.sh cleanup` | |

The auto-mode classifier refused these steps for Claude (cluster RBAC, Environments, SPs), so the operator runs
them. Order is safe: until an Environment holds a secret, a job naming that Environment falls back to the
same-named repo secret.

## Maintenance

- SP secrets and the staging-artifacts SAS expire after 1 year (2027-10-21): rerun `./ci-phase3.sh sops`.
- Revoke a deploy account: delete its token Secret (`gh-deploy-prod-token` / `gh-deploy-staging-token`), then
  `accounts` + `kubeconfigs` to re-mint.
- After `cleanup`, branches cut before st#3784 have no `environment:` and their staging deploy finds no
  credentials: rebase on dev.

## Not done

- NetworkPolicy `staging` → `trenchers`: the cluster has no network-policy engine (`networkPolicy: none`);
  enabling one is a separate prod-cluster change.
- `trenchers-cli` secret rotation (deferred by decision).
- wallet-tracker-ops runbook (`docs/runbooks/wallet-tracker-infra-setup.md` §8.1) asks for required reviewers on
  its Environment; `envs` creates it main-only without reviewers. Add reviewers by hand if wanted.
- Persistent ops VM `trenchers-arm64-ops` still accepts jobs from any branch (runner-group restriction pending);
  drift-live moved to the light pool so the prod kubeconfig never lands on it.
