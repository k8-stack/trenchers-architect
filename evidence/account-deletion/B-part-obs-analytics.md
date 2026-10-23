# B (part) — Observability + Product analytics: user data outside Postgres

Scope: sections 5 (Loki, Tempo, Prometheus, GlitchTip, App Insights) and 6 (PostHog, Mixpanel).
Code refs: backend `st-wt-deldesign` @ 49d07600f, FE `fe-wt-deldesign` @ ca4cb0ce, ops `trenchers-ops` @ ca56fc5.
VERIFIED = read in code/config or confirmed live via read-only ops MCP. INFERRED = reasoning or vendor behaviour not directly confirmed.

---

## 5. Observability

### 5.1 Loki (logs)

**Retention — VERIFIED.** 7 days, compactor-enforced.
- `k8s/frankfurt/monitoring/loki-values.yaml:19` `retention_period: 168h`
- `:29-31` `compactor.retention_enabled: true`, `delete_request_store: filesystem` (comment at `:20-28`: before 2026-07-30 retention was silently not enforced and 45-day-old lines were still present).
- Single-binary, filesystem storage on a 16Gi PVC (`:44-49`), one tenant (`auth_enabled: false`, tenant id `fake`).
- Scraped namespaces (live `logs_labels`): `trenchers` (prod apps), `staging`, `chatwoot`, `holmes`, `monitoring`, `kube-system`. Apps include st-api, st-botd, st-ws-server, st-indexerd, st-ai, st-support, chatwoot-web/worker, chatwoot-discord-bridge, phoenix, glitchtip, alert-linear-bridge (VERIFIED). Stream labels are infra-only (app, component, container, filename, instance, job, namespace, node_name, pod, service_name, stream) — no user-keyed labels (VERIFIED).

**What PII lands in log lines — VERIFIED (code), volume INFERRED.**
- No redaction/scrubbing layer anywhere: `crates/st-obs/src/lib.rs` has none, and no `redact|scrub|pii` in st-obs/st-common.
- All long-running binaries log JSON via `tracing_subscriber::fmt::layer().json()` (`crates/st-api/src/main.rs:267`, `crates/st-botd/src/main.rs:72`, `crates/st-ws-server/src/main.rs:175`). The JSON formatter's defaults log the current span AND the full span list on every event ([docs.rs Json](https://docs.rs/tracing-subscriber/latest/tracing_subscriber/fmt/format/struct.Json.html)), so span fields propagate onto every log line emitted inside them.
- **Every st-api request span carries the client IP**: `crates/st-api/src/middleware.rs:490-500` `info_span!("http.request", … client.ip = %client_ip, …)` — comment says explicitly "so every log line emitted inside the request carries it". IP = CF-Connecting-IP (`routes/auth.rs::client_ip`). So any log line in an authenticated request links user_id/wallet to a real IP.
- **Bot trade spans carry user_id + username**: `crates/st-sniper/src/bot_engine.rs:7791-7802` (`bot.buy`) and `:9862-9872` (`bot.sell`) `fields(user_id = %ctx.user_id, username = …)`. Every log line inside a bot buy/sell carries both.
- Direct log fields: ~314 single-line `info!/warn!/error!/debug!` sites mention user_id/wallet/pubkey/username/privy (213 in st-api, 49 st-indexer, 28 st-sniper). Examples: `st-api/src/portfolio_snapshot.rs:422,525,545` (`user_id`), `st-api/src/trade_hooks.rs:159,252,485,494` (`user_id`), `:646,654` (`wallet`), `st-api/src/deposit_ledger.rs:484,635` (`wallet`), `st-api/src/wallet_tracker.rs:649,825` (tracked `wallet`), `st-users/src/auth.rs:170,260` (`privy_user_id`), `st-api/src/routes/auth.rs:213,228,260` (`privy_did`; `:228` is "login denied: identity not on allow-list", logs has_email/has_external_wallet booleans only).
- Email: not logged as a value in Rust code found (`auth.rs:229` logs `has_email` bool; `:284` logs user_id + error on "failed to persist privy email"). VERIFIED for grep hits; multi-line macros not exhaustively checked.
- st-ai (Python): `crates/st-ai/src/st_ai/api/limits.py:374,381` log `user_id`; no prompt/message content logging found by grep (INFERRED complete).
- tower-http `TraceLayer` (`st-api/src/router.rs:1228`) default span includes full `uri` (with `?wallet=` queries) but at DEBUG; prod `RUST_LOG` is a 4-byte encrypted value (`k8s/frankfurt/secrets/secrets.enc.yaml:47`, almost certainly `info`) so those spans are filtered (INFERRED).
- Chatwoot Rails logs (namespace `chatwoot`) are in Loki too — likely contain contact emails/params (INFERRED; support researcher's area).
- Staging namespace logs share the same Loki (real staging test accounts).

**Erase mechanism.**
- Age-out: 7d (VERIFIED).
- Targeted deletion IS possible on this config: Loki's compactor deletion API is registered when `retention_enabled: true` + `delete_request_store` are set (both present), `deletion_mode` defaults to `filter-and-delete`; request = `POST /loki/api/v1/delete?query=<selector + line filter>&start=&end=`; 24h `delete_request_cancel_period` before processing ([Grafana Loki log deletion](https://grafana.com/docs/loki/latest/operations/storage/logs-deletion/)). VERIFIED config prerequisites; that the endpoint answers on this deployment is INFERRED (not called). Reaching it requires in-cluster access (Loki is ClusterIP in `monitoring`; memory notes port-forward is blocked and loki has no curl — use the grafana pod).
- Verdict: **OK to age out (7d)**. A targeted `|= "<user_uuid>"` / `|= "<wallet>"` delete is optional belt-and-braces; not worth a durable step. Long-term fix is to stop logging raw IP on every line (or hash it) and drop `username` from bot spans.

### 5.2 Tempo (traces)

- Retention 48h: `k8s/frankfurt/monitoring/tempo-values.yaml:17` (VERIFIED). Local backend (`:42`).
- Span attributes with user data (VERIFIED): `http.request` root span `client.ip` (middleware.rs:496), `ops.viewer` (operator email, `middleware.rs:74`); `bot.buy`/`bot.sell` `user_id` + `username` (bot_engine.rs above). Span names use the matched route pattern, not raw paths (`middleware.rs:469-476`), so wallet addresses in URLs do not reach span names. `#[instrument]` elsewhere uses `skip_all` (st-signing/lib.rs:213, st-engine executor/jupiter/cannon).
- FE browser tracing (`fe src/lib/tracing.ts:43-86`) is gated on `VITE_OTEL_EXPORTER_OTLP_ENDPOINT`; FetchInstrumentation `http.url` would include `?wallet=` queries (`fe src/lib/api.ts:765,807,867,969,1244`). Whether the var is set in prod Vercel: unknown (INFERRED off by default).
- Erase: Tempo has no per-trace delete API (INFERRED). **OK to age out (48h).**

### 5.3 Prometheus

- Retention 45d / 28GiB (`k8s/frankfurt/monitoring/monitoring-values.yaml:25-26`).
- No user-keyed labels: live `prom_discover` for `{wallet!=""}` and `{bot_id!=""}` = 0 series; `{user_id!=""}` = only Loki-internal series with `user_id="fake"` (Loki tenant); `username` only on apiserver `authenticated_user_requests{username="other"}`. Code grep for metric label arrays containing user/wallet/owner/bot_id: none. Client telemetry route explicitly rejects a `user_id` stage key (`st-api/src/routes/telemetry.rs:252`, test). VERIFIED.
- Verdict: **RETAIN** (no personal data).

### 5.4 GlitchTip (Sentry-protocol error tracking)

- Event retention: `GLITCHTIP_MAX_EVENT_LIFE_DAYS=30`; "Issues persist; only raw events older than this are pruned" (`k8s/frankfurt/error-tracking/glitchtip-values.yaml:62-65`). Backing store glitchtip-pg (10Gi). VERIFIED.
- **FE**: `Sentry.setUser({ id: userId })` — UUID only, by design (`fe src/lib/error-tracking.ts:98-100`, doc comment `:86-97`); `sendDefaultPii: false` (`:51`); `httpClientIntegration()` (`:43`) captures failed request URLs; default fetch/navigation breadcrumbs carry full URLs — FE API URLs embed `?wallet=<addr>` (`fe src/lib/api.ts:765…1244`), so wallet addresses ride along in events/breadcrumbs next to user.id (INFERRED from SDK defaults; `beforeSend` `:69-79` does not strip URLs). Ops view sessions tag `ops_viewer` = operator email (`:109-112`).
- **Backend**: `st_obs::init` (`crates/st-obs/src/lib.rs:47-82`) sets no user and leaves `send_default_pii` default (false). But the `tracing`→Sentry layer (`lib.rs:84-93`) turns every `error!` into an event and `warn!/info!` into breadcrumbs, with their fields; ~80 `error!` sites carry user_id/wallet/username fields (e.g. `st-api/src/trade_hooks.rs:182,287`, `referral_perk.rs:141,159`). So BE events contain user UUIDs and wallet addresses as event data (INFERRED mapping; VERIFIED fields).
- Downstream copies: GlitchTip is the alert source → alert-linear-bridge → Linear "Alerts" + Slack (memory `alert-linear-bridge.md`); issue titles/culprits can carry these values (support/Linear researcher's area).
- Erase: no per-user deletion API in GlitchTip (INFERRED); issues can be deleted per-issue via the Sentry-compatible API/UI. Events age out at 30d; issue aggregates (first/last seen, tag value counts) persist.
- Verdict: **OK to age out (30d)** for events; **SHOULD** stop shipping wallet-bearing URLs (strip query in `beforeSend`/`beforeBreadcrumb`, as already done for PostHog/App Insights). User.id is a pseudonymous UUID that becomes non-identifying once the Postgres user row is gone.

### 5.5 Azure Application Insights — NOT LIVE (both PRs open)

- st#2144 "fan OTLP spans out to Azure Application Insights" — OPEN, base dev, not merged. fe#4730 "Application Insights browser RUM" — OPEN, not merged. (VERIFIED via `gh pr view`.)
- **If st#2144 merges as written**: otel-collector `traces/azure` pipeline has processors `[memory_limiter, probabilistic_sampler/azure, batch]` only — **no attribute redaction** — so `client.ip`, `user_id`, `username`, `ops.viewer` span attributes land in App Insights `customDimensions` at 10% sampling with **90-day retention** (PR doc lines "90-day retention"). VERIFIED from PR diff.
- **fe#4730**: no `setAuthenticatedUserContext` (anonymous `ai_user` id only); URLs are scrubbed of query + fragment via `stripUrlSecrets` in a telemetry initializer (`app-insights-scrub.ts`), 20% sampling. Paths remain (routes like `/r/:code`, `/ai-agent/bots/:botId` — pseudonymous). App Insights masks client IP by default (INFERRED vendor default).
- Erase: Log Analytics **Purge API** (`POST …/workspaces/{ws}/purge`, returns `x-ms-status-location`; role `Data Purger`; 50 requests/hour; **formal SLA 30 days**), Microsoft recommends filtering personal data at ingestion instead ([MS Learn: personal data in Azure Monitor Logs](https://learn.microsoft.com/en-us/azure/azure-monitor/logs/personal-data-mgmt)).
- Verdict: **currently N/A**. Before st#2144 merges, add an `attributes`/`transform` processor on the azure pipeline deleting `client.ip`, `user_id`, `username`, `ops.viewer` (or hashing user_id) — otherwise App Insights becomes a MUST-erase store needing a 30-day-SLA purge step.

---

## 6. Product analytics

### 6.1 What is sent (VERIFIED)

**Both vendors are dual-sent** from one FE seam and one BE module. distinct_id = backend `users.id` UUID everywhere.

FE (`fe src/lib/analytics.ts`, SDKs `posthog-js ^1.396.6`, `mixpanel-browser ^2.81.0` in package.json:52,54):
- `identify(userId, props)` → PostHog `identify(userId, props)` (person $set) and Mixpanel `identify(userId)` + `people.set(props)` (`analytics.ts:403-415`; sticky replay `:241-245`, `:344-347`).
- Called from `fe src/components/analytics-bridge.tsx:85-91` with props **`wallet`, `is_onboarded`, `live_trading_enabled`, `username`, `email`** (email from Privy email or Google login, `:55-60`). Header comment `:14-19`: "so support can find a user's session by user_id, username, OR email".
- `resetAnalytics()` on logout (`analytics.ts:419-426`, bridge `:94-96`).
- Super-props: `app`, `app_version`, `display_mode`, `launch_source` (`:233,339,397`).
- Events (`capture`, `:533-539`; catalog `:457-517`): trade:submit (mint, amount, slippage, source, environment — e.g. `use-terminal-trade-submit.ts:441`), order:create/cancel, bot:create/start/pause/resume/archive/delete (bot_id), withdraw:submit (**amount + tx `signature`** — `withdraw-drawer.tsx:657-668`; signature is on-chain and resolves to the wallet), deposit:*, exchange:convert(_wallet_mismatch), tracker:add (type only, not the tracked address — `api-trackers.ts:960`), ai:message_send (length/mode only, no text — `ai-assistant-chat.tsx:3422`), onboarding/perf/ws/api:timeout, wallet:privy_import/import_outcome (no addresses per catalog comment `:496-507`). `$pageview` with query-stripped URL.
- URL privacy: PostHog `sanitize_properties` strips query+fragment (`:166-180,336`), `property_denylist` initial referrer/url (`:335`); Mixpanel `property_blacklist` URL props (`:231`).
- Ops "view as user" tabs never load either SDK (`:193-210`).

**Session replay (PostHog only) — ON and UNMASKED** (`analytics.ts:291-327`): `disable_session_recording: false`, `maskAllInputs: false`, no text masking; comment: "we deliberately record the full UX (inputs, balances, addresses, PnL, the AI-agent journey)". Only `ph-no-capture` class on private-key import textareas keeps keys out; network headers/bodies off. Autocapture = clicks with `mask_all_element_attributes: true` (`:288-289`). Mixpanel: `autocapture: false`, `record_sessions_percent: 0` (`:225-226`) — no Mixpanel replay. So PostHog recordings contain the user's balances, wallet addresses, PnL, typed AI chat text, usernames, possibly email on the settings page — **the richest personal-data copy outside Postgres**.

BE (`crates/st-api/src/analytics.rs`): PostHog `/capture/` (`:59-81,166-186`) + Mixpanel `/track` and `/engage` (`:65-68,130-161,188-211`), fire-and-forget, no retry.
- `identify` on every login (`crates/st-api/src/routes/auth.rs:457-483`): `$set` **`wallet`, `email` (lower-cased — "so the marketing team can search/segment persons by it"), `has_email`, `live_trading_enabled`, `is_onboarded`, `whitelist_added_at`, `whitelist_note`** (admin free text).
- `user:signup` (`auth.rs:488-493`), `user:login` (`:500-507`).
- Deposit poller `wallet:funded` / `wallet:withdrawn` / `wallet:internal` with **`wallet`, `signature`, `delta_lamports`, `sol`, `counterparty` address, `block_time`** (`crates/st-api/src/deposit_ledger.rs:670-686`).
- Bot trading events via `posthog_event` mapper (`analytics.rs:257+`, dispatched `st-api/src/main.rs:1850`), trades routes (`routes/trades.rs:1028,1624,2469`), bots (`routes/bots.rs:1999`), AI spawn (`ai_spawn_adapter.rs:88,137`: bot_id, delta_lamports).
- Prod keys present: `POSTHOG_API_KEY` and `MIXPANEL_TOKEN` in `k8s/frankfurt/secrets/secrets.enc.yaml:55,77` (VERIFIED encrypted entries exist). Hosts: PostHog US cloud default `https://us.i.posthog.com` (`crates/st-config/src/lib.rs:518-519`). Mixpanel US (`api-js.mixpanel.com` FE `:219`).

Other consumers/copies (VERIFIED):
- trenchers-ops reads PostHog via HogQL only (`trenchers-ops/src/lib/posthog.ts:40-51`) for the desk (per-user activity + recording counts, `src/lib/desk.ts:80-188`) and daily aggregates. Per-user copy: `DeskContact` (email, username, walletAddress, …; `prisma/schema.prisma:1045-1059`) — ops-DB researcher's area. `UserDaySnapshot`/`UserDayBriefing` (`schema.prisma:934,977`) are aggregate-only → RETAIN.
- st-ai: no PostHog/Mixpanel. trenchers-mobile: no analytics SDKs (its README: "no analytics or advertising SDKs"). VERIFIED by grep of shallow clone.

### 6.2 Vendor deletion APIs

**PostHog** ([Data deletion docs](https://posthog.com/docs/privacy/data-deletion), [Persons API](https://posthog.com/docs/api/persons), bulk endpoint [PR #24790](https://github.com/PostHog/posthog/pull/24790), keep_person [PR #30976](https://github.com/PostHog/posthog/pull/30976)):
- Single: `DELETE /api/projects/<project_id>/persons/<person_uuid>/?delete_events=true&delete_recordings=true`.
- Bulk: `POST /api/projects/<project_id>/persons/bulk_delete/` with `distinct_ids` (or `ids`), up to 1000 per call, flags `delete_events`, `delete_recordings`, `keep_person` (all default false). Using `distinct_ids=[user_uuid]` avoids a person-uuid lookup.
- Personal API key scope `person:write` (ops currently holds a read/query key — a new scoped key is needed).
- Event deletion is async, batched "during non-peak hours" (typically weekends); deletes only events captured BEFORE the request. Recordings are crypto-shredded (keys destroyed) when `delete_recordings=true`.
- Retention: events 1 year guaranteed on free / 7 years on paid ([pricing](https://posthog.com/pricing)); replay retention per plan ([recording retention](https://posthog.com/docs/session-replay/recording-retention)).
- Hazard: after deletion, any later server capture with the same distinct_id (e.g. deposit poller seeing a late tx to the old wallet, or a bot event in flight) **re-creates the person**. Deletion flow must stop server-side capture for the user first, and FE must `resetAnalytics()`.

**Mixpanel** ([GDPR API v3](https://docs.mixpanel.com/reference/gdpr-api), [create deletion](https://docs.mixpanel.com/reference/create-deletion), [end-user data mgmt](https://docs.mixpanel.com/docs/privacy/end-user-data-management)):
- `POST https://mixpanel.com/api/app/data-deletions/v3.0?token=<project_token>` body `{"distinct_ids":[...], "compliance_type":"GDPR"|"CCPA"}`, `Authorization: Bearer <GDPR OAuth token>` (generated per human account under Profile → Data & Privacy). Returns 201 + `task_id`; status `GET …/data-deletions/v3.0/<task_id>?token=`.
- Up to 2000 distinct_ids/request, GDPR APIs rate-limited ~1 req/s, completion can take up to ~30 days / "multiple weeks". Deletes all data for the distinct_id (events + profile).
- Mixpanel is labelled "evaluation" in code (`analytics.ts:45-47`, `analytics.rs` config doc) — dropping the Mixpanel leg entirely is the cheapest compliance path.

---

## Verdict table (this part)

| Store | User data | Keyed by | Retention | Erase mechanism | Verdict |
|---|---|---|---|---|---|
| Loki | user_id, wallet, privy_did, username (bot spans), **client IP on every request line**, tracked wallets; chatwoot logs | free text in JSON lines; no user labels | 7d (compactor enforced) | age-out; optional `POST /loki/api/v1/delete` line-filter | OK age-out 7d |
| Tempo | client.ip, user_id, username, ops.viewer email | span attrs | 48h | none (age-out) | OK age-out 48h |
| Prometheus | none (verified live) | — | 45d | — | RETAIN |
| GlitchTip | FE user.id UUID + wallet-bearing request URLs; BE error! fields (user_id, wallet) | user.id tag / event data | events 30d, issues forever | age-out; per-issue delete | OK age-out 30d; SHOULD strip URL queries |
| App Insights (st#2144/fe#4730, unmerged) | if merged: client.ip, user_id, username (BE spans, 10%); FE anon only | customDimensions | 90d | Purge API, 30-day SLA, 50/h | N/A now; MUST add redaction processor before merge |
| PostHog | person: email, wallet, username, whitelist_note; events w/ amounts, tx signatures, counterparties; **unmasked session replays** | distinct_id = user UUID | 1y free / 7y paid; replay per plan | `bulk_delete` distinct_ids + delete_events + delete_recordings (async, weekends) | MUST erase (durable, retried) |
| Mixpanel | profile: email, wallet, username; same events (no replay) | distinct_id = user UUID | plan-dependent | GDPR API v3.0 → task_id, poll; up to ~30d | MUST erase (durable, poll) — or drop the leg |

## Hazards (ranked)
1. PostHog unmasked session replay = full visual record of balances/addresses/PnL/AI chat; must pass `delete_recordings=true`, else replays survive person deletion.
2. Re-creation race: server-side capture (deposit poller `wallet:funded`, bot events, login identify) after the vendor delete silently recreates the PostHog person / Mixpanel profile. Order: tombstone user → stop emitters → vendor deletes (retry until 2xx) → Mixpanel poll.
3. Email is deliberately a PostHog/Mixpanel person property (BE `auth.rs:457-472`, FE bridge) — legally meaningful copy.
4. App Insights PRs would add a 90-day, 30-day-SLA-purge store with raw IP + user_id unless redaction is added pre-merge.
5. Raw client IP on every st-api log line (Loki 7d, Tempo 48h) links identity to IP; no scrubbing layer exists.
6. GlitchTip issues persist indefinitely; titles/fields can contain wallet/user ids and are copied to Linear/Slack by the bridge.
7. Vendor credentials: PostHog needs a `person:write` personal key; Mixpanel GDPR token is tied to a human account (OAuth), which is awkward for an automated worker.

## Open questions
- Is `VITE_MIXPANEL_TOKEN` / `VITE_OTEL_EXPORTER_OTLP_ENDPOINT` set in prod Vercel? (not checked)
- PostHog plan tier (event + replay retention) and whether a replay retention override is configured.
- Keep Mixpanel at all? It's an evaluation mirror.
- Should the deletion keep an analytics tombstone (hashed id) to count deletions, or rely on a server `user:deleted` event sent BEFORE the delete (which itself gets deleted)?
- Does GlitchTip store end-user IP on FE events despite `sendDefaultPii: false`? (not checked)
