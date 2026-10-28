# 10 — Supply chain and CI/CD

Sources: `_work/supply-chain.md` (IAM-/SCM-), `_work/frontend.md` (FE-013, FE-019), `_work/research.md` §0/§9,
GitHub REST (GET only: org, repos, rulesets, environments, secret *names*, runners, Dependabot alerts),
`git log/show/cat-file`, OSV `querybatch` over `Cargo.lock`, `pnpm audit --prod --json` (read-only) in the
frontend and ops snapshots, `kubectl get clusterrolebinding`, `az role assignment list`. No tool that writes to a
repository or installs dependencies was run; `cargo audit`/`cargo deny` were not available and were not installed.

## 1. Pipeline map (as verified)

| Stage | solana-terminal | trenchers_fe | trenchers-ops |
|---|---|---|---|
| Branch flow | PR → `dev` → promotion PR → `main`; rulesets `protect-main`/`protect-dev` (1 approval, code-owner review, required checks `flow-guard` + `gate-check`, 2 permanent bypass actors, `enforce_admins:false`) | ruleset `protect-dev-main-prod` (1 approval, single code owner, **no required status checks**, stale reviews not dismissed, 5 bypass actors) | **`main` unprotected** (404 on protection, no rulesets, no environments) |
| Build | `build-images.yml` → GHCR `:sha` + `:latest`; `provenance: false`; build job has no environment → dispatchable from any branch with `packages: write` | Vercel Git integration + `vercel-deploy.yml` (team `VERCEL_TOKEN`, push to main/dev) | `deploy.yml` on push to main → docker build → scp/ssh writes `/opt/ops/.env` with ~58 secrets |
| Deploy | `deploy-frankfurt.yml` **`workflow_dispatch` only**, jobs bound to Environment `production` (branch policy `main`, **no required reviewers**); SA `gh-deploy-prod` = **cluster-admin**; `kubectl set image`; migration guard; image existence check | production on push to `main` (any merged PR) | SSH to the ops VM as root-equivalent |
| Secrets | SOPS (Azure Key Vault RSA keys `sops-prod`/`sops-stag`) → `secrets.enc.yaml` → `kubectl apply` by CI/operator | Vercel dashboard env (not in repo) | repo-level GitHub secrets → `.env` on VM |
| Review gates | Greptile gate (advisory, not required on main), Claude review (fe autofix), CodeQL **disabled**, secret scanning / push protection **disabled** on all repos | same | none |
| Runners | ARC pods `trenchers-arm64-k8s` (ephemeral, privileged dind) for PR CI; persistent VMs `trenchers-ops-1`/`trenchers-deploy-1` for ops/deploy jobs; runner group not restricted to workflows | GitHub-hosted + ARC | GitHub-hosted |

## 2. Findings (summary; full entries in `05-FINDINGS-REGISTER.md`)

### 2.1 Identity and secrets (IAM-)
| ID | Sev | Finding |
|---|---|---|
| IAM-001 | High | Repo-level Actions secrets readable by **any pushed branch** (rulesets protect only main/dev): `KUBECONFIG_FRANKFURT` (old admin cert, 06-16), `KUBECONFIG_STAGING/TESTING`, `AZURE_SOPS_CLIENT_ID/SECRET/TENANT_ID` (= SP `trenchers-cli`, Contributor sub-wide + Key Vault Crypto Officer), `CLOUDFLARE_API_TOKEN`, `GRAFANA_ADMIN_PASSWORD`; fe: `VERCEL_TOKEN`, `CLAUDE_CODE_OAUTH_TOKEN`, `LINEAR_API_KEY`; ops: ~58 incl. `KUBECONFIG_B64`, `AZURE_CLIENT_SECRET`, `SECRETS_MASTER_KEY`, `OPS_MCP_PLATFORM_DB_URL_PRODUCTION`, `EC2_SSH_KEY`. The phase-3 cleanup documented in `architect/ci-deploy-environments.md` was never completed. |
| IAM-002 | High | GitHub org: `two_factor_requirement_enabled: false`; secret scanning, push protection and code security disabled on all three repos; `allowed_actions: all`, `sha_pinning_required: false`; members can create repos. |
| IAM-003 | High (Critical if unrotated) | `.env.frankfurt` with live prod secrets remains in history (`56ba75b9d`, reachable from many branches); only three of ~16 leaked keys show rotation evidence. |
| IAM-004 | High | = K8S-001 (shared Secret into public pods). |
| IAM-005 | Medium | Operator workstation credential sprawl (plaintext tokens in `~/.bashrc`, cluster-admin kubeconfig, AWS, SSH keys, org-owner `gh` token, Docker config 0644). |
| IAM-006 | Medium | One over-privileged shared SP (`trenchers-cli`) used by CI, laptop and CLI; no rotation since June for kubeconfigs, CF token, SOPS SP; standing third-party credentials with no owner/rotation record. |
| IAM-007 | Low | Other history artefacts: `.envrc.local` (April keys), fe `.env.production` (VITE_ values), `dump.rdb` (one rate-limit key with a user UUID), committed `image_cache` blobs; no keypair arrays or token patterns in current trees. |

### 2.2 CI/CD and build (SCM-)
| ID | Sev | Finding |
|---|---|---|
| SCM-001 | High | ops control plane: `main` unprotected; push = production deploy with every secret written to the VM. |
| SCM-002 | Medium | st prod deploy: main-only Environment is sound, but no required reviewers; `build` job runs from any branch with `packages: write` (can overwrite tags in the prod registry namespace); SA cluster-admin; 1 approval + bypass actors; Greptile not required. |
| SCM-003 | Medium | fe: no required status checks, stale approvals survive new pushes, single code owner, 5 bypass actors, repo-level team Vercel token; `main` merge = production frontend for a wallet-connected app. |
| SCM-004 | Low | Script injection: `promotion-guard.yml` interpolates `github.head_ref` into `run:` (ARC runner, no secrets). All other `github.event.*` uses go through `env:` (verified). |
| SCM-005 | Medium | Mutable action tags in secret-bearing jobs, notably `appleboy/ssh-action@v1.2.0` and `scp-action@v0.1.7` in the ops deploy (holds the SSH key and all secrets); st deploy workflows are correctly SHA-pinned. |
| SCM-006 | Medium | No image signing, attestation or SBOM (`provenance: false`); `:latest` pushed; no admission verification; GHCR visibility unverifiable (403). Prod references immutable `:sha` tags (good). |
| SCM-007 | Medium | Dockerfiles: tag-only bases (`rust:slim-bookworm`, `debian:bookworm-slim`, `node:22-slim`, `python:3.11-slim`), no `USER`, unpinned `cargo-chef`, `curl` in runtime, admin binaries shipped in the st-api image; ops image runs `prisma migrate deploy && next start` as root with devDeps. |
| SCM-008 | Medium | Rust advisories (OSV, 61 ids over 976 crates): `jsonwebtoken 9.3.1` (CVE-2026-25537; not exploitable without a signing key), `rustls 0.23.40` (4 advisories, fix 0.23.46), `rustls-webpki`, `h2 0.4.14` (DoS, fix 0.4.16; outbound tonic), `quinn-proto` (likely not compiled), `zstd` memory-safety (tonic decompression of provider data), `tokio 1.52.3` (AsyncFd), unmaintained `bincode 1.3.3` (direct dep), `ed25519-dalek 1.0.1`/`curve25519-dalek 3.2.0` via solana-sdk. **`[profile.release]` has `overflow-checks` off and `panic=unwind`** on a money-handling codebase. The `cargo-audit` job exists but has no schedule trigger. 93 open Dependabot alerts. |
| SCM-009 | High (plausible) | ops: Next.js 16.2.9 / next-auth beta.31 / sharp 0.34.5 with 8 critical advisories; no Dependabot; image optimizer unauthenticated. |
| SCM-010 | Medium | st-support (internet-open) and st-ai: `certifi` critical (compromised roots), PyJWT critical/high in st-support (indirect via `mcp`), `urllib3` high, `pydantic-ai` high; Dependabot PRs open since 09-30. |
| SCM-011 / FE-013 | Low / Medium | fe `pnpm audit --prod`: 2 critical (dompurify via posthog-js, shell-quote), 21 high (mostly Node-only transitive; `bigint-buffer` via spl-token is browser-reachable); `vercel.json` runs the audit with `|| true` so it never gates; two overrides pin below fixed versions. No known-compromised chalk/debug/web3.js versions present. |
| SCM-012 | Low | Defender posture: secure score 5/25, 774 findings; no review cadence; staging cluster plan Free. |
| SCM-013 | Low | CodeQL absent; Greptile gate safe (`pull_request_target` with base checkout, no credentials) but not required. |
| SCM-014 | Low | `idl-canary` live job references five secrets that do not exist (canary pages nowhere); persistent ops runner accepts jobs from any branch and holds `KUBECONFIG_TESTING`. |
| SCM-015 | Low | `ghcr-retention` protects in-use tags from the **testing** cluster only; prod rollback targets older than 40 builds can be deleted. |
| SCM-016 | Info | fe `claude-review-autofix`: well constrained (bot-review trigger only, same-repo, SHA-pinned, allow-listed tools, protected paths, `--ignore-scripts`); residual prompt-injection path is bounded by those controls; `vitest` executes PR code with `CLAUDE_CODE_OAUTH_TOKEN` in env. |
| SCM-017 | Low | Unchecksummed `sops` binary download in the cluster-admin deploy job; unpinned `cargo install cargo-audit`. |
| FE-019 | Low | fe `ci.yml` actions by tag; team-scoped Vercel token can mint production deployments. |

### 2.3 Rejected hypotheses (verified)
- Prod does **not** auto-deploy on merge (`workflow_dispatch` only; Environment `production` restricted to `main`).
- Staging deploy identity is namespace-scoped `edit`, not cluster-admin; a ValidatingAdmissionPolicy guards staging pods.
- No `pull_request_target` workflow executes PR-head code; fork PRs impossible (private repos, forking disabled).
- No secrets in `run:` interpolation or logs beyond SCM-004; kubeconfigs written under `umask 077` to `$RUNNER_TEMP`; SOPS output shredded.
- No build-time secrets in Dockerfiles; `.dockerignore` excludes `.env*`.
- No committed Solana keypair arrays, provider tokens or credentialed URLs in the current trees.
- SOPS uses Key Vault keys only (no age keys); Key Vault RBAC with audit.
- PyJWT in st-ai is on the fixed 2.14.0 and uses HS256 decode only.

## 3. Dependency scan record

| Scope | Tool / source | Freshness | Result | Omitted |
|---|---|---|---|---|
| `solana-terminal/Cargo.lock` (1,009 packages) | OSV `querybatch` (crates.io) via `python3 -I` script + RustSec pages fetched 2026-10-27 | live | 61 advisory ids; reachability triage in SCM-008 | `cargo tree` feature reachability (not run), `cargo audit` (not installed) |
| `trenchers_fe/pnpm-lock.yaml` (1,190 deps) | `pnpm audit --prod --json --ignore-registry-errors` | live | critical 2, high 21, moderate 19, low 5 | OSV second source |
| `trenchers-ops/pnpm-lock.yaml` (399 deps) | same | live | critical 8, high 25, moderate 20, low 1 | — |
| `st-support`, `st-ai` `uv.lock` | GitHub Dependabot alerts (GET) | as of 10-27 | certifi critical, PyJWT critical (st-support), urllib3/pydantic-ai high | pip-audit not run |
| Container images | Defender for Containers (ops MCP) | 10-27 | 774 findings, 204 High (pcre2, zlib, glibc, pyjwt, krb5, otel) | Trivy/Grype not available |
| GitHub Actions | manual review of all 32 workflows | — | SCM-004/005/014/017 | — |

A scanner result is a lead, not a confirmed vulnerability: every item above is annotated with reachability in
`_work/supply-chain.md` and `_work/frontend.md`.

## 4. Remediation direction (ordered; details in 12)

1. **Stop the bleeding on identities**: enforce org 2FA; enable secret scanning + push protection; delete repo-level cloud/cluster secrets and move the SOPS identity to an Environment (or OIDC federation); revoke/rotate the old admin kubeconfig cert and the `trenchers-cli` SP secret; protect ops `main` and give its deploy an Environment with reviewers.
2. **Rotate and purge**: rotate every key in the June `.env.frankfurt` without rotation evidence (treasury/keystore via the vault-rotation runbook; JWT forces re-login), then purge history with `git filter-repo` and re-clone.
3. **Harden the deploy path**: required reviewers on `production`; namespaced deployer role instead of cluster-admin; short-lived tokens; `if: github.ref == 'refs/heads/main'` on the build job or a separate registry namespace for non-main builds; cosign keyless signing + admission verification; SBOM.
4. **Make gates real**: required status checks on fe main/dev (ci, greptile), dismiss stale reviews, second code owner; scheduled `cargo audit`/`cargo deny` and `pnpm audit` as required checks with allow-lists; CodeQL default setup; SHA-pin all actions and enable `sha_pinning_required`; Dependabot for ops.
5. **Patch**: ops Next.js ≥ 16.4.1 / sharp ≥ 0.35.5 / next-auth stable; `rustls`, `h2`, `tokio`, `zstd`, `jsonwebtoken 10`; st-support/st-ai `certifi`, `PyJWT`, `urllib3`, `pydantic-ai`; fe `posthog-js`, overrides to fixed versions; set `overflow-checks = true` in release for money crates.
6. **Images**: digest-pinned bases via Dependabot docker ecosystem, `USER 65534`, distroless runtime, drop admin binaries from the api image, fix `ghcr-retention` to protect prod tags.
