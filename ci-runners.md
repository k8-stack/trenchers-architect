# CI runners — self-hosted GitHub Actions (trenchers-ci pools)

> **Superseded 2026-10-21** for the PR/CI pool by [ci-runners-arc.md](ci-runners-arc.md) (autoscaling ARC on AKS). trenchers-ci-1..6 are deleted; deploy-1 and ops-1 below are still live.

Runbook + record for the **self-hosted GitHub Actions runners** that replace
GitHub-hosted minutes for `solana-terminal` and `trenchers_fe`. Started
2026-10-20. Companion PRs: `solana-terminal#3703`, `trenchers_fe#9317`.
Setup script: [`ci-runner-setup.sh`](ci-runner-setup.sh) (§6).

> **Status (2026-10-20): 5 runner VMs live, PRs open, not merged.**
> Until the PRs merge and the repo variables in §5 are deleted, team CI still
> runs on GitHub-hosted runners and still bills. All VMs are **on-demand**
> (~$26/day) because the spot quota request is blocked (§7).

---

## TL;DR

- **Why:** GitHub Actions minutes are billed through the main Azure subscription
  and were the single largest Azure line item: **~$79/day** (12–18 Oct average),
  **~$1,073 for 1–20 Oct** (solana-terminal $1,014, trenchers_fe $56, rest ~$3).
  September also billed ~$990 of Copilot + GHAS (Code/Secret Scanning, Code
  Quality) on the same meter.
- **What:** five ARM64 VMs in **Prakhar's subscription** (not the prod one), **one
  runner per VM**, in three pools split by what the jobs may hold (§0).
- **Cost:** on-demand ≈ **$26/day ≈ $790/mo** (3 × $5.28 + $8.04 + $2.01 per day);
  spot ≈ $5/day once quota exists.
- **Isolation:** one job per machine (as on GitHub-hosted), no inbound ports, no
  prod credentials on the PR pool, a job hook that wipes credentials and the
  runner's `/tmp` files before and after every job.
- **History:** started as one D16 with 4 runners sharing it (§2). Greptile
  review (5 × P1) showed shared-machine problems that one-runner-per-VM removes
  at the same cost, so it was replaced the same day.

---

## 0. Pools snapshot (2026-10-20 — live)

| VM | Size | Label (pool) | Jobs | Secrets on box during job |
|---|---|---|---|---|
| `trenchers-ci-4..6` | E4ps_v6 (4 vCPU / 32 GB) | `trenchers-arm64` | PR/CI: `CI_RUNNER`, `DEFAULT_RUNNER` | none beyond `GITHUB_TOKEN` |
| `trenchers-deploy-1` | D8ps_v6 (8 vCPU / 32 GB) | `trenchers-arm64-deploy` | image builds + deploys: `BUILD_RUNNER_ARM`, `DEPLOY_RUNNER` (`workflow_dispatch`/push only) | GHCR, cluster |
| `trenchers-ops-1` | D2ps_v6 (2 vCPU / 8 GB) | `trenchers-arm64-ops` | `OPS_RUNNER`: drift check, soaks, lab soak, `ghcr-retention`, `idl-canary` | cluster, RPC, Slack |

Common to all:

| Field | Value |
|---|---|
| Image | Canonical Ubuntu 24.04 LTS arm64 |
| Disk | 128 GB `StandardSSD_LRS` OS disk (Dpsv6 has no local disk) |
| Priority | **Regular (on-demand)** — spot pending quota |
| Subscription | `22464ed9-17a2-4424-b595-cb7c9a27dfef` (Prakhar, sponsored) — tenant `860ea141…` |
| Credentials | SP `claude-admin-sp` (Owner on that subscription), `~/azure_access_prakhar`, CLI profile `~/.azure-prakhar` |
| Region / RG | UAE North / `trenchers-ci`, VNet `trenchers-ci-arm64VNET` (kept from the first VM) |
| Network | Standard public IP per VM for egress, **NSG rule NONE (no inbound)**; admin via `az vm run-command` only |
| Runner | `/opt/actions-runner`, service `actions.runner.TrenchersAI.<vm>.service`, user `runner` (docker group, passwordless sudo) |
| Job hook | `/opt/runner-hooks/job-cleanup.sh` via `ACTIONS_RUNNER_HOOK_JOB_STARTED/COMPLETED` in `.env` |

**Trust rule:** a job may use a self-hosted pool only if it runs no PR-controlled
code (deploy, ops) or holds nothing beyond a read-only token (PR pool). Jobs that
run PR code **and** hold credentials or a write token stay on fresh GitHub-hosted
runners: `greptile-gate` (checks: write), `main-flow-guard sync-dev`
(contents/issues: write), `k8s-drift-check drift` on pull_request,
`wallet-tracker-ops` / `wallet-tracker-parity` (st#3716 for the first two).
`BUILD_RUNNER_AMD64` stays on Blacksmith. Repo default `GITHUB_TOKEN` is `read`.

**Cut-over (2026-10-20, after st#3703 / fe#9317 merged):** repo variables
`CI_RUNNER=trenchers-arm64`, `BUILD_RUNNER_ARM=trenchers-arm64-deploy` (set, not
deleted, so `main`'s older workflows also use the pools until dev is promoted).

---

## 1. What changed in the repos

| Item | Before | After |
|---|---|---|
| `runs-on` | Hard-coded hosted labels + `vars.*` with hosted fallbacks | `${{ vars.X || '<pool>' }}`; rollback = set the variable |
| `ci.yml` | Main-gate 8-core vs 2-vCPU expression | `${{ vars.CI_RUNNER || 'trenchers-arm64' }}`; **nothing else changes** (services keep fixed ports) |
| alert-rules | promtool/amtool `linux-amd64` into `/usr/local/bin` | archive + sha256 by `runner.arch` (arm64 pins from upstream `sha256sums.txt`), into `$RUNNER_TEMP/bin` |
| ghcr-retention | kubeconfig in `~/.kube/config`, never removed | `$RUNNER_TEMP/kubeconfig-testing`, removed in `if: always()` |
| ghcr-retention, idl-canary | `ubuntu-latest` | ops pool |
| trenchers_fe | 9 × `ubuntu-latest`/`ubuntu-24.04` | `${{ vars.DEFAULT_RUNNER || 'trenchers-arm64' }}` |

### Job cleanup hook (every VM)

Before and after each job, as the runner user, from `/`:
deletes `~/.kube`, `~/.azure`, `~/.config/gh`, `~/.docker/config.json`,
`~/.netrc`, `~/.git-credentials`, `~/.ssh/id_*`, and the runner's files at the
top of `/tmp` and `/var/tmp`. Verified by planting `~/.kube/config` and a `/tmp`
file and running the hook from an unreadable cwd.

Daily cron `/etc/cron.daily/runner-cleanup`: docker images/build cache older
than 48h, work dirs older than 3 days.

---

## 2. Record: the shared-VM iteration and what it taught

First build (same day): one `D16ps_v6` (`trenchers-ci-arm64`) with 4 runners.
Problems found, in order:

1. **`cargo-nextest` install race** — 3 jobs installing into one `~/.cargo/bin`.
2. **Fixed service ports collide** (5432/6379) between concurrent jobs → moved to
   random ports → which broke DB tests: the workflow's `ALTER SYSTEM … ;
   docker restart` gives the container a **new** random port while
   `DATABASE_URL` kept the old one (seen live: env 32836–32838, containers
   32842–32844, 0 client connections → `PoolTimedOut` after 30 s, 50–60 tests per
   shard). Wrong turns on the way: disk IOPS → tmpfs (broke the restart step);
   connection count → 4 threads (no change).
3. **Tests that hard-code Redis `127.0.0.1:6379` or read `REDIS_TEST_URL`**
   silently skip when Redis is on a random port (Greptile P1) — many crates.
4. **Shared `/usr/local/bin`, `/tmp`, persistent `$HOME`** — tools overwritten
   between jobs; `ghcr-retention`'s kubeconfig left for later PR jobs (Greptile
   P1, security).
5. **Single deploy slot** blocked by 2-hour staging soaks (Greptile P2).
6. `shellcheck` missing (hosted image ships it).

One runner per VM removes 1–4 without touching tests or `ci.yml` beyond
`runs-on`, at roughly the same cost (5 small VMs ≈ 1 × D16 + ops/deploy split).
The D16 and its 4 runners were deleted on 2026-10-20.

---

## 2b. 2026-10-20 evening: CI VMs resized D4ps_v6 → E4ps_v6

On the first D4ps_v6 (16 GB) VMs: `lint` OOM-killed (clippy-driver 5.3 GB RSS,
no swap) and took the runner service down with it; after adding 16 GB swap,
`test-build` hit its 75-min timeout with memory pressure (PSI full avg300) 74%
and IO pressure 77% — swap thrash on Standard SSD. `lint` took 18 min vs 5 on
the D16. Fix: 16 GB swap + `Restart=always` on every VM, and the CI pool
replaced by E4ps_v6 (same 4 vCPU, 32 GB) — new VMs added first, old ones
deleted only when idle so no team job was killed.

## 3. Measured job times (shared-VM run `39471004034`, D16)

| Job | Time |
|---|---|
| lint (fmt + clippy + schema-gen) | 5 min |
| safety | <1 min |
| python (st-ai + st-support, 3 DB services) | 5 min |
| test-build (compile + archive) | 8 min |
| test-shard (default + ignored) | 18–19 min |

Per-VM (D4ps_v6) times: to be recorded from the first full run on the new pools.

---

## 4. Test failures that are not the runner

| Test | Evidence |
|---|---|
| `st-indexer counters_reconcile::should_read_watermarks_records_and_cost_from_metadata` | Fails on hosted `linux-arm64-8core` runs too (e.g. `39455893819`) |
| `st-api routes::tracker_strict::should_monitor_answer_the_legacy_token_cards_with_labels` | Fails on hosted `ubuntu-24.04-arm` runs too (e.g. `39457513458`, `39451945913`) |
| `st-api routes::arena_paper_bots::should_bound_current_consent_reads_and_recover_without_cached_identities` | Flaky: 3 s recovery timeout under load; passed on re-run (job `118820987796`) |
| `cargo audit` | Existing RUSTSEC advisories (memmap2, rand 0.7, event-listener, yanked spin); nightly/manual only |
| `kubectl diff` (cluster drift) | Real drift in 11 manifests; fails on every PR including `dev` |

---

## 5. Cut-over checklist (on merge)

1. Merge `solana-terminal#3703` and `trenchers_fe#9317`.
2. Delete repo variables `CI_RUNNER=linux-arm64-8core` and
   `BUILD_RUNNER_ARM=linux-arm64-16core` (they override the new defaults).
3. Delete hosted larger runners `linux-arm64-8core`, `linux-arm64-16core`.
4. Enterprise Actions budget **$0, stop usage** — anything still on hosted
   fails instead of billing (wallet-tracker workflows would then need a small
   budget or a decision).
5. Decide GHAS (Code/Secret Scanning, Code Quality ≈ $476/mo in Sept) and
   Copilot (≈ $515/mo in Sept).
6. Watch queue time for a week; PR capacity is 3 concurrent jobs.

**Rollback:** set repo/org variables `CI_RUNNER`, `BUILD_RUNNER_ARM`,
`DEFAULT_RUNNER`, `DEPLOY_RUNNER`, `OPS_RUNNER` back to hosted labels (e.g.
`ubuntu-24.04-arm`). alert-rules picks x64 tools automatically. No revert needed.

---

## 6. Setup script

```
ci-runner-setup.sh quota                         # spot vCPU quota request
ci-runner-setup.sh vm trenchers-ci-4 Standard_D4ps_v6 trenchers-arm64
PRIORITY=spot ci-runner-setup.sh vm ...          # spot
```

Cloud-init installs the package set (incl. shellcheck, postgresql-client, yq,
lld…), `gh`, `az`, sudoers, the job hook, the cleanup cron, and registers one
runner with a 1-hour org registration token fetched via
`gh api -X POST orgs/TrenchersAI/actions/runners/registration-token`
(`k8-stack` is org admin). Create VMs **one at a time**: parallel creates in the
same RG hit `ConflictingConcurrentWriteNotAllowed` on the shared VNet.

To retire a VM: `gh api -X DELETE orgs/TrenchersAI/actions/runners/<id>`, then
delete the VM, its OS disk, NIC, public IP and NSG.

---

## 7. Open items

- **Spot quota:** `lowPriorityCores` in UAE North is **3**. The Quota API
  answered `RequestThrottled … retry after 3600 seconds` on every attempt across
  several hours (sponsored subscription). Raise it in the portal: Quotas →
  Compute → UAE North → "Total Regional Low-priority vCPUs" → 64. Then rebuild
  each VM with `PRIORITY=spot`.
- **Root on runners:** the runner user has passwordless sudo (workflows need it).
  A job could leave something behind for a later job on the same VM; the hook
  removes credentials, not arbitrary persistence. Full fix is ephemeral runners
  (re-provision per job), not done yet.
- **Prakhar's credit balance** is not readable with the SP (no billing-account
  role); check in the portal.

---

## Glossary

- **Self-hosted runner** — a machine we run that picks up GitHub Actions jobs;
  GitHub does not bill minutes for it.
- **Pool / label** — jobs pick runners by label; each label here is a set of VMs.
- **Spot VM** — Azure spare capacity at ~80% off; can be evicted with ~30 s
  notice. Fine for CI (re-run the job), never for prod.
- **Job hook** — a script the runner executes before/after every job.
- **`PoolTimedOut`** — sqlx gave up waiting 30 s for a DB connection.
