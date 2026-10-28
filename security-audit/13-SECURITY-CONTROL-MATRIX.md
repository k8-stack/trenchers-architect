# 13 — Security control matrix

States: **Verified present** (observed live or in the audited code/config), **Verified missing**,
**Partially implemented**, **Unknown / inaccessible**, **Not applicable**. A control is marked present only on
direct evidence, never on a document's claim.

| Domain | Expected control | Evidence found | State | Findings |
|---|---|---|---|---|
| **Edge** | DDoS L7 protection | managed ruleset active, fired in minute 1 of the incident | Verified present (default sensitivity; override unreadable) | CF-009 |
| | Managed WAF rulesets | no `http_request_firewall_managed` entrypoint | Verified missing | CF-003 |
| | Rate limiting per IP | two rules (600/10 s api+pulse; 40/10 s candles) | Partially implemented (IP only; WS/mcp none) | CF-004 |
| | Rate limiting per user/route/endpoint | not available on Pro; not at origin for most routes | Verified missing (origin) | CF-004, DOS-003/005 |
| | Bot management / SBFM | API auth error | Unknown / inaccessible | CF-009 |
| | TLS to visitors | always-HTTPS, TLS ≥ 1.2, 1.3 on | Verified present | — |
| | TLS to origin | `ssl=flexible` config rule on all API/WS/ops hosts | Verified missing | CF-001 |
| | Origin authentication (AOP / secret header) | none | Verified missing | CF-002 |
| | Origin IP restriction | 8 app LBs locked to CF CIDRs; 5 LBs open | Partially implemented | K8S-008 |
| | Edge caching of public data | `/img` + static only | Partially implemented | CF-007 |
| | DNSSEC | pending | Verified missing | CF-008 |
| | Security event retention/export | 31 d, no export | Partially implemented | CF-011 |
| | Edge alerting (notifications) | unreadable | Unknown / inaccessible | OBS-005 |
| **Authentication** | Identity-provider token verification | Privy ES256 iss/aud, leeway 0 | Verified present | — |
| | Session token algorithm pinning | HS256 pinned in 3 verifiers | Verified present | — |
| | Session revocation / logout-everywhere | only at account deletion | Verified missing | APP-001 |
| | Bounded session lifetime | 24 h token but indefinite sliding refresh | Partially implemented | APP-001 |
| | Auth brute-force limits | 20/min/IP, per-user refresh | Verified present | — |
| | Login allow-list | `LOGIN_WHITELIST_ENFORCED=false` in prod | Verified missing (disabled) | APP-003 |
| | Token transport | bearer header; WS `?token=` in URL | Partially implemented | APP-005, FE-004, OBS-007 |
| | Token storage (browser) | localStorage | Verified missing (secure storage) | FE-004 |
| | MFA for operators (GitHub/Azure) | org 2FA not required; Azure MFA unknown | Verified missing (GitHub) / Unknown (Azure) | IAM-002, INF-001 |
| **Authorization** | Object-level ownership checks | AuthUser + owner scoping on sampled routes | Verified present | APP-007 (hardening) |
| | Function-level separation of admin routes | ops-token stack on the public host; JWT-admin stack inert | Partially implemented | API-002 |
| | Service-to-service authentication | static shared tokens | Partially implemented | API-002/004, API-003 |
| | Internal routes not internet-reachable | 24 `/internal/*` + 6 indexer `/admin/*` on public listeners | Verified missing | API-003/004 |
| | MCP tool authorization | deny-by-default policy; approvals for money | Verified present | APP-006 (consent) |
| | Support-agent identity binding | client-writable identifier | Verified missing (pending HMAC check) | INJ-004 |
| **Input validation** | SQL/ClickHouse parameterisation or validation | bound params; base58 gates | Verified present | DB-010 (hardening) |
| | Outbound-request (SSRF) guard | present in MCP CIMD only; absent in indexer fetches | Partially implemented | INJ-001 |
| | Served content-type control on proxied images | upstream type passed through | Verified missing | INJ-002 |
| | Bounded request bodies | 1 MiB st-api; indexer batch limits; metadata fetch unbounded; WS frames 64 MiB | Partially implemented | INJ-003, DOS-007 |
| | On-chain parser robustness | bounds-checked, no reachable panics | Verified present | RS-001 (catch_unwind) |
| | Numeric safety | checked/saturating in reviewed paths; overflow-checks off | Partially implemented | RS-001, TRD-006/007 |
| | Client-IP header trust | CF-Connecting-IP only | Verified present | CF-002 (residual) |
| | Fail-closed configuration defaults | environment defaults to development | Verified missing | API-001 |
| **Availability** | Admission control on expensive routes | candle pages only | Partially implemented | DOS-001/003 |
| | Request timeouts / load shedding | none in any service | Verified missing | DOS-005 |
| | WebSocket connection/frame/subscription caps | partial (rooms, pulse sessions, buffers) | Partially implemented | DOS-007 |
| | Dependency timeouts (Redis) | absent in st-api/ws/botd | Verified missing | DOS-006 |
| | Database query guards | CH per-query guards; PG pool bounds | Verified present | DOS-004 (bulkheads), DOS-015 |
| | Data-tier bulkheads | shared CH user/profile | Verified missing | DOS-004 |
| | Redundancy for critical workloads | single indexer/botd/Redis/CH | Verified missing | DOS-009 |
| | Client retry discipline | 429 gate only; fix unmerged | Partially implemented | FE-007/008 |
| | Backups and restore drills | CH none; Redis volatile; Supabase unknown | Verified missing (CH) / Unknown (PG) | INF-004 |
| **Data protection** | Database least privilege | one privileged role for all services | Verified missing | DB-004 |
| | Row-level security / API exposure | 108 tables without RLS, anon grants | Verified missing | DB-003 |
| | Redis authentication and ACL | none | Verified missing | DB-001 |
| | Message-bus integrity (bot commands) | unsigned | Verified missing | DB-002 |
| | ClickHouse access separation | shared admin user | Partially implemented (wallet-tracker split) | DB-008 |
| | Encryption in transit inside the cluster | plain HTTP/Redis/gRPC | Verified missing | DB-008, K8S-004 |
| | Key management for custody | env-var KEK; no AAD; no rotation | Partially implemented | DB-006 |
| | Column-level protection of key material | readable by broad roles | Verified missing | DB-006/007 |
| | Object-storage access scoping | account keys; public containers | Partially implemented | DB-012, K8S-010 |
| **Secrets** | Secrets encrypted at rest in git | SOPS with Key Vault keys | Verified present | — |
| | Per-workload secret scoping | one shared Secret into 8 workloads | Verified missing | K8S-001 |
| | Environment separation of secrets | staging = prod values | Verified missing | K8S-002 |
| | Rotation after exposure | unevidenced for custody/JWT/Privy | Unknown (likely missing) | IAM-003 |
| | Secret scanning / push protection | disabled | Verified missing | IAM-002 |
| | No secrets in frontend bundles | Helius key present | Verified missing | FE-001/002 |
| | Secret masking in telemetry | replay unmasked | Verified missing | FE-003 |
| **Kubernetes** | Network policies | none | Verified missing | K8S-004 |
| | Pod security (non-root, caps, rootfs) | 6 workloads hardened; core services root | Partially implemented | K8S-007 |
| | Admission control / PSA | none | Verified missing | K8S-011 |
| | RBAC least privilege | CI SA cluster-admin; Grafana/Loki read all Secrets; default SAs fine | Partially implemented | K8S-005/009 |
| | API server access restriction | public, no authorized ranges, local accounts | Verified missing | K8S-006 |
| | Image immutability | app images by SHA; third-party by tag | Partially implemented | K8S-012 |
| | Image signing / provenance | none | Verified missing | SCM-006 |
| | Node patching | images up to 2.5 months old | Partially implemented | INF-003 |
| | Runtime threat detection | Defender for Containers Standard on prod | Verified present (staging cluster Free) | SCM-012 |
| **Cloud IAM** | Least-privilege cloud identities | Owner/Contributor SPs; Crypto Officer | Verified missing | INF-001, IAM-006 |
| | Short-lived / federated CI credentials | static SP secret, static kubeconfig | Verified missing | IAM-001, K8S-005 |
| | Workstation credential hygiene | plaintext tokens in shell rc | Verified missing | IAM-005 |
| | VNet segmentation prod ↔ test | full peering | Verified missing | INF-002 |
| | Metadata service protection | not blocked | Verified missing | INF-007 |
| **CI/CD** | Branch protection on deployable branches | st main/dev yes (thin); fe no required checks; ops none | Partially implemented | SCM-001/002/003 |
| | Environment-scoped deploy secrets with reviewers | main-only env; no reviewers; repo-level copies | Partially implemented | IAM-001, SCM-002 |
| | Action pinning | credential-bearing st deploy jobs pinned; ops/ci by tag | Partially implemented | SCM-005 |
| | Script-injection hygiene | one sink (secretless) | Verified present (one gap) | SCM-004 |
| | Dependency vulnerability gating | fe audit `\|\| true`; cargo-audit unscheduled; no CodeQL | Verified missing | FE-013, SCM-008, SCM-013 |
| | Dockerfile hardening | no `USER`, tag bases | Verified missing | SCM-007 |
| | AI-assisted automation constraints | fe autofix well constrained | Verified present | SCM-016 |
| **Frontend** | XSS sinks absent | none found | Verified present | — |
| | Open-redirect protection | strict | Verified present | — |
| | CSP enforced | Report-Only | Verified missing | FE-011 |
| | Clickjacking protection | XFO SAMEORIGIN; `/connect/*` DENY | Verified present | — |
| | Source maps withheld | 403 | Verified present | — |
| | Third-party iframe containment | no sandbox | Verified missing | FE-010 |
| | Transaction intent verification before signing | none | Verified missing | FE-005 |
| | Delegated-signer policy | none in code; dashboard unknown | Unknown / likely missing | FE-006 |
| **Observability / IR** | Request-rate / concurrency / shed alerts | none | Verified missing | OBS-001 |
| | Memory pressure paging | thresholds mis-tuned | Partially implemented | OBS-002/003 |
| | Origin access logs with client identity | none at indexer | Verified missing | OBS-004 |
| | Auth-failure / authz-denial alerts | MCP/WS only | Partially implemented | OBS-013 |
| | Durable admin audit | table unused | Verified missing | OBS-008 |
| | Kubernetes audit logging | no diagnostic settings | Verified missing | OBS-011 |
| | Monitoring-of-monitoring | dead-man switch healthy; Tempo dead; alert fatigue | Partially implemented | OBS-009 |
| | Monitoring-plane access control | Grafana public, all Admin; Loki/Alertmanager open in-cluster | Verified missing | K8S-009 |
| | Incident runbooks for edge floods | none | Verified missing | OBS-014 |
| | Post-incident configuration consistency (GitOps) | drift present | Verified missing | OBS-012 |
| **Ops control plane** | Token scopes, hashing, revocation | present and verified live | Verified present | — |
| | Failed-auth throttling | none | Verified missing | INF-005 |
| | Token expiry policy | optional | Partially implemented | INF-005 |
| | Deploy governance | unprotected main | Verified missing | SCM-001 |
| | Patch currency | critical advisories | Verified missing | SCM-009 |
| **Third parties** | Privy policies / key quorum | unknown | Unknown / inaccessible | FE-006 |
| | Chatwoot identity validation | unknown (likely off) | Unknown / likely missing | INJ-004 |
| | Supabase Data API state / PITR | unknown | Unknown / inaccessible | DB-003, INF-004 |
| | Helius key restrictions | unknown | Unknown / inaccessible | FE-001 |
| | Vercel env scopes / deployment protection | unknown | Unknown / inaccessible | FE-020 |

## Addendum (2026-10-28)

Ten new control rows (operator and agent security, unattended AI automation, edge change management, test/prod
parity, email/domain, privacy, sanctions, business continuity, trading adversaries, identity lifecycle) are in
`17-GAP-ANALYSIS-2026-10-28.md` §7.
