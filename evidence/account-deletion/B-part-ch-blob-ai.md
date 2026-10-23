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
