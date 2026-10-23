# Legacy host inventory — beta / app / alpha / www.trenchers.ai → trenchers.ai

> 2026-09-10 later: the waitlist site was renamed **waitlist.trenchers.ai → docs.trenchers.ai** (CF CNAME `docs`, Vercel domain on `final_waitlist`, `waitlist.` is a 308 to `docs.`, `NEXT_PUBLIC_SITE_URL` updated; code in fe#4351 + wl#45). Read every `waitlist.trenchers.ai` below as `docs.trenchers.ai`.

Swept 2026-09-10 (Linear TRE-3145). Scope: trenchers_fe, solana-terminal, ops-TrenchetsAI,
waitlist-v3 (code, docs, tests, k8s), live cluster env, Vercel env, GitHub secrets,
Cloudflare DNS + rules, Supabase platform DB, ops DB, Chatwoot DB, st-support DB,
GlitchTip alerts, PostHog project.

## A. Runtime defects found (fixed in PRs)

| # | Where | Was | Fix |
|---|---|---|---|
| 1 | `solana-terminal k8s/frankfurt/chatwoot/chatwoot-bot.yaml:64` (live pod confirmed) | `APP_URL=https://beta.trenchers.ai` overrides the #2074 code default → support-reply email CTA/footer link to beta | st#2095; lands on next Frankfurt deploy |
| 2 | `ops-TrenchetsAI src/lib/access-email.ts` + GitHub secret `PLATFORM_APP_URL` + `/opt/ops/.env` on the ops box | `https://beta.trenchers.ai` → "Your spot opened" emails link to beta | ops#54 (default) + secret set to `https://trenchers.ai` 06:29 UTC; deploys on merge |
| 3 | Already-sent waitlist emails: `https://www.trenchers.ai/api/survey/unsubscribe?token=…` (RFC 8058 one-click POST), `/api/survey/<token>`, `/api/claim/<token>`, `/api/waitlist` | www → 308 → apex → app answers **405** (no redirect rule) → one-click unsubscribe silently fails, claim clicks lost | fe#4351: apex-host-gated **307** redirects → waitlist host |
| 4 | Vercel `final_waitlist` env `NEXT_PUBLIC_SITE_URL` (sensitive; runbook said `https://www.trenchers.ai`) | future sends would keep minting www links | set to `https://waitlist.trenchers.ai` (prod+preview) 06:31 UTC; effective on next deploy (wl#45 merge) |

## B. Config hygiene

| Where | Was | Status |
|---|---|---|
| SOPS `k8s/frankfurt/secrets/secrets.enc.yaml` `ST__SERVER__CORS_ALLOWED_ORIGINS` | includes dead `https://alpha.trenchers.ai`, `https://app.trenchers.ai`, stale `trenchers-e6uzih72t-….vercel.app` | **USER**: `sops set` blocked for the agent — command below |
| SOPS `k8s/staging/secrets/secrets.enc.yaml` same key | includes `https://alpha.trenchers.ai` | **USER** (command below) |
| `config/default.toml`, `st_ai/settings.py` default CORS | app/alpha | st#2095 → apex + www |
| `pulse-diag.ts telemetryEnvFor` | app. in production host list | fe#4351 (beta kept for stale tabs) |
| Cloudflare DNS `alpha.trenchers.ai` CNAME → `calm-pond-0f4f1dd0f.7.azurestaticapps.net` (proxied) | serves 404 | **USER decision**: delete record (nothing references it after the PRs) |
| ops DB `Scope` row `name='beta.trenchers.ai' kind=frontend env=production` | label in the secrets/service registry | **USER**: rename to `trenchers.ai` in ops UI (cosmetic) |
| GitHub repo `trenchers_fe` homepage = `https://trenchers-fe.vercel.app`, `waitlist-v3` = `https://waitlist-v3.vercel.app` | cosmetic | optional: `gh repo edit -h https://trenchers.ai` |

## C. Docs / comments / tests (fixed in the same PRs)

- trenchers_fe: CLAUDE.md, CONTRIBUTING.md, cursor_project_context.md (branch flow said main→alpha, production→beta; there is no `production` branch, main is prod on Vercel), DEPLOYMENT.md (rewritten for Vercel), docs/security-headers.md, docs/social-meta.md, docs/console-silencer.md, docs/mock-data.md, profit-share spec, .env.example, vite.config.ts, scripts/check-no-mock-flags.mjs, docs/apex-domain.md (+row), tests pulse-diag(-main), trace-propagation-urls.
- solana-terminal: DEPLOYMENT.md, docs/token-image-cdn-setup.md, k8s/frankfurt/docs/ERROR-TRACKING.md, test origins in st-indexer http_server.rs + st-api telemetry.rs. Left as history: docs/AZURE-LATENCY-PLAN.md (dated plan about alpha), docs/architecture/st-support.md (already says apex).
- waitlist-v3: docs/beta-invite-runbook.md (canonical host section), template comments, prisma comment.

## D. Checked and clean (no legacy host)

Supabase platform DB (feature_updates, bot_notifications, alerts, runtime_config, user_settings, bots, kol/x avatars, tokens, system_flags, ai memory, tuner, admin_audit — 0 rows; `login_whitelist` hits are `@trenchers.ai` emails), ops DB (DeskEmail/Note, ChatIssue, Secret, AllowedUser — 0), Chatwoot DB (canned responses, articles, portals, widget `website_url`=trenchers.ai, automation rules — 0; 2 bot messages from 09-02 carried beta via the env in A1), st-support DB (kb_articles 0; 1 historical kb_article_version + 1 support_turn), Vercel `trenchers-fe` env (prod `VITE_PUBLIC_SITE_URL`/`SHARE_REDIRECT_URL` = apex), GitHub vars, Cloudflare page rules/redirect rulesets (none), PostHog `app_urls` (empty), Alertmanager/Loki/bridge templates, Discord bridge, share watcher (`SHARE_URL_HOST` default `trenchers.ai`), PWA manifest (relative), locales, FE runtime src (only waitlist terms URL + apex constants), router/parser/admin repos.

## E. Deliberately kept

- `beta.trenchers.ai` Vercel 308 + CF CNAME (emails, share cards, support links, Slack history).
- `beta` in `telemetryEnvFor`, `legacy-referral.test.ts`, `vercel-redirect-hosts.test.ts` (assert beta is NOT matched), `stale-dom-recovery.test.ts` (real stack-trace fixture).
- GlitchTip/Linear "CSP report: … blocked https://beta.trenchers.ai" (TRE-3038, 3042-3044, 3047, 3055, 3096, 3125, 3130): tabs/PWAs opened on beta before the cutover load chunks/workers through the 308; CSP spec reports the pre-redirect origin and the policy is Report-Only, so nothing is blocked. Cancel as expected noise; they fade as tabs close. Installed PWAs on the beta origin need a reinstall from trenchers.ai.

## F. Not reachable from here (user / dashboards)

- Privy dashboard: app branding/logo link, allowed origins (apex added 09-10; beta can stay).
- Resend dashboard: broadcast templates/audiences with hard-coded beta links; webhook → `https://waitlist.trenchers.ai/api/webhooks/resend`.
- Helius / Jupiter API key domain restrictions (if any list beta).
- X / LinkedIn / Beehiiv bios and pinned posts linking beta.trenchers.ai.
- Google Search Console: add `trenchers.ai` property; beta 308 handles the rest.

## Commands for the SOPS trims (agent is blocked from `sops set`)

```bash
cd ~/TrenchersAI/solana-terminal   # any checkout on a fresh branch off dev
sops set k8s/frankfurt/secrets/secrets.enc.yaml '["stringData"]["ST__SERVER__CORS_ALLOWED_ORIGINS"]' \
  '"https://trenchers.ai,https://www.trenchers.ai,https://beta.trenchers.ai,https://dev.trenchers.ai,http://localhost:5173,http://localhost:5174"'
sops set k8s/staging/secrets/secrets.enc.yaml '["stringData"]["ST__SERVER__CORS_ALLOWED_ORIGINS"]' \
  '"https://dev.trenchers.ai,http://localhost:5173,http://localhost:5174,https://anand.preview.trenchers.ai,https://test.preview.trenchers.ai,https://harsh.preview.trenchers.ai,https://roni.preview.trenchers.ai,https://prakhar.preview.trenchers.ai,https://qa.preview.trenchers.ai,https://demo.preview.trenchers.ai,https://staging.preview.trenchers.ai,https://abhi.trenchers.ai"'
```
