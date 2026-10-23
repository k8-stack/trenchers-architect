# trenchers.ai apex launch — migration plan of record

Status: **CUTOVER EXECUTED 2026-09-10 (see Linear TRE-2970 cutover log); beta→apex redirect armed on Privy origins** (decided: promote code first, then flip; Anand runs the CORS sops edit). Runbook: Linear TRE-2970. Owner: Anand.
Linear project: https://linear.app/trenchersai/project/trenchersai-apex-launch-90c24becfd2e
Written 2026-09-09.

## 0. What changes, in one paragraph

`trenchers.ai` today is the waitlist site (repo `waitlist-v3`, Vercel project
`final_waitlist`, apex 308s to `www.trenchers.ai`). `beta.trenchers.ai` is the
product (repo `trenchers_fe`, Vercel project `trenchers-fe`, production branch
`main`). After the launch the product answers on `trenchers.ai`, the waitlist
answers on `waitlist.trenchers.ai`, `beta.trenchers.ai` redirects to the apex,
and a signed-out visitor sees Discover with **Sign Up / Log In** instead of a
login wall.

## 1. Facts gathered (verified 2026-09-09)

### Vercel (team `trenchers`, id `team_1XxB0Qb6UKKCGvM7OBqyq668`)

| Project | Git | Prod branch | Domains today |
|---|---|---|---|
| `trenchers-fe` (`prj_OK93hWL2xem9MxT913jmN8LLSgQx`) | `TrenchersAI/trenchers_fe` | `main` | `beta.trenchers.ai` (production), `dev.trenchers.ai` (custom env `dev`), `prod.trenchers.ai` (branch `prod`), `gama.trenchers.ai` (branch `anand/new-main`), `*.preview.trenchers.ai` + ~12 branch previews |
| `final_waitlist` (`prj_4kRXvNZvELVwiqlS1GnEIUwR6Ou5`) | `TrenchersAI/waitlist-v3` | `main` | `trenchers.ai` (308 → www), `www.trenchers.ai`, `waitlist-v3.vercel.app` |

The FE Ignored-Build-Step allowlist is at Vercel's 256-char cap; a new branch
cannot be appended without dropping one. Previews build only with `[preview]`
in the HEAD commit message.

### Cloudflare (zone `9a9ae49d2a6507c93cfba49096cd35a4`, **Pro** plan)

- `trenchers.ai` and `www.trenchers.ai` are DNS-only CNAMEs to
  `9ac7d1165cb90d05.vercel-dns-016.com` (the waitlist project's record).
- `beta.trenchers.ai` is a DNS-only CNAME to `7b0a585c29c9d897.vercel-dns-017.com`.
- No page rules, no redirect rulesets exist. The only host-keyed rule is the
  SSL "flexible" configuration rule for the **backend** hosts; FE hosts are
  Vercel and do not need it.
- `_vercel` TXT verification records already exist for `trenchers.ai`, `www`,
  `beta`, `dev`, `alpha`.
- Apex also carries Google Workspace MX/SPF/DKIM, SendGrid, Beehiiv, Resend
  DKIM: **do not touch the apex record set beyond the CNAME**.

### Waitlist site (what breaks if the apex just flips)

- Referral links: `trenchers.ai/<6-12 alnum code>` rewrites to `/?ref=<code>`
  (`src/proxy.ts`). These are in emails and in the wild. The FE's own routes
  `/discover`, `/trenches`, `/settings`, `/rewards`, `/portfolio`, `/trackers`
  **all match that pattern**, so a naive regex redirect would hijack the app.
- Marketing pages: `/about-us`, `/blog/tradingview`, `/privacy`, `/terms`,
  `/survey`, `/analytics` (admin, OTP-gated).
- Resend webhook is registered at `https://trenchers.ai/api/webhooks/resend`.
- Email scripts and `site-metadata.ts` hard-code `SITE_ORIGIN = https://trenchers.ai`
  and `BETA_ACCESS_URL = https://beta.trenchers.ai`; hero/nav/CTA link to beta.
- Canonical/OG say `https://trenchers.ai`, but the apex 308s to www today.
- No `robots.txt`, no `sitemap.xml`. Google site-verification TXTs are on the apex.

### Frontend (`trenchers_fe`)

- `AuthGuard` wrapped the whole app: signed-out → `/login`. **Changed in V0** (PR #4073).
- OG origin fallback `https://beta.trenchers.ai` in `vite.config.ts:79`;
  `.env` has `VITE_PUBLIC_SITE_URL=https://beta.trenchers.ai`. Production env var
  on Vercel must become `https://trenchers.ai`.
- `api/s.ts` share redirect defaults to `https://trenchers.ai` already;
  `api/share/pnl.ts` uses the request host. Both fine after the move.
- `pulse-diag.ts:684` treats `trenchers.ai | www | beta | app` as production
  telemetry env already.
- No `robots.txt` / `sitemap.xml` in `public/`. `manifest.webmanifest` is
  host-agnostic. CSP allows `https://*.trenchers.ai` (`vercel.json`).
- Signup page footer links to `/terms`, which has no route in the app.

### Backend (`solana-terminal`)

- st-api CORS allow-list is the SOPS prod secret
  `ST__SERVER__CORS_ALLOWED_ORIGINS` = beta, alpha, app, dev, one stale
  `*.vercel.app` URL, localhost. Apex + www must be added (TRE-2914). Reaches
  pods only on the next `Deploy to AKS Frankfurt`.
- st-ws-server: no origin check. st-indexerd (Discover feed): permissive CORS,
  no auth. st-ai: not called from the browser.
- No cookies anywhere (Bearer JWT + `?token=` on WS): nothing domain-bound.
- WS guests are admitted server-side (`WS_DENY_GUESTS` default off); the FE
  client refuses to open without a token. A branch
  `fix/ws-anonymous-firehose-hardening` is in flight on the main checkout.
- `chatwoot-bot` `APP_URL` = `https://beta.trenchers.ai`; support KB copy says
  "beta.trenchers.ai"; st-support notifier CTA pointed at dead `app.` host
  (fixed on `feat/apex-domain-launch`).

### Privy (app `cmpvgw1mq005q0claqybiz3gs`)

Origin probe (`POST auth.privy.io/api/v1/oauth/init`, 400 = accepted, 403 = rejected):
`beta` 400, `dev` 400, **`trenchers.ai` 403, `www.trenchers.ai` 403**. Must be
added in the Privy dashboard before cutover. Dashboard-only, no API in repo.

## 2. Phases

### Phase A — public app (V0 + V1, one PR)

`feat/anon-discover-launch` → trenchers_fe PR #4073 → `dev` (TRE-2909). Preview
`anand.preview.trenchers.ai` is bound to the branch. Decisions (all nine
recommendations accepted 2026-09-09, GMGN model):

| # | Decision |
|---|---|
| Q1 | Public route set = everything market-data; user-scoped = portfolio, ai-agent, settings (`isUserScopedAppPath`). |
| Q2 | User-scoped pages keep their URL and show an inline sign-in card (`SignInRequiredCard`), no redirect. |
| Q3 | Sign Up / Log In open Privy's hosted modal in place; `/login` `/signup` are deep-link routes only. |
| Q4 | Guest WebSocket only while `/terminal/:mint` is mounted (`useGuestTerminalSocket`, `VITE_WS_GUEST_TERMINAL`); guest open replays only the room and declares empty scopes. |
| Q5 | Token meta signed out via `POST /public/tokens-meta` + pulse per-mint fallback (backend twin in st#2060). |
| Q6 | KOL registry + leaderboard public via `/public/kols*`; Monitor stays gated (user-scoped fold). |
| Q7 | Privy island deferred to idle for signed-out visitors. |
| Q8 | Guest support overlay on every public page. |
| Q9 | FE ships with fallbacks; backend twins in parallel (st#2060). |

Backend finding worth an ops action: a guest socket that never declares a
viewport gets the full pulse firehose in prod because
`WS_ENFORCE_VIEWPORT_DEFAULT` is set on staging only. Our client declares
empty scopes on every open, so its sockets are filtered; set the flag on prod
anyway (defence against any other client). There are no per-IP connection
caps on st-ws-server today.

### Phase B — pre-cutover prep (all additive, zero user impact) — DONE 2026-09-09

Done: `waitlist.trenchers.ai` on `final_waitlist` + CF CNAME (serving); waitlist-v3
PR #43 (origin/CTAs); trenchers_fe PR #4142 (redirects, referral catch-all, robots,
sitemap, OG fallback); solana-terminal branch `feat/apex-cutover-app-url` (chatwoot
APP_URL + KB copy, merge AT cutover). Still on Anand: Privy origins, CORS sops edit,
Resend webhook (Vercel hides the API key). Original checklist kept below for reference.


1. TRE-2914: CORS apex+www (SOPS), Privy origins, st-support CTA.
2. Vercel `trenchers-fe`: add `VITE_PUBLIC_SITE_URL=https://trenchers.ai` to the
   Production env **only after** the domain moves (the OG image URL is baked at
   build time; a rebuild is needed either way).
3. `waitlist-v3`: make `SITE_ORIGIN` / `NEXT_PUBLIC_SITE_URL` read
   `https://waitlist.trenchers.ai`; hero/nav/CTA → `https://trenchers.ai`;
   `BETA_ACCESS_URL` → `https://trenchers.ai`. Deploy to `final_waitlist` while
   still on www (links start pointing at the future apex, which today still
   resolves to the waitlist, so nothing breaks).
4. Add `waitlist.trenchers.ai` to `final_waitlist` (Vercel) + Cloudflare CNAME
   (DNS-only → `cname.vercel-dns.com`) and verify it serves. Waitlist is now
   reachable on both hosts.
5. Resend: register a second webhook at `https://waitlist.trenchers.ai/api/webhooks/resend`
   (keep the old one until cutover).
6. Redirect map for legacy waitlist URLs, implemented in the **FE** project
   (`vercel.json` `redirects`, 308), because after cutover the apex is the FE:
   - `/about-us`, `/blog/:path*`, `/privacy`, `/terms`, `/survey`, `/analytics`
     → `https://waitlist.trenchers.ai/<same>`
   - `/api/webhooks/resend` → Resend needs the **new** webhook; a redirect will
     not carry a POST body reliably. Cut over the Resend webhook explicitly.
   - Referral `/<code>`: **decision Q4 below**.
7. FE `public/robots.txt` + minimal `sitemap.xml` (decision Q7).

### Phase C — cutover (one sitting, ~30 min, reversible)

Order matters: Vercel refuses to attach a domain that another project holds.

1. `final_waitlist`: remove `trenchers.ai` and `www.trenchers.ai`.
2. `trenchers-fe`: add `trenchers.ai` (production). Add `www.trenchers.ai` as a
   **308 redirect to `trenchers.ai`** (decision Q1: apex canonical).
3. Cloudflare: repoint the `trenchers.ai` and `www` CNAMEs to the
   `trenchers-fe` target Vercel shows (today's beta record points at
   `7b0a585c29c9d897.vercel-dns-017.com`; use whatever the dashboard prints).
   Keep DNS-only (grey cloud): Vercel terminates TLS and the FE previews rely on
   Privy origin checks by host, not IP. (Decision Q9 revisits orange-cloud.)
4. Redeploy `trenchers-fe` production so `VITE_PUBLIC_SITE_URL` bakes in.
5. `beta.trenchers.ai`: convert to a **308 redirect to `trenchers.ai`** (Vercel
   domain redirect on the same project, path-preserving). Keep it for months:
   share cards, emails, Chatwoot footer, Linear/Slack links all point there.
6. Resend: switch the webhook to `waitlist.trenchers.ai`; delete the apex one.
7. chatwoot-bot `APP_URL` → `https://trenchers.ai`; support KB text; deploy.
8. Smoke: signed-out `/`, login (Privy 400 probe + real login), trade on paper,
   WS connect, share card `/s/:id`, `beta.trenchers.ai/portfolio` → apex.

Rollback: reverse steps 1–3 (domains back to `final_waitlist`, CNAME back).
DNS-only records with 300s TTL make this a few minutes.

### Phase D — after

- Search Console: add `waitlist.trenchers.ai` property; the apex property stays.
- Waitlist email scripts `BETA_ACCESS_URL` defaults; SUPPORT-KNOWLEDGE.md;
  `.claude/settings.local.json` curl allow-rules; `docs/cloudflare-dns.md`.
- Decide the fate of `prod.trenchers.ai`, `gama.trenchers.ai`, `alpha`
  (Azure static app) and the stale `*.vercel.app` CORS entry.
- Signed-out WS (live rows without login) as its own decision (Q6).

## 3. Open decisions (grill round 1)

Q1 canonical host (apex vs www) · Q2 what beta.trenchers.ai does after ·
Q3 waitlist marketing pages (redirect vs port into app) · Q4 referral `/<code>`
links · Q5 signed-out scope beyond Discover (token/terminal pages) · Q6
signed-out WebSocket · Q7 SEO/indexing of the app origin · Q8 cutover timing
and the `dev → main` promotion path · Q9 Cloudflare proxy (orange cloud) for
the FE hosts.
