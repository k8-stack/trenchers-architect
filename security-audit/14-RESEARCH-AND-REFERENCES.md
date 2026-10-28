# 14 — Research and references

Compiled by the research specialist on 2026-10-27 and reproduced here verbatim (source: `_work/research.md`).
Conventions: "page: <date>" is the last-updated date shown on the page when fetched; "undated" means the page
shows none; "(not fetched)" means a stable source cited from prior knowledge whose date was not re-verified
today (lower confidence). Items marked **[V]** were read from the live page on 2026-10-27. Section 0 contains
dependency leads that were routed to the supply-chain and trading specialists (see SCM-008, RS-001).

How the research informed the audit: the Cloudflare Pro eligibility facts (§6) set the boundary between
"configuration gap" (managed WAF undeployed, AOP possible after fixing flexible SSL, single DDoS override,
caching rules available) and "plan limitation" (IP-only rate-limit characteristics, two rules, no bot score,
no API Shield, no JA3/JA4), which is reflected in CF-001…CF-013 and the roadmap. OWASP Top 10:2025 / API
Top 10:2023 / CWE ids are used in every register entry. Kubernetes/AKS guidance (§7) underpins K8S-004…011;
GitHub Actions hardening (§9) underpins IAM-001/002 and SCM-002…005; the RustSec/npm advisories (§0, §9)
underpin SCM-008…011 and FE-013; the glibc/jemalloc and tower/axum overload references (§11) underpin
DOS-001…010; the Supabase RLS/Data-API references underpin DB-003.

---

## 0. Leads from the research that touch the repo (for the lead to route; NOT audited by me)

A read-only `awk` over `solana-terminal/Cargo.lock` (snapshot 894447e) against RustSec pages fetched today gave these version leads. They are PLAUSIBLE-NEEDS-VALIDATION (lockfile presence is not reachability).

| Crate (lock version) | Advisory | Fixed in | Note |
|---|---|---|---|
| h2 0.4.14 | RUSTSEC-2026-0258 "unbounded empty DATA frames" (2026-08-18, low, DoS) | >=0.4.16 | h2 sits under hyper/axum on every public listener (HTTP/2 only if enabled; behind CF flexible, CF->origin is HTTP/1.1, so reachability probably low). |
| rustls 0.23.40 | RUSTSEC-2026-0285 (2026-09-14, medium 5.3, TLS1.3 level-boundary); 0349 (2026-10-14, client ServerHello downgrade, needs resumption); 0346 (medium, Debug impls expose TLS secrets); 0348 (brotli cert decompression 1 GiB pre-auth) | >=0.23.45 (0285) / >=0.23.46 (0349) | Check which services use rustls clients (reqwest/sqlx/redis TLS) and whether any log `{:?}` of client session values (0346). |
| ed25519-dalek 1.0.1 | RUSTSEC-2022-0093 double-public-key signing oracle | >=2.0 | Almost certainly transitive via solana-sdk 2.3.1/solana-keypair; matters only if code builds keypairs from decoupled secret/public halves. Check how bot signer keys are loaded. |
| curve25519-dalek 3.2.0 and 4.1.3 | RUSTSEC-2024-0344 timing variability (Scalar sub) | >=4.1.3 | 3.2.0 is the transitive Solana copy; local timing only, Informational. |
| tokio 1.52.3 | RUSTSEC-2026-0384 (2026-10-22) affects ONLY tokio 1.54.0 (yanked) | 1.54.1 | Lock is 1.52.3 => NOT affected. Do not let `cargo update` land 1.54.0; run `cargo audit` to confirm. |
| sqlx 0.8.6 | RUSTSEC-2024-0363 | >=0.8.1 | Fixed. (Negative finding.) |
| axum 0.7.9 + 0.8.9, hyper 1.10.1, time 0.3.47, openssl 0.10.80, tower-http 0.6.11, jsonwebtoken 9.3.1, redis 0.27.6 | none open found on RustSec pages (axum/redis/jsonwebtoken/clickhouse package pages 404 = no advisories listed) | n/a | Two axum majors in tree (0.7.9 and 0.8.9): find which crate pins 0.7 (dead-weight DefaultBodyLimit semantics differ). time 0.3.47 is the post-RUSTSEC-2026-0009 line. |

Frontend: `react-server-dom-*` / RSC CVEs (CVE-2025-55182 et al.) do NOT apply to a client-only Vite SPA; they DO apply to the apex Next.js marketing site and trenchers-ops (Next.js) if they use App Router/server functions -> check their React/Next versions (see 9b).

---------------------------------------------------------------------------------------------------
## 1. OWASP Top 10:2025

Published as OWASP Top 10:2025 at https://top10.owasp.org/2025 (page shows no publication date; copyright 2021-2025). Final category list **as fetched today**:

A01 Broken Access Control | A02 Security Misconfiguration | A03 Software Supply Chain Failures | A04 Cryptographic Failures | A05 Injection | A06 Insecure Design | A07 Authentication Failures | A08 Software or Data Integrity Failures | A09 Security Logging and Alerting Failures | A10 Mishandling of Exceptional Conditions.

Changes vs 2021 (from the category names; the page itself does not enumerate them): Security Misconfiguration rises to A02 (2021: A05); "Vulnerable and Outdated Components" widens to **Software Supply Chain Failures** (A03; covers build/CI/registry/dependency compromise); Cryptographic Failures drops to A04; Injection to A05; Insecure Design to A06; "Identification and Authentication Failures" becomes **Authentication Failures**; "Security Logging and Monitoring Failures" becomes **Logging and Alerting Failures** (alerting is now explicit); **Mishandling of Exceptional Conditions** (A10) is new (failing open, unhandled errors, resource exhaustion on error paths); SSRF (A10:2021) is folded away (no standalone category).

| Source | URL | Date | Topic | Platform checks |
|---|---|---|---|---|
| OWASP Top 10:2025 index | https://top10.owasp.org/2025 | undated (v2025) | master taxonomy | Map every finding to A01-A10:2025 IDs. |
| A01:2025 Broken Access Control | https://top10.owasp.org/2025/A01_2025-Broken_Access_Control/ (not fetched) | undated | BOLA/BFLA, /internal/* | 21 `/internal/*` routes internet-reachable; per-resource owner checks on bots/wallets/positions routes. |
| A03:2025 Software Supply Chain Failures | https://top10.owasp.org/2025/A03_2025-Software_Supply_Chain_Failures/ (not fetched) | undated | CI, deps, images | cluster-admin CI SA; unpinned actions; GHCR tag-only deploys; lockfile + minimumReleaseAge. |
| A09:2025 Logging and Alerting Failures | https://top10.owasp.org/2025/A09_2025-Security_Logging_and_Alerting_Failures/ (not fetched) | undated | logging | indexerd logs lack client IP/UA (confirmed in incident); alert routes for auth failures. |
| A10:2025 Mishandling of Exceptional Conditions | https://top10.owasp.org/2025/A10_2025-Mishandling_of_Exceptional_Conditions/ (not fetched) | undated | fail-open, OOM on error | unwrap/expect on request paths; retry amplification (FE aborts at 20s and re-requests); 503 vs hang under semaphore saturation (PR #4049). |
| A02:2025 Security Misconfiguration | https://top10.owasp.org/2025/A02_2025-Security_Misconfiguration/ (not fetched) | undated | env/CF/K8s config | `ST__SERVER__ENVIRONMENT` unset -> dev mode; ssl=flexible rule; no netpol/PSA. |

---------------------------------------------------------------------------------------------------
## 2. OWASP API Security Top 10:2023 (still the current edition; confirmed list)

Source: https://api-security.owasp.org/editions/2023/en/0x11-t10 (page: undated). Fetched list below matches.

| ID | Category | One platform check (this stack) |
|---|---|---|
| API1:2023 | Broken Object Level Authorization | For every route taking `{mint}`, `{bot_id}`, `{wallet}`, `{order_id}`, prove the handler binds the object to the JWT subject (st-api bots/wallets/positions; `/internal/*` bypass). |
| API2:2023 | Broken Authentication | JWT validation (alg pinning, exp, aud/iss; jsonwebtoken 9.3.1 defaults), Privy token verification, login whitelist (`LOGIN_WHITELIST_ENFORCED=false`), auth-route rate limits (prior M3). |
| API3:2023 | Broken Object Property Level Authorization | Serde structs on update routes: mass assignment (`deny_unknown_fields`/field allowlist) on bot config, user prefs, flags; response structs leaking internal fields (CWE-915, CWE-213). |
| API4:2023 | Unrestricted Resource Consumption | THE incident class: `/candles` unbounded `limit`/`to`, per-IP only limits (CF Pro = IP-only, 2 rules), semaphores in #4049; check body limits, ClickHouse `max_execution_time/max_memory_usage` per user profile, WS subscribe fan-out. |
| API5:2023 | Broken Function Level Authorization | Admin/ops/flag routes (`platform_*`, ops service token, shared OPS_SERVICE_TOKEN M6); method-level checks on st-mcpd tools. |
| API6:2023 | Unrestricted Access to Sensitive Business Flows | Signup/login whitelist, referral/points farming, paper-bot credit, trade submit rate per user, WS firehose scraping (anonymous WS). |
| API7:2023 | Server Side Request Forgery | Any server-side fetch of user-supplied URL (token image proxy/IPFS gateway, webhooks, MCP tools); AKS node IMDS 169.254.169.254 reachable from pods (no netpol) -> block egress to it. |
| API8:2023 | Security Misconfiguration | CF Flexible leg, CORS (M7), `/metrics` + swagger public (M1/M2), CSP report-only, open LBs (grafana, glitchtip, chatwoot). |
| API9:2023 | Improper Inventory Management | Public LB inventory vs CF-locked; staging/arena-gateway-public open; old API versions; `/internal/*` enumeration from OpenAPI. |
| API10:2023 | Unsafe Consumption of APIs | Helius/Jupiter/Pump/Privy/Supabase responses trusted without bounds; webhook ingestion; third-party data rendered in FE (XSS via token name/metadata). |

---------------------------------------------------------------------------------------------------
## 3. OWASP WSTG / ASVS / Cheat Sheets

Version facts verified today: **ASVS 5.0.0 is the current stable release, published 30 May 2025** (https://asvs.owasp.org/). **WSTG: v4.2 is current stable; v5.0 is in development** (`wstg.owasp.org/latest`) (https://owasp.org/www-project-web-security-testing-guide/, undated).

| Source | URL | Date | Topic | Platform checks |
|---|---|---|---|---|
| OWASP ASVS 5.0.0 | https://asvs.owasp.org/ | released 2025-05-30 | verification baseline (L1/L2/L3) | Use L2 as the target for st-api + FE; chapters used: Encoding & Sanitization, Authentication, Session/Token mgmt, Access Control, API & Web Service, Configuration, Secure Communication, Logging, Business Logic. Cite requirement IDs (v5.0.0-x.y.z) in findings. |
| OWASP WSTG 4.2 | https://owasp.org/www-project-web-security-testing-guide/ | undated; stable 4.2 | test catalogue (authz, config, session, API, client-side) | WSTG-CONF (HTTP methods, HSTS, CORS), -ATHN, -ATHZ, -SESS (JWT in localStorage), -BUSL, -CLNT (CSP, WebSocket, postMessage) as the "what a pentest would try" cross-check. |
| Cheat Sheet: Denial of Service | https://cheatsheetseries.owasp.org/cheatsheets/Denial_of_Service_Cheat_Sheet.html | undated | app-level DoS | (1) cheap-input-first validation before ClickHouse work; (2) request size caps + read timeouts (slowloris); (3) per-user concurrency limits, not only IP. |
| Cheat Sheet: REST Security | https://cheatsheetseries.owasp.org/cheatsheets/REST_Security_Cheat_Sheet.html (not fetched) | undated | REST hygiene | HTTP method allowlists, content-type enforcement, 401/403/404 consistency, no secrets in URLs. |
| Cheat Sheet: WebSocket Security | https://cheatsheetseries.owasp.org/cheatsheets/WebSocket_Security_Cheat_Sheet.html (not fetched) | undated | WS | Origin check on upgrade (CSWSH), auth on connect not only on message, message size caps, per-connection subscribe limits, idle timeouts (CF closes idle WS; need heartbeat). |
| Cheat Sheet: JSON Web Token for Java (generic JWT) | https://cheatsheetseries.owasp.org/cheatsheets/JSON_Web_Token_for_Java_Cheat_Sheet.html (not fetched) | undated | JWT | alg pinning, token sidechannel/storage (localStorage vs HttpOnly cookie, prior H3), revocation, short exp. |
| Cheat Sheet: Secrets Management | https://cheatsheetseries.owasp.org/cheatsheets/Secrets_Management_Cheat_Sheet.html (not fetched) | undated | secrets | SOPS key custody (age/KMS), K8s Secrets not encrypted with CMK, rotation of keys exposed in git history (prior C1). |
| Cheat Sheet: Kubernetes Security | https://cheatsheetseries.owasp.org/cheatsheets/Kubernetes_Security_Cheat_Sheet.html | undated | K8s | PSS enforcement, non-root + read-only rootfs, NetworkPolicy, ResourceQuota, audit logging, secrets encryption at rest. |
| Cheat Sheet: Docker Security | https://cheatsheetseries.owasp.org/cheatsheets/Docker_Security_Cheat_Sheet.html (not fetched) | undated | containers | USER non-root, drop caps, no `--privileged`, digest pin, minimal base (all st-* run as root now). |
| Cheat Sheet: CI/CD Security | https://cheatsheetseries.owasp.org/cheatsheets/CI_CD_Security_Cheat_Sheet.html | undated | pipelines | protected branches, no privileged runner, temp creds, sign artifacts, least-privilege deploy identity (CI = cluster-admin today). |
| Cheat Sheet: Content Security Policy | https://cheatsheetseries.owasp.org/cheatsheets/Content_Security_Policy_Cheat_Sheet.html (not fetched) | undated | CSP | move Report-Only -> enforcing, nonce/hash for inline, `connect-src` allowlist for api/ws hosts, `frame-ancestors`. |
| Cheat Sheet: Clickjacking Defense | https://cheatsheetseries.owasp.org/cheatsheets/Clickjacking_Defense_Cheat_Sheet.html (not fetched) | undated | framing | `frame-ancestors 'none'`/X-Frame-Options on beta.trenchers.ai, ops, grafana (trade-confirm buttons). |
| Cheat Sheet: Logging | https://cheatsheetseries.owasp.org/cheatsheets/Logging_Cheat_Sheet.html (not fetched) | undated | logs | log client IP (CF-Connecting-IP trusted only from CF ranges), auth events, no secrets/JWTs in logs. |
| Cheat Sheet: Authorization / Mass Assignment / SSRF / Input Validation | https://cheatsheetseries.owasp.org/ (not fetched) | undated | misc | Mass Assignment sheet for CWE-915; SSRF sheet for image/webhook fetchers. |

---------------------------------------------------------------------------------------------------
## 4. MITRE ATT&CK and CWE

ATT&CK: https://attack.mitre.org/matrices/enterprise/containers/ shows **ATT&CK content v20.0** (site 5.2.0) (page: v20.0). Technique IDs below confirmed on the Containers matrix unless marked.

| Technique | ID | On Containers matrix (V) | Platform mapping / check |
|---|---|---|---|
| Exploit Public-Facing Application | T1190 | yes | st-api/indexerd/mcpd/ws public LBs; Next.js/React RSC on ops/apex. |
| Endpoint Denial of Service | T1499 | yes | candle flood OOM-loop; app-layer limits. |
| Network Denial of Service | T1498 | yes | volumetric; CF L7 DDoS (12.5M challenged/2.3M blocked in 24h). |
| Resource Hijacking | T1496 (.001 compute, .002 bandwidth) | yes | cryptominer risk from root pods/cluster-admin CI; egress allowlist. |
| Valid Accounts | T1078 (.001 default, .003 local) | yes | default SA tokens; AKS local accounts; leaked `.env.frankfurt` creds. |
| Container Administration Command | T1609 | yes | kubectl exec via cluster-admin CI SA. |
| Escape to Host | T1611 | yes | root + NET_ADMIN/IPC_LOCK caps on ClickHouse; no PSS. |
| Deploy Container | T1610 | yes | any identity able to create pods = cluster-admin CI SA; admission policy absence. |
| Unsecured Credentials | T1552 (.001 files, .007 Container API) | yes | secrets in git history; SA token automount; kubectl get secrets. |
| Steal Application Access Token | T1528 | yes | JWT in localStorage (XSS -> token theft); Privy tokens. |
| Use Alternate Authentication Material: Application Access Token | T1550.001 | yes | stolen JWT replay; SA token reuse. |
| Network Service Discovery | T1046 | yes | no netpol -> pod can scan Redis/CH/PG. |
| Container and Resource Discovery | T1613 | yes | enumeration with default SA. |
| Additional Container Cluster Roles | T1098.006 | yes | RBAC escalation via CI SA. |
| Implant Internal Image / Malicious Image | T1525 / T1204.003 | yes | GHCR push credentials; tag mutability. |
| Container Orchestration Job | T1053.007 | yes | CronJob persistence. |
| Supply Chain Compromise | T1195 (.001/.002) | Enterprise matrix (not on containers page) (not fetched) | npm/cargo/actions; Shai-Hulud class. |
| Lateral Tool Transfer | T1570 | Enterprise matrix (not fetched) | kubectl cp / curl from pods. |
| Brute Force / Credential Stuffing | T1110 (.003/.004) | yes | login rate limits. |

MITRE CWE: CWE version 4.20 dated 2026-04-30 (page: https://cwe.mitre.org/data/definitions/1395.html shows CWE-1395 = "Dependency on Vulnerable Third-Party Component"). Other IDs are cited from the standard list (names not individually re-fetched today).

| CWE | Name (standard) | Map to |
|---|---|---|
| 400 / 770 / 799 / 834 | Uncontrolled Resource Consumption / Allocation Without Limits / Improper Control of Interaction Frequency / Excessive Iteration | candle flood, WS subscribe fan-out, unbounded `limit` |
| 285 / 862 / 863 / 639 | Improper Authorization / Missing Authorization / Incorrect Authorization / IDOR (Authorization Bypass via User-Controlled Key) | BOLA/BFLA, `/internal/*` |
| 287 / 307 / 522 / 798 | Improper Authentication / Excessive Auth Attempts / Insufficiently Protected Credentials / Hard-coded Credentials | login, `.env` in git |
| 311 / 319 | Missing Encryption of Sensitive Data / Cleartext Transmission | CF flexible leg (CWE-319), Redis/CH/PG in-cluster TLS |
| 918 / 20 / 89 / 79 | SSRF / Improper Input Validation / SQL Injection / XSS | ClickHouse query building, sqlx dynamic SQL, FE rendering |
| 209 / 532 | Error message info exposure / Sensitive info in log | verbose errors, JWTs in logs |
| 250 / 269 | Execution with Unnecessary Privileges / Improper Privilege Management | root pods, cluster-admin CI |
| 1104 / 1395 | Unmaintained third-party component / Dependency on Vulnerable Third-Party Component | ed25519-dalek 1.x, curve25519 3.x lock entries |
| 915 / 362 | Mass assignment (Improperly Controlled Modification of Dynamically-Determined Object Attributes) / Race condition (TOCTOU) | update routes; balance/credit/paper-SOL double spend |

---------------------------------------------------------------------------------------------------
## 5. NIST / CISA

| Source | URL | Date | Topic | Platform checks |
|---|---|---|---|---|
| NIST CSF 2.0 (CSWP 29) | https://csrc.nist.gov/pubs/cswp/29/the-nist-cybersecurity-framework-csf-20/final | page: final published 2024-02-26 | six functions Govern/Identify/Protect/Detect/Respond/Recover | Use GV (roles, ownership), DE.CM (continuous monitoring: client IP in logs, WAF events), RS.MA (incident mgmt: TRE-8292 post-mortem as sample), RC.RP (recovery plan; ClickHouse has NO backups). |
| NIST SP 800-61 Rev. 3 "Incident Response Recommendations and Considerations for Cybersecurity Risk Management: A CSF 2.0 Community Profile" | https://csrc.nist.gov/pubs/sp/800/61/r3/final | April 2025 (supersedes Rev.2, Aug 2012) | IR lifecycle mapped to CSF | Check runbook exists for flood, key compromise, CI compromise; evidence preservation (Cloudflare events kept only 31 days on Pro!); on-call/pager coverage. |
| CISA Secure by Design | https://www.cisa.gov/resources-tools/resources/secure-by-design | revised 2023-10-25 (orig. Apr 2023) | 3 principles: take ownership of customer security outcomes; radical transparency/accountability; lead from the top | Defaults: dev-mode-when-unset env is the inverse of secure-by-default; MFA/whitelist defaults. |
| CISA Product Security Bad Practices v2.0 | https://www.cisa.gov/resources-tools/resources/product-security-bad-practices | v2.0 revised 2025-01-17 (v1.0 Oct 2024) | categories: Product Properties; Security Features; Organizational Processes | hardcoded creds, memory-unsafe (Rust good), default passwords, no MFA, no VDP/security.txt. |
| NSA/CISA Kubernetes Hardening Guide | cisa.gov page returned 404; vendor/Kubernetes blog confirms **v1.2, Aug 2022** is latest found (WebSearch; no newer release surfaced) | Aug 2022 | pod security, network separation, authn/z, audit, upgrades | non-root, immutable fs, netpol default-deny, disable SA automount, etcd encryption, audit logs. Cite as v1.2 and flag "no newer rev found". |

---------------------------------------------------------------------------------------------------
## 6. Cloudflare (developers.cloudflare.com) - plan eligibility for PRO

All **[V]** entries fetched 2026-10-27.

| Source | URL | Date | Topic | PRO-eligibility facts / Platform checks |
|---|---|---|---|---|
| Custom rules | https://developers.cloudflare.com/waf/custom-rules/ | page: Oct 16, 2026 | custom WAF rules | **[V] Pro = 20 custom rules, 2 zone custom rulesets, no regex**, actions all except Log (Free 5, Business 100 w/ regex, Ent 1000). Check: current rule count vs 20; regex (`matches`) rules cannot exist on Pro -> rules written as `wildcard`/`contains`; no account-level rulesets. |
| Rate limiting rules | https://developers.cloudflare.com/waf/rate-limiting-rules/ | page: Aug 25, 2026 | rate limiting | **[V] Pro = 2 rules; counting characteristic = IP only; period up to 1 min (Free 10 s, Business 10 min); mitigation timeout up to 1 h; no custom counting expression; no cache exclusion.** Headers/cookies/JSON field/JA3-JA4/Path/ASN counting = Enterprise Advanced Rate Limiting only. Check: the 2 existing rules (600/10s api+pulse; 40/10s candles) already consume the quota -> any new per-endpoint limit must be done at origin (per-user tower layer) or by merging expressions (the 600/10s rule's expression can OR hosts only). IP-only counting is defeated by botnets/rotating residential IPs. |
| HTTP DDoS managed ruleset | https://developers.cloudflare.com/ddos-protection/managed-rulesets/http/ | page: Apr 15, 2026 | L7 DDoS | **[V] Customers other than Enterprise can create ONE override (action/sensitivity), applying to all traffic, no custom expression.** Override overrides (override-parameters page, Apr 15 2026): actions Block / Managed Challenge / Interactive Challenge / Log (Log = Enterprise Advanced DDoS only); sensitivity High (default)/Medium/Low/Essentially Off. So Pro CAN tune sensitivity/action once, zone-wide, not per path. |
| DDoS how it works | https://developers.cloudflare.com/ddos-protection/about/how-ddos-protection-works/ | page: Apr 15, 2026 | detection is async/out-of-path | Thresholds not published; asynchronous => first seconds of a flood reach origin. |
| WAF managed rules | https://developers.cloudflare.com/waf/managed-rules/ | page: Sep 8, 2026 | managed rulesets | **[V] Cloudflare Managed Ruleset: Pro YES (Free no). OWASP Core Ruleset: Pro YES. Exposed Credentials Check: Pro yes (deprecated).** Phase `http_request_firewall_managed`. Check: lead found NO managed ruleset deployed -> an available Pro capability is unused. |
| Deploy managed ruleset via API | https://developers.cloudflare.com/waf/managed-rules/deploy-api/ | page: Apr 16, 2026 | rulesets API | GET `/zones/{id}/rulesets/phases/http_request_firewall_managed/entrypoint` (404 = none, matches lead's finding); create with POST `/zones/{id}/rulesets` kind=zone, rule action=execute, `action_parameters.id` = `efb7b8c949ac4650a09736fc376e9aee` (Cloudflare Managed Ruleset), expression `true`. Start in Log? NOT available on Pro for DDoS; for WAF managed use per-rule action override to `log`; verify in docs before deploy. Remediation text only; do not implement. |
| Bot Fight Mode | https://developers.cloudflare.com/bots/get-started/bot-fight-mode/ | page: Aug 3, 2026 | free bot | Cannot be skipped by WAF/Page rules; **may challenge API or mobile traffic**; JS detections auto-on, CSP needs config. Check which bot product is on for the zone (API returned auth error). |
| Super Bot Fight Mode | https://developers.cloudflare.com/bots/get-started/super-bot-fight-mode/ | page: Aug 3, 2026 | Pro bot | **[V] Included in Pro:** Definitely Automated / Likely Automated actions, Verified Bots, Static Resource Protection, JS Detections. Whole-domain only (no endpoint scoping); exceptions only via Skip rules; "may challenge API or mobile app traffic"; keep Definitely Automated = Allow when using Cloudflare Tunnel (websocket bad handshake). Likely-Automated is a Pro option (Business/Ent for some). Rulesets API edits not supported. Explains CORS-less 429/challenge HTML seen by browser fetch clients on api.* hosts. |
| Bots overview | https://developers.cloudflare.com/bots/get-started/ | page: Apr 15, 2026 | BM = Enterprise | Bot Management (scores, JA3/JA4) is Enterprise. |
| Challenge types / Cloudflare challenges | https://developers.cloudflare.com/cloudflare-challenges/ | page: Apr 15, 2026 | challenge | Page gives no API guidance; managed challenge needs a JS-capable browser: non-browser clients (bots, curl, mobile SDK, MCP clients) and cross-origin `fetch` get an HTML challenge with no CORS headers. Check: do FE api/ws/pulse hosts use `managed_challenge` action on rules that match legit XHR? (observed 12.5M managed_challenge on pulse-production). Use `block`/rate-limit for API paths, challenge only for HTML pages. |
| API Shield | https://developers.cloudflare.com/api-shield/ | page: Aug 19, 2026 | API security | **[V] "API Security products are available to Enterprise customers only"; exception: Mutual TLS with Cloudflare-managed CA is available to anyone.** So schema validation, JWT validation, sequence mitigation, volumetric abuse detection are NOT available on Pro -> do JWT/schema checks at origin. |
| Page Shield | https://developers.cloudflare.com/page-shield/ | page: Aug 14, 2026 | client-side | **[V] Free/Pro: script monitoring only; connection monitoring + new-resource alerts = Business/Enterprise; CSP-style content security rules = Advanced add-on (5 rules).** Lead says Page Shield off; but beta.trenchers.ai is DNS-only (not proxied) so Page Shield cannot apply to the SPA anyway. |
| SSL/TLS modes | https://developers.cloudflare.com/ssl/origin-configuration/ssl-modes/ | page: Apr 16, 2026 | Flexible vs Full | **[V] Flexible: CF->origin unencrypted ("most risk"); Full: HTTPS without cert validation; Full (strict): validates (public CA or Origin CA). "Strongly recommends Full/Full strict".** Automatic SSL/TLS never downgrades. Check: the Configuration Rule forcing flexible on api/ws/pulse/mcp/grafana/glitchtip/chatwoot/ops (JWTs, Privy tokens, session cookies traverse plaintext over public Internet between CF edge and Azure LB = CWE-319). LB only accepts :80 -> fixing needs TLS on origin (ingress/Origin CA cert) first. |
| Authenticated Origin Pulls | https://developers.cloudflare.com/ssl/origin-configuration/authenticated-origin-pull/ | page: Aug 14, 2026 | mTLS CF->origin | **[V] Available on ALL plans** (global shared cert = proves "came from Cloudflare", not your account; zone-level and per-hostname with your own cert are stronger). **Does NOT work with SSL mode Off/Flexible, and not with Tunnel.** Check: LB source ranges are IP-only; any CF customer can proxy to your origin IP if AOP absent (CF IPs are shared) -> need zone/hostname-level AOP or `Host`+secret header check. |
| Origin CA | https://developers.cloudflare.com/ssl/origin-configuration/origin-ca/ | page: Aug 14, 2026 | free origin certs | **[V] Free/Pro/Business/Ent**; trusted only by Cloudflare (breaks if proxy paused); no expiry notices -> track expiry; needs API access to create. |
| Cloudflare IP ranges | https://developers.cloudflare.com/fundamentals/security/cloudflare-ip-addresses/ (404 on fetch; page moved; try https://www.cloudflare.com/ips/) | n/a | source ranges | The 15 CIDRs in `loadBalancerSourceRanges` must be reconciled with cloudflare.com/ips-v4/-v6 (list changes; stale ranges). Source-range allow only = any Cloudflare tenant can reach origin. |
| Security analytics | https://developers.cloudflare.com/waf/analytics/security-analytics/ | page: Oct 27, 2026 | retention | **[V] Pro: Security Events and Analytics retention 31 days, max query window 30 days; Analytics sampled; account-level analytics = Business/Ent; Enterprise gets 90 days Analytics.** Preserve evidence of the 2026-10-27 botnet (export events soon; Logpush if available). |
| Logpush | https://developers.cloudflare.com/logs/logpush/ | page: Oct 22, 2026 | log export | The fetched summary says Logpush is listed for **Free, Pro, Business, Enterprise** (dataset availability depends on products). CONTRADICTS the common assumption "Enterprise only" -> verify in dashboard (Analytics > Logs) before concluding; if true, `http_requests` push to Azure Blob/Loki gives client IP/UA/ray-id history the indexerd lacks. |
| Rule fields reference | https://developers.cloudflare.com/ruleset-engine/rules-language/fields/reference/ | page: Aug 12, 2026 | fields by plan | **[V] `cf.bot_management.score`, `.ja3_hash`, `.ja4` = Enterprise Bot Management add-on; `cf.waf.score` = Enterprise.** `cf.threat_score` plan not stated on page (deprecated in practice). Attack score: https://developers.cloudflare.com/waf/detections/attack-score/ (page: Apr 16, 2026): `cf.waf.score` Enterprise, only `cf.waf.score.class` on Business+. => no JA3/JA4/bot-score rules on Pro; fingerprinting must be at origin (pass-through headers: `cf-connecting-ip`, `cf-ipcountry`, `cf-ray`, `cf-ipcity` etc. via Managed Transform "Add visitor location headers"). |
| WebSockets | https://developers.cloudflare.com/network/websockets/ | page: Aug 14, 2026 | WS proxy | **[V] All plans, no plan connection limit; WAF/custom/rate-limit rules apply only to the initial 101 Upgrade request; frames not inspected; idle timeout (value not stated; Ent can extend); Argo incompatible.** Check: rate limit on `ws.*` upgrade path by IP; per-connection message limits at origin; heartbeat < CF idle timeout. |
| Cache rules | https://developers.cloudflare.com/cache/how-to/cache-rules/ | page: Aug 14, 2026 | caching | **[V] Pro = 25 cache rules (Free 10, Business 50, Ent 300).** Page does not cover cache-everything/cookie bypass; use cache-key + `Cache-Control` docs (not fetched). Check: Cache Rule for `/candles` GET (immutable historical pages) with edge TTL would absorb botnet floods for identical `to=` URLs; BUT the fingerprint `to=1793073114` shows attackers vary/ignore; cache-bust queries defeat it unless Cache Key ignores unknown params. Never cache authenticated JSON without `Vary`/cookie bypass. |
| Cloudflare Tunnel | https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/ | page: Aug 4, 2026 | origin hiding | Outbound-only `cloudflared`; origin can block all inbound; incompatible with AOP; pricing not on page (Tunnel is free; verify). Alternative to LoadBalancer source ranges for st-api/ws. |
| Spectrum | https://developers.cloudflare.com/spectrum/ | page: Apr 23, 2026 | TCP/UDP proxy | **[V] Custom TCP/UDP apps = Enterprise add-on**; not usable on Pro. |
| Transform rules | https://developers.cloudflare.com/rules/transform/ (not fetched) | n/a | header mgmt | Managed Transforms (add `cf-*` visitor headers, remove `X-Powered-By`) free on all plans; use to stamp a shared-secret origin header (defence in depth w/o AOP). |

---------------------------------------------------------------------------------------------------
## 7. Kubernetes / AKS / Azure

| Source | URL | Date | Topic | Platform checks |
|---|---|---|---|---|
| Pod Security Standards | https://kubernetes.io/docs/concepts/security/pod-security-standards/ | undated; docs menu lists v1.37 as latest | baseline/restricted | Baseline forbids privileged, host namespaces, hostPath, unconfined seccomp, extra caps; Restricted adds runAsNonRoot, allowPrivilegeEscalation=false, drop ALL, seccomp RuntimeDefault. Check: label namespaces `pod-security.kubernetes.io/{warn,audit}=restricted` first (non-breaking), then enforce=baseline for trenchers/staging; ClickHouse NET_ADMIN/IPC_LOCK needs exemption. |
| Pod Security Admission | https://kubernetes.io/docs/concepts/security/pod-security-admission/ (not fetched) | n/a | PSA | zero labels today; PSA is built in (no extra install). |
| Network Policies | https://kubernetes.io/docs/concepts/services-networking/network-policies/ (not fetched) | n/a | netpol | default-deny ingress + egress per ns; allow redis/ch/pg only from st-* ; block egress to 169.254.169.254; needs a policy engine (see AKS row). |
| RBAC good practices | https://kubernetes.io/docs/concepts/security/rbac-good-practices/ | undated | RBAC | Limit cluster-admin; `get/list/watch` on Secrets reveals values; creating pods implies secret access; set `automountServiceAccountToken:false`. Check `ci-deployers/gh-deploy-prod` cluster-admin -> namespace-scoped Role (apps, deployments, configmaps/secrets within ns). |
| Service account tokens / projected | https://kubernetes.io/docs/concepts/security/service-accounts/ (not fetched) | n/a | SA | disable automount on app pods that never call the API; use bound, audience-scoped projected tokens. |
| Secrets good practices | https://kubernetes.io/docs/concepts/security/secrets-good-practices/ (not fetched) | n/a | secrets | encryption at rest (KMS), RBAC on secrets, external secret store. |
| AKS Security concepts | https://learn.microsoft.com/en-us/azure/aks/concepts-security | page: ms.date 2026-09-11 (updated 2026-09-18) | AKS security model | API server public by default, restrict with **authorized IP ranges** or private cluster; Entra + Azure RBAC; pipelines: use **workload identity federation**, "avoid cluster-admin credentials", grant Cluster User role + namespaced RBAC role; Defender for Containers; node SSH on by default (internal IP only); K8s not safe for hostile multitenancy; NSG by AKS manages NIC-level group (don't edit); Azure Linux 2.0 EOL: node images removed 2026-10-31. Check: `az aks show` for authorizedIpRanges, disableLocalAccounts, aadProfile, oidcIssuer/workloadIdentity, securityProfile.defender, node OS (Azure Linux 2.0 -> retire by Oct 31 2026!). |
| Azure security baseline for AKS (MCSB v1) | https://learn.microsoft.com/en-us/security/benchmark/azure/baselines/azure-kubernetes-service-aks-security-baseline | ms.date 2025-02-25 (updated 2026-10-21); says "based on previous MCSB v1.0; see secure-aks" | benchmark mapping | NS-2 (private link/disable public access: False by default, customer), IM-1/PA-1 (local accounts: avoid, disable), IM-8 (Key Vault CSI), LT-1 (Defender), AM-2 (Azure Policy for AKS). Use as the control list for the AKS section. |
| Best practices for network resources in AKS | https://learn.microsoft.com/en-us/azure/aks/operator-best-practices-network | ms.date 2026-09-10 | netpol/ingress | "By default all traffic is allowed between pods"; use Cilium (Azure CNI powered by Cilium) for Linux netpol; **Azure NPM Linux support ends 2028-09-30, Windows 2026-09-30**; kubenet retired 2028-03-31; WAF in front via App Gateway for Containers; app-routing NGINX security patches only to Nov 2026. Check: CNI/netpol engine in use (kubenet? then migrate). |
| Entra ID + Kubernetes RBAC for AKS | https://learn.microsoft.com/en-us/azure/aks/kubernetes-rbac-entra-id | ms.date 2026-08-31 | Entra integration | Namespace-scoped Role/RoleBinding per Entra group; `az aks get-credentials --admin` bypasses Entra = local admin cert -> disable local accounts. |
| AKS API server authorized IP ranges | https://learn.microsoft.com/en-us/azure/aks/api-server-authorized-ip-ranges (not fetched) | n/a | API server | Whether GH-hosted runners (dynamic IPs) deploy through a public API server: if open to 0.0.0.0/0 + cluster-admin token in GH secret = full takeover path. |
| Defender for Containers | https://learn.microsoft.com/en-us/azure/defender-for-cloud/defender-for-containers-introduction (not fetched) | n/a | runtime threat detection | ops MCP `defender_security` shows state; alert routing. |
| Azure IMDS | https://learn.microsoft.com/en-us/azure/virtual-machines/instance-metadata-service | ms.date 2025-07-29 (updated 2026-05-04) | metadata SSRF | IMDS at 169.254.169.254 requires `Metadata: true` header and rejects requests with `X-Forwarded-For` (SSRF partial mitigation); AKS pods can reach node IMDS unless blocked -> kubelet identity token theft via any SSRF. Egress netpol deny 169.254.169.254/32. |
| Azure LB / NSG source-range behaviour | https://learn.microsoft.com/en-us/azure/aks/load-balancer-standard (not fetched) | n/a | LB | `loadBalancerSourceRanges` is realised as NSG rules on the node subnet; Standard LB is secure-by-default closed to inbound until NSG allows; verify NSG rules actually restrict (az network nsg rule list) and that ClientIP preserved (`externalTrafficPolicy: Local`) so source ranges match CF edge IPs rather than SNAT'd node IPs. |
| CIS Kubernetes / AKS Benchmark | https://www.cisecurity.org/benchmark/kubernetes (not fetched) | n/a | exists | CIS AKS Benchmark exists (managed-control-plane subset); use section 4/5 (worker + policies: PSS, netpol, secrets, default SA). |

---------------------------------------------------------------------------------------------------
## 8. Docker / container

| Source | URL | Date | Topic | Platform checks |
|---|---|---|---|---|
| CIS Docker Benchmark | https://www.cisecurity.org/benchmark/docker (not fetched) | n/a | host+daemon+image | Key items: 4.1 non-root USER, 4.6 HEALTHCHECK, 5.x no privileged/--cap-add, read-only rootfs, no secrets in ENV/ARG. Dockerfiles for st-* run root. |
| Docker docs: Dockerfile best practices (USER, digest pinning) | https://docs.docker.com/build/building/best-practices/ (not fetched) | n/a | image hygiene | pin base images by digest (docker-build-cache-toolchain-pin memory notes a toolchain pin; check base too), multi-stage, `COPY --chown`, no `.env` in context (.dockerignore). |
| Kubernetes securityContext | https://kubernetes.io/docs/tasks/configure-pod-container/security-context/ (not fetched) | n/a | runtime | `runAsNonRoot`, `readOnlyRootFilesystem` (tmpfs for malloc_trim? not needed), `capabilities.drop:[ALL]`. |
| OWASP Docker Security Cheat Sheet | see section 3 | undated | | |

---------------------------------------------------------------------------------------------------
## 9. Stack advisories

### 9a. Rust (RustSec; all pages fetched 2026-10-27)

| Source | URL | Date | Topic | Platform checks |
|---|---|---|---|---|
| RUSTSEC-2024-0363 sqlx binary protocol truncating casts | https://rustsec.org/advisories/RUSTSEC-2024-0363.html | issued 2024-08-16; modified 2025-10-28 | sqlx | >4 GiB value -> length overflow -> query smuggling (Postgres). Fixed >=0.8.1; lock = 0.8.6 OK. Check body limits so no >4 GiB value reaches sqlx anyway. |
| h2 advisories | https://rustsec.org/packages/h2.html | RUSTSEC-2026-0258 (2026-08-18), 2024-0332 CONTINUATION flood (2024-04-03), 2024-0003 (2024-01-17), 2023-0034 (2023-04-20; Rapid Reset class CVE-2023-44487 reset-stream) | HTTP/2 DoS | Lock h2 0.4.14 < 0.4.16 (2026-0258). Check whether any st-* listener enables h2 (CF->origin is h1 on flexible; mcpd/ws?). |
| RUSTSEC-2026-0258 h2 unbounded empty DATA frames | https://rustsec.org/advisories/RUSTSEC-2026-0258.html | issued 2026-08-18; mod 2026-10-12 | h2 | fixed >=0.4.16, low. |
| tokio advisories | https://rustsec.org/packages/tokio.html | latest 2026-0386 (2026-10-23), 2026-0384 (2026-10-22) | runtime | 2026-0384: Interval race UAF **only tokio 1.54.0 (yanked)**, fix 1.54.1; lock 1.52.3 not affected. Pin/avoid. |
| hyper advisories | https://rustsec.org/packages/hyper.html | last real vuln 2021-08 | hyper | None current; lock hyper 1.10.1. |
| rustls advisories | https://rustsec.org/packages/rustls.html | 2026-0347/0348/0349/0346 (2026-10-14), 2026-0285 (2026-09-14), 2024-0399, 2024-0336 | TLS | lock 0.23.40 predates fixes (>=0.23.45/.46). Run `cargo update -p rustls` in a branch; Medium (Debug impls expose TLS secrets) -> grep for `{:?}` of session values. |
| RUSTSEC-2026-0285 / -0349 | https://rustsec.org/advisories/RUSTSEC-2026-0285.html ; .../RUSTSEC-2026-0349.html | 2026-09-14 ; 2026-10-14 | rustls detail | see above. |
| ed25519-dalek RUSTSEC-2022-0093 | https://rustsec.org/advisories/RUSTSEC-2022-0093.html | issued 2023-08-14; mod 2025-10-28 | signing oracle | patched >=2.0; lock 1.0.1 (Solana transitive). Check: does any code call `Keypair::from_bytes` with attacker/untrusted public half or expose a "sign arbitrary message" endpoint with a custom pubkey? |
| curve25519-dalek RUSTSEC-2024-0344 | https://rustsec.org/advisories/RUSTSEC-2024-0344.html | 2024-06-18 | timing | >=4.1.3 (lock has 4.1.3 and 3.2.0). |
| openssl crate | https://rustsec.org/packages/openssl.html | latest 2025-0022 (2025-04-04) | TLS FFI | lock 0.10.80 post-dates fixes. |
| time crate | https://rustsec.org/packages/time.html | RUSTSEC-2026-0009 (2026-02-06) stack exhaustion | parsing | lock 0.3.47. |
| tower-http | https://rustsec.org/packages/tower-http.html | 2022-0043 (2022-08-05; ServeDir Windows traversal) | static serve | not relevant on Linux; lock 0.6.11. |
| axum / redis / jsonwebtoken / clickhouse crate pages | https://rustsec.org/packages/{axum,redis,jsonwebtoken,clickhouse}.html | 404 on fetch = no advisories indexed | | Record as negative. Still run `cargo audit` + `cargo deny` offline from the lockfile for a definitive answer (I did not run them; brief forbids installs). |
| cargo-audit | https://github.com/rustsec/rustsec/tree/main/cargo-audit (not fetched) | n/a | scanner | CI check: does `cargo audit`/`cargo deny` run on PRs and fail on advisories; ignore list review. |
| cargo-deny | https://embarkstudios.github.io/cargo-deny/ (not fetched) | n/a | policy | bans (duplicate axum majors), licenses, sources (allow only crates.io + pinned git). |
| OSV-Scanner | https://google.github.io/osv-scanner/ (not fetched) | n/a | multi-ecosystem | covers pnpm-lock.yaml + Cargo.lock in one pass. |
| cargo-cyclonedx / syft | https://github.com/CycloneDX/cyclonedx-rust-cargo ; https://github.com/anchore/syft (not fetched) | n/a | SBOM | Does CI emit an SBOM per image and attach as attestation? |
| Dependabot / Renovate | https://docs.github.com/en/code-security/dependabot (not fetched) | n/a | updates | memory: a dependabot batch merge broke dev -> check grouping + required status; version updates for `github-actions` ecosystem. |

### 9b. Node / Frontend (fetched 2026-10-27 via search/fetch)

| Source | URL | Date | Topic | Platform checks |
|---|---|---|---|---|
| React: Critical vuln in RSC (CVE-2025-55182) | https://react.dev/blog/2025/12/03/critical-security-vulnerability-in-react-server-components | 2025-12-03 (+updates to 2026-01-26) | React2Shell | CVE-2025-55182 CVSS 10 unauth RCE in `react-server-dom-{webpack,parcel,turbopack}` 19.0/19.1.0/19.1.1/19.2.0, fixed 19.0.1/19.1.2/19.2.1; follow-ups CVE-2025-55184, -67779 (DoS 7.5), -55183 (source exposure), CVE-2026-23864 (DoS, 2026-01-26). **Client-only SPAs not affected.** Check: Vite SPA = not applicable (confirm no `@vitejs/plugin-rsc`); apex marketing site and trenchers-ops (Next.js) = check `next` >= 14.2.35 / 15.x patched / 16.1.5 and `react-server-dom-*` in lockfile. |
| Next.js CVE-2025-29927 middleware bypass | https://nvd.nist.gov/vuln/detail/CVE-2025-29927 (page not rendered; facts via search of osv/helpnetsecurity/miggo) | disclosed 2025-03 | x-middleware-subrequest bypass | Fixed 12.3.5/13.5.9/14.2.25/15.2.3. Self-hosted `next start` only; Vercel-hosted not impacted. trenchers-ops: if self-hosted (ops VM 74.162.155.245) and auth is in middleware -> verify Next version; also strip `x-middleware-subrequest` at CF/nginx. |
| Vite advisories | WebSearch: CVE-2025-30208, -31125 (KEV-listed), -31486, -32395, -62522; 2026: CVE-2026-39363/-39364/-39365 (Apr 2026), CVE-2026-53571 (Jun 2026, Windows) | 2025-03..2026-06 | dev server `server.fs` bypass | Dev-server only (`vite dev`/`--host`). Check: no `vite preview`/dev server exposed publicly; vite version in package.json >= latest fix of its line (6.4.3/7.3.5/8.0.16 for the Jun 2026 one); CI/preview boxes do not run `vite dev --host`. Production Vercel static build not exposed. |
| @solana/web3.js supply-chain (CVE-2024-54134 / GHSA-jcxm-7wvp-g6p5) | https://osv.dev/vulnerability/GHSA-jcxm-7wvp-g6p5 | incident 2024-12-03 | malicious 1.95.6/1.95.7 exfiltrated private keys | fixed 1.95.8. Check: FE/bots lockfiles never resolved 1.95.6/.7 (git history of pnpm-lock around 2024-12-03); any bot code that handles raw secret keys through web3.js. |
| Shai-Hulud npm worm waves | WebSearch: https://app.semgrep.dev/blog/2025/security-advisory-npm-packages-using-secret-scanning-tools-to-steal-credentials ; pnpm blog | 2025-09, 2025-11 (2.0, 796 pkgs), 2026-05 waves (secondary sources only; unverified) | npm worm stealing tokens via postinstall | Check CI never exposes npm/GH/cloud secrets to `pnpm install` of untrusted deps; lockfile frozen; minimumReleaseAge; no automatic `^` upgrades merged without delay. |
| pnpm supply-chain security | https://pnpm.io/supply-chain-security | undated | pnpm controls | Per page: `minimumReleaseAge` default 1440 min (1 day; set 10080 for a week), `allowBuilds` + `strictDepBuilds` (on) replace/augment `onlyBuiltDependencies`, `blockExoticSubdeps` (on), `trustPolicy: no-downgrade`, commit lockfile. Check pnpm major used in FE/ops and settings in pnpm-workspace.yaml/.npmrc; CI uses `--frozen-lockfile`. |
| Privy security overview | https://docs.privy.io/security/overview | undated | embedded wallet model | Key sharding across boundaries, TEEs (AWS Nitro Enclaves), non-custodial with configurable control. Check: where the app trusts Privy tokens (verify signature + aud=app id + iss=privy.io server-side). |
| Privy owners/signers | https://docs.privy.io/controls/authorization-keys/overview | undated | delegated actions / session signers | Owners can export key, change policies/signers; signers (e.g. the bot backend) cannot change owner/policy/export but can sign within policy. Check: server-side authorization key custody (SOPS? env?), signer policies limit programs/amount/destination (blast radius if backend compromised), key quorum for owner. |
| Privy security checklist | https://docs.privy.io/security/implementation-guide/security-checklist (not fetched) | n/a | checklist | walk through item by item. |
| TradingView Charting Library | https://www.tradingview.com/charting-library-docs/ (not fetched) | n/a | iframe/widget | If loaded from CDN/private repo: SRI/self-host; datafeed responses untrusted (A05 XSS in symbol names). No specific CVEs found/not searched. |
| Vite security (server options) | https://vite.dev/config/server-options#server-fs-deny (not fetched) | n/a | fs.deny | default `['.env', '.env.*', '*.{crt,pem}', '**/.git/**']`. |

### 9c. GitHub Actions / supply chain

| Source | URL | Date | Topic | Platform checks |
|---|---|---|---|---|
| Security hardening for GitHub Actions | https://docs.github.com/en/actions/security-for-github-actions/security-guides/security-hardening-for-github-actions | undated | hardening | default GITHUB_TOKEN read-only; avoid `pull_request_target`/`workflow_run` with untrusted checkout; pass `github.event.*` via env not inline `${{ }}` in `run:` (script injection); pin actions to full SHA (or the new workflow dependency lockfile, which the page says supersedes SHA pinning); use OIDC instead of long-lived cloud secrets; environments with required reviewers; CODEOWNERS on `.github/workflows`. |
| Artifact attestations | https://docs.github.com/en/actions/security-for-github-actions/using-artifact-attestations/using-artifact-attestations-to-establish-provenance-for-builds | undated | provenance | Page uses `actions/attest@v4` (successor to `attest-build-provenance`), perms `id-token: write`, `attestations: write`, `packages: write` for images, `push-to-registry: true`. Check: GHCR images (`ghcr.io/trenchersai/solana-terminal/*:<sha>`) have attestations; deploy verifies (`gh attestation verify` or admission policy) before rollout. |
| SLSA v1.1 Build levels | https://slsa.dev/spec/v1.1/levels | page marked Retired; v1.2 current; (c) 2026 | SLSA | L1 provenance exists; L2 hosted platform signs provenance; L3 hardened/isolated, signing secret not accessible to build steps. GitHub-hosted + attest = L2/L3-ish. Target L2. |
| sigstore cosign | https://docs.sigstore.dev/cosign/signing/overview/ (not fetched) | n/a | image signing | Keyless OIDC signing in the build job; verify in cluster via Azure Policy/Ratify or Kyverno; AKS "image integrity" is the Azure-native option (not fetched). |
| OpenSSF Scorecard | https://scorecard.dev/ (not fetched) | n/a | repo posture | quick score of pinned deps/branch protection/token perms. |
| SOPS | https://github.com/getsops/sops (not fetched) | n/a | encrypted secrets | Key custody (age/Azure Key Vault); who can decrypt; CI decrypt path; lead's memory: "st#3829 SOPS must hit main before prod deploy". |

---------------------------------------------------------------------------------------------------
## 10. Solana / trading-bot custody

| Source | URL | Date | Topic | Platform checks |
|---|---|---|---|---|
| Solana exchange integration guide | https://solana.com/developers/guides/advanced/exchange | undated | custody, blockhash, nonce | Per page: keep collection keys offline; validate withdrawal addresses; **do not retry a withdrawal until its blockhash is expired (`isBlockhashValid`==false)** (double-spend); durable nonce `AdvanceNonceAccount` must be FIRST instruction; priority fees via compute-budget; use `getSignatureStatuses` finalized. Check bot sender: retry w/ same signed tx vs re-sign; idempotency key per order; no re-sign loops after unknown status. |
| Solana: transaction simulation | https://solana.com/docs/rpc/http/simulatetransaction (not fetched) | n/a | pre-flight | simulate before send; reject if simulation shows unexpected account writes (sandwich/malicious ix); skip-preflight only deliberately. |
| Jito bundles / tips | https://docs.jito.wtf/ (not fetched) | n/a | MEV protection | tip account list integrity (hard-coded tip accounts; a tampered list diverts SOL), cap tip per trade, bundle-only vs public mempool. |
| Anchor | https://www.anchor-lang.com/docs (not fetched) | n/a | on-chain | **No on-chain program in scope** (per brief); program security (account validation, signer checks) N/A; only mention CPI targets (pump.fun/Meteora/Jupiter) as external trust. |
| Sec-incident context (supplementary, secondary sources) | https://thehackernews.com/2024/12/researchers-uncover-backdoor-in-solanas.html | 2024-12 | web3.js backdoor | trading-bot platforms hold hot signer keys server-side; single npm compromise drains them. Mitigate with Privy policy limits + isolated signer service + no outbound egress except RPC. |
| Privy docs | see 9b | | custody | policy engine as the last-line control. |

I did NOT search for 2025-2026 wallet-drainer incident writeups specific to trading platforms (coverage gap; low value for code audit).

---------------------------------------------------------------------------------------------------
## 11. Incident / ops references

| Source | URL | Date | Topic | Platform checks |
|---|---|---|---|---|
| axum `DefaultBodyLimit` | https://docs.rs/axum/latest/axum/extract/struct.DefaultBodyLimit.html | docs for axum 0.8.9 (latest) | body limit | Default 2 MB for `Bytes/String/Json/Form` extractors only; `disable()` removes it (docs recommend `tower_http::limit::RequestBodyLimit` for global); extractors reading the body directly bypass it. Check: grep `DefaultBodyLimit::disable`, streaming/`Body` extractors, WS `max_message_size`. |
| tower `load_shed` | https://docs.rs/tower/latest/tower/load_shed/index.html | tower 0.5.3 | overload | `LoadShed` sheds when inner service not ready; requires `load-shed` feature; pair with `ConcurrencyLimit` (`concurrency_limit`) + `Timeout`; #4049 semaphores are the app-level equivalent. Check order of layers (limit outside, timeout inside) and that rejected requests return 503 quickly. |
| tower-http `TimeoutLayer` / `RequestBodyLimitLayer` | https://docs.rs/tower-http/latest/tower_http/timeout/index.html (not fetched) | n/a | timeouts | request/response timeouts per route (slowloris, hung ClickHouse). |
| glibc malloc tunables | https://sourceware.org/glibc/manual (redirect from gnu.org; page not read) ; env `MALLOC_ARENA_MAX`, `glibc.malloc.arena_max/trim_threshold/mmap_threshold` | not verified | allocator retention | st-indexerd OOM-loop: arenas per-thread retention explain staircase RSS; mitigations `MALLOC_ARENA_MAX=2`, `malloc_trim(0)` loop (#4050), `MALLOC_TRIM_THRESHOLD_`, or jemalloc/mimalloc. Memory notes: st-api glibc retention ratchet previously documented. |
| jemalloc docs | https://jemalloc.net/jemalloc.3.html (not fetched) | n/a | alt allocator | `background_thread`, `dirty_decay_ms`, `tikv-jemallocator` (arm64 page size caveat: AKS arm nodepool, set `--with-lg-page=16` if 64K pages). |
| ClickHouse quotas | https://clickhouse.com/docs/operations/quotas | undated | quotas | Limits `queries`, `result_rows`, `read_rows`, `read_bytes`, `execution_time`, `failed_sequential_authentications`, `queries_per_normalized_hash`; keyed by user/IP/forwarded IP/normalized-hash; reset on restart; track only by default. Check: dedicated read-only user for st-api/indexerd candles with a quota + profile. |
| ClickHouse settings profiles | https://clickhouse.com/docs/operations/settings/settings-profiles | undated | profiles | `readonly=1` "the most important thing"; web profile example sets `max_rows_to_read`, `max_execution_time`, `max_result_rows`; also set `max_memory_usage`, `max_concurrent_queries_for_user`, `max_bytes_to_read`. Check: whether app users run with `default` unrestricted profile (CH 24.8). |
| Redis security | https://redis.io/docs/latest/operate/oss_and_stack/management/security/ | undated | Redis | Never expose to untrusted clients; protected mode only when no password AND all interfaces; prefer ACL users (Redis 6+) over `requirepass`; AUTH is plaintext without TLS; `rename-command` deprecated -> use ACL; run as non-root. Check: Redis StatefulSet `redis:7-alpine` auth/ACL (memory: "Redis HA + auth hardening"), no netpol -> any pod can reach it; default user vs per-service ACL; TLS in-cluster; `CONFIG`/`DEBUG`/`FLUSHALL` ACL-denied for app users. |
| Supabase RLS | https://supabase.com/docs/guides/database/postgres/row-level-security | undated | RLS | "A table in an exposed schema without RLS is readable and writable by any role with a grant"; revoke default grants from anon/authenticated (policies do not remove grants); service_role bypasses RLS, keep server-side. Matches lead's finding: 108 public tables without RLS. |
| Supabase securing the Data API | https://supabase.com/docs/guides/api/securing-your-api | undated | Data API | Options: disable Data API entirely if app uses direct SQL (Rust sqlx via pooler = direct); restrict exposed schemas; `ALTER DEFAULT PRIVILEGES ... REVOKE`; RLS on every exposed table. Check: if backend only uses sqlx, disabling Data API closes anon-key exposure in one switch. |
| Vercel Deployment Protection | https://vercel.com/docs/deployment-protection | last_updated 2026-09-15 | preview protection | Standard Protection (all plans) protects previews + generated URLs but NOT production domains; All Deployments protects everything (all plans); Password/Passport/Trusted IPs gated by plan; Protected Source Maps. Check: preview deployments of FE reachable publicly with `VITE_*` prod-ish config; `*.vercel.app` production alias exposure; whether `.map` files ship on beta.trenchers.ai. |
| Vercel security headers | https://vercel.com/docs/headers/security-headers (not fetched) | n/a | headers | vercel.json: CSP (currently Report-Only), HSTS, X-Content-Type-Options, Referrer-Policy, Permissions-Policy, frame-ancestors. |
| PostHog session replay privacy | https://posthog.com/docs/session-replay/privacy (not fetched) | n/a | replay masking | mask all inputs; block wallet-address/balance/seed-phrase/private-key import screens (`ph-no-capture`); check Privy export-key UI not recorded. |
| Mixpanel session replay privacy | https://docs.mixpanel.com/docs/session-replay/privacy (not fetched) | n/a | replay masking | same: default mask text/inputs; confirm via Mixpanel Get-User-Replays. |
| Helius security | https://www.helius.dev/docs (not fetched) | n/a | API key | FE bundle contains a Helius key (prior audit): require key origin/IP restrictions or proxy server-side. |
| Public HTTP-flood-behind-CDN post-mortems | not collected (no source cited) | n/a | | Gap: I did not find/verify a specific public post-mortem; relying on Cloudflare docs + OWASP DoS sheet + own incident (Linear TRE-8292). |

---------------------------------------------------------------------------------------------------
## Coverage matrix (standard | version/date | sections used | mapped audit domains)

| Standard | Version / date | Sections used | Mapped audit domains |
|---|---|---|---|
| OWASP Top 10 | 2025 (top10.owasp.org/2025; undated) | A01-A10 | all; findings tagged A0x:2025 |
| OWASP API Security Top 10 | 2023 (current) | API1-API10 | API authz, resource consumption, SSRF, inventory |
| OWASP ASVS | 5.0.0, 2025-05-30 | V-chapters auth/session/access/API/config/comms/logging | backend + FE verification baseline |
| OWASP WSTG | 4.2 stable (5.0 dev) | CONF/ATHN/ATHZ/SESS/BUSL/CLNT | pentest cross-check |
| OWASP Cheat Sheets | undated, live | DoS, REST, WebSocket, JWT, Secrets, K8s, Docker, CI/CD, CSP, Clickjacking, Logging | per domain |
| MITRE ATT&CK | v20.0 (Containers matrix, 2026) | T1190, T1499, T1498, T1496, T1078, T1609, T1610, T1611, T1552, T1528, T1550.001, T1046, T1613, T1098.006 | K8s/infra, CI |
| MITRE CWE | 4.20 (2026-04-30) | 400/770/799/834, 285/639/862/863, 287/307/522/798, 311/319, 918/20/89/79, 209/532, 250/269, 1104/1395, 915, 362 | tagging of every finding |
| NIST CSF | 2.0, 2024-02-26 | Govern/Detect/Respond/Recover | IR readiness |
| NIST SP 800-61 | Rev.3, April 2025 | IR lifecycle profile | IR/evidence |
| CISA Secure by Design / Bad Practices | 2023-10-25 / v2.0 2025-01-17 | principles; bad practices categories | secure defaults, creds |
| NSA/CISA K8s Hardening | v1.2 Aug 2022 (latest found) | pod security, network, authn/z, audit | K8s |
| Cloudflare docs | pages dated Apr-Oct 2026 | WAF, rate limiting, DDoS, bots, SSL, AOP, Origin CA, Page Shield, API Shield, Logpush, analytics, WS, cache | edge/WAF/DoS |
| Kubernetes docs | v1.37 listed; undated pages | PSS, RBAC, netpol, SA, secrets | K8s |
| Microsoft AKS / MCSB | pages 2025-02..2026-10 | concepts-security, baseline, network best practices, Entra RBAC, IMDS | AKS/Azure |
| RustSec | live 2026-10-27 | tokio, h2, hyper, rustls, sqlx, openssl, time, tower-http, ed25519/curve25519 | Rust deps |
| GitHub Actions security | undated | hardening, attestations | CI/CD |
| SLSA | v1.1 (retired), v1.2 current | Build L1-L3 | supply chain |
| Solana docs | undated | exchange guide (blockhash/nonce) | bot signing |
| Supabase / ClickHouse / Redis / Vercel docs | undated or 2026-09-15 (Vercel) | RLS, Data API, quotas, profiles, security, deployment protection | data stores, FE hosting |

Not covered / gaps: CIS Benchmarks content (paywalled PDFs, existence only), Docker docs pages, Jito/Solana simulation pages, cosign/AKS image integrity docs, PostHog/Mixpanel pages (cited unfetched), glibc manual (redirect not followed), public HTTP-flood post-mortems, cargo audit results (not run). Roughly 100 rows; ~45 fetched live today, rest marked "(not fetched)".

---------------------------------------------------------------------------------------------------
## What the research changed in the threat model

1. **Pro cannot count by anything but IP and has only 2 rate-limit rules** [V rate-limiting page]: the botnet (rotating IPs, same URL shape) can only be fought on Pro by (a) a path+IP rule already in place, (b) WAF custom-rule block on URL fingerprint (20-rule cap, no regex, already used for `to=1793073114`), (c) the single DDoS sensitivity/action override. Per-user, per-JWT, per-header, JA3/JA4, bot-score and attack-score controls are Enterprise: they must live at the origin (tower layers, per-user semaphores, auth-before-expensive-query).
2. **Managed WAF rulesets ARE available on Pro and are undeployed** [V managed-rules page]: Cloudflare Managed Ruleset + OWASP Core are one API POST away (entrypoint 404 confirmed by lead). This turns "no WAF" from "plan limitation" into a configuration gap (CONFIRMED-MISCONFIG candidate), subject to false-positive testing on JSON/base58 payloads.
3. **Flexible SSL is a pure configuration choice, and AOP cannot be added until it is fixed** [V ssl-modes, AOP]: AOP/mTLS is on every plan but explicitly not with Flexible; Origin CA is free. Remediation order: TLS on origin (Origin CA) -> Full (strict) -> AOP. Until then JWTs/cookies cross the public internet in clear between CF and Azure (CWE-319) and the "LB locked to CF CIDRs" control is the only origin protection (any Cloudflare tenant shares those CIDRs).
4. **Bot Fight/SBFM and managed_challenge break API clients** [V SBFM, challenge pages]: whole-domain only, no endpoint scoping, "may challenge API or mobile traffic", challenge responses carry no CORS headers -> the "CORS 429/challenge page" symptom. The 12.5M managed_challenge hits on pulse-production are mostly wasted on non-browser bots (cannot solve) but also risk legit XHR; prefer block/rate-limit for API hostnames.
5. **Observability limits on Pro**: Security events retained 31 days, analytics sampled [V]; Logpush shown as available on Pro by the live page (verify) -> enable before the botnet evidence ages out; Page Shield/CSP rules, API Shield (schema/JWT validation), Spectrum, Bot Management scores are not available.
6. **Rust dependency drift is current-week relevant**: rustls 0.23.40 and h2 0.4.14 in the lockfile are behind advisories dated Aug-Oct 2026; tokio 1.54.0 was yanked on 2026-10-22 (lock safe at 1.52.3); ed25519-dalek 1.0.1 remains via Solana. Add `cargo audit`/`cargo deny` as required PR checks if not present.
7. **React2Shell (CVE-2025-55182, CVSS 10) does not affect the Vite SPA, but does affect Next.js/RSC deployments**: the apex marketing site and trenchers-ops need version verification; Next middleware-bypass CVE-2025-29927 matters only for self-hosted `next start` (ops VM), not Vercel.
8. **AKS is moving under the stack**: Azure Linux 2.0 node images are removed 2026-10-31 (scale-out will fail if any pool is still on it); kubenet retires 2028-03-31; Azure NPM (netpol engine) support ends 2026-09-30 for Windows and 2028-09-30 for Linux -> pick Cilium when adding NetworkPolicies; app-routing NGINX security patches stop Nov 2026.
9. **CI identity**: Microsoft's own AKS guidance says "avoid cluster-admin credentials" for pipelines (workload identity federation + namespace RBAC role) -> `gh-deploy-prod` cluster-admin is a documented anti-pattern, aligned with T1610/T1098.006.
10. **pnpm 11-era defaults** (1-day minimumReleaseAge, strictDepBuilds, blockExoticSubdeps per pnpm docs) mitigate Shai-Hulud-class worms only if the repos' pnpm version/config actually enable them; verify, do not assume.
