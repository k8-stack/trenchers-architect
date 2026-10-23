# R2: Adversarial review of `account-deletion-architecture.md` (rev 1)

**Lens:** compliance (Play, Apple, GDPR, DPDP), product/UX, operability, completeness, scope.
**Reviewer:** R2, 2026-09-12. Read-only. Code checked at `st-wt-deldesign` 49d07600f, `fe-wt-deldesign` ca4cb0ce,
`trenchers-ops` ca56fc5, mobile clone 9671749. Policy pages re-fetched today with curl and extracted to text
(`review/pol/*.txt`). Prod numbers come from read-only aggregate SQL through the Supabase MCP. No PII was read.

Severity scale:
- **BLOCKER:** the design as written fails a store or legal requirement, or cannot be shipped.
- **MAJOR:** real user harm, a compliance claim that is wrong, or an ops trap. Fix before launch.
- **MINOR:** should fix; low risk.
- **NIT:** wording or polish.

---

## BLOCKERS

### R2-B1: Sign in with Apple revocation is modelled wrongly. The fallback is not TN3194.
- **Doc:** §12 row `apple_revoke`: "Privy-held? → ask Privy; else TN3194 manual path | **manual**" (an ops-worked task). §16.1: "Apple: SIWA revocation → `apple_revoke` task (Q-P4)". §22.3 Q-P4.
- **Evidence:**
  - TN3194 (re-fetched from Apple's doc JSON today): "If you don't have the user's refresh token, access token, or authorization code, you must still fulfill the user's account deletion request … To manually revoke the user credentials, follow the steps below: Delete the user's account data from your systems. **Direct the user to [Apple support article 102571]** for your client. **Respond to the credential revoked notification** to revert the client to an unauthenticated state." It also says: "For web services, if an endpoint is registered for server-to-server notifications, Apple broadcasts … `consent-revoked`". https://developer.apple.com/documentation/technotes/tn3194-handling-account-deletions-and-revoking-tokens-for-sign-in-with-apple
  - Apple FAQ: "Apps that support Sign in with Apple should use the Sign in with Apple REST API to revoke user tokens." https://developer.apple.com/support/offering-account-deletion-in-your-app/
  - Privy says `useOAuthTokens` works only with your own OAuth credentials, in React/Expo only (F-compliance-raw §2e).
- **Why it matters:** there is nothing an operator can do "manually". The manual path TN3194 describes is carried out by the user and the app. The design needs (a) in-app copy after deletion that tells the user how to "Stop using Apple ID" for Trenchers, and (b) app handling of `credentialRevokedNotification` / `getCredentialState`, or an S2S `consent-revoked` endpoint. As written, iOS review can fail on the one item Apple names explicitly, and ops gets a task queue it cannot work.
- **Fix:**
  - Make the mobile SIWA decision in P0, not as an open question. Either:
    - (1) configure Privy Apple login with **our own** credentials and capture the refresh token through `useOAuthTokens` at login, store it server-side encrypted, and have the job call `POST appleid.apple.com/auth/revoke` (`executor=auto`); or
    - (2) implement the TN3194 manual path in the app: post-deletion instructions, a `getCredentialState` check at launch, and an S2S notification endpoint.
  - Delete the `manual` executor for `apple_revoke`.
  - Also register the outbound email domain (Resend sender) under "Sign in with Apple for Email Communication". Otherwise every email to an `@privaterelay.appleid.com` address, **including the S8 completion email**, is dropped. Apple: "To send emails to users with private email addresses, you must register your outbound email domains" (https://developer.apple.com/help/account/capabilities/configure-private-email-relay-service).

### R2-B2: There is no guaranteed completion path. Some users can never delete.
- **Doc:** §8.2 `kind: block|wait|auto` items gate `can_commit`. Q-D5: "otherwise they stay a blocker the user resolves manually". §8.2 `POSITION_FROZEN` "wait for graduation". `WALLET_NOT_SIGNABLE` "re-delegate (FE does this silently at login)". `REWARD_CLAIM_IN_FLIGHT` "pending claim older than 10 min goes to ops (it has no reconciler)".
- **Evidence:**
  - **Positions with no consent to sell are a dead end.** F11 (the doc's own fact): "`close_position` needs a live task, and 32 of 39 open live-bot positions are on non-active bots". A user who declines "sell at market" has no manual route to clear `BOT_OPEN_POSITIONS`. Prod today: 29 open live positions on **archived** bots (4 users, all opened before 2026-08-12) and 3 on paused bots. §9.2 W3 drains only "per live bot".
  - **Illiquid tokens loop forever.** W3 "wait for `bot_positions` to empty" has no timeout. A token that is thin but still routable fails sells without meeting the "dead" criterion, so it is never written off and never flat, and the sweep guard never opens.
  - **`POSITION_FROZEN` can go stale.** The block is bounded only by the engine's in-memory 30-minute freeze cap (`st-sniper/src/bot_decision.rs:406`). The DB mirror `migration_state=1` is cleared only by a running engine (`repo_bots.rs:2233-2236`: "restart mid-freeze rehydrates frozen"). If a bot stops mid-freeze, the mirror stays 1 and the block never clears. None exist in prod today; the gap is structural.
  - **`WALLET_NOT_SIGNABLE` has no user remedy.** "FE does this silently at login" means that if it is still failing, nothing the user can do will fix it. Mobile has no matching re-delegation path for legacy wallets.
- **Why it matters:**
  - GDPR Art. 12(3)/17 require erasure within a month, whatever the platform's internal state.
  - Apple: "apps that make it unnecessarily difficult … will not pass review".
  - Play: "If the user needs to take additional steps … this must be clearly outlined, **and a support flow must be available for users to initiate**" (answer/13327111, re-fetched). The doc has no support flow for a stuck blocker.
- **Fix:**
  1. Offer a **non-sell option** for positions: "Move my bots' tokens to my main wallet". That is W4b's token leg. It needs no liquidity and turns a dead end into an `ack` item.
  2. Give every `block|wait|auto` item a **max age** (for example 2h for auto, 30 min for wait). Past it, the item becomes `escalated`, an ops ticket opens automatically, and the user sees: "We're finishing this for you. Request deletion now and we'll complete it within 30 days." Commit is then allowed under the existing S2 platform re-sweep and S3 hold semantics.
  3. Treat a `migration_state=1` row as stale when no engine is running it, or when it is older than the cap plus a margin.
  4. W3 gets a timeout that falls back to the token-transfer leg.

### R2-B3: The legal entity behind "TRENCHERS INC." is unverified. Store submission and the privacy-policy rewrite depend on it, and it is not in P0.
- **Doc:** §15.3 "use the developer name exactly as it appears on the store listing"; §22.4 Q-L1 "the incorporation entity and jurisdiction" (counsel, non-gating). F-mobile-legal-raw §C: "Place of incorporation … UNKNOWN … web search for 'Trenchers Inc' found no registry hit".
- **Evidence:**
  - Play User Data policy (re-fetched): the privacy policy "must include: **Developer information** … The entity (for example, developer, company) named in the app's Google Play store listing **must appear in the privacy policy**" (https://support.google.com/googleplay/android-developer/answer/10144311).
  - Apple 5.1.1(ix): crypto-adjacent apps "should be submitted by a legal entity that provides the services".
  - The live deletion page already publishes "Developer: Trenchers (TRENCHERS INC.)" (verified today).
- **Why it matters:** the privacy policy, the Play web resource, the Data safety form, D-U-N-S for the org developer account, and every counsel question (Q-L1..L5) key off the entity. If "TRENCHERS INC." is not a real registered entity, or is not the Play/App Store account holder, the published page is itself a misstatement.
- **Fix:** move "confirm the legal entity, the jurisdiction, and the exact store developer name" into P0 as a hard gate for P4. Make it counsel's first question.

---

## MAJOR

### R2-M1: The tombstone is not identity-free. Retained rows re-identify it, and §16.2's promise is false.
- **Doc:** §0.1 "identity-free tombstone"; §11 `tier_claim_grants` "**Keep** (email, spent latch)"; §16.2 "Kept … with **no name, email or login attached**".
- **Evidence:**
  - `tier_claim_grants` columns are `email, tier, campaign, claimed_at, claimed_by_user_id` (prod catalog). There are **274 claimed grants**, about 14% of users. Keeping the row keeps plaintext email ↔ tombstone id, and therefore email ↔ every retained ledger and wallet.
  - `wallet_deposits.counterparty` holds the user's own external source wallet: 154 users have one, and for 10 it equals `funding_wallet_address`, their SIWS **login** wallet. The commit NULLs `users.funding_wallet_address` but the same address stays in the retained ledger.
  - `account_deletions.forfeit_ack` stores `scope.wallet` addresses and is kept forever (§11 Audit "Keep").
- **Why it matters:** §16.2 becomes a false statement. Google: "Don't provide misleading or inaccurate information about your data practices". Recital 26 (quoted in F): data that can be attributed to a person by "additional information" is still personal data.
- **Fix:**
  - At commit: `tier_claim_grants.email := HMAC(pepper, lower(email))` and `claimed_by_user_id := NULL`. The latch still works on the digest. Do it now, not "later".
  - Classify `wallet_deposits.counterparty` explicitly. Either justify it under `financial_record` and disclose that "the external wallet you deposited from" is kept, or null it for non-AML scope.
  - Put `forfeit_ack` under `financial_record` retention, not "Keep forever".
  - Reword §16.2 to "no name, email or username; wallet addresses are retained".

### R2-M2: The retention default is "retain until counsel rules". That is not a disclosure, and it fails Apple's standard.
- **Doc:** §11 "The period is set by counsel … **Until counsel rules, the default is 'retain'**"; §16.2 "period per counsel"; the retention sweeper is P5.
- **Evidence:**
  - Apple: deletion "removes the account … along with any data associated with the account that the developer **isn't legally required to maintain**" (re-fetched). That is stricter than Google's "legitimate reasons such as security, fraud prevention or regulatory compliance".
  - GDPR Art. 17(3)(b) needs *Union/Member State* law. Indian PMLA is not a ground for EU users (F §3a). The FE ships de/fr/es/pt-BR locales, which suggests EU targeting under Art. 3(2).
  - There is no FE tax export and no platform TDS deduction (FE grep: no `/tax` usage). So "Indian tax" is a *user* obligation, not a platform retention basis, unless counsel finds otherwise.
  - "Access-restricted" is not implemented. The app connects as `postgres` (§21 #12), and ops has `db_query`/Supabase MCP read access to the same tables.
- **Why it matters:** a privacy policy that says "kept for a period set by counsel" is not a disclosed retention practice. Holding a deleted user's own trades and deposits forever, with no identified legal basis, is the least defensible choice available.
- **Fix:** split `financial_record` by basis before launch:
  - (a) **Other users' money**: `referral_earnings` where D is the source, and rows still behind open claims. Keep, on the basis of the upline's rights and contract.
  - (b) **Platform books**: `fee_ledger`, payouts. Keep for a stated books-of-account period, which counsel confirms but the policy states (for example "up to 8 years").
  - (c) **D's own trades, deposits, `trade_audit`**: keep only if counsel names a law. Otherwise aggregate or erase in S4.
  - Publish a concrete period (competitors: Trojan "Transaction records: up to 6 years"; Axiom "up to 5 years").
  - Either implement access restriction (a separate role or schema, and tombstone rows excluded from `/admin/users` and analytics) or drop the claim.

### R2-M3: "Prepare my account" is a two-visit flow with no notification. "Fully reversible" is false. Cancel silently removes live trading.
- **Doc:** D3 "`closing` (wind-down) is **fully reversible**"; §9.2 W6 "revoke `live_trading_enabled`"; Cancel "returns to `active`. Bots stay archived … nothing auto-restarts"; "Idle `closing` for 30 days auto-cancels, with a notification".
- **Evidence:**
  - W3 sells at market (with consent) and W4 archives bots. Neither can be undone.
  - W6 revokes the ops-granted `live_trading_enabled` flag (`admin_users.rs:193-211`). Cancel never restores it, so a user who cancels after W6 comes back unable to trade live until ops re-grants it.
  - While draining, the user sees only a 10s poll "while open". Closing the tab gives no "ready" signal. 306 of 1,979 users (15.5%) have **no email**, 175 of them X-linked, so for them the "notification" of auto-cancel or readiness cannot be sent.
  - Abandonment path: the user clicks "Delete account" → "Prepare", leaves believing they asked for deletion, and 30 days later the account silently returns to `active`. Under GDPR, that click is an erasure request. Auto-cancel at exactly the 1-month ceiling looks like ignoring it. Play: "Don't create any hidden patterns or undue rigor".
- **Fix:**
  - **Single-visit option:** at "Prepare", collect the typed confirmation, the step-up, the forfeit policy and an optional **user-nominated destination address** for all swept funds. The job then auto-commits when the checklist clears. The user can cancel until commit.
  - If two visits remain, add: a persistent in-app banner ("Deletion in progress · trading disabled · Cancel"), an email when ready, and no silent auto-cancel. Instead, auto-commit or send a final notice.
  - Change the D3 wording to "cancellable; sells and archival already done are not undone".
  - Restore `live_trading_enabled` on cancel. Or don't revoke it in W6 at all: the tombstone gate already blocks everything after commit.

### R2-M4: The S3 funds hold auto-forfeits money nobody acknowledged. The user cannot act; ops cannot move it.
- **Doc:** §10.3 S3: "Excess → `funds_hold` … **Hold auto-releases after 7 days** with an audit line (acknowledged-forfeit semantics)". R2: "No deletion may strand user money without the user knowingly accepting the exact amount". D5: the platform "never sends main-wallet funds anywhere".
- **Evidence:** by definition, the excess is value the user did **not** acknowledge (late cashback, a late sell landing in main, a third-party deposit). After commit the user's sessions are revoked and login returns 410, so they cannot withdraw. Ops has no mandate to move main-wallet funds. Separately, `tier: app` alert delivery to Slack/email has been muted since 2026-08-23 (`docs/architecture/alerting.md`, "TEMPORARY MUTE"). `…FundsHold` would reach only the ops dashboard and a Linear issue.
- **Why it matters:** after 7 days of nobody acting, money is destroyed under an "acknowledged" label. That breaks R2 and §0.4 "Never silently strand money".
- **Fix:**
  - Collect a **refund address** at commit (optional; see M3). During the hold, the job sweeps the excess there, with explicit consent in `forfeit_ack`.
  - With no refund address: email the user if one exists, and extend the hold to the 30-day ceiling.
  - Exempt spam-token airdrops from the S3 comparison: compare SOL plus valued tokens only (see m1).
  - Route `FundsHold` somewhere a human reliably sees it (see M9).

### R2-M5: The step-up check rejects most legitimate users. Privy's cached access token is up to about 55 minutes old.
- **Doc:** D9.3 and §10.1.1: "require `sub == users.privy_user_id` and **`iat` within 10 min**"; §5 "FE->>PV: getAccessToken() (fresh)".
- **Evidence:** Privy docs: "The access token expires generally 1 hour after the JWT was issued." `getAccessToken` "will also automatically refresh the user's access token **if it is nearing expiration** or has expired" (https://docs.privy.io/authentication/user-authentication/access-tokens). A cached token is returned for most of its hour, so a 10-minute `iat` window fails roughly 80% of first attempts on web and Expo.
- **Fix:** accept any unexpired Privy access token with `sub == DID`; the proof is "a live Privy session", which is what D9 argues anyway. If true re-authentication is wanted, trigger a Privy re-login (email OTP / OAuth) in the flow; Apple explicitly allows "entering a code from an email". Add this to the E-experiments.

### R2-M6: The allow-list gate runs before the tombstone gate. Other tabs get 403 instead of 410, and the erased email is re-written.
- **Doc:** D7 and §13.1: "`verify_privy` branch 1, branch 2 … refuse **before any side-effect write**"; §10.1 "delete the `login_whitelist` rows for the email and funding wallet" at commit; §13.4 "You can create a new account shortly."
- **Evidence:** `crates/st-api/src/routes/auth.rs:198-247` runs `fetch_identity`, then `whitelist_repo.is_allowed(...)`. When that is false it calls `record_request(kind, email|wallet)`, a DB write of the email, and returns 403 "not on the access list". All of this happens **before** `service.verify_privy` (`:257`), where the doc puts the 410. The refresh route re-checks the allow-list the same way (`:595-620`).
- **Why it matters:**
  - (1) Every other tab or device re-exchanging after commit gets 403, not 410. The FE's 410 → `logout()` loop (§13.3) never fires. The FE may keep retrying, and it shows "request access" instead of "account deleted".
  - (2) Each attempt re-inserts the deleted user's email as a pending access request, and ops can one-click approve it. S7 cannot catch it after the manifest is nulled.
  - (3) With the wall enforced in prod, R4's "brand-new user" is really "not on the access list". The §13.4 copy is wrong.
- **Fix:** resolve the DID against a tombstone (`privy_user_id` lookup) as the first step of `/auth/privy` and `/auth/refresh`, before `fetch_identity` and the allow-list. Or keep the whitelist rows until S6. Change the return-user copy to "you'll need to request access again" while the wall is enforced. Add the pending-request table to the S7 resurrection sweep.

### R2-M7: The external-store coverage misses stores, and the "logs ≤ 30 days" disclosure is false.
- **Doc:** §12 task list and age-out row; §16.2 "Logs and backups: Age out on fixed schedules (**logs ≤30 days**; backups per provider)".
- **Evidence** (B master table plus re-checks):
  - **waitlist-v3 Postgres** (B #31: email, referral graph, survey with twitter handle and UA): absent from §12. The same person keeps receiving waitlist or marketing email after "deleting their account".
  - **Google Workspace mailboxes** (B #24): support@ handoff previews from chatwoot-bot and st-support (`chatwoot-bot.py:701-716`), ops `DeskEmail`, and the off-app deletion requests themselves. Kept forever and not listed.
  - **Azure App Insights** (st#2144 / fe#4730 still OPEN today; B #18: IP, user_id, username, 90-day retention). Not listed. When it merges, the ≤30-day claim is false.
  - **GlitchTip issues** are kept forever, and Slack workspace retention is unspecified (§12 notes both). The blanket "≤30 days" is already false.
  - **st-support backups:** §21 #6 fixes the CronJob but not the missing `support-backups-30d` lifecycle rule (B §7b). Once backups work, deleted support data persists in them forever.
  - **Chatwoot contacts not keyed by UUID:** Telegram and Discord contacts where the user typed their email (B §7a). The UUID lookup won't find them.
  - **ops `ChatDayRollup.watchList`** ("who, why"), the `ChatIssue.userCount` recount, and Holmes `Investigation` text (B §8). Not in the §12 ops row.
  - **ops desk sync resurrects tombstones:** `trenchers-ops/src/lib/desk.ts:142-189` upserts one `DeskContact` per `/admin/users` row. §13.1 keeps tombstones visible to ops, so the purge is undone on the next sync.
  - **Analytics resurrection:** st-api `analytics.rs` sends server-side PostHog **and Mixpanel** captures for user `TradingEvent`s, and other devices emit FE events until their 401. A person deleted in S5 is re-created by any later event. S7 covers only Postgres and the leaderboards.
  - **Redis `botcmd:{region}` stream** (user_id and amounts, no TTL, MAXLEN about 10k; B #4) and **Cloudflare** logs: not listed, age-out only.
  - **Staging/testing copies:** B's open question "do prod and staging share a Privy app?" is unanswered. Testing tenants seed staging emails into the `login-allowlist-seed` ConfigMap.
- **Fix:**
  - Add tasks: `waitlist` (erase-by-email through a small waitlist-v3 internal route, or manual), `mailbox` (manual; set a Workspace retention rule for support/team labels), `app_insights` (purge API, or age-out at ≤30d before merge).
  - Create the support-backups lifecycle rule.
  - Search Chatwoot by email as well as identifier.
  - Have desk sync skip accounts where `account_state != 'active'`.
  - Order the PostHog/Mixpanel tasks after S7 and re-run them in S7. Drop `$set` for excluded users in `analytics.rs`.
  - Rewrite §16.2 with the real per-store periods.

### R2-M8: The manifest is nulled while manual tasks still need it, and ops-path proof is erased by the Chatwoot task.
- **Doc:** §10.3 S8 "**null manifest**; `manual` tasks may still be open". §6: ops path "forfeits must be recorded as acknowledged by the user **in the support ticket** (ticket id stored)". §12 `chatwoot` task deletes the contact and transcripts.
- **Evidence:** `slack_linear_manual` redaction needs the email or username to find messages (ops files Linear issues with `userEmail ?? userId`, `chat-issue-linear.ts:99-104`). After S8 nobody has the email. For ops-initiated deletions, the only record of the user's forfeit acknowledgement lives in the Chatwoot conversation or mailbox thread, which the job then deletes.
- **Fix:**
  - Keep a minimal, restricted manifest (email, username, X handle) until **all** tasks are `done`, with a hard 30-day cap after which it is nulled regardless.
  - For the ops path, copy the user's acknowledgement text and a hash of the ticket into `forfeit_ack` before the Chatwoot task runs. Or exempt the deletion-request conversation and retain it under a disclosed "deletion request record" class, which the live page already promises ("the requesting email and the date").

### R2-M9: The off-app path, admin endpoint and MCP tool are open to social engineering. There is no legal hold.
- **Doc:** §15.3 "give an off-app path for **every** login method: email-verified request → ops runbook"; §6 `POST /admin/users/{id}/deletion`; §17 MCP tool `platform_delete_user` (mutating, "confirm first").
- **Evidence and gaps:**
  - **Some users can't be verified by email.** X-only and wallet-only users have no email (306 users). Apple Hide-My-Email users can't send *from* the relay address, and our replies to it are dropped unless the domain is registered (B1). "Email-verified" is impossible for these groups.
  - **Accuracy.** X and wallet users *can* sign in on web and self-serve. Play only needs Android's login methods (email, Google, X), and all of them exist on web. So the ops path is really for lost access and Apple-only users. §16.1 overstates the need.
  - **The ops path has no wind-down and a weak forfeit.** It is unclear whether ops can start `closing` with sell consent. "Forfeit acknowledged by email" is a weak record for destroying money.
  - **AI-agent hazard.** The ops MCP runs in agent sessions (the ops-box RC session, and Holmes) that also read untrusted support transcripts (`chats_transcript`, `support_*`). A mutating, irreversible `platform_delete_user` reachable by an agent is a prompt-injection path: "please delete my account…" in a transcript.
  - **No legal or fraud hold.** There is no state for a user under a fraud investigation (for example referral or rakeback abuse), an open dispute or support case, or a law-enforcement or FIU request. GDPR 17(3)(e) (legal claims) and FIU 2023 para 9.5 ("retained until … the case has been closed") both need a pausable deletion.
- **Fix:**
  - Write a verification matrix per login method:
    - email/Google: a code sent to the address;
    - X: a DM from the linked account to the official account;
    - wallet: a signed message;
    - Apple relay: a code sent from a registered domain;
    - otherwise: refuse with an Art 12(6) explanation.
  - The ops path refuses non-dust forfeits and sends the user to self-serve or withdrawal.
  - Remove `platform_delete_user` from MCP, or require two-person approval in the ops UI.
  - Add `legal_hold` (ops-set, reasoned, audited). It blocks commit with a neutral message and SLA, and never blocks longer than the law allows without telling the user.
  - Warn in step 1 when the user has an open support conversation.

### R2-M10: The interim store fallback isn't credible as written. A cheaper MVP exists.
- **Doc:** §20: "if a mobile build must ship before P2/P3 land, P1 alone is compliant *only* with the P3 tasks run as `manual` executor rows".
- **Evidence:** P1 has no wind-down (P2). Users with running live bots or funded bot wallets stay blocked by `auto` items nobody executes, and `BOT_WALLET_TOKENS` or retired-wallet value has no user route at all (F12). Prod has 43 users with active live bots and about 35 with live bot balances over 0.001 SOL (cached). P0+P1 alone is about 3.5 engineer-weeks, plus the counsel gate, which is unscheduled.
- **Why it matters:** "compliant" is claimed for a configuration that permanently blocks the money-heaviest users.
- **Fix:** define the store-MVP explicitly:
  - (1) Tombstone commit, identity scrub, session revocation, the 410 gate, the PG register purge, and Privy delete last.
  - (2) Preflight that blocks platform-sweepable value with an **ops-assisted wind-down** ticket. This is acceptable: Apple lets 5.1.1(ix) apps use "additional customer service flows to confirm and facilitate", and Play allows "additional flows" for financial services.
  - (3) External stores as `manual` tasks with a runbook.
  - (4) SIWA per B1.
  - (5) Rewritten page and privacy policy, and in-app links.
  - (6) A completion receipt (M11).
  - P2 automation follows once volume justifies it.

### R2-M11: Completion confirmation is missing for users without email. §16.1 claims it is met.
- **Doc:** §16.1 "Apple: tell duration + confirm completion → 202 carries `sla_days`; S8 completion email; **status visible until sign-out**". §5 and §15.1: signOut right after the 202.
- **Evidence:** Apple FAQ: "Inform the user how long it will take … and **provide a confirmation when the deletion has been completed**" (re-fetched). 306 prod users have no email. The user is signed out at the 202, so "status visible until sign-out" means about zero seconds. S8 also waits on vendor-async tasks (Mixpanel up to 30 days), so for everyone the "completion" email may be far later than "usually within an hour".
- **Fix:**
  - Return a receipt token in the 202 and add an unauthenticated `GET /deletion-status/{receipt}` page, shown and bookmarked on the Done screen, which the app can also poll.
  - Define "complete" as "our systems erased and processors instructed". Track vendor confirmation separately so S8 and the email aren't held for weeks.
  - Also send a "deletion started" email at commit where an email exists. §18's "completion email as a takeover signal" arrives after Privy deletion, which is too late to be a signal.

### R2-M12: Alerting and paging don't match reality.
- **Doc:** §17 alerts `tier: app`; `…Stuck` > 7d "critical + `pager: push`"; `…FundsHold` "any hold → ops".
- **Evidence:** `docs/architecture/alerting.md` says `tier=app` Slack/email delivery has been routed to `null` in prod since 2026-08-23 (the "TEMPORARY MUTE"); only ops-webhook and GlitchTip/Linear receive it. The same doc says "The phone/push allowlist was narrowed … to an explicit opt-in". Paging a human at night because a 7-day-old deletion is waiting on Mixpanel is the wrong tool for a 30-day legal clock. Meanwhile the money-affecting `FundsHold` gets no guaranteed human delivery. Also, vendor tasks (PostHog runs off-peak or weekends; Mixpanel up to 30 days) will trip the 24h `Stuck` warning on routine deletions.
- **Fix:**
  - Add a deletion queue page in trenchers-ops with SLA countdowns, plus a daily digest (Slack infra channel or email) that is not gated on the app-tier mute.
  - `FundsHold` and `escalated` blockers (B2) open a Linear issue with a due date.
  - Never page. Escalate at day 20 of 30.
  - Measure `Stuck` against "auto steps excluding vendor-confirmation".

### R2-M13: Mobile section gaps.
- **Doc:** §15.2.
- **Evidence and gaps:**
  - (a) **No 410 handling for remote deletion.** When a user deletes on web while signed in on Android, the app's Privy bridge (`use-privy-auth-bridge.ts`) re-exchanges and gets 410. §13.3's loop is specified for web only.
  - (b) **AsyncStorage survives remote deletion.** `signOut()` wipes only SecureStore (F-mobile A.9). A remote deletion leaves every AsyncStorage key. TN3194 requires deleting "Any user-related data store … on disk in the native app".
  - (c) **Key export doesn't exist on mobile** (`backup-step.tsx:12-21`), so the checklist's `export_key` resolution must be hidden or deep-linked there.
  - (d) **The copy is wrong.** The existing sheet and page say "signed out immediately … removed".
  - (e) **X credentials.** 5.1.1(v): "include a mechanism to revoke social network credentials", and the README flags it as unverified for Privy-held X tokens. Only Q-P4 mentions it.
- **Fix:** add (a) through (e) to §15.2 and to the P4 checklist.

### R2-M14: No data export before deletion (portability, and Indian tax records).
- **Doc:** absent. Step 1 lists what is deleted, but offers no "download first".
- **Evidence:** the backend has `/tax/export/schedule-vda` (`router.rs:703-707`), but FE grep finds no `/tax` usage and no CSV download. After deletion the user can't reach their trade history, yet Indian users must report VDA trades in Schedule VDA (the feature exists for that reason). GDPR Art. 20 is a separate right, and pre-deletion export is standard user expectation (Phantom tells users to back up first).
- **Fix:** in step 1, "Download my trade history (CSV / Schedule VDA)" using the existing route, plus a JSON profile export if cheap. Non-blocking.

---

## MINOR

- **R2-m1 (§8.3, §15.1): forfeit acknowledgement friction, and spam-token drift.**
  - Memecoin wallets hold dozens of dust or spam tokens. "The exact forfeit … lines as checkboxes" could mean 30+ checkboxes, which is undue rigor.
  - Unsolicited spam-token airdrops, which are routine on Solana, add new `WALLET_TOKEN_BALANCE` items between preflight and commit. That produces digest-mismatch 409 loops and false S3 funds holds.
  - Fix: at most 3 grouped checkboxes (SOL total, valued tokens total, "everything else listed"). Bind the digest to SOL plus valued tokens only, and exclude prices and unpriced mints.
  - Offer "close empty token accounts" (user-signed) to reclaim rent.
- **R2-m2 (D10, §7.4): the retired-username digest is pseudonymous personal data.**
  - The controller holds the pepper, and usernames are enumerable (public leaderboards, X handles).
  - `retired_at` is stamped in the same transaction as `deleted_at`, which links the digest to the tombstone.
  - Fix: truncate `retired_at` to the month (or drop it), document the legitimate interest (referral-link hijack), and disclose. Acceptable once that is done.
- **R2-m3 (§11 Access): `login_whitelist` rows are keyed on identity, not on the account** (C §229: "shared across accounts").
  - Deleting by email or funding wallet can lock out another active account that shares the entry.
  - Fix: delete only when no other active user matches.
- **R2-m4 (§7.2): PII kept in `account_deletions`.**
  - `last_error` can echo vendor responses containing the email (for example "contact … not found") and is kept forever.
  - The manifest has no cap if the job never completes.
  - Fix: scrub `last_error` at completion, and hard-cap manifest life at 30 days.
- **R2-m5 (§1.3, §16.1): the DPDP Rule 8(3) wording is overstated.**
  - The rule is "a minimum period of one year **from the date of such processing**", for Seventh Schedule purposes (State use). It is not "1 year after deletion".
  - §16.1 claims the rule is covered by "log classes exist", but no log class exists: Loki is 7d, Tempo 48h, and every Erase-class table has no retention class.
  - The §1.3 PMLA summary conflates s.12(3) (5 years from the transaction) with s.12(4) (5 years after the relationship ends). The 2026 FIU guidelines also require IP, device and geo data plus tamper-proof trails.
  - Fix: reword, and add a 2027 work item: an Erase → restricted-vault option per register entry, for Indian scope.
- **R2-m6 (§15.3, P4): the store forms are not in scope.**
  - Missing items: the Play Data safety "Data deletion" answers, the App Store privacy "nutrition label", and a web-app link to the privacy policy (FE grep: 0 links).
  - Play also requires "the app name … in the privacy policy". Add these to P4.
- **R2-m7: no optional deletion-reason survey or funnel metric.**
  - Adding one gives product churn insight. It must be non-blocking and stored aggregate-only, not linked to the tombstone.
- **R2-m8 (§9.1): closing allow-list gaps.** SOL→USDC swaps are refused (the input mint is SOL), so a user can't convert before a USDC withdrawal. Allow swaps whose output is SOL or USDC.
- **R2-m9 (§14.3): "Deleted user" per-referee rows.** These still show the upline the deleted person's ongoing volume history, and the upline knows who they referred. Fold them into "Deleted accounts (n)" totals.
- **R2-m10 (§12, `slack_linear_manual`): Slack retention.** Only webhook posts are undeletable. Bot-token posts can be removed with `chat.delete`. Workspace retention above 30 days breaks the 30-day promise, so set it to 30 days or less for support channels, or disclose it.
- **R2-m11 (§22.4): GDPR Art. 27 EU representative.** Add it as a counsel question. The de/fr/es/pt-BR locales are an Art. 3(2) targeting signal.
- **R2-m12 (§15.1): "also clear this device" is optional.**
  - Make it the default. TN3194 and GDPR expect local user data deleted.
  - Keep the session-wallet guard.

## NIT
- §13.4 copy "create a new account **shortly**": during a funds hold, "shortly" means up to 7 days (or 30 after M4). Say so.
- §12 lists ops `AuditLog` user refs as purged, but §17 says AuditLog records ops-initiated deletions, and B says RETAIN. Pick one (retain, pseudonymous).
- The Q-D8 typed token is "DELETE" in 10 locales. ru/uk users must switch keyboard layout. Also accept the locale's word server-side (the server token is the real guard anyway).
- The runbook needs lines for minors (a parent's request), deceased users (heirs want **funds**, not deletion: route to recovery), and DPDP s.14 nominees (from May 2027).
- §8.2 `POSITION_FROZEN` "wait for graduation" misstates the mechanism. It is bounded by the engine's 30-minute freeze cap; see B2 for the stale-mirror case.

---

## Scope: gold-plating that can be cut or deferred
1. **WS kick channel, dedicated subscriber and 30s reconcile sweep (§13.2).** Defer. The HTTP 401s everywhere, the upgrade-time `auth:revoked` GET and bots already stopped leave a stale socket with almost nothing private to stream. This also avoids a new pub/sub consumer on a stack with an OOM history.
2. **Mixpanel task.** Drop Mixpanel (Q-D6) and remove both the FE and server (`analytics.rs`) legs.
3. **CH `wt.user_*` and Phoenix tasks.** Confirm empty or a 30d retention and mark them `not_applicable` at build time rather than building them.
4. **P2 new money legs (W4b/W4c/W4d, auto-claims)** for about 35 users. Ops-assisted first (M10); automate later. Keep only the token-transfer leg if B2's non-sell option is adopted, since it is the one leg that unblocks users.
5. **§7.5 RESTRICT migrations.** Worth doing, but decoupled from the deletion critical path: the design never deletes `users`. Don't let them gate the store MVP.
6. **Privy `user.deleted` webhook alert (§18).** Drop it.

## Missing (not gold-plating)
Data export (M14), legal hold (M9), completion receipt for no-email users (M11), refund address (M4), non-sell position option (B2), a deletion-reason survey (m7), the store forms (m6), and the entity gate (B3).

---

## CONFIRMED (checked and holds)
- **Google Play quotes in §1.2 are accurate** (re-fetched answer/13327111 and 10144311):
  - an in-app path and a web resource;
  - "Temporary account deactivation, disabling, or 'freezing' … does not qualify";
  - retention allowed only if disclosed "for legitimate reasons such as security, fraud prevention, or regulatory compliance";
  - processors: "delete the data from your own servers and request the service provider to do the same";
  - "reasonably quick period of time";
  - highly regulated industries may use "additional flows".
- **Apple quotes are accurate** (re-fetched): in-app initiation; "only offering to temporarily deactivate … is insufficient"; reauthentication and confirmation steps are allowed, while "unnecessarily difficult … will not pass review"; UGC shared with others included; SIWA "**should** use the REST API"; manual or slow deletion OK if the duration is told and completion confirmed. The doc's use of "must" for SIWA elsewhere is stricter than the text, but review enforces it.
- **D3 "no post-commit grace period" is compatible with Apple.** Apple even requires an immediate option wherever deletion is scheduled.
- **Tombstone + erase is the right model.** Hard delete is blocked or destructive; freeze doesn't count.
- **Privy delete last, behind a fresh funds check, is right.** Never trigger it on the `user.deleted` webhook (merge semantics).
- **Blocking commit on platform-sweepable value is acceptable to reviewers *only* with a bounded escalation path** (B2). iOS is paper-only (`LIVE_TRADING_AVAILABLE = Platform.OS !== 'ios'`), so iOS reviewers will only ever see the fast path.
- **Requiring a live Privy session for commit is policy-compatible.** Apple allows reauthentication. Only the `iat` window is broken (M5).
- **Apple-only (iOS) users** don't need the Play web resource: Android shows no Apple login, and Play needs Android methods only. They are covered in-app; lost-device cases need the verified off-app path (M9).
- **Sending the completion email to the scrubbed address is lawful.** It is purpose-bound, CCPA 1798.105(c)(2) allows a confidential record of the request, and it is disclosed. The Resend 30d copy must be disclosed and the relay domain registered (B1).
- **The transient manifest is fine,** given a hard cap (m4) and a life that covers the manual tasks (M8).
- **Erasing `login_whitelist` is fine** (m3 caveat).
- **Keeping referral edges and `referral_earnings` rows where D is the source** is defensible: they are other users' money and the invariants depend on them.
- **The live `docs.trenchers.ai/delete-account` still carries the three false claims** ("destroys the keys", "non-custodial", "do not retain … trade history"). Its off-app option covers only "email, or Google" (re-fetched today).
- **Mobile deletion still 404s** (`/me` is GET only at `router.rs:182`). The mobile repo is 4 commits with no EAS config, so submission is not imminent. There is time to do the MVP properly.
- **`POSITION_FROZEN` is normally short-lived** (engine 30-minute cap; 0 frozen positions in prod today). The risk is only the stale DB mirror (B2).
- **No stuck in-flight money today:** 0 `rakeback_claims` pending/sent and 0 non-terminal `bot_funding`. The B2 escalation is for the structural case.
