# Shared brief for all security-audit agents (2026-10-27)

You are one specialist in a multi-agent, STRICTLY READ-ONLY security audit of TrenchersAI.
Audit lead = the orchestrating session. Your output = ONE markdown file in
`/home/anand/TrenchersAI/architect/security-audit/_work/<your-domain>.md` (create it; you may also drop
supporting evidence files into `/home/anand/TrenchersAI/architect/security-audit/evidence/` with a
`<domain>-` filename prefix). Write NOTHING anywhere else. Use the scratchpad only for throwaway scripts.

## Hard rules (override everything else)
1. READ-ONLY. Never edit/create/delete files outside the two directories above and your scratchpad.
   No git write operations (no checkout, stash, commit, branch, fetch into repos, worktree add). No `cargo build/test/run`,
   no `pnpm install`, no formatters, no `npm audit fix`, no `cargo install`. No kubectl/az/curl/MCP
   calls that mutate anything: kubectl only `get/describe/logs/top/auth can-i`; az only `show/list`;
   Cloudflare only GET. Ops MCP: only tools whose description says Read-only; NEVER `secrets_reveal`,
   `db_execute`, `platform_*set*`, `slack_post`, or anything marked MUTATES.
2. No active testing against production: no attack payloads, no load, no fuzzing, no scans, no
   authenticated requests. At most a handful of plain idempotent unauthenticated GET/HEAD requests to
   documented public endpoints (e.g. `/health`, `/openapi.json`, `/metrics`) are allowed to confirm
   exposure; log every such request (URL, status) in your file. Nothing else.
3. Never print secret VALUES (tokens, keys, passwords, JWTs, connection strings with passwords, seed
   phrases). Reference by file:line + key NAME + a 6-char redacted fingerprint at most.
4. Evidence or it did not happen. Every finding cites `path:line` in the snapshot below (and the
   live object name for cluster/Cloudflare evidence). Quote minimally. Distinguish clearly:
   CONFIRMED-VULN / CONFIRMED-MISCONFIG / PLAUSIBLE-NEEDS-VALIDATION / DEFENSE-IN-DEPTH / REJECTED.
   If something is secure, say so with the evidence (negative findings are valuable).
5. Do not inflate. Do not pad. Depth over breadth, but follow every material lead to the end.
   Verify the same pattern across all services once found in one.

## Code under audit (immutable `git archive` snapshots of origin/main; read these, not the dirty checkouts)
- solana-terminal  @ 894447ef35941b1fc74eb57462feb570ea523efc (origin/main, 2026-10-27 13:05Z)
  path: /tmp/claude-1000/-home-anand-TrenchersAI/5e511010-49a4-4df9-9bd7-4b48114af516/scratchpad/src/st
  DEPLOYED prod image = 8cd98cfdbb5786bc3f4da1d14ca6d4dc78c29e4b (main minus one rustfmt commit). Treat as identical.
- trenchers_fe     @ 96fd1238aa2adf178e0f6f97830ef71c96784e9b (origin/main, 2026-10-26 20:18Z)
  path: /tmp/claude-1000/-home-anand-TrenchersAI/5e511010-49a4-4df9-9bd7-4b48114af516/scratchpad/src/fe
- trenchers-ops    @ c97869e2262d1292d25229a3eed28aece9666088 (ops control plane / MCP server, Next.js)
  path: /tmp/claude-1000/-home-anand-TrenchersAI/5e511010-49a4-4df9-9bd7-4b48114af516/scratchpad/src/ops
Git history (read-only `git log/show`) is available in /home/anand/TrenchersAI/solana-terminal and
/home/anand/TrenchersAI/trenchers_fe (DO NOT touch their working trees; they are dirty and stale).
Cite paths relative to the repo root, e.g. `solana-terminal/crates/st-api/src/routes/bots.rs:120`.

## Platform facts already established by the lead (do not re-derive; build on them)
- Backend: Rust workspace (axum/tokio/sqlx/redis/clickhouse). Services on AKS `franktrench-production`
  (germanywestcentral), ns `trenchers` (prod) + `staging`. Images ghcr.io/trenchersai/solana-terminal/*:<sha>.
  Public LBs (locked to 15 Cloudflare CIDRs via loadBalancerSourceRanges): st-api 4.182.3.94:80->8080,
  st-indexerd 4.182.101.29:80->8082, st-ws-server 20.113.126.88:80->8081, st-mcpd 9.141.149.91:80->8080
  (+ staging equivalents). OPEN to 0.0.0.0/0: chatwoot-web 20.79.125.62, st-support-public 9.141.151.255,
  glitchtip-web 20.113.8.92, monitoring-grafana 9.141.1.24, staging/arena-gateway-public 20.113.112.98:443.
  ZERO NetworkPolicies in any app namespace. No Pod Security Standards labels on any namespace.
  All st-* prod app pods run as root (runAsNonRoot=false) with default SA; SA token automount default.
  ServiceAccount ci-deployers/gh-deploy-prod is bound to cluster-admin (CI identity = cluster-admin).
  Redis: `redis:7-alpine` StatefulSet in ns trenchers; ClickHouse 24.8.14.39 StatefulSet (caps IPC_LOCK, NET_ADMIN).
  Postgres = Supabase (project bynujapzlohulagszxoe); 108 public tables without RLS (advisor ERROR).
- Frontend: Vite+React SPA on Vercel, prod host trenchers.ai apex (NOT Cloudflare-proxied; DNS-only CNAME to Vercel; beta.trenchers.ai redirects there).
  Apex trenchers.ai = separate Next.js marketing site on Vercel. CSP is Report-Only (vercel.json).
- Cloudflare zone trenchers.ai, plan "Pro Website". ssl=full zone-wide BUT a Configuration Rule sets
  ssl=flexible (plaintext CF->origin) for all api/ws/pulse/mcp/grafana/glitchtip/chatwoot/ops hosts.
  No managed WAF ruleset deployed (http_request_firewall_managed entrypoint does not exist).
  Custom WAF rules: scanner-path block, empty-UA block, odd-method challenge, + 2 incident rules
  (AS54600/IP block; `/candles` + `to=1793073114` fingerprint block). Rate limits (2 = Pro max):
  600 req/10s/IP on api+pulse hosts; 40 req/10s/IP on `/candles`. DNSSEC pending. Page Shield off.
  Bot Management API = auth error (super bot fight mode state unknown). Last 24h: 12.5M managed_challenge
  + 2.3M block by L7 DDoS on pulse-production; 1.44M blocked by the fingerprint rule -> the botnet is STILL running.
- Incident 2026-10-27 11:31-13:03Z: botnet flood of GET /terminal/6Lpv…4444/candles?res=1S&to=1793073114&limit=301
  OOM-looped st-indexerd (20Gi). Fixes: PR #4049 (candle-page semaphores 24 global / 4 per mint, 503 after
  500ms wait) + #4050 (malloc_trim loop). Post-mortem = Linear TRE-8292. Frontend aborts page requests at 20s and
  re-requests (retry amplification). Indexer logs lack client IP/UA.
- Prior audits to VERIFY STATUS AGAINST (do not blindly repeat; say fixed/open/regressed with evidence):
  /home/anand/TrenchersAI/.superstack/security-reports/solana-terminal-2026-08-24.md (C1 .env.frankfurt in git
  history commit 56ba75b9 — file untracked 2026-08-24 but history NOT purged; rotation status unknown; H1 indexer
  public; H3 JWT in localStorage; M1 /metrics public; M2 swagger; M3 auth rate limit; M6 shared OPS_SERVICE_TOKEN;
  M7 CORS; M8 no netpol; M9 public ops LBs) and /home/anand/TrenchersAI/architect/cloudflare-pro-architecture.md
  (anonymous WS firehose, 21 /internal/* routes internet-reachable, ST__SERVER__ENVIRONMENT unset -> dev mode,
  Helius key in bundle, LOGIN_WHITELIST_ENFORCED false).

## Required output format for each finding (strict)
```
### <ID-prefix>-NNN  <title>
- Class: CONFIRMED-VULN | CONFIRMED-MISCONFIG | PLAUSIBLE-NEEDS-VALIDATION | DEFENSE-IN-DEPTH | REJECTED
- Severity: Critical|High|Medium|Low|Informational   Confidence: High|Medium|Low
- Affected: <repo/service/component/endpoint/resource>
- Evidence: <path:line … minimal quotes, secrets redacted; live object names; commands run>
- Missing property: <what security property is violated>
- Attack scenario: <attacker profile, prerequisites, steps>
- Impact: <C/I/A/financial/operational>
- Exploitability conditions: ...
- Validation: <what was verified safely; or exactly what is missing and the safe test that would settle it>
- Existing controls: <what mitigates today and why insufficient>
- Remediation (do not implement): ...
- Regression test / verification procedure: ...
- References: <CWE-xxx, OWASP item, vendor doc>
- Related: <other IDs>
```
Use the ID prefix assigned in your task. Number sequentially from 001. End your file with:
(a) a "Verified-secure / rejected hypotheses" section, (b) "Coverage" (what you inspected, what you did not,
tools/commands run, requests made), (c) "Open questions needing access or authorized tests".
Report back to the lead with ONLY: file path, counts by severity, and the 3 most important findings in one line each.
