# TrenchersAI Security Audit — 2026-10-27 (read-only)

**Status:** COMPLETE — 2026-10-27T16:20Z (audit window 14:24Z–16:20Z). Verification record in §7.

## 1. What this is

A comprehensive, evidence-backed, **strictly read-only** security assessment of the TrenchersAI platform
(`solana-terminal` Rust backend on AKS behind Cloudflare, `trenchers_fe` React SPA on Vercel, the
`trenchers-ops` control plane, and the supporting data/observability infrastructure), triggered by the
2026-10-27 bot-driven candle-request flood that OOM-looped `st-indexerd` (Linear TRE-8292).

It was conducted by an orchestrating session plus ten specialist agents (auth/API, DoS, data layer,
trading/custody, frontend, supply chain/CI, Kubernetes/cloud, observability/incident, input validation,
external research). Raw agent output lives in `_work/`; curated deliverables are the numbered files below.

## 2. Read-only guarantees

- No application source, configuration, manifest, workflow, lockfile, migration or infrastructure definition
  was created, modified, formatted or deleted. The only writes are inside `architect/security-audit/`.
- No commits, branches, PRs, deployments, pod restarts, scaling, secret rotation, Cloudflare rule changes,
  DNS changes or data-store writes were performed. No `kubectl` verb other than `get/describe/logs/auth can-i`
  was used; no `az` verb other than `list/show`; Cloudflare API was used with GET (and the read-only GraphQL
  analytics endpoint) only; ops-MCP tools used were read-only by server contract.
- No attack payloads, load, fuzzing, scanning or authenticated requests were sent to any environment.
  A handful of plain unauthenticated GET/HEAD requests to documented public endpoints were made to confirm
  exposure; each is logged in `15-VALIDATION-AND-COVERAGE.md`.
- Code was analysed from immutable `git archive` exports of `origin/main` placed in the session scratchpad,
  not from the (dirty, stale) local checkouts. Dependency analysis used lockfile parsing + the OSV API and
  `pnpm audit` in read-only mode; no tool that writes to the repositories was run (`cargo audit`/`cargo deny`
  were not installed and were not installed by the audit).
- Secrets: no secret values appear in any audit file. Secrets are referenced by location, key name and
  (at most) a redacted fingerprint.

## 3. Scope and baseline

| Item | Value |
|---|---|
| Audit window (UTC) | 2026-10-27T14:23:59Z → 16:20Z |
| Workspace | `/home/anand/TrenchersAI` |
| `solana-terminal` audited commit | `894447ef35941b1fc74eb57462feb570ea523efc` (origin/main at audit start, "Merge PR #4051", 2026-10-27 13:05Z). `origin/main` advanced to `5fd92a97d` at ~15:03Z (PRs #4048/#4053/#4054/#4056/#4058) and production was redeployed to it after the snapshot; not audited |
| `solana-terminal` deployed prod image | `8cd98cfdbb5786bc3f4da1d14ca6d4dc78c29e4b` at inspection time (= audited main minus one rustfmt-only commit; all 12 `st-*` prod Deployments except `st-labd` @ `296fd725b`); at 16:15Z the cluster showed `5fd92a97d` |
| `solana-terminal` local checkout | branch `main` @ `fe287fe63` (stale, 2026-09-01) with **20 pre-existing dirty paths** (untouched) |
| `trenchers_fe` audited commit | `96fd1238aa2adf178e0f6f97830ef71c96784e9b` (origin/main, "Merge PR #10160", 2026-10-26 20:18Z) |
| `trenchers_fe` local checkout | branch `main` @ `456f26383` (stale, 2026-09-17) with **705 pre-existing staged changes** (untouched) |
| `trenchers-ops` audited commit | `c97869e2262d1292d25229a3eed28aece9666088` (main, clean) |
| Remote heads at start | st main `894447ef3`, st dev `72dc5cd6f`; fe main `96fd1238a`, fe dev `76d6719c0` (verified with `git ls-remote`) |
| Production environment | AKS `franktrench-production` (germanywestcentral), ns `trenchers`; Cloudflare zone `trenchers.ai` (Pro); Vercel (`beta.trenchers.ai`, apex marketing site); Supabase project `bynujapzlohulagszxoe` |
| Staging environment | same AKS cluster, ns `staging` (`*-dev.trenchers.ai` hosts); testing cluster `trenchers-testing` (`t-*` hosts) — in scope for exposure analysis only |

## 4. Access actually available (read-only)

| System | Access | Notes |
|---|---|---|
| Both app repos + ops repo | local git history + `git archive` snapshots | full |
| AKS prod cluster | `kubectl` context `franktrench-production-admin` (local cluster-admin credential) — used read-only | full read |
| Azure subscription | `az` CLI logged in (subscription owner account) — list/show only | partial (role assignments, AKS/VMSS/NSG config) |
| Cloudflare zone | API token `CF_API_TOKEN` (zone read, DNS read, rulesets read, GraphQL analytics) | Bot Management, DDoS override and API Shield endpoints returned auth errors → **unverified** |
| Supabase (prod Postgres) | Supabase MCP (advisors, catalog) | read-only |
| Prometheus / Loki / alerts / k8s | `trenchers-ops` MCP read-only tools | the `trenchers-ops-ro` server failed auth; the full-scope server was used with read-only tools only |
| Linear | MCP read (TRE-8292 post-mortem) | read |
| Vercel project settings, GitHub org settings, Privy dashboard, Helius dashboard, Azure Entra/PIM, Cloudflare dashboard-only settings (Super Bot Fight Mode) | **not accessible** | recorded as Unknown where relevant |

## 5. Evidence standard

Every finding carries: ID, class (`CONFIRMED-VULN`, `CONFIRMED-MISCONFIG`, `PLAUSIBLE-NEEDS-VALIDATION`,
`DEFENSE-IN-DEPTH`, `REJECTED`), severity (Critical/High/Medium/Low/Informational — definitions in
`05-FINDINGS-REGISTER.md`), confidence (High/Medium/Low), affected component, `path:line` evidence from the
audited commit (and live object names for cluster/edge evidence), the missing security property, an attack
scenario with prerequisites, impact, exploitability conditions, what was safely validated, existing
controls, remediation direction (not implemented), a regression test / verification procedure, references,
and related findings. Severity is kept separate from confidence. Findings with the same root cause are
deduplicated and cross-referenced.

## 6. Navigation

| File | Content |
|---|---|
| `01-EXECUTIVE-SUMMARY.md` | plain-English posture, top risks, immediate priorities, verified vs unknown |
| `02-ARCHITECTURE-AND-TRUST-BOUNDARIES.md` | reconstructed architecture, data flows, trust boundaries, Mermaid diagram |
| `03-ATTACK-SURFACE-INVENTORY.md` | hosts, routes, WS, data stores, privileged interfaces with verification status |
| `04-THREAT-MODEL.md` | attacker profiles, assets, threats, attack paths, preconditions, controls |
| `05-FINDINGS-REGISTER.md` | the complete deduplicated register (all IDs) |
| `06-DOS-DDOS-AND-RESOURCE-EXHAUSTION.md` | incident case study + every availability risk + layered mitigations |
| `07-APPLICATION-AND-API-SECURITY.md` | auth, authz, injection, validation, WebSockets, trading |
| `08-CLOUDFLARE-AND-EDGE-SECURITY.md` | inspected edge configuration, gaps, plan constraints, recommendations |
| `09-INFRASTRUCTURE-AND-DATA-SECURITY.md` | Redis, databases, Kubernetes, cloud IAM, network, secrets, lateral movement |
| `10-SUPPLY-CHAIN-AND-CICD.md` | dependencies, secrets in history, pipelines, artifacts, identities |
| `11-SECURITY-OBSERVABILITY-AND-INCIDENT-RESPONSE.md` | detection gaps, incident timeline, IR improvements |
| `12-REMEDIATION-ROADMAP.md` | P0–P3 tasks with acceptance criteria and verification |
| `13-SECURITY-CONTROL-MATRIX.md` | domain × expected control × evidence × state |
| `14-RESEARCH-AND-REFERENCES.md` | source register with dates and how each source was used |
| `15-VALIDATION-AND-COVERAGE.md` | what was inspected, tools/commands, skipped operations, gaps |
| `16-ATTACK-PATHS-AND-ABUSE-CASES.md` | evidence-backed attack chains (confirmed vs hypothetical) |
| `evidence/` | raw read-only captures (Cloudflare rulesets/analytics, k8s inventories, advisor output) |
| `_work/` | specialist agent working files (superset of detail; curated into the numbered docs) |

## 7. Final verification record (2026-10-27T16:15Z)

| Check | Result |
|---|---|
| Repository HEADs unchanged | `solana-terminal` HEAD `fe287fe63` (as at start), `trenchers_fe` HEAD `456f26383`, `trenchers-ops` HEAD `c97869e22` — all identical to the recorded values |
| Pre-existing working-tree changes untouched | `solana-terminal` 20 dirty paths (20 at start), `trenchers_fe` 705 staged changes (705 at start), `trenchers-ops` clean — counts unchanged; no file under either tree was modified |
| Files created or modified outside `architect/security-audit/` since 14:23Z | none under `/home/anand/TrenchersAI` (find by mtime, excluding `.git`, `node_modules`, `target`); scratchpad snapshots live in the session scratchpad only |
| Remote-tracking refs | `refs/remotes/origin/main` in `solana-terminal` was fast-forwarded to `5fd92a97d` by a `git fetch -q origin main` at 15:23:26Z (reflog). This updated only the remote-tracking ref and `FETCH_HEAD`, not the working tree or local branches. The audit lead did not run it; the agent brief forbade fetches; attribution could not be established (another session or tooling on this machine may have run it). Recorded for transparency |
| Production writes, deployments, restarts, scaling, rule changes by the audit | none (only read verbs were used; see `15 §4–6`). A production deploy to `5fd92a97d` occurred during the window and was performed by the team's CI, not by the audit |
| Secret redaction | pattern scan of the audit directory found only the deliberately redacted placeholder `postgres://postgres:<redacted>@…`; no token/key/JWT/private-key patterns; fingerprints are 6-char SHA-256 prefixes only |
| Finding-ID consistency | every ID referenced in the numbered documents exists in `05-FINDINGS-REGISTER.md`; 134 canonical rows + 27 merged rows = 161 ID rows |
| Deliverables present | 00–16 (17 files) plus `evidence/` and `_work/` |
| Steps that could not be completed | hash comparison of leaked vs live secret values (refused by the harness; owner-run test in `15 §7`); reading Cloudflare bot/DDoS/notification settings, Azure MFA/PIM, Privy/Chatwoot/Vercel/Helius dashboards, GHCR visibility (no access); the attack-path document is written as a finding-linked risk-chain register rather than step narratives (see its scope note) |

## 8. Limitations (summary)

- Static analysis and configuration inspection only; nothing was exploited, so "confirmed" means the
  vulnerable code/config path was verified by reading, not by execution, unless stated otherwise.
- Live state was sampled on 2026-10-27; Cloudflare rules and cluster objects change frequently (several
  rules were added that day).
- Cloudflare dashboard-only features (Super Bot Fight Mode state, DDoS sensitivity overrides) and several
  third-party consoles (Vercel, Privy, Helius, GitHub org settings, Azure Entra) could not be inspected.
- Absence of evidence is reported as "Unknown", never as "secure".

## 9. Extension: 2026-10-28 gap analysis

`17-GAP-ANALYSIS-2026-10-28.md` adds **55 findings** in domains the original audit did not cover. The register now
holds **189** canonical findings. The domains are:
- adversarial on-chain trading (`CHN-`);
- AI coding agents and operator tooling (`AGT-`);
- governance (`GOV-`);
- external surface, privacy and vendor continuity (`EXT-`, `PRV-`, `VND-`);
- lessons from the 10-28 edge incident (`CF-014/015`, `FE-021/022`, `DOS-016`).

It also **withdraws `08` E3** (per-IP `/terminal/*` limit) and updates the live edge state. Working files are
`_work/gap-*.md`, under the same read-only rules.
