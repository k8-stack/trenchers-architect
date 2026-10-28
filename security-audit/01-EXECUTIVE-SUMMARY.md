# 01 — Executive summary

Read-only security assessment of the TrenchersAI platform, 2026-10-27, triggered by the candle-request flood
that OOM-looped the production indexer that morning. Code audited at `solana-terminal@894447ef3` (production
image `8cd98cfdb`), `trenchers_fe@96fd1238a`, `trenchers-ops@c97869e2`; live Cloudflare, AKS, Azure, Supabase
and monitoring state sampled the same day. Nothing was changed, nothing was exploited; "confirmed" means
verified by reading code and configuration or by observing live state. No overall score is given.

## 1. Posture in plain English

The application layer is in better shape than the infrastructure around it. Object-level authorisation, JWT
algorithm handling, Privy login, MCP OAuth, SQL parameterisation, money-out destinations, double-spend guards
and the frontend's XSS/redirect hygiene all held up under review. The serious risk sits in **how secrets,
networks and identities are arranged**: the keys that control user funds and the treasury are present in
the environment of every backend pod, including the two internet-facing non-API services and the staging
namespace; the Redis that carries live-money bot commands has no password and no network isolation; CI, the
operator laptop and several cloud service principals hold unlimited control; and the June-2026 secret leak in
git history has no evidence of rotation for the keys that matter most. A single code-execution bug anywhere
in that flat environment, or one compromised collaborator account, is today a path to total loss.

Availability is the second theme. The incident fix bounds memory but not service: the candle route can still
be browned out platform-wide with a handful of mint strings, every other expensive market-data route has no
admission control at all, no service has a request timeout, the anonymous WebSocket has no caps, the only
edge rate limits are per-IP (a plan constraint), any other Cloudflare tenant can bypass the zone's rules by
proxying to the published origin IPs, and the first alert during the flood was the OOM itself. The botnet
was still sending ~17 M blocked requests per day at the time of inspection.

## 2. Findings at a glance

| Severity | Count | Notable |
|---|---|---|
| Critical | 1 | K8S-002 staging holds production custody/identity secrets |
| High | 31 | shared secret into public pods (K8S-001); unauthenticated Redis + unsigned bot commands (DB-001/002); CI cluster-admin (K8S-005); public API server with local admin accounts (K8S-006); no NetworkPolicies (K8S-004); repo-level cloud secrets + no org 2FA (IAM-001/002); unrotated June leak (IAM-003); plaintext Cloudflare→origin + any-tenant bypass + no managed WAF + IP-only limits (CF-001…004); candle brownout and unbounded routes (DOS-001/003); no timeouts / queueing limiter (DOS-005); Redis hang (DOS-006); WebSocket caps (DOS-007); shared ClickHouse (DOS-004); no CH backups (INF-004); subscription Owner SPs (INF-001); Helius key in the bundle (FE-001); unmasked session replay (FE-003); headless signing over plaintext (FE-005); SSRF from on-chain metadata (INJ-001); support-bot identity spoofing (INJ-004); RLS-less Supabase tables (DB-003); ops repo unprotected (SCM-001); ops Next.js advisories (SCM-009); no flood detection (OBS-001); slow/unverifiable edge escalation (OBS-005) |
| Medium | 59 | admin/internal routes on public listeners behind static tokens; environment gate unset (Swagger live); legacy wallet routes; RPC relay budget; bot-creation limits; root containers; open ops LBs; Grafana/Loki read all Secrets; image content injection; retry amplification (fix unmerged); CSP report-only; deploy governance; dependency drift; observability decay |
| Low | 37 | hardening and hygiene items |
| Informational | 6 | — |

Full register: `05-FINDINGS-REGISTER.md` (134 canonical findings after merging 27 duplicates).

## 3. The five most important risks

1. **Custody keys are everywhere.** `TREASURY_MASTER_SEED`, `BOT_KEYSTORE_MASTER_KEY`, payout keypairs and the
   Privy app secret + authorization key (which can sign for every delegated user wallet outside the backend's
   own checks) are mounted into eight workloads, two of them internet-facing, all running as root in a network
   with no policies, and the same values sit in staging. (K8S-001, K8S-002, DB-006, FE-006)
2. **The bot command bus is open.** Redis has no authentication, is reachable from every pod and from the
   peered testing network, and the frames that tell the bot engine to buy or sell are unsigned. (DB-001,
   DB-002, K8S-004, INF-002)
3. **Identity and CI are over-privileged and under-protected.** Any pushed branch can read the SOPS service
   principal (subscription Contributor + Key Vault Crypto Officer) and an old admin kubeconfig; the current CI
   identity is cluster-admin with a non-expiring token; the API server is public with local admin accounts;
   the org does not require 2FA; the ops repo deploys on an unprotected branch; the June secret leak remains
   in history with no rotation evidence for the custody keys. (IAM-001/002/003, K8S-005/006, SCM-001, INF-001)
4. **The edge and origin do not form a closed system.** Cloudflare talks to every origin in plaintext, the
   origin trusts any Cloudflare IP (so any tenant can bypass the zone's rules, including the incident blocks),
   the managed WAF is not deployed, and rate limits are per-IP only. (CF-001…004)
5. **Availability controls stop at one route.** Candle pages are the only admission-controlled indexer route
   and their semaphore can be saturated by anyone; everything else is unbounded; no timeouts, no shedding, no
   WebSocket caps, no request-rate alerts, a single indexer/ClickHouse/Redis/botd, no ClickHouse backups, and
   the frontend still amplifies retries. (DOS-001…007, OBS-001, INF-004, FE-007)

## 4. DDoS and resource-exhaustion assessment (the incident)

- The flood (~32.9 M requests in 58 min, ≥100 IPs from the first minute) reached the origin at 47 %; the
  600/10 s per-IP limit blocked 3 %; L7 DDoS challenged 38 % (useless against bots, harmful to real XHR).
- The fingerprint rule (`to=1793073114` = 2026-10-27T03:51:54Z, a replayed cursor) cut origin-forwarded
  traffic within a minute but is incident-specific and mint-agnostic; the send rate dropped only when the
  attacker stopped at 12:27–12:28Z. The post-mortem's attacker-evolution, rollback-image and stabilisation
  numbers are inaccurate (heap now ~7 GB, not 4.7 GB; working set 12.2–12.7 GB).
- Origin controls now: 24 global / 4 per-mint candle permits with 503 after 500 ms (bounds memory, enables a
  brownout), malloc_trim every 30 s. Missing: admission on all other routes, timeouts, per-client fairness,
  WebSocket caps, caching, origin authentication, request-rate and shed alerts, client-IP logs, a merged
  frontend backoff fix. Details and tests: `06`, `08`, `11`.

## 5. Data confidentiality and integrity

- 108 Supabase `public` tables have RLS disabled with full grants to `anon`/`authenticated` (exploitable only if
  the Data API is on and the anon key is held — both unknown). All services share the `postgres` role.
- Session replay runs unmasked and can capture MCP personal-access tokens; WebSocket JWTs are stored in
  Cloudflare analytics; the Helius key ships in the bundle.
- The support bot can be made to answer for another user if Chatwoot identity validation is off (likely).
- No SQL injection, no XSS sinks, no open redirects, no path traversal were found.

## 6. Trading and financial risks

- No request can name a money-out recipient and the server assembles every instruction (good); but a Redis
  writer can order sells/buys on live bots, the browser signs server bytes without checking them over a
  plaintext transport, the delegated signer has no policy, legacy passphrase-wallet routes still move raw keys,
  any free account can burn the keyed RPC budget and create ~1 000 bots, and referral+rakeback can exceed 100 %
  of fee for a self-owned upline at Titan volume.

## 7. Infrastructure and lateral movement

Flat network, root containers, no admission control, public monitoring/support LBs, Grafana admin for every
employee, Loki/Grafana service accounts that can read all Secrets, outbound fetches driven by on-chain
metadata with no address guard, VNet peering to the testing cluster, unauthenticated holmes LLM endpoint
with cluster-wide log/configmap read, no kube-audit export, no ClickHouse backups.

## 8. Immediate priorities (P0, days — full roadmap in `12`)

1. Separate staging secrets from production and rotate what was shared; split the shared Secret per workload;
   keep custody keys only in signing workloads.
2. Authenticate Redis, sign bot command frames, add Redis timeouts.
3. Enforce org 2FA, remove repo-level cloud/cluster secrets, protect the ops repo, demote the SOPS SP and the CI
   identity, rotate the old admin cert.
4. Run the owner-only hash comparison for the June leak, then rotate and purge.
5. Origin TLS → Full (strict) → Authenticated Origin Pulls; deploy the managed WAF (log → block); block instead
   of challenge on API hosts; re-size rate limits.
6. Origin admission control on every expensive route with per-client fairness; registry-known mints only for
   candle permits; request-rate/shed/memory-headroom alerts; Cloudflare notifications.
7. Close the Supabase Data API exposure; rotate the Helius key and fix frontend env inlining.

## 9. What is verified versus unknown

Verified live: Cloudflare rule set and analytics, cluster inventory and RBAC, secret key names and mounting,
staging/prod secret equality, Supabase grants, Redis arguments, Azure role assignments, GitHub settings and
secret names, the production bundle's env keys, three config values, memory series. Unknown and recorded as
such: rotation of the leaked values, Supabase Data API state and anon-key exposure, Chatwoot HMAC
enforcement, Privy policies, Cloudflare bot/DDoS/notification settings, Azure MFA/PIM, old kubeconfig validity,
ClickHouse recovery point, Supabase PITR, in-pod reachability of internal services. The full list with safe
owner-run checks is in `15 §7`.

Note: after the audit snapshot was taken, `origin/main` advanced to `5fd92a97d` (PRs #4048/#4053/#4054/#4056/
#4058, 2026-10-27 ~15:03Z) and production was redeployed to that commit; none of those PRs touch the areas of
the findings above, but they were not audited.

## 10. Addendum (2026-10-28): gaps found after this summary

See `17-GAP-ANALYSIS-2026-10-28.md` (55 new findings: 11 High, 28 Medium, 14 Low, 2 Informational). Changes
to the picture above:
- **Operator workstation and AI agents** belong beside risk 1:
  - live Cloudflare, database, AWS and bearer credentials sit in plaintext agent permission rules and
    transcripts;
  - agents are pre-approved for cluster-admin `kubectl`, `curl` and `gh secret` with no deny rules;
  - an unattended VM runs Claude with permissions bypassed (AGT-001/002/004/007).
- **Business continuity:**
  - the Azure startup credit ends in about 40 days with no confirmed paid fallback (VND-001);
  - there is no RTO/RPO, DR runbook or restore test (VND-004).
- **Edge:**
  - per-IP limits cannot separate real users from bots (one browser sends about 2,000 `/candles` per minute);
  - the emergency `/candles` limit blocked real users for about 19 h (CF-014/015);
  - recommendation `08` E3 is withdrawn.
- **Compliance:** sanctions and jurisdiction controls promised in the ToS are not implemented (PRV-004).
  Tracking starts without consent (PRV-001).
- **Trading:** the Token-2022 guard is strong. Classic SPL freeze authority is unchecked on manual and order
  buys (CHN-002), and bots have no platform-wide exposure breaker (CHN-003/004).
