# Part: Support, trenchers-ops DB, identity/infra vendors (sections 7-9)

Paths: backend = /home/anand/TrenchersAI/st-wt-deldesign (origin/dev 49d07600f), FE = /home/anand/TrenchersAI/fe-wt-deldesign, ops = /home/anand/TrenchersAI/trenchers-ops (remote TrenchersAI/ops-TrenchetsAI, ca56fc5).

## 7. Support

### 7a. Chatwoot (v4.1.0, ns `chatwoot`, prod AKS obsarm pool; chatwoot.trenchers.ai)
- **Contact identity (VERIFIED):** signed-in users are pushed into Chatwoot with `identifier = backend user UUID`, `name` (display_name / username / shortened wallet), `email` (Privy email or Google email), and custom attribute `wallet` (full base58 pubkey).
  - fe `src/components/chatwoot-bridge.tsx:45-78` (name fallback to `wallet.slice(0,4)…`, email from `privyUser.email.address` / `privyUser.google.email`, `identifier: userId, wallet, name, email`).
  - fe `src/lib/chatwoot.ts:44-53, 94-98` (`setUser(identifier,{name,...})`, `setCustomAttributes({ wallet })`).
  - Guests use `anon:<uuid>` identifiers with page + detected-wallet-extension custom attrs (fe `src/lib/support/anon.ts:3-51`) — NOT linkable to the account after the fact except by the user's own browser.
  - Telegram inbox 3: contact = Telegram @username only; users are asked for their signup email in free text (k8s/frankfurt/chatwoot/chatwoot-README.md:103-107).
  - Discord inbox 4: contact `identifier = "discord:<discord user id>"`, name = Discord display name (k8s/frankfurt/chatwoot/chatwoot-discord-bridge.py:274).
- **Data held:** contacts, conversations, messages (free text, may contain wallet addresses, tx sigs, emails), CSAT, notes, attachments (screenshots) in Azure Blob `chatwoot-uploads` @ `trenchsharesgwc01` (chatwoot-README.md:277-279). Chatwoot Postgres (`chatwoot-postgres-0`) keeps everything forever ("the live DB keeps everything forever", k8s/frankfurt/chatwoot/chatwoot-backup.yaml:9-12).
- **Backups (VERIFIED live):** nightly full `pg_dump` → private container `chatwoot-backups`; lifecycle rule `chatwoot-backups-30d` (delete >30 days after modification) exists on `trenchsharesgwc01` (az `management-policy show`, 2026-09-12). CronJob last success 2026-09-11T22:00:06Z. Blob soft-delete and versioning are OFF on the account, so a deleted blob is really gone.
- **Erase mechanism (VERIFIED from Chatwoot v4.1.0 source):** `DELETE /api/v1/accounts/{account_id}/contacts/{id}` (https://developers.chatwoot.com/api-reference/contacts/delete-contact). `Contact has_many :conversations, :contact_inboxes, :messages (as sender), :notes, :csat_survey_responses, dependent: :destroy_async` (chatwoot app/models/contact.rb:56-61); `Conversation has_many :messages, dependent: :destroy_async` (conversation.rb:101); `Message has_many :attachments, dependent: :destroy` (message.rb:125); `Attachment has_one_attached :file` (attachment.rb:39 — Rails default `purge_later`, removes the blob from chatwoot-uploads). Cascade is ASYNC via Sidekiq (chatwoot-worker).
  - **Gotcha (VERIFIED):** `ContactsController#destroy` refuses with 422 if the contact is currently ONLINE (`OnlineStatusTracker.get_presence`) (contacts_controller.rb:102-112). A user deleting from Settings may have the support panel/widget open → the call must be retried later (durable step).
  - Lookup: by identifier = user UUID via contacts search/filter (admin token `CW_ADMIN_TOKEN`). Telegram/Discord/guest contacts of the same person are NOT discoverable by user id (only by email match or manual).
  - Backups: deleted contact persists in `chatwoot-backups` dumps up to 30 days — acceptable as backup TTL (document it).
- **Verdict:** MUST erase (email + name + wallet + free-text transcripts + screenshots). Durable, retried step (422-online, async cascade, Chatwoot outage).

### 7b. st-support (agentic support brain) — own Postgres `support-postgres` (pgvector pg16, ns chatwoot)
- Schema `crates/st-support/migrations/0001_init.sql` (VERIFIED):
  - `user_support_profiles` (:109-120) PK `user_identifier` ("product UUID | anon:<uuid> | channel handle"), `product_user_id UUID`, `display_name`, `sentiment_note`, `preferences`, `open_threads`.
  - `user_memory_items` (:122-136) FK→profiles `ON DELETE CASCADE`: `summary`, `detail` free text + `embedding vector(1536)` of that text.
  - `support_sessions` (:144-158) `user_identifier`, `context_pack JSONB` (snapshot of the user's product context: profile, wallets+balances, deposits, bots, points — per docs/architecture/st-support.md "Context pack"), `open_diagnosis`.
  - `support_turns` (:162-179) FK→sessions `ON DELETE CASCADE`: `content` (user + agent messages verbatim), `tool_calls` JSONB (tool args/results incl. product data).
  - `precedent_cases` (:69-91) `user_identifier`, `problem_summary`, `resolution_summary`, `transcript_ref` + `precedent_embeddings` (FK cascade). These are "learned" cases reused in prompts for OTHER users — must be deleted or de-identified.
  - `review_items` (:194-210) proposed KB facts distilled from conversations (`source_conversation_id`, free text) — may quote the user.
  - `shadow_comparisons` (:260-274) `old_bot_reply`, `new_draft` keyed by `conversation_id` (no user id column; reachable via Chatwoot conversation ids).
  - `eval_cases.input_transcript` / `eval_results.transcript` — may have been seeded from real conversations (INFERRED).
- No delete/purge endpoint exists: internal router has only GET/POST review/kb/cases/users/sessions/shadow routes (crates/st-support/src/st_support/api/routes_internal.py:66-360); `GET /users/{identifier}` (:302) is read-only. `DELETE FROM` appears only for `processed_events` (pipelines/intake.py:104). VERIFIED.
- Reachability: in-cluster Service + public LoadBalancer `st-support-public` (k8s/frankfurt/chatwoot/st-support-public.yaml) gated by `x-internal-token` (`ops_internal_token`, settings.py:83-84). There are NO NetworkPolicies in the cluster except konnectivity (kubectl get networkpolicy -A, 2026-09-12) → st-api can reach st-support over cluster DNS (INFERRED reachable; needs a token + new route).
- Backups (VERIFIED): `support-backup` CronJob (k8s/frankfurt/chatwoot/support-backup.yaml, 22:30 UTC) targets container `support-backups` on `trenchsharesgwc01`, but that container DOES NOT EXIST (az container list shows chatwoot-backups, chatwoot-uploads, modal-media, social-media-post, trench-data, x-attention) and the CronJob status has `lastScheduleTime` but no `lastSuccessfulTime` after 27 days → support DB currently has NO backups; and the lifecycle rule `support-backups-30d` the header says to add (support-backup.yaml:8-9) was never created. When backups are fixed, deleted support data will persist forever unless the rule is added.
- LLM: OpenAI (`openai:gpt-5.5`, `gpt-5.4`, `text-embedding-3-small`) per docs/architecture/st-support.md — user messages + context pack are sent to OpenAI (provider-side retention covered in AI section).
- **Verdict:** MUST erase: `DELETE FROM user_support_profiles WHERE user_identifier = $uuid OR product_user_id = $uuid` (cascades memory items), `DELETE FROM support_sessions WHERE user_identifier = $uuid` (cascades turns), `DELETE FROM precedent_cases WHERE user_identifier = $uuid` (cascades embeddings; `review_items.source_case_id` FK has no cascade → null/delete first), shadow_comparisons by the user's Chatwoot conversation ids. Requires a new internal endpoint in st-support (only st-support owns this schema — "one schema owner", ops src/lib/support-brain.ts:1-6).

### 7c. Legacy chatwoot-bot.py (still serves Discord inbox 4) + discord bridge
- Stateless (in-memory), but pushes user data OUT:
  - Slack incoming webhook on handoff: `who` (contact name), `email`, topic, first 200 chars of the user's message (k8s/frankfurt/chatwoot/chatwoot-bot.py:662-700). VERIFIED.
  - Team email via Resend SMTP to TEAM_EMAIL with the same name/email/preview (chatwoot-bot.py:701-716, SMTP smtp.resend.com:531).
  - User-facing unseen-reply email to the contact's email (chatwoot-bot.py:~800-825).
  - **Logs the user's email to stdout → Loki**: `print(f"[notify] conversation {conv_id}: emailed {email} ...")` (chatwoot-bot.py:825). VERIFIED.
  - OpenAI chat completions with the conversation + knowledge (chatwoot-bot.py:31,53,455-457,866-880; model gpt-4o-mini default).
- st-support notifier does the same Slack/email pattern (st_support/notify/notifier.py:65-142, transports.py).
- Discord bridge: creates a PRIVATE thread `ticket-<discord username>` in #trenchers-support containing the user's messages (chatwoot-discord-bridge.py:252-305); on resolve the thread is locked + archived, NOT deleted (:730). Erase = Discord `DELETE /channels/{thread_id}` with the bot token (needs Manage Threads) — thread id is stored on the Chatwoot conversation `custom_attributes.discord_thread_id` (:216-233) so it must be read BEFORE the Chatwoot contact is deleted (ordering constraint). Only linkable if the Discord contact was tied to the product user (usually it is not).
- **Verdict:** Slack posts = SHOULD erase but NOT programmatically possible: incoming-webhook messages cannot be deleted via API (https://api.slack.com/incoming-webhooks; only workspace admins can delete by hand). Rely on Slack workspace retention settings or manual deletion. Team/agent emails in Google Workspace mailboxes = manual/retention policy. Discord thread = SHOULD delete when linkable.

### 7d. support-assistant repo (TrenchersAI/support-assistant)
- Abandoned plan/scaffold (README: "The service takes a question ... returns an answer"); st-support doc says "ignore the abandoned support-assistant repo (owner's explicit choice)" (docs/architecture/st-support.md). Not deployed (no k8s refs: `grep -rn support-assistant k8s` empty). No user data. RETAIN/N-A.

### 7e. Linear tickets carrying user data
- ops "chat issues" filing (src/lib/chat-issue-linear.ts:77-106): Linear issue bodies list up to 8 occurrences each with the finding, a VERBATIM user quote (`evidence`) and `userEmail ?? userId` plus a deep link `/chats/{userId}`. VERIFIED. Evidence is later appended as comments on refiling.
- alert-linear-bridge (k8s/frankfurt/monitoring/alert-linear-bridge.yaml:109-135) only copies the GlitchTip issue TITLE + link + project — user data only if an exception message interpolates an id/wallet (INFERRED low).
- Erase: Linear `issueUpdate` to redact the lines (preferred — tickets are shared by many users) or `issueDelete(permanentlyDelete:true)` admin-only; normal delete goes to trash for 30 days (https://linear.app/docs/delete-archive-issues). Whether Linear keeps description edit history is unknown (open question). Verdict: SHOULD redact (manual/runbook or ops-side automation using `ChatIssue.filedIssueId`).

## 8. trenchers-ops' own database

- **Deployment (VERIFIED):** Postgres 16 container + Next.js app on AWS EC2 (i-0da8bd509ab30b630, ap-south-1 Mumbai, ops.trenchers.ai) via `deploy/docker-compose.yml` (db volume `ops-db`). Also runs `standup-bot` (own SQLite). Note data residency: this copies EU-hosted (Azure GWC) user PII to AWS India. No backup job for the ops DB is defined in `deploy/` (INFERRED from compose + README; open question whether EBS snapshots exist).
- **Tables with product-user data** (prisma/schema.prisma):
  | model | user data | retention |
  |---|---|---|
  | `ChatTurn` (:336-377) | userId, userEmail, username, displayName, conversationTitle, **userMessage, assistantText, toolCalls** (full AI-chat mirror of product `ai_interactions`) | pruned after 30 days (`CHAT_RETENTION_DAYS` default 30, src/lib/chat-sync-worker.ts:17-58; `pruneOldTurns` src/lib/chat-sync.ts:181-193) |
  | `ChatDaySummary` (:405-466) | userId, userEmail, username, displayName, LLM summary with **verbatim quotes** (`aiFailures/platformGaps/userConfusion/featureRequests[].evidence/theirWords`), sentiment | NO TTL — "still renders after its turns are pruned" (:411) |
  | `ChatDayRollup` (:515-550) | `watchList [{who, why}]` names users | NO TTL |
  | `ChatIssueOccurrence` (:622-649) | userId, userEmail, `finding`, verbatim `evidence` | NO TTL |
  | `DeskContact` (:1045-1103) | userId, email, username, displayName, walletAddress, signupAt, cached PostHog activity (lastSeen, trades, AI msgs, replay count), stage/health/assignee | NO TTL; upserted by desk sync (src/lib/desk.ts:142-189) from platform `/admin/users` |
  | `DeskNote` / `DeskEmail` / `DeskEvent` (:1108-1167) | operator notes about the user, outreach emails (toEmail, subject, bodyText, Resend id) | cascade from DeskContact |
  | `PaperSolRequest` (:157-189) | userId, email, username, wallet, amount | NO TTL |
  | `AuditLog` (:255-276) / `Investigation` (:278-294) | operator actions may carry a platform user id in targetId/metadata (e.g. flag set, src/lib/mcp/tools/platform.ts:193,226); Holmes RCA answers may quote log lines | NO TTL; RETAIN (security audit) |
  | `UserDaySnapshot` / `AppDaySnapshot` / briefings (:849-1005) | aggregates only | RETAIN (no per-user data, INFERRED from field docs) |
- Also mirrors env=staging rows (`env` column on every model).
- **Reachability from st-api (VERIFIED):** st-api already calls ops outbound: `OPS_REQUEST_WEBHOOK_URL` + `OPS_REQUEST_WEBHOOK_TOKEN` (crates/st-api/src/routes/paper_request.rs:115-118). Ops calls st-api `/admin/*` with `X-Ops-Token` (src/lib/privy-api.ts, whitelist-api.ts; st-api `OPS_SERVICE_TOKEN` crates/st-api/src/main.rs:401-412). So a `user.deleted` webhook to ops is feasible; ops has no deletion endpoint today (`deleteMany` only in chat-sync prune, src/lib/chat-sync.ts:187).
- **Re-population hazard (VERIFIED design):** desk sync upserts from the platform user list and chat sync pulls `ai_interactions` by cursor — once product rows are gone these won't re-create, but NOTHING removes existing ops rows for a deleted user. If ops is down when the webhook fires the purge must be retried (durable outbox) or ops must reconcile (e.g. periodic "userIds not in platform" sweep).
- **Verdict:** MUST erase ChatTurn, ChatDaySummary, ChatIssueOccurrence (+ recount ChatIssue.userCount), DeskContact (+cascade), PaperSolRequest (or pseudonymise: keep amount/decision, null email/username/wallet). Rollup `watchList` SHOULD be scrubbed. AuditLog RETAIN (legitimate interest/security; pseudonymous id).

## 9. Identity / infra vendors

### Privy
- User record (DID, linked email/Google/X `twitter_oauth`, embedded wallets). Backend reads `GET /v1/users/{did}` (crates/st-signing/src/privy.rs:680-706, :945 X account) and **mints per-bot server wallets OWNED BY THE USER** via `POST /v1/wallets` with `owner: {user_id: privy_did}`, `external_id = bot UUID` (privy.rs:288-327, :1150-1166). Signs via `/v1/wallets/{id}/rpc` with our authorization key / key quorum (privy.rs:574-588; privy_authz.rs).
- Delete API: `DELETE /v1/users/{user_id}`, Basic auth app_id:app_secret, 204 / 404 (https://docs.privy.io/api-reference/users/delete). Privy docs: "Privy does not delete the embedded wallet, and instead 'soft deletes' it by disassociating it from the deleted user and archiving the data"; recovery "requires significant internal coordination ... no guarantee"; "Treat all user deletions as permanent and irreversible"; re-login yields a NEW identity and NEW wallet address (https://docs.privy.io/user-management/users/managing-users/deleting-users).
- **Hazards:** (1) any SOL/SPL left in the embedded main wallet, the agents wallet, or any user-owned per-bot server wallet is effectively lost after Privy deletion → the funds preflight must cover ALL of: main, agents, imported? (imported keys stay with the user), managed/bot wallets, open positions, pending withdrawals. (2) Behaviour of user-owned SERVER wallets when the owner user is deleted is undocumented — our signer path may keep working via the key quorum or may be orphaned (open question; test on staging). (3) Privy call must be the LAST step (after funds sweep + all DB/vendor erasure that needs the DID/wallet to look things up). (4) Same email re-signup creates a fresh DID → the design must not block re-registration by a tombstone keyed on email unless intended.
- Verdict: MUST delete (it is the identity record), but only after funds are zero; irreversible.

### Helius
- No Helius webhooks are registered (no `/v0/webhooks` usage; only REST `v0/addresses/{wallet}/transactions`, `v1/wallet/{wallet}/funded-by`, DAS/RPC — crates/st-api/src/providers/helius.rs:157,207,1836). LaserStream subscriptions are in-process gRPC filters (tracked wallet sets live in Redis/memory — see Redis section) → nothing persisted at Helius keyed to our users except their request logs.
- Verdict: RETAIN/N-A (vendor request logs; public chain data). Ensure the deleted user's wallets drop out of the in-memory/Redis subscription sets (Redis section).

### X / Twitter
- st-api `x_api.rs` (api.x.com v2, handle resolution + timeline polling of subscribed handles, crates/st-api/src/providers/x_api.rs:1-40) — persists `x_handles` in Postgres (main-DB researcher). share_watcher uses twitterapi.io search for the user's `/s/{id}` share URL (crates/st-api/src/share_watcher.rs:1-45). st-ai uses twitterapi.io for X search (crates/st-ai/src/st_ai/search/client.py:30). No user data stored at these vendors by us beyond query logs. Tweets the user posted are theirs on X. Verdict: N-A (vendor side); DB-side handled elsewhere.

### Email: Resend
- Senders: chatwoot-bot (SMTP), st-support notifier, ops desk (`DeskEmail`, Resend webhooks), waitlist-v3. Backend Rust does not send email.
- Resend retains email + log data 30 days on Free/Pro/Scale; early removal of a specific message = contact Resend; data in US; DPA in place (https://resend.com/security/gdpr). Hard-bounced addresses sit on Resend's suppression list (chatwoot-README.md:271-273) — suppression list entries SHOULD be removed only if the user asks (keeping a suppression is lawful/beneficial).
- Verdict: OK to age out (30 days).

### Waitlist (TrenchersAI/waitlist-v3, separate Next.js + Postgres via Prisma)
- `WaitlistSubscriber.email` + referral graph, OTP, survey responses (userAgent, twitter), BetaInvite, EmailEvent, analytics sessions (prisma/schema.prisma:10-72, 116-136, 278-306). Linked to product accounts only by email (and falcon tier-claim promise ids in main PG migration 20260829000001_falcon_tier_claim.sql:55).
- Verdict: SHOULD erase-by-email or at least unsubscribe/offer (separate marketing consent). Out of st-api's reach today (separate DB/credentials).

### Cloudflare / Vercel / Supabase platform logs
- Cloudflare (DNS-proxied, Pro plan): request analytics/security events keyed by IP/URL, no user ids (INFERRED). No Logpush on Pro. RETAIN (vendor TTL).
- Vercel runtime logs (FE functions incl. `/s/:id`, `api/share`): Pro = 1 day, Observability Plus = 30 days (https://vercel.com/docs/logs/runtime). OK to age out.
- Supabase: platform backups/PITR + pooler logs hold deleted rows until they roll off (plan-dependent, typically 7 days daily backups on Pro — INFERRED; verify in dashboard). OK to age out; disclose.

### Non-prod copies
- Staging has its own DB/users; testing tenants are seeded with staging accounts' login emails into ConfigMap `login-allowlist-seed` + their own st-api DB (k8s/testing/tenant/seed-login-allowlist.yaml:1-30). Ops mirrors `env=staging` too. Whether staging shares the prod Privy app is unknown (secrets are SOPS-encrypted; open question) — if shared, a Privy delete from prod also kills the staging identity.

### Mobile (TrenchersAI/trenchers-mobile)
- Early Expo app with `@privy-io/expo`, AsyncStorage, SecureStore; its README (iOS compliance research, 2026-08-13) lists "no in-app account deletion under 5.1.1(v)" as a hard App Store blocker → the deletion flow must be callable from mobile too (same API).
