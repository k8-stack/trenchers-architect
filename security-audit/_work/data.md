# DB- Database and data-access security audit (2026-10-27, read-only)

Snapshot: solana-terminal 894447ef (deployed 8cd98cfd), trenchers-ops c97869e2, trenchers_fe 96fd1238. Paths below are relative to the repo root (solana-terminal/..., trenchers-ops/...). Live evidence: kubectl get/describe, az show/list, Supabase MCP (advisors, list_extensions, 4 catalog SELECTs).

NOTE: the Supabase MCP is bound to project URL `https://izmdbcomwvzkbkydiyxi.supabase.co`, not `bynujapzlohulagszxoe` quoted in the brief (memory: org migration 2026-10-22). The MCP project reports exactly the 108 RLS-less tables the lead quoted, so it is treated as the prod DB. Lead should confirm the ref.

Summary of severities: High 4, Medium 5, Low 2, Informational 1 (12 findings; DB-010 is a negative result on SQL injection with 2 Low hardening notes).

---

### DB-001  Prod Redis has no authentication, no ACL, no network policy; every command is open to any pod in the cluster
- Class: CONFIRMED-MISCONFIG
- Severity: High   Confidence: High
- Affected: StatefulSet `trenchers/redis` (redis:7-alpine), Service `redis` (headless, 6379 + exporter 9121), all clients (st-api, st-botd, st-indexerd, st-ws-server, st-ai, st-mcpd, st-wallet-tracker*, st-labd, st-rt-canary). Staging `staging/redis-0` identical.
- Evidence:
  - Live: `kubectl -n trenchers get sts redis -o jsonpath=...args` returns only `--appendonly no --save "900 1" --maxmemory 2000mb --maxmemory-policy noeviction`; no `--requirepass`, no `--aclfile`, no `protected-mode`/`rename-command`, no TLS. Container `securityContext: {}`.
  - Live: secret `trenchers-secrets` key REDIS_URL = `redis://redis:6379` (no userinfo). Same in `staging` ns.
  - Repo: `solana-terminal/k8s/frankfurt/data/redis.yaml` has no requirepass/acl lines (grep `requirepass|acl|protected|rename-command|tls` = no match). `k8s/frankfurt/apps/*.yaml` REDIS_URL always `secretKeyRef trenchers-secrets/REDIS_URL` (st-mcpd.yaml:129, st-ai.yaml:90, st-wallet-tracker.yaml:269 ...). No `redis-acl.enc.yaml` exists in `k8s/frankfurt/secrets/`.
  - Memory `redis-ha-auth-hardening.md` says the ACL/replica work was "BUILT, not yet applied" on branch anand/redis-replica-setup; it is not on main and not live.
  - `kubectl get netpol -A` shows only kube-system konnectivity-agent: zero policies in trenchers/staging/chatwoot/monitoring/holmes.
- Missing property: authentication + network isolation for a datastore that carries control-plane and security state.
- Attack scenario: attacker with any in-cluster foothold (RCE in a public-facing pod such as chatwoot-web, glitchtip-web, st-support, st-indexerd; all st-* pods run as root with default SA; CI SA is cluster-admin per lead) connects to `redis.trenchers.svc:6379` with no credentials. Redis holds: `botcmd:{region}` streams (live-money control commands, see DB-002), `indexer:leader` lock, `registry:snapshot/ledger`, `auth:revoked:{user}` revocation markers (st-api/src/account_deletion/revocation.rs:5, st-ws-server), `rl:user:*`/`authip:*`/`authuser:*` rate-limit windows, `mcp:idem:*`, `mcp:stepup:*`, live-trade confirmation tokens (st-api/src/live_confirm.rs, "Why Redis"), pub/sub channels feeding st-ws-server and clients. Attacker can: forge/command bots (DB-002), delete revocation keys so a revoked/deleted user's JWT is accepted again, reset every rate limiter, mint live-confirm tokens for a victim (victim JWT still needed), poison `registry:snapshot` (corrupt market data shown to users and used by trading), `FLUSHALL`/`CONFIG SET`/`DEBUG`/`SCRIPT` (DoS; noeviction + 3300mb), `CONFIG SET dir/dbfilename` file write on the redis container, `REPLICAOF` to exfiltrate everything.
- Impact: C (all cached user/state data), I (trade commands, auth-state), A (flush/OOM crash loop is a known incident class, memory `redis-registry-snapshot-full-deadlock`).
- Exploitability conditions: network reachability to 6379 from any pod (true today; no netpol). Redis is NOT exposed by a LoadBalancer (Service is headless ClusterIP; `kubectl -n trenchers get svc redis` TYPE ClusterIP None).
- Validation: confirmed via live StatefulSet args and secret URL shape only. No connection attempted (read-only rule).
- Existing controls: ClusterIP only; not internet exposed. Insufficient because lateral movement is unconstrained (lead facts: no netpol, root pods, public open LBs).
- Remediation (do not implement): apply the already-written Stage-1 ACL change (per-service users, `default` limited to ping, `-@dangerous` for app users: no CONFIG/DEBUG/FLUSHALL/KEYS/SCRIPT/REPLICAOF/MODULE/SHUTDOWN), mount ACL from SOPS secret, add NetworkPolicy allowing 6379 only from labelled app pods, remove staging->prod reachability. Consider signing/HMAC on botcmd frames (DB-002).
- Regression test / verification procedure: from a throwaway pod in another namespace `redis-cli -h redis.trenchers PING` must return NOAUTH; `AUTH app-user` then `CONFIG GET *` and `FLUSHALL` must return NOPERM; netpol test from `chatwoot` ns must time out.
- References: CWE-306, CWE-284; OWASP A05; Redis security docs (ACL, protected mode).
- Related: DB-002, DB-005; lead facts (no NetworkPolicies).

### DB-002  `botcmd:{region}` control frames are unsigned: anyone who can XADD to Redis can order trades/stops on any bot
- Class: CONFIRMED-VULN (code) / exploit depends on DB-001
- Severity: High   Confidence: High
- Affected: st-api -> st-botd control channel: `crates/st-common/src/bot_channels.rs:231,289-330` (ControlCommand), consumer `crates/st-botd/src/control.rs:552-700` (`apply_command`).
- Evidence: ControlCommand fields are `v, action, bot_id, user_id, target_state, seq, ts, mint, delta_lamports, hold ...`; no MAC/signature/producer id. `apply_command` only checks `cmd.v == BOTD_WIRE_VERSION`, a per-bot seq fence (`seq <= last_applied` drop) and a 5-minute-style age gate (`POSITION_CMD_MAX_AGE_SECS`) keyed on `seq` which is just a client-chosen microsecond timestamp. grep `hmac` in bot_channels.rs/control.rs: no match. Actions include ClosePosition (manual sell), OpenPosition (manual buy), AdjustAllocation (paper fund/withdraw), SetPositionHold, SetMintRejected, Stop.
- Missing property: integrity/authenticity of money-moving commands (Spawn/Stop re-read DB state so are partly self-healing; Close/OpenPosition act on the frame).
- Attack scenario: attacker with Redis access (DB-001) obtains a victim `bot_id`/`user_id` (UUIDs are readable via st-api public bot/arena endpoints or anon-key PostgREST if DB-003 applies), XADDs a frame `action=close_position mint=<held token>` with `seq=now_micros` and a fresh `client_attempt_id`; botd sells the user's live position (or Open buys a mint chosen by attacker, e.g. a rug the attacker owns, i.e. forced buys into an attacker-controlled pool).
- Impact: direct financial loss on live bots; I.
- Exploitability conditions: Redis write access + victim bot_id + bot currently running live in botd. Live bots are gated (`MCP_LIVE_APPROVALS=off`, live creation requires confirm token) but existing live bots are in scope.
- Validation: code reading only; not exercised.
- Existing controls: seq fence + age gate (anti-replay, not anti-forgery); bot-level risk limits (not reviewed here).
- Remediation: HMAC-sign (key per region, in a secret only st-api and st-botd hold) the full frame incl. seq and verify before dispatch; or have botd re-validate the command against a DB-committed intent row (like `claim_manual_sell_delivery` already does for sells: bind `client_attempt_id` to an st-api-created DB row).
- Regression test: unit test that an unsigned or altered frame yields `ApplyOutcome::BadFrame`; integration test XADD of forged frame has no dispatch.
- References: CWE-345, CWE-294.
- Related: DB-001.

### DB-003  Supabase `public` schema: RLS disabled on 108 tables while `anon` and `authenticated` hold full DML; default ACLs re-grant on every new table
- Class: CONFIRMED-MISCONFIG (Data-API exposure itself = PLAUSIBLE-NEEDS-VALIDATION)
- Severity: High   Confidence: High on grants, Medium on reachability
- Affected: Supabase project (MCP URL izmdbcomwvzkbkydiyxi), schema public: users, bots, privy_wallets, managed_wallets, session_wallets, bot_wallets, wallets (encrypted_key), fee_ledger, access_logs (ip_address), admin_users (totp_secret_encrypted), runtime_config, system_flags, `_sqlx_migrations`, ai_*, etc.
- Evidence (Supabase MCP, SELECT-only catalog queries, 2026-10-27):
  - `get_advisors security`: `rls_disabled_in_public` ERROR count 108 (incl. users, bots, privy_wallets, wallets, admin_users, access_logs, _sqlx_migrations); `security_definer_view` ERROR `public.bot_deployed_sol`; `function_search_path_mutable` WARN 25 functions; `rls_enabled_no_policy` INFO 36 tables (newer tables like callouts, mcp_tokens, private_chat_*, profile_images, social_* DO have RLS on: so the newer migrations are partly fixed).
  - `has_table_privilege('anon','public.users','select')=true`, `('anon','public.bots','insert')=true`, `('authenticated','public.privy_wallets','select')=true`; 136 public tables carry anon/authenticated ACL entries.
  - `pg_default_acl`: postgres and supabase_admin default `r` = `anon=arwdDxtm, authenticated=arwdDxtm, service_role=arwdDxtm`, so every future table is born with full anon DML (memory `supabase-rls-anon-exposure.md` flagged this 10-01; still unfixed).
  - schema public ACL: `anon=U, authenticated=U` usage.
  - (information_schema.role_table_grants showed 0 rows for anon: that view hides grants to the querying role; the has_table_privilege/aclexplode results above are authoritative.)
  - No consumer in repos: grep `supabase|createClient|/rest/v1|anon.?key|SUPABASE_` over fe/ops/st finds only DB host strings (st-db/src/pool.rs doc, k8s) and no supabase-js; no anon JWT string in any repo snapshot. The prod DATABASE_URL host is `db.<ref>.supabase.co:6543` (dedicated pooler, user postgres).
- Missing property: least privilege / defense in depth on the Data API surface (PostgREST + pg_graphql installed: extensions list shows pg_graphql 1.6.2 available, `pg_net`, `http`, `dblink`, `pg_cron`, `vault` installed state varies; installed ones: plpgsql, supabase_vault, pg_stat_statements, pgcrypto, uuid-ossp).
- Attack scenario: anyone holding the project's anon key (a public-by-design JWT, obtainable by any former/current dashboard user, from a leaked client config, or from Supabase tooling) calls `https://<ref>.supabase.co/rest/v1/users?select=*` and reads/writes any table: PII (emails, wallet addresses, IPs), flips `system_flags`/`runtime_config`, edits `bots`/`bot_funding` ledgers, reads `encrypted_secret_key`+`wrapped_dek` of bots, `admin_users.totp_secret_encrypted`. Writes to `fee_ledger`/`user_points`/`rakeback_*` = financial integrity loss.
- Impact: C/I of essentially all data; potentially full compromise of money records.
- Exploitability conditions: (a) PostgREST/Data API enabled for `public` (default on; could not be confirmed read-only: no MCP tool shows API settings, and an unauthenticated probe of the third-party host is outside the allowed requests), (b) attacker has anon key. The key is not in any repo snapshot, which lowers likelihood, but the repos are only snapshots; git history was not searched for the key.
- Validation: grants verified; reachability NOT verified. Safe test: Supabase dashboard > Settings > API shows "Exposed schemas" and whether Data API is enabled; or `supabase` CLI `projects api-keys`. Do not probe `/rest/v1`.
- Existing controls: app uses direct `postgres` role, nothing needs PostgREST, so disabling it is zero-impact. Newer tables have RLS (36 listed).
- Remediation: disable the Data API (or remove `public` from exposed schemas); `REVOKE ALL ON ALL TABLES/SEQUENCES/FUNCTIONS IN SCHEMA public FROM anon, authenticated` and `ALTER DEFAULT PRIVILEGES ... REVOKE` for postgres and supabase_admin; enable RLS on the 108 tables; make `bot_deployed_sol` `security_invoker=true`; set `search_path` on the 25 trigger functions; CI guard in the migration check script for new public tables. Rotate the anon/service keys after (assume exposed).
- Regression test: advisor `get_advisors security` must show 0 `rls_disabled_in_public`; `has_table_privilege('anon', <each table>, 'select')` false for all; migration CI fails on a CREATE TABLE without `ENABLE ROW LEVEL SECURITY` + REVOKE.
- References: CWE-862, CWE-732; OWASP API1/A01; Supabase lints 0013/0010/0011.
- Related: DB-007.

### DB-004  All backend services share one Postgres role `postgres` (BYPASSRLS, owner, DDL); migrations run at boot from app pods; sslmode=require without verification
- Class: CONFIRMED-MISCONFIG
- Severity: Medium   Confidence: High
- Affected: secret `trenchers-secrets` DATABASE_URL/MIGRATION_DATABASE_URL; st-api, st-botd, st-indexerd, st-ws-server, st-ai, alt-fleetd, treasury-sweep, lab-cycle.
- Evidence: live DATABASE_URL shape (password redacted) `postgres://postgres:<redacted>@db.<ref>.supabase.co:6543/postgres?sslmode=require`; `pg_roles`: `postgres rolsuper=false rolbypassrls=true`, owner of `public.users`; `postgres` rolconfig has only search_path (no statement_timeout/lock_timeout/idle_in_transaction timeout). `st-db/src/pool.rs:147-160` run_migrations at boot (st-api, st-botd) using MIGRATION_DATABASE_URL (:5432 direct) which is mounted into every envFrom workload. Pool: `pool.rs:55-57` acquire_timeout 5s; st-api ST__DATABASE__MAX_CONNECTIONS=18/MIN=6. Dedicated roles exist but unused by the core: `wt_app` (statement_timeout 5s), `wt_shared_ro`, `st_support_ro`, `ops_mcp_readonly`.
- Missing property: least privilege and compartmentalisation; transport verification (`sslmode=require` does not validate the server certificate: MITM-able by anyone able to redirect/poison traffic to the pooler host; verify-full with Supabase CA recommended).
- Attack scenario: compromise of any pod holding envFrom trenchers-secrets (ws-server and indexerd are internet facing, st-ai runs LLM tools) yields a role that bypasses RLS, can DROP/ALTER anything, rewrite `_sqlx_migrations`, and read key material.
- Impact: C/I/A across the product DB.
- Validation: shape read from live secret (password redacted), roles from catalog.
- Existing controls: Supabase dedicated pooler IP/connection limits unknown; per-service pool caps.
- Remediation: per-service roles with table-level grants (api: DML on its tables; indexer: only market tables; ws-server: read-only; ai: read-only + specific writes); runtime role must not own tables; keep the migration role out of app pods (run migrations as a CI job); `ALTER ROLE ... SET statement_timeout/lock_timeout/idle_in_transaction_session_timeout`; `sslmode=verify-full&sslrootcert=...`.
- Regression test: `SELECT current_user, rolbypassrls` from each service pool (sanity job) shows distinct non-bypass roles; DDL from api role fails.
- References: CWE-250, CWE-295.
- Related: DB-005, DB-007.

### DB-005  Single Kubernetes Secret `trenchers-secrets` is `envFrom`-injected into 8 workloads, including st-ai, st-ws-server and st-indexerd
- Class: CONFIRMED-MISCONFIG
- Severity: High   Confidence: High
- Affected: Deployments alt-fleetd, st-ai, st-api, st-botd, st-indexerd, st-ws-server; CronJobs st-ai-lab-cycle, treasury-sweep (live `envFrom` listing via kubectl).
- Evidence: live secret keys include BOT_KEYSTORE_MASTER_KEY, TREASURY_MASTER_SEED, PRIVY_AUTHORIZATION_KEY, PRIVY_APP_SECRET, JWT_SECRET, MIGRATION_DATABASE_URL, DATABASE_URL, CLICKHOUSE_PASSWORD, ST_AI_CH_RO_PASSWORD, WT_CH_*_PASSWORD, POSTGRES_PASSWORD, CH_BACKUP_API_PASSWORD, OPS_SERVICE_TOKEN (names only listed; values never read). `st-ai.yaml:67` comment itself says "the shared secret exposes DATABASE_URL/REDIS_URL" while declaring explicit ST_AI_* vars, but the container still has `envFrom: trenchers-secrets`.
- Missing property: separation of duties: the LLM-facing st-ai pod and the public ws-server/indexerd never need the keystore master key, treasury seed, Privy authorization key.
- Attack scenario: prompt-injection/RCE in st-ai or an RCE in a public Rust service dumps env: attacker gets the KEK (with DB read from DB-003/DB-004 can decrypt every bot key, see DB-006), the treasury seed and Privy signing authority.
- Impact: total loss of custodied/managed funds.
- Remediation: per-workload secrets with only needed keys (`secretKeyRef`), separate secrets for keystore/treasury/privy; consider KMS/Key Vault unwrap with audit.
- Regression test: `kubectl get pod -o jsonpath` must show no envFrom of the shared secret; `kubectl exec ... env | grep BOT_KEYSTORE` only in st-api/st-botd.
- References: CWE-522, CWE-250.
- Related: DB-004, DB-006 (secrets agent may overlap; cross-reference).

### DB-006  Bot private-key envelope: KEK in an env var, no AAD binding, no rotation; ciphertext and wrapped DEK are readable by several roles
- Class: CONFIRMED-MISCONFIG (design) / DEFENSE-IN-DEPTH
- Severity: Medium   Confidence: High
- Affected: `crates/st-signing/src/bot_keystore.rs:48-62,102-200`; tables `bots(encrypted_secret_key, key_nonce, wrapped_dek)`, `wallets(encrypted_key)`, `admin_users(totp_secret_encrypted, totp_nonce, totp_wrapped_dek)`.
- Evidence: per-bot DEK AES-256-GCM, DEK wrapped with `EnvMasterKey` from `BOT_KEYSTORE_MASTER_KEY` (bot_keystore.rs:114-139); wrapped format `env:v1:`; comment at :57-62: suitable for dev/single-region, "rotation is out of scope for v1", Vault/KMS provider "not in this commit". `wrap` calls `.encrypt(nonce, dek.as_slice())` with no `Payload{aad}` so a wrapped DEK is not bound to a bot_id: a DB writer can swap wrapped_dek/ciphertext pairs between rows (cross-bot key confusion; low value since it only moves a bot's own key). Catalog query shows columns above are `SELECT`-able by `st_support_ro` (146 tables, table-level), `ops_mcp_readonly` (member of `pg_read_all_data`, `vault` USAGE), and anon/authenticated (DB-003). Keys are held decrypted in memory (Zeroizing) only for running bots (good).
- Missing property: KEK separation (HSM/KMS), rotation, AAD binding, column-level access control for key material.
- Attack scenario: KEK from env (DB-005) + any read of the ciphertext columns (DB-003/DB-007) = all bot private keys decrypted offline.
- Impact: theft of bot wallets.
- Remediation: move KEK to Key Vault/HSM with unwrap-on-demand and audit; add AAD (bot_id, version); `REVOKE SELECT (encrypted_secret_key, key_nonce, wrapped_dek)` from read-only roles via column grants; rotation tool.
- Regression test: `has_column_privilege('st_support_ro','bots','wrapped_dek','select')` false; unit test that decrypting with a different AAD fails.
- References: CWE-320, CWE-311; NIST SP 800-57.
- Related: DB-005, DB-007.

### DB-007  Over-broad read-only DB roles: `st_support_ro` (internet-facing support agent) and `ops_mcp_readonly` can read every table including key material
- Class: CONFIRMED-MISCONFIG
- Severity: Medium   Confidence: High
- Affected: roles `st_support_ro`, `ops_mcp_readonly`, `wt_shared_ro`.
- Evidence: catalog query: `st_support_ro` SELECT on 146/146 public tables, 0 write; `ops_mcp_readonly` 146/146 SELECT, member of `pg_read_all_data`, `has_schema_privilege(...,'vault','usage')=true`; `wt_shared_ro` 6 tables (good); `wt_app` 0 tables + statement_timeout=5s (good). `k8s/frankfurt/chatwoot/st-support-secrets.example.yaml:21` documents `GRANT SELECT ON ALL TABLES` + default privileges. The support service code (`crates/st-support/.../product/db_read.py`) runs a fixed set of queries (fixed SQL, asyncpg params) and sets `default_transaction_read_only=on` (db/pool.py:30), so injection risk is low, but the role exceeds need. st-support-public (9.141.151.255) is internet-open per lead.
- Missing property: least privilege.
- Remediation: grant `st_support_ro` only on the ~10 tables/columns db_read.py touches; `ops_mcp_readonly`: replace pg_read_all_data by explicit allowlist excluding key-material columns, drop vault usage.
- Regression test: `select count(*) from information_schema.table_privileges where grantee='st_support_ro'` equals allowlist.
- References: CWE-272.
- Related: DB-006.

### DB-008  ClickHouse: single shared admin-capable user `trenchers`, plain HTTP, no network policy, `st_ai_ro` open to `::/0`
- Class: CONFIRMED-MISCONFIG
- Severity: Medium   Confidence: High (config) / Medium (default-user state not verified)
- Affected: StatefulSet `trenchers/clickhouse` 24.8.14.39 (caps IPC_LOCK/NET_ADMIN per lead), `clickhouse-lab`, Services `clickhouse` (8123, 9000, 9363, 7171) and `clickhouse-lab` (ClusterIP).
- Evidence: `k8s/frankfurt/data/clickhouse.yaml:1478-1486` env `CLICKHOUSE_USER=trenchers`, `CLICKHOUSE_DEFAULT_ACCESS_MANAGEMENT=1` (image creates that user with SQL access management = effectively admin); live secret CLICKHOUSE_URL=`http://clickhouse:8123` (no TLS), CLICKHOUSE_USER=`trenchers` used by st-api (`crates/st-api/src/clickhouse_trades.rs:206`), indexer etc.; `st_ai_ro` `<networks><ip>::/0</ip>` at clickhouse.yaml:1352-1354 (password from_env; `access_management=0`; allowlist grants on pulse.creates/graduations/ trades columns + system.tables/columns, profile st_ai_sql with const constraints max_execution_time 30, max_rows_to_read etc.); `clickhouse-lab.yaml:321,349` `::/0` for other users; Services are ClusterIP/headless (no external LB) and no netpols; `users-limits.xml` default profile max_execution_time 600, max_memory_usage 4GB, max_concurrent_queries_for_user 56 (good guardrails). Per-tenant wt_* SQL users exist for wallet_tracker (`clickhouse.yaml:1388-1392`; good compartmentalisation), but the legacy services use the shared `trenchers`.
- Missing property: least privilege and transport protection for the market store; reachability restriction.
- Attack scenario: in-cluster pod with the leaked shared password (DB-005) gets `DROP`/`TRUNCATE` on pulse.*, `system.query_log` read (holds every other service's SQL text incl. interpolated wallet/mint values), `CREATE USER`. Without credentials an attacker can still brute/guess against 8123 from any namespace (no netpol).
- Impact: A (no backups, see DB-009), I of market data, C of query logs.
- Existing controls: password auth; ClusterIP only; st_ai_ro correctly default-deny allowlist (see Verified-secure).
- Remediation: split users per service (writer, reader, admin) as already done for wallet_tracker; restrict `<networks>` to pod CIDR/app selectors and add NetworkPolicy; remove IPC/NET_ADMIN caps if not needed; TLS on 8443/9440 or at least keep traffic same-node/segmented.
- Regression test: `SELECT name FROM system.users` shows no shared admin used by apps; `curl http://clickhouse:8123/?query=SELECT 1` from another namespace without creds returns 516 and NetworkPolicy blocks it.
- References: CWE-269, CWE-319.
- Related: DB-001, DB-009.

### DB-009  No backups for ClickHouse (and the wallet_tracker backup job is not deployed); Postgres PITR/restore not evidenced
- Class: CONFIRMED-MISCONFIG (availability/recovery)
- Severity: Medium   Confidence: Medium
- Affected: `trenchers/clickhouse` (pulse.*, ~TBs), `wallet_tracker` DB; Supabase Postgres.
- Evidence: `kubectl -n trenchers get cronjob` lists only clickhouse-workload-rollup, st-ai-lab-cycle, st-ai-summary-prewarm, treasury-sweep: the `clickhouse-wt-backup` CronJob described in `clickhouse.yaml:1397-1410` (container `ch-backups` on `trenchchcold`) is absent live; manifest sets ch-backups container but az shows account `trenchchcold` containers `ch-backups`, `ch-cold` (no public access) and I lack data-plane permission to list blobs, so backup contents are unverified. Memory `clickhouse-storage-adjudication.md`: "NO backups". Cold tier `ch-cold` holds the only copy of aged parts (so the "cold tier" is not a backup). Redis is rebuildable by design (redis.yaml header). Supabase backup plan/PITR not queryable via MCP.
- Missing property: recoverability (disk-full deadlock and parts corruption incidents already occurred per memory).
- Remediation: scheduled `BACKUP ... TO AzureBlobStorage` with restore drills for pulse + wallet_tracker; confirm Supabase PITR enabled and test restore; protect backup container with immutability/soft-delete and separate credential from the live cold tier key (today the same AZURE_BLOB_KEY).
- Regression test: monthly restore drill into clickhouse-lab with row-count/checksum comparison.
- References: CWE-1059; NIST CP-9.
- Related: DB-008.

### DB-010  SQL injection review: no injectable query found; two Low hardening gaps
- Class: DEFENSE-IN-DEPTH (no CONFIRMED-VULN)
- Severity: Low   Confidence: High
- Affected: ClickHouse text-SQL builders in st-indexer/st-api; Postgres builders in st-db.
- Evidence / method: AST-lite scan of every `format!(` containing SQL keywords in non-test code (1106 sites; 632 with a non-constant interpolation, triaged by caller and by origin of each variable) plus grep of `QueryBuilder` (st-indexer-core/src/writer.rs only, push_values/push_bind), `with_param`/`.bind(` (351 uses in st-wallet-tracker alone).
  - Request-reachable string interpolation is guarded by strict validators: `clickhouse_trades.rs:96-100,382-388` (`is_base58_pubkey`: "no quote, space, `;`, backslash"), `wallet_ledger/ch.rs:261,364,503,610,737` (base58 gate before every `'{wallet}'`), `routes/internal_ai.rs:1661-1670` (`validated_analysis_mint`), `terminal/marks.rs:3256-3290` (`validate_wallets` decodes to exactly 32 bytes), `terminal/traders.rs:1806` (`is_safe_wallet` alphanumeric <=64), trades filters use `?` binds (`terminal/trades.rs:667-690`: `trader = ?`, `pool = ?`). Dynamic fragments (`order`, `table`, `interval`, `kinds_expr`, `pool_pred`, `cutover`, `day_clause`) are built from enums/constants.
  - st-chlog `sender.rs:165-175` `quote_ident` escapes backslash and backtick (safe).
  - Postgres: dynamic identifiers only from constants (`repo_social.rs:331-340` avatar_url/banner_url; `repo_rakeback_claims.rs:80-87` three constants, documented); user search `repo_users.rs:520-556` escapes LIKE metachars and binds `$1`; no `ORDER BY {user}` found.
  - Model-authored SQL `/internal/ai/market/query` (`internal_ai.rs:4073-4140`) is executed as ClickHouse role `st_ai_ro` with allowlist grants, binding profile constraints and URL settings; the handler deliberately does not parse the SQL (ADR-0005). Gate is `require_internal_token` (router.rs:625-630, shared internal token: see authz domain).
  - Low gap A: `st-indexer/src/identity_ch.rs:143,231,330` sanitises mints with `m.replace('\'', "")` but not backslash (ClickHouse treats `\` as an escape: `\` + following `'` could break out). Inputs today are registry mints (on-chain 32-byte pubkeys re-encoded), so not reachable.
  - Low gap B: `clickhouse_trades.rs:487-490`, `search_ch.rs:1227-1235 quote_mints`, `kol_leaderboard.rs:418`, `holder_flows.rs:892` wrap items in quotes without validating inside the helper; safety depends on every caller (comment "already-validated"). A new caller passing request text would be injectable.
- Missing property: validation inside the quoting helper (secure by construction).
- Remediation: one shared `ch_quote_str()` that rejects/escapes `\` and `'` (or only accepts base58) used by all helpers; prefer `?` binds or HTTP `param_` query parameters.
- Regression test: fuzz/property test that every helper output parses as a single string literal for arbitrary input; clippy lint banning `format!("'{")` on SQL.
- References: CWE-89.
- Related: DB-001.

### DB-011  trenchers-ops MCP DB tools: read-only gate is a regex, break-glass tokens are plaintext in env, read-scope can read key-material columns
- Class: DEFENSE-IN-DEPTH
- Severity: Low   Confidence: Medium
- Affected: `trenchers-ops/src/lib/mcp/sql.ts:88-102,198-250`, `auth.ts:60-130,165-185`, `tools/db.ts:150-295`, `tools/platform.ts:582-630`.
- Evidence: `isReadOnlyStatement` strips comments/literals and rejects `;`/insert/update/delete/merge/select-into (self-described as "not a security control", sql.ts:88-102). For `read` scope it is backed by `SET TRANSACTION READ ONLY` + `SET LOCAL statement_timeout=30000` (sql.ts:236-248, good), but `full` scope (db_execute/ db_query without enforceReadOnly) runs unrestricted `$executeRawUnsafe` and `dryRunWrite` (sql.ts:166-182). Effective boundary = the URL role: `ops_mcp_readonly` exists (146 tables, pg_read_all_data) but which URL `OPS_MCP_PLATFORM_DB_URL_PRODUCTION` uses is not visible to me. `tokenMatches` (auth.ts:96-100) returns early on length mismatch, so the "no length leak" comment is inaccurate (negligible). Env tokens `OPS_MCP_TOKENS/READONLY_TOKENS` are plaintext comma lists (auth.ts:60-83); console tokens store SHA-256 only (tokens.ts header, good). `platform_api_get/write` accept any path beginning with `/` (platform.ts:595,624), so a read token can issue GETs to any st-api route with the ops service token, not just `/admin/*`. Secrets stored AES-256-GCM, key scrypt-derived from SECRETS_MASTER_KEY passphrase with a static salt (crypto.ts:12-17; weak if passphrase is low entropy). `secrets_reveal` exists (not called).
- Missing property: server-side enforcement independent of parsing; path allowlist.
- Remediation: ensure the production URL uses `ops_mcp_readonly` for every scope and a distinct write role only for db_execute; allowlist `/admin/` prefix; constant-time length-independent compare (hash both); store env tokens hashed.
- Regression test: with a read token, `db_query "SELECT pg_advisory_lock(1)"`, `INSERT` via CTE tricks, and `/internal/..` platform_api_get must be refused.
- References: CWE-20, CWE-798.

### DB-012  Azure Blob accounts allow public blob access with open network rules; payout gate trusts anonymous existence of a public blob
- Class: PLAUSIBLE-NEEDS-VALIDATION (public containers are intentional)
- Severity: Low   Confidence: Medium
- Affected: storage accounts `trenchsharesgwc01` (containers modal-media=blob, social-media-post=blob; chatwoot-backups, chatwoot-uploads, trench-data, x-attention private), `trenchersimg` (token-images, token-images-testing = blob), `trenchchcold` (ch-backups, ch-cold private, allowBlobPublicAccess=false).
- Evidence: `az storage account list` -> `allowBlobPublicAccess:true`, `networkRuleSet.defaultAction:Allow`, minTLS 1.2 for the first two; `az storage container list --auth-mode login` publicAccess values above; no listing (blob-level only, so no enumeration). `crates/st-api/src/share_watcher.rs:514-523,529-545` pays reward points when `blob_exists()` returns 200 on `social-media-post/<share_id>`; share_id is pushed as a path segment (percent-encoded, no traversal). SAS handling: `crates/st-indexer/src/image_push.rs:120` redacts SAS in logs ("safe to log"), tests only contain fake `sig=`; no SAS literal found in repos (grep `sv=2` / `sig=` in non-test code). Profile images: `crates/st-api/src/profile_image_validation.rs:12-15,94-150` accept only PNG/JPEG/WebP by decoding with `image` crate limits (5MB, 4096px, 16M px, 128MB alloc) and re-encode (strips EXIF/ICC/animation; no SVG) before storage.
- Missing property: unknown who can write `social-media-post` (it is the trust root for point payouts); public access on the account is broader than needed for the two containers that need it.
- Validation needed: confirm the upload path to `social-media-post` (SAS vs backend only). Safe test: read the uploader code/role assignments (`az role assignment list --scope <account>`), no blob writes.
- Remediation: set account `allowBlobPublicAccess=false` and front public images with CDN/Front Door origin access or per-container policy; make the share payout verify server-side recorded upload not public existence; enable soft delete/versioning on trench-data and chatwoot-backups.
- References: CWE-552, CWE-639.

---

## Verified-secure / rejected hypotheses
- ClickHouse HTTP query building: no injectable path found (DB-010). `quote_ident` in st-chlog escapes backslash/backtick. Trades/candles/marks routes use `?` binds or enum-derived fragments.
- Free-form AI SQL (`/internal/ai/market/query`): contained by role `st_ai_ro`: password from_env, `access_management=0`, grants only SELECT on pulse.creates, pulse.graduations, 17 non-value trades columns, system.tables/columns (no system.query_log), binding constraints (max_execution_time<=30, max_rows_to_read<=40M, max_bytes_to_read 2GB, max_result_rows 1000, max_concurrent_queries_for_user 4, `<const/>` pins); `readonly` is not set but grants make DDL/INSERT impossible. REJECTED as injection.
- Postgres: all user-controlled values are bound; LIKE search escapes metacharacters; no dynamic ORDER BY from input; sqlx pool bounded with 5s acquire timeout; `statement_cache_capacity(0)` for the pooler. Prior pooler `search_path` poisoning (memory) addressed in ops by SET LOCAL.
- Profile image upload: decode+re-encode with limits, MIME from content not client; no SVG; no path traversal (digest-based).
- Redis fail posture where it matters: live-confirm and account-deletion limiters fail closed (live_confirm.rs header; rate_limit.rs:133 fails_closed), other rate-limit groups fail open by design (trading availability); noeviction deliberately chosen so registry/leader keys are never silently evicted (redis.yaml comments).
- Redis exposure outside cluster: Service is ClusterIP/headless; no LoadBalancer for redis, clickhouse, clickhouse-lab.
- ClickHouse guardrails: default profile max_execution_time 600, memory caps (4GB/query, 12GB/user), concurrent query cap 56, per-workload profiles; wallet_tracker tenant users are SQL users with separate profiles and a backup user.
- wt_app / wt_shared_ro Postgres roles are well-scoped (0 and 6 tables, 5s/2s timeouts, read-only default).
- ops console tokens: SHA-256 at rest, plaintext shown once, expiry/revoke supported; read scope enforces `SET TRANSACTION READ ONLY` + 30s timeout.
- Migrations: 258 files, 7 contain DROP/TRUNCATE (not individually reviewed for data loss); duplicate-version CI check exists (deploy-frankfurt.yml:95-107, 651-680 "applied migrations match this ref"); `_sqlx_migrations` is in public without RLS (covered by DB-003).

## Coverage
Inspected: k8s/frankfurt/data/{redis,clickhouse}.yaml, apps/*.yaml REDIS/DB env wiring, st-db pool/migrations runner, st-signing bot_keystore, st-botd control consumer, st-common bot_channels, st-api internal_ai/router/clickhouse_trades/wallet_ledger/profile_image_validation/share_watcher/live_confirm/rate_limit, st-indexer terminal/*, identity_ch, holder_state_reader, search_ch (sampled), st-chlog sender, st-wallet-tracker (bind usage), st-support db pool, trenchers-ops mcp sql/auth/tokens/tools db+platform/prisma Secret model/crypto. Scripted scan: `scratchpad/w/scan2.py` over all `format!` SQL sites.
Not inspected in depth: every one of ~630 non-constant format! sites in st-indexer batch/repair jobs (internal-only inputs, spot-checked by variable origin), Redis pub/sub payload deserialization (serde_json from internal producers; not audited), Redis pool bounds/reconnect code, st-mcp OAuth tables, ClickHouse `default` user state, Supabase API settings/PITR, Azure blob contents, git history for anon-key leaks.
Commands run: kubectl get (sts, svc, pods, cronjob, netpol, ns, secret via jsonpath with password-stripping sed; keys listed by name only; no secret values printed), az storage account list / container list, Supabase MCP get_advisors(security), list_extensions, get_project_url, 4 SELECT-only execute_sql (role grants/pg_roles/default ACL/columns; 1 errored on a typo, no effect). No HTTP requests made to any endpoint.

## Open questions needing access or authorized tests
1. Is the Supabase Data API (PostgREST/GraphQL) enabled for `public`, and was the anon/service key ever exposed (git history of all repos, ops mcp.env.example, CI logs)? Dashboard check only.
2. Which role does `OPS_MCP_PLATFORM_DB_URL_PRODUCTION` use (ops_mcp_readonly vs postgres) and which Azure principals can write `social-media-post`?
3. Is the ClickHouse `default` user disabled and are other namespaces able to reach 8123 (authorized `curl` from a scratch pod)?
4. Supabase PITR/backup plan and last restore test; contents of `trenchchcold/ch-backups` (needs Storage Blob Data Reader).
5. Is branch anand/redis-replica-setup (ACL stage) still planned/merge-able; exporter ACL validation per memory.
6. Redis pub/sub and stream payload deserialization from non-st-api producers (no auth means any producer): worth a follow-up once DB-001 is fixed.
