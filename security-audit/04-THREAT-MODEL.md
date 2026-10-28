# 04 — Threat model

Built from the architecture (02), the attack-surface inventory (03) and the findings register (05). STRIDE is
applied per component in §4. Attack chains are summarised in §5 and catalogued (as finding-linked risk
scenarios, not procedures) in `16-ATTACK-PATHS-AND-ABUSE-CASES.md`.

## 1. Assets and protection goals

| Asset | C | I | A | Financial | Where it lives |
|---|---|---|---|---|---|
| Custody keys: treasury master seed, bot keystore KEK, payout keypairs, Privy app secret + authorization key | critical | critical | — | total (treasury + every delegated user wallet) | `trenchers-secrets` in 8 prod workloads and in staging; git history (June 2026) |
| Session/identity secrets: JWT signing key, ops/internal tokens, MCP tokens | critical | critical | — | indirect (act as any user) | same Secret; Redis (revocation); Postgres (MCP) |
| User data: emails, wallets, balances, positions, bot configs, AI and support chats, IPs | high | high | — | — | Postgres (108 RLS-less tables), Redis, Loki, PostHog replays, Chatwoot |
| Market data (ClickHouse) and the live indexer | medium | high | critical | product viability | single CH, single indexer, no backups |
| Trading availability (money routes, bot engine) | — | high | critical | user losses from unmanaged positions | single botd; Redis command bus |
| Deployment identities: CI SA (cluster-admin), SOPS SP, kubeconfigs, Vercel/Cloudflare tokens | critical | critical | — | total | GitHub repo secrets, operator laptop, ops VM |
| Ops control plane | critical | critical | high | total | ops VM + MCP tokens |

## 2. Attacker profiles and what each can reach today

| Profile | Entry point | Reachable today (evidence) | Likelihood | Key findings |
|---|---|---|---|---|
| A1 Anonymous internet attacker | proxied hosts; five LBs by IP | floods on every indexer route (only candles are admission-controlled); anonymous WebSocket without caps; outbound fetches driven by on-chain metadata; content on the pulse origin; Swagger recon; auth guessing on the open support LB; bypass of zone rules via another Cloudflare tenant | high (botnet active during the audit) | DOS-001/003/007, INJ-001/002, API-001, K8S-008, CF-002 |
| A2 Distributed botnet | as A1 | defeats per-IP limits; 47 % of the 10-27 flood reached origin; chart-history brownout achievable with a handful of mint strings | demonstrated | DOS-001, CF-004, OBS-001 |
| A3 Malicious authenticated user (free signup) | Privy login (allow-list off) | unlimited accounts; keyed-RPC credit burn; bot spam up to 1 000/account; legacy wallet routes; slow-read slot exhaustion; AI prompt channels; share-image hosting | high | APP-003, API-006, TRD-008, TRD-004, DOS-005, FE-014 |
| A4 User abusing product features | as A3 | referral + rakeback upline exceeding 100 % of fee at Titan volume; points farming; MCP consent via native/loopback clients | low-medium | TRD-011, APP-006 |
| A5 Holder of a stolen session token | localStorage, session replay, edge analytics | indefinite refresh; trading within live entitlement; bot control; no sign-out-everywhere | medium | APP-001, FE-003/004, OBS-007 |
| A6 Holder of a service credential | ops token, internal token, Helius key (public), Cloudflare/Vercel tokens | enable live trading, read any user, flags/whitelist; pause live bots; ship a malicious SPA; DNS/WAF changes | medium | API-002/004, FE-001, SCM-003, IAM-001 |
| A7 Compromised dependency | npm/crates/PyPI/base images; actions by tag | fe build holds the team Vercel token; ops deploy action holds every secret; unpatched advisories; no signing | medium | SCM-005/006/008/009, FE-013 |
| A8 Malicious or compromised CI identity | any pushed branch reads repo-level secrets; unprotected ops `main`; prod environment without reviewers | cluster-admin kubeconfig, SOPS SP (decrypts everything), subscription Contributor, ops VM | medium | IAM-001/002, K8S-005, SCM-001/002 |
| A9 Compromised workload (any pod) | RCE/SSRF in public root pods, staging, or a testing-cluster tenant | unauthenticated Redis (command bus, leader lease, revocation keys), ClickHouse, monitoring plane, holmes; in st-* pods every secret via the environment | medium (no RCE demonstrated) | DB-001/002, K8S-001/004/009, INJ-008 |
| A10 Over-privileged insider | org owner, subscription Owner SPs, Grafana Admin (any employee), broad read-only DB roles, ops `full` tokens | everything; secret reveal; key ciphertext + KEK | low-medium | INF-001, K8S-009, DB-006/007, INF-005 |
| A11 Attacker reaching internal services through a public one | outbound fetches in the indexer, support webhook, GlitchTip monitors, holmes | internal HTTP reads cluster-wide; LLM over logs/configmaps | medium | INJ-001, INJ-008, INF-008 |

## 3. Trust boundaries and the threats that cross them

| Boundary | Threats | Preconditions | Impact | Present controls | Missing controls |
|---|---|---|---|---|---|
| Internet → edge | L7 floods, exploitation without WAF, challenge misfires on API clients | none | availability, recon | L7 DDoS managed, 2 IP rate limits, custom rules | managed WAF, origin authentication, caching, block-not-challenge |
| Edge → origin | interception/modification of JWTs, Privy tokens, trade bytes, raw keys, ops tokens (plaintext leg) | on-path position | confidentiality, integrity, funds | LB source ranges | origin TLS, AOP |
| Internet → open LBs | direct exploitation of Chatwoot/GlitchTip/Grafana/support/arena | none | foothold in the flat network | application auth | source ranges, Access |
| Anonymous → indexer/WS | resource exhaustion, outbound-fetch abuse, content injection, interest poisoning | none | availability, internal confidentiality | candle semaphores, CH query guards | admission on other routes, WS caps, outbound guard |
| Authenticated → st-api | slot exhaustion, RPC budget burn, bot spam, legacy key routes, AI injection | free signup | availability, cost | per-user windows, money bulkhead | allow-list/quotas, timeouts, shedding |
| Pod ↔ pod | command forgery via Redis, data-store access, monitoring tamper, secret theft via env | any foothold | total | — | NetworkPolicy, Redis auth, signed commands, per-pod secrets, non-root |
| Staging/testing ↔ prod | prod custody keys from staging; peered VNet to the prod data tier | staging/testing access | total custody | separate DB/CH/Redis | separate secrets, peering deny rules |
| CI/GitHub → cluster/cloud | secret exposure from any branch, unreviewed prod deploy, cluster-admin SA | repo write (no 2FA) | total | main-only environment | reviewers, least-privilege SA, OIDC, 2FA, scanning |
| Operator laptop → everything | device compromise → all tokens, admin cert, SOPS SP | device compromise | total | file permissions | short-lived credentials, PIM, cert rotation |
| Ops VM/MCP → platform | token leak (AI clients), console password, unpatched Next.js, plaintext origin | token/VM compromise | total | scopes, revocation, audit | throttling, expiry, TLS, patching, repo protection |
| Backend → third parties | aggregator transaction tampering, provider compromise | provider/MITM | funds (bounded) | simulation, finalized proofs, deny-lists | instruction allow-list, Privy policies |
| Browser ↔ third-party scripts/iframes/telemetry | replay capture, exfiltration via markdown images, iframe navigation | normal use | credentials, PII | Report-Only CSP, no XSS sinks | masking, enforced CSP, sandbox |

## 4. STRIDE per component (condensed)

| Component | Spoofing | Tampering | Repudiation | Information disclosure | Denial of service | Elevation |
|---|---|---|---|---|---|---|
| st-api | forged JWT if the key leaks (K8S-001); shared ops/internal tokens (API-002/004) | bot commands via Redis (DB-002) | admin audit log-only (OBS-008) | Swagger (API-001) | DOS-005, API-006 | ops-token routes grant live trading / view tokens (API-002) |
| st-indexerd | — | `/admin` state changes behind a weak compare (API-003); `/img` content (INJ-002) | no access log (OBS-004) | outbound fetch abuse (INJ-001) | DOS-001/003, INJ-003/007 | environment holds every secret (K8S-001) |
| st-ws-server | guest sessions; token in URL (APP-005) | — | — | tokens in edge analytics (OBS-007); public `/metrics` (API-005) | DOS-007/008 | environment holds every secret (K8S-001) |
| st-botd | unsigned commands (DB-002) | same | — | — | TRD-008; Redis hang (DOS-006) | — |
| st-ai / holmes | prompt injection (INJ-009); no auth on holmes (INJ-008) | live config writes (INJ-009) | — | cluster logs/configmaps (INJ-008) | LLM spend | st-ai env has all secrets (K8S-001) |
| st-mcpd | strong OAuth (verified) | — | — | — | good limits | consent auto-approve (APP-006) |
| Redis | no auth (DB-001) | any key/stream | — | all cached data | flush / OOM | leader and revocation keys |
| ClickHouse | shared admin user (DB-008) | destructive DDL | query log | query log | shared slots (DOS-004); no backups (INF-004) | access management enabled |
| Postgres/Supabase | one privileged role everywhere (DB-004) | anon DML if the Data API is on (DB-003) | — | all tables to RO roles (DB-007) | pool/timeouts (DOS-015) | BYPASSRLS |
| Cloudflare | any-tenant origin bypass (CF-002) | plaintext leg (CF-001) | 31-day retention (CF-011) | — | per-IP limits only (CF-004) | — |
| Kubernetes/Azure | cert-based admin, public API (K8S-006) | no admission (K8S-011) | no kube-audit (OBS-011) | Grafana/Loki SAs read all Secrets (K8S-009) | single replicas (DOS-009) | CI cluster-admin (K8S-005); Owner SPs (INF-001) |
| GitHub/CI | no 2FA (IAM-002) | unprotected ops main (SCM-001); mutable actions (SCM-005) | — | repo-level secrets (IAM-001) | — | SOPS SP decrypts everything |
| Frontend | replay captures secrets (FE-003) | headless signing (FE-005) | — | Helius key, env vars (FE-001/002) | retry storm (FE-007) | — |
| Ops control plane | no throttling (INF-005) | unprotected deploy (SCM-001) | audit missing IP | secret-reveal tool | — | `full` tokens, console password |

## 5. Likelihood × impact — the chains that matter (details in 16)

| Chain | Likelihood | Impact | Driver findings |
|---|---|---|---|
| AP-1 Repeat distributed flood → brownout / OOM | high (active) | availability, data gaps | DOS-001/003/007, CF-002/004, OBS-001 |
| AP-2 Workload foothold → Redis → forged bot commands → forced trades | medium | financial (live bots) | DB-001/002, K8S-004/008 |
| AP-3 Foothold in an st-* pod → custody keys → drain | medium | total financial | K8S-001, FE-006 |
| AP-4 Staging/testing access → prod custody keys | medium | total financial | K8S-002, INF-002 |
| AP-5 Repo writer or phished collaborator → repo secrets → SOPS SP / cluster-admin | medium | total | IAM-001/002/006, K8S-005, SCM-001 |
| AP-6 June history leak unrotated → offline key/session compromise | unknown (rotation unverified) | total | IAM-003 |
| AP-7 Interception on the CF→origin leg → token theft / substituted transaction | low-medium | financial, confidentiality | CF-001, FE-005, TRD-004 |
| AP-8 On-chain metadata → outbound fetch into the cluster → internal reads | medium | confidentiality, availability | INJ-001, K8S-004 |
| AP-9 Public support widget → impersonated identity → cross-account PII | medium (pending HMAC check) | confidentiality | INJ-004 |
| AP-10 Anon key + Data API → read/write any table | low-medium (unknowns) | total data | DB-003 |
| AP-11 Stolen session token → indefinite session | medium | account | APP-001, FE-003/004, OBS-007 |
| AP-12 Frontend supply-chain / deploy-token compromise → malicious SPA → wallet signing | low-medium | mass fund loss | SCM-003, FE-005, IAM-001 |

## 6. Assumptions and unknowns that shape the model

- No code-execution vulnerability was demonstrated in any service; chains AP-2/3/8 require one to exist
  somewhere in surfaces that run unpatched dependencies as root (Rails, Python, Rust, Next.js).
- The Supabase Data API state and anon-key exposure are unknown (AP-10).
- Rotation of the June-2026 leaked values is unknown (AP-6); an owner-run comparison is specified in 15.
- Chatwoot HMAC enforcement, Privy dashboard policies, Cloudflare bot/DDoS settings and Azure MFA/PIM are unknown.
- Cloudflare currently absorbs ~95 % of the botnet; the origin alone could not hold the same volume (06 §4).
