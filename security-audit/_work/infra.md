# Infra / Kubernetes / Azure / ops control plane audit (2026-10-27)
Scope: AKS `franktrench-production` (+ read-only look at `trenchers-testing`), Azure subscription 9f6c9d94, trenchers-ops. Read-only. Prefixes K8S- / INF-.
Manifest root (snapshot): `solana-terminal/k8s/frankfurt/...`. Baseline evidence extended: `evidence/k8s-*.txt`.
Secret VALUES never printed. Where two secrets were compared between namespaces, only equality of a 6-char SHA-256 fingerprint was used (fingerprints below are of the prod value; equal to staging's).

---
### K8S-001  One shared Secret (`trenchers-secrets`, 91 keys) is envFrom-mounted into 7 workloads, including the internet-facing st-api, st-ws-server and st-indexerd
- Class: CONFIRMED-MISCONFIG
- Severity: High   Confidence: High
- Affected: ns `trenchers` Deployments st-api, st-ws-server, st-indexerd, st-botd, st-ai, alt-fleetd; CronJob treasury-sweep
- Evidence: `k8s/frankfurt/apps/st-api.yaml:76-78`, `st-ws-server.yaml:154-155`, `st-indexerd.yaml:101-102`, `st-botd.yaml:53-54`, `st-ai.yaml:61-62`, `alt-fleetd.yaml:42-43`, `treasury-sweep.yaml:60-61` all `envFrom: secretRef: trenchers-secrets`. Live key NAMES (kubectl, names only): TREASURY_MASTER_SEED, BOT_KEYSTORE_MASTER_KEY, RAKEBACK_PAYOUT_KEYPAIR, TREASURY_OPS_PAYER_KEYPAIR, JWT_SECRET, PRIVY_APP_SECRET, PRIVY_AUTHORIZATION_KEY, DATABASE_URL, MIGRATION_DATABASE_URL, CLICKHOUSE_PASSWORD, WT_CH_*_PASSWORD, AZURE_BLOB_KEY (trenchchcold account key), CH_BACKUP_API_PASSWORD, OPS_SERVICE_TOKEN, ST_INTERNAL_TOKEN, HELIUS_*, ANTHROPIC_API_KEY, AZURE_OPENAI_API_KEY ... `apps/st-indexerd.yaml:115-118` itself states "the shared Secret is envFrom-mounted by every workload". Counter-example (good): `apps/st-mcpd.yaml:10-20`, wallet-tracker, labd, rt-canary pick keys one by one.
- Missing property: least privilege / secret compartmentalisation.
- Attack scenario: any code execution in st-api (large attack surface, root, internet-facing), st-ws-server or st-indexerd reads `/proc/self/environ` and obtains treasury seed, keystore master key, Privy authorization key, JWT signing key, DB creds, cold-tier storage key. No second compromise needed.
- Impact: C/I/financial: custody keys for user bot wallets and treasury; forging any user JWT; full Supabase and ClickHouse access.
- Exploitability conditions: needs an RCE/SSRF-to-env/file-read in any of the 7 workloads (not demonstrated; no testing done).
- Validation: key names and mounting confirmed; no values read.
- Existing controls: st-mcpd and the wallet-tracker family are already split (shows pattern exists).
- Remediation: split into per-service Secrets with only the keys each binary needs; move treasury/keystore/payout keys to the one or two pods that sign (botd, treasury-sweep) or to Key Vault + workload identity with per-pod federated credential; remove AZURE_BLOB_KEY/CH_BACKUP_* from app pods.
- Regression test: CI check that fails if any Deployment uses `envFrom` of a Secret with >N keys; `kubectl exec`-free audit via manifest lint.
- References: CWE-250, CWE-522; CIS K8s 5.4.1
- Related: K8S-002, K8S-004, K8S-006

### K8S-002  Staging runs with PRODUCTION custody/identity secrets (same fingerprints in staging and prod Secrets)
- Class: CONFIRMED-VULN (cross-environment secret reuse)
- Severity: Critical   Confidence: High
- Affected: ns `staging` Secret `trenchers-secrets` vs ns `trenchers` Secret `trenchers-secrets`; staging gh-deploy / staging pods
- Evidence: fingerprint compare (sha256[:6], same cluster, `kubectl get secret -o go-template`): TREASURY_MASTER_SEED 16e8d2 = prod; BOT_KEYSTORE_MASTER_KEY 8b5e7b = prod; RAKEBACK_PAYOUT_KEYPAIR 4a6a39 = prod; TREASURY_OPS_PAYER_KEYPAIR 256fa2 = prod; PRIVY_APP_SECRET ce09b4 / PRIVY_APP_ID / PRIVY_AUTHORIZATION_KEY 315e10 = prod; OPS_SERVICE_TOKEN cad596 = prod; HELIUS_API_KEY 404a27 = prod; ANTHROPIC/AZURE_OPENAI/JUPITER/DFLOW keys = prod; CLICKHOUSE_PASSWORD bafec6 = prod. Different (good): JWT_SECRET, ST_INTERNAL_TOKEN, MCP_GATEWAY_TOKEN, SENTRY_DSN, AZURE_BLOB_KEY(empty in staging). Staging DATABASE_URL = local `postgres:5432` (separate DB, good). `staging/treasury-sweep` CronJob exists (`kubectl get cronjob -A`) with the prod-equal TREASURY_* values.
- Missing property: environment isolation; secrets must not cross trust boundaries.
- Attack scenario: staging is lower-trust: runs older/unreleased commits (staging image 76cf834 vs prod 8cd98cf), has 5 internet-reachable endpoints, `gh-deploy-staging` SA has `edit` (read secrets, create pods) in ns staging driven by CI that runs on non-main branches, and staging is the first target of any dev-branch supply-chain compromise. Anyone with staging access obtains prod treasury seed + keystore master key + Privy app secret/authorization key (which can sign wallet actions for prod Privy app users) + ops service token (admin on prod st-api).
- Impact: financial (treasury, user bot wallets), prod-wide identity; effectively staging = prod for custody.
- Exploitability conditions: access to the staging namespace or any staging pod/CI path; or RCE in a staging pod (staging pods are root, no netpol).
- Validation: equality of fingerprints only; no values disclosed. Whether the Privy app is the same prod app (same PRIVY_APP_ID) is confirmed by equal fingerprint.
- Existing controls: staging DB separate; staging uses its own JWT/internal token.
- Remediation: issue fully separate staging values for every key above (new Privy app, new treasury/keystore/payout keys with devnet/dust only, new Helius key, new ops token); rotate the prod ones that have been present in staging; remove staging treasury-sweep or point it at a dust wallet; add CI guard comparing fingerprints of staging vs prod secrets.
- Regression test: scripted fingerprint diff between ns secrets must show zero shared high-value keys.
- References: CWE-798/CWE-522; OWASP ASVS 2.10, NIST SC-2
- Related: K8S-001, K8S-005, INF-002

### K8S-003  Redis is unauthenticated, reachable from every pod, and carries live-money bot command streams
- Class: CONFIRMED-VULN (design) / exploitation needs in-cluster foothold
- Severity: Critical   Confidence: High
- Affected: `trenchers/redis` StatefulSet (headless Service `redis`, 6379), `staging/redis`, `staging/redis-seed-replica`, internal LB `staging/redis-seed-ingress` (10.224.0.208:6379), testing cluster `feed/redis-relay-ingress` (10.60.0.34)
- Evidence: `k8s/frankfurt/data/redis.yaml` args (live: `--appendonly no --save "900 1" --maxmemory 2000mb --maxmemory-policy noeviction`): no `--requirepass`, no ACL file (`grep -i requirepass|aclfile` = none); live env list empty. REDIS_URL in the Secret is `redis://redis:6379` (no credentials, both prod and staging). `redis.yaml:~149` documents "it holds the botcmd:{region} Streams (st-api -> st-botd live-money control commands)", `indexer:leader` lease, registry snapshot, pub/sub (WS rooms, user facts). No NetworkPolicies (see K8S-004). Service is headless so pod IP also directly dialable.
- Missing property: authentication + authorization on the control/message bus; network isolation.
- Attack scenario: attacker with any foothold in the cluster (RCE in chatwoot/glitchtip/grafana-adjacent/staging pod, public-facing app) or in the peered testing VNet (INF-002) connects to redis:6379 and `XADD botcmd:*` to inject trade/bot commands, deletes `indexer:leader` to force failover/DoS, poisons registry snapshot / pub/sub (fake prices to users), reads cached user data. `CONFIG SET dir/dbfilename` style Redis-to-file tricks are possible too (protected-mode is irrelevant on in-cluster IP).
- Impact: integrity of money-moving commands, availability, data poisoning.
- Exploitability conditions: network position inside the VNet; no credentials required. Whether st-botd re-validates command signatures was NOT verified here (app-sec domain) - if botd authenticates commands (HMAC), impact drops to DoS/poisoning.
- Validation: manifest + live args + live secret URL shape (credentials masked). No connection attempted.
- Existing controls: none at network layer; LB not public.
- Remediation: `requirepass`/ACL users per client (indexerd, api, botd, ws, mcpd rate-limit only on a restricted ACL), TLS optional; NetworkPolicy allow-list; sign/MAC bot command payloads.
- Regression test: from a throwaway pod in ns chatwoot, `redis-cli ping` must fail NOAUTH/timeout.
- References: CWE-306; CIS Redis; MITRE T1190/T1021
- Related: K8S-004, INF-002

### K8S-004  Zero NetworkPolicies; AKS network policy engine disabled
- Class: CONFIRMED-MISCONFIG
- Severity: High   Confidence: High
- Affected: whole cluster (only `kube-system/konnectivity-agent` has a policy); AKS `networkProfile.networkPolicy = none`, plugin azure (flat VNet, pods have VNet IPs 10.224.x)
- Evidence: `evidence/k8s-networkpolicies.txt`; `az aks show --query networkProfile` => `networkPolicy: none`, `networkDataplane: azure`; pod IPs e.g. clickhouse-0 10.224.1.64. Public-facing and root pods in same flat network as data tier: chatwoot-web / st-support / glitchtip-web / grafana (open LBs), staging workloads, and prod Redis/ClickHouse (:8123/:9000 and backup API :7171 on the CH pod, headless Service).
- Missing property: network segmentation / east-west filtering.
- Attack scenario: compromise of any internet-open pod (chatwoot-web Rails, glitchtip, st-support-public, staging arena-gateway) allows direct connections to prod Redis (no auth, K8S-003), ClickHouse (user `trenchers` with password from the shared secret; `st_ai_ro` network `::/0` at `data/clickhouse.yaml:1352-1353`), clickhouse-backup REST API, indexer tee gRPC :50052 (plain, `ST_TEE_BIND_ADDR 0.0.0.0:50052`), st-botd :8083, kubelet/node ports, IMDS.
- Impact: lateral movement from low-value to crown-jewel services.
- Exploitability conditions: foothold in any pod.
- Validation: manifest + live; no packets sent.
- Existing controls: ClickHouse requires passwords; staging uses its own CH/Redis (staging `CLICKHOUSE_URL=http://clickhouse:8123` resolves in-namespace) - but staging indexerd intentionally tees from prod `st-indexerd-tee.trenchers:50052`.
- Remediation: enable Azure NPM/Cilium network policy (requires cluster policy plugin change - Azure CNI supports `--network-policy azure|cilium` on update for supported combos); default-deny per ns + allow-lists: data tier accept only from named app pods; deny egress from chatwoot/monitoring to trenchers ns; restrict 169.254.169.254.
- Regression test: per-namespace connectivity matrix test job (expected-deny cells) in CI/post-deploy.
- References: CIS K8s 5.3.2; MITRE T1021
- Related: K8S-003, K8S-001, INF-002

### K8S-005  CI deploy identity is cluster-admin with a non-expiring legacy ServiceAccount token
- Class: CONFIRMED-MISCONFIG
- Severity: High   Confidence: High
- Affected: `ci-deployers/gh-deploy-prod`, ClusterRoleBinding `gh-deploy-prod -> cluster-admin`, Secret `gh-deploy-prod-token` (type kubernetes.io/service-account-token, age 5d)
- Evidence: `k8s/frankfurt/cluster/ci-deployer.yaml` ("cluster-admin because deploy-frankfurt applies namespaces, priority classes, CRD-backed monitoring objects and helm releases. What limits it is WHO can get the token (main-only Environments), not RBAC"); `kubectl auth can-i --list --as=system:serviceaccount:ci-deployers:gh-deploy-prod` => `*.* [*]`. Token is a legacy secret-based token (no `exp`), stored as GitHub Environment secret KUBECONFIG_FRANKFURT. Staging analogue: `staging/gh-deploy-staging-edit -> ClusterRole edit` (namespace-scoped, still reads secrets) and `friend-relay` token Secret.
- Missing property: least privilege; short-lived credentials.
- Attack scenario: any GitHub Actions compromise on `main` environment (malicious dependency in a workflow step, compromised maintainer, workflow injection) yields a permanent cluster-admin kubeconfig; admin = read all secrets (K8S-001 list), exec into any pod, create privileged pods on nodes (no admission, K8S-011).
- Impact: total cluster takeover; the token persists until deleted.
- Exploitability: needs control of a main-branch workflow run or the Environment secret.
- Validation: auth can-i, manifest; token not read.
- Existing controls: main-only GitHub Environments (claimed; GitHub-side not verified by me), token newer than the previous shared admin cert.
- Remediation: split roles: a deployer ClusterRole limited to apply namespaced workloads/CRDs used + separate rarely-used admin path for namespaces/priorityclasses; use `kubectl create token` TTL tokens or GitHub OIDC -> Azure AD workload identity federation with AAD-RBAC for AKS (no static secret); rotate the existing token.
- Regression test: `auth can-i create clusterrolebindings --as=...gh-deploy-prod` must be `no`.
- References: CWE-269; CIS K8s 5.1.1
- Related: K8S-006, K8S-011

### K8S-006  AKS API server public with no authorized IP ranges; local (cert-based) admin accounts enabled; AAD integration without admin groups
- Class: CONFIRMED-MISCONFIG
- Severity: High   Confidence: High
- Affected: AKS `franktrench-production` (and `trenchers-testing`)
- Evidence: `az aks show`: `apiServerAccessProfile: null` (public FQDN, no `authorizedIpRanges`, no private cluster); `disableLocalAccounts: false`; `aadProfile.managed=true, adminGroupObjectIDs=null, enableAzureRbac=false`; kubectl context `franktrench-production-admin` = `clusterAdmin_...` (username `masterclient`, groups `system:masters`, from `az aks get-credentials --admin` style client cert) on Anand's laptop; ClusterRoleBinding `aks-cluster-admin-binding -> cluster-admin` for `clusterAdmin,clusterUser`; Defender recommendation "Kubernetes API server should be configured with restricted access" (High, 2 clusters). Also `readonly-api-trenchers -> view` for an AAD object (OK, `view` excludes secrets).
- Missing property: network restriction of control plane; revocable identity-bound admin access; non-shared admin credential.
- Attack scenario: a stolen laptop/backup/dotfile with the admin client certificate (valid until cluster cert rotation, not revocable per user, no MFA, no audit identity beyond `masterclient`) gives system:masters from anywhere on the internet. Same for any leaked CI kubeconfig (K8S-005) or the ops-box kubeconfigs (INF-006).
- Impact: full cluster/secret compromise.
- Validation: az/kubectl read; reachability from this host confirmed implicitly (kubectl works).
- Existing controls: TLS + client cert; AAD managed enabled but unused for admin.
- Remediation: `--disable-local-accounts`, set AAD admin group + Azure RBAC for Kubernetes, authorized IP ranges (CI egress via runner IPs or private cluster/`aks command` fallback), rotate cluster certs after removing the laptop admin kubeconfig.
- Regression test: `kubectl --certificate...` with the old client cert must fail after rotation; `az aks show` assertions in drift-check.
- References: CWE-1188/CWE-287; CIS AKS 5.4/5.5; Defender rec above
- Related: K8S-005, INF-001

### K8S-007  Core services run as root with no securityContext; ClickHouse adds NET_ADMIN; images have no non-root USER
- Class: CONFIRMED-MISCONFIG
- Severity: Medium   Confidence: High
- Affected: st-api, st-ws-server, st-indexerd, st-botd, st-ai, alt-fleetd, treasury-sweep CronJob, redis, ClickHouse (prod+staging), chatwoot (all), glitchtip-web/pg, bridges (python:*-alpine), holmes
- Evidence: `evidence/k8s-pod-security-contexts.txt`; live `kubectl get deploy -o json` `cSC None, podSC {}` for those; `docker/Dockerfile:119-126` runtime-base has no `USER`; ClickHouse `securityContext: capabilities.add [IPC_LOCK, NET_ADMIN]` (`data/clickhouse.yaml:1614-1616`, live same) without readOnlyRootFilesystem/seccomp; treasury-sweep `imagePullPolicy Always` and `:latest` placeholder in manifest (`apps/treasury-sweep.yaml` "CI pins"; live pinned by sha). Service-account token auto-mounted on all root pods (default SA has no permissions: `auth can-i --list` shows only discovery URLs).
- Missing property: container hardening (defence in depth).
- Impact: RCE becomes root-in-container: can write binaries, abuse mounted volumes (CH PVC), use NET_ADMIN to alter pod network namespace (ARP/iptables inside its netns, sniff intra-pod traffic) and widens kernel exploit surface (no seccomp RuntimeDefault when unset on K8s <1.27 default is Unconfined unless SeccompDefault enabled on kubelet - not verified).
- Exploitability: needs RCE first.
- Positive: st-mcpd, st-labd, st-rt-canary, wallet-tracker*, venue-idl-watch, clickhouse-lab, rollup cronjob are fully hardened (drop ALL, RO rootfs, uid 65534, RuntimeDefault); node-exporter is hostNetwork/hostPID (expected). No privileged pods, no hostPath volumes in `trenchers`.
- Remediation: add USER 10001 to runtime-base and the securityContext used by st-mcpd to the rest; drop NET_ADMIN from ClickHouse (find out why: likely historical tc/ulimit tuning; IPC_LOCK suffices for mlock); `automountServiceAccountToken: false` on all app pods.
- Regression test: kube-linter/Kyverno policy in CI on rendered manifests.
- References: CIS K8s 5.2.x; CWE-250
- Related: K8S-011

### K8S-008  Five LoadBalancers open to 0.0.0.0/0 on plain HTTP, including a duplicate public entry to st-support's internal ops API
- Class: CONFIRMED-MISCONFIG
- Severity: Medium   Confidence: High
- Affected: chatwoot-web 20.79.125.62, chatwoot/st-support-public 9.141.151.255, monitoring/glitchtip-web 20.113.8.92, monitoring-grafana 9.141.1.24, staging/arena-gateway-public 20.113.112.98:443
- Evidence: `evidence/k8s-loadbalancer-services.txt`; NSG `aks-agentpool-41719607-nsg` rule `k8s-azure-lb_allow_IPv4_d39272...` (prio 500) allows `Internet -> [20.113.8.92, 20.79.125.62, 9.141.1.24, 9.141.151.255]:80`, rule `...bc87afc9...` (502) `Internet -> 20.113.112.98:443`. Direct, unauthenticated GETs (no Cloudflare): `GET http://9.141.151.255/openapi.json` -> 200 (13 KB schema of st-support incl. `/internal/*`), `GET http://9.141.151.255/metrics` -> 200 (4 KB Prometheus metrics). `st-support-public.yaml` comment: "INTERNAL OPS API (x-internal-token gated) ... consumed only by the trenchers-ops console ... the user-facing webhook route also rides here ... has its own unguessable path secret". Code: `crates/st-support/src/st_support/api/routes_internal.py:26-37` (hmac.compare_digest on `x-internal-token`, fail-closed 503 if unset); `routes_webhook.py:22-27` (path secret). The same pod holds ANTHROPIC_API_KEY, ST_INTERNAL_TOKEN (prod value, same name as in trenchers-secrets), PRODUCT_DATABASE_URL_RO, AZURE_STORAGE_ACCESS_KEY (`kubectl get secret st-support-secrets` key names).
- Missing property: network allow-listing; transport encryption; no unauthenticated metrics/docs.
- Attack scenario: Internet attacker bypasses Cloudflare WAF/rate limits entirely (origin IP is published via Cloudflare DNS history/Defender/scans); brute-force of `x-internal-token` is constant-time but unthrottled and unlogged by CF; `/docs`/`/openapi.json`/`/metrics` disclose surface; webhook path secret travels in cleartext HTTP (Cloudflare flexible SSL, plus direct) so any on-path observer (or Cloudflare-to-origin hop) learns it and can inject fake Chatwoot events that drive the LLM support agent (prompt injection -> uses ANTHROPIC key, product read-only DB).
- Impact: info disclosure, support-agent abuse/cost, auth-guess surface; chatwoot (Rails, v4.1.0, runs as root with storage account key, K8S-010) is a large exposed attack surface in the same flat network as data tier.
- Validation: two plain GETs logged (below). No auth attempts.
- Existing controls: token/path-secret auth; chatwoot `ENABLE_ACCOUNT_SIGNUP=false`; glitchtip `ENABLE_USER_REGISTRATION=false`, `ENABLE_ORGANIZATION_CREATION=false`; Grafana login form disabled, Google OAuth `hosted_domain/allowed_domains = trenchers.ai`.
- Remediation: apply `loadBalancerSourceRanges` (Cloudflare list, + ops-box IP for st-support-public) to all five like the app LBs; disable FastAPI `/docs`,`/openapi.json`; move `/metrics` to a separate internal port; prefer Cloudflare Tunnel/Access for grafana/glitchtip/chatwoot admin.
- Regression test: external `curl --connect-timeout 5 http://<ip>/` from a non-Cloudflare host must time out for every LB IP.
- References: CWE-749, CWE-319; CIS K8s 5.3
- Related: INF-006, K8S-004

### K8S-009  Grafana and Loki ServiceAccounts can read every Secret in every namespace; every @trenchers.ai Google login gets Grafana Admin
- Class: CONFIRMED-MISCONFIG
- Severity: Medium   Confidence: High
- Affected: ClusterRoles `monitoring-grafana-clusterrole`, `loki-clusterrole` (configmaps+secrets get/list/watch); Grafana public LB; `grafana.ini [users] auto_assign_org_role = Admin`
- Evidence: `kubectl get clusterrole ... -o json` => `['configmaps','secrets'] [get,watch,list]`; bound to SA monitoring/monitoring-grafana and monitoring/loki (ClusterRoleBindings listed). Grafana sidecars run `NAMESPACE=ALL, RESOURCE=both` (`kubectl get deploy monitoring-grafana`), the pod SA token is mounted into the Grafana pod. Grafana main container is hardened (drop ALL, RuntimeDefault, v11.6.15). `[auth.google] allow_sign_up=true allowed_domains=trenchers.ai`.
- Missing property: least privilege RBAC.
- Attack scenario: an RCE/SSRF/file-read in Grafana (public LB, plugin/datasource proxy surface, Admin users can configure datasources and the proxy reaches in-cluster CH/Prometheus/Loki) or any Loki bug exposes a token that lists all Secrets cluster-wide (including trenchers-secrets).
- Impact: secret exfiltration equal to K8S-001 without touching the app pods.
- Remediation: restrict sidecar RBAC to labeled ConfigMaps (and Secrets only in namespace `monitoring`, set `NAMESPACE: monitoring` or a namespaced Role); Loki chart `rbac.namespaced=true`; Grafana org role Viewer by default.
- Regression test: `kubectl auth can-i get secrets -n trenchers --as=system:serviceaccount:monitoring:monitoring-grafana` = no.
- References: CWE-269
- Related: K8S-001, K8S-008

### K8S-010  chatwoot namespace holds a full-access storage account key and a prod internal token next to internet-facing, root pods
- Class: CONFIRMED-MISCONFIG
- Severity: Medium   Confidence: High
- Affected: ns `chatwoot` Secrets `chatwoot-secrets` (AZURE_STORAGE_ACCESS_KEY, SECRET_KEY_BASE, POSTGRES/SMTP passwords), `st-support-secrets` (AZURE_STORAGE_ACCESS_KEY, ANTHROPIC_API_KEY, ST_INTERNAL_TOKEN, OPS_INTERNAL_TOKEN, PRODUCT_DATABASE_URL_RO, SLACK_WEBHOOK_URL), `chatwoot-bot-secrets` (DISCORD/TELEGRAM bot tokens, RESEND_API_KEY)
- Evidence: key names via `kubectl get secret -o go-template`; `chatwoot/chatwoot-backup.yaml` passes `--account-key "$AZURE_STORAGE_ACCESS_KEY"`; account `trenchsharesgwc01` also holds containers `modal-media` and `social-media-post` with anonymous blob read, plus `trench-data`, `x-attention`, `chatwoot-uploads`, `chatwoot-backups`, `support-backups` (az storage container list --auth-mode login). `allowSharedKeyAccess` unchanged (default). chatwoot-web envFrom `chatwoot-secrets`.
- Missing property: scoped, short-lived storage credentials; blast-radius separation.
- Attack scenario: Chatwoot RCE (public, Rails, v4.1.0) -> account-key = read/write/delete every container in the shared account (customer chat backups and uploads, public marketing media - can be replaced with malicious content served from a Trenchers-owned domain), DB dumps (customer PII).
- Impact: C/I of support data + defacement/supply of public media.
- Remediation: per-container SAS or Entra RBAC with managed identity; separate accounts for public vs private data; disable shared-key on accounts that can; rotate key.
- Related: K8S-008, K8S-001

### K8S-011  No admission control: no Pod Security labels, no Azure Policy/Gatekeeper/Kyverno
- Class: CONFIRMED-MISCONFIG
- Severity: Medium   Confidence: High
- Affected: all namespaces, AKS addonProfiles `{}` (no azurepolicy), `evidence/k8s-namespaces-pss.txt`, Defender rec "AKS clusters should have the Azure Policy add-on" (High)
- Evidence: PSS labels none on all 11 namespaces; `az aks show` addons empty; `imageCleaner: null`; `nodeRestriction: null`.
- Missing property: preventive guard-rails (privileged pod, hostPath, :latest, root, untrusted registry).
- Impact: cluster-admin/CI compromise, a mis-click or a malicious manifest can start privileged/hostPath pods unobstructed; combined with K8S-005 lets an attacker pivot to node root and the node kubelet identity.
- Remediation: PSS `baseline` enforce (+ `restricted` warn) per namespace once manifests are hardened; Azure Policy add-on/Kyverno policies (deny privileged, hostPath, `:latest`, non-GHCR-org registries); enable AKS image cleaner.
- Related: K8S-007, K8S-005

### K8S-012  Mutable third-party image tags and a large unpatched-package backlog in running images
- Class: CONFIRMED-MISCONFIG
- Severity: Low   Confidence: High
- Affected: `redis:7-alpine` (prod, staging, chatwoot), `python:3.12/3.13-alpine` (5 bridge/bot deployments), `clickhouse/clickhouse-server:24.8.14.39` (tag, no digest), `chatwoot/chatwoot:v4.1.0`, `pgvector/pgvector:pg16`, `robustadev/holmes:0.34.0`, `glitchtip/glitchtip:6.2.0`; app images by commit SHA tag (good; staging arena-gateway and clickhouse-lab use digests)
- Evidence: `evidence/k8s-workloads-images.txt`; Defender: 774 findings (204 High) incl. pcre2/zlib/glibc/pyjwt/cryptography/pydantic-ai CVEs across 8-14 resources each; secure score 5/25 (20%).
- Impact: supply-chain drift (a re-pushed tag changes what a restarted pod runs), known-CVE exposure in root containers.
- Remediation: pin by digest, Renovate/Dependabot for digests, rebuild bases weekly, gate on Defender/Trivy High+.
- Related: K8S-007

### INF-001  Azure control plane: three service principals and two human accounts hold subscription Owner; long-lived CLI SPs
- Class: CONFIRMED-MISCONFIG (MFA/PIM unverifiable)
- Severity: High   Confidence: High (roles) / Low (MFA)
- Affected: subscription 9f6c9d94-284e-4dcf-81d0-c03949964b49
- Evidence: `az role assignment list --all`: Owner: SP `prakhar-cli-3`, SP `harsh-cli`, user `github-billing@harshtrenchers.onmicrosoft.com`, user `harsh_trenchers.ai#EXT#@harshtrenchers.onmicrosoft.com` (external guest from another tenant/home); Contributor: SP `trenchers-cli` (ad56c415, sub-wide, also Key Vault Crypto Officer on both vaults); `prakhar-cli-3`/`trenchers-cli` also KV Crypto Officer; Contributor on MC_ RG: MI franktrench-production (44b2c93e, cluster identity - normal). Read-only: `trenchers-readonly` (AKS Cluster User + Reader), `colleague-readonly-cli`. Key Vault `franktrench-prod-kv` holds the SOPS key `sops-prod` (RSA-3072) used to wrap all repo secrets (`k8s/frankfurt/docs/SECRETS.md:30-45`); I could not list its secrets (RBAC forbidden for my identity), only the key use is documented, i.e. KV is used for SOPS key wrapping, not as runtime secret store.
- Missing property: least-privileged, short-lived, MFA-protected cloud admin identity.
- Attack scenario: any one leaked SP secret (client secrets in CI/laptops) = Owner of the subscription: can read AKS admin kubeconfig (`listClusterAdminCredential`), run `az aks command invoke` (remote exec in cluster, bypassing K8S-006 network limits), decrypt every SOPS file via KV Crypto Officer, delete everything. Billing account `github-billing@` as Owner is an unusual human-less identity: what it is/who holds credentials is UNKNOWN.
- Impact: total.
- Exploitability: needs one of ~5 credentials; storage location of SP secrets not audited here.
- Validation: GET-only listing.
- Existing controls: unknown - Conditional Access/PIM/MFA cannot be read by this identity.
- Remediation: demote CLI SPs to scoped roles (AKS RBAC Cluster Admin only on the cluster, KV Crypto User for SOPS decrypt only); use OIDC federated credentials for GitHub; reduce Owners to 2 named humans with PIM + phishing-resistant MFA; remove or document `github-billing@`; guest-tenant Owner review; set secret expiry < 90d on SPs.
- Regression test: periodic `az role assignment list --role Owner` allow-list check.
- References: CWE-269; CIS Azure 1.x; MS cloud security benchmark PA-1
- Related: K8S-005, K8S-006

### INF-002  AKS prod VNet is peered with the testing cluster VNet with full VirtualNetwork access in both directions; internal LBs (Redis seed, indexer tee) have no source restriction
- Class: CONFIRMED-MISCONFIG
- Severity: Medium   Confidence: High
- Affected: `aks-vnet-41719607` (10.224.0.0/12) <-> `testing-vnet` (10.60.0.0/16) peerings `prod-to-testing` and `testing-to-prod` (Connected, `allowVirtualNetworkAccess: true`, forwarded traffic off); staging `redis-seed-ingress` (10.224.0.208:6379) and `st-indexerd-tee` (10.224.0.207:50052) internal LBs
- Evidence: `az network vnet peering list` both sides; NSG `aks-agentpool-41719607-nsg` has only the three LB allow rules (default AllowVnetInBound lets peered traffic through); K8S Services annotated `azure-load-balancer-internal` with `loadBalancerSourceRanges: none` (`staging/redis-seed-ingress`, `staging/st-indexerd-tee`); testing cluster hosts `ft-1..3` tenant workloads (ns ft-1/2/3) plus public `ingress-nginx 48.201.225.136`; testing cluster does have NetworkPolicies in ns `feed`. Pod IPs on prod are routable VNet IPs.
- Missing property: network segmentation between prod and a multi-tenant test environment.
- Attack scenario: a tenant/benchmark pod in testing (lower trust, `tenant` allow-list) reaches prod pod IPs 10.224.x directly: unauthenticated Redis (K8S-003), ClickHouse, indexer tee. NSG does not block it.
- Remediation: remove the peering unless needed; if needed, NSG deny rules on prod subnet for 10.60.0.0/16 except the specific seed/tee endpoints, and NetworkPolicies on the prod side.
- Related: K8S-003, K8S-004, K8S-002

### INF-003  Node OS/Kubernetes patching is not keeping up (images up to 2.5 months old; no Kubernetes auto-upgrade channel; Free tier)
- Class: CONFIRMED-MISCONFIG
- Severity: Medium   Confidence: High
- Affected: 8 node pools (nodeImageVersion: apparm/obsd4/stgdata/dataarm8 = AKSUbuntu-2204gen2arm64containerd-202608.14.0; stagingarm/chpoole4 202608.26.0; labdchpool 202609.15.0; botdf8 202610.23.0)
- Evidence: `autoUpgradeProfile {nodeOsUpgradeChannel: NodeImage, upgradeChannel: null}`; Defender High rec "Upgrade Kubernetes nodes" (9 resources); control plane `sku Base / tier Free` (no uptime SLA); kubernetes 1.34.8 (testing cluster runs 1.34.10); Redis annotated `safe-to-evict: false`, CH PDB minAvailable 1 blocks drains (`kubectl get pdb`: clickhouse allowed disruptions 0) so automatic image upgrades stall by design; nodes Ubuntu 22.04.5; VMSS SSH password auth disabled with 1 key each (good).
- Impact: kernel/container-runtime CVEs unpatched on nodes running root containers; control-plane availability without SLA.
- Remediation: maintenance window + planned CH/Redis drains, `upgradeChannel: patch`, Standard tier; consider 24.04 node image when supported.
- Related: K8S-007

### INF-004  ClickHouse has NO backups running (manifest declares a backup sidecar that is not deployed); Redis is volatile by design; Postgres PITR unverified
- Class: CONFIRMED-MISCONFIG
- Severity: High   Confidence: High (CH) / Low (Supabase)
- Affected: `trenchers/clickhouse` StatefulSet, Azure storage account `trenchchcold`, container `ch-backups`
- Evidence: `data/clickhouse.yaml:~1607-1730` defines container `clickhouse-backup` (Altinity 2.8.0), but live `kubectl -n trenchers get sts clickhouse` containers = `[clickhouse]` only; `kubectl logs ... -c clickhouse-backup` -> "container ... is not valid for pod"; `ch-backups` container last modified 2026-10-01 (blob listing denied for my identity, so freshness of the last recovery point is unknown); storage-level snapshots exist as Azure disk snapshots `ch-snap-fra`, `ch-pre-949-20260727`. Memory note `clickhouse-storage-adjudication` also says no backups. Redis: AOF off, RDB `save 900 1` only (rebuildable per comments). chatwoot-backup / support-backup CronJobs dump daily to `trenchsharesgwc01` (`chatwoot-backups`, `support-backups`) using the account key (K8S-010). Supabase PITR/backup state not checked (no read tool used; UNVERIFIED).
- Impact: a destructive event (compromised CI/admin per K8S-005/006, operator error, disk loss - disk was full on ≈11-01 per batch notes) means permanent loss of indexed market data; ransomware-style wipe has no restore path. Recovery of the leader-lease indexer = state in Redis/CH rebuilt from chain, hours+.
- Remediation: redeploy the backup sidecar (or CronJob-based `clickhouse-backup`) with the dedicated container-scoped SAS, alert on stale; immutable (versioned/soft-delete + immutability policy) container; confirm Supabase PITR.
- Related: K8S-005, INF-001

### INF-005  Ops control plane (trenchers-ops / MCP): strong token design, but weak points around admin-level blast radius and no auth throttling
- Class: DEFENSE-IN-DEPTH / PLAUSIBLE-NEEDS-VALIDATION
- Severity: Medium   Confidence: Medium
- Affected: ops.trenchers.ai (Azure VM 74.162.155.245 uaenorth, docker compose: app + Postgres + standup-bot, `ports: "80:3000"`), `/api/mcp`
- Evidence (code, trenchers-ops @ c97869e): `src/lib/mcp/auth.ts` - bearer or `X-Ops-Mcp-Token`; DB tokens 32-byte CSPRNG, SHA-256 at rest (`tokens.ts:25-34`), constant-time compare for env tokens, revoked/expired rejected on every call; per-token scope `full|read`, mutating tools refused for read tokens (`auth.ts` callerIsReadOnly), `secrets_reveal` additionally gated by `OPS_MCP_ALLOW_SECRET_REVEAL` (`tools/console.ts:46-48`, audited REVEAL_SECRET), `OPS_MCP_READ_ONLY` kill switch, 120 calls/min per token label in-memory (`limits.ts`). Live proof revocation works: lead's configured read-only token returns HTTP 401 "invalid, revoked or expired token". Console login = Google OAuth restricted to `@trenchers.ai` (shared mailboxes blocked, `src/auth.ts:8-27`) + second-factor-less console password (scrypt) for the `/admin` secrets console, 30-min idle, 12-h absolute (`secrets-session.ts`). Gaps: (1) no failed-auth throttling or lockout on `/api/mcp` or `unlockConsole` (`app/admin/actions.ts:52-82`; grep for attempts/lockout found none; limiter keys on token label only after auth); (2) tokens default to no expiry (`createToken` expiresInDays optional); (3) rate-limit state is per-process memory and keyed by user-chosen label (duplicate labels share a bucket; restart resets); (4) `secrets-session.ts:~24` falls back to signing key literal `"dev-insecure-secret"` if both AUTH_SECRET and SECRETS_MASTER_KEY unset (fails open if env missing); (5) any `@trenchers.ai` Google account can reach the dashboard; admin tier is the console password; (6) `GET /api/mcp` unauthenticated returns 200 `{configured: true}` (confirmed live) - minor; (7) edge: Cloudflare flexible SSL -> origin plain HTTP :80 (`deploy/README.md`: "origin is plain HTTP :80"), so bearer tokens/session cookies travel unencrypted CF->VM over the Azure/Internet path; (8) ops holds both AKS kubeconfigs, the Azure SP, the prod st-api admin token and DB creds (`mcp/auth.ts` header comment) so its compromise = full prod + the clusters. Origin reachability: HEAD `http://74.162.155.245/login` and TCP/22 timed out from my host (origin appears locked to Cloudflare/allow-list - good), VM is not in subscription 9f6c9d94 so NSG not inspectable (UNVERIFIED).
- Missing property: brute-force resistance, transport encryption, privilege separation.
- Impact: complete production control if one `full` token or the console password leaks; tokens used by AI clients are the likeliest leak path (prompt-injection / chat logs).
- Remediation: Cloudflare Origin CA + Full(strict) for ops host; per-IP failed-auth throttle and alert; require expiry <=90d for `full` tokens; hardware-key or TOTP for `/admin`; remove the dev secret fallback (crash if unset); issue one token per client and mark production-mutating tools behind a second approval; reduce ops cloud credentials to read-only roles (it already has reader-style SP? not verified).
- Regression test: 20 bad bearer attempts from one IP produce 429; missing AUTH_SECRET aborts boot.
- References: CWE-307, CWE-319, CWE-798; OWASP ASVS 2.2/2.8
- Related: INF-001, K8S-006

### INF-006  Single-replica SPOFs and PDB gaps on revenue-critical stateful components
- Class: DEFENSE-IN-DEPTH (availability)
- Severity: Low   Confidence: High
- Affected: st-indexerd (1, leader lease in Redis), st-botd (1), redis (1, OnDelete), clickhouse (1, PDB minAvailable 1 blocks any voluntary drain), alt-fleetd, st-ai, st-labd
- Evidence: live replicas above; PDBs only for clickhouse, st-api, st-mcpd, st-wallet-tracker-api, st-ws-server; HPA only st-api (2-3), st-mcpd (2-4), st-ws-server (2-3); autoscaler pool apparm 2-3 only (cost-DoS ceiling low: max 3 x D4pls); priority classes prod-critical (1000000) / prod-default (900000) / staging-lowest (-10) exist (`cluster/priorityclasses.yaml`) - good; probes present on main services; resource limits set everywhere. Incident 2026-10-27 (OOM-looping indexerd) is the realised cost. Prod and monitoring/chatwoot/holmes share pool `obsd4` (single node, no taint) = noisy-neighbour with public chatwoot/glitchtip; staging has its own tainted pools (stagingarm, stgdata) - good node-level separation.
- Remediation: runbook + alerting accepted; add PDBs for indexerd/botd, move observability+support off the node with public root pods only if lateral risk matters (NetworkPolicy first).

### INF-007  Cloud metadata (IMDS) not blocked from pods; kubelet managed identity has Monitoring Contributor on the prod RG
- Class: DEFENSE-IN-DEPTH / PLAUSIBLE-NEEDS-VALIDATION
- Severity: Low   Confidence: Medium
- Evidence: all 8 VMSS use user-assigned MI `franktrench-production-agentpool` (client 36ef8c12); its roles: Monitoring Contributor on RG franktrench-production, Monitoring Metrics Publisher on the AKS resource (`az role assignment list --assignee`). No NetworkPolicy blocks 169.254.169.254; workload identity is enabled (`workloadIdentity.enabled: true`, OIDC issuer on) but no annotated SAs observed. Not tested from inside a pod (not allowed).
- Impact: SSRF or RCE in any pod can mint a kubelet-MI ARM token -> can modify/disable alert rules and action groups in RG franktrench-production (blind the pager) and push metrics. No data-plane or Contributor on compute.
- Remediation: block IMDS via NetworkPolicy/iptables except for system pods; use workload identity for anything needing Azure; trim to Monitoring Metrics Publisher only.
- Related: K8S-004

### INF-008  GlitchTip: ALLOW_PRIVATE_IPS=true and public ingest on a root pod with cluster-reachable internals
- Class: PLAUSIBLE-NEEDS-VALIDATION
- Severity: Low   Confidence: Low
- Evidence: `glitchtip-web` env `GLITCHTIP_ALLOW_PRIVATE_IPS=true`, `ENABLE_OBSERVABILITY_API=true`; root, public LB; admin password/SECRET_KEY in `glitchtip-secrets` (names only seen). Authenticated users can configure webhook/uptime monitors that fetch private IPs (SSRF to IMDS/redis/CH with no netpol). Registration disabled (good).
- Remediation: set `ALLOW_PRIVATE_IPS=false`; network-restrict the LB.

---
## Verified-secure / rejected hypotheses
- REJECTED: st-mcpd gets prod DB/JWT/keystore: it uses per-key secretKeyRef only and is fully hardened (`apps/st-mcpd.yaml:10-20`; live cSC drop ALL/RO root/uid 65534, automount false).
- REJECTED: staging uses prod DB/ClickHouse/Redis: staging DATABASE_URL/CLICKHOUSE_URL/REDIS_URL point to in-namespace `postgres`/`clickhouse`/`redis`. Only the prod `st-indexerd-tee` feed (25%) is shared, by design.
- REJECTED: app LBs open: all 4 prod + 4 staging app LBs restricted to the 15 Cloudflare CIDRs, NSG mirrors them (`aks-agentpool-41719607-nsg`).
- REJECTED: default ServiceAccounts over-privileged: `trenchers:default`, `staging:default`, `chatwoot:default`, `monitoring:default` have discovery-only rights. `holmes-api` is read-only and does not include secrets (`holmes-api-readonly`: configmaps/pods/events etc.; note configmaps cluster-wide read could expose values placed in ConfigMaps). `staging:friend-relay`: pods/services get/list + portforward in staging only. `gh-deploy-staging`: ns-scoped `edit` + monitoring role (portforward).
- REJECTED: SSH to nodes: all VMSS `disablePasswordAuthentication=true`, 1 key; no node public IPs (`enableNodePublicIp False`).
- REJECTED: node HostPath/privileged: no privileged containers; only node-exporter uses hostNetwork/hostPID.
- REJECTED: Key Vault as a secrets store at runtime: no workload reads from KV; secrets are SOPS-in-git, applied by CI, KV only wraps the SOPS key (`docs/SECRETS.md`). Both vaults RBAC-enabled.
- OK: Defender for Containers Standard with runtime sensor on prod; NSG flow logs enabled to storage; storage accounts HTTPS-only TLS1.2; chatwoot/glitchtip signups disabled; Grafana local login disabled, Google domain-locked; CH `st_ai_ro` user has `access_management=0`, grants exhaustive allow-list, readonly=2 (`data/clickhouse.yaml:1169-1355`); app images pinned by commit SHA in prod.
- Not a finding: `ops` origin 74.162.155.245 :80/:22 unreachable from internet host used here.

## Coverage
Inspected: live prod cluster (nodes/pods/deploy/sts/cronjob/svc/pdb/hpa/secrets key NAMES/RBAC/can-i), `az aks show/list`, VMSS, NSG, VNet+peerings, role assignments (--all), SPs, KV list, storage accounts+container ACLs, Defender via `mcp__trenchers-ops__defender_security`, testing cluster (read-only: svc, netpol, ns, CRB), manifests under `k8s/frankfurt/{apps,data,cluster,chatwoot,docs}`, `docker/Dockerfile`, st-support routes, trenchers-ops `src/lib/mcp/*`, `middleware.ts`, `auth.ts`, secrets-session, deploy docker-compose/README.
Not done / unverifiable: Conditional Access/MFA/PIM, Azure Activity Log retention, Key Vault secret list (RBAC denied), ops VM NSG (outside subscription), Supabase PITR/backup (no tool call made), in-pod IMDS reachability, whether st-botd authenticates Redis bot commands, GitHub Environment protection settings, GHCR package visibility, `*.preview.trenchers.ai`, freescout 15.252.96.10, alpha.trenchers.ai, arena-gateway app logic, trenchers-ops MCP server `trenchers-ops-ro` (401 revoked token; used only the other MCP server's `defender_security`).
Network requests made (unauthenticated GET/HEAD, logged): `GET http://9.141.151.255/openapi.json` 200; `GET http://9.141.151.255/metrics` 200; `HEAD http://74.162.155.245/login` timeout; TCP connect 74.162.155.245:22 timeout; `GET https://ops.trenchers.ai/api/mcp` (no token) 200 discovery JSON.
Secret handling: fingerprint equality (6 hex of sha256) between staging/prod secret values computed in a pipe, nothing persisted; `REDIS_URL/CLICKHOUSE_URL/DATABASE_URL` printed with credentials masked.

## Open questions needing access or authorized tests
1. Does st-botd verify integrity/authenticity of `botcmd:*` stream entries (settles K8S-003 impact)?
2. Is the Privy app (`PRIVY_APP_ID` same in staging and prod) the same live app? If yes rotate PRIVY_APP_SECRET/AUTHORIZATION_KEY after separating staging.
3. Where do `prakhar-cli-3`, `harsh-cli`, `trenchers-cli` SP secrets live; what is `github-billing@harshtrenchers.onmicrosoft.com`?
4. MFA/Conditional Access/PIM state of the 2 Owner humans; Activity-log export.
5. Authorized in-cluster connectivity test (throwaway pod in chatwoot ns) to prove Redis/CH/IMDS reachability for K8S-003/004/INF-007.
6. Last successful ClickHouse recovery point in `ch-backups` and Supabase PITR retention.
7. GitHub Environment protections for `production` and who can edit KUBECONFIG_FRANKFURT.
