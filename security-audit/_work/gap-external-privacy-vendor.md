# Gap audit: external attack surface, privacy/compliance, vendor and business continuity

Extension of the 2026-10-27 read-only audit. Run 2026-10-28 08:23Z onward. Existing IDs are cross-referenced, not repeated
(CF-001..013, API-001, FE-003/017, INF-004, DOS-009, K8S-001, IAM-006, DB-007, OBS-015, SCM-015, INJ-004).
Prefixes: `EXT-` external surface/brand, `PRV-` privacy/compliance, `VND-` vendor/continuity.
Format: Severity / Confidence / Class (CV, CM, PV, DD, REJ). No secrets are printed. Nothing was changed.

## 0. Totals and live-request log

| Severity | EXT | PRV | VND | Total |
|---|---|---|---|---|
| Critical | 0 | 0 | 0 | 0 |
| High | 0 | 1 | 4 | 5 |
| Medium | 2 | 3 | 4 | 9 |
| Low | 4 | 2 | 0 | 6 |
| **Total** | 6 | 6 | 8 | **20** |

Live requests (all unauthenticated, one per URL, no payloads): DNS lookups with `dig` against the system resolver for
60 zone hostnames, 5 mail-auth names, ~40 DKIM/MTA-STS/BIMI/CAA/DS/vc-domain-verify names, 30 lookalike names (DNS only).
HTTP GET, each once: `https://{abhi,docs,dev,prod,ft-1,ft-2,ft-3,gama,test1st,t-fe-ft-2nd,t-fe-ft-probe,t-fe-testing,waitlist,beta,www,main,prakhar,alpha,assets,elinkaca}.trenchers.ai/`;
`https://random-zz9.preview.trenchers.ai/` (TLS failed, no response); `https://img.trenchers.ai/`;
`/.well-known/security.txt`, `/security.txt`, `/robots.txt` on `trenchers.ai`, `docs`, `pulse-production`, `api-production`;
`https://docs.trenchers.ai/privacy`, `/terms`; `HEAD https://trenchers.ai/`; crt.sh JSON for `%.trenchers.ai` (3 attempts, 502 twice, 200 once).
Lookalike hosts were NOT fetched (DNS only).

## 1. EXT: external attack surface and brand

### EXT-001  Two dangling Vercel CNAMEs (`main`, `prakhar`) return `DEPLOYMENT_NOT_FOUND`
- Severity / Confidence / Class: Medium / Medium / PV
- Component: Cloudflare zone `trenchers.ai`; Vercel domain binding.
- Evidence: `evidence/cloudflare-dns-records.txt`: `CNAME main.trenchers.ai -> cname.vercel-dns.com (proxied)`, same for `prakhar`. Live GET `https://main.trenchers.ai/` and `https://prakhar.trenchers.ai/` -> HTTP 404, header `x-vercel-error: DEPLOYMENT_NOT_FOUND`, body "The deployment could not be found on Vercel." CT shows both hostnames had certificates earlier (they were once bound). Every other Vercel-targeted host (abhi, docs, dev, prod, ft-1..3, gama, test1st, t-fe-*, waitlist) returned 200.
- Scenario: the hostname points at Vercel but no project claims it. If Vercel lets another account attach it (it normally demands a `vc-domain-verify` TXT when the apex is owned by another team, which is the mitigation; `_vercel.trenchers.ai` TXT exists for apex/www/alpha/beta/dev only), an attacker serves content on `main.trenchers.ai`. Because the host is under the app's `*.trenchers.ai` CSP `connect-src`, the cookie scope of `trencher_verified`, and user trust, it is a phishing and wallet-drain lure ("connect wallet" pages) with a real trenchers.ai URL.
- Impact: brand-trusted phishing; possible CORS/CSP trust abuse if any allow-list is wildcard on `*.trenchers.ai`.
- Existing controls: Vercel domain-verification TXT requirement (not proven for these subdomains); apex DNS-only CNAME.
- Safely validated: DNS and one GET only. Claimability NOT tested (would require a Vercel account action).
- Remediation direction: delete both records (they serve nothing) or bind them to a project; make deletion of a Vercel domain and its DNS record one change; add a CI check that every CNAME target answers non-404.
- Verification: after removal `dig main.trenchers.ai` returns NXDOMAIN; a nightly job fetching every zone hostname flags any `x-vercel-error: DEPLOYMENT_NOT_FOUND`.

### EXT-002  Email spoofing of `support@trenchers.ai` is not blocked: DMARC `p=none`, stale GoDaddy `rua`, SPF soft-fail
- Severity / Confidence / Class: Medium / High / CM
- Component: DNS TXT for `trenchers.ai`.
- Evidence (live dig): `_dmarc.trenchers.ai TXT "v=DMARC1; p=none; adkim=r; aspf=r; rua=mailto:dmarc_rua@onsecureserver.net;"`; apex SPF `"v=spf1 include:_spf.google.com ~all"`; `send.trenchers.ai` SPF `include:amazonses.com ~all`; `em6117` (SendGrid) SPF `include:sendgrid.net ~all`. No `sp=`, no `pct`, no `ruf`. `onsecureserver.net` is GoDaddy's default report sink left from the pre-Cloudflare DNS (`_domainconnect` CNAME is the same residue), so aggregate reports go to a mailbox the team does not read.
- Scenario: attacker sends "Trenchers security: re-import your wallet / verify withdraw" from `support@trenchers.ai` or `team@trenchers.ai` to users. With `p=none` receivers may deliver it; with `~all` SPF alone does not reject. Users here hold funds and are told by the ToS "we will never ask for your seed phrase", which is exactly the phishing theme.
- Impact: brand impersonation of the support channel; credential/seed phishing; user trust. Reported as phishing by users would also hurt the domain reputation of real mail.
- Existing controls: DKIM present for every sender found: Google (`google._domainkey`), SendGrid (`78e._domainkey`, `78e2._domainkey`), Beehiiv (`bh1234._domainkey`), Resend (`resend._domainkey`; the app's SMTP default host is `smtp.resend.com`, `product_mail.rs:64`). All are `d=trenchers.ai`-aligned or relaxed-aligned, so moving to enforcement is low risk. Gmail/Yahoo bulk-sender rules provide partial filtering.
- Remediation direction: publish `rua` to a monitored mailbox or a DMARC processor, run `p=none` + reports for 2 weeks, then `p=quarantine; pct=100`, then `p=reject; sp=reject`; change apex SPF to `-all` after confirming only Google sends from the bare domain; add `_dmarc` for `send` only if a different policy is wanted.
- Verification: `dig +short TXT _dmarc.trenchers.ai` shows `p=reject`; send a spoofed test message from an external test mailbox and confirm rejection; DMARC reports show 100% pass for Google, SendGrid, Beehiiv, Resend.

### EXT-003  No CAA, no MTA-STS/TLS-RPT/BIMI, DNSSEC not active; five CAs have issued for the zone
- Severity / Confidence / Class: Low / High / CM
- Evidence: `dig CAA trenchers.ai` empty; `_mta-sts`, `_smtp._tls`, `default._bimi` TXT empty; `dig DS trenchers.ai` empty (CF-008). crt.sh issuers for the last year: Let's Encrypt (YR1/YR2/YE1/YE2/R12/E8, ~70 certs), Google Trust Services (WE1/WR1, 15), GoDaddy DV (apex and www, issued 2026-04-04, expired 2026-10-19), ZeroSSL (www, April to July), DigiCert (alpha, valid to 2026-12-08). Wildcard `*.trenchers.ai` and `*.img.trenchers.ai` exist.
- Scenario: without CAA any CA can be coerced or socially engineered into issuing for a hijacked hostname (EXT-001); without MTA-STS an on-path attacker can downgrade inbound SMTP to Google.
- Impact: defence in depth only; three CAs leftover from old tooling suggest uncontrolled certificate sources.
- Remediation direction: CAA `issue` limited to letsencrypt.org and pki.goog (plus the DigiCert/Azure path if `alpha` stays) with an `iodef`; MTA-STS in `enforce` after `testing`; activate DNSSEC (CF-008).
- Verification: `dig CAA trenchers.ai`; next CT query shows only allowed issuers.

### EXT-004  No `security.txt` or vulnerability disclosure policy; apex returns the SPA shell with HTTP 200 for it
- Severity / Confidence / Class: Low / High / CM
- Evidence: `GET https://trenchers.ai/.well-known/security.txt` -> 200 `text/html` 33,217 bytes (identical size to `/`, the SPA fallback); `/security.txt` same. `docs.trenchers.ai` 404; `pulse-production` and `api-production` 404 (0 bytes). Privacy policy and ToS contain only `support@trenchers.ai`. Scanners and researchers will read the 200 as "present but unparsable".
- Scenario: a researcher who finds EXT-001 or the open Grafana/GlitchTip hosts has no sanctioned channel and may disclose publicly or sell.
- Remediation direction: serve a real `/.well-known/security.txt` (Contact, Expires, Policy, Canonical, Preferred-Languages) with correct content type and a Vercel rewrite exclusion, add a short VDP page on docs; exclude `/.well-known/*` from the SPA fallback.
- Verification: `curl -sI https://trenchers.ai/.well-known/security.txt` returns `content-type: text/plain` and a future `Expires`.

### EXT-005  Lookalike domains: many are registered by unknown parties and resolve; no brand monitoring found
- Severity / Confidence / Class: Low / Low / PV
- Evidence (DNS only, 30 names, `NS`/`A`): registered and resolving: `trenchers.com` (rzone.de host), `trencher.ai` (parking), `trenchers.io` (Cloudflare-proxied), `trenchers.app` (Porkbun), `trenchers.xyz` (helloserver.win), `trenchers.net` (parking), `trenchers.fun` (Porkbun/Cloudflare), `trenchers.org`, `trenchers.tech`, `trencher.com`, `trenchers.pro`, `trenchers.dev` (GoDaddy parking). Registered, no A: `trenchersai.com`, `trenchers.co`, `trenchers.trade`, `tren.ch` (Namecheap; the team archives `tren.ch` per memory so it is likely theirs). No NS (appear unregistered or not delegated): `trenchrs.ai`, `trenchars.ai`, `trencherz.ai`, `trencherss.ai`, `trenchersai.ai`, `trenchers.so`, `trenchers.gg`, `trenchers.finance`, `trenchersai.io`, `trenchers-ai.com`, `trenchers-ai.io`, `trenchersai.xyz`, `trenchersai.app`, `trenchersterminal.com`. Ownership of the registered ones was not determined (no WHOIS fetched); some may be the company's.
- Scenario: crypto-trader phishing commonly uses `.io/.app/.xyz` clones of the brand and Privy-login look-alikes; none of the typos with no NS are defensively held as far as DNS can show.
- Remediation direction: decide which of these the company owns; register the high-risk unregistered typos (`trenchrs.ai`, `trenchersai.ai`, `trenchers.so`); set up a CT/typosquat watch (dnstwister/CT monitor) alerting to Slack; add the brand to Google Safe Browsing / Cloudflare brand protection.
- Verification: list of owned lookalikes reconciled against registrar; alert fires on a test new cert for `*trenchers*`.

### EXT-006  Stale, personal-name and test hostnames still resolve; full app builds are public on non-production Vercel hosts
- Severity / Confidence / Class: Low / High / CM
- Evidence: HTTP 200 serving the full SPA (`TrenchersAI - AI Native Trading Terminal`) on `abhi`, `ft-1`, `ft-2`, `ft-3`, `test1st`, `t-fe-ft-2nd`, `t-fe-ft-probe`, `t-fe-testing`, `gama`, `dev` (DNS-only, Vercel). `alpha.trenchers.ai` -> `calm-pond-0f4f1dd0f.7.azurestaticapps.net` (proxied) returns "Microsoft Azure Web App - Error 404" (custom hostname not bound; legacy host, see `architect/legacy-host-inventory.md`). `assets.trenchers.ai` -> `public.r2.dev` (not a real R2 public bucket host) returns a Cloudflare "Not Found" 27 KB page. `*.preview.trenchers.ai` wildcard -> Vercel DNS-only, but a random label fails TLS (no wildcard cert), CT lists named previews `anand`, `copy-trading`, `mcp`, `test`. Personal-name labels (`abhi`, `prakhar`, `anand.preview`) and an unreleased-feature label (`copy-trading`, `mcp`) leak team and roadmap in CT. `img.trenchers.ai` (proxied) returns an XML 404 and is absent from the evidence record dump (the dump ends mid-MX; re-export needed).
- Impact: larger attack surface to patch (older builds with older bugs), phishing-by-lookalike under the real domain, information leak.
- Existing controls: Vercel preview builds point at dev/test backends per existing notes; `vercel-preview-privy-origins` limits Privy.
- Remediation direction: remove unused records; put preview/test hosts behind Vercel Deployment Protection or Cloudflare Access; fix or delete `alpha` and `assets`; avoid personal names; re-export the full DNS zone into evidence.
- Verification: each remaining hostname maps to an owner in a hostname register; nightly probe shows no 404/unbound pages.

## 2. PRV: privacy and compliance

### PII inventory (what exists, where, retention)

| Data | Store | Source | Retention (stated or found) |
|---|---|---|---|
| Email, Google/Apple/X ids, X handle, username, avatar | Supabase Postgres `users` etc. (EU, eu-central-1); Privy (US/AWS enclave) | sign-in, onboarding | life of account; erased by `postgres_personal_data` and `privy_user` tasks |
| Wallet addresses (embedded, funding, external, bot) linked to user id | Postgres; ClickHouse `user` rows; public chain | trading | Postgres: financial-record retention; ClickHouse rows erased by `clickhouse_user_rows` |
| Email + wallet + username + live-trading flag | PostHog (US) and Mixpanel (US) via `identify` (`analytics-bridge.tsx:88-98`) | web app | "configured with analytics provider", no number published; erased by `analytics_posthog/mixpanel` (delayed) |
| Unmasked session replay incl. balances, PnL, AI chat | PostHog (US) | `analytics.ts:296-311` | provider-configured, no number published (FE-003) |
| IP addresses | Cloudflare analytics (31 d, CF-011), PostHog (geo from IP), Loki access/app logs (7 d), `client.ip` in st-api spans -> Tempo (48 h), Postgres security logs | all | "as long as needed for security" |
| AI chat, support-bot context pack (profile, wallets, deposits, positions) | Postgres/st-ai; Anthropic (primary) + OpenAI/Azure/Google/DeepSeek/Fireworks; Phoenix traces (prompts + `user.id`) | AI features | conversation "as long as needed"; provider ~30 d; Phoenix 30 d per design doc (unverified) |
| Support transcripts, contact email, Telegram/Discord ids | Chatwoot (Postgres + 30 d backups), st-support DB (profiles, memory, embeddings, verbatim turns), Linear/Slack handoffs, Google Workspace mailbox | support | "as long as needed"; manual erasure |
| Newsletter/waitlist email, referral graph, survey | waitlist-v3 Supabase (ap-southeast-1), Beehiiv | marketing | until erasure; manual |
| Errors with URL/wallet query strings | GlitchTip | FE/BE | events 30 d, issues kept forever (design F22) |
| Ops audit/desk views of user data | ops DB, audit log | staff | append-only, indefinite |

### PRV-001  Analytics and session replay start unconditionally: no consent gate, no in-app opt-out, GPC claimed but not implemented
- Severity / Confidence / Class: Medium / High / CM
- Component: `trenchers_fe` `src/main.tsx`, `src/lib/analytics.ts`, `analytics-bridge.tsx`.
- Evidence: `initAnalytics()` is called from `main.tsx` with no consent check; `git grep` on origin/main (`96fd1238a`) for `globalPrivacyControl`, `doNotTrack`, `opt_out_capturing`, `opt_out_tracking` returns no code hits; PostHog `disable_session_recording:false`, `maskAllInputs:false`; Mixpanel `persistence:"localStorage"`. The apex page at `https://trenchers.ai/` has no consent banner or script gate (fetched; no cookie/consent markup). Privacy policy §5 says opting out means "see §11 or contact us" (email only); §10.3 says "where required by law, we do honour ... GPC". The code does not.
- Scenario / impact: EU/UK/California visitors are recorded (including balances and wallet addresses) and profiled before any choice; the policy promise about GPC is inaccurate, which is itself a deceptive-practice exposure (FTC/CPRA) and an ePrivacy Art. 5(3) issue for non-essential device storage and replay. Cross-border (US processor). Not a technical compromise; a regulatory and trust risk.
- Existing controls: policy discloses replay candidly; query strings stripped; autocapture off; view-as tabs do not init analytics; anonymous visitors not profiled (`person_profiles:"identified_only"`).
- Remediation direction: consent state (or region-based default off) before `posthog.init`/`mixpanel.init`; honour `navigator.globalPrivacyControl`; in-app "Analytics and session recording" toggle in Settings -> Privacy calling `opt_out_capturing()`; set `maskAllInputs:true` (FE-003).
- Verification: Playwright test with GPC header and with consent declined asserts zero requests to `*.posthog.com`/`api-js.mixpanel.com`; toggle persistence test.

### PRV-002  Account erasure has gaps and 5 of 12 erasure targets are manual with no SLA alarm found
- Severity / Confidence / Class: Medium / High / CM (design) , live verification not performed
- Component: `solana-terminal` `crates/st-api/src/account_deletion/commit.rs`; `architect/account-deletion-architecture.md`.
- Evidence: `ERASURE_TASKS` (commit.rs:~45-58) seeds: auto `postgres_personal_data, privy_user, analytics_posthog, analytics_mixpanel, leaderboards, share_posters, clickhouse_user_rows`; manual `chatwoot, st_support, ops_desk, waitlist, mailboxes`. Not seeded, although the design (F22, lines 769-782) names them: Phoenix AI traces (prompts + `user.id`), Linear/Slack handoff redaction, Beehiiv newsletter, Resend/SendGrid logs, Azure share blobs as a distinct task, GlitchTip issues ("kept forever ... scrub `?wallet=`" listed under "Fix before launch"), st-support backups ("fix the CronJob and add 30 d lifecycle"). The commit verifies the 30-day legal ceiling (`SLA_DAYS=30`), but a repo search found no alert for overdue `manual_pending` tasks. Live task rows were not read (no DB writes/reads of user data).
- Scenario: a user (or regulator) requests deletion; the Postgres tombstone is instant, yet chat transcripts, support memory/embeddings, email and Phoenix traces stay past 30 days because nobody is paged.
- Impact: GDPR Art. 17 / CCPA deletion non-compliance; privacy-policy §12 states these as deleted or disclosed age-out.
- Existing controls: tombstone + session revocation + Privy key destruction are strong and transactional; policy discloses age-outs for Loki 7 d, Tempo 48 h, GlitchTip 30 d, Resend 30 d, LLM providers ~30 d.
- Remediation direction: add targets `phoenix`, `slack_linear`, `newsletter`, `glitchtip`; Prometheus alert + Linear issue on `manual_pending` older than 20 days; verify Phoenix retention setting; scrub GlitchTip PII query strings; automate Chatwoot/st-support deletes.
- Verification: staging deletion test where each target reaches `done`/`not_applicable`; alert test by backdating `due_at`.

### PRV-003  Retention schedule has no concrete periods for the main PII stores
- Severity / Confidence / Class: Low / High / CM
- Evidence: policy §13 (fetched, "Last updated September 16, 2026"): analytics, session recordings, IP/security logs, AI conversations, support conversations, errors all "as long as needed" or "the period configured with our provider". PostHog/Mixpanel project retention values were not accessible. Cloudflare keeps 31 d; Loki 168 h; Tempo 48 h (OBS-*).
- Impact: cannot demonstrate storage limitation; DSAR answers cannot state periods.
- Remediation direction: set and publish numeric retention (e.g. replays 30 d, events 13 months, support 12 months, AI chat 12 months), configure it in PostHog/Mixpanel/Chatwoot/Postgres jobs.
- Verification: provider settings screenshots in the compliance folder; scheduled purge jobs with metrics.

### PRV-004  No technical sanctions screening or jurisdiction blocking despite ToS promises
- Severity / Confidence / Class: High / Medium / PV
- Component: edge, st-api, FE.
- Evidence: ToS (fetched): "not available to people in sanctioned or restricted jurisdictions, and using a VPN to get around that is a material breach" and §6 "we may perform KYC, sanctions and AML checks on users, wallet addresses and transactions". Code search on `solana-terminal` origin/main (`crates`, `apps`, `docs`) for `ofac|sanction|chainalysis|trm|elliptic|geoblock|cf-ipcountry|country|jurisdiction`: only unrelated "sanctioned exception" prose; no screening call, no country header read. Cloudflare rulesets in `evidence/cf-ruleset-*.json` contain no `ip.geoip.country` expression; FE `vercel.json`/code has no geo gate. Mitigating but unverified: Privy login, Onramper (fiat on-ramp) KYC, and Vercel/Cloudflare dashboard settings not readable by the audit.
- Scenario: an OFAC-designated wallet or user in a sanctioned jurisdiction opens an account, trades via bots, and the platform earns fees and relays funds; the terms say the company may screen, but nothing does.
- Impact: sanctions exposure is strict-liability in the US; payment/banking partners (Onramper, Azure, Cloudflare) can terminate accounts; legal and reputational. Affects the "holds user funds via delegated signing" risk profile.
- Existing controls: ToS clauses; login allow-list in beta (`login_whitelist`), which limits exposure only while enforced.
- Remediation direction: edge geo rule (Cloudflare custom rule on `ip.geoip.country` for embargoed regions: block on web, API hosts and WS) for the app host or Vercel Edge Middleware for the SPA; wallet screening at signup, deposit and withdrawal (sanctions-list API) with a block + review queue; log decisions; legal sign-off on country list.
- Verification: staging test with a known sanctioned-list test address returns a blocked response; Cloudflare event shows geo rule hits from a VPN exit in a blocked country (done by the owner).

### PRV-005  AI chat and support-context data leave the platform with no consent on web; additional providers include DeepSeek; Phoenix stores prompts with user id
- Severity / Confidence / Class: Medium / Medium / PV
- Evidence: policy §6: content "is sent to a third-party AI model provider"; "Our infrastructure supports additional providers (for example OpenAI, Google and DeepSeek)". Explicit consent is required only on mobile; web has none. Support brain sends a "read-only context pack about your account (profile, wallets, deposits, positions, bots and points)". Design doc F22 / `phoenix` row: traces hold "prompts and user.id", retention "30d to confirm". Inventory: Anthropic, Azure OpenAI, Fireworks, Firecrawl in secrets (03-ATTACK-SURFACE-INVENTORY.md:165).
- Impact: transfers to US/other processors of financial and behavioural data; DeepSeek routing would involve a China-based provider if enabled; chat content can carry pasted secrets (policy warns users not to).
- Remediation direction: pin providers to an allow-list (disable DeepSeek unless a DPA and legal basis exist); web consent notice on first AI use; PII minimisation (hash user id in Phoenix, scrub wallet/email before tracing); confirm Phoenix 30-day retention.
- Verification: provider allow-list in config + test; Phoenix project retention value recorded; first-use consent event captured.

### PRV-006  Data-access (DSAR) coverage: in-app export covers profile and trades only; other stores are email-only
- Severity / Confidence / Class: Low / Medium / PV
- Evidence: policy §12: "Download my data" produces "your profile and your trade history". Access under GDPR Art. 15 also reaches analytics, session replay, support, AI chats and logs; policy §11 routes these to `support@trenchers.ai` with identity checking "by confirming control of the email address or wallet". No DSAR tracker or SLA metric found; wallet-only users have no email to verify.
- Impact: late or incomplete access responses; weak verification (a wallet claimant) risks disclosing data to the wrong person.
- Remediation direction: DSAR runbook with per-store queries, 30-day clock in Linear, verification via signed message or logged-in session only.
- Verification: dry-run DSAR on a staging user covering all stores in the inventory.

## 3. VND: vendors and business continuity

### Vendor matrix

| Vendor | Role | If down | If credentials compromised | Fallback | Watch |
|---|---|---|---|---|---|
| Cloudflare | DNS, CDN/WAF for API/WS/ops | all APIs, WS, DNS-hosted records down; origin IPs public so direct access is possible only for 4 unrestricted LBs | token (CF-012) edits DNS/WAF; DNS hijack of every host | none (single DNS provider, DNSSEC off) | `evidence` shows no CF status subscription |
| Azure (AKS germanywestcentral, Blob, LBs) | all backend, observability, CH | full outage; single region/cluster | `trenchers-cli` SP (IAM-006) | none | Azure alerting doc; credits exhaust ~Dec (VND-001) |
| Supabase | Postgres (users, bots, keystore ciphertext), waitlist | login/trading/state down | `postgres` role from every service (DB-003) | none documented; PITR unverified (INF-004) | none found |
| Vercel | SPA, docs, waitlist | web app and marketing down; API alive | deploy env vars | none (DNS-only CNAME) | none found |
| Privy | login, embedded-wallet signing | no new logins; existing 24 h JWTs and refresh still work; user-wallet delegated signing and withdrawals stop; bot wallets (our keystore) keep running | app secret + authorization key signs for every delegated wallet (K8S-001, FE-006) | none | none found |
| Helius | LaserStream ingest, RPC, sender, DAS | indexer stops, data stale, pulses empty; trade submit degraded | shared key, key in FE bundle (FE-001) | static single region env, no second provider for gRPC (VND-003) | helius usage tool only |
| Jito / Jupiter / DFlow / Astralane | trade routing | trades fail or fall to other venue | shared secret | partial (multi-venue) | metrics only |
| Coinbase | SOL/USD historical backfill only (`sol_usd_backfill.rs`, public keyless) | backfill stalls; no live-trade impact | no key | other sources in the module | n/a |
| GitHub / GHCR | code, CI, images | no deploys, image pull failures on reschedule | PATs/SP (SCM-*) | none; images only in GHCR (SCM-015) | none found |
| PostHog / Mixpanel | analytics | no analytics | public tokens | none needed | n/a |
| Anthropic / OpenAI / others | AI agent, support bot | AI features down | spend and data | multi-provider routing | cost dashboards |
| SendGrid / Resend / Beehiiv / Google Workspace | mail | deletion codes, sign-in notices, support mail fail | API keys | two senders (Resend, SendGrid) | none found |
| Chatwoot (self-hosted) / Linear / Slack | support, ticketing, paging | support and alert bridge down | tokens in chatwoot ns | none | internal |

### VND-001  Azure startup credit runs out in about 40 days; no confirmed paid fallback for the single hosting provider
- Severity / Confidence / Class: High / Medium / PV
- Evidence: memory `azure-startup-credits-balance` (2026-10-01): $25k lot, estimated balance about $12,505 on 10-01, burn $168-187/day, "runs out ~early/mid Dec 2026"; credit capped at $25k (partner offer, no automatic upgrade); reservation plan blocked (`azure-reservation-plan-2026-09`). 27 days of burn since then leaves roughly $7.6k, i.e. about 40 days. A valid payment instrument on the subscription was not verified (Azure billing not read).
- Scenario: credits reach zero, the invoice fails, Azure suspends the subscription: AKS, Blob, LBs and disks (including ClickHouse with no backup, INF-004) stop with a short grace period.
- Impact: full-platform outage and potential data loss; also vendor concentration (VND-008).
- Existing controls: cost optimisation work; billing visibility via `azure_cost`.
- Remediation direction: confirm a funded payment method and a budget alert at 30/15/7 days of runway; spend-cap exit plan; export backups to a second provider before the date.
- Verification: billing page shows an active payment method; alert fires on forecast < 30 days; runbook includes "subscription disabled" recovery.

### VND-002  Privy is a hard dependency for login and user-wallet signing with no fallback or outage plan
- Severity / Confidence / Class: High / Medium / DD
- Evidence: only login route is `POST /auth/privy` (verified secure, register §12); withdrawals and delegated trades use `PRIVY_APP_SECRET` + `PRIVY_AUTHORIZATION_KEY` (K8S-001); policy §14 says personal wallet keys are held by Privy's enclave, "not by us"; account erasure destroys keys via Privy (`privy_user`). No second identity provider or key-export-to-user outage path found in docs.
- Impact: a Privy outage, an account suspension (policy/billing/abuse) or a Privy key compromise blocks all new sessions and all personal-wallet movement while funds stay inaccessible to users; compromise is covered by K8S-001, availability is not.
- Remediation direction: documented Privy-down runbook (communications, read-only mode, bot-wallet behaviour), user-side key-export instructions, vendor contract SLA and status subscription, test that existing JWT sessions survive an outage.
- Verification: staging game day with Privy endpoints blocked; checks which paths still work.

### VND-003  Helius is the only market-data/ingest provider and the LaserStream region is static
- Severity / Confidence / Class: High / Medium / CM
- Evidence: `architect/laserstream-region-failover.md`: region is a static env var (`HELIUS_LASERSTREAM_REGION`) resolved once at boot and "recovery requires a human"; memory `helius-laserstream-default`: the alternate gRPC provider (rpcfast) "delivers ~nothing for lower-tier programs" so it is not a real fallback; the design is a proposal, not implemented. Indexer is single replica (DOS-009).
- Impact: a Helius incident or key suspension (also credit exhaustion, helius-credit notes) stops the firehose; Pulse, charts, bots depending on fresh data stall. Not a security compromise, a continuity gap.
- Remediation direction: implement the failover proposal, hold a second provider key for RPC and a tested alternate gRPC source, budget and rate alerts on Helius credits.
- Verification: game day: break the primary region in staging, measure time to recovery.

### VND-004  No RTO/RPO, no DR runbook, and no restore test exist for the platform
- Severity / Confidence / Class: High / High / CM
- Evidence: repo-wide search of `architect/`, `solana-terminal/docs`, `trenchers-ops/docs` for RTO/RPO/DR/restore drill: the only hits are the ClickHouse plan (`clickhouse-optimization/00-plan.md:211`, `ops/P1-backups.md:73-77`: "restore drill: never", "RPO 65 d", target RPO 1 h) and `database-architecture-audit-review.md:307` "Postgres RTO/RPO + a rehearsed restore: NEW, absent from both revisions". `final-production-clickhouse.md:658` quotes RTO "PVC re-attach (~5-10 min) or restore (hours)" for a design not live. INF-004 states backups are not running. No document covers Redis state, AKS cluster rebuild, DNS/CF zone export, secrets (SOPS key custody), Supabase PITR verification or communication. Cloudflare config exists only in the dashboard (no IaC evidence found).
- Impact: any loss event (Supabase project suspension, AKS cluster loss, ransomware via leaked SP, region outage) has an unknown recovery time and point; the keystore ciphertext lives in a single Postgres.
- Existing controls: Postgres hardening plan (not executed); CH backup program P1 "in progress".
- Remediation direction: set RTO/RPO per system class (Postgres, ClickHouse, Redis, Git, DNS, secrets); write one DR runbook; schedule quarterly restore drills with logged results; keep an off-Azure, immutable copy of Postgres dumps and the SOPS recovery material; export Cloudflare zone/rulesets to git.
- Verification: a dated restore-drill record per store; a tabletop exercise yields a measured RTO.

### VND-005  The previous production Supabase project still holds a full copy of user PII in an org with overdue invoices
- Severity / Confidence / Class: Medium / Medium / PV
- Evidence: memory `supabase-org-migration-2026-10` (10-22/10-23): prod moved from `bynujapzlohulagszxoe` (org "TrenchesAI", overdue invoices) to `izmdbcomwvzkbkydiyxi`; old DBs are read-only and cleanup is "pending"; a Harsh-held token for old projects is stored locally. The audit README and CF doc still cite the old project id, so the audit's DB inventory should be re-checked. Privacy erasure (PRV-002) does not mention the old project; a deleted user remains there.
- Impact: unmanaged PII copy under a billing-delinquent org (suspension, forgotten credentials, or sale of the org); contradicts the erasure promise.
- Remediation direction: export final archive if needed, then delete the old project; revoke the old-org token; record completion.
- Verification: old project absent in Supabase listing; token returns 401.

### VND-006  No vendor-status monitoring or vendor-incident runbook found
- Severity / Confidence / Class: Medium / Medium / PV
- Evidence: no status-page subscription, synthetic vendor probe or RSS/webhook for Cloudflare, Azure, Supabase, Vercel, Privy, Helius, GitHub, Anthropic was found in `architect/`, ops docs, or the alert catalogue reviewed by the audit (11-SECURITY-OBSERVABILITY). Existing watches are internal: Helius usage tool, Azure alerting, `pump-idl-rss-feed`. Subscriptions inside vendor dashboards are not visible to the audit.
- Impact: slow attribution of outages (as in the Helius region case and the Supabase pooler incident) and delayed customer communication.
- Remediation direction: subscribe a Slack channel to each status feed, add blackbox probes per vendor dependency, and map each alert to a runbook line.
- Verification: simulated vendor incident posts to the infra Slack channel.

### VND-007  Account ownership and billing sit with individuals, not the company
- Severity / Confidence / Class: Medium / Medium / PV
- Evidence: memory notes: Supabase org transfer blocked by another org's unpaid invoices and old tokens tied to `harsh_`; Azure credits visible in "Harsh's portal"; multiple older Cloudflare tokens on a workstation (CF-012); GoDaddy registrar still holds `domainconnect`/rua residue and a domain API token; Azure subscription owner is one login (IAM-006); GitHub Enterprise and LinkedIn coupons personal. Registrar for `trenchers.ai` was not queried (no WHOIS).
- Impact: key-person loss or a dispute can lock the company out of DNS, billing, or data; recovery needs a third party.
- Remediation direction: company-owned break-glass owner (hardware key) on registrar, Cloudflare, Azure, Supabase, Vercel, Privy, GitHub; recovery contacts documented; registry lock on the domain.
- Verification: access review sheet shows 2 admins per vendor with MFA; registrar lock status "locked".

### VND-008  Single region, single cluster, single DNS/CDN and single hosting vendor for everything
- Severity / Confidence / Class: Medium / Medium / DD
- Evidence: AKS `franktrench-production` in germanywestcentral hosts API, WS, indexer, Redis, ClickHouse, Grafana, GlitchTip, Chatwoot (inventory); one single-replica ClickHouse/Redis/indexer (DOS-009); Cloudflare is the sole DNS authority; Vercel hosts the apex; backups are not off-site (INF-004); the testing cluster is VNet-peered with prod (INF-002).
- Impact: a regional or provider event is a total outage; the observability stack lives in the same cluster, so alerts may die with the platform (the dead-man switch is external, which is good).
- Remediation direction: after VND-004 backups exist, define a cold-standby plan (IaC for cluster, Terraform/Helm in git, restore into a second region), secondary DNS provider, observability heartbeat outside Azure.
- Verification: tabletop; time to stand up a minimal read-only stack in another region.

## 4. Rejected hypotheses (verified OK or not applicable)

| Hypothesis | Result |
|---|---|
| A CNAME to a Vercel project that does not exist (apex family) | Rejected for `beta`, `www`, `dev`, `prod`, `docs`, `waitlist`, `abhi`, `ft-1..3`, `gama`, `test1st`, `t-fe-*`: all return 200 from a live deployment. Only `main`, `prakhar` dangle (EXT-001). |
| SendGrid/Beehiiv/Resend CNAME targets dangling | Rejected: `sendgrid.net`, `u114424464.wl215.sendgrid.net`, `branded-link.beehiiv.com`, `beehiivmail.net`, `feedback-smtp.us-east-1.amazonses.com` all resolve; `elinkaca.trenchers.ai` answers 403 from Beehiiv's own edge. |
| Azure Static Web App hostname takeover for `alpha` | Rejected as takeover: `calm-pond-0f4f1dd0f.7.azurestaticapps.net` resolves (resource exists); residual stale-record issue is in EXT-006. |
| `assets.trenchers.ai` R2 bucket takeover | Rejected: target `public.r2.dev` is not a user bucket namespace; Cloudflare answers directly (404). Stale-record only (EXT-006). |
| Subdomain wildcard `*.preview` allows arbitrary content now | Rejected: random label fails TLS handshake (no wildcard cert); remaining risk is named previews in CT (EXT-006). |
| Forgotten hostnames in CT with certificates for hosts that no longer exist | Rejected for most: CT names (alpha, assets, beta, dev, docs, elinkaca, ft-*, gama, main, prakhar, prod, test1st, t-fe-*, waitlist, www, img, previews) are all in DNS. New items only `img`/`*.img` (resolves, proxied), `anand/copy-trading/mcp/test.preview`. No unknown API/ops host appears in CT because CF-proxied hosts use CF's wildcard/universal certs. |
| Unexpected CA issued for the zone | Partly rejected: only recognised CAs appear (LE, GTS, GoDaddy, ZeroSSL, DigiCert); the multi-CA sprawl is EXT-003. |
| Mail domain has no SPF/DKIM/DMARC | Rejected: all three exist; the weakness is enforcement (EXT-002). |
| Missing privacy policy / ToS | Rejected: public at `https://docs.trenchers.ai/privacy` (updated 2026-09-16) and `/terms`, linked from the app footer and account menu (`legal-links.ts`, `site-footer.tsx`). |
| Account deletion is only a soft flag | Rejected: single transaction tombstones and scrubs the identity, revokes sessions, destroys Privy keys via task, prunes the allow-list, queues erasure at PostHog/Mixpanel/CH (`commit.rs`). Gaps are in PRV-002. |
| Hosting claims EU only | Rejected as misleading: policy §15 itself discloses US processors for analytics and AI. |
| Public OpenAPI/docs/robots/source maps newly exposed | Not new: OpenAPI is API-001; source maps 403 per register §12; `robots.txt` on `api-production`/`pulse-production` is Cloudflare's content-signal template (2,676 bytes), harmless; trenchers.ai robots is a deliberate SEO file. |
| Coinbase outage affects trading | Rejected: Coinbase is used only by the historical SOL/USD backfill (`sol_usd_backfill.rs:27-108`). |
| Session replay records private keys | Rejected by policy and FE-003 notes: import inputs excluded, export in cross-origin frame. Replay of balances and chat remains FE-003. |

## 5. Limits and follow-ups

- crt.sh returned 502 twice; the third attempt (HTTP 200) produced 26 unique names and the issuer counts above.
- Registrar, Vercel project domain bindings, Cloudflare dashboard (geo, bot, Logpush), PostHog/Mixpanel/Phoenix/Chatwoot settings, Azure billing and DSAR task rows were not accessible, so PV items stay open until an owner confirms.
- The evidence file `cloudflare-dns-records.txt` is truncated in the MX list and omits TXT, `img`, so re-export the zone.
