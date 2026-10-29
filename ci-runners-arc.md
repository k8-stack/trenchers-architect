# CI runners — autoscaling on AKS (ARC)

**Date:** 2026-10-21 · **Status:** LIVE since 2026-10-21 09:46 UTC (PR/CI on ARC); old VMs ci-1..6 deleted
**Scripts:** [`ci-arc-setup.sh`](ci-arc-setup.sh), [`ci-arc/`](ci-arc/) · **Predecessor:** [ci-runners.md](ci-runners.md)

## Why

Three fixed PR/CI VMs (`trenchers-ci-4/5/6`) built a 47-run queue on 2026-10-20/21, while overnight they
sat idle at full price. Actions Runner Controller (ARC) starts a fresh runner pod for each queued job.
The AKS cluster autoscaler adds E4ps_v6 nodes for those pods and removes nodes about 5 minutes after
they go idle.

## Layout

| Piece | Where | Notes |
|---|---|---|
| Registry | ACR `trenchersci` (Basic), RG `trenchers-ci` | runner image `actions-runner:<runner version>`, arm64 |
| Cluster | AKS `trenchers-ci-aks`, free tier, k8s 1.34, UAE North | Azure CNI overlay, AcrPull via the kubelet identity |
| `system` pool | 1 × D2ps_v6, always on | ARC controller (`arc-systems`) and listener |
| `runners` pool | E4ps_v6 (4 vCPU / 32 GB), **autoscale 0..11** | taint `ci=runner:NoSchedule`, 128 GB OS disk |
| Scale set | `trenchers-arm64-k8s` (`arc-runners`), min 0, max 11 | `runs-on: trenchers-arm64-k8s` |

- **One job per pod and one pod per node.** The pod requests runner 2 CPU / 20 Gi plus dind 1 CPU / 4 Gi.
  Each job gets a fresh filesystem, so no credential cleanup hook is needed.
- **Docker-in-docker** is required. ci.yml uses Postgres/Redis `services:` plus
  `docker exec`/`docker restart`. The dind sidecar is privileged, with `/var/lib/docker` on an emptyDir.
- **The node cap (8) is set by quota.** The subscription's regular-core limit is 65. On 2026-10-21, 40 were used:
  11 VMs, including Prakhar's 3 × D2ps_v6. The 8 × 4 cores of the pool plus the 2-core system node fit
  once the old ci-1/2/3 (12 cores) are deleted. Change it with `ci-arc-setup.sh max N`, which updates both the
  pool max-count and the scale set maxRunners.
- **Scope:** only the PR/CI pool (no secrets). Deploy (`trenchers-arm64-deploy`) and ops
  (`trenchers-arm64-ops`) stay on their VMs. The trust rule in ci-runners.md is unchanged.

## Cost

- System node + LB IP + ACR Basic ≈ $3/day fixed.
- Runner nodes ≈ $0.22/h each while up, plus ~5 min idle tail.
- At the 2026-10-20 load (~75 runner-hours/day) that is ≈ $16–20/day. The ceiling with 8 nodes up all
  day is ≈ $45/day.
- Compare: the 3 fixed E4ps_v6 cost ≈ $16/day and still queued.
- Spot (`--priority Spot`) cuts runner nodes by ~80% once the low-priority quota is raised (currently 3).

## Security notes

- **GitHub App, not a PAT.** Org permission *Self-hosted runners: read & write* only. Its key is in secret
  `arc-runners/arc-github-app`, read only by the controller and listener on the system node. Runner pods
  get a per-job JIT config.
- **A privileged dind container can reach node IMDS.** It sees the kubelet identity, which holds only AcrPull on
  `trenchersci`. Do not grant that identity anything else, and never put secret-holding (deploy/ops) jobs on this pool.

## Build steps

```bash
./ci-arc-setup.sh aks          # ~8 min
./ci-arc-setup.sh pool
./ci-arc-setup.sh image        # ACR Tasks build, arm64
./ci-arc-setup.sh controller
./ci-arc-setup.sh secret <APP_ID> <INSTALLATION_ID> ~/trenchers-arc.private-key.pem
./ci-arc-setup.sh scaleset
```

**GitHub App setup:** org settings → Developer settings → GitHub Apps → New.
- Name `trenchers-arc`. Homepage `https://github.com/TrenchersAI`. Webhook **off**.
- Org permission *Self-hosted runners: Read and write*; repo permission *Metadata: Read*. "Only on this account".
- Generate a private key, then install the app on the org (all repositories).
- The App ID is on the app page. The installation ID is the number at the end of the installation's settings URL.

## Cut-over

1. Smoke test with one workflow_dispatch on `trenchers-arm64-k8s`. Check that `services:` Postgres is
   reachable, `docker restart` works, and clippy and test-build finish with the 32 GB memory.
2. Set repo variables `CI_RUNNER=trenchers-arm64-k8s` (solana-terminal) and
   `DEFAULT_RUNNER=trenchers-arm64-k8s` (solana-terminal and trenchers_fe).
3. Watch for a day: `kubectl -n arc-runners get pods -w`, `kubectl get nodes -l agentpool=runners`.
4. Delete `trenchers-ci-4/5/6`, after `trenchers-ci-1/2/3`.

**Rollback:** delete the two variables (the default `trenchers-arm64` still points at the VMs while they exist).

## Log

- 2026-10-21: providers `Microsoft.ContainerService`/`ContainerRegistry` registered; ACR `trenchersci` created.
- 2026-10-21: runner image `actions-runner:2.338.0` built with ACR Tasks. The arm64 build takes 18 min under emulation;
  the first upload attempt failed with a connection reset and the retry succeeded.
- 2026-10-21: AKS `trenchers-ci-aks` (k8s 1.34.11), `runners` pool 0..8, ARC 0.15.0 controller.
- 2026-10-21: GitHub App `trencehrs-arc` (the typo is in the real slug), App ID 5407955, installation 173676907
  (selected repos; org-level runners do not need repo access). Key: `~/Downloads/trencehrs-arc.2026-10-21.private-key.pem`.
  It is stored only in secret `arc-runners/arc-github-app`.
- 2026-10-21: smoke run 39568450344 (branch `ci/arc-smoke`, ci.yml pinned to `trenchers-arm64-k8s`):
  - 0 to 3 nodes, with the first job running about 5 min after dispatch.
  - lint (clippy) and test-build passed with no OOM and no timeout; idle nodes were removed within ~5 min.
  - All 4 shard pods passed service-container setup, including Postgres `ALTER SYSTEM` + `docker restart`.
  - 3 of 4 shards were green. 1 shard failed `st-chlog recover::tests::should_remove_deletes_the_directory`
    (1 of 5,223 tests; it passes on hosted and VM runners). It is a timing-sensitive flock test: the writer
    lock must be released within a 30 ms sleep. cargo-audit failed on the known RUSTSEC advisories.
- 2026-10-21: smoke run 39572626332: lint, test-build and all 4 shards green; the chlog test passed (0.09 s
  against 2.0 s when it failed), so run 1's failure was a one-off under load. About 30 min from first job to last shard
  (test-build 13 min, shards ~10 min, node start 1-4 min).
- 2026-10-21 09:46 UTC: **cut-over.** `CI_RUNNER` + `DEFAULT_RUNNER` = `trenchers-arm64-k8s` on solana-terminal,
  `DEFAULT_RUNNER` on trenchers_fe. Jobs already queued keep their old `trenchers-arm64` label and drain on the VMs.
  Test branch `ci/arc-smoke` deleted.
- 2026-10-21 ~10:20 UTC: ci-1..6 deregistered and deleted, along with their disks, NICs, public IPs and NSGs, by the user
  running `ci-arc/retire-vm-runner.sh` (auto mode blocked Claude from running it). The VNet stays for deploy-1/ops-1.
  Before this, the 65-core quota had capped the pool at 4 nodes (58/65 used; the scale-up failed and backed off).
  Afterwards it scaled 4 -> 8. With 8 nodes up the regional cores are 50/65, so `max 11` would fit.
- 2026-10-21 15:52 IST: cap raised 8 -> 11 (`ci-arc-setup.sh max 11`, run by the user). It scaled to 11 nodes at once;
  regional cores are now 62/65 (full). Going higher needs the spot pool or a regular-core quota increase.
- 2026-10-21: trenchers_fe stays on `DEFAULT_RUNNER=ubuntu-latest` until a fe dev->main promotion carries #9388.
  fe `main` still has the #9317 files, so vercel-deploy (push) and greptile-gate (`pull_request_target`, base copy)
  there would otherwise run with secrets on the pool.
- Spot: the `lowPriorityCores` quota is still 3. The Quota API returns `RequestThrottled` on every request, so it has
  to be raised in the portal (Quotas -> Compute -> UAE North -> "Total Regional Low-priority vCPUs" -> 64).

- 2026-10-21 13:00: CI audit. No ci.yml run passed after the cut-over: ~27 of 43 failures were Docker Hub `429`
  pulls (every pod pulls postgres/redis/clickhouse anonymously from one egress IP), the gate-check Rust cache never
  hit (repo Actions cache 10.5 of 10 GB, filled by Task CI `ci/*` and per-PR rust-golden entries), and jobs queued
  20-45 min per stage. Phase 0:
  - dind gets `--registry-mirror=https://mirror.gcr.io` (`ci-arc/scale-set-values.yaml`); apply with
    `./ci-arc-setup.sh scaleset`. `MAX_NODES` default is now 11, so a bare `scaleset` no longer drops the cap to 8.
  - `ci-arc/clean-actions-cache.sh` deletes the disposable Task CI and rust-golden caches.
  - solana-terminal `BUILD_RUNNER_ARM=linux-arm64-16core`, `DEPLOY_RUNNER=ubuntu-24.04-arm` (13:15 UTC): image builds
    and deploys leave the persistent deploy VM, which ran feature-branch builds and prod deploys on one machine.
    Interim, billed, until the protected runner group (phase 3).
  - st#3768: k8s-drift-check no longer decodes the prod kubeconfig on pull_request runs.
- 2026-10-21 13:20: mirror applied, Actions cache emptied (10.5 GB -> 0). New pods pull postgres/redis through
  `mirror.gcr.io`.
- 2026-10-21 13:45: Phase 1 infra (quota stays 65 regional cores; 11 heavy nodes are enough, the fix is using them better):
  - Light pool `light`: 1 x D2ps_v6 (min=max=1, taint `ci=light`), 64/65 cores. Scale set `trenchers-arm64-light`
    (`ci-arc/light-set-values.yaml`): minRunners 2 warm, max 6, 250m/512Mi pods, no dind, no secrets.
    Repo var `LIGHT_RUNNER=trenchers-arm64-light`.
  - Storage account `trenchersciblob` (LRS, uaenorth): containers `sccache` (lifecycle: delete when unread 14 days)
    and `ci-artifacts` (delete after 1 day). Secret `arc-runners/ci-cache` = `SCCACHE_AZURE_CONNECTION_STRING`,
    `SCCACHE_AZURE_BLOB_CONTAINER`, `CI_BLOB_URL`, `CI_BLOB_SAS` (container SAS racwl, no delete, **expires
    2027-10-21: rerun `./ci-arc-setup.sh cache`** before then). Mounted into heavy pods with `envFrom` (optional).
    Any heavy-pool job can read/write this account: accepted, it is a CI cache, never a release input.
  - st#3778 uses it: sccache in lint/test-build/python, nextest archive via Blob, aggregators on the light pool.

## GitHub cost to $0 (2026-10-21)

**Findings:**
- Copilot (AI credits + Business seats), GHAS (Code Security, Secret Protection) and Code Quality are **$0 for all of
  October**: Copilot seats are 0, and `TrenchersAI-org-config-1` has no repos attached. Actions is the only GitHub cost.
- October Actions to date is $1,209 net. The ~$300 of included minutes is used up; usage resets on 1 November.
- Existing budget: Actions $50 with "stop usage" (alerts shri-prakhar). It has not stopped October's spend, possibly
  because the org is billed through Azure.
- Hosted usage after the cut-over is mostly **Task CI** (`TASK_CI_RUNNER`, default `ubuntu-24.04-arm`): ~$37/day.
  fe runs on `ubuntu-latest` until its promotion. The rest are small jobs that are hosted on purpose: greptile-gate (st, fe),
  sync-dev, PR drift-check, parity, fe autofix/deploy.
- The larger runners `linux-arm64-8core` (id 1) and `linux-arm64-16core` (id 2) are no longer referenced on st dev or main.

**Steps:**
1. DONE 2026-10-21 10:38 UTC: st#3754 merged (parity pinned to `ubuntu-24.04-arm`); `TASK_CI_RUNNER=trenchers-arm64-k8s` set.
   Until dev->main, a dispatch of main's old parity lands on the pool and fails at its "Require a fresh GitHub-hosted runner" step, before any secret.
2. After the fe dev->main promotion carrying fe#9388, set fe `DEFAULT_RUNNER=trenchers-arm64-k8s`.
3. ~~From 1 November, set the Actions budget to $0 with stop.~~ Superseded 2026-10-21: image builds and deploys stay
   hosted by decision (below), and larger runners (`linux-arm64-16core`) plus Blacksmith are billed outside the included
   minutes. A $0 stop budget would block builds and deploys. Size the budget to builds + deploys instead.
4. Delete larger runner id 1 (`linux-arm64-8core`). Keep `linux-arm64-16core`: `BUILD_RUNNER_ARM` uses it.

**Decision 2026-10-21 (Anand): image builds and deploys stay on GitHub-hosted runners.** CI, Task CI and small checks
run on ARC. `BUILD_RUNNER_ARM=linux-arm64-16core`, `BUILD_RUNNER_AMD64=blacksmith-16vcpu-ubuntu-2404`,
`DEPLOY_RUNNER=ubuntu-24.04-arm` are permanent, not interim. Reason: the heavy pool is full with CI (11 nodes, regional
cores quota 64/65), so builds and deploys would queue behind CI.

## Credit budget cut (2026-10-29)

Anand: the prakhar sub has ~$318 credit left and it must last 30 days (≤ ~$10/day; was ~$63/day).
- `runners` pool autoscaler max 11 -> 2; scale set `maxRunners` 11 -> 2 (`MAX_NODES` default now 2). At most 2 heavy jobs run at once.
- **Deleted** VMs `trenchers-deploy-1` (D8ps_v6) and `trenchers-ops-1` (+ disks, NICs, IPs, NSGs). Mistake: ops-1 was the live
  `trenchers-arm64-ops` runner (idl-canary, ghcr-retention, staging-soak-gate, lab-soak-check). Fix = repo var
  `OPS_RUNNER=ubuntu-24.04-arm` on solana-terminal (jobs take kubeconfigs from secrets; no cluster API IP allow-lists).
  deploy-1 was unused (`DEPLOY_RUNNER`/`BUILD_RUNNER_ARM` already GitHub-hosted).
- Light set moved to spot pool `lightspot` (D2ps_v6 Spot, min=max=1); old `light` pool set min 0 so it scales to 0 (delete it later).
- Heavy pool still on-demand: `lowPriorityCores` quota is 3 and the Quota API throttles. Raise it in the portal to >= 10, then add
  `runnerspot` (E4ps_v6 Spot, 0..2, label pool=runners, taint ci=runner) and point `scale-set-values.yaml` at it with the spot toleration.
