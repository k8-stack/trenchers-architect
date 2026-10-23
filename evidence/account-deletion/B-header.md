# B — User data OUTSIDE the main Postgres: inventory and erase mechanics (account deletion, TRE-3503)

Researcher B. Source of truth: backend `st-wt-deldesign` @ origin/dev 49d07600f, FE `fe-wt-deldesign`, ops `trenchers-ops` @ ca56fc5 (remote TrenchersAI/ops-TrenchetsAI), plus `gh` shallow clones of trenchers-mobile, waitlist-v3, support-assistant. Everything was read-only: code reads, `az` management-plane reads, `kubectl get`, and Prometheus/Loki label queries. No personal rows were read. VERIFIED = read in code/config or confirmed live. INFERRED = reasoned from docs or library behaviour.

The detailed evidence is in the four part sections appended below this header:
- §1 Redis
- §2-4 ClickHouse / Blob / AI
- §5-6 Observability / Analytics
- §7-9 Support / ops DB / vendors

## Master table

| # | Store | User data | Keyed by | Retention | Erase mechanism | Verdict |
|---|---|---|---|---|---|---|
| 1 | **Redis** all-time leaderboards `leaderboard:{,manual:,bots:}alltime` | user UUID + gold, served publicly unauthenticated | ZSET member = UUID | **none** (st-gamification/src/leaderboard.rs:93,209) | ZREM on ~30 exact keys (Period::redis_key_for); new `purge_user`; retried job step AFTER bots stopped and referral payouts cut | **MUST** |
| 2 | Redis periodic leaderboards daily/weekly/monthly | UUID | ZSET member | 2d/14d/62d sliding | ZREM (same helper) | SHOULD |
| 3 | Redis `walletfree/inflight/seq/floor:{uuid}` | balances/reservations | exact key | none (st-sniper/src/wallet_ledger.rs:1307-1320) | DEL 4 keys | SHOULD (likely unused in prod: in-memory backend) |
| 4 | Redis stream `botcmd:{region}` | JSON with user_id/bot_id/amounts | stream entries | no TTL; ~10k MAXLEN (st-api/src/botd_control.rs:52,827-831) | ages out by volume; XDEL possible | SHOULD / document |
| 5 | Redis short-TTL families (rate limits, nonces, swap intents/idem, tracker caches, wt recon, rewards, wallet-keyed chain caches) | UUID / wallets / trade params | exact keys | 10s .. 6h (swap 900s, tracker bf 6h, wt 2d) | age out | OK (TTL) |
| 6 | Redis pub/sub (`bots:events*`, `grpc:wallet:*`, `wallets:control`, `x:*`) | UUID/wallet in flight | channels | not stored | stop producers | N/A |
| 7 | **ClickHouse** `wt.user_feed`, `wt.user_wallet_position`, `wt.user_daily`, `wt.subs` | user_id, tracked wallets, per-user PnL | user_id leads sort key | **no TTL (by design)** (0026_wallet_tracking.sql:22-27) | `DELETE FROM … WHERE user_id=` per table (lightweight delete; MVs don't cascade) | **MUST** (probably empty today: no writer found) |
| 8 | ClickHouse `wt.fills/flows/holdings/…`, `pulse.*` | public on-chain activity of any wallet incl. the user's own | wallet/mint/slot, no user id | forever (cold tier to Azure Blob `trenchchcold`); `trader_pnl_daily` 90d | infeasible (cold parts, shared market data) | RETAIN (unlinkable once the PG wallet mapping is gone) |
| 9 | ClickHouse `system.query_log` | literals in query text | – | 7d | age out | OK |
| 10 | **Azure Blob `social-media-post`** (profit-share posters, PUBLIC container) | display name/@username, bot name, PnL image | random share id; no user id in path | none; no lifecycle; soft delete off | blob DELETE per `user_shares.id`, **snapshot ids BEFORE PG delete** (cascade); needs new delete-scoped credential | **MUST** |
| 11 | Vercel `/s/:id` | none (generic HTML + image URL) | share id | edge cache 1y (api/s.ts:115) | optional purge | OK |
| 12 | **Arize Phoenix** (phoenix-pg, ns monitoring) | `user.id` on spans, conversation id, full user messages, replies, tool args/results | trace id (no delete-by-attribute) | env default 30d (VERIFIED env); existing project policy unconfirmed | `DELETE /v1/traces/{id}` after searching by user.id; Phoenix is ClusterIP-only | SHOULD erase, or rely on a confirmed 30d |
| 13 | LLM providers: Anthropic; Azure OpenAI/Foundry; OpenAI (st-support, chatwoot-bot); Fireworks | full prompts/turns | – | Anthropic 30d; Azure abuse monitoring on + Responses `store` 30d; OpenAI API 30d (INFERRED standard) | no per-user API | processor, age out, document as sub-processors |
| 14 | **Loki** | user_id, wallet, privy_did, username, **client IP on every st-api request line**; chatwoot-bot logs user **email** (chatwoot-bot.py:825) | free text | **7d**, enforced (loki-values.yaml:19,29-31) | age out (delete API possible) | OK (TTL 7d) |
| 15 | Tempo | IP, user_id, username, operator email | span attrs | 48h | none | OK (TTL) |
| 16 | Prometheus | none (verified live) | – | 45d | – | RETAIN |
| 17 | GlitchTip | FE user = UUID; `?wallet=` in URLs/breadcrumbs; BE `error!` fields | event | events 30d, **issues forever** | age out; per-issue delete; strip URL queries | OK / fix scrubbing |
| 18 | Azure App Insights | NOT LIVE (st#2144/fe#4730 unmerged); would get IP/user_id/username, 90d | – | 90d | Purge API (30d SLA) | fix before merge |
| 19 | **PostHog** | email, wallet, username, whitelist_note, deposit/withdraw tx sigs + counterparties, **unmasked session replay** | distinct_id = user UUID | 1y free / 7y paid | `POST /api/projects/{id}/persons/bulk_delete/` + `delete_events=true` + `delete_recordings=true`; key needs person:write | **MUST**, durable, AFTER emitters stopped |
| 20 | **Mixpanel** | same properties/events (no replay) | distinct_id = UUID | plan | GDPR API `POST /api/app/data-deletions/v3.0` + poll task (≤30d) | **MUST** (or drop Mixpanel) |
| 21 | **Chatwoot** (chatwoot-postgres + blob `chatwoot-uploads`) | contact identifier = UUID, name, email, wallet attr, transcripts, screenshots | contact.identifier = UUID (panel); Telegram/Discord/anon contacts not linkable | forever; backups 30d (lifecycle VERIFIED) | `DELETE /api/v1/accounts/{a}/contacts/{id}`, async cascade to conversations/messages/attachments/blobs; **422 while contact online → retry** | **MUST**, durable |
| 22 | **st-support DB** (support-postgres) | profiles, memory items (+embeddings), sessions with context_pack (wallets/balances), turns verbatim, precedent cases reused for other users, review items | user_identifier = UUID | forever; **no backups exist** (support-backups container missing, CronJob never succeeded) | no delete endpoint exists; add internal route (st-support owns schema) | **MUST** |
| 23 | Slack (chatwoot-bot/st-support handoff: name+email+message preview; ops paper-SOL: who+wallet) | PII in messages | – | workspace retention | incoming-webhook posts **cannot be deleted via API**; admin/manual or workspace retention | SHOULD (manual) |
| 24 | Team email (Google Workspace) + Resend | ticket previews, emails | – | Resend 30d; mailboxes forever | manual / Resend ages out | OK (Resend) / manual |
| 25 | Discord private ticket thread | user messages | thread id stored on the Chatwoot conversation | archived forever | `DELETE /channels/{thread}`; read thread id BEFORE Chatwoot delete | SHOULD (when linkable) |
| 26 | Linear (ops chat-issue filing) | userEmail/userId + verbatim quotes (chat-issue-linear.ts:99-104) | issue ids in ops `ChatIssue.filedIssueId` | forever | `issueUpdate` redaction (issue shared by many users) | SHOULD |
| 27 | **trenchers-ops DB** (EC2 ap-south-1) | ChatTurn (30d prune), ChatDaySummary + ChatIssueOccurrence (verbatim quotes, no TTL), DeskContact/Notes/Emails (email, wallet, notes), PaperSolRequest | userId (+env) | mixed; mostly forever | no endpoint; st-api→ops webhook path exists (paper_request.rs:115-118) → add `user.deleted` webhook + reconcile sweep | **MUST** |
| 28 | **Privy** | identity (DID, email/Google/X), embedded wallets, **user-owned per-bot server wallets** | DID | forever | `DELETE /v1/users/{did}`; wallets are soft-deleted/archived, and recovery is not guaranteed | **MUST, LAST step, only at zero funds** |
| 29 | Helius | none persisted (no webhooks; LaserStream filters are in-memory, reloaded from PG every ~60s) | – | vendor logs | drop wallets from PG sets (+ `wallets:control remove`) | N/A |
| 30 | X / twitterapi.io / Firecrawl | query logs only | – | vendor | – | N/A |
| 31 | Waitlist-v3 DB (separate Postgres) | email, referral graph, survey (twitter, UA) | email | forever | not reachable from st-api; erase-by-email runbook | SHOULD |
| 32 | Supabase platform backups / Cloudflare / Vercel logs | full rows (backups); IP/URL | – | backups ~7d (plan, INFERRED); Vercel logs 1d/30d | age out | OK (disclose) |

## Top hazards (ranked)

1. **Privy delete before the funds are zero means permanent loss.** Privy soft-deletes embedded wallets, and recovery is "not guaranteed". The user also owns per-bot server wallets (`owner:{user_id: did}`, st-signing/src/privy.rs:288-327). What happens to server wallets on owner deletion is undocumented. The preflight must cover the main, agents and every bot wallet, open positions and pending withdrawals, and Privy must be the LAST step.
2. **Ordering: several external erasures need identifiers that the PG cascade destroys.**
   - share-poster blob ids (`user_shares`, ON DELETE CASCADE)
   - the Chatwoot contact id → Discord thread id
   - Privy DID + wallet addresses (for Privy, Helius sets, and analytics distinct ids)

   The job must SNAPSHOT these into a deletion-job row before touching `users`.
3. **Recreation races.** A late gold award or referral commission re-adds the UUID to the public all-time leaderboard ZSETs. A deposit-poller or bot event after the vendor delete recreates the PostHog/Mixpanel person. Unexpired JWTs (24h access / 30d refresh) keep st-ws-server sessions alive, because it has no PG existence check (INFERRED). Stop the emitters, tombstone the user and revoke first, then purge, then re-verify.
4. **Durable no-TTL copies that nothing deletes today:**
   - Redis all-time leaderboards (public)
   - CH `wt.user_*`/`wt.subs`
   - `social-media-post` blobs (public, anonymous)
   - Chatwoot
   - the st-support DB (memory + embeddings + precedent cases re-used in other users' prompts)
   - the ops DB (verbatim quotes)
   - PostHog unmasked replays

   None of these has an existing delete API or helper. Each needs a new idempotent, retried step.
5. **Missing credentials and reachability:**
   - Blob: only the write-only Vercel SAS exists. st-api has no key for `trenchsharesgwc01`.
   - PostHog: the ops key is read-only. Mixpanel's GDPR token is tied to one person's account.
   - Phoenix is ClusterIP-only.
   - st-support has no delete route.
   - ops has no deletion endpoint.
   - Chatwoot needs the admin token.

   Plan the secrets and routes as part of the design.
6. **Vendor asynchrony.**
   - Chatwoot destroy is Sidekiq-async and refuses with 422 while the contact is online.
   - PostHog event deletion runs off-peak (often weekends).
   - Mixpanel can take up to 30 days.
   - Microsoft Purge has a 30-day SLA.

   The deletion job needs per-step status, retries and a "vendor-confirmed" state, not a single synchronous request.
7. **PII leakage through free text** means erasure can't be complete. Slack webhook posts (not API-deletable), team emails, and Linear bodies with quotes all need a documented manual or retention story.
8. **Side findings worth fixing regardless:**
   - The st-support DB has had NO backups for 27 days: container `support-backups` is missing and the CronJob has never succeeded. The `support-backups-30d` lifecycle rule was never created.
   - The legacy chatwoot-bot logs user emails (chatwoot-bot.py:825).
   - The client IP is on every st-api log line.
   - The PostHog replay is unmasked.
   - The ops DB copies EU-hosted PII to AWS ap-south-1.

## Suggested classification for the design

- **Synchronous in the request (fast, local):** tombstone the user, revoke sessions/refresh, stop bots, snapshot external identifiers.
- **Durable job steps, idempotent, retried, ordered:**
  1. funds preflight re-check
  2. Redis leaderboard/ledger purge
  3. share blobs
  4. CH `wt.user_*` DELETE
  5. Chatwoot contact (read the Discord thread first)
  6. st-support purge
  7. ops webhook
  8. Phoenix traces
  9. PostHog + Mixpanel (after FE `reset()` and server emitters are stopped)
  10. PG hard delete / pseudonymise
  11. Privy DELETE (last)
- **Age out, document in the privacy policy:** Loki 7d, Tempo 48h, GlitchTip events 30d, Redis short TTLs, Resend 30d, Vercel logs, Supabase backups, Chatwoot backups 30d, LLM provider 30d.
- **Retain:** public on-chain data in CH/pulse (unlinkable after the mapping is gone), Prometheus, ops AuditLog (security).

## Open questions

1. What happens to user-owned Privy SERVER wallets (bot wallets) when the owner user is deleted: orphaned, still signable via our key quorum, or archived? Test on staging before designing around it.
2. Do prod and staging share a Privy app? The secrets are SOPS-encrypted and unresolved. If they share one, one delete hits both envs.
3. What retention policy is attached to the Phoenix `st-ai-production` project? The env default of 30d may not apply to an existing project.
4. Are CH `wt.user_*`/`wt.subs` empty in prod? No read access.
5. Live Redis counts: members on the all-time leaderboards, `botcmd` span, and stale `walletfree:*` keys.
6. What is the PostHog plan (event/replay retention)? Is Mixpanel live in prod Vercel env, and do we keep it?
7. Hard vs soft delete of `users`: this decides whether referral rows survive (leaderboard re-add), whether the `get_by_id` existence checks block, and whether re-signup with the same email is allowed.
8. Does Linear keep description edit history, which would defeat redaction? What is Slack workspace retention?
9. Are there EBS snapshots of the ops EC2 volume, or Azure disk snapshots of the Redis PV?
10. Waitlist-v3: is erase-by-email in scope, given it's a separate consent?

---
