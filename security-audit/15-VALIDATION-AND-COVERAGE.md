# 15 — Validation and coverage

## 1. Method

Static analysis of immutable `git archive` snapshots (origin/main at the start of the audit), git-history
inspection, manifest and workflow review, read-only inspection of live Cloudflare, AKS, Azure, Supabase and
observability state, lockfile-based dependency analysis, and external research. Ten specialist agents worked
in parallel from a shared brief (`_work/BRIEF.md`); the lead cross-checked overlapping claims, resolved
duplicates, re-verified several live facts and normalised severities.

## 2. Repositories and directories examined

| Repository / area | Examined | Not examined or shallow |
|---|---|---|
| `solana-terminal` (34 crates, ~1.9 M LOC) | st-api (router, middleware, auth, rate_limit, error, admin*, internal_ai, solana, wallets, orders, trades, users, copytrade, bots create/transition/caps, bot_wallet headers, managed_wallets, tier_claim, rewards, gamification, share, x, wallet_tracker_proxy, profile images, MCP oauth/tokens/cimd/policy/gate, ops_view, live_confirm, share_watcher), st-users (jwt, auth, privy_auth, wallet), st-signing (bot_keystore, privy headers), st-engine (treasury, rakeback_payout, executor fee/validation/Jupiter paths, cosign/client_signing, route_bridge), st-ws-server (main, ws_route, pulse_route, auth, resync), st-ws manager, st-indexer (http_server router/candles/page/admission/trades/img/search/admin/debug/CORS/client-ip, terminal/*, registry_metadata, image_cache, identity_ch, search_ch, trade_backfill guards, alloc), st-indexer-parsers (scripted panic scan + manual high-risk parsers), st-indexer-core (batch_route, http_tls, writer QueryBuilder), st-common (metrics, http, validation, bot_channels, types), st-db (pool, repos sampled, migrations runner), st-botd (control consumer, http), st-mcp (http, limits, tools, upstream, config), st-chlog sender, st-wallet-tracker (api auth, bind usage), st-ai (auth, routes_internal, tools, write tools, external tools, limits), st-support (webhook, internal routes, tools, db_read, identity), st-labd/alt-fleetd binds, k8s/frankfurt (apps, data, cluster, secrets key names, monitoring rules/tests/values, chatwoot, docs), docker/*, .github/workflows (24), .sops.yaml, Cargo.toml/Cargo.lock, migrations (count + destructive grep), docs/architecture headers | st-sniper internals (110 k LOC), st-copytrade, st-gamification beyond referral/rakeback, st-privacy, st-replay, st-bench, per-venue builders (raydium/meteora/pump math), Jito/lander retry internals, st-wallet-tracker imported-wallet logic, account_deletion, ~630 non-constant SQL `format!` sites in internal batch jobs (spot-checked by variable origin), Redis pub/sub payload deserialisation from non-st-api producers, all 7 DROP/TRUNCATE migrations individually, treasury_sweep body |
| `trenchers_fe` (~805 k LOC) | vercel.json, public headers/redirects/bridge, api/ functions, lib/env, auth, auth-redirect, ops-view, legacy-session-bridge, analytics, chatwoot, session-wallet, client-swap-signer, client-signed-swap, privy-delegation, safe-url, api-mcp, connect pages, chat-markdown, insight sidebar, ws + reconnect policy, pulse-backoff, candle path (candle-page, pulse-candles, datafeed retry/poll), vite.config build section, package.json/lockfile, all five workflows, docs (security-headers, mcp-connect, session-reset, deployment), build scripts; git history of env files and env.ts; local branch `fix/candle-page-retry-backoff` | most of `src/lib/tradingview/*`, page-level hydrate counting, `.claude/` skill files, Vercel project settings, preview/dev builds |
| `trenchers-ops` | middleware, all public/excluded API routes, MCP route/auth/sql/limits/tokens/platform/console tools, holmes-api, Slack interactivity, desk/resend, modal/upload, secrets-session, crypto, deploy workflow, Dockerfile(s), compose/README | UI pages, most of `src/lib` beyond the tools listed, slack-standup-bot |
| Git history | `.env.frankfurt`, `.envrc.local`, `dump.rdb`, `image_cache`, fe `.env.*`, env.ts evolution, SOPS file history (ciphertext-line fingerprints only) | full-history secret scan with a dedicated tool (gitleaks/trufflehog not available) |

## 3. Services and systems inspected (live, read-only)

| System | Access used | What was read |
|---|---|---|
| AKS `franktrench-production` | `kubectl get/describe/auth can-i` (context `franktrench-production-admin`) | namespaces, services, pods, deployments/statefulsets/cronjobs (images, envFrom, securityContext, managedFields), NetworkPolicies, RBAC (cluster/role bindings, can-i for SAs), PDB/HPA, secret **key names** and three boolean/empty config values (`LOGIN_WHITELIST_ENFORCED`, `ST__SERVER__ENVIRONMENT`, `ADMIN_USER_IDS` emptiness), connection-string shapes with credentials masked, 6-char SHA-256 fingerprints for staging-vs-prod equality (computed in a pipe, never persisted) |
| AKS `trenchers-testing` | a few `kubectl get` calls by one agent (context lookup) | services, netpol, namespaces, bindings |
| Azure subscription | `az account/aks/vmss/network/role/ad/storage/monitor/security … list/show` | cluster profile, node pools, NSG, VNet peerings, role assignments, SPs, storage accounts/containers, diagnostic settings, alert rules, Defender pricing |
| Cloudflare zone | token GET + GraphQL | zone/plan, settings, DNS, rulesets (custom, rate-limit, config, cache), managed/DDoS/bot endpoints (auth errors recorded), 24 h and incident-window analytics, firewall events |
| Supabase (prod project) | MCP advisors, extensions, project URL, 4 SELECT-only catalog queries | linter results, roles/grants/default ACLs/columns |
| Prometheus / Loki / alert store / audit log / Defender | ops MCP read-only tools | memory/heap/restart series, terminal request metrics, alerts list, pod logs (tempo previous), audit entries, Defender posture |
| Linear | `get_issue` TRE-8292 | post-mortem text |
| GitHub | `gh api` GET | org settings, repo settings, rulesets, branch protection, environments, secret **names/dates**, runners, Dependabot alerts, collaborators |
| Public endpoints | plain unauthenticated GET/HEAD (see §5) | exposure confirmation only |

## 4. Tools and commands

| Tool | Version / mode | Use | Side-effects check |
|---|---|---|---|
| `git archive`, `git log/show/cat-file/ls-remote/diff/reflog` | system git | snapshots and history | read-only; snapshots in the session scratchpad |
| `grep/sed/find/awk/python3 -I` | — | code and manifest analysis, scripted scans (routes, `format!` SQL sites, parser panics, bundle env keys) | read-only |
| `kubectl`, `az`, `gh`, `curl` | installed CLIs | live read-only inspection; Cloudflare/OSV/public-asset GETs | only read verbs / GET |
| `pnpm audit --prod --json --ignore-registry-errors` | pnpm 10 | fe and ops lockfile advisories | reads lockfile, queries registry; writes nothing |
| OSV `querybatch` API | api.osv.dev | Cargo.lock advisories (976 crates) | network read |
| Supabase MCP, ops MCP, Linear MCP | read-only tools only | see §3 | server-enforced read-only |
| WebSearch / WebFetch | — | research (14) | network read |
| Not available and not installed | `cargo audit`, `cargo deny`, `cargo tree -i`, trivy/grype, gitleaks/trufflehog, semgrep, kube-linter, checkov | — | installing would write outside the audit directory |

## 5. Live requests made (all unauthenticated, idempotent, no parameters, no payloads)

| # | Request | Result | By |
|---|---|---|---|
| 1 | `GET https://api-production.trenchers.ai/api/docs/openapi.json` | 200 | auth agent |
| 2 | `GET https://api-production.trenchers.ai/health` with a foreign `Origin` header | 200, origin not reflected | auth agent |
| 3 | `GET https://api-production.trenchers.ai/metrics` | 404 | auth agent |
| 4 | `GET https://pulse-production.trenchers.ai/backfill/status` | 200 | auth agent |
| 5 | `GET https://ws-production.trenchers.ai/metrics` | 200 | auth agent; re-checked by lead (200) |
| 6 | `HEAD https://trenchers.ai/`, `GET https://trenchers.ai/`, `GET …/assets/env-BLRxy9Is.js`, `GET …/assets/env-BLRxy9Is.js.map` (403), `HEAD https://beta.trenchers.ai/session-bridge.html` | 200/200/200/403/200 | frontend agent |
| 7 | `GET https://beta.trenchers.ai/` (308 → apex), `HEAD https://trenchers.ai/` | 308 / 200 | lead |
| 8 | `GET http://9.141.151.255/openapi.json`, `GET http://9.141.151.255/metrics` | 200 / 200 | infra agent |
| 9 | `HEAD http://74.162.155.245/login`, TCP 74.162.155.245:22 | timeout / timeout | infra agent |
| 10 | `GET https://ops.trenchers.ai/api/mcp` (no token) | 200 discovery JSON | infra agent |

No request was authenticated, repeated, or sent with attacker-controlled parameters. No requests were made to
Supabase, Privy, Helius or other third parties except OSV and Cloudflare's own API/analytics.

## 6. Operations intentionally not performed

- Any write: no `kubectl apply/edit/patch/exec/port-forward/rollout/scale/set`, no `az` mutations, no Cloudflare
  PUT/POST/DELETE, no DB writes, no Redis commands, no git checkout/commit/branch/push/stash/worktree changes.
- Any active test: no load, fuzzing, scanning, exploit attempts, authenticated requests, in-cluster
  connectivity probes, Redis/ClickHouse connections, Chatwoot identity tests, AI prompt-injection tests.
- Secret handling: no decryption of SOPS files; no printing of secret values; the hash comparison of leaked
  `.env.frankfurt` values against the live Secret was **refused by the harness** and not retried (owner test below).
- Tool installation (`cargo audit`, scanners) because it writes outside the audit directory.

## 7. Verified hypotheses, rejected hypotheses and open questions

Verified-secure items are listed in `05-FINDINGS-REGISTER.md` §12 (and in each `_work` file). Open questions
that need access or authorised tests:

| # | Question | Owner-run safe check | Settles |
|---|---|---|---|
| 1 | Do the leaked June-2026 values equal the live Secret values? | locally compute `sha256(value)[:6]` per key for both, print SAME/DIFFERENT only | IAM-003 severity (High vs Critical) |
| 2 | Is the Supabase Data API enabled for `public`; was the anon/service key ever exposed? | dashboard Settings → API; key rotation | DB-003 exploitability |
| 3 | Chatwoot website inbox "Enforce user identity validation" state | Chatwoot admin UI / inbox config | INJ-004 |
| 4 | Privy dashboard policies / key quorum on the authorization key | Privy dashboard | FE-006, K8S-001 blast radius |
| 5 | Cloudflare Super Bot Fight Mode state, DDoS override, Notifications policies, Logpush eligibility | dashboard; account-scoped read token | CF-009, OBS-005, CF-011 |
| 6 | Which internal URLs answer unauthenticated GETs from the indexer pod (Loki, Prometheus, ClickHouse `default` user, Alertmanager) | staging pod `curl` (authorised) | INJ-001 internal reach |
| 7 | Is the old repo-level admin kubeconfig still valid? | `kubectl --kubeconfig <old> auth can-i '*' '*'` from a throwaway shell | IAM-001 |
| 8 | Azure MFA / Conditional Access / PIM for Owners; what is `github-billing@…`; where SP secrets live | Entra admin | INF-001 |
| 9 | Supabase PITR/backup state; last ClickHouse recovery point in `ch-backups` | dashboard; Storage Blob Data Reader | INF-004 |
| 10 | Are `quinn-proto`/`zstd` compiled into shipped binaries; which st-api routes skip `check_rate_limit` | `cargo tree -i` (read-only) on a clean clone; grep | SCM-008, DOS-005 |
| 11 | Prod row counts of legacy custodial keys (`wallets.encrypted_key`, `bots.encrypted_secret_key`) | read-only SQL via ops MCP (was denied in this run) | TRD-004 priority |
| 12 | Why the flood stopped at 12:27–12:28Z; whether the 13:05 AS24560 burst was legitimate | Cloudflare analytics | OBS-006 false-positive assessment |
| 13 | Azure action-group call log for the four OOM episodes | Azure Monitor | OBS-003 |
| 14 | Live heap growth on the #4050 pod (levelled at ~7 GB at 15:31Z) | heap profile on staging | DOS-010 |
| 15 | Vercel env-var names per scope; Helius key restrictions; GHCR package visibility; org members without 2FA | Vercel/Helius/GitHub dashboards (`read:packages`, org-owner token) | FE-001/020, SCM-006, IAM-002 |

Staging-only controlled tests proposed (not executed) are listed in `06 §6`, `12` and the specialist files.

## 8. Coverage matrix by security domain

| Domain | Inspected | Evidence | Found | Uncertain / needs access |
|---|---|---|---|---|
| Authentication / authorization | st-api, st-users, st-ws-server, st-mcp, indexer gates, wallet-tracker, st-ai, st-support | code + 5 live GETs + live config values | APP-/API- | per-handler review of all ~170 protected routes (sampled) |
| Availability / DoS | all public services, data-tier limits, manifests, FE client | code + Prometheus + CF analytics | DOS-, FE-007/008 | staging load tests |
| Data access | PG/Redis/CH code and config, Supabase catalog, ops MCP | code + catalog + manifests + live args | DB- | Data API state, PITR, Redis stream trimming |
| Trading / custody | signing, engine, botd control, money routes, MCP policy | code + manifests + SOPS history | TRD-, RS-, DB-002/006 | rotation equality, Privy policies, sniper internals |
| Input validation / injection | indexer HTTP, parsers, st-api, WS, MCP, st-ai, st-support, ops routes | code (scripted + manual) | INJ- | internal reach from pods, AI eval |
| Frontend | fe source, bundle, workflows, headers | code + bundle + live headers | FE- | Vercel settings, page-level hydrate counts |
| Edge | zone config, rulesets, analytics | API + GraphQL | CF- | bot/DDoS settings, notifications |
| Kubernetes / cloud | manifests + live cluster + Azure | kubectl/az | K8S-, INF- | MFA/PIM, ops VM NSG, in-pod tests |
| Secrets / supply chain / CI | workflows, Dockerfiles, lockfiles, GitHub settings, git history | gh API + OSV + pnpm audit | IAM-, SCM- | old kubeconfig validity, GHCR visibility, cargo tree |
| Observability / IR | alert rules, metrics code, live alert store, CF timeline, runbooks | prom/loki/alerts/CF/az | OBS- | CF notifications, Azure call log |

## 9. Remaining audit gaps (honest statement)

- No dynamic testing: "confirmed" means verified by reading; exploitability of chains that need a code-execution
  bug (AP-2/3/8) is not established.
- Very large crates (st-sniper, st-indexer internals, tradingview libs) were sampled, not read in full.
- Dependency reachability for Rust advisories is argued, not proven with `cargo tree`.
- The audit observed a moving target: Cloudflare rules, the incident mitigations and origin/main changed during
  the day; findings are pinned to the stated commits and timestamps.
