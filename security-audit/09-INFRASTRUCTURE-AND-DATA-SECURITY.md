# 09 — Infrastructure and data security (Kubernetes, cloud IAM, network, Redis, databases, storage, secrets)

Sources: `_work/infra.md` (K8S-/INF-), `_work/data.md` (DB-), `evidence/k8s-*.txt`, live read-only `kubectl`
(`franktrench-production-admin`), `az` list/show, Supabase MCP catalog queries, ops-MCP `defender_security`.
Nothing was connected to, exec'd into, or modified. Full finding bodies are in `05-FINDINGS-REGISTER.md`.

## 1. What the cluster looks like from a lateral-movement standpoint

```
Internet ──► chatwoot-web / st-support-public / glitchtip-web / grafana / staging arena-gateway  (LBs OPEN to 0.0.0.0/0, plain HTTP)
Internet ──► Cloudflare ──► st-api / st-indexerd / st-ws-server / st-mcpd (+staging)            (LBs locked to CF CIDRs, plain HTTP)
testing-cluster VNet 10.60.0.0/16 ◄── full VNet peering ──► prod VNet 10.224.0.0/12 (pod IPs are VNet-routable)

Inside the cluster: networkPolicy = none (AKS engine disabled), 0 NetworkPolicies, no Pod Security labels, no admission policy.
Any pod ──► redis:6379 (NO AUTH; carries botcmd:* live-money streams, leader lease, registry, pub/sub)
Any pod ──► clickhouse:8123/9000/7171 (shared admin-capable user `trenchers`; `st_ai_ro` network ::/0; no backups)
Any pod ──► st-indexerd-tee:50052 (plain gRPC), st-botd:8083, kube API (public FQDN, local admin accounts on), IMDS 169.254.169.254
Any st-* app pod ──► /proc/self/environ = ALL 96 keys of trenchers-secrets (treasury seed, keystore KEK, Privy auth key, JWT secret, DB superuser URL, CH password, blob key)
Staging ns ──► SAME treasury/keystore/Privy/ops-token/Helius values as prod (fingerprint-equal)
```

The consequence is that the security of user funds currently rests on **no single code-execution bug existing in
any of: st-api, st-indexerd, st-ws-server, st-ai, chatwoot (Rails), glitchtip, Grafana, st-support, any staging
service, or any tenant workload in the peered testing cluster**. None of those is hardened (root, writable
rootfs, default capabilities) except st-mcpd, the wallet-tracker family, labd and the canary.

## 2. Findings by area (summary; IDs link to the register)

### 2.1 Secrets distribution and custody keys
| ID | Sev | Finding |
|---|---|---|
| K8S-001 / APP-002 / DB-005 / IAM-004 (one root cause) | **High** | One 96-key Secret `trenchers-secrets` is `envFrom`-mounted into st-api, st-ws-server, st-indexerd, st-botd, st-ai, alt-fleetd, treasury-sweep, st-ai-lab-cycle. The internet-facing WebSocket relay and the market-data indexer carry `TREASURY_MASTER_SEED`, `BOT_KEYSTORE_MASTER_KEY`, `RAKEBACK_PAYOUT_KEYPAIR`, `TREASURY_OPS_PAYER_KEYPAIR`, `PRIVY_APP_SECRET`, `PRIVY_AUTHORIZATION_KEY`, `JWT_SECRET`, `DATABASE_URL`/`MIGRATION_DATABASE_URL` (role `postgres`, BYPASSRLS), `CLICKHOUSE_PASSWORD`, `AZURE_BLOB_KEY`, `OPS_SERVICE_TOKEN`, `ST_INTERNAL_TOKEN`, every LLM/RPC key. st-mcpd, wallet-tracker, labd prove the per-key pattern already works. |
| K8S-002 | **Critical** | Staging `trenchers-secrets` holds the **same values** as prod for the treasury seed, keystore KEK, both payout keypairs, Privy app secret + authorization key, ops service token, Helius, ClickHouse password and all LLM keys (6-char SHA-256 fingerprints equal). Staging runs unreleased code, has five internet-reachable endpoints, is deployed by CI from non-main branches with an `edit`-scoped SA, and has its own `treasury-sweep` CronJob with prod keys. Staging is therefore production for custody. |
| DB-006 | Medium | Bot keystore envelope: per-bot AES-256-GCM DEK wrapped by an env-var KEK (`env:v1`), no AAD binding to bot id, no rotation path; ciphertext + wrapped DEK columns readable by `anon`/`authenticated` (DB-003), `st_support_ro`, `ops_mcp_readonly`. KEK + any DB read = all bot keys offline. |
| IAM-003 | High (Critical if unrotated) | The June-2026 `.env.frankfurt` (commit `56ba75b9d`) containing the same key names is still in git history; rotation is evidenced only for `ANTHROPIC_API_KEY`, `TWITTERAPI_IO_KEY` and the DB URL. Treasury seed, keystore KEK, JWT secret, Privy secret, ClickHouse and Jupiter keys have **no rotation evidence**. (Owner-run hash comparison proposed in `15-VALIDATION-AND-COVERAGE.md`.) |
| K8S-010 | Medium | `chatwoot` namespace secrets include the full-access storage account key for `trenchsharesgwc01` (public marketing media + private chat backups), a prod `ST_INTERNAL_TOKEN`, Anthropic key, Discord/Telegram bot tokens, next to internet-open root pods. |

### 2.2 Network segmentation
| ID | Sev | Finding |
|---|---|---|
| K8S-004 | High | Zero NetworkPolicies; AKS `networkPolicy: none` (Azure CNI, flat VNet). Public root pods, staging and the data tier share one network. |
| INF-002 | Medium | Prod VNet fully peered (both directions, VirtualNetwork access allowed) with the multi-tenant testing-cluster VNet; NSG only has LB allow rules, so default VNet-inbound admits peered traffic to prod pod IPs. Internal LBs `redis-seed-ingress` and `st-indexerd-tee` have no source ranges. |
| K8S-008 / CF-005 | Medium | Five LBs open to the internet on plain HTTP bypassing Cloudflare: Grafana, GlitchTip, chatwoot-web, `st-support-public` (direct `GET /openapi.json` and `/metrics` returned 200; exposes an `/internal/*` API behind a single header token with no throttling), staging `arena-gateway-public`. |
| INF-007 | Low | IMDS not blocked from pods; kubelet managed identity has Monitoring Contributor on the prod resource group (SSRF/RCE → disable alert rules and action groups = blind the pager). |
| CF-001 / INF-005 | High / Medium | Plaintext CF→origin leg for every API/WS/ops host (`ssl=flexible`); bearer tokens, cookies, trade payloads and ops MCP tokens cross the public internet unencrypted between Cloudflare and Azure. |

### 2.3 Redis
| ID | Sev | Finding |
|---|---|---|
| DB-001 / K8S-003 | **Critical** (infra) / High (data) — same root cause | Prod and staging Redis run `redis:7-alpine` with **no `requirepass`, no ACL, no TLS**; `REDIS_URL=redis://redis:6379`. Reachable from every pod and the peered testing VNet. Holds `botcmd:{region}` streams, `indexer:leader`, registry snapshot/ledger, `auth:revoked:*`, rate-limit windows, MCP idempotency/step-up keys, live-confirm tokens, all pub/sub fan-out. The ACL hardening branch noted in memory is not on main and not live. |
| DB-002 | High | `botcmd` control frames (`ClosePosition`, `OpenPosition`, `AdjustAllocation`, `SetPositionHold`, `Stop`…) carry **no MAC/signature**; st-botd checks only wire version, a per-bot `seq` fence and an age gate. Anyone who can `XADD` (= anyone in-cluster today) can force-sell a victim's live position or force-buy an attacker-chosen mint. (Trading agent cross-check pending: TRD-*.) |
| DOS-006 | High (plausible) | Redis `ConnectionManager` in st-api, st-ws-server and st-botd has no response timeout; a stalled Redis hangs every request path while permits are held. |
| INF-004 / DB-009 | — | Redis persistence RDB only (`save 900 1`), AOF off; rebuildable by design. |

Redis fail posture (verified): live-confirm and account-deletion limiters fail **closed**; other rate-limit groups fail **open** on error by design; `noeviction` chosen so leader/registry keys are never silently evicted.

### 2.4 PostgreSQL / Supabase
| ID | Sev | Finding |
|---|---|---|
| DB-003 | High | 108 `public` tables have RLS disabled while `anon` and `authenticated` hold full DML (`has_table_privilege('anon','users','select') = true`, `('anon','bots','insert') = true`); default ACLs re-grant on every new table. Tables include `users`, `wallets`/`bots` (key ciphertext + wrapped DEK), `admin_users.totp_secret_encrypted`, `access_logs` (IPs), `fee_ledger`, `runtime_config`, `system_flags`, `_sqlx_migrations`. Exploitable iff the Data API is enabled for `public` (default) **and** the anon key is held: not confirmable read-only; no anon key found in any snapshot. Supabase linter also flags `bot_deployed_sol` SECURITY DEFINER and 25 mutable-search_path functions. |
| DB-004 | Medium | Every backend service connects as `postgres` (BYPASSRLS, table owner, DDL) over `sslmode=require` (no cert verification); migrations run at boot from app pods using `MIGRATION_DATABASE_URL`, which is mounted in all eight workloads. Scoped roles exist (`wt_app` with 5 s statement timeout, `wt_shared_ro`) but the core services do not use them. |
| DB-007 | Medium | `st_support_ro` (internet-facing support agent) and `ops_mcp_readonly` can SELECT all 146 tables including key-material columns; `ops_mcp_readonly` also has `vault` schema usage. |
| DOS-015 | Low | sqlx pools bounded (st-api 18, acquire 5 s) but no client statement timeout; relies on a server-side 120 s role setting. |
| DB-010 | Low (negative) | **No injectable SQL found** across ~1,100 `format!` sites with SQL keywords; request-reachable interpolation is gated by base58/wallet validators; Postgres inputs are bound; LIKE metacharacters escaped. Two hardening gaps: `identity_ch.rs` strips `'` but not `\`; several quoting helpers rely on callers to validate. |

Note: the Supabase MCP is bound to project `izmdbcomwvzkbkydiyxi` (post org-migration of 2026-10-22); earlier notes reference `bynujapzlohulagszxoe` (now read-only). Both report the same 108 tables; the audit treats the new ref as production.

### 2.5 ClickHouse
| ID | Sev | Finding |
|---|---|---|
| DB-008 | Medium | Single shared admin-capable user `trenchers` (`CLICKHOUSE_DEFAULT_ACCESS_MANAGEMENT=1`) used by indexer, api and wallet-ledger; plain HTTP `http://clickhouse:8123`; `st_ai_ro` listens on `::/0`; no NetworkPolicy; container adds `NET_ADMIN`. `system.query_log` holds other services' SQL text. Wallet-tracker tenants are correctly split into per-user SQL users. |
| DOS-004 | High | One single-replica instance, one `<default>` profile shared by the trade-INSERT writer and every reader (56 concurrent queries per user); `st_interactive`/`st_background` profiles are written in the manifest but unused; constraints lack `<min>` so a client may send `max_execution_time=0`. |
| INF-004 / DB-009 | High | **No backups**: the `clickhouse-backup` sidecar declared in `data/clickhouse.yaml` is absent from the live StatefulSet; the `ch-backups` container was last written 2026-10-01; `ClickHouseWalletTrackerBackupNeverSucceeded` and `ClickHouseBackupMetricsTargetDown` have been firing since 10-20/21. The cold tier (`ch-cold`) is the only copy of aged parts, not a backup. Supabase PITR state unverified. |

Verified-good: per-query guards on indexer reads (`max_execution_time=5`, `max_rows_to_read=20M`, `max_bytes_to_read=1GiB`, `max_result_rows=2000`, `max_memory_usage` 2 GB, `cancel_http_readonly_queries_on_client_close=1` per query); `st_ai_ro` is a strict allow-list role with bound constraints (`readonly=2`, 30 s, 4 concurrent); ops MCP read tokens enforce `SET TRANSACTION READ ONLY` + 30 s timeout.

### 2.6 Kubernetes control plane, RBAC, workloads
| ID | Sev | Finding |
|---|---|---|
| K8S-005 | High | CI deploy identity `ci-deployers/gh-deploy-prod` is **cluster-admin** (`auth can-i --list` → `*.* [*]`) with a legacy non-expiring token Secret stored as a GitHub Environment secret. |
| K8S-006 | High | AKS API server is public with **no authorized IP ranges**, `disableLocalAccounts: false`, AAD managed but no admin group / Azure RBAC; the operator laptop's kubeconfig is the cert-based `clusterAdmin` (`system:masters`, not revocable per user, no MFA, no identity in audit). |
| K8S-007 / SCM-007 | Medium | st-api, st-ws-server, st-indexerd, st-botd, st-ai, alt-fleetd, treasury-sweep, Redis, ClickHouse, chatwoot, glitchtip run as **root** with no securityContext, writable rootfs, default caps, SA token auto-mounted; no Dockerfile sets `USER`. ClickHouse adds `IPC_LOCK` + `NET_ADMIN`. |
| K8S-009 | Medium | Grafana and Loki ServiceAccounts hold ClusterRoles with `get/list/watch` on **secrets in every namespace** (dashboard sidecars with `NAMESPACE=ALL`); Grafana is on a public LB and every `@trenchers.ai` Google account is auto-assigned **Admin**. |
| K8S-011 | Medium | No admission control: no Pod Security Admission labels, no Azure Policy add-on, no Kyverno/Gatekeeper; privileged/hostPath/`:latest` pods are not prevented. |
| K8S-012 | Low | Mutable third-party tags (`redis:7-alpine`, `python:3.13-alpine`, `clickhouse-server:24.8.14.39`, `chatwoot:v4.1.0`, `glitchtip:6.2.0`); Defender: 774 findings (204 High), secure score 5/25. |
| INF-003 | Medium | Node images up to 2.5 months old; no Kubernetes upgrade channel; control plane Free tier; PDB/`safe-to-evict: false` on CH/Redis stall automatic node-image upgrades. |
| INF-006 / DOS-009 | Low / Medium | Single-replica indexerd, botd, Redis, ClickHouse; no PDB for indexerd/botd; indexer surge pod may not fit on `dataarm8`; HPA on CPU only. |
| OBS-011 | Medium | No AKS diagnostic settings (kube-audit not exported); Activity Log alerts only for resource health. |

### 2.7 Cloud IAM
| ID | Sev | Finding |
|---|---|---|
| INF-001 | High | Subscription **Owner**: SPs `prakhar-cli-3`, `harsh-cli`, user `github-billing@…onmicrosoft.com` (purpose unknown), external guest `harsh_trenchers.ai#EXT#`; **Contributor** sub-wide: SP `trenchers-cli` (also Key Vault Crypto Officer on both vaults, i.e. can decrypt every SOPS file). Any one SP secret = total control (incl. `az aks command invoke` and `listClusterAdminCredential`). MFA/PIM/Conditional Access could not be read. |
| IAM-006 | Medium | `trenchers-cli` SP used simultaneously by GitHub repo secrets, the operator laptop and the CLI; SP secret valid to 2027-06-07; no rotation since June for kubeconfigs, CF token, SOPS SP. |
| IAM-005 | Medium | Operator workstation holds plaintext `CF_API_TOKEN`, `VERCEL_TOKEN`, `AZURE_CLIENT_SECRET`, `GODADDY_TOKEN` in `~/.bashrc`, cluster-admin kubeconfig, AWS creds, SSH keys to the ops box, GitHub org-owner token; a laptop compromise is a platform compromise. |
| DB-012 | Low | Storage accounts `trenchsharesgwc01` and `trenchersimg` allow public blob access with open network rules (intentional for two containers); share-reward payout trusts the anonymous existence of a public blob. |

### 2.8 Ops control plane (`ops.trenchers.ai`)
| ID | Sev | Finding |
|---|---|---|
| INF-005 | Medium | Token design is strong (CSPRNG, SHA-256 at rest, scopes, revocation verified live by the 401 on the stale read-only token). Gaps: no failed-auth throttling/lockout on `/api/mcp` or the console unlock; tokens default to no expiry; rate-limit keyed by user-chosen label in process memory; `secrets-session` falls back to a literal dev signing key if env is missing; plain-HTTP origin behind flexible SSL; the VM holds both cluster kubeconfigs, the Azure SP, the prod admin token and DB creds. |
| DB-011 | Low | Read-only SQL gate is regex + `SET TRANSACTION READ ONLY` (good); `full` scope runs unrestricted `$executeRawUnsafe`; `platform_api_get/write` accept any path, not just `/admin/*`; env tokens are plaintext lists; secrets master key is scrypt from a passphrase with a static salt. |
| SCM-001 | High | The ops repo `main` has no protection; a push auto-deploys and writes ~58 repo-level secrets (prod kubeconfig, Azure SP secret, `SECRETS_MASTER_KEY`, prod DB URL, CH password) into the VM's `.env`. |
| SCM-009 | High (plausible) | ops runs Next.js 16.2.9 / next-auth 5.0.0-beta.31 / sharp 0.34.5 with 8 critical advisories (image-optimizer RCE, auth fail-open config); `_next/image` is excluded from the auth middleware; reachability unproven (no remote patterns, no `next/og`). |

## 3. Lateral-movement paths (summary; full chains in 16)

1. **Public root pod → Redis → forced bot trades**: RCE in chatwoot/glitchtip/st-support/staging → `redis:6379` (no auth) → `XADD botcmd:*` (unsigned) → st-botd sells/buys on a victim's live bot. Requires one RCE; everything else is verified open.
2. **Public st-* pod → environment → custody**: RCE/SSRF-to-env in st-ws-server or st-indexerd → treasury seed, keystore KEK, Privy authorization key, JWT secret, `postgres` URL → decrypt every bot key, sign for every delegated wallet, forge any session.
3. **Staging → prod custody**: any staging access (CI from a dev branch with `edit` SA, staging RCE) → same treasury/keystore/Privy/ops-token values as prod.
4. **Testing cluster tenant → prod data tier**: peered VNet, no NSG deny, no NetworkPolicy → Redis/ClickHouse/tee directly.
5. **CI → cluster-admin**: compromise of a `main` workflow run or the Environment secret → permanent cluster-admin token → all secrets, `exec` anywhere, privileged pods (no admission control).
6. **Any SP secret → subscription Owner/Contributor** → cluster admin credentials, SOPS decryption, `aks command invoke`.
7. **Grafana/Loki SA → all secrets**: RCE in Grafana (public LB, every Workspace user is Admin) → sidecar SA token → list secrets cluster-wide.

## 4. Verified present (do not re-raise)

- All four prod and four staging application LBs are locked to the 15 Cloudflare IPv4 CIDRs; the NSG mirrors them.
- Redis, ClickHouse and clickhouse-lab have no LoadBalancer; the indexer tee is ClusterIP in prod.
- Default ServiceAccounts in `trenchers`, `staging`, `chatwoot`, `monitoring` have discovery-only rights; `holmes-api` is read-only without secrets.
- No privileged containers, no hostPath volumes in `trenchers`; node SSH password auth disabled, no node public IPs.
- st-mcpd, wallet-tracker family, labd, rt-canary, venue-idl-watch, clickhouse-lab and the rollup CronJob run as uid 65534, drop ALL, read-only rootfs, RuntimeDefault seccomp, no SA token.
- Staging uses its own Postgres, ClickHouse and Redis (only the prod tee feed is shared, by design).
- SOPS keys are Azure Key Vault RSA keys (no age keys on disk); both vaults RBAC-enabled; Defender for Containers Standard with runtime sensor on prod; NSG flow logs on; storage accounts HTTPS-only TLS 1.2.
- ClickHouse per-query guards and the `st_ai_ro` allow-list role; ops MCP read-only enforcement at the Postgres and ClickHouse layers (verified in September, revocation re-verified today).
- Profile-image uploads are decoded, bounded and re-encoded (no SVG, no EXIF, digest-based names).

## 5. Remediation direction (ordered; details in 12)

1. Separate staging secrets from prod and rotate everything that was shared (K8S-002); rotate the June-2026 leaked keys (IAM-003).
2. Split `trenchers-secrets` per workload; keep custody keys only in botd/treasury-sweep (ideally Key Vault + workload identity, HSM-backed signer later).
3. Redis `requirepass`/ACL per service + HMAC on `botcmd` frames; enable an AKS network-policy engine (Cilium) and ship default-deny policies for data tier, monitoring and chatwoot; remove or constrain the testing VNet peering; block IMDS.
4. Lock the five open LBs to Cloudflare (or Cloudflare Access/Tunnel); origin TLS + Full (strict) + AOP (CF-001/002).
5. Least-privilege CI identity (namespaced deployer role, OIDC/workload identity), AKS authorized IP ranges + disable local accounts + AAD admin group; demote subscription Owners/Contributors; rotate the operator admin kubeconfig.
6. Redeploy ClickHouse backups with immutable storage and restore drills; confirm Supabase PITR; revoke `anon`/`authenticated` grants and disable the Data API; per-service Postgres roles with timeouts.
7. Pod hardening (non-root, drop ALL, RO rootfs, no SA token) + PSA baseline/restricted + Azure Policy; Grafana/Loki RBAC and default Viewer role.
