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
# B-part: Redis — user-linked key inventory for account deletion (TRE-3503)

Source: `/home/anand/TrenchersAI/st-wt-deldesign` @ origin/dev 49d07600f (all paths below relative to `crates/` unless noted), `/home/anand/TrenchersAI/trenchers-ops` @ ca56fc5. Read-only. Tags: **V** = VERIFIED in code/config, **I** = INFERRED.

## 0. Deployment facts that frame everything

- Prod Redis is ONE `redis:7-alpine` StatefulSet pod (`replicas: 1`), **AOF off, RDB `save "900 1"`** to an 8Gi PVC, `maxmemory 2000mb`, `noeviction` — `k8s/frankfurt/data/redis.yaml:6-15,23,87-95,146-149,229` (V). There's no prod replica (the staging `redis-seed-replica` is staging-only, `k8s/staging/apps/redis-seed-replica.yaml:1-35`) (V). I found no Velero/VolumeSnapshot backup of the Redis PVC in `k8s/frankfurt` (I: Azure-level disk snapshots not checked). **Consequence:** a `DEL`/`ZREM` leaves the on-disk `dump.rdb` at the next RDB rewrite (≤15 min after the change). Nothing else keeps a copy.
- The header comment says: "no durable money state lives here — that's in Postgres" (`redis.yaml:7-9`). That holds for user data too: **no Redis key is the system of record for any user fact.** Everything is cache, lease, rate window, dedup guard, ephemeral pub/sub, or a derived ranking.
- **No auth or session state lives in Redis.** JWTs are stateless HS256 (access 24h, refresh window 30d: `st-users/src/jwt.rs:15,17`). Every authenticated request re-loads the user row. `require_auth` → `session_admitted` → `user_repo.get_by_id` returns 401 when the row is missing (`st-api/src/middleware.rs:80-106,122-127`). `/auth/refresh` does the same (`st-api/src/routes/auth.rs:582-587`). So once the Postgres row is gone (or `get_by_id` filters it), **a still-valid JWT can't re-create any per-user Redis key through the REST API** (V). Exception: **st-ws-server has no Postgres, only Redis** (`st-common/src/ops_view.rs:6`). A deleted user's open socket, or a new handshake with an unexpired JWT, is not existence-checked there (I: ws-server code not read in depth). Nothing is persisted, but the socket can stay subscribed to `bots:events:{uuid}` and any wallet streams for up to 24h. There's **no per-user WS kick mechanism** (grep for kick/revoke/disconnect_user found only slow-client logic, V). The `ops_view:control` "drop sessions" pattern (`st-common/src/ops_view.rs:18-21`) is the template to copy.
- **st-ai** (Python) uses Redis for exactly one thing: the AI-chat sliding window `rl:user:{uuid}:ai_chat` (`st-ai/src/st_ai/api/limits.py:118`, EXPIRE window+1 at `:105`) (V).
- **trenchers-ops has no Redis client.** There's no redis dependency in `package.json`. `src/` only reads `redis_*` Prometheus metrics (`src/lib/infra-day.ts:709-715`), and `src/lib/alert-events.ts:5` says "in-process is enough; multi-instance would need Redis" (V).
- `st-cache` (`cache:{prefix}:{k}`) has **zero consumers** (no crate depends on it) (V). `st-users`, `st-support`, `st-privacy`, `st-signing` and `st-wallet-tracking` have no Redis usage (V).
- No Redis key is built from an **email, Privy DID, username or X handle**. A grep for `format!("...{email|did|handle|username...}")` came back empty (V). User linkage is always the **user UUID**, a **bot UUID**, or a **Solana wallet address**.

## 1. Key inventory (user-linked families only)

TTL "NONE" = durable. "Erase" = what a deletion job would have to do.

### 1a. Keyed by user UUID — exact key known

| Key pattern | Type | Content / user data | TTL | Writer → reader | Erase |
|---|---|---|---|---|---|
| `rl:user:{uuid}:{group}` (groups trade/read/export/paper_request/prepare_warm/fleet_stats), `rl:user:{uuid}:ai_chat` | ZSET of `{ts}:{rand}` | only the UUID in the key | window+1s: max **3601s** (export/paper_request) — `st-api/src/rate_limit.rs:66-88,170-172,204`; ai_chat `st-ai/.../limits.py:105,118` | st-api rate limiter, st-ai | age out |
| `rl:user:authuser:{uuid}:auth_attempt` | ZSET | UUID | 61s — `routes/auth.rs:634,673` | st-api `/auth/*` | age out |
| `swallet:nonce:{uuid}` | string | nonce | **300s** — `st-api/src/session_wallets.rs:144,147,184` | st-api | age out |
| `ai:live_confirm:{uuid}:{token}`, `ai:live_confirm_ix:{uuid}` (ZSET of tokens) | string / ZSET | mint time | **300s**, index re-EXPIREd 300s — `st-api/src/live_confirm.rs:64,98,102,808` | st-api live-trade confirm | age out |
| `ai:spawn_key:{uuid}:{key}` (also used by arena clone `arena-clone:{key}` — `routes/arena_clone.rs:210,321`) | string | bot_id replay | **300s** — `live_confirm.rs:76,109,448-449` | st-api | age out |
| `ai:mint_lock:{uuid}` | string lease | token | **30s** — `live_confirm.rs:82,117,551` | st-api | age out |
| `swap:intent:{uuid}:{intent}`, `swap:intent:lock:{uuid}:{intent}` | string (JSON intent: wallet, mint, amounts, blockhash) | wallet addr + trade params | **900s** (speculative 200s) — `st-api/src/client_signing.rs:1119,1133,1454,1460,1500-1506` | st-api client-signing | age out |
| `swap:idem:{[prep:]}{uuid}:{key}` | string state machine (replayed swap outcome) | trade outcome | **900s** — `st-api/src/swap_idempotency.rs:69,197,230` | st-api `/trade/swap` | age out |
| `rewards:v1:{uuid}` | string (JSON rewards summary) | reward balances | **60s** — `routes/rewards.rs:72,75,464`; DEL helper at `:967,:1080` | st-api | age out (or reuse DEL) |
| `alert:rl:{uuid}:{alert_type}` | string | none beyond key | **60s** — `st-api/src/alerts.rs:73,585,591`; `portfolio_snapshot.rs:43,641,647` | st-api alerts | age out |
| `trackers:balrefresh:{uuid}` | string guard | — | **45s / 300s** (laserstream) — `routes/trackers.rs:102-103,153` | st-api | age out |
| `trackers:transfers:{uuid}` | string (JSON transfers of the user's tracked wallets) | tracked wallet addrs, amounts | **60s** — `trackers.rs:285,423` | st-api | age out |
| `trackers:monitor:{uuid}`, `:fresh`, `:backfilled` | string (JSON Monitor cards; may include user-assigned wallet labels = free text, I) | tracked wallets, positions | **300s / 45s / 3600s** — `trackers.rs:562-581` | st-api | age out |
| `trackers:scan:{uuid}:{wallet}`, `trackers:scancore:{uuid}:{wallet}`, `trackers:scan:balance:{uuid}:{wallet}` | string JSON | wallet scan | **300s / 30s / 60s** — `trackers.rs:796-806,1237,1359,1532` | st-api | age out |
| `tracker:bf:{uuid}:{wallet}` | string one-shot guard | UUID+wallet in key | **6h** — `st-api/src/wallet_tracker.rs:2066-2074`; DEL helper `release_backfill_guard` `:2021-2031` | st-api | age out (≤6h) |
| `tracker:wspub:{wallet}:{sig}:{uuid}` | string dedup | — | **120s** — `wallet_tracker.rs:598,1991` | st-api | age out |
| `wt:recon:user:{day}:{uuid}`, `wt:prewarm:user:{day}:{uuid}` | counter | — | **172800s (2d)** — `st-api/src/wallet_ledger/reconcile.rs:1477-1489,1525-1535` | st-api wallet ledger | age out (≤2d) |
| **`walletfree:{uuid}`, `walletinflight:{uuid}` (HASH `reservation_id→state:amount`), `walletseq:{uuid}`, `walletfloor:{uuid}` (HASH `bot_id→lamports`)** | string/hash | balance, reservations, bot ids | **NONE** — `st-sniper/src/wallet_ledger.rs:1307-1320`; the only DEL is test cleanup `:2844-2853` | st-sniper engine inside st-botd (`bot_engine.rs:3400`) | **DEL 4 exact keys** after bots are stopped. **Prod probably has none:** the backend defaults to InMemory (`st-sniper/src/wallet_ledger_bootguard.rs:67-71`), and the prod `trenchers-secrets` has no `WALLET_LEDGER_BACKEND` key (V, key-name listing 2026-09-12). Stale keys from earlier experiments are possible (I). |

### 1b. User UUID as a MEMBER inside a shared structure (needs ZREM/SREM, not DEL)

| Key | Type | Member | TTL / self-cleaning | Erase |
|---|---|---|---|---|
| **`leaderboard:alltime`, `leaderboard:manual:alltime`, `leaderboard:bots:alltime`** | ZSET, score = gold×10^10 | user UUID | **NONE — "Never expires"** — `st-gamification/src/leaderboard.rs:93,209` | **MUST ZREM** from all 3 |
| `leaderboard:{,manual:,bots:}daily:{YYYY-MM-DD}` | ZSET | UUID | EXPIRE **2d**, refreshed on every write — `leaderboard.rs:87,201` | ZREM (today + yesterday) or let age out |
| `leaderboard:{,manual:,bots:}weekly:{GGGG-Www}` | ZSET | UUID | **14d** — `:88-90,204` | ZREM current + 2 prior weeks |
| `leaderboard:{,manual:,bots:}monthly:{YYYY-MM}` | ZSET | UUID | **62d** — `:92,207` | ZREM current + 2 prior months |
| `swap:intent:open` | ZSET, score = blockhash expiry | `{uuid}:{intent_id}` | no key TTL. Members are swept by `close_open_intent`/sweeper (`client_signing.rs:1466-1471,1521-1526,1646-1656,1776-1784`), so they self-drain in minutes | age out |
| `portfolio:active` | ZSET, score = expiry | UUID | no key TTL; members pruned by `ZREMRANGEBYSCORE` every ticker pass, **90s** logical — `st-api/src/portfolio_pnl.rs:90,93,205,228` | age out |
| `portfolio:pnl:dirty` | SET | UUID | no TTL; `SPOP`-drained every 2s tick by the leader (`portfolio_pnl.rs:130,1120,1239-1247`). Lingers only if the leader is down | age out (optional SREM) |

The leaderboard is **public and unauthenticated**. `/leaderboard/{period}` sits in the public router (`st-api/src/router.rs:173-175`), and `get_top_on` returns raw `user_id` UUIDs with gold (`leaderboard.rs:219-256`, `routes/gamification.rs:291-302`). `attach_point_split` only enriches from Postgres and **doesn't filter out UUIDs whose user row is gone** (`routes/gamification.rs:46-64`) (V). So without an explicit ZREM, a deleted account keeps a permanent public rank slot (an orphan UUID with a score) on the all-time boards.

### 1c. Keyed by bot UUID (owner linkage via Postgres only)

| Key | Content | TTL | Erase |
|---|---|---|---|
| `botd:watching:{bot_id}`, `botd:watching_doc:{bot_id}` | watch candidates (mints), buys-paused state | **15s** (`st-common/src/bot_channels.rs:253,275,490`); DEL'd when emptied (`st-botd/src/status.rs:300-330`) | age out once the bot is stopped |
| `botd:status:{region}` | `running_bot_ids`, `buys_paused` map (`bot_channels.rs:432-453`) | **120s**, rewritten every 2s (`:487`) | self-heals when the bot stops |
| `coord:adm:{mint}` | ZSET members `{bot_id}|sol|priority` | sliding-window PEXPIRE (`st-sniper/src/coordinator.rs:326,344`) | age out |
| **`botcmd:{region}` (Redis STREAM)** | `ControlCommand` JSON: **user_id**, bot_id, action, mint, delta_lamports, size override, client_attempt_id (`bot_channels.rs:285-363`) | **no TTL; `XADD MAXLEN ~ 10000`** (`st-api/src/botd_control.rs:52,708-712,827-831`); consumer group `XREADGROUP`/`XACK` (`st-botd/src/control.rs:12,610`) | ages out by **volume, not time** (the last ~10k lifecycle commands). SHOULD: either accept it, or `XRANGE` + `XDEL` the entries whose payload carries the user_id (≤10k entries, cheap). The deletion flow's own `stop` commands will carry the user_id too |

### 1d. Keyed by wallet address (could be the user's own Privy/funding wallet)

These are caches of **public on-chain data**. A wallet address is personal data only through the account link, which lives in Postgres.

| Key | Content | TTL |
|---|---|---|
| `chain:sol:{wallet}`, `chain:spl:{wallet}`, `chain:spl:gen:{wallet}` | balances / token accounts | 15s/30s logical ×4 physical = **60s/120s**, gen 240s (`st-api/src/wallet_chain_cache.rs:58,64,69,72-93,188,1191`). Helper: `invalidate(redis, wallet, durable)` `:1214` / `invalidate_spl` `:1178` |
| `wallets:solbal:{wallet}` | lamports | **10s** (`routes/wallets.rs:275,302`) |
| `rl:user:addr:{wallet}:read` | rate window | 61s (`routes/wallets.rs:311`) |
| `portfolio:swaphist:{wallet}` / `portfolio:transfers[:v2]:{wallet}` | swap / transfer history pages | 90s×3=**270s** / 60s×3=**180s** (`routes/portfolio.rs:583,594,692,4015,4064-4065`) |
| `trackers:transfersw:{addr}`, `trackers:scanw:{addr}`, `trackers:scanwcore:{addr}` | wallet scans | 60s / 300s / 30s (`trackers.rs:520,822,1397`) |
| `tracker:balrefresh:wallet:{wallet}` | 30s debounce | `wallet_tracker.rs:1590-1591` |
| `wt:recon:lock:{wallet}` | lock | 900s (`reconcile.rs:1342,1388`) |
| `wt:warm:{wallet}` | cooldown | 300s default (`reconcile.rs:159,1548`) |
| `ai:market:walletwarm:{wallet}` | guard | 300s (`routes/internal_ai.rs:3200,3209`) |
| `wallet:created:{creator}` | ZSET of mints the wallet launched | **30d** (`providers/pumpportal_subs.rs:674-679`; `st-indexer/src/fanout/wallet_index.rs:109-116`). Public on-chain creator data, platform-wide, not account data → RETAIN |

### 1e. Pub/sub channels carrying user ids / wallets (no retention)

Redis pub/sub keeps nothing: a message not delivered to a live subscriber is dropped. Nothing to erase, but these are the paths to stop publishing for a deleted user:

- `bots:events` (aggregate), `bots:events:{uuid}` (per-user), `bots:events:critical` — full `TradingEvent` JSON with user_id/bot_id/wallet (`bot_channels.rs:41,68,93,205`; producer `st-botd/src/events.rs:452-502`). Stops once the user's bots stop.
- `grpc:wallet:{wallet}`, `grpc:botwallet:{pubkey}`, `grpc:account:{pubkey}` — indexer → st-api/copytrade (`st-bus/src/events.rs:227-230`, `fanout.rs:332`).
- `wallets:control` — `{"action":"add|remove","wallet":…}` to st-indexerd (`st-api/src/wallet_tracker.rs:67,640-655`; `st-copytrade/src/engine.rs:45,121`; consumer `st-indexer/src/bin/st-indexerd.rs:11534`). **The indexer's tracked, own and bot wallet sets are IN-MEMORY and reseeded from Postgres every ~60s** (`st-indexerd.rs:9737-9770`; `wallet_tracker.rs:660`) (V). Deleting the Postgres rows (tracked_wallets / privy_wallets / bot_wallets / copy_targets) removes the wallets from the LaserStream filter within about 60s. An explicit `remove` publish makes it immediate.
- `x:events` (public tweet text per handle), `x:control` (`{action, handle_id}`) — `st-api/src/xtracker.rs:36,38,128-145`. `x:top_subscriptions` is an aggregate of handles with counts, no user ids, 60s (`routes/x.rs:45,618-637`).

### 1f. Not user data (checked and excluded)

Token and market state: `registry:*`, `tokens:*`, `pumpswap:*`, `meteora:*`, `dbc:*`, `hs:*`, `price:*`, `fee:*`, `supply:*`, `das:*`, `security:full:*`, `kols:leaderboard:*` / `kols:pnl:day:*` (public KOL data from kolscan), `heal:*`, `backfill:*`. Plus leader locks (`indexer:leader`, `walletstream:leader`, `portfolio:pnl:leader`, `xtracker:leader`, `deposit:ledger:leader`, `kolscan:warm:leader`) and `ops_view:enabled`/`ops_view:control` (a global flag mirror, `st-common/src/ops_view.rs:22-33`).

## 2. Durable keys that would keep a deleted user's id forever

1. **`leaderboard:alltime`, `leaderboard:manual:alltime`, `leaderboard:bots:alltime`**: no TTL, publicly served, no removal code anywhere (`grep ZREM` in st-gamification and st-api finds none for leaderboards) (V). **This is the one real MUST in Redis.**
2. The periodic leaderboards (daily/weekly/monthly) do expire, but only 2d/14d/62d **after the last write to that period** (the TTL is re-applied on every ZINCRBY). A user deleted mid-month stays on that month's public board for up to ~3 months.
3. `walletfree/walletinflight/walletseq/walletfloor:{uuid}`: durable, but most likely unused in prod (InMemory backend). DEL them defensively.
4. `botcmd:{region}` stream: no TTL. Bounded at ~10k entries, so the user_id disappears once enough later commands arrive.
5. `swap:intent:open`, `portfolio:active`, `portfolio:pnl:dirty` have no key TTL but self-drain within seconds to minutes.

Everything else carries a TTL of **≤ 6h**, except the wt budget counters (2d) and `wallet:created` (30d, public chain data).

## 3. Erase mechanics

- **Exact-key DEL is enough** for every per-user key in §1a. It isn't needed for correctness, though: all of them except the 4 sniper ledger keys expire within 6h (2d for wt counters), and REST can't re-create them after the Postgres row is gone. Recommendation: **don't SCAN `*{uuid}*`**. Prod has ~668MB+ of mostly registry keys (`redis.yaml:144-146`), so a full-keyspace SCAN MATCH is O(keyspace) for no benefit.
- **ZREM with computed key names** for the leaderboard: 3 boards × (alltime + daily today/yesterday/day-before + weekly cur/-1/-2 + monthly cur/-1/-2) ≈ 30 `ZREM leaderboard:… {uuid}` in one pipeline. ZREM on a missing key is a no-op, so it's idempotent and safe to retry. Key-name logic is in `Period::redis_key_for` (`leaderboard.rs:84-95`), which should be made `pub` (or get a new `LeaderboardEngine::purge_user(uuid)`) so the formats can't drift.
- **Order dependency / re-population:** ZINCRBY re-adds the UUID on any later gold award. Sources are the user's own manual trades and bot trades (`st-gamification/src/points.rs:259,340,387`) and **referral commissions to the user as referrer** (`st-gamification/src/referral.rs:328,348`, where `c.referrer_id` is resolved from the Postgres referral chain). So the Redis purge has to run **after** bots are stopped and after the referral linkage is removed or guarded. Otherwise a referee's next trade writes the deleted referrer back onto the boards (I: depends on whether deletion hard-deletes or soft-deletes the referral rows).
- **Durable/retried step?** Redis writes are best-effort everywhere in this codebase, and the leaderboard ZREM is idempotent. Put it in the durable deletion job (outbox/retry) rather than inline in the HTTP handler: a Redis blip would otherwise leave the public all-time rank in place with nothing to retry it. The same step should DEL the 4 sniper ledger keys and optionally `XDEL` the user's `botcmd` entries.
- **Existing helpers to reuse:** `wallet_chain_cache::invalidate(redis, wallet, durable)` (`wallet_chain_cache.rs:1214`), `rewards` cache DEL (`routes/rewards.rs:967`), `release_backfill_guard` (`wallet_tracker.rs:2021`), `close_open_intent` (`client_signing.rs:1646`), and `WalletTracker::publish_control("remove", wallet)` (`wallet_tracker.rs:640`) plus its copytrade twin. **There's no per-user Redis purge helper today** (V: the full DEL/ZREM/SREM call-site list is in §5).
- **Disk:** after the purge, the next RDB save (≤15 min) rewrites `dump.rdb` without the data. No AOF and no replica (§0).

## 4. Verdicts

| Family | Verdict |
|---|---|
| All-time leaderboards (3 ZSETs) | **MUST erase** (ZREM). Public, durable, keyed by account id |
| Periodic leaderboards | **SHOULD erase** (ZREM). Public, survives up to ~3 months |
| Sniper wallet ledger (4 keys/user) | **SHOULD erase** (DEL). Durable, likely empty in prod |
| `botcmd:{region}` stream entries | **SHOULD pseudonymise/XDEL, or accept volume-based ageing** (document it) |
| Everything in §1a other than the ledger, plus §1b self-draining sets | **OK to age out**: TTL ≤6h (wt counters 2d), not recreatable once the Postgres row is gone |
| Wallet-keyed caches (§1d) | **OK to age out** (≤15 min, except 30d `wallet:created` = public chain data → RETAIN) |
| Pub/sub channels | Nothing stored. Stop producers: stop bots, remove tracked/copy/own wallets from Postgres (indexer reseeds in 60s) or publish `wallets:control remove` |
| ws-server live sockets | Not storage, but a gap: no existence check and no per-user kick. Model a kick on `ops_view:control` |

## 5. Appendix: every DEL/ZREM/SREM call site in st-api (proves there is no user purge)

`kol_scan_warmer.rs:181`, `das_verdict.rs:170`, `wallet_chain_cache.rs:1195,1266-1267`, `live_confirm.rs:347,468,520,737,796`, `wallet_tracker.rs:2030`, `client_signing.rs:1606,1648,1777`, `wallet_ledger/reconcile.rs:1408`, `providers/pumpportal_subs.rs:1032-1033`, `routes/rewards.rs:967,1080`. Plus `st-botd/src/status.rs:302,327-328` (watching keys) and `st-sniper/src/wallet_ledger.rs:2852` (test only).

## 6. Not verified live

A read-only `kubectl exec redis-cli` for aggregate counts (ZCARD of the all-time boards, XLEN of `botcmd:us-east`, EXISTS on `walletfree:*`) was **denied by the permission classifier** (production reads). Live cardinalities and how many days the 10k-entry `botcmd` window spans are therefore unknown. Also not verified: the Azure-level disk-snapshot policy on the Redis PVC.

---
# B (part) — ClickHouse, Blob/object storage, AI stack: user data outside Postgres

Scope: sections 2 (ClickHouse), 3 (Blob / Vercel share fn), 4 (AI stack) of researcher B's brief.
Sources: backend `/home/anand/TrenchersAI/st-wt-deldesign` @ origin/dev 49d07600f; FE `/home/anand/TrenchersAI/fe-wt-deldesign` @ ca4cb0ce; live read-only checks via `az` (management plane), `kubectl get` (admin context, read-only), Prometheus (ops MCP). No personal rows read.
Legend: **VERIFIED** = read in code/manifest or observed live; **INFERRED** = reasoned, not observed.

---

## 2. ClickHouse

### 2.1 Where the DDL lives
`migrations/clickhouse/*.sql` (0001..0055), boot-applied by st-indexerd (`crates/st-indexer/src/persistence/clickhouse.rs`). Prod server `clickhouse/clickhouse-server:24.8.14.39` (VERIFIED live pod image; `k8s/frankfurt/data/clickhouse.yaml:1397`).

### 2.2 Databases and what they hold

**`pulse.*` — public on-chain firehose, keyed by mint/slot/wallet. No user_id anywhere.** (VERIFIED: `grep` of every CH migration for `user_id|bot_id|email|handle|privy|session` columns hits only the `wt` database — see 2.3.)
- `pulse.trades` (`0001_init.sql:38-106`): `trader`, `creator` base58 wallets per swap, `idx_trader` bloom. Hot 60 d then `TO VOLUME 'cold'` (Azure Blob `trenchchcold/ch-cold`), i.e. kept forever (`0040_trades_hot_ttl.sql:40,53`; `0006_tiered_storage.sql:28-35`).
- `pulse.transfers` (30 d → cold), `pulse.wallet_transfers` (`owner`; 90 d → cold, `0044_wallet_transfers_cold.sql:119-124`), `pulse.holder_book` (2 h TTL), `pulse.holder_state` (`owner`), `pulse.holder_snapshots` (180 d → cold), `pulse.wallet_links` (wallet→first funder, **no TTL**, `0004_transfers_snapshots_links.sql:88-94`), `pulse.trader_pnl_daily` (`ORDER BY (mint, trader, day)`, 90 d DELETE, `0019_trader_pnl_rollup.sql:64-81`), `pulse.fee_claims` (claimer-keyed, `0052`), `pulse.creates` (creator).
- These contain a user's embedded/bot wallet **only because that wallet transacted on-chain** — the same row would exist for any Solana wallet. Nothing in CH marks a trade as "made through Trenchers" (no platform/fee-account/user column in `pulse.trades`, `0001_init.sql:40-67`). Once the Postgres mapping (user → wallet address) is gone, these rows are not linkable to the person by us.

**`wt.*` — wallet-tracking store** (`0026_wallet_tracking.sql`, `0041`, `0050`).
- Wallet-keyed, no user id: `wt.fills` (`ORDER BY (wallet, chain, slot, signature, leg_index)`, :214-290), `wt.flows` (:394-427), `wt.watch` (wallet arming state, `watchers` count, :1176-1202), `wt.shed` (:1304-1331), `wt.holdings` (:1527-1553), `wt.wallet_coverage` (`0041:145`, "Wallet-keyed and NOT user-keyed on purpose"), `wt.token_identity`, `wt.mint_mark`, `wt.token_dim`. All derived from public chain data. Written live by st-indexerd wt lane (gated `WT_LIVE_FILLS`, opt-in, `crates/st-indexer/src/wt_lane.rs:144-157`) and by st-api's one-time RPC reconcile (`crates/st-api/src/wallet_ledger/ch.rs:279`, default ON `wallet_ledger/mod.rs:57-65`).
- **User-keyed (the only CH tables with our `user_id`)**:
  | table | key | engine | notes |
  |---|---|---|---|
  | `wt.user_feed` | `ORDER BY (user_id, rslot, wallet, chain, signature, leg_index)` | ReplacingMergeTree(ver), `PARTITION BY intDiv(slot,216000)` | `0026:557-628`; full copy of each tracked-wallet fill per watching user |
  | `wt.user_wallet_position` | `(user_id, wallet, chain, mint, month)` | AggregatingMergeTree, monthly partitions | `0026:693-746`; fed by `wt.user_wallet_position_mv` (:887) |
  | `wt.user_daily` | `(user_id, wallet, chain, day)` | AggregatingMergeTree | `0026:791-827`; fed by `wt.user_daily_mv` (:960) |
  | `wt.subs` | `(user_id, wallet, chain, era)`, also `tracker_id UUID` | ReplacingMergeTree(rev), unpartitioned | `0026:1070-1100`; who tracks which wallet, subscribe/unsubscribe slots and timestamps |
  `wallet` here is the **tracked** wallet (usually a third party / KOL), not necessarily the user's own; the personal-data element is `user_id` + "this user watched this wallet from T1 to T2".
- **No TTL, no storage_policy** on any `wt` table, by design: "NO TTL AND NO storage_policy AT CREATE … Retention is a LATER manual migration … MOVE, never DELETE" (`0026:22-27`). So anything written there is kept forever on the hot SSD.
- **Are the user-keyed tables populated?** No code path inserts into `wt.user_feed` or `wt.subs` (VERIFIED: the only `wt.*` inserts are `wt.fills`, `wt.shed`, `wt.wallet_coverage`, `wt.token_identity` — `crates/st-wallet-tracking/src/sink.rs:356,411,465`, `crates/st-api/src/wallet_ledger/ch.rs:279,471,752`, `crates/st-indexer/src/identity_ch.rs:270`). `wallet_ledger/mod.rs:36-40` says outright: "No `wt.user_feed` write." The tables are provisioned by default (`WT_SCHEMA` is opt-out, "absent means ON", `crates/st-wallet-tracking/src/lib.rs:100-124`), so they **exist but are empty** (INFERRED: I could not run `SELECT count()` against prod). A future writer would start filling user-id rows with no TTL.

### 2.3 Existing delete paths in code
Only day-scoped rebuild deletes on rollups: `ALTER TABLE pulse.mint_daily DELETE WHERE day = … SETTINGS mutations_sync = 1` (`crates/st-indexer/src/mint_daily_backfill.rs:419-420,450-451`) and the same for `pulse.trader_pnl_daily` (`trader_pnl_backfill.rs:347-348,378-379`). No per-user/per-wallet delete anywhere; no lightweight DELETE; the house rule is "never ALTER..UPDATE on a hot path" (`0026:12-15`). VERIFIED.

### 2.4 How erasure would work, and what it costs
- **Lightweight `DELETE FROM wt.x WHERE user_id = …`** (GA in 24.8): writes a `_row_exists` mask; the rows vanish from reads right away but are **physically removed only at the next merge** ("rows are actually only removed later by subsequent merges" — https://clickhouse.com/docs/sql-reference/statements/delete). It is still a mutation, so it goes through the sequential mutation queue and touches every part the WHERE clause matches. Because `user_id` leads the sort key on all four tables, the match is a primary-key range. With `user_feed`'s slot partitioning, though, one user's rows sit in every slot-bucket partition, so the mutation touches one or more parts in each partition. `user_wallet_position`/`user_daily` span every month partition.
- **`ALTER TABLE … DELETE`**: "may consume significant resources as it recreates all affected parts" (same doc). This is the heavy path the cluster has been burned by (parts-bomb history, `0026:12-15`). Fine for a handful of deletions a month at current volume. Do not run it per request.
- **Projections**: lightweight DELETE is refused by default on tables with projections (`lightweight_mutation_projection_mode`). None of the `wt.user_*` tables has projections. `pulse.trades` and `pulse.creates` do (`0036`, `0037`), so any delete there needs that setting. That is irrelevant if pulse is RETAINed.
- **AggregatingMergeTree partials have no retraction** (`0026:776-790`). Deleting a user's rows is fine because the whole `(user_id, …)` key goes. But `wt.user_feed`'s MVs fire only on INSERT, so deleting from `user_feed` does **not** cascade to `user_wallet_position`/`user_daily`. Each table needs its own DELETE (INFERRED from standard MV semantics plus `0026:541-556`).
- **Durability**: the delete must be a durable, retried job step, because CH is a single replica that restarts and gets drained (see apparm/PDB notes in `clickhouse-backup-restore.md` §2), and a mutation can be killed mid-queue. It is idempotent (delete-by-key), so a retry is safe.
- **Cold tier**: parts on the `cold` volume (Azure Blob `ch-cold`) sit under `prefer_not_to_merge` (`k8s/frankfurt/data/clickhouse.yaml:169`), so a lightweight-deleted row in a cold part may **never** be physically purged (INFERRED). That only affects `pulse.*`, because `wt.*` has no storage policy.
- **Backups**: the repo manifest has an Altinity `clickhouse-backup` sidecar writing to `trenchchcold/ch-backups` with `BACKUPS_TO_KEEP_REMOTE=180` (~7.5 d of hourly cycles) (`clickhouse.yaml:1565,1677-1680`; `docs/architecture/clickhouse-backup-restore.md` §2). **It is NOT running in prod**, VERIFIED three ways: the live `clickhouse-0` pod has one container, `clickhouse` (kubectl); there is no `endpoint="backup-metrics"` scrape target (Prometheus `up{service="clickhouse"}` returns only `metrics`); and the `trenchchcold` account holds only the `ch-cold` container (`az storage container list`). So today no CH backup keeps a deleted user's rows. When backups do ship, deleted rows survive up to ~7.5 d in them, which is the normal GDPR backup carve-out as long as it is documented.
- **system tables**: `query_log` TTL is 7 d (`clickhouse.yaml:100`). It holds query text, and a per-user read carries the user_id/wallet literals (INFERRED), so it ages out.

### 2.5 Other CH instances
Staging (and the `testing` tenants that read ft-probe CH read-only) are separate clusters with separate (staging) accounts. A prod account deletion does not reach them, and they don't hold prod users. The `testing` tenants' login allow-list is seeded from **staging** accounts (memory: tenant-login-allowlist), which is a staging-account concern, not prod.

### 2.6 Verdicts
| store | verdict |
|---|---|
| `wt.user_feed`, `wt.user_wallet_position`, `wt.user_daily`, `wt.subs` | **MUST erase** (user_id-keyed, no TTL). They're empty today, but the delete job should issue the 4 lightweight DELETEs anyway (they're cheap no-ops on empty tables) so a future writer can't silently start retaining. |
| `wt.fills/flows/holdings/watch/shed/wallet_coverage/token_*` | **RETAIN.** Public chain data keyed by wallet with no user identifier; can't be linked once PG mappings are erased. Document the reasoning. |
| `pulse.*` (trades, transfers, holders, wallet_links, trader_pnl_daily, fee_claims…) | **RETAIN.** Same reasoning; also infeasible, since cold-tier parts can't be reliably purged and deleting a wallet from the market-wide ledger would corrupt candles/holders for every other user. |
| `system.query_log` | **Age out** (7 d). |
| CH backups | N/A today (not deployed); when deployed, age out ≤7.5 d. |

---

## 3. Blob / object storage

### 3.1 Inventory (VERIFIED via `az storage account list/container list`, subscription "Azure subscription 1", rg `franktrench-production`)
| account | container | public? | contents | user data? |
|---|---|---|---|---|
| `trenchsharesgwc01` | `social-media-post` | **blob (anonymous read)** | Profit-share poster PNG/JPEGs | **YES** |
| `trenchsharesgwc01` | `chatwoot-uploads` | private | Chatwoot attachments/avatars (`k8s/frankfurt/chatwoot/chatwoot.yaml:26-27`) | YES (support scope) |
| `trenchsharesgwc01` | `chatwoot-backups` | private | nightly Chatwoot pg_dump (`chatwoot-backup.yaml:75-78`); lifecycle rule `chatwoot-backups-30d` VERIFIED live | YES (support scope; 30 d) |
| `trenchsharesgwc01` | `modal-media` | blob | ops-uploaded feature-update media (`trenchers-ops/src/app/api/modal/upload/route.ts:173`) | no |
| `trenchsharesgwc01` | `trench-data`, `x-attention` | private | tren.ch competitor census / X-attention archive (`trenchers-ops/src/lib/trench-*.ts`, `xattention-worker.ts:34`) | no (third-party public data) |
| `trenchersimg` | `token-images`, `token-images-testing` | blob | token logos keyed `{mint}.webp` (`crates/st-indexer/src/image_push.rs:459`; `k8s/frankfurt/apps/st-indexerd.yaml:384`) | no |
| `trenchchcold` | `ch-cold` | private | ClickHouse cold parts (`clickhouse.yaml:145-149`) | only pulse.* public chain data |
| `flowlogtrenchgwc01` | `insights-logs-flowlogflowevent` | private | VNet flow logs (IPs; mostly Cloudflare edge because origin is CF-locked); lifecycle 7 d VERIFIED | marginal; age out 7 d |

- **The `support-backups` container does NOT exist** even though `k8s/frankfurt/chatwoot/support-backup.yaml:72-75` uploads there nightly, and its planned `support-backups-30d` lifecycle rule is absent (VERIFIED). So either the CronJob isn't applied or it's failing. I'm flagging it for the support researcher.
- **Soft delete, container soft delete and versioning are OFF on all four accounts** (VERIFIED `blob-service-properties show`). A blob delete is therefore immediate and permanent, with no hidden retained copy.
- No user avatar or other user-upload feature exists in the product (VERIFIED: no upload route in st-api or FE besides the share poster; `avatar_url` columns are X/KOL profile URLs, `migrations/20260702000007_x_tracker.sql:29`, `20260702000005_kol_wallets.sql:16`). Vercel Blob is not used (`api-share.ts:3` and `api/s.ts:7` comments saying "Vercel Blob" are stale; the code uses Azure).

### 3.2 Profit-share posters (the one product-owned user blob)
- **Upload**: FE `POST /api/share/pnl` (Vercel fn, `fe-wt-deldesign/api/share/pnl.ts`). It generates `id = randomUUID().replace(/-/g,"")` (:119) and calls st-api `POST /share/record {share_id, trade_id}` with the user's JWT (:127-135), which binds the id to the user. It then PUTs the image to `social-media-post/{id}` using a container **write-only (create+write) SAS**, `SHARE_UPLOAD_SAS_URL` (:25-26, :184-205), with `cache-control: public, max-age=31536000, immutable` (:202).
- **Blob name contains no user id.** Name = share id = `/s/{id}` path (`pnl.ts:21`, `api/s.ts:9-11`). The **only** link from user → blobs is Postgres `user_shares.id` (`migrations/20260801000010_user_shares.sql`: `id TEXT PRIMARY KEY -- 32-hex share id = blob name = /s/{id}`, `user_id … REFERENCES users(id) ON DELETE CASCADE`). On the degraded path (`/share/record` 404/405/5xx → fallback `/me` check, `pnl.ts:136-147`) a blob gets uploaded **with no `user_shares` row at all**, and that blob can't be attributed to anyone afterwards.
- **Poster content** (personal data): the profile label, display name or `@username` (`src/lib/profit-share-poster.ts:95-113,179-214`, fed from `getMe()` in `src/components/profit-share-dialog.tsx:168-179`), plus the user-set agent name (`profit-share-poster.ts:413`) and PnL figures. It's publicly readable by anyone with the URL, and the URL is posted on X.
- **`/s/:id` page** (`api/s.ts`): stateless. It HEADs the blob (:72-77) and returns generic OG HTML with `Cache-Control: public, max-age=3600, s-maxage=31536000, immutable` (:115). After the blob is deleted, the Vercel edge keeps serving the cached HTML for up to a year. The HTML carries no PII, only the image URL. The image itself 404s from Azure, but **X/Twitter's card cache** (pbs.twimg.com copy) and the user's own tweet are outside our control.
- **Share watcher** (`crates/st-api/src/share_watcher.rs:1-40, 509-530`) HEADs blobs anonymously and stores `tweet_id`, `tweet_author_id`, `tweet_author_handle` in `user_shares`. That's Postgres, covered by another researcher, but it matters for ordering below.
- **Deletion mechanism**: `DELETE https://trenchsharesgwc01.blob.core.windows.net/social-media-post/{id}` for every `user_shares.id` of the user. It needs a credential with delete permission: the FE SAS is write-only, and st-api holds no key for this account. `AZURE_BLOB_KEY` in `trenchers-secrets` is the `trenchchcold` key used by ClickHouse (`clickhouse.yaml:148-149,1432-1442`). So a new narrowly-scoped secret is needed, e.g. a container SAS with `d` permission only, or a managed identity with Storage Blob Data Contributor on that container. Optionally follow with a Vercel cache purge of `/s/{id}`.
- **Ordering hazard**: `user_shares` has `ON DELETE CASCADE` from `users`. If the users row (or a PG erase step) runs **before** the blob step, the share ids are lost and the blobs are orphaned forever (public, unattributable, no lifecycle rule on the container, no soft delete). The blob-delete step has to snapshot the share ids first and run as a durable, retried job keyed on those ids.
- Verdict: **MUST erase** (public image with username + PnL).

---

## 4. AI stack (st-ai)

### 4.1 st-ai persistence beyond Postgres (VERIFIED)
- Python FastAPI service `crates/st-ai/src/st_ai`, prod Deployment `k8s/frankfurt/apps/st-ai.yaml` (single replica, `envFrom: trenchers-secrets`).
- **Redis**: only the per-user sliding-window rate limit `rl:user:{user_id}:ai_chat` (ZSET, `EXPIRE window+1`), `api/limits.py:93-119`. Ages out; covered by the Redis section.
- **No vector store / embeddings / pgvector** in st-ai (grep: no hits in `crates/st-ai/src` or `migrations/*.sql`). No local disk writes (no `open()`/tempfile). The only in-process cache is `lru_cache` on settings (`settings.py:187`). `training/`, `evals/`, `scoring/` hold READMEs only, and no prod transcripts are checked in.
- Conversations, messages, sessions, summaries, `user_ai_memory`, `ai_interactions`, drafts all live in Supabase Postgres (`db/*.py`; migrations `20260606000001_ai_conversations.sql`, `20260606000002_user_ai_memory.sql`, `20260428000004_ai_drafts.sql`, `20260821000001_per_bot_chat_history_expand.sql`). Another researcher covers them.
- **Logs**: user_id appears in a few st-ai log lines (`api/limits.py:374,381`). No prompt/message content is logged (grep). That's the Loki section.
- **Sentry/GlitchTip**: `send_default_pii=False`, scrubber on, but `scope.set_user({"id": user_id})` (`obs/sentry.py:21-23,116-126,143-156`). That's the observability section.

### 4.2 Arize Phoenix (self-hosted) — holds full chat transcripts
- Deployment `k8s/frankfurt/monitoring/phoenix.yaml` (`arizephoenix/phoenix:19.18.0`, VERIFIED live). ClusterIP only, no public DNS (:6-11, :183-184). Auth on. Backing store is a dedicated Postgres StatefulSet `phoenix-pg` (5 Gi, `monitoring` ns, `phoenix-pg.yaml`) with **no backup job** (none found in the repo).
- **Retention**: `PHOENIX_DEFAULT_RETENTION_POLICY_DAYS=30` (manifest :121-122; VERIFIED in the live Deployment env). Phoenix docs: the variable sets the default policy "that applies to all projects", but it "won't affect existing project-specific policies"; purge runs on a CRON (weekly by default) (https://arize.com/docs/phoenix/settings/data-retention). **Open**: I could not confirm the `st-ai-production` project has no custom policy (exec into phoenix-pg was not permitted). With a weekly sweep, effective retention is ~30-37 d (INFERRED).
- **What each span carries** (`crates/st-ai/src/st_ai/obs/phoenix.py`):
  - `user.id` = our user UUID on **every** span (:210-216); `session.id` = conversation id (:215-216, :273-283); root `metadata` JSON with `bot_id`, intent, prompt digest (:183-194, :286-292).
  - The system prompt is scrubbed to a char-count + FNV digest (:233-271), so the volatile per-user context in the system prompt is not stored.
  - **User messages, model replies, tool-call arguments and tool results ARE stored.** pydantic-ai `InstrumentationSettings(tracer_provider=provider, version=2)` is built with no `include_content=False` (:371-384). Content inclusion is the default: "When `include_content=False` is set, Pydantic AI will exclude … user prompts and model completions, tool call arguments and responses" (https://pydantic.dev/docs/ai/integrations/logfire/). The manifest itself says "Phoenix holds full chat transcripts" (`phoenix.yaml:49-50`). Tool results include bot configs, positions, wallet balances and addresses (INFERRED from the tool registry: read tools over bots/portfolio).
  - Sampling ALWAYS_ON (:350-353).
- **Erase mechanism**: `DELETE /v1/traces/{trace_identifier}` exists and removes all spans in the trace (https://arize.com/docs/phoenix/sdk-api-reference/rest-api/api-reference/traces/delete-a-trace-by-identifier). There's no delete-by-attribute and no per-span delete. The traces also have to be found by `user.id`, either through Phoenix's span query API/GraphQL filter or by direct SQL on phoenix-pg (spans.attributes JSONB, INFERRED schema). st-api can't reach Phoenix today, since it's ClusterIP in `monitoring` and needs an API key, so the delete job would need a new in-cluster call path. The cheaper, defensible choice is to **rely on the 30-day retention** and document it as a bounded processor-log window.
- Verdict: **SHOULD erase, or OK to age out at 30 d**, *provided* the effective policy on `st-ai-production` is confirmed as 30 d. If a custom/infinite project policy exists, it becomes MUST erase.

### 4.3 LLM providers (third-party processors of user prompts)
Configured providers: `trenchers-secrets` holds `ANTHROPIC_API_KEY`, `AZURE_OPENAI_ENDPOINT/API_KEY/OPENAI_API_VERSION`, `FIREWORKS_API_KEY`, `AZURE_FOUNDRY_BASE_URL/API_KEY` (key names VERIFIED in `k8s/frankfurt/secrets/secrets.enc.yaml`). Because the Deployment uses `envFrom: trenchers-secrets` (`st-ai.yaml` container spec), **all of them reach st-ai even though the explicit env entries are commented out** (INFERRED; the provider registry reads exactly those names, `agent/provider.py:247-390`). The seeded default model set is Claude Sonnet 4.5 → Haiku 4.5 (`migrations/20260820000003_ai_model_sets.sql:109-110`). Which models serve traffic now is an ops-console choice, and Prometheus AI metrics carry no model label.

| provider | what they receive | vendor retention | per-user delete? |
|---|---|---|---|
| Anthropic API | full turn: user text, tool results, system prompt with user context | "automatically delete inputs and outputs on our backend within 30 days"; flagged policy violations up to 2 y (classifier scores 7 y); ZDR by agreement (https://privacy.claude.com/en/articles/7996866-how-long-do-you-store-my-organization-s-data) | No API. Age out 30 d, or sign ZDR. |
| Azure OpenAI `trenchers-aoai` (westeurope; deployment `gpt-5.6-sol`, **GlobalStandard**) and Azure AI Foundry `trenchers-foundry` (westeurope; grok-4.6, DeepSeek-V4-Pro, Kimi-K2.7, gpt-6-astra, gpt-5.x…, all GlobalStandard), `trenchers-foundry-eus` (no deployments) | same | Models are stateless. The abuse-monitoring store keeps flagged prompts for human review. **`ContentLogging` capability is absent on all three resources**, i.e. abuse-monitoring storage is ON (VERIFIED `az cognitiveservices account show`; per MS, "false" appears only if turned off). Global deployments may process in any geography; data at rest stays in the resource geography (https://learn.microsoft.com/en-us/azure/ai-foundry/responsible-ai/openai/data-privacy). **Responses API** (`azure-responses` adapter, `provider.py:282-296`): "By default, response data is retained for 30 days. Delete a stored response by ID." (https://learn.microsoft.com/en-us/azure/ai-foundry/openai/how-to/responses). st-ai sets no `store=False` and persists no response ids (grep of `crates/st-ai/src/st_ai` for `store`/`response_id`: none; INFERRED), so per-user delete isn't possible. | Age out 30 d; opt out via modified abuse monitoring and `store=False`. |
| Fireworks | same, if a Fireworks model is selected | "does not log or store prompt or generation data for open models, without explicit user opt-in" (https://docs.fireworks.ai/guides/security_compliance/data_security) | Nothing to delete. |
| twitterapi.io (X search tool) and Firecrawl (web search) | model-generated search queries derived from user questions (`search/client.py:30,48`; keys `TWITTERAPI_IO_KEY`, `FIRECRAWL_API_KEY` present) | vendor request logs, unknown | Not tied to our user id (st-ai sends only the query). Low risk; document. |

Verdict for providers: **RETAIN/age-out (processor side, ≤30 d, not controllable per user)**. Account deletion can't reach it. The privacy policy should list these sub-processors. Prompt caching (Anthropic) is ephemeral, 5 min / 1 h, with no persistence.

### 4.4 Adjacent (flag for other researchers)
- trenchers-ops syncs AI chat turns into its own DB and runs LLM summarisation jobs (`chats_*` MCP tools). That's a second copy of transcripts plus a second LLM processor path (researcher for §8).
- st-support Postgres uses a pgvector image (`support-backup.yaml` header), so support-brain embeddings may contain user text (researcher for §7).

---

## Top hazards (this slice)
1. **Share-poster blobs get orphaned by cascade order.** Blob names are random uuids with no user id, and the only mapping (`user_shares`) is `ON DELETE CASCADE`. Erase blobs before any PG delete, from a snapshot of share ids, in a durable retried step. Blobs uploaded on the `/share/record`-fallback path have no mapping at all.
2. **No credential exists to delete posters.** The FE SAS is create+write only and st-api has no key for `trenchsharesgwc01`. A new delete-scoped secret or identity is needed.
3. **Phoenix holds full transcripts tagged `user.id`.** Deletion relies on the 30-day default policy being effective for the existing `st-ai-production` project (unverified). Per-user delete needs a new trace-search + `DELETE /v1/traces/{id}` path that st-api can't reach today.
4. **The `wt.user_*`/`wt.subs` tables are user_id-keyed with no TTL.** They're empty today but provisioned by default. The delete job should cover them now, one lightweight DELETE per table because MVs don't cascade deletes.
5. **Azure OpenAI/Foundry abuse-monitoring storage is ON and the Responses API stores 30 d** with no `store=False`. That's processor-side retention we can't erase per user; it needs documenting or opting out.
6. Blob soft delete and versioning are off, so erasure is final. That's good for erasure, bad for accidental deletes (e.g. a mis-scoped delete key on a public container).

## Open questions
- Effective Phoenix retention policy on `st-ai-production` (needs a read of `project_trace_retention_policies` in phoenix-pg, or the Phoenix UI).
- Row counts of `wt.user_feed`, `wt.subs`, `wt.user_wallet_position`, `wt.user_daily` in prod CH, to confirm they're empty.
- Which models are live in the ops model catalog (so which of Anthropic / Azure / Foundry / Fireworks actually receive prompts).
- Is the `support-backup` CronJob applied? The container is missing.
- Should the delete step also purge Vercel's edge cache for `/s/{id}`? The HTML carries no PII, so it's optional.

---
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

---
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
