# 16 — Attack paths and abuse cases (risk-chain register)

Scope note. This register deliberately stays at the level of *which weaknesses combine, what each link
needs, and which control breaks the chain*. Operational detail of how a link would be exercised is not
reproduced here; the per-finding "Attack scenario" fields in the specialist files under `_work/` carry the
code-level reasoning for remediation engineers. Nothing in this register was exercised against any environment.

Status: **Confirmed chain** = every link verified in code, configuration or live state, with any required
precondition labelled; **Hypothetical** = at least one link unverified.

## A. Confirmed chains

| ID | Chain (links as finding IDs) | Precondition | Impact | Control that breaks the chain | Roadmap |
|---|---|---|---|---|---|
| AP-1 | Distributed request flood on indexer routes: CF-004 → DOS-001 / DOS-003 (and DOS-008 from the WebSocket side; CF-002 as an edge-bypass variant) → OBS-001 (late detection) | none (demonstrated 2026-10-27; botnet still active at audit time) | availability of charts/pulse/ingest; restart data gaps | origin admission + fairness on every expensive route; origin authentication; request-rate/shed alerts | P0-1, P0-2, P1-3 |
| AP-2 | In-cluster foothold → DB-001 (unauthenticated Redis) → DB-002 (unsigned bot command frames) | a code-execution bug in any pod reachable from the flat network (K8S-004, K8S-008, INF-002) — not demonstrated | integrity of live-bot trading; also leader-lease, revocation-key and registry tampering | Redis ACL + NetworkPolicy; HMAC on command frames | P0-3 |
| AP-3 | Foothold in an st-* workload → K8S-001 (all custody/identity secrets in the environment) → DB-006 / FE-006 (no key separation, no signer policy) | a code-execution or environment-disclosure bug in one of eight workloads, two of them internet-facing — not demonstrated | total custody and identity compromise | per-workload secrets; custody keys only in signing pods / KMS; Privy policies; non-root, read-only pods | P0-4 |
| AP-4 | Staging or testing access → K8S-002 (production custody values present in staging) | staging namespace/CI access or a staging foothold; testing-cluster reach via INF-002 | total custody compromise | distinct staging values; rotate shared values; peering deny rules | P0-5 |
| AP-5 | Repository write access (IAM-002: no 2FA requirement) → IAM-001 (repo-level cloud/cluster secrets) → INF-001 / IAM-006 (SP with subscription-wide rights and SOPS decryption) or K8S-005 (cluster-admin SA); SCM-001 for the ops repo | a collaborator account (phished or malicious) | total platform and secret compromise | org 2FA; environment-scoped secrets with reviewers; SP demotion/rotation; cert rotation; OIDC; ops branch protection | P0-6, P1-1 |
| AP-6 | IAM-003 (June-2026 secrets in git history) → use of unrotated values | equality of leaked and live values (unverified; owner test in 15 §6) | total custody and session compromise, silent | rotate everything unrotated; purge history; push protection | P0-7 |
| AP-7 | CF-001 (plaintext Cloudflare→origin leg) → disclosure of bearer tokens / raw keys (TRD-004) or substitution of prepared transaction bytes signed headlessly (FE-005) | an on-path position between Cloudflare and Azure — not demonstrated | session theft; fund loss | origin TLS + Full (strict) + Authenticated Origin Pulls; client-side instruction allow-list; signed prepare responses | P0-8, P1-5 |
| AP-8 | INJ-001 (outbound fetches driven by on-chain token metadata, no address guard, non-blind) → K8S-004 (reachable internal services) → OBS-010/K8S-009 (unauthenticated monitoring plane) | one token creation on-chain (cheap); which internal endpoints answer is unverified (15 §6) | internal data disclosure; monitoring tamper; indexer memory pressure (INJ-003) | SSRF-safe outbound client; egress NetworkPolicy; image content allow-list (INJ-002) | P1-4 |
| AP-11 | FE-004 / FE-003 / OBS-007 (token in localStorage, unmasked replay, token in edge analytics) → APP-001 (indefinite refresh, no revocation) | access to any of those stores | account takeover for as long as the attacker refreshes | revocable sessions with absolute max age; token out of URLs; masked replay; WS tickets | P1-6 |

## B. Hypothetical chains (at least one link unverified)

| ID | Chain | Unverified link | Impact if real | Validation needed (15 §6) | Roadmap |
|---|---|---|---|---|---|
| AP-9 | INJ-004: public support widget identity trusted as the product user id → cross-account PII through the support agent | Chatwoot inbox HMAC enforcement state | confidentiality of user data | read the inbox setting; staging test with two test accounts | P1-7 |
| AP-10 | DB-003: 108 RLS-less tables with full grants to `anon`/`authenticated` → read/write through the Data API | Data API enabled for `public`; anon key in attacker hands (not found in any snapshot) | total data compromise | dashboard check; key rotation | P0-9 |
| AP-12 | SCM-003 / IAM-001 / FE-019: frontend merge without required checks or a stolen team deploy token → malicious bundle → users sign with embedded wallets (FE-005) | insider or token theft | mass fund loss | — (governance) | P1-1, P1-5 |
| AP-13 | SCM-009: ops control plane runs Next.js/next-auth versions with critical advisories; `_next/image` outside auth → INF-005 (ops holds kubeconfigs, SP, DB creds) | reachability of the advisories in this configuration | total | version check in the running image; disable the optimizer | P1-2 |
| AP-14 | INJ-009: untrusted retrieved text in the AI agent context → live bot configuration changes | whether a same-turn user confirmation is required | integrity of live bot configs (bounded by validation) | staging eval with injected search results | P2 |
| AP-15 | INJ-008: unauthenticated holmes `/ask` with cluster-wide log/configmap read, reachable by any pod | whether secrets are present in logs/configmaps | confidentiality; LLM spend | review of configmap contents; auth on the endpoint | P2 |
| AP-16 | TRD-011: referral + rakeback exceeding 100 % of fee for an attacker-controlled upline | existence of a near-zero-impact wash route at Titan volume | slow treasury leakage | accounting invariant query | P2 |

## C. Abuse cases without a foothold (product-feature abuse by any signed-up account)

| Abuse | Findings | Current limit | Needed |
|---|---|---|---|
| Keyed-RPC credit burn through the relay | API-006, FE-001 (public key) | metering only | per-user budget; key rotation |
| Bot-engine exhaustion via mass bot creation | TRD-008, APP-003 | 1 000/account, non-atomic | creation rate limit; atomic cap; botd admission |
| Protected-slot exhaustion with slow reads | DOS-005 | 60/min/user | timeouts; shedding; limiter inside auth |
| Legacy wallet routes as a key channel | TRD-004 | 3/h export (fails open) | retire or step-up |
| Share-image hosting / polyglot uploads | FE-014 | 4 MB, magic bytes | fail-closed quota; re-encode |
| Interest-set poisoning with arbitrary mint strings | INJ-007 | 4 096 cap | registry-known mints only |
| Consent auto-approval to native/loopback MCP clients | APP-006 | money moves need approval | explicit consent for powerful scopes |

## D. What the 2026-10-27 incident proved and did not prove

- Proved: edge detection works but is challenge-heavy; per-IP limits do not stop distributed traffic; the
  origin had no admission control; detection depended on the OOM; attribution depended on Cloudflare data.
- Did not prove: that the current rules stop a repeat (the send rate fell only when the attacker stopped);
  that the fixed memory steady state holds (heap levelled at ~7 GB, not 4.7 GB); that the frontend no longer
  amplifies (fix unmerged).
