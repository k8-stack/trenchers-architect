# Trading / signing / custody audit (TRD-, RS-) — 2026-10-27

Snapshot: solana-terminal 894447ef (paths relative to repo root `solana-terminal/`). Read-only. No values printed.
Cluster evidence from `kubectl get` only.

## Custody model (summary)
| Key material | Where generated / stored | Protection | Evidence |
|---|---|---|---|
| User trading / agents / per-bot / managed / imported wallets | Privy TEE (embedded wallets); DB stores only `privy_wallet_id` + pubkey | Backend signs via Privy API using ONE app-wide `PRIVY_APP_SECRET` + P-256 `PRIVY_AUTHORIZATION_KEY` (delegated signing) | crates/st-signing/src/privy.rs:60-72,757-775; crates/st-api/src/managed_wallets.rs:1-10 |
| Legacy custodial bot keys | `bots.encrypted_secret_key` + `key_nonce` + `wrapped_dek` (per-bot DEK, AES-256-GCM, fresh random 12B nonce; DEK wrapped by AES-GCM with `BOT_KEYSTORE_MASTER_KEY` env, "env:v1" provider) | Envelope enc; DEK zeroized; `Keypair` itself not zeroized (documented); no AAD binding; no rotation (key_version fixed "env-v1") | crates/st-signing/src/bot_keystore.rs:64-63,148-163,240-260,331-338 |
| Legacy passphrase wallets | `wallets.encrypted_key` = salt16‖nonce12‖AES-256-GCM, key = Argon2id(19MiB,t=2,p=1) of user passphrase | OK crypto; no passphrase policy | crates/st-users/src/wallet.rs:34-36,226-262 |
| Treasury fee shards (32) | NOT stored; HKDF-SHA256 of `TREASURY_MASTER_SEED` (salt const) on demand | seed in env of every pod (see TRD-001) | crates/st-engine/src/treasury.rs:30-36,100-103 |
| Hot wallets | `RAKEBACK_PAYOUT_KEYPAIR`, `TREASURY_OPS_PAYER_KEYPAIR`, ALT fleet authority — base58 secret keys in env | all in `trenchers-secrets` | crates/st-engine/src/rakeback_payout.rs:1-12; k8s/frankfurt/secrets/secrets.enc.yaml:67-68 (names) |

Money-out destinations are server-derived everywhere I checked (bot wallet withdraw/sweep -> user's `privy_wallets` Main row; rakeback/referral -> `users.wallet_address`; archive assets -> main ATA; treasury sweep -> `TREASURY_HOT_DESTINATION` in git-reviewed manifest). There is NO request field that names a recipient. No on-chain program source in repo.

---

### TRD-001  One shared Secret with every signing/custody secret is injected (envFrom) into 6 deployments + 2 cronjobs, including the two internet-facing non-API services
- Class: CONFIRMED-MISCONFIG
- Severity: High   Confidence: High
- Affected: ns `trenchers`: Deployment alt-fleetd, st-ai, st-api, st-botd, st-indexerd (public LB), st-ws-server (public LB); CronJob st-ai-lab-cycle, treasury-sweep; Secret `trenchers-secrets`
- Evidence: `kubectl get deploy,sts,cronjob -n trenchers -o jsonpath` shows `envFrom: trenchers-secrets` on all eight. Manifests: k8s/frankfurt/apps/st-indexerd.yaml:102-103, st-ws-server.yaml:155-156, st-ai.yaml:62-63, st-botd.yaml:54-55, st-api.yaml:77-78, alt-fleetd.yaml:43-44, treasury-sweep.yaml (envFrom). Key NAMES in the Secret (k8s/frankfurt/secrets/secrets.enc.yaml): PRIVY_APP_SECRET:44, PRIVY_AUTHORIZATION_KEY:45, BOT_KEYSTORE_MASTER_KEY, TREASURY_MASTER_SEED, JWT_SECRET:41, RAKEBACK_PAYOUT_KEYPAIR:68, TREASURY_OPS_PAYER_KEYPAIR:67, ST_INTERNAL_TOKEN:70, OPS_SERVICE_TOKEN:55, ADMIN_USER_IDS:18. Pods run as root (lead facts). Contradicted design claims: treasury-sweep.yaml:17-18 "ONLY workload with signing capability over the shards"; treasury.rs:105-108 "memory dump of the bot-engine process exposes only pubkeys" (seed is in the env of every pod); st-config/src/lib.rs:649 `TODO(custody)` admits the Privy key must leave env.
- Missing property: least privilege / key compartmentalisation; blast-radius containment.
- Attack scenario: any RCE/SSRF-to-env/ /proc/self/environ read / debug-dump in ANY of the 8 workloads (st-indexerd and st-ws-server are internet-reachable and parse untrusted input; ws-server/indexerd have no need for signing keys) yields `PRIVY_APP_SECRET`+`PRIVY_AUTHORIZATION_KEY`. With those an attacker calls Privy's wallet RPC directly (outside our backend, so none of our server-side constraints apply) and signs arbitrary transactions for EVERY delegated user wallet (main, agents, bot, managed): total user-fund drain. `JWT_SECRET` additionally forges any user session; `RAKEBACK_PAYOUT_KEYPAIR`/`TREASURY_OPS_PAYER_KEYPAIR` are directly spendable; `TREASURY_MASTER_SEED` derives all fee shards.
- Impact: C/I/A + total financial loss of user funds and treasury.
- Exploitability conditions: needs code-exec or env disclosure in one of the 8 pods (or read access to the k8s Secret; note ci-deployers/gh-deploy-prod = cluster-admin per lead; default SA tokens automount; zero NetworkPolicies).
- Validation: envFrom confirmed live and in manifests; not exploited.
- Existing controls: Privy wallets are delegated (key never in our DB); app-level authz in handlers; secrets SOPS-encrypted at rest in git. None limit an attacker who holds the env.
- Remediation (do not implement): split Secrets per workload with per-key `secretKeyRef` (as st-wallet-tracker already does, "NO envFrom (doc 15)"); only st-api/st-botd (and alt-fleetd, treasury-sweep for their own keys) get Privy key; ws-server/indexerd/st-ai/lab-cycle get none. Move `PRIVY_AUTHORIZATION_KEY` to KMS/Vault transit or Privy key-quorum with policy; hot-wallet keys into a separate Secret mounted only in the one workload; run non-root, add NetworkPolicies, set `automountServiceAccountToken:false`.
- Regression test / verification procedure: `kubectl get <kind> -o jsonpath` listing envFrom/secretKeyRef per workload; CI check that forbids `envFrom: trenchers-secrets` and asserts a per-workload allow-list of secret keys; `kubectl exec ... env | grep -c PRIVY` (as an authorised check) returns 0 in ws-server/indexerd.
- References: CWE-269, CWE-250, OWASP A05; Privy authorization-key docs
- Related: TRD-002, TRD-003; lead C1/M6/M8

### TRD-002  Rotation of custody secrets after the Aug-2026 C1 (.env.frankfurt in git) disclosure is NOT evidenced
- Class: PLAUSIBLE-NEEDS-VALIDATION
- Severity: High (Critical if values equal the committed ones)   Confidence: Medium
- Affected: BOT_KEYSTORE_MASTER_KEY, TREASURY_MASTER_SEED, JWT_SECRET (names also present in PRIVY_*) in `trenchers-secrets`
- Evidence: `.env.frankfurt` at commit 56ba75b9d (2026-06-17) contained names BOT_KEYSTORE_MASTER_KEY, TREASURY_MASTER_SEED, JWT_SECRET, PRIVY_APP_ID/SECRET, PRIVY_VERIFICATION_KEY, DATABASE_URL, REDIS_URL, CLICKHOUSE_* (`git show 56ba75b9:.env.frankfurt | grep -oE '^[A-Z_]+='`); untracked 929e45902 (2026-08-24) but history not purged. SOPS file: `git log origin/main -G'^\s+(BOT_KEYSTORE_MASTER_KEY|TREASURY_MASTER_SEED|PRIVY_AUTHORIZATION_KEY|JWT_SECRET):'` last touched 2026-08-07 (01d24f9c6); sha256-fingerprints of the four ciphertext lines are identical in 01d24f9c6 (2026-08-07) and HEAD-era 948c1c0bd (2026-10-22) (`1b98c2 9c7e50 3a47e4 f795ac`) => no re-encryption/rotation of these four since 2026-08-07, i.e. none after the 2026-08-24 audit. First SOPS version of the file (f7049340e, 2026-06-17) is the same day the .env was committed. Live Secret `trenchers-secrets`: creationTimestamp 2026-06-15T21:31:25Z; managedFields: kubectl-replace 2026-06-17, kubectl-patch 2026-10-23T06:20Z, client-side-apply 2026-10-23T08:16Z (patch could be any key; not attributable). Did not decrypt or compare values.
- Missing property: key rotation after known exposure.
- Attack scenario: anyone who ever cloned the repo (or has repo read: collaborators, forks, CI caches, Copilot/Greptile indexes) before the untrack holds BOT_KEYSTORE_MASTER_KEY (decrypts every legacy bot DEK) and TREASURY_MASTER_SEED (spends all fee shards) and JWT_SECRET (forges sessions for any user incl. admin ids) if values were never rotated.
- Impact: as TRD-001, offline and undetectable.
- Exploitability: requires prior access to git history; values equality with SOPS unverified.
- Validation: safe test: owner compares `sha256(value)[:6]` of the committed `.env.frankfurt` entries against the live Secret values (locally, never printing). Rotation of BOT_KEYSTORE_MASTER_KEY requires re-wrapping all DEKs (no tooling: `key_version()` fixed "env-v1", bot_keystore.rs:96-99 "rotation is out of scope for v1").
- Existing controls: none evidenced.
- Remediation (do not implement): rotate JWT_SECRET, TREASURY_MASTER_SEED (re-derive shards, sweep old ones; HKDF salt bump exists, treasury.rs:100-103), build re-wrap tool then rotate BOT_KEYSTORE_MASTER_KEY or migrate remaining keystore bots to Privy and delete column data; rotate Privy app secret + authorization key; purge/rewrite history.
- Regression test: CI/ops checklist records secret rotation dates; SOPS ciphertext fingerprint changes after rotation.
- References: CWE-798, CWE-321
- Related: TRD-001, TRD-004

### TRD-003  `ST_INTERNAL_TOKEN` / `OPS_SERVICE_TOKEN` are static shared bearer secrets (also in every pod) gating "act as any user_id" surfaces; length-leaking compare
- Class: CONFIRMED-MISCONFIG (defense-in-depth for compare)
- Severity: Medium   Confidence: High
- Affected: `/internal/ai/bots/*` (spawn/start/pause/fund/withdraw/config-applied), `/admin/users/{id}/view-token`, `/admin/users/{id}/plus-tier`, `/admin/paper-wallet/credit`, `/admin/whitelist*`
- Evidence: crates/st-api/src/router.rs:579-627 (internal_ai group, `require_internal_token`), router.rs:364-556 (ops-token group; view-token, plus-tier, paper-seed); crates/st-api/src/middleware.rs:380-421 (static header compare; `constant_time_eq` returns early on length mismatch :412-414); handlers re-derive authz only from caller-supplied `user_id` (internal_ai.rs:595-606, owned_bot(bot, body.user_id)). Money boundary holds: fund/withdraw are paper-only, live refused (internal_ai.rs:718-736, 591-594).
- Missing property: caller authentication stronger than a shared secret; per-caller attribution.
- Attack scenario: holder of ST_INTERNAL_TOKEN (any pod, TRD-001) can pause any user's LIVE bot (leaves positions unmanaged, internal_ai.rs:619-623) and start/spawn paper bots; holder of OPS_SERVICE_TOKEN can mint a read-only view JWT for any user (reads full private account data) and grant Plus-tier (50% cashback tier floor = financial: rakeback payout).
- Impact: privacy breach, targeted loss from unmanaged positions, fee/tier manipulation.
- Exploitability: needs the token (TRD-001) and network reach (21 `/internal/*` routes internet-reachable per prior audit).
- Existing controls: view tokens are `ro` (non-GET refused centrally, ops_view.rs:45-66), kill-switch flag fails closed, `x-ops-actor` mandatory.
- Remediation: per-service credentials (mTLS or signed short-lived tokens), network-restrict `/internal` and `/admin/*` ops routes off the public LB, fixed-length HMAC compare.
- Regression test: unauthenticated request via public LB to `/internal/ai/*` returns 404/403 at edge.
- References: CWE-306, CWE-208
- Related: TRD-001, lead M6

### TRD-004  Legacy passphrase-wallet API (`/wallets`, `/wallets/import`, `/wallets/export`) is live, unused by the current FE, and carries raw private keys; export limiter fails open; Argon2 on async workers
- Class: CONFIRMED-MISCONFIG
- Severity: Medium   Confidence: Medium
- Affected: POST /wallets, /wallets/import, /wallets/export (router.rs:864-867); crates/st-users/src/wallet.rs
- Evidence: handlers crates/st-api/src/routes/wallets.rs:31-142; FE grep for these paths in trenchers_fe/src: no match; `import_wallet` accepts base58 private key in the request body (wallet.rs:~95-115) and `export_wallet` returns `private_key_base58` in JSON (wallet.rs:166-190); passphrase has no length/entropy rule (`CreateWalletRequest{passphrase:String}`; encrypt_key wallet.rs:226-250); only export is rate-limited (3/h, rate_limit.rs:159) and `Export` is not in `fails_closed()` (rate_limit.rs:138-146) so a Redis outage removes the passphrase-guess limiter; export has an audit `tracing::warn!` line only (no DB audit row, no re-auth step beyond JWT+passphrase); `hash_password_into` (19 MiB, 2 iters) runs inline in the async handler with no `spawn_blocking` (no `spawn_blocking` in st-users/wallet.rs; grep) and create/import have no rate limit and no per-user wallet cap (repo insert has no count check). CF->origin is plaintext HTTP (lead fact), so private-key bodies/responses and passphrases traverse that hop unencrypted.
- Missing property: minimal attack surface for key export; step-up authentication; bounded CPU.
- Attack scenario: (a) stolen session JWT + weak/empty passphrase => export of a legacy wallet key (3 guesses/hour, unlimited when Redis down); (b) authenticated free-signup user loops POST /wallets to burn tokio workers (each ~tens of ms Argon2 on a runtime thread) and grow `wallets` rows; (c) on-path observer between Cloudflare and origin reads keys during import/export.
- Impact: key theft for legacy wallets; availability degradation.
- Exploitability: needs auth; wallets exist only if previously created (prod count unknown: the permitted ops db_query was denied by the sandbox, see Open questions).
- Existing controls: Argon2id with OWASP-min params, AES-GCM random nonce, zeroize of intermediates, RBAC `enforce`.
- Remediation: remove or feature-flag these routes if unused; otherwise passphrase policy, re-auth/step-up for export, fail-closed limiter, `spawn_blocking`, per-user cap.
- Regression test: route returns 404 when disabled; unit test for passphrase policy.
- References: CWE-522, CWE-400, CWE-319
- Related: TRD-010

### TRD-005  Authenticated open relay / RPC proxy spends the server's keyed Helius RPC budget with caller-controlled params
- Class: CONFIRMED-MISCONFIG
- Severity: Medium   Confidence: Medium
- Affected: POST /solana/submit, POST /solana/rpc, GET /solana/blockhash (router.rs:889-891)
- Evidence: crates/st-api/src/routes/solana.rs:104-121 (`submit_transaction` relays ANY base64 signed tx; no check that fee payer/signer belongs to the caller, no size beyond 1 MiB global body limit), :140-208 (`rpc_proxy`: method allow-list incl. `sendTransaction`, `simulateTransaction`, `getMultipleAccounts`; params forwarded verbatim, no per-user rate limit — only the group ConcurrencyLimit 20; only a metric `record_helius_call(method,"rpc_proxy")`). Doc comment states "authed so it can never be an open relay" but any free account is enough (whitelist disabled in prod, commit 6c8294254).
- Missing property: per-user quota/cost control on a metered upstream.
- Attack scenario: bot accounts hammer `simulateTransaction`/`getMultipleAccounts` (large account lists) and `sendTransaction` of third-party signed txs through our API key -> Helius credit exhaustion, upstream 429s that also hit trading (shared key), or use our RPC as a free spam relay.
- Impact: availability/financial (provider cost); no fund theft (txs must be signed by their owner).
- Validation: code-level; no requests made.
- Existing controls: JWT, ViewOnly refusal, method allow-list, 429-aware error mapping; `ExternalApi` errors are sanitised (error.rs:424-432; redaction of URL keys st-common/src/http.rs:144-158) — verified no RPC key leak.
- Remediation: per-user rate limit group, cap params (accounts<=N, tx size), dedicated RPC key for browser relay.
- Regression test: 101st call/min per user returns 429.
- References: CWE-770
- Related: TRD-010

### TRD-006  Request-handler panic via `Decimal` multiplication overflow (`max_fee_sol`); panics are isolated per task but unhandled
- Class: CONFIRMED-VULN (low impact)
- Severity: Low   Confidence: High
- Affected: POST /trade/swap, /trade/swap/prepare (`build_swap_request`)
- Evidence: crates/st-api/src/routes/trades.rs:2216-2224 `sol * Decimal::from(1_000_000_000u64)` with `sol: Decimal` from JSON (field :478). rust_decimal 1.42.0 `Mul` calls `panic!("Multiplication overflowed")` (registry src arithmetic_impls.rs:232). Any `max_fee_sol` > ~7.9e19 overflows. Same hazard class for `Decimal` `*`/`+`/`-` with user-supplied values elsewhere (grep `* Decimal::from` in request paths).
- Missing property: input range check before arithmetic; use of `checked_mul`.
- Attack scenario: authenticated user posts `{"max_fee_sol":"1e20"...}` -> handler task panics (no CatchPanic layer, no `panic=abort`, so only that connection dies; Sentry event noise, any held MONEY_CONCURRENCY permit is released on unwind).
- Impact: log/Sentry noise and a cheap alert-trigger; no process crash (verified: no `panic::set_hook`, no `panic="abort"` in Cargo.toml/Dockerfile/.cargo).
- Remediation: `checked_mul` + 400; add `tower_http::catch_panic`.
- Regression test: fuzz `max_fee_sol` huge returns 400.
- References: CWE-190, CWE-248
- Related: RS-001

### TRD-007  User-supplied `priority_fee` / `jito_tip` unbounded; `as u64` truncation in CU-price conversion
- Class: DEFENSE-IN-DEPTH
- Severity: Low   Confidence: Medium
- Affected: SwapPayload.priority_fee / jito_tip (trades.rs:456-459), executor.rs:7873-7875, pumpfun.rs:1082-1087
- Evidence: values pass straight to the executor when `auto_fee` false (executor.rs:7873-7875); no cap other than wallet balance; `priority_fee_to_micro_lamports` does u128 math then `as u64` (pumpfun.rs:1086), so `total_lamports` near u64::MAX wraps silently (release has no overflow checks; Cargo.toml:304-305 only `lto`).
- Missing property: server-side ceiling on fee/tip (max slippage has one: executor.rs:7657, default 5000 bps config/default.toml:88).
- Attack scenario: only self-harm (user's own wallet pays); a compromised session/XSS could set tip = whole balance to burn funds to validators/Jito tip account (not attacker-controlled).
- Impact: low; fund burn limited to wallet balance.
- Remediation: cap by `max_fee_lamports`/config default; `u64::try_from`.
- References: CWE-190
- Related: RS-001

### TRD-008  Bot creation has no rate limit; per-user cap is 1000 and non-atomic; no global engine-task cap in st-botd
- Class: PLAUSIBLE-NEEDS-VALIDATION
- Severity: Medium   Confidence: Medium
- Affected: POST /bots, /bots/paper; st-botd spawn path
- Evidence: crates/st-api/src/routes/bots.rs:1480-1488 count-then-insert (`count_active_for_user` then `create_with_origin`, not one transaction; contrast the import path which counts inside the tx, repo_bots.rs:612-625); default `max_bots_per_user` 1000 (st-common/src/types.rs:2832); `SOFT_CAP_STATES` excludes archived so create/archive cycles are unbounded; no `check_rate_limit` in create_bot (grep of lines 941-1500); grep finds no global concurrent-engine bound in st-botd/st-sniper (only per-feature semaphores). Prior memory/botd-scaling audit already rates botd NOT SAFE.
- Attack scenario: many free accounts (whitelist off) each create ~1000 paper bots and start them -> botd tasks/subscriptions/DB writes scale N x 1000; concurrent create requests also overshoot the cap.
- Impact: availability of the bot engine (single botd replica).
- Validation needed: staging load test of 1 account x 1000 started paper bots and botd RSS/CPU (not done: no active testing).
- Existing controls: per-user cap, JWT, live bots need funded wallet.
- Remediation: rate limit creation, lower default cap, atomic cap in SQL (advisory lock), global admission control in botd.
- References: CWE-770
- Related: lead botd-scaling

### TRD-009  Config JSON: unknown fields ignored by design, no size/array bounds beyond 1 MiB body; limited numeric validation
- Class: DEFENSE-IN-DEPTH
- Severity: Low   Confidence: Medium
- Evidence: st-common/src/types.rs:1515-1520 ("never add deny_unknown_fields"); validation.rs:108-330 is explicitly "anti-crash bounds only" (percent ranges, exit_tiers<=MAX_STEPS, trading_hours<=4 windows); `sol_buy_amount_lamports` only >0; global body limit 1 MiB (router.rs:760). 165 `deny_unknown_fields` uses elsewhere in repo.
- Impact: stored-JSON bloat, but own-bot only; imported strategies/social shares go through the same validator (config_import.rs, private_chat import path with cap check in tx).
- Remediation: bound list/string lengths in BotConfig.

### TRD-010  Rate-limit failure mode is fail-open for most money-adjacent groups
- Class: DEFENSE-IN-DEPTH
- Severity: Low   Confidence: High
- Evidence: rate_limit.rs:138-146 fail-closed only for AccountDeletion*/Chat*; Trade/Export/etc. admit on Redis error (log only, :391-409). Trade group (shared by manual swaps, rakeback claim, rewards claim) so a Redis outage removes throttle on money endpoints.
- Remediation: fail closed (or local fallback bucket) for Export, Trade, claim endpoints.

### TRD-011  Rakeback + referral payouts: no global "payout <= fee collected" cap; multi-account upline chain can exceed 100% of fee at top tier
- Class: PLAUSIBLE-NEEDS-VALIDATION
- Severity: Low-Medium   Confidence: Low
- Affected: crates/st-gamification/src/referral.rs:31-49 (L1 35% / 50% if Falcon referrer, L2-L5 5/3/1/0.5%), rakeback tiers up to 5000 bps Titan (st-api/src/state.rs:376-384), payouts from hot wallet (routes/gamification.rs:844-1000)
- Evidence: a Titan trader whose 5-level upline is attacker-owned (L1 Falcon) earns 50% rakeback + 50+5+3+1+0.5 = 109.5% of the fee. Mitigations present: self-referral excluded (repo_referral_earnings.rs:33-60 invariant `no_self_referral_commission`), Titan requires $5M/30d volume, wash-trading costs price impact > the ~0.07% margin, payouts only to the user's own wallet, one-in-flight claim index, accrual frozen at fill, reconcile of unconfirmed sends (rakeback_sweep.rs:30-37, gamification.rs claim flow), float checked.
- Impact: slow treasury leakage if a zero-impact wash route exists. Validation: accounting invariant query "paid out per fee > 100%". Remediation: clamp sum of rakeback+referral per fee at <100% and per-account-cluster anti-sybil.
- Related: points farming: paper bots feed `trading_gold` only if gamification counts paper fills — not verified (open question).

### RS-001  Release profile has `overflow-checks` off and unwind panics; money math uses saturating/checked in the paths reviewed
- Class: DEFENSE-IN-DEPTH
- Severity: Informational   Confidence: High
- Evidence: Cargo.toml:304-305 `[profile.release] lto = "thin"` only (=> integer overflow wraps silently, panic=unwind). `as u64`/`as i64` conversions exist in money paths (e.g. pumpfun.rs:1086; rewards.rs:1102 f64 display only). Good practice seen: `checked_lamports` (bot_wallet.rs:783), `saturating_add` in funding checks, u128 intermediates, Decimal for amounts; f64 used only for display. No clippy lints (`arithmetic_side_effects`, `unwrap_used`) configured workspace-wide (Cargo.toml has no `[lints]`).
- Remediation: set `overflow-checks = true` for release of trading binaries (cost small) or enable clippy arithmetic lints on st-engine/st-sniper money modules.

---

## Verified-secure / rejected hypotheses
- REJECTED: user can make backend send funds to arbitrary address. All outflow destinations server-derived (bot_wallet.rs:1893-1915 withdraw -> Main privy wallet; gamification.rs:937-948 payout destination = users.wallet_address; archive_assets.rs `main_ata`; treasury-sweep.yaml TREASURY_HOT_DESTINATION in git).
- REJECTED: user can make backend sign arbitrary instructions. Server assembles all instructions; `/trade/swap/prepare|complete` verifies ed25519 signature over server-stored message bytes (client_signing.rs:1-70 invariant, cosign.rs); pinned pool validated on-chain; `/solana/submit` only relays a tx already signed by its owner.
- REJECTED: managed/imported wallet IDOR. Registration proves ownership through Privy's own wallet list for the caller's DID (managed_wallets.rs:160-185,215-260); trade wallet resolved against caller's rows (`get_by_address(user_id, addr)` managed_wallets.rs:70-88); rewards claim checks parsed pubkey against `all_claimable_wallets` (rewards.rs:1038-1047).
- REJECTED: bot BOLA. Bot routes call `require_owned_bot` with the caller id (bots.rs transition_handler:3903, withdraw, archive, positions...); MCP route policy is deny-by-default with live-wallet moves requiring approval (mcp/policy.rs:1-60); MCP fund/withdraw use idempotency journal (bot_wallet.rs:325-345).
- REJECTED: double-withdraw. Journal-before-chain (`journal_intent`), keyed replay, terminal sweep state machine `sweeping` one-way, advisory lock in archive_assets; concurrent plain withdraws only move funds between the user's own wallets.
- REJECTED: tier-claim race / email spoof: single-use via `UPDATE ... claimed_at IS NULL` in one tx, email from authenticated row (tier_claim.rs:1-30,90-150).
- REJECTED: rakeback double pay: pending INSERT wins before send, unconfirmed parked against signature, reconciler only releases after blockhash dead (gamification.rs:960-1000; rakeback_sweep.rs:30-37).
- REJECTED: webhook forgery: no Privy/Helius/onramper webhook receivers exist in st-api/st-botd (grep); inbound callbacks are the token-gated `/internal/*` and `/admin/*` groups (TRD-003). Deposit "ledger" is informational (ops page `admin_privy.rs`); no internal balance is credited from RPC data, so a malicious RPC cannot mis-credit funds; RPC commitment is `confirmed` for reads, `finalized` for archive/expiry proofs (st-solana/src/client.rs:1038, archive_expiry.rs:109-125).
- Secrets in logs: ExternalApi errors return generic text and URL keys are redacted (st-api/src/error.rs:424-432; st-common/src/http.rs:144-158, redact.rs); st-mcp Config has a hand-written Debug without secrets (st-mcp/src/config.rs:154-171); grep of `info!/warn!/error!` with secret/seed/private_key/passphrase fields found none. DEFENSE-IN-DEPTH: `PrivyConfig`, `SigningConfig`, `JwtConfig`, `AppConfig` derive plain `Debug` with raw secrets (privy.rs:59-60, st-config/src/lib.rs:624, jwt.rs:40) — no current call site prints them (`?config` only in st-mcpd, which is redacted).
- Crypto primitives: AES-256-GCM random 96-bit nonces from OsRng per encryption, DEK per bot (nonce reuse across keys impossible), Argon2id OWASP params, HKDF-SHA256 for shards; no AAD binding of ciphertext to bot id (a DB-write attacker could swap ciphertext/wrapped_dek between bots; needs DB write) — noted, low.
- Unsafe: none in trading crates; only `alloc_track.rs` GlobalAlloc, `libc::{malloc_trim,sysconf,flock}` in st-indexer/st-chlog, and `std::env::set_var` in tests.
- Handler `unwrap()/expect()` counts outside tests: st-api 1/41, st-botd 0/2, st-sniper 0/0, st-engine 3/47, st-signing 0/0, st-solana 0/1, st-users 0/3 (sampled; constants/infallible parses). No panic hook / abort; a handler panic kills only its task (TRD-006).
- Blocking in async: no `std::thread::sleep`/blocking IO found in trading crates outside tests, exception Argon2 (TRD-004).
- On-chain programs: none in repo (no `programs/`, no Anchor.toml; workspace is off-chain only).
- No custodial deposit crediting / confirmation depth issue (see above).

## Dependency advisories (Cargo.lock vs api.osv.dev, 2026-10-27)
solana-sdk 2.3.1 -, solana-rpc-client 2.3.13 -, ring 0.17.14 -, openssl 0.10.80 -, hyper 1.10.1 -, axum 0.7.9/0.8.9 -, sqlx 0.8.6 -, redis 0.27.6 -, reqwest 0.12.28 -, serde_json 1.0.150 -, chrono 0.4.44 -, time 0.3.47 -, zeroize 1.8.2 -, aes-gcm 0.10.3 -, rust_decimal 1.42.0 -, argon2 0.5.3 -, p256 0.13.2 -, tungstenite 0.26.2 -, bytes 1.11.1 -, curve25519-dalek 4.1.3 -.
Hits:
- **ed25519-dalek 1.0.1**: RUSTSEC-2022-0093 / GHSA-w5vr-6qhr-36cc (double-public-key signing oracle). Pulled by solana-sdk 2.x transitive; reachable only if an API signs with attacker-chosen (secret,public) pairs — we sign via `Keypair`, not exposing that API. Not reachable. Informational.
- **curve25519-dalek 3.2.0**: RUSTSEC-2024-0344 (timing variability in Scalar29/`Scalar::sub`; fixed 4.1.3). Transitive via solana/ed25519-dalek 1.x; remote timing on signing not practical. Low.
- **rustls 0.23.40**: RUSTSEC-2026-0285 (fixed 0.23.45), -0346 (Debug leaks TLS secrets, fixed 0.23.46), -0348 (brotli cert decompression up to 1 GiB pre-auth, fixed 0.23.46), -0349 (ServerHello downgrade of later connections to classical KEX, fixed 0.23.46). Reachable on outbound TLS (Helius, Privy, Jupiter); DoS/downgrade need a malicious/compromised peer or MITM. Medium-Low; bump to >=0.23.46.
- **rustls-webpki 0.103.13**: RUSTSEC-2026-0382 (distrusted intermediates accepted; fixed 0.103.16). Outbound TLS verification; bump.
- **tokio 1.52.3**: RUSTSEC-2026-0386 (`AsyncFd::new` I/O safety; fixed 1.52.? -> 1.53.3/1.51.6 series). Not reachable unless AsyncFd used (not in reviewed crates). Informational.
- **jsonwebtoken 9.3.1**: GHSA-h395-gr6q-cpjc (malformed-type nbf/exp skip validation unless required; fixed 10.3.0). Not reachable without the HS256 secret: Claims requires typed exp (st-users/src/jwt.rs:245-246). Informational; becomes relevant only after TRD-002.
(Versions below solana-sdk surfaced via transitive lock entries; two axum/reqwest majors coexist.)

## Coverage
Inspected: st-signing/bot_keystore.rs, privy_authz.rs (header), privy.rs (config/sign paths); st-users/wallet.rs; st-engine/treasury.rs (header+derivation), rakeback_payout.rs (header), executor.rs request validation/fee paths (7540-7900), cosign.rs/client_signing.rs headers; st-api router.rs (all route groups), middleware.rs auth/admin/token gates, rate_limit.rs, routes/{wallets,solana,bot_wallet(fund/withdraw/sweep header),bots(create/transition/caps),managed_wallets,tier_claim,rewards(claim),gamification(rakeback claim),internal_ai(fund/start/pause)}, mcp/policy.rs, ops_view.rs, rakeback_sweep.rs, deposit_ledger.rs header, archive_assets.rs header; st-common/validation.rs; st-config SigningConfig; k8s/frankfurt/apps/*.yaml envFrom, treasury-sweep.yaml; SOPS file history (names + ciphertext-line sha256 prefixes only); Cargo.lock + OSV; unsafe/unwrap/panic greps.
Not inspected in depth: st-sniper bot_engine internals (45k lines), st-copytrade, per-venue builders (raydium/meteora/pump math), Jito/lander retry & idempotency internals, st-wallet-tracker imported wallets, treasury_sweep.rs body (header + manifest only), account_deletion, Privy login/JWT issuance (auth domain), Redis ACLs, botd multi-replica leader guards, migrations beyond wallet/key tables.
Commands: grep/sed/find/git log/git show (read-only) on snapshot and /home/anand/TrenchersAI/solana-terminal; `kubectl get deploy,sts,cronjob -n trenchers -o jsonpath` (envFrom/runAsNonRoot); `kubectl get secret trenchers-secrets -o jsonpath` metadata only (creationTimestamp/resourceVersion/managedFields times; an attempt to also print annotations was rejected by the harness and not retried); OSV POST queries for ~27 crates. Requests to production endpoints: none.

## Open questions needing access or authorized tests
1. Do the committed `.env.frankfurt` values equal live values? (owner-only local hash compare, TRD-002).
2. Prod row counts: `wallets.encrypted_key IS NOT NULL`, `bots.encrypted_secret_key IS NOT NULL` by state (legacy custody exposure). My attempt via ops `db_query` (read-only) was denied by the sandbox; needs explicit permission.
3. Does Privy dashboard policy restrict the app authorization key (allowed programs / transfer limits / key quorum)? Determines blast radius in TRD-001.
4. Whether paper-bot fills award `trading_gold`/quest points (farming) and whether a rakeback+referral > fee invariant exists in accounting_invariants.
5. Staging load test for TRD-008 (1 account x 1000 paper bots).
6. Redis ACL scoping (all envFrom services share one REDIS_URL, so per-service ACL is moot for them).
