# F. Account deletion (TRE-3503): frontend, mobile, compliance evidence base

Researched 2026-09-12. Read-only. Sources: FE `/home/anand/TrenchersAI/fe-wt-deldesign` (origin/dev ca4cb0ce), backend `/home/anand/TrenchersAI/st-wt-deldesign` (49d07600f, API conventions only), mobile `TrenchersAI/trenchers-mobile` (shallow clone in scratchpad), `TrenchersAI/waitlist-v3` (serves docs.trenchers.ai), `early-access-page`, `waitlist-v2`. Excluded branch `claude/pensive-darwin-598ovk` and PRs st#2150 / fe#4751 were not looked at.

Tags: VERIFIED = read in source at the cited line, or fetched live. INFERRED = reasoned, not proven. SECONDARY = quoted from a non-primary source. COUNSEL = a question for lawyers.

Layout: s0 summary. Part 1 frontend. Part 2 mobile, legal pages, jurisdiction. Part 3 requirements checklist, risks, open questions. Appendix A has the raw mobile, legal and jurisdiction findings. Appendix B has the raw compliance findings with verbatim policy quotes and URLs.

## 0. Summary

1. **Where it goes in the web app.** "Settings" in the account menu opens the Base UI **Platform Settings dialog**. It has 19 tabs and no Account group, and it has no URL. The `/settings` page exists but nothing in the nav links to it. **Put the flow in both places:** an "Account" group in the dialog for the in-app path, and `/settings/...` as the canonical URL. That URL already shows a sign-in card to signed-out users.
2. **Reuse:** the live-bot type-to-confirm gate (`lib/live-confirm-ceremony.ts`), the server-minted single-use confirm token (`POST /bots/live-confirm`), idempotency keys, and the migration wizard (`wallet-migration-modal.tsx` + `lib/wallet-migration-flow.ts`) as the model for a funds preflight. The wizard derives steps from server reads and treats "unknown is not zero". Base UI Dialog handles a11y. There is no danger button variant.
3. **Funds are spread over up to 6 wallet kinds:** main, managed, imported, legacy agents, per-bot, and the browser session wallet (IndexedDB, not server-signable). Only the main wallet can withdraw externally (SOL/USDC only), and only the main wallet's key is exportable. The withdraw drawer, Manage wallets and the rewards tab cannot be opened from a link. Portfolio wallets, bot dashboards and the terminal can.
4. **Re-creation hazard (backend, VERIFIED).** `/auth/privy` auto-creates a new user for a known Privy DID when no row exists. If the Privy user or any device's Privy session survives deletion, the account silently comes back.
5. **Mobile.** Expo/React Native with Privy, never shipped. It already has Profile > Account > Delete account (warn-not-block, type "DELETE") calling `DELETE /me`, which **does not exist**. **iOS offers Sign in with Apple, but the web does not.** Apple token revocation is therefore in scope, and Privy documents no revocation on user delete.
6. **Public page.** docs.trenchers.ai/delete-account is live (Play web resource, "Developer: Trenchers (TRENCHERS INC.)"). It contradicts Privy's soft-delete behaviour ("destroys the keys"), covers only email/Google users, and claims no trade history is kept. The privacy policy is a waitlist placeholder with no retention section. The web app never links it.
7. **Jurisdiction.** The self-declared entity is "TRENCHERS INC.". Where it is incorporated is UNKNOWN. The team is in IST (INFERRED, strong), and the backend computes Indian VDA tax (VERIFIED). So DPDP very likely applies. Whether PMLA/FIU-IND applies is a COUNSEL question. If it does, 5-year retention overrides erasure for the relevant records.

## Part 1 - Frontend (trenchers_fe @ origin/dev ca4cb0ce, read-only)

Legend: VERIFIED = read in code at the cited line. INFERRED = reasoned from code/docs, not executed.

### 1.1 Settings surfaces - where "Delete account" fits

There are THREE account-ish surfaces, and the obvious one ("Settings" in the account menu) is not a route.

| Surface | File | How reached | Notes |
|---|---|---|---|
| Account menu (desktop navbar, bottom status strip, mobile hamburger) | `src/components/account-menu-dropdown.tsx:95-150` (rows: Profile, Manage wallets, Settings, Feature updates, Support, Log out) | Account icon, `navbar.tsx:410-447`, `app-bottom-status-strip.tsx:491-529`, `mobile-menu-drawer.tsx:141-282` (same handlers as desktop, `navbar.tsx:494-523`) | VERIFIED. Logout row is styled `variant="logout"`. |
| Platform Settings DIALOG | `src/components/platform-settings-dialog.tsx` (lazy shell) + `platform-settings-dialog-content.tsx` | Account menu "Settings" -> `setSettingsDialogOpen(true)` (`navbar.tsx:432-435`, `app-bottom-status-strip.tsx:515-518`) | VERIFIED. Base UI `Dialog`. 19 tabs in 5 groups: Trading / Notifications / Trackers / Display / Platform (`platform-settings-dialog-content.tsx:98-170`). No Account group. Tab switch is a `switch` (`:556-604`). Accepts `initialTab?: SettingsTabId` for deep-link-by-prop (`:92-96`, re-applied each open `:717-724`) - NOT URL-addressable. Desktop two-pane; below `lg` a list -> pane with Back (`:806-889`). Search filters tabs by translated labels + English `*_SEARCH_TERMS`. |
| `/settings` PAGE | `src/pages/settings-page.tsx` | Route `main.tsx:338` inside `<AuthGuard><AppLayout>`; lazy chunk `route-chunks.ts:123`. NOT linked from any nav/menu (grep for `navigate("/settings"`, `to="/settings"` returns nothing) - deep-link only | VERIFIED. "Phase 6 ... deliberately thin" (`:5-8`): Username/referral section, Connected wallet, Session (JWT expiry), AI 24h spend, Sign out (red button `:164-180`). Local `Section`/`Row` helpers (`:522-550`). User-scoped path (`lib/auth-redirect.ts:50-57`): signed-out visitors keep the URL and see `SignInRequiredCard` in place, then the page resolves in place after login (`docs/privy-auth.md` "Public app"). |
| Profile dialog | `src/components/profile-username-dialog.tsx` | Account menu "Profile" | VERIFIED: has an "Account" heading (email, wallet, link X) `:354-422`. |

Recommendation (design input, INFERRED): two entry points, one component.
- In-app path (store requirement "easy to find"): add an **Account** group (e.g. "Account & data" -> "Delete account") to the Platform Settings dialog, placed LAST (below Platform). This is where the account menu's "Settings" lands on desktop, bottom strip and mobile hamburger.
- URL path (Google Play "web link resource", support replies, mobile app hand-off): make `/settings` the canonical URL, e.g. `/settings/delete-account` or `/settings?section=delete-account`, rendering the same flow. `/settings` already gets the signed-out sign-in card for free. If the flow must be readable signed-out (Play wants the web page to explain what is deleted/kept), add a standalone public route outside `<AuthGuard>` like `/update` and `/arena` (`main.tsx:224-266`), or host the explainer on docs.trenchers.ai next to `/privacy` and link into `/settings/...` for the action.

### 1.2 Design-system components to reuse

- **Dialog library: Base UI** (`@base-ui/react ^1.5.0`, `package.json`). `Dialog` is used in ~40 files; also `Popover`, `Tooltip`, `Drawer` (1), `Tabs` (1), `Toast`, `ScrollArea`, `Button`. No `AlertDialog` anywhere (grep). Base UI Dialog gives focus trap, Esc, `Dialog.Title`/`Dialog.Description` (used as `sr-only` in settings dialog `:765-770`).
- **Buttons**: `src/ui/button.tsx` variants `default` (blue gradient), `surface`, `tour-card` (`:5`, `:34-38`). **No danger/destructive variant.** Destructive buttons are ad-hoc red Tailwind: `border-red-500/30 bg-red-500/10 text-red-300` (settings sign-out `settings-page.tsx:176`), `border-red-400/30 bg-red-500/15 text-red-200` (`delete-bot-confirm.tsx:79`). Design system rule: new hue -> justify it (`docs/design-system.md` s9). A deletion design should either add a `danger` variant (and update `docs/design-system.md` in the same PR per repo policy) or reuse the delete-bot red.
- **Motion**: `lib/dialog-motion.ts` (`DIALOG_BACKDROP_MOTION_CLASS`, `DIALOG_POPUP_MOTION_CLASS`, `DIALOG_CUSTOM_*_ENTER_CLASS`); reduced-motion escape required (`docs/design-system.md` s8).
- **Toasts**: two APIs. `useToast().push({severity,title,body,ttl_ms})` (`hooks/use-toast.ts:11`, used in settings `settings-page.tsx:343-360`); imperative `appToastManager.add({type,title,description})` (Base UI Toast; used by `signOut` `auth-context.tsx:227-233` with hard-coded English "Signed out").
- **Onboarding step chrome** (`onboarding-step-header.tsx`): `OnboardingErrorAlert`, `OnboardingPrimaryButton` with pending spinner + `aria-busy` (`docs/privy-auth.md` s5) - good pattern for a multi-step wizard.

### 1.3 Existing destructive / ceremony patterns (reuse candidates)

| Pattern | File:line | What to reuse | Caveat |
|---|---|---|---|
| **Type-to-confirm (live bot)** | `src/lib/live-confirm-ceremony.ts:22-64` (`confirmationMatches` trims + lowercases; `canStartLiveBot` folds `busy` into the gate); input `components/ai-agent/confirm-live-bot.tsx:506-523` (`autoComplete="off"`, `spellCheck={false}`, `aria-label`) | Pure, tested gate function; "a moment of attention, not a spelling test"; `busy` blocks double-submit | Copy is hard-coded English (`typeToConfirmPrompt` `:30-32`); deletion copy must go through i18n (10 locales, build-gated). |
| **Server-minted single-use confirmation token** | `POST /bots/live-confirm` -> `routes::bots::mint_live_confirmation` (`st-wt-deldesign/crates/st-api/src/router.rs:411-413`); FE `lib/commit-live-bot.ts` mints it BEFORE the create (`docs/ai-agent.md` s"AI live spawn") | Exact shape for deletion: preflight/confirm endpoint mints a short-lived token bound to the typed confirmation; the DELETE requires it. "None of this is the guard" - server enforces. | - |
| **Idempotency key per logical action** | `lib/idempotency-key.ts:73` `newIdempotencyKey()`, held in a ref across retries (`docs/ai-agent.md`) | Deletion request should carry one so a lost response + retry does not double-run. | - |
| **Multi-step drain wizard with preflight header** | `components/wallet-migration-modal.tsx` + pure `lib/wallet-migration-flow.ts` (`deriveMigrationSteps`), described `docs/bot-wallet.md` "Migrate everything modal" | Closest existing thing to a funds preflight: header "N bots - M open positions - pool X SOL - needs K approvals"; steps Stop -> Close positions (incl. write-off of unroutable "dead" positions) -> Migrate -> Retire (drain to exact 0 minus 5000-lamport fee); step state DERIVED from server reads (close/reopen resumes); "unknown is not zero" - a failed per-bot read blocks Approve instead of reading as empty | Built for legacy agents-wallet decommission; per-bot-wallet flag-gated. |
| **One-click runner + one confirm** | `stores/force-retire-store.ts`, `lib/agents-force-retire.ts`, `components/force-retire-confirm.tsx:1-60`, app-wide `force-retire-resume-host.tsx` | "One confirm before start(), no per-step approvals after it"; localStorage latch survives reload; cross-tab `storage` delegation; `stuck` state with Retry | Confirm is hand-rolled `role="dialog"` (see a11y). |
| **Delete bot confirm** | `components/ai-agent/delete-bot-confirm.tsx:16-88` (used by `bot-unit-card.tsx:965`, `bot-dashboard/bot-control-bar.tsx:460`); gated to archived bots only ("active agents must Archive first") | Visual language for "permanent delete" (sad cube hero, red CTA, "This cannot be undone") | Hand-rolled overlay: `role="dialog" aria-modal`, backdrop click cancels, but no focus trap / Esc / focus return (INFERRED from markup - no Base UI). English-only. |
| **Export private key gate** | `components/wallets-manage-dialog.tsx:328-381` (`exportableAddress` via `pickMainEmbeddedWallet`, closes our dialog then opens Privy's sheet next tick) | "Export your key before deleting" step | Only the Privy MAIN embedded wallet is exportable in-app (table in `docs/privy-auth.md` "Key backup is optional") - managed/imported/agents/bot wallets are not. |

Accessibility patterns present: Base UI dialogs with `Dialog.Title` + `Dialog.Description` (often `sr-only`); `aria-busy` on pending buttons; WAI-ARIA radio (roving tabindex) in onboarding currency step; tabs with `role="tab"`/`aria-selected` in settings nav (`platform-settings-dialog-content.tsx:640-660`) and rewards (`rewards-page.tsx:42-75`). Global mobile tap scale in CSS. Hand-rolled overlays (`delete-bot-confirm`, `force-retire-confirm`) lack a focus trap - do not copy that part.

### 1.4 Flows the preflight must deep-link into (fund drain)

Wallet inventory a user can hold (VERIFIED from `hooks/use-wallets.ts:27-31` kinds + docs): **main** (Privy embedded, HD index 0), **managed** (additional Privy wallets incl. 2nd+ imports), **imported** (singleton, key in Privy TEE), **agents** (legacy shared bot wallet, "platform-managed custody" per support KB `st-wt-deldesign/k8s/frankfurt/chatwoot/SUPPORT-KNOWLEDGE.md:27-28`), **per-bot wallets** (server-minted Privy wallets under the user's DID, delegated; `docs/bot-wallet.md` API table), **session wallet** (browser-held Ed25519 key in IndexedDB `trenchers-session-wallet`, server stores pubkey only and "structurally cannot sign"; `lib/session-wallet.ts:1-60`, flag `VITE_SESSION_WALLET` default `"true"` `lib/env.ts:796-798`), plus legacy passphrase-encrypted server wallets (`POST /wallets/export`, `st-users/src/wallet.rs:75-190`) - INFERRED legacy, FE never calls it.

| Drain action | Component / API | URL-addressable? |
|---|---|---|
| Withdraw main wallet to external address | `components/withdraw-drawer.tsx:254` - **main wallet only** (`useEmbeddedWalletBalance({pollMs:0})` `:262-263`) and **SOL/USDC only** (2x2 matrix, `docs/withdraw-drawer.md`); Max drains to ~0 and folds sub-rent dust into a full drain | NO - local `useState` in `navbar.tsx:85-86`, `wallet-menu-popover.tsx:174-187`, `wallet-portfolio-chip.tsx:129-134`. Needs a new global open-store or query param. |
| Memecoin/SPL holdings | Must be SOLD first (withdraw drawer cannot send arbitrary SPL); sell via `/terminal/:mint` (`main.tsx:326-327`) or `terminal-position-sell-dialog.tsx` | Terminal: YES (`/terminal/<mint>`). No "sell all" across holdings exists (grep). |
| Consolidate managed/imported -> main | `components/portfolio/wallet-distribute-panel.tsx:1-25` (SOL only; source must be Privy-signable Main/Imported) | YES - `/portfolio?tab=wallets` (`lib/portfolio-routes.ts:1-4`, `pages/portfolio-page.tsx:15-23`) |
| Per-bot wallet -> main | `withdrawBotWallet(botId, lamports|"all")` `lib/api-bot-wallet.ts:362`, `sweepBotWallet` `:374`; UI on bot dashboard | YES - `/ai-agent/bots/:botId/:tab` (`main.tsx:324-325`, tabs `lib/ai-agent-routes.ts:50-58`: dashboard, trades, watching, positions, history, configure, rewards) |
| Legacy agents wallet -> main | `agents-wallet-transfer-dialog.tsx:1-8` (Agents -> Main), `ai-agent/agent-funds-dialog.tsx` (opened from Fleet strip, `pages/ai-agent-page.tsx:1472`), force-retire runner | Partially: `/ai-agent` (dialog itself is local state) |
| Stop / archive bots | `pauseBot` `lib/api-bots.ts:613`, `archiveBot` `:633`, `deleteBot` `:651`, `withdrawBot` `:662`, `closeBotPosition` `:690` | `/ai-agent`, `/ai-agent/bots/:id/dashboard` |
| Open limit/DCA/SL/TP orders | `listOrders` / `cancelOrder` `lib/api-orders.ts:137,161` | Terminal orders panel (no dedicated route) |
| Claim rakeback + referral SOL | `claimRakeback()` -> `POST /gamification/rakeback/claim` (one claim pays rakeback AND referral commission, `api-gamification.ts:190-205`, `:364`); per-bot `claimBotRewards` `:395`; `payout_enabled` flag and `min_claim_sol` threshold (`:173-184`); hooks `hooks/use-gamification.ts:395,453` | `/rewards` route YES, but the tab is local state (`rewards-page.tsx:27`) - not URL-addressable. Below-minimum balances cannot be claimed: design must say what happens to them (forfeit disclosure). |
| Export key | Manage wallets dialog (account menu) | NO (local state) |

Design implication (INFERRED): the preflight should be a read-only **checklist with links** built from server reads (wallet balances per kind, open positions, running bots, open orders, claimable rewards, session-wallet balance), each row "unknown" if its read failed (the migration wizard's "unknown is not zero" rule), and the destructive button disabled while anything material is non-zero or unknown - with an explicit, typed "I understand I will lose X" override only for dust below the network fee/rent floor. Dialog-only actions (withdraw drawer, manage wallets) need a small global open-store (pattern: `stores/profit-share-dialog-store.ts`, `feature-update-dialog-store.ts`) so the preflight can open them.

### 1.5 Auth plumbing

- `useAuth()` -> `AuthProvider` (`context/auth-context.tsx:50-248`): `blob`, `isAuthed`, `setAuth`, `updateAuth`, `signOut`. `signOut` (`:205-234`): ops view -> `endView`; else `setPrivyLogoutPending()` FIRST, `disarmPostSignupTradeBeam()`, `clearAuthStorage()`, `clearAiChatCache()`, `setBlob(null)`, "Signed out" toast. Callers also `disconnect()` the wallet adapter and `navigate("/")` (`navbar.tsx:177-184`).
- Identity-change guard (`:79-109`): `setSentryUser(identity)` in a layout effect; `clearAuthoritativeHoldings()`, `resetBotDataCacheForIdentity()`, `queryClient.clear()` (which runs `runSessionReset()` registry - `docs/session-reset.md`, `lib/session-reset.ts:44,61`). Cross-tab via `storage` event on `trenchers.auth.blob` (`:124-133`).
- **Privy island** (`components/privy-island.tsx`, loader `privy-island-loader.tsx`): `@privy-io/react-auth` (~670KB gz) is loaded lazily and `PrivyProvider` wraps only island children, never the router, so routed components CANNOT call Privy hooks; they read the mirrored surface via `usePrivyRuntime()` / `usePrivySignTransaction()` / `whenPrivyRuntime` (`lib/privy-runtime.ts`), which is `null` until the island loads (`docs/privy-auth.md` s2 lines 61-135). Build guard `scripts/check-island-chunk.mjs` enforces it. Island never mounts under an ops "view as user" session (`isViewOnly()` `lib/auth.ts:212`) - deletion must be hidden/refused there.
- **logout-pending invariant**: `trenchers.privy.logout_pending` (`lib/privy-runtime.ts:401-405`) set before blob clears; the island ends the Privy session on next mount; cleared only when Privy reports no session.
- **Session-rejection loop guard**: a 401 within 60s of a fresh exchange for the CURRENT token counts as "user deleted / off allow-list" -> sets logout-pending (`lib/api-auth.ts:180-209`, `lib/privy-runtime.ts:448-505`). This already anticipates "user deleted".
- **CRITICAL cross-cutting fact (VERIFIED, backend)**: `/auth/privy` (`st-wt-deldesign/crates/st-users/src/auth.rs:100-320`) looks up by Privy DID, then legacy wallet, else **creates a brand-new user** for that DID (`:229-305`). A normal `deauthorize` (no logout-pending) re-exchanges a surviving Privy session silently. So if deletion removes our `users` row but the Privy user (or any device's Privy session) survives, **any other open tab/device silently re-creates an account** with the same DID and the same embedded wallet. The design must (a) delete the Privy user server-side or tombstone the DID, and (b) on the deleting device call `signOut()` (sets logout-pending), not a bare `clearAuth`.
- **API client** (`lib/api-auth.ts`, `docs/api-auth.md`): `apiGet`/`apiSend`/`authedFetch`; `ApiError {status, body, error, category}` (`:41-61`, backend envelope `{error, code, category}`); `ApiTimeoutError.isMutation` = result UNKNOWN (`:321-337`); `API_TIMEOUT` READ 15s / LONG_READ 30s / MUTATION 30s (`:301-309`); `timeoutMs:null` for on-chain mutations. 401 -> refresh once -> retry once -> `deauthorize`. Rule: never auto-retry a mutation on timeout; reconcile against a status read. -> Deletion request should be async on the server (202 + status endpoint) with an idempotency key, and the FE should treat a timeout as "pending" and poll status.
- **"React Query"**: there is NO TanStack; `lib/query-client.ts` is an in-house shim (`useQuery` `:656`, `useMutation` `:921`, `queryClient.clear()` `:334`). Keys must be account-scoped (`docs/query-client.md`).
- Feature flags: per-user server flags via `GET /me` `feature_flags` (`hooks/use-feature-flags.ts:17`); deletion UI can ship dark behind a flag (ops `/flags` dashboard).

### 1.6 Client-side persistence to clear (and NOT clear)

Clear on deletion (session/identity-owned; VERIFIED keys from grep of `src`):
- Auth: `trenchers.auth.blob`, `trenchers.auth.view` (ops view), `trenchers.auth.last_exchange_at` (`lib/auth.ts:22-35,171`; `privy-runtime.ts:452`).
- Per-user latches: `trenchers.onboarding.complete-pending:<user_id>` (`lib/wallet-onboarding-progress.ts:103`; NOT cleared on sign-out by design), `trenchers.x.reconciled:<user_id>`, `trenchers.x.linking` (`hooks/use-x-verification.ts:97,157`), `trenchers.falcon-celebration.seen:<user_id>`, bot-count cache `botCountCacheKey(userId)` (`lib/ai-agent-bot-count-cache.ts:99`), AI chat cache (`lib/ai-chat-history-cache.ts:45`), `trenchers.botFundingHistory.v1`, `trenchers.pendingBotWithdrawals.v1`, profit-share win counts, gate rollups per bot, force-retire latch (per main address), `trenchers.bot-config`, `trenchers.pending-config.v1`, `trenchers.referral`, support (`trenchers.support.session.v1`, `.guest.v1`, `.guest-session.v1`), imported-wallet cooldown keys, session-wallet pointers (`trenchers.sessionWallet.active*`, `.js`), tours (`trenchers-ai-agent-*-completed`).
- Device prefs (personal-ish: watchlist mints, search history `trenchers.search.history.v1`, tracker groups with wallet addresses, trading presets): 12 zustand `persist` stores (`src/stores`, e.g. `trenchers-watchlist-mints`, `trenchers-trading-presets`, `wallet-tracker-settings`, `x-tracker-prefs`). Sign-out keeps them; deletion should offer "also clear this device" (INFERRED recommendation).
- Analytics: `resetAnalytics()` (`lib/analytics.ts:419-425`: PostHog `reset()` + Mixpanel `reset()`) already runs on blob clear via `components/analytics-bridge.tsx`. PostHog identify carries user_id + username + sign-up email as person props and **session recording is enabled** (`analytics.ts:297-303`) - client reset does not delete anything server-side; backend must call PostHog/Mixpanel person-delete APIs.
- Chatwoot: `chatwoot-bridge.tsx:72-90` identifies with `identifier=user_id`, name, email; resets widget on sign-out. Server-side contact/conversation deletion is a backend job.
- GlitchTip/Sentry: `setSentryUser(null)` (`lib/error-tracking.ts:98-100`) - id only, no PII.

DO NOT clear blindly:
- **IndexedDB `trenchers-session-wallet`** - the only copy of a non-extractable key; the server cannot sign for it. Wiping it while the session wallet holds SOL is permanent loss. Preflight must read the session-wallet balance and require it to be ~0 (or the user to confirm they hold the backup) before any device wipe.
- `trenchers.privy.logout_pending` - must be SET, not cleared, by the deletion sign-out.
- Service-worker chart cache (`lib/tradingview/chart-cache-sw-plugin.ts`) - public TradingView assets, no personal data.

### 1.7 i18n

- 10 locales: `de en es fr id pt-BR ru tr uk vi` (`src/locales/`); namespaces per file (`settings.json`, `wallet.json`, `common.json`, ...). Add key to `src/locales/en/<ns>.json` (prefix -> file via `lib/i18n/namespaces.ts`), render with `t()`. `tsc` fails on unknown keys (`lib/i18n/keys.ts`); **`scripts/check-i18n.mjs` fails `pnpm build` until all 9 other locales carry the key** with placeholder/plural/slot parity (`docs/i18n.md` "two-step process"). CI runs build+lint only, so this is the merge gate.
- Rich text slots `{termsLink:...}` via `tRich` - use for "Read what we keep in our {privacyLink:Privacy Policy}".
- Open design question: the typed-confirmation word. Localize it (e.g. DE "LOSCHEN") or require typing the username / a fixed Latin token? The live-bot ceremony types the bot's NAME, which sidesteps localization - typing the **username** (or wallet short-address when no username) is the analogous choice.

### 1.8 Public / legal pages and signed-out infra

- `/privacy` and `/terms` on the apex are 308 redirects to `https://docs.trenchers.ai/privacy` and `/terms` (`vercel.json:190-211`); signup terms link points at `https://docs.trenchers.ai/terms` (`pages/signup-page.tsx:43-50`, `components/auth/auth-modal.tsx:123`). No privacy link in the app chrome was found (grep of locales: only `auth.signup.terms`). No in-repo legal page. (Content of docs.trenchers.ai: see Part 2 / legal findings.)
- No public deletion-request page exists anywhere in the FE (grep for delete/deletion/privacy routes).
- Support KB states explicitly: "No delete-account option ... exist today" and escalates account deletion to a human (`SUPPORT-KNOWLEDGE.md:37-38,589-607`) - must be updated when the feature ships.
- Signed-out route infra: standalone routes outside `<AuthGuard>`: `/login`, `/signup`, `/r/:code`, `/update`, `/arena*`, `/ops-view`, `/404`, catch-all (`main.tsx:207-364`); in-app public paths render signed-out (Discover etc.), user-scoped ones (`settings`, `portfolio`, `ai-agent`) show an inline sign-in card (`lib/auth-redirect.ts:50-68`). `robots.txt` disallows everything but `/` - a public deletion explainer on the app host would need an explicit Allow if it should be indexable (it need not be; Play only needs the URL to work).
- Web app is an installable PWA only (`docs/pwa.md`); no native bridge / WebView hooks in the FE (grep for `ReactNativeWebView`, `capacitor` = none).

## Part 1 addendum: other web data surfaces the deletion must reach

- **Profit-share posters.** These are public, immutable blobs in Azure Storage account `trenchsharesgwc01`, container `social-media-post`. Each blob is named by a uuid, served with `cache-control: public, max-age=31536000, immutable`, and uploaded by the FE's own Vercel function (`api/share/pnl.ts:19-39,195-202`). The share record is forwarded to st-api `/share/record` (`src/lib/api-share.ts:1-40`). This is user-generated content that was shared with others, which Apple says must be deleted ("This includes user-generated content that's shared with others"). Deletion must remove the blobs by share id and purge the `/s/{id}` page. Cached copies (X's crawler, CDN) cannot be recalled. VERIFIED location; INFERRED obligation.
- **Referral downline.** A referrer's table (`GET /gamification/referrals`) shows each referred user's `identity`, which is their email, else username, else wallet (`src/lib/api-gamification.ts:209-222`, rendered in `components/rewards/rewards-referrals-table.tsx:26-31`). A deleted user's email must stop appearing in their referrer's table. Deletion must also decide what happens to the referrer's accrued commission from the deleted user. VERIFIED.
- **Public surfaces.** The username appears on the leaderboard, in arena entrants and cloned bots, and at `/r/<username>` referral links. The username doubles as the referral code (`settings-page.tsx:207-211`). INFERRED: the backend must free or tombstone the username.
- **Third-party processors fed by the web client.** PostHog receives person props (user_id, username, email) plus session recordings (`lib/analytics.ts:297-303`, `analytics-bridge.tsx`). Mixpanel receives user_id and people props. Chatwoot receives identifier, name and email. GlitchTip receives user_id. OpenTelemetry trace ids are also sent. Client reset only detaches the browser. Server-side delete calls are required. Google: "request the service provider to do the same". CCPA 1798.105(c)(1) says the same.

## Part 2: mobile, legal pages, jurisdiction (condensed; full detail and citations in Appendix A)

### 2.1 trenchers-mobile status (VERIFIED)
- **Stack:** Expo SDK 56 with expo-router, RN 0.85.3, React 19.2.3, `@privy-io/expo ^0.70.8`. Bundle id and package are both `ai.trenchers.mobile`, version 1.0.0 (`app.json:5,38,47`). Visibility: internal.
- **Shipping status:** never shipped. There are 4 commits (08-13 and 08-14, IST) and 1 merged PR. There is no `eas.json`, no workflows, and no store metadata. `ios/` and `android/` are gitignored. The README is an 899-line App Store compliance study. A side branch adds a Play Console setup doc, and waitlist-v3 PR #47 created the Play deletion URL. Store submission is being prepared.
- **Architecture:** a native client that calls st-api REST/WS directly (`src/lib/env.ts:78-87`, defaults to api-dev). `react-native-webview` is installed but unused.
- **Auth:** Privy only. Email OTP, **Sign in with Apple (iOS only, shown first)**, Google and X (`privy-auth-panel.tsx:10-13,229-261`; `app.json:31,39` `usesAppleSignIn: true`). Wallet login is not ported. The web offers email, Google, X and wallet, with **no Apple** (FE `privy-island.tsx:223`).
- **Consequence:** an Apple-only iOS user cannot sign in on the web, so a web-only deletion path excludes them.
- **Wallets:** a Privy embedded wallet plus signer delegation. Mobile also creates an "agents wallet" as a second embedded wallet (`.env.example:176-183`), a flow the web/backend decommissioned for new users (FE `docs/bot-wallet.md`). There is **no key export** on mobile (`backup-step.tsx:12-21`). **Android ships live server-signed trading**; iOS is paper-only (`live-trading-availability.ts:87`).
- **Deletion UI (already built):** Profile > Account > "Delete account" (`app/(app)/profile.tsx:189-228`). `delete-account-sheet.tsx`:
  - lists what is deleted (:126-130)
  - **warn-not-block** on funds: "Withdraw first" plus a required "I understand any remaining funds will be lost" (:81-172)
  - type **"DELETE"** (:38,175-189)
  - it checks only the MAIN wallet balance
- **Backend call:** `deleteAccount()` calls `DELETE /me` (`src/lib/api-account.ts:273-275`). Its header says "THIS ENDPOINT DOES NOT EXIST YET ... will 404" (:237-243) and lists the backend TODOs: stop bots, revoke signers, dispose of wallets, all regions, Apple TN3194 (:249-256). The backend has `/me` as GET only (`st-api/src/router.rs:182`).
- **Local data:** SecureStore holds `trenchers.auth.blob`. About 12 AsyncStorage keys hold the funding ledger, AI consent, referral, tours and similar. `signOut()` clears only the SecureStore blob and sets logout-pending (`context/auth-context.tsx:90-98`). Nothing in AsyncStorage is wiped.
- **Gaps:** no analytics or crash SDKs. **No tappable privacy, terms or support links** (`app/login.tsx:68`, `app/signup.tsx:80` are plain text).

### 2.2 What mobile must do for the stores (INFERRED from the policy texts in Appendix B)
1. Keep the in-app entry (Apple: "easy to find ... Typically ... account settings"; Google: "prominent (for example, within the account settings ...)").
2. Ship the backend endpoint. It must truly delete, not "freeze". If deletion is async, the UI must say how long it takes and confirm completion (Apple FAQ).
3. Revoke Sign in with Apple tokens (Apple: "should use the Sign in with Apple REST API to revoke user tokens"; TN3194). Privy brokers the login, so who holds the refresh token is an **open Privy question**. The fallback is TN3194's manual path.
4. Extend the funds preflight to every wallet kind and to rewards.
5. Wipe local storage and call Privy logout.
6. Add tappable Privacy, Terms and Support links (5.1.1(i)).
7. Give the Play web resource a path for every login method, and use the developer name exactly as it appears on the listing.

### 2.3 Legal pages (VERIFIED live, 2026-09-12)
- `trenchers.ai/privacy` and `/terms` 308 to `docs.trenchers.ai/privacy` and `/terms` (FE `vercel.json:190-211`). Both are waitlist placeholders dated April 21, 2026. The privacy policy covers only the waitlist email, and its only deletion wording is "request access, correction, or deletion ... by contacting us". Neither page has an entity, governing law, retention, named processors, on-chain disclosure or grievance officer.
- `docs.trenchers.ai/delete-account` is live (waitlist-v3 `src/app/delete-account/page.tsx`, PR #47, 2026-09-10). It says "Developer: Trenchers (TRENCHERS INC.)". In-app option; off-app email-code option for "email, or Google" users; "within 30 days". Keeps on-chain data plus a deletion-request record. Conflicts:
  - It says it "destroys the keys", but Privy soft-deletes and archives wallets.
  - It says trade history is not kept, which conflicts with the `/tax/export/schedule-vda` feature and any legal hold.
  - It calls the wallets "non-custodial", while bot/agent wallets are server-delegated and the support KB calls the agents wallet "platform-managed custody".
  - It offers no path for X, wallet or Apple users.
- The web app never links the privacy policy. The signup page links Terms only.

### 2.4 Jurisdiction
- "TRENCHERS INC." is VERIFIED as self-declared on the deletion page and as the Slack workspace name.
- Place of incorporation is UNKNOWN. No CIN, GSTIN, Pvt Ltd or registered address was found anywhere.
- India operations are INFERRED (strong): every sampled commit is +0530, and the latency docs measure from India.
- Indian users are VERIFIED: the backend computes Section 115BBH/194S tax and serves `/tax/export/schedule-vda` (`st-gamification/src/tax.rs:1-5`, `router.rs:703-707`).

## Part 3: synthesis

### 3.1 Compliance requirements checklist

| # | Requirement | Source (verbatim, abridged; full quotes and URLs in Appendix B) | Design implication |
|---|---|---|---|
| G1 | In-app deletion path, prominent | Google: "provide users with an in-app path to delete their app accounts and associated data" / "the pathway should be prominent (for example, within the account settings or a similar section)" | Mobile Profile > Account (exists). Web: an Account group in the Settings dialog, plus `/settings/...`. |
| G2 | Web resource usable without the app | Google: "provide a web link resource where users can request app account deletion" / "without sending the user back to the app and requiring them to re-download it" / "reference the app or developer name (that is, as it appears on your store listing)" | Keep docs.trenchers.ai/delete-account and link it to a working web flow (trenchers.ai/settings/...). It needs a verified path for **every** login method (X, wallet, Apple). |
| G3 | Real deletion, no freeze | Google: "Temporary account deactivation, disabling, or "freezing" the app account does not qualify as account deletion." Apple: "only offering to temporarily deactivate or disable an account is insufficient." | A grace or cool-off period is fine only as a scheduled deletion that runs automatically. The end state must be erasure, not a disabled flag. |
| G4 | Retention allowed only if disclosed | Google: "If you need to retain certain data for legitimate reasons such as security, fraud prevention, or regulatory compliance, you must clearly inform users about your data retention practices" | The privacy policy needs a retention schedule. The deletion UI and web page must list what is kept and why (legal hold class). |
| G5 | Processors deleted too | Google: "delete the data from your own servers and request the service provider to do the same." | Privy (user delete, which is a SOFT delete), PostHog, Mixpanel, Chatwoot, GlitchTip, the Azure blob share cards, and the LLM provider (other researchers). |
| G6 | Timeline | Google: "within a reasonably quick period of time". GDPR Art. 12(3): "within one month ... may be extended by two further months". CCPA: 45 days, extendable once by 45. DPDP Rule 14(3): grievances "not exceeding ninety days". | Target **30 days** as the global SLA ceiling, with most data erased right away. Show the SLA in the UI and send a completion confirmation. |
| A1 | In-app initiation | Apple 5.1.1(v): "If your app supports account creation, you must also offer account deletion within the app." | Mobile must start the deletion in-app. A link-out is allowed only "directly to the page on your website where they can complete the process". |
| A2 | Confirmation steps allowed; no obstruction | Apple FAQ: "You may add steps to verify the identity ... (such as by entering a code from an email ...)" / "apps that make it unnecessarily difficult ... will not pass review"; 5.1.1(ix) names crypto as highly regulated, so "additional customer service flows" are allowed. Google: "Don't create any hidden patterns or undue rigor". | Typed confirmation plus a server single-use token is fine. **A hard block on non-zero funds is risky**: mobile chose warn-plus-acknowledge for this reason. Recommended: block while funds are unknown, otherwise warn and require acknowledgement. |
| A3 | Tell users the duration and confirm completion | Apple FAQ: "Inform the user how long it will take to delete the account and provide a confirmation when the deletion has been completed." | Status endpoint, "Deletion scheduled/complete" email (where an email exists), and in-app copy. |
| A4 | Sign in with Apple token revocation | Apple FAQ: "Apps that support Sign in with Apple should use the Sign in with Apple REST API to revoke user tokens." TN3194: "If you don't have the user's refresh token ... you must still fulfill the user's account deletion request". | Applies because iOS ships SIWA (via Privy). Get the refresh token (Privy `useOAuthTokens` in Expo, own credentials) and call `POST https://appleid.apple.com/auth/revoke`, or use the TN3194 manual path. **Ask Privy.** |
| A5 | UGC deleted | Apple FAQ: "This includes user-generated content that's shared with others" | Share-card blobs, bot names in arena, usernames on the leaderboard. |
| A6 | Privacy policy covers deletion and retention, reachable in-app | Apple 5.1.1(i): "Explain its data retention/deletion policies and describe how a user can revoke consent and/or request deletion" | Rewrite the placeholder policy. Add links in the web app and on mobile. |
| E1 | Erasure right and exemptions | GDPR Art. 17(1) "without undue delay"; 17(3)(b) "legal obligation ... by Union or Member State law"; 17(3)(e) "legal claims" | A PMLA hold is not an Art. 17(3)(b) ground for EU users. COUNSEL. |
| E2 | Pseudonymisation is still personal data | Recital 26: "Personal data which have undergone pseudonymisation ... should be considered to be information on an identifiable natural person" | Keeping trades under a hashed user id plus a wallet address is not anonymisation, because wallets are public and re-linkable. A legal hold must be access-restricted and time-limited. Aggregates only for analytics. |
| E3 | On-chain | EDPB 02/2025 v2: "technical impossibility cannot be invoked"; erase the "additional (off-chain) data which would ... allow for indirect identification" | Erase the user-to-wallet link off-chain. Disclose that on-chain history persists. |
| I1 | DPDP erasure | s.8(7) "unless retention is necessary for compliance with any law ... erase"; s.12(3) erase on request; s.8(10), s.13 grievance | Applies to Indian users now. The Rules' main obligations start around 13 May 2027. |
| I2 | DPDP Rules: 1-year log retention | Rule 8(3): "retain ... personal data, associated traffic data and other logs of the processing for a minimum period of one year ... even if X deletes her account" (illustration). Rule 6(1)(e): 1-year security logs. | From May 2027, **processing logs must be kept 12 months after deletion** in a restricted vault, then purged. Design for a legal-hold class now. |
| I3 | DPDP Rules: publish rights mechanism and contact | Rule 9 (DPO or contact person), Rule 14(1) (means of making requests), 14(3) (grievance within 90 days) | Deletion page plus privacy policy name a contact and grievance route. |
| I4 | PMLA if a VDA SP | Notification limbs "(iii) transfer" and "(iv) safekeeping or administration of VDAs or instruments enabling control"; s.12(3) 5 years from transaction; s.12(4) 5 years after the relationship ends; FIU: "activity-based and ... not contingent on physical presence in India" | COUNSEL. If yes: transaction plus identity/CDD/correspondence records get a 5-year legal hold that overrides DPDP erasure, and FIU registration etc. are missing today. Build the retention class so it can be configured. |
| U1 | CCPA delete (if thresholds met) | 1798.105(c)(1) delete and notify service providers; (d)(8) "Comply with a legal obligation"; 45 plus 45 days | Probably below thresholds today. The same design covers it. |

### 3.2 Top risks (ranked)
1. **Funds loss through key disposal.** Privy user delete soft-deletes and archives wallets, but the user permanently loses access. The session-wallet key lives only in IndexedDB, and clearing it destroys the funds. Bot and agent wallets are signed by delegation. Only the main key is exportable, on web only. The preflight must cover every wallet kind plus the session wallet, and "unknown" must block. VERIFIED facts; INFERRED risk.
2. **Silent account re-creation.** `/auth/privy` auto-creates a user for a surviving Privy DID (`st-users/src/auth.rs:229-305`). Other tabs and devices re-exchange silently (`docs/privy-auth.md`, deauthorize without logout-pending). Deletion needs Privy user delete or a DID tombstone, plus `signOut()` on the deleting device. VERIFIED.
3. **Inaccurate public disclosures.** The live deletion page says "destroys the keys", "we do not retain ... wallets", "non-custodial", and "no trade history". This contradicts Privy's soft delete, the tax export and delegated custody. Google requires accurate retention disclosure. VERIFIED.
4. **The PMLA/VDA-SP question is unresolved.** A yes answer changes retention (5 years) and much more. The design must carry a configurable legal-hold class. COUNSEL.
5. **Apple token revocation is unowned.** iOS ships SIWA through Privy, and no Privy doc says delete revokes Apple tokens. Review rejection risk. VERIFIED gap.
6. **Login-method coverage on the web path.** Apple-only (iOS) and X or wallet users have no off-app verification path on the published page. Apple is not available on web login at all. VERIFIED.
7. **Backend does not exist.** Mobile already calls `DELETE /me`, which 404s. Any mobile build shipped before the backend lands fails review. VERIFIED.
8. **Placeholder privacy policy and no links to it** (web and mobile). This fails Apple 5.1.1(i) and Google G4 on its own. VERIFIED.
9. **Third-party residue.** PostHog recordings with email, Mixpanel, Chatwoot and public immutable share-card blobs all need server-side deletion jobs. VERIFIED locations.
10. **Rewards forfeiture.** Claimable rakeback or referral below `min_claim_sol`, or with `payout_enabled=false`, cannot be claimed. The design must disclose the forfeiture. VERIFIED mechanics.

### 3.3 Open questions
1. COUNSEL: Where is TRENCHERS INC. incorporated? Is there an Indian entity? Does the app serve EU or California users (Art. 27 representative)?
2. COUNSEL: Is Trenchers a VDA SP (delegated bot signing = "administration ... instruments enabling control"; per-swap fee = exchange "on behalf of")? If yes, what is the retention schedule and what is the registration posture?
3. COUNSEL: Does the Indian tax feature (194S/115BBH, schedule-VDA export) oblige the platform, rather than the user, to keep trade records? For how long?
4. PRIVY: Does `DELETE /v1/users/{did}` revoke Apple (and Google/X) OAuth tokens? Can we obtain the Apple refresh token with our own credentials in Expo? What happens to per-bot and server-minted wallets and key quorums on user delete? Is archive plus signer removal enough?
5. PRODUCT: Hard block, or warn-plus-acknowledge on residual funds? Mobile chose warn, citing Apple's "All users should be allowed to delete". Web could block only on "unknown" and on material balances above a dust floor.
6. PRODUCT: Immediate deletion, or a scheduled one (e.g. 7-14 day cool-off, cancellable by signing in)? It must be automatic, and Apple allows scheduling only if there is also an immediate option. Apple's wording concerns subscriptions, but it signals the same stance.
7. PRODUCT: Typed confirmation token. "DELETE" (mobile) needs a per-locale decision on web, since web has 10 locales. Typing the username sidesteps localisation, but not every user has a username.
8. ENG: Does the web need a public (signed-out) deletion route, or is `/settings/...` behind sign-in plus the docs page enough for Play? Google requires that the user "must be able to request deletion" from the web resource; sign-in on the web counts, as long as every login method can sign in on the web. Apple-only users cannot.
9. ENG: Can the username be freed or re-used? What happens to referral attribution and the referrer's commission tied to a deleted user?
10. OPS: Update the support KB (`SUPPORT-KNOWLEDGE.md:589-607` currently says "No delete-account option ... exist today") and write the manual runbook for email-verified off-app requests.

---

# Appendix A: raw mobile, legal pages, jurisdiction findings

## F: Mobile app + legal/public pages + jurisdiction (raw findings)

Researched 2026-09-12. Read-only. Clones live in the scratchpad:
`/tmp/claude-1000/-home-anand-TrenchersAI/03d2907d-8976-4bc7-b6ae-9106ca9471d4/scratchpad/{trenchers-mobile,waitlist-v3,early-access-page,waitlist-v2,maintenance-page}`.
Paths below that start `trenchers-mobile/` or `waitlist-v3/` are relative to that scratchpad dir.
FE = `/home/anand/TrenchersAI/fe-wt-deldesign` (detached at ca4cb0ce, main). ST = `/home/anand/TrenchersAI/st-wt-deldesign` (detached at 49d07600f, main).
I did NOT look at branch `claude/pensive-darwin-598ovk` or PRs st#2150 / fe#4751.

---

### A. Mobile repo TrenchersAI/trenchers-mobile

#### A.1 Repo status: pre-release, never shipped (VERIFIED)
- Visibility `internal`. The org lists it as updated 2026-09-10.
- Commits on main: only 4, all dated 2026-08-13 to 08-14, all by Abhishek Salunke / abhicreates-dev, tz +0530:
  - 3283cf3 2026-08-13 Initial commit
  - 27eb44f 2026-08-13 feat: completed v0 basic version
  - 75ab793 2026-08-14 feat: App Store compliance refactor + mobile UI pass
  - 9671749 2026-08-14 Merge PR #1
- PRs (all states): only #1 "feat: App Store compliance refactor + mobile UI pass", merged 2026-08-13.
- `gh release list`: no releases.
- Branches: main, feat/appstore-compliance-and-mobile-ui, and `claude/gallant-feynman-oagq1h` (pushed 2026-09-10, one commit 5f080da "docs: add Google Play Console app setup context" adding `docs/google-play-console-setup.md`, 451 lines, not merged). This is a different branch from the excluded one.
- No `eas.json`, no `app.config.*`, no `.github/` workflows, no fastlane, no store metadata dir. `app.json` has no `owner` and no `extra.eas.projectId`, so the app has never been linked to EAS. There is no `ios.buildNumber` and no `android.versionCode`.
- `ios/` and `android/` are gitignored (`trenchers-mobile/.gitignore:15-16`) because they are prebuild output. The README's claims about `ios/Trenchers/PrivacyInfo.xcprivacy`, `Info.plist` and `Trenchers.entitlements` refer to a local prebuild. Those files are not in git.
- Evidence of store intent: the README is a 899-line iOS App Store compliance study ("Last researched: 13 August 2026", `trenchers-mobile/README.md:5`). The Play Console setup doc is on the side branch. waitlist-v3 PR #47 body says "Give Play Console a stable URL for how users delete their Trenchers account." Status is **preparing for Play + App Store, not yet submitted** (INFERRED: no build artifacts or submit config exist).

#### A.2 Stack and identifiers (VERIFIED)
- Expo SDK 56 managed workflow with expo-router. Key versions in `trenchers-mobile/package.json`: `expo ~56.0.4` (:26), `expo-router ~56.2.18` (:35), `react-native 0.85.3` (:44), `react 19.2.3` (:42), `@privy-io/expo ^0.70.8` (:17), `@privy-io/expo-native-extensions ^0.0.12` (:18), `expo-apple-authentication ~56.0.4` (:27), `expo-secure-store` (:36), `@react-native-async-storage/async-storage 2.2.0` (:19), `react-native-passkeys` (:47), `react-native-webview 13.16.1` (:53, unused), plus `@solana/web3.js`, `viem`, `zustand` and `nativewind`. New Architecture is on (`app.json:11`).
- `trenchers-mobile/app.json`:
  - name "Trenchers" (:3), slug `trenchers_mobile` (:4), version `1.0.0` (:5), scheme `trenchers` (:6)
  - plugins include `expo-secure-store`, `expo-web-browser` and `expo-apple-authentication` (:27-31)
  - iOS `bundleIdentifier: "ai.trenchers.mobile"` (:38), `usesAppleSignIn: true` (:39), entitlements `keychain-access-groups` only in app.json (:40-44)
  - Android `package: "ai.trenchers.mobile"` (:47), adaptive icon only. There is no `permissions` and no `intentFilters`.
- Backend base URLs come from build-time env, and the defaults point at dev: `trenchers-mobile/src/lib/env.ts:78-87` (`https://api-dev.trenchers.ai`, `wss://ws-dev.trenchers.ai/ws`, `https://pulse-dev.trenchers.ai`). `.env.example:157-159` is the same.

#### A.3 Auth (VERIFIED)
- Privy Expo SDK is the only auth provider. `PrivyProvider appId clientId` is at `trenchers-mobile/app/_layout.tsx:150`. `.env.example:138-153` requires a mobile app client ID and says to register bundle id `ai.trenchers.mobile` and the `trenchers://` scheme as OAuth redirects.
- Login methods (`trenchers-mobile/src/components/auth/privy-auth-panel.tsx:10-13, 50, 229-261`):
  - email OTP via `useLoginWithEmail` (sendCode, then loginWithCode)
  - **Sign in with Apple, iOS only**, rendered first: `useLoginWithOAuth().login({provider:'apple'})` (:229-238). Privy drives the native sheet through expo-apple-authentication (:35-38).
  - Google, `provider:'google'` (:250)
  - X, `provider:'twitter'` (:261)
  - External-wallet (SIWS) login is NOT ported (:42-46).
- Copy: "Log in with email, Apple, Google, or X." (`app/login.tsx:60`), with the same wording in `app/signup.tsx:72`.
- The session is exchanged for an app JWT at backend `/auth/privy` (`src/lib/api-auth.ts:381`) and refreshed via `/auth/refresh` (:202). The auth blob is stored in SecureStore under key `trenchers.auth.blob` (`src/lib/auth.ts:39,127,159,170`).
- For comparison, **the web** Privy config is `loginMethods: ["email", "google", "twitter", "wallet"]` (FE `src/components/privy-island.tsx:223`), with no Apple.

#### A.4 Embedded wallets (VERIFIED)
- A Privy embedded Solana wallet via `useEmbeddedSolanaWallet` (`src/lib/privy-runtime.tsx:35`, `src/hooks/use-privy-auth-bridge.ts:40,121`).
- Session-signer delegation: `useSigners().addSigners` grants the backend key quorum (`src/lib/privy-delegation.ts` header; `.env.example:146-153` `EXPO_PUBLIC_PRIVY_AUTHORIZATION_KEY_ID`: "Empty disables one-tap delegation, which means live agents cannot trade").
- Agents wallet: a second Privy embedded wallet that all bots trade from (`.env.example:176-183`). Per-bot wallets are server-minted (`src/hooks/use-bot-wallet.ts:15`).
- Private-key export is **not available** in the Expo SDK (`src/components/onboarding/backup-step.tsx:12-21`). A user can only withdraw by sending SOL, not by exporting the key.
- Live trading is off on iOS only: `LIVE_TRADING_AVAILABLE = Platform.OS !== 'ios'` (`src/lib/live-trading-availability.ts:87`). **Android ships live delegated trading.**

#### A.5 WebView or native API? (VERIFIED)
It is native RN and calls the backend REST/WS API directly (`API_BASE_URL` in `src/lib/api-auth.ts:247,262,315`, plus the Solana RPC proxy `/solana/rpc` at :290). `react-native-webview` is a dependency but is referenced nowhere in `app/`, `src/` or `index.js` (grep: 0 hits).

#### A.6 Settings / logout / deletion UI (VERIFIED)
- There is no separate settings route. Settings live on `/profile` (`trenchers-mobile/app/(app)/profile.tsx`). Its header comment (:9-21) cites 5.1.1(v) and 5.1.1(ii).
- Entry point: the profile icon in the AI-agent panel header, `router.push('/profile')` (`src/components/ai-agent/ai-agent-panel-header.tsx:94`), then scroll to the "Account" section.
- Sections: Transactions (device-local funding ledger), Privacy (AI consent grant/revoke, :161-177), Trading (paper-only disclosure on iOS), and Account (:189-215):
  - Wallet button, then **Sign out** (:196-205; `signOut(); router.replace('/login')`)
  - Text "Deleting your account removes your profile, agents and wallets permanently." (:209-211)
  - **Delete account** button that opens `DeleteAccountSheet` (:212-214, :219-228)
- `onDeleted` runs a local `signOut()` and redirects to /login "regardless of what the server cleaned up" (:110-116).
- `trenchers-mobile/src/components/account/delete-account-sheet.tsx` flow:
  - Lists what gets deleted: profile/username/settings, every agent and its history, embedded wallets and keys (:126-130).
  - Funds warning is **warn, not block**. If the balance is >0 or unknown, it shows the SOL amount, a "Withdraw first" button (routes to /wallet), and a required tap-to-acknowledge "I understand any remaining funds will be lost." (:81-90, :133-172). The rationale (:8-21) is Apple's "All users should be allowed to delete their accounts".
  - Type-to-confirm "DELETE" (:38, :175-189). The buttons are "Delete my account" and "Keep my account".
  - Server errors are shown verbatim (:100-105).
  - It only checks the MAIN embedded wallet balance (`walletLamports` prop). Agent wallets and per-bot balances are not checked.
- `trenchers-mobile/src/lib/api-account.ts`:
  - `deleteAccount()` calls `apiSend('DELETE', '/me')` (:273-275).
  - Header, verbatim: "BACKEND DEPENDENCY — THIS ENDPOINT DOES NOT EXIST YET ... until the backend lands it this will 404" (:237-243).
  - Backend TODO list (:249-256): "archive/stop every bot the user owns", "revoke Privy session signers and dispose of the embedded wallets", "honour it for users in every region", and "if Sign in with Apple is used ... Apple additionally requires the app to call the REST token-revocation endpoint on deletion; see TN3194. That is server-side work too, since it needs the client secret."
- Backend check on main (ST): `/me` is GET only, `.route("/me", get(routes::users::get_me))` at `crates/st-api/src/router.rs:182`. No DELETE /me exists and no Apple token-revocation code exists (grep for apple/revoke in crates: nothing relevant). **Mobile deletion currently 404s in any environment built from main.**

#### A.7 Privacy / terms / support links in the app (VERIFIED)
- "By continuing you agree to the Terms of Service and Privacy Policy." (`app/login.tsx:68`) and "By signing up you agree to the Terms of Service and Privacy Policy." (`app/signup.tsx:80`) are **plain text with no links**.
- There is no privacy-policy link, no terms link and no support/contact link anywhere in `app/` or `src/`. The only trenchers.ai URL is `PROFIT_SHARE_SITE_URL = 'https://trenchers.ai'` (`src/lib/profit-share-social.ts:49`).
- This is a gap against Apple 5.1.1(i), which requires the privacy policy "within the app in an easily accessible manner" (quoted at README.md:481), and against Apple 1.5 on support contact.

#### A.8 Analytics / crash SDKs (VERIFIED)
- There are none in `package.json`: no PostHog, Sentry, Mixpanel, Firebase or Amplitude. `src/components/onboarding/username-step.tsx:59-60`: "the mobile app has no analytics sink for it yet". `README.md:443` says the same.
- The web FE, by contrast, ships `posthog-js`, `mixpanel-browser`, `@sentry/react` and `@sentry/cli` (FE package.json). Those are relevant to the web privacy policy and to deletion propagation.

#### A.9 Local storage keys (VERIFIED)
- SecureStore: `trenchers.auth.blob` (`src/lib/auth.ts:39`).
- AsyncStorage:
  - `trenchers.privy.logout_pending`, `trenchers.auth.last_exchange_at` (`src/lib/privy-session.ts:39-40`)
  - `trenchers.botFundingHistory.v1` (`src/lib/bot-funding-history.ts:36`)
  - `trenchers.aiConsent.v1` (`src/lib/ai-consent.ts:46`)
  - `trenchers.referral` (`src/lib/referral.ts:35`)
  - `trenchers.profitShareWinCount.v1` (`src/lib/profit-share-win-count.ts:45`)
  - `trenchers.environment` (`src/stores/environment-store.ts:26`)
  - `trenchers-ai-agent-first-visit-phase` (`src/lib/ai-agent-first-visit-phase.ts:57`)
  - `ai-agent-first-trade-gate`, `ai-agent-first-trade-gate-completed` (`src/lib/ai-agent-first-trade-gate.ts:51,53`)
  - tour keys `trenchers-ai-agent-dashboard-tour-completed` and `trenchers-ai-agent-scan-tour-completed`
  - per-user wallet onboarding progress `${NS}:${userId}` (`src/lib/wallet-onboarding-progress.ts:39-44`)
  - `pending-config-store` and `bot-gate-rollup`
- `signOut()` (`src/context/auth-context.tsx:90-98`) only sets logout-pending and clears the SecureStore blob. **None of the AsyncStorage keys are wiped** on sign-out, so they are not wiped on deletion either. The public deletion page says device data "is removed when you uninstall the app" (waitlist-v3 `src/app/delete-account/page.tsx:290-294`). A proper deletion flow should clear these keys itself.

#### A.10 Privacy manifest / Data safety / permissions
- There is no `PrivacyInfo.xcprivacy` in git (ios/ is gitignored). The README states that a locally generated one declares C617.1, CA92.1 and 35F9.1, with `NSPrivacyCollectedDataTypes` empty (`README.md:382-396`). That is INFERRED from the README and not verifiable from git.
- There are no `android.permissions` and no `infoPlist` purpose strings in app.json. The README flags a boilerplate Face ID string in the local Info.plist (README.md:456).
- The README has a nutrition-label mapping (`README.md:458-474`) and a Play Data safety pre-answer (side-branch doc §5).
- Existing compliance analysis that matters for deletion:
  - README §7 (`README.md:499-527`) prescribes: stop agents and revoke session signers, sweep or block balances, handle unclaimed rakeback, handle illiquid positions, revoke SIWA tokens, and disclose retained records.
  - It also flags a second 5.1.1(v) exposure (README.md:523): "The app must also include a mechanism to revoke social network credentials ... An app may not store credentials or tokens to social networks off of the device." It is UNVERIFIED whether Privy stores X OAuth tokens server-side.
  - `docs/COMPLIANCE_REFACTOR_REVIEW.md:141-161, 324` lists the open items "Backend: DELETE /me + Apple token revocation (TN3194)" and "Accept warn-not-block on deletion with funds". (That doc mentions an `app/(app)/settings.tsx` that has since been folded into profile.tsx.)
  - Side-branch doc `docs/google-play-console-setup.md` §9: Play requires in-app deletion AND a public web URL. It says "Web deletion URL: does not exist", but that became stale the same day because waitlist-v3 #47 merged at 09:32 UTC and the doc was committed at 09:51 UTC. §4 says "There is no privacy policy". A policy page does exist, but it is a waitlist placeholder (see B).

#### A.11 Live policy text (fetched 2026-09-12)
- Apple, https://developer.apple.com/support/offering-account-deletion-in-your-app/:
  - "Offer to delete the entire account record, along with associated personal data ... only offering to temporarily deactivate or disable an account is insufficient."
  - "Make the account deletion option easy to find in your app. Typically, it's included in the app's account settings."
  - "Apps in highly regulated industries, as described in App Store Review Guideline 5.1.1(ix), may use additional customer service flows to confirm and facilitate the account deletion process."
  - "Apps not operating in highly regulated industries should not require people to make a phone call, send an email, or go through other support flows."
  - "Apps that support Sign in with Apple should use the Sign in with Apple REST API to revoke user tokens."
  - Manual or slow deletion is OK: "Inform the user how long it will take to delete the account and provide a confirmation when the deletion has been completed."
  - "If local laws or regulations require that you maintain some data, let your users know."
  - "If people need to visit a website to finish deleting their account, include a link directly to the page on your website where they can complete the process."
- Google Play, https://support.google.com/googleplay/android-developer/answer/13327111:
  - Requires an "in-app path to delete their app accounts and associated data", which should be "prominent (for example, within the account settings ...)".
  - Also requires a "web link resource where users can request app account deletion and associated data deletion". The page must "reference the app or developer name (that is, as it appears on your store listing in Google Play)", must make the pathway "prominently featured and easily discoverable", and must be "functional". Any additional steps "must be clearly outlined, and a support flow must be available".
  - Retention "for legitimate reasons such as security, fraud prevention or regulatory compliance" is allowed, but developers "must clearly inform users about your data retention practices, for example, within your privacy policy".
  - Data deletion questions have been mandatory for app updates since 2023-12-07.

#### A.12 What the mobile app must do (conclusion)
1. **In-app entry point.** Already built (Profile, then Account, then Delete account; profile.tsx:212). It is two taps plus a scroll from the main header. Keep it there.
2. **Backend endpoint.** Implement `DELETE /me` (or change `api-account.ts:274` to whatever route is chosen). The client already surfaces errors verbatim and signs out on success. Deletion should be real (not deactivation) for all regions. If it is async, the app must say how long it will take and confirm completion (Apple). The current sheet says "Your account ... removed ... signed out immediately" (web page :209-212), so the copy must match the real behavior.
3. **Funds.** The current UI checks only the main wallet. Extend the warning to agents-wallet and per-bot wallet balances, unclaimed fee-rebate SOL, and open positions (README §7 items 2-4). There is no key export on mobile, so withdraw-by-transfer is the only rescue path.
4. **Sign in with Apple.** It ships on iOS (app.json:31,39; privy-auth-panel.tsx:229-238), so token revocation via Apple's REST API (TN3194) is required on deletion. Apple says "should", and the repo's own notes treat it as required. Privy performs the Apple OAuth exchange, so it holds the refresh token. Open question: does the Privy user-delete API revoke Apple tokens, or must the backend do it with its own Services ID and key? This is UNVERIFIED and needs a check in the Privy docs or dashboard.
5. **Privy side.** Delete the Privy user (DID plus linked accounts: email, Google, X, Apple) and revoke session signers and key quorums on the main, agents and bot wallets. README 5.1.1(v): confirm whether Privy persists X OAuth tokens server-side.
6. **Local wipe.** On success, clear every AsyncStorage key listed in A.9 plus SecureStore, and call Privy `logout`. Today `signOut` leaves AsyncStorage intact.
7. **Links.** Add tappable in-app links to the Privacy Policy, Terms and Support. Today they are plain text. The Privacy Policy must describe retention and deletion (5.1.1(i)).
8. **Google Play web URL.** `https://docs.trenchers.ai/delete-account` exists and is live (see B). It must reference the developer name exactly as on the Play listing. The page says "Developer: Trenchers (TRENCHERS INC.)". Its Option 2 (verified-email request) covers only email and Google users. X-only, Apple-relay (iOS) and wallet-only (web) users have no off-app verification path. Fix that.
9. **Highly-regulated relief.** Trenchers is a crypto app, and 5.1.1(ix) names crypto exchanges, so extra confirmation steps are allowed (the type-to-confirm and the email-code web flow). The in-app initiation is still mandatory.

---

### B. Legal / public pages

#### B.1 Repos (from `gh repo list TrenchersAI --limit 100`)
solana-terminal, trenchers_fe, ops-TrenchetsAI, waitlist-v3, trenchers-mobile (internal), support-assistant, router, parser, streamer, tradingview, IS-exchange-backend-old, waitlist-v2, maintenance-page, exchange-web-app, early-access-page and test-grpc. There is **no dedicated docs, GitBook or legal repo**. `docs.trenchers.ai` is served by **waitlist-v3**: `SITE_ORIGIN = "https://docs.trenchers.ai"` (waitlist-v3 `src/lib/site-metadata.ts:4`). Commit 5150a5e on 2026-09-10 reads: "site host is docs.trenchers.ai ... waitlist.trenchers.ai is a 308 to it". The GitHub org profile has no name, company, location or email (`gh api orgs/TrenchersAI`).

#### B.2 waitlist-v3 legal pages (VERIFIED, and live)
- `waitlist-v3/src/app/privacy/page.tsx`:
  - "Last updated: April 21, 2026" (:14)
  - §1 "We may collect information you provide directly, such as your email address when joining the waitlist." (:19-22)
  - §3 "We do not sell your personal information. We may share data with service providers that help us run the platform." (:35-38)
  - §5 "You may request access, correction, or deletion of your personal information by contacting us." (:51-54)
  - §7 contact support@trenchers.ai (:66-76)
  - **It has no entity name, no governing law, no retention periods, no named processors (Privy, LLM, analytics), no on-chain disclosure, no grievance officer and no jurisdiction-specific rights.** It is a waitlist-era placeholder. The files are byte-identical except for one CSS class in early-access-page (`waitlist-page-video/src/app/privacy/page.tsx`) and waitlist-v2. It was last touched in waitlist-v3 by commit 0bcc532 (2026-08-11).
- `waitlist-v3/src/app/terms/page.tsx`:
  - "Last updated: April 21, 2026" (:14)
  - §2 "You must be legally able to enter into a binding agreement in your jurisdiction" (:28-29)
  - §3 no financial advice (:36-38)
  - §6 limitation of liability (:61-63)
  - §7 contact support@trenchers.ai
  - **It has no entity, no governing law, no dispute venue and no account termination or deletion clause.**
- `waitlist-v3/src/app/delete-account/page.tsx` (added by PR #47 "feat: add public account deletion page", merged 2026-09-10 by abhicreates-dev, commits 4b8bab6 and b8afe81 "require verified email before email-based account deletion"):
  - :130-132 "App: Trenchers. Developer: Trenchers (TRENCHERS INC.)."
  - :140-146 "Your Trenchers wallets are non-custodial embedded wallets. Deleting your account destroys the keys to them. Any SOL left in your main wallet or in an agent's wallet becomes permanently unreachable — by you and by us."
  - Option 1, in-app (:171-212): profile icon, then Account, then Delete account, then Withdraw first or accept loss, then type DELETE. "you are signed out immediately."
  - Option 2, off-app (:217-273): "If you signed in with email, or Google". Email support@trenchers.ai from the account email with subject "Delete my account". "We will reply with a confirmation code. Your account is not deleted until you reply with that code." Completion is confirmed "within 30 days of the verified request".
  - What is deleted (:19-44): profile, agents and config history, agents' activity (trade history, positions, scan/watch records), embedded wallets and keys, login identity ("The email or Google account"), and rewards data (quality points, accrued fee-rebate balance).
  - What is kept (:301-321): on-chain transactions; "We may keep a record of the deletion request itself (the requesting email and the date we completed it) only as needed to confirm the request and to comply with applicable law."; "We do not keep identifiable analytics after your account is deleted."
  - It is linked from the footer (`waitlist-v3/src/components/site-footer.tsx:51-59`: Terms, Privacy, Delete account). Footer copyright is "© {year} Trenchers" (:95).
  - Inconsistencies to fix:
    - (a) The login identities listed are email and Google only. The web also has X and wallet, and iOS has Apple.
    - (b) "We do not retain ... trade history" conflicts with the backend India tax export (`/tax/export/schedule-vda`, see C) and with any AML/fraud retention need.
    - (c) "non-custodial" versus the server-minted, delegated agent wallets (README HB-1).
    - (d) "within 30 days" for Option 2, versus "immediately" for Option 1.
- early-access-page footer: "© {new Date().getFullYear()} TrenchersAI. All rights reserved." (`early-access-page/waitlist-page-video/src/components/footer.tsx:32`). That repo also installed an X (Twitter) Pixel (commit a3cc06c, 2026-04-27), which is relevant to privacy disclosures if it is still deployed. maintenance-page commit 6fba6c7 "email to admin@".

#### B.3 Live URL checks (curl -sL, 2026-09-12)
| URL | Result |
|---|---|
| https://trenchers.ai/privacy | 200, redirects to https://docs.trenchers.ai/privacy (the placeholder above, "Last updated: April 21, 2026") |
| https://trenchers.ai/terms | 200, redirects to https://docs.trenchers.ai/terms (placeholder) |
| https://www.trenchers.ai/privacy-policy | 200 but a **soft 200**: the SPA shell (24,005 B, title "TrenchersAI — AI Native Trading Terminal"). There is no such page. |
| https://docs.trenchers.ai | 200, the waitlist or marketing site (not documentation) |
| https://docs.trenchers.ai/delete-account | 200, the live deletion page quoted above |
| https://waitlist.trenchers.ai/delete-account | 200, redirects to docs.trenchers.ai/delete-account |
| https://trenchers.ai/delete-account | soft 200 SPA shell (not the deletion page) |
| https://trenchers.ai/legal | soft 200 SPA shell |
| https://docs.trenchers.ai/about-us | 200, marketing copy, no entity info |
The footer on all docs pages reads: "Early access is limited. Digital assets involve substantial risk of loss. © 2026 Trenchers".

#### B.4 Frontend (FE) links and routes
- There are no /privacy, /terms or /delete-account React routes. The FE `vercel.json` has host-scoped permanent redirects: `/privacy` to `https://docs.trenchers.ai/privacy` (vercel.json:191-199) and `/terms` to `https://docs.trenchers.ai/terms` (:202-209).
- Signup footer links only Terms: `href="https://docs.trenchers.ai/terms"` (FE `src/pages/signup-page.tsx:46`). `WAITLIST_TERMS_URL = "https://docs.trenchers.ai/terms"` (FE `src/components/auth/auth-modal.tsx:33`, used at :126). The i18n string is "By signing up, you agree to our {termsLink:Terms of Service}." (FE `src/locales/en/common.json:59`).
- **The web app never links to the Privacy Policy** (grep for `trenchers.ai/privacy` in src: 0 hits). No support@ or legal@ email appears in FE src.
- Web analytics that a privacy policy must name, and that deletion must purge or anonymize: PostHog, Mixpanel, Sentry (FE package.json; `src/lib/analytics.ts`). Azure App Insights is rolling out (memory note).

---

### C. Company jurisdiction evidence

| Claim | Evidence | Status |
|---|---|---|
| Legal entity name is "TRENCHERS INC." (brand "Trenchers") | waitlist-v3 `src/app/delete-account/page.tsx:132` "Developer: Trenchers (TRENCHERS INC.)." This is live at docs.trenchers.ai/delete-account and was written for the Play Console (PR #47 body). | VERIFIED as stated on the company's own published page. The registration itself is not verified: a web search for "Trenchers Inc" found no registry hit. |
| Slack workspace named "Trenchers Inc." | `/home/anand/TrenchersAI/SUPPORT-SYSTEM.md:34` "(#support, Trenchers Inc.)"; memory `chatwoot-support-test.md:19` "Trenchers Inc. workspace" | VERIFIED (workspace name only) |
| Place of incorporation (e.g. Delaware / US) | No mention of Delaware, US state, CIN, GSTIN, Pvt Ltd, Private Limited, LLP, EIN or registered address in any cloned repo, FE, ST docs, the ops repo or MEMORY (local grep). Org-wide GitHub code search for "Trenchers Inc"/"TRENCHERS INC" returns only the deletion page. Searches for "Pvt Ltd" and "Private Limited" returned 0. Later searches hit the rate limit. "Inc." is a suffix typical of US corporations (often Delaware, e.g. via Stripe Atlas), but that is a guess. | UNKNOWN; "US corporation" is INFERRED from the suffix only |
| Team operates from India | Every commit in trenchers-mobile (4/4) and waitlist-v3 (76/76 sampled) carries tz +0530 (IST). `ST docs/AZURE-LATENCY-PLAN.md:18` "From a user machine (India, ~250ms RTT to eastus)". The ops EC2 is in ap-south-1 (Mumbai) per memory. | INFERRED (strong) |
| Azure billing account country is India | memory `azure-staging-cost-optimization.md:10` "bills in **INR** (~₹85.5/USD)"; memory `azure-claude-foundry-eval.md:13` "₹147k July 2026". Azure billing currency follows the billing-account country. | INFERRED (memory-sourced; not re-verified live) |
| Product serves Indian users and computes Indian tax | ST `crates/st-gamification/src/tax.rs:1-5` "India tax compliance for crypto (Section 115BBH, 194S) ... 30% flat tax ... 1% TDS on sale consideration above ₹50,000 per FY". Live routes `/tax/summary`, `/tax/trades`, `/tax/export/schedule-vda` (ST `crates/st-api/src/router.rs:703-707`). ST `docs/PRODUCTION-READINESS-MANUAL.md:139` "Tax (India, Section 115BBH)". | VERIFIED (code). This implies India's DPDP Act 2023 likely applies to Indian users, and that trade history may need retention for tax records. That is a legal question. |
| Microsoft for Startups Founders Hub member; GitHub Enterprise account "Trenchers AI" | memory `github-enterprise-startup-coupon.md:11-13` | VERIFIED (memory); says nothing about jurisdiction |
| App Store / Play seller name | No App Store Connect or Play Console metadata in any repo. README HB-4 (`README.md:44, 725`) says Organization enrollment with D-U-N-S is still to be confirmed. The Play-facing deletion page implies the developer name "Trenchers" or "TRENCHERS INC.". | UNVERIFIED |
| Stripe / payments entity | No Stripe config in ST (grep: none). The mobile app has no IAP or billing library. | none found |
| Governing law / venue in the ToS | Absent (terms page has none) | VERIFIED absent |
| Grievance officer (India IT Rules / DPDP) | Absent everywhere | VERIFIED absent |
| Contact emails seen | support@trenchers.ai (privacy, terms, deletion pages); team@trenchers.ai (waitlist scripts RESEND_REPLY_TO fallback); admin@ (maintenance-page) | VERIFIED |

Bottom line for C: the published developer entity is "TRENCHERS INC." (self-declared). The place of incorporation cannot be established from any artifact. The team, infrastructure billing and a tax feature point to India operations and Indian users. Ask the founder for the certificate of incorporation (jurisdiction, registered address) and whether an Indian subsidiary or Pvt Ltd exists. Both answers drive privacy-policy content (DPDP grievance officer, GDPR/CCPA sections) and the retention carve-outs in the deletion design.

---

# Appendix B: raw compliance findings (verbatim quotes and URLs)

## F. Compliance research: account deletion for TrenchersAI (raw findings)

Researched 2026-09-12. This file holds verbatim quotes with exact URLs. Where a page could not be fetched, that is noted and the best secondary source is quoted with a SECONDARY label. Analysis is marked **ANALYSIS**; questions for lawyers are marked **COUNSEL**.

Fetch method: pages were fetched with curl and converted to text, or pulled from the site's JSON/markdown source (Apple doc JSON, Mintlify `.md`, GitBook `.md`), then grepped. Every quote below was copied from the fetched text unless it is labelled SECONDARY.

---

### 0. Facts about TrenchersAI itself found during research (do not skip)

The brief said the company "appears India-based". I did **not** confirm that. Here is what I found:

- A live public page at **https://docs.trenchers.ai/delete-account** (footer links "Delete account"; the page is dated September 10, 2026) says:
  > "This page explains how to permanently delete your Trenchers account and what happens to your data when you do. App: Trenchers. Developer: Trenchers (TRENCHERS INC.)."

  "INC." usually means a US-style corporation. An Indian company would normally be "Pvt Ltd" or "Ltd". I found nothing that confirms where the company is incorporated or where it operates. **COUNSEL**: confirm where the entity is incorporated, and whether there is an Indian affiliate or Indian staff or ops. That matters for DPDP s.3 (processing in India) and for FIU-IND. FIU-IND treats its obligations as activity-based and applies them to offshore firms serving Indian users anyway (see s.5).
- The same page already makes these claims:
  > "Your Trenchers wallets are non-custodial embedded wallets. Deleting your account destroys the keys to them. Any SOL left in your main wallet or in an agent's wallet becomes permanently unreachable — by you and by us. We cannot recover it afterwards."

  > "What is deleted ... Your wallets. Your embedded Solana wallets and their keys. Your login identity. The email or Google account linked to your Trenchers login. Rewards data. Quality points and any accrued fee-rebate balance."

  > "We do not retain your profile, agents, wallets, login identity, or rewards data after deletion. We may keep a record of the deletion request itself (the requesting email and the date we completed it) only as needed to confirm the request and to comply with applicable law."

  > "We will confirm by email once deletion is complete, within 30 days of the verified request."

  > "If you signed in with email, or Google ... Send the request from that email address to support@trenchers.ai, with the subject "Delete my account". We will reply with a confirmation code."
- **ANALYSIS: the live page conflicts with Privy's own docs.** Privy says: "Privy does not delete the embedded wallet, and instead "soft deletes" it by disassociating it from the deleted user and archiving the data." It also says recovery "may be technically possible" (see s.2c). So "Deleting your account destroys the keys" and "We do not retain ... wallets" look inaccurate as written, at least for the part Privy holds. Google requires data-retention disclosures to be accurate (see s.1). Separately, if any agent or bot wallets are app-owned Privy server wallets, or wallets held under a key quorum, deleting the Privy *user* does not delete them. Privy's separate "archive a wallet" API "retains the wallet's keys, history, and address". The page also says nothing about Apple or wallet-login users (see s.2). It keeps no transaction or fee records, which conflicts with the DPDP Rule 8(3) one-year log minimum (from 13 May 2027) and with PMLA if the company is a VDA SP (s.5).
- The privacy policy at https://trenchers.ai/privacy (redirects to https://docs.trenchers.ai/privacy, "Last updated: April 21, 2026") is thin. It covers waitlist email only: "You may request access, correction, or deletion of your personal information by contacting us." It has no retention section, no legal-obligation carve-outs, and no grievance officer. Terms (https://docs.trenchers.ai/terms) have no governing-law or entity clause.

---

### 1. Google Play

#### 1a. "Understanding Google Play's app account deletion requirements"
URL: https://support.google.com/googleplay/android-developer/answer/13327111 (fetched OK via curl, full text)

Overview:
> "Google Play's data deletion badge and Data deletion area within the Data safety section give users a new set of transparency and controls over their user data while providing developers a way to showcase how they treat user data responsibly. If your app allows users to create an account from within your app, our User data policy requires that it must also allow users to request for their account to be deleted."

> "The User Data policy's Account Deletion Requirement means that:
> All developers must complete new Data deletion questions in the Data safety form on the App content page in Play Console.
> If your app enables account creation, you must:
> provide users with an in-app path to delete their app accounts and associated data; and
> provide a web link resource where users can request app account deletion and associated data deletion. You have the opportunity to show users if you delete other data too."

> "Make sure to read the policy in full and ensure you understand and comply as some information you provide about account and data deletion will be visible on your app's store listing."

Timeline (historical):
> "December 7, 2023: Deadline to complete the Data deletion questions." ... "If you need more time to complete the Data deletion questions of the Data safety form, you can request an extension to May 31, 2024." ... "After May 31, 2024: Non-compliant apps may face additional enforcement actions in the future, such as the removal of your app from Google Play."

FAQ (verbatim):
> **What is an app account?** "An app account is a unique user identity that developers provide as a user-facing feature to serve the user across applications and/or devices (can often include use of usernames, email addresses, and passwords). App accounts provide a mechanism for a user to authenticate and generally include a mechanism to verify an identity, such as password, phone number OTP (one-time password), 2FA (two-factor authentication), biometric, SSO (single sign-on), and so on."

> **What if my app can be used without creating an app account?** "If your app offers account creation in any part of the app experience, then you still need to offer app account deletion even if some features can be accessed without an account."

> **Do users need to be able to complete their account deletion request solely within the app experience?** "A full end-to-end mobile first account deletion can be a great user experience. However, we understand that this may not yet be feasible for some developers, so we're giving you options on how to meet this requirement. As an alternative, you can choose to provide a link within your app that takes users to your app account deletion web resource."

> **What types of user data are in scope to be deleted?** "When you delete an app account based on a user's request, you must also delete the user data associated with that app account. It is possible that your app may need to retain certain data for legitimate reasons such as security, fraud prevention or regulatory compliance. Examples of user data include: personal and sensitive user data, personally identifiable information, financial and payment information, authentication information, phonebook, contacts, device location, SMS and call-related data, health data, Health Connect data, inventory of other apps on the device, microphone, camera, and other sensitive device or usage data. All user data indicated as collected in your data safety section is within scope. Those apps within highly regulated industries that require additional retention periods must clearly inform users within their data retention policies."

> **Am I required to delete account data that was previously shared with a third party?** "If your app relies on service providers to process user data, you should delete the data from your own servers and request the service provider to do the same."

> **How quickly should I fulfill users' deletion requests?** "You should let users know what to expect and complete their requests within a reasonably quick period of time. Make sure to check with your legal advisors as laws and regulations in some countries impose specific requirements and restrictions concerning data deletion and retention."

> **Am I required to fill out account deletion questions within the Data safety form in Play Console?** "Yes, all developers will be prompted and required to answer a new set of questions in the Data safety form focused around deletion practices. If your app is within the scope of the policy requirements, you must disclose if your app provides account deletion and provide the web link within your Data safety form in Play Console. Some updates to your form will be reflected on your app store listing's Data safety section."

> **I offer a fully integrated in-app account deletion experience. Why do I still need to provide a link to a web resource?** "Some users may have already uninstalled your app or not be able to access your in-app experience for a variety of other reasons. We want to ensure that all users can still exercise control over their data by being able to go to the web link based deletion resource that developers provide. This means that your web resource should give users a way to request that their data be deleted without sending the user back to the app and requiring them to re-download it to submit their request."

> **What are the requirements for the web link and resource?** "The weblink must be functional (for example, loads without error), relevant in scope (for example, the pathway to request account deletion should be prominently featured and easily discoverable on the page) and reference the app or developer name (that is, as it appears on your store listing in Google Play). The user must be able to request deletion of their account through the pathway. You can offer this in many ways, like an additional link that initiates account deletion, a customer service email or a form they can submit a request through. If the user needs to take additional steps before deleting their account (for example, canceling a subscription), this must be clearly outlined, and a support flow must be available for users to initiate. If you plan to use existing privacy or data retention policies to fulfill this requirement, the data deletion section should be highlighted and reasonably prominent (for example, through an anchor link)."

> **Are there any exemptions to this policy requirement?** "Permanently private and enterprise device management apps are exempt from this policy requirement. Please note if your app falls within a highly regulated industry (such as utilities, healthcare, or financial services, for example), it is permissible if you need to provide additional flows to facilitate account deletion requests to completion. As a reminder, accounts that are created and operated offline are not app accounts and do not fall within policy scope."

> **Are there any circumstances where my app can retain certain data in the account deletion process?** "It is possible that your app may need to retain certain data for legitimate reasons such as security, fraud prevention or regulatory compliance. In that case, you must clearly inform users about your data retention practices, for example, within your privacy policy."

> **What should my in-app deletion experience look like?** "The requirements for your in-app path to deletion should be intuitive for the user. Meaning, the pathway should be prominent (for example, within the account settings or a similar section). We recognize that there are many ways developers can implement this within their apps."

> **Non-mobile surfaces:** "...non-mobile apps do not have to provide an option to initiate app account deletion from within the app. They are still required to have a readily discoverable option to initiate account deletion outside the app (for example, by visiting your website), and they must enter a link to this web resource in the designated URL form field within Play Console. Common non-mobile app surface experiences can include those on: web, Android TV, Wear OS, and similar."

Note: this help article does **not** itself list "steps / data deleted / data kept / retention period" as mandatory web-page fields. The mandatory items are: works, account deletion prominently featured, references the app or developer name as it appears on the listing, lets the user actually request deletion, and clearly outlines any pre-steps with a support flow. The "types of data deleted or kept, and any additional retention period" wording comes from the Play Console Data-deletion form UI and from third-party guides. I could not retrieve it verbatim from a Google help page in this session, so treat it as **unverified wording**. Designing the page to include those items anyway is prudent, and the retention disclosure is required separately by the policy text below.

#### 1b. User Data policy, "Account Deletion Requirement"
URL: https://support.google.com/googleplay/android-developer/answer/10144311 (fetched OK)

Policy summary:
> "To comply with Google Play policy and respect user data control, apps that allow account creation must provide a clear option for account deletion. This option must be available both from within your app and externally through a designated web resource. When a user requests account deletion, you are required to delete all associated user data; merely freezing the account is not sufficient. Ensure the deletion process is clear and free of obstacles, and accurately disclose any necessary data retention practices in your privacy policy."

Full policy:
> "If your app allows users to create an account from within your app, then it must also allow users to request for their account to be deleted. Users must have a readily discoverable option to initiate app account deletion from within your app and outside of your app (for example, by visiting your website). A link to this web resource must be entered in the designated URL form field within Play Console.
> When you delete an app account based on a user's request, you must also delete the user data associated with that app account. Temporary account deactivation, disabling, or "freezing" the app account does not qualify as account deletion. If you need to retain certain data for legitimate reasons such as security, fraud prevention, or regulatory compliance, you must clearly inform users about your data retention practices (for example, within your privacy policy)."

Key considerations (Do / Don't list, verbatim items):
> "Offer a clear account deletion option within your app." / "Don't fail to provide both an in-app and external deletion method." / "Provide an accessible external web resource for account deletion." / "Don't create any hidden patterns or undue rigor in the deletion process." / "Ensure the user process for deletion is straightforward and free of obstacles." / "Don't use account freezing as a substitute for deletion." / "Upon user request, delete all data associated with their account." / "Clearly disclose any necessary (e.g. regulatory compliance) data retention in your privacy policy." / "Don't provide broken or outdated links to the external deletion resource page." / "Ensure your deletion resources clearly reference your app/service." / "Don't omit necessary data retention information from your privacy policy."

#### 1c. Data safety form: deletion request mechanism
URL: https://support.google.com/googleplay/android-developer/answer/10787469 (fetched OK)
> "Deletion request mechanism: Does your app provide a way for users to request deletion of their data?"

> "You may select the deletion request mechanism badge in Data safety form if you: provide users with a mechanism to request data deletion; or automatically initiate deletion or anonymization of collected data within 90 days of collection. You may select the deletion request mechanism badge even if you need to retain certain data for legitimate reasons such as legal compliance or abuse prevention."

> "Google Play has one global Data safety form and Data safety section in the Google Play store listing per package name that is agnostic to usage, app version, region, and user age."

#### 1d. (Context) Google Play Cryptocurrency Exchanges and Software Wallets policy
URL: https://support.google.com/googleplay/android-developer/answer/16329703 (fetched OK)
> "Note: Non-custodial wallets are out of scope of the Cryptocurrency Exchanges and Software Wallets policy."

> "If your targeted location is not on the list, you may continue to publish cryptocurrency exchanges and software wallets. However, due to the rapidly evolving regulatory landscape worldwide, developers are expected to obtain any additional licensure requirements per local laws."

India is **not** on the licensing list. The list covers Bahrain, Canada, Hong Kong, Indonesia, Israel, Japan, Philippines, South Africa, South Korea, Thailand, UAE, UK, US, and the EU. For the US it requires "registered with FinCEN as a Money Services Business and with a state as a money transmitter" for exchanges.

---

### 2. Apple

#### 2a. App Store Review Guideline 5.1.1
URL: https://developer.apple.com/app-store/review/guidelines/#data-collection-and-storage (fetched OK; page "Last Updated: June 8, 2026")

5.1.1(i), privacy policy must:
> "Explain its data retention/deletion policies and describe how a user can revoke consent and/or request deletion of the user's data."

5.1.1(v):
> "(v) Account Sign-In: If your app doesn't include significant account-based features, let people use it without a login. If your app supports account creation, you must also offer account deletion within the app. Apps may not require users to enter personal information to function, except when directly relevant to the core functionality of the app or required by law. If your core app functionality is not related to a specific social network (e.g. Facebook, WeChat, Weibo, X, etc.), you must provide access without a login or via another mechanism. Pulling basic profile information, sharing to the social network, or inviting friends to use the app are not considered core app functionality. The app must also include a mechanism to revoke social network credentials and disable data access between the app and social network from within the app. An app may not store credentials or tokens to social networks off of the device and may only use such credentials or tokens to directly connect to the social network from the app itself while the app is in use."

5.1.1(ix):
> "(ix) Apps that provide services in highly regulated fields (such as banking and financial services, healthcare, gambling, legal cannabis use, air travel and crypto exchanges) or that require sensitive user information should be submitted by a legal entity that provides the services, and not by an individual developer."

3.1.5 (context):
> "(i) Wallets: Apps may facilitate virtual currency storage, provided they are offered by developers enrolled as an organization."
> "(iii) Exchanges: Apps may facilitate transactions or transmissions of cryptocurrency on an approved exchange, provided they are offered only in countries or regions where the app has appropriate licensing and permissions to provide a cryptocurrency exchange."

4.8 Login Services (relevant because Google login is offered, so an equivalent privacy-preserving option is needed, typically Sign in with Apple):
> "Apps that use a third-party or social login service (such as Facebook Login, Google Sign-In, Log in with X, Sign In with LinkedIn, Login with Amazon, or WeChat Login) to set up or authenticate the user's primary account with the app must also offer as an equivalent option another login service with the following features: the login service limits data collection to the user's name and email address; the login service allows users to keep their email address private as part of setting up their account; and the login service does not collect interactions with your app for advertising purposes without consent."

#### 2b. "Offering account deletion in your app"
URL: https://developer.apple.com/support/offering-account-deletion-in-your-app/ (fetched OK via curl, full text)

> "Starting June 30, 2022, apps submitted to the App Store that support account creation must also let users initiate deletion of their account within the app. Deleting an account removes the account from the developer's records, along with any data associated with the account that the developer isn't legally required to maintain. Providing this capability gives people more control of the personal data they've shared."

> "Account deletion is a significant decision for the user, and the process for initiating and confirming deletion should be straightforward and transparent:
> Make the account deletion option easy to find in your app. Typically, it's included in the app's account settings.
> Offer to delete the entire account record, along with associated personal data. You may include additional options, but only offering to temporarily deactivate or disable an account is insufficient.
> If people need to visit a website to finish deleting their account, include a link directly to the page on your website where they can complete the process.
> Keep users informed. If the deletion request will take additional time to complete, let them know. If your app supports in-app purchases, help people understand how billing and cancellations will be handled."

> "Note: Follow applicable legal requirements for storing and retaining user account information and for handling account deletion. This includes complying with local laws where your apps are available. If you have questions regarding your legal obligations, check with your legal counsel."

FAQ:
> **Can I direct users to a customer service flow to complete account deletion?** "It depends. Apps in highly regulated industries, as described in App Store Review Guideline 5.1.1(ix), may use additional customer service flows to confirm and facilitate the account deletion process. Apps not operating in highly regulated industries should not require people to make a phone call, send an email, or go through other support flows."

> **Can I require reauthentication or add confirmation steps...?** "Yes. It is appropriate to ensure that the deletion is intentional and desired by the user. You may add steps to verify the identity of the person making the request, and to confirm that they want to delete the account (such as by entering a code from an email or phone number already associated with the account). However, apps that make it unnecessarily difficult for a user to delete their account will not pass review."

> **My app uses Sign in with Apple ... What changes are necessary to support users who delete their accounts?** "Apps that support Sign in with Apple should use the Sign in with Apple REST API to revoke user tokens. To learn more, review the documentation and design recommendations."

(Wording note: the page says "**should** use", not "must use" as the brief phrased it. In practice App Review enforces it.)

> **My app automatically creates an account for the user...?** "Yes. Users should have the option to delete automatically generated accounts (sometimes called "guest" accounts) and the data associated with those accounts."

> **I manually delete user accounts and this takes time. Does account deletion need to be immediate and automatic?** "No. If your process for account deletion is manual or otherwise takes time to complete, this is acceptable. Inform the user how long it will take to delete the account and provide a confirmation when the deletion has been completed. Ensure the time taken to delete accounts complies with local laws where your app is available."

> **User-generated content:** "Yes. People expect that all data associated with their account will be deleted when the account is deleted. This includes user-generated content that's shared with others, such as photos, video, text posts, and reviews. If local laws or regulations require that you maintain some data, let your users know."

> **CCPA/GDPR flows sufficient?** "No. All users should be allowed to delete their accounts, regardless of where they're located."

> **Subscriptions:** "...You can also provide an option to schedule account deletion at a later time to align with the subscription's expiration date, as long as there is also an option to delete the account immediately."

#### 2c. Sign in with Apple REST API: Revoke tokens
Canonical URL: https://developer.apple.com/documentation/sign_in_with_apple/revoke_tokens. It is JS-rendered, and WebFetch returned only the title. Content was retrieved from Apple's doc JSON at https://developer.apple.com/tutorials/data/documentation/signinwithapplerestapi/revoke-tokens.json (current doc path https://developer.apple.com/documentation/signinwithapplerestapi/revoke-tokens).

> Abstract: "Invalidate the tokens and associated user authorizations for a user when they are no longer associated with your app."
> Endpoint: `POST https://appleid.apple.com/auth/revoke` (form-data, `application/x-www-form-urlencoded`)
> `client_id` (required): "The identifier (App ID or Services ID) for your app. The identifier must match the value provided during the authorization request for the user's information. Additionally, the identifier must not include your Team ID, to help mitigate the possibility of exposing sensitive data to the end user."
> `client_secret` (required): "A secret JSON Web Token (JWT) that uses the Sign in with Apple private key associated with your developer account."
> `token` (required): "The user refresh token or access token intended to be revoked. The user session associated with the token provided is revoked if the request is successful."
> `token_type_hint` (optional): "A hint about the type of the token submitted for revocation. Use `refresh_token` or `access_token`."
> 200: "The request was successful; the provided token has been revoked successfully or was previously invalid."
> Discussion: "In order to revoke authorization for a user, you must obtain a valid refresh token or access token. If you don't have either token for the user, you can generate tokens when validating an authorization code."

#### 2d. Apple TN3194: Handling account deletions and revoking tokens for Sign in with Apple
URL: https://developer.apple.com/documentation/technotes/tn3194-handling-account-deletions-and-revoking-tokens-for-sign-in-with-apple (content via the doc JSON; first published 2025-10-03)

> "The Revoke-tokens endpoint (`/auth/revoke`) is the only way to programmatically invalidate user tokens associated to your developer account without user interaction."

> "If you don't have the user's refresh token, access token, or authorization code, you must still fulfill the user's account deletion request and meet the account deletion requirement. To manually revoke the user credentials, follow the steps below: Delete the user's account data from your systems. Direct the user to [Apple support article 102571] for your client. Respond to the credential revoked notification to revert the client to an unauthenticated state"

> "Important: If the manual token revocation isn't completed, the next time the user authenticates with your client using Sign in with Apple, they won't be presented with the initial authorization flow to enter their full name, email address, or both."

> "When receiving either notification, ensure you've completed the following operations to meet the requirements of account deletion: Delete all user-related account data, including: The token used for token revocation; Any user-related data stored in your app servers; and Any user-related data store in the Keychain or securely on disk in the native app or locally on a web client. Revert the client to an unauthenticated state."

#### 2e. Privy: Apple login, token access, user deletion, and the embedded-wallet effects

**Deleting users.** URL: https://docs.privy.io/user-management/users/managing-users/deleting-users (fetched via the `.md` source)
> "Privy allows you to delete users via their Privy user ID. This is a destructive action: if the user logs into your app again, they will have a new user ID, will create a new embedded wallet address, and will have to relink any formerly linked accounts."

> "**Avoid deleting users whenever possible.** For security of user assets, Privy does not delete the embedded wallet, and instead "soft deletes" it by disassociating it from the deleted user and archiving the data.
> While wallet recovery may be technically possible if the user still has access to their login method, the recovery process requires significant internal coordination and can take considerable time to complete. There is no guarantee of successful recovery.
> Treat all user deletions as permanent and irreversible. Only delete users when absolutely necessary, and confirm you have exhausted all other options before proceeding."

REST: "Make a `DELETE` request to: `https://auth.privy.io/api/v1/users/<did>`" (Basic Auth app-id:app-secret plus the `privy-app-id` header). "204 No Content: The user was successfully deleted." "404 Not Found: There is no user associated with the provided Privy DID." Node: `await privy.users().delete('insert-user-id');`

API reference: https://docs.privy.io/api-reference/users/delete gives `DELETE /v1/users/{user_id}` on server `https://api.privy.io`, summary "Delete a user by user ID." No wallet or OAuth detail on that page.

**No Privy doc says a Privy user delete revokes Apple (or Google) OAuth tokens.** I searched the full docs index (https://docs.privy.io/llms.txt) and the OAuth, Apple, Swift, Expo, unlinking, and team-migration pages for "revoke" and Apple-deletion wording. The only "revoke" hits concern Privy access tokens and removing wallet signers. Web searches for "Privy" together with Apple revoke or account deletion found nothing.

**OAuth tokens are only exposed to the app when you use your own credentials.** URL: https://docs.privy.io/authentication/user-authentication/login-methods/oauth
> "Access user OAuth and refresh tokens via the useOAuthTokens hook when using your own OAuth credentials."

> (Swift section) "Retrieving a user's OAuth provider access and refresh tokens (the equivalent of the React useOAuthTokens hook) is not yet supported in the Swift SDK."

> "Account access is wallet access. If the delegated provider suspends or deletes an account, access to the wallet may be permanently lost."

URL: https://docs.privy.io/recipes/react/oauth-tokens
> "OAuth token retrieval via the `useOAuthTokens` hook is currently available in the React (`@privy-io/react-auth`) and React Native (`@privy-io/expo`) SDKs only. It is not yet supported in the native Swift, Android, Flutter, or Unity SDKs, or in server-side environments."

> "provider: the OAuth provider, is one of 'apple', 'discord', 'github', 'google', 'linkedin', 'spotify', 'tiktok', 'instagram', and 'twitter'." / "refreshToken: the OAuth refresh token"

Apple on Expo: https://docs.privy.io/basics/react-native/advanced/setup-apple-login
> "Privy supports native Apple login when running on iOS." ... "Make sure your app's `Bundle ID` rather than the `Service ID`, is configured as the `Client ID` within the Privy Dashboard." ... "Privy will automatically fallback to the web-based flow on Android devices, where native Apple sign-in isn't supported."

**Export before deletion.** URL: https://docs.privy.io/wallets/wallets/export
> "Privy enables your users to export the private key for their embedded wallet. This allows them to use their embedded wallet address with another wallet client, such as MetaMask or Phantom."

> "Wallets created client-side (e.g. through Privy's React, React Native, Swift, etc. SDKs) can only be exported via the `exportWallet` method in the React SDK. Due to the sensitive nature of key export, it is only available in web environments ..." / "For a step-by-step guide on enabling key export from React Native, Swift, Android, and Flutter apps using a WebView, see the mobile key export recipe."

> "By default, to use wallets, users authenticate to the Privy API directly from their client using their access token. This means that users can send transactions or export their keys using their access token with the Privy API, even if an application does not implement Privy's `exportWallet` method."

> "Wallets created server-side can only be exported via Privy's server-side SDKs or REST API."

**Archive a wallet (server or app wallets).** URL: https://docs.privy.io/wallets/wallets/archive-a-wallet
> "Archiving performs a reversible soft-delete: Privy retains the wallet's keys, history, and address, but hides the wallet from read endpoints and blocks all write and signing operations." / "A compliance or security event requires deactivating a wallet without destroying its audit trail" / `POST https://api.privy.io/v1/wallets/<wallet_id>/archive`

**Remove delegated signers.** URL: https://docs.privy.io/wallets/using-wallets/signers/remove-signers
> "Once a wallet has signers, they may also revoke consent to prevent your app from taking any further wallet actions on their behalf."

**ANALYSIS (Apple + Privy):**
1. Apple's rule applies to "Apps that support Sign in with Apple". Brokering the login through Privy does not remove the app from scope. The Apple client_id is TrenchersAI's own Bundle ID or Services ID, and the tokens belong to TrenchersAI's Apple developer team. Privy's docs never claim to revoke Apple tokens on user delete, so assume they do not.
2. Options: (a) get the Apple refresh token (only possible with your own OAuth credentials, and only through React / React Native `useOAuthTokens`, not Swift), store it server-side encrypted, and call `/auth/revoke` with your own client_secret JWT during deletion. (b) If no token is held, use TN3194's manual path: delete the data, direct the user to revoke the app in Apple ID settings, and handle the `consent-revoked` server notification. (c) Ask Privy support whether their user-delete revokes Apple tokens. **Open question for Privy.**
3. Privy's delete is a soft delete. Privy keeps archived wallet data, which makes Privy a processor that still holds personal data after "deletion". The disclosure has to say so, and it must not claim the keys are destroyed. Tell users to export keys or withdraw funds first. For server-held bot wallets: remove signers and archive, or sweep funds, and disclose that Privy keeps an archived record.
4. The live page says Option 2 covers "email, or Google". Apple-login and wallet-login users (if either exists) need a verification path too.

---

### 3. GDPR

#### 3a. Article 17 (full text)
URL: https://gdpr-info.eu/art-17-gdpr/ (fetched OK; numbering added to match the Official Journal structure)

> **1.** The data subject shall have the right to obtain from the controller the erasure of personal data concerning him or her without undue delay and the controller shall have the obligation to erase personal data without undue delay where one of the following grounds applies:
> (a) the personal data are no longer necessary in relation to the purposes for which they were collected or otherwise processed;
> (b) the data subject withdraws consent on which the processing is based according to point (a) of Article 6(1), or point (a) of Article 9(2), and where there is no other legal ground for the processing;
> (c) the data subject objects to the processing pursuant to Article 21(1) and there are no overriding legitimate grounds for the processing, or the data subject objects to the processing pursuant to Article 21(2);
> (d) the personal data have been unlawfully processed;
> (e) the personal data have to be erased for compliance with a legal obligation in Union or Member State law to which the controller is subject;
> (f) the personal data have been collected in relation to the offer of information society services referred to in Article 8(1).
>
> **2.** Where the controller has made the personal data public and is obliged pursuant to paragraph 1 to erase the personal data, the controller, taking account of available technology and the cost of implementation, shall take reasonable steps, including technical measures, to inform controllers which are processing the personal data that the data subject has requested the erasure by such controllers of any links to, or copy or replication of, those personal data.
>
> **3.** Paragraphs 1 and 2 shall not apply to the extent that processing is necessary:
> (a) for exercising the right of freedom of expression and information;
> (b) for compliance with a legal obligation which requires processing by Union or Member State law to which the controller is subject or for the performance of a task carried out in the public interest or in the exercise of official authority vested in the controller;
> (c) for reasons of public interest in the area of public health in accordance with points (h) and (i) of Article 9(2) as well as Article 9(3);
> (d) for archiving purposes in the public interest, scientific or historical research purposes or statistical purposes in accordance with Article 89(1) in so far as the right referred to in paragraph 1 is likely to render impossible or seriously impair the achievement of the objectives of that processing; or
> (e) for the establishment, exercise or defence of legal claims.

**ANALYSIS:** under 17(3)(b) the legal obligation has to be *Union or Member State* law. An Indian PMLA duty is not an Art. 17(3)(b) ground for EU users. Retaining under PMLA would instead need 17(3)(e) (legal claims) or an Art. 6(1)(f) or 23-style argument. **COUNSEL.**

#### 3b. Article 12(3) and 12(4)
URL: https://gdpr-info.eu/art-12-gdpr/
> "3. The controller shall provide information on action taken on a request under Articles 15 to 22 to the data subject without undue delay and in any event within one month of receipt of the request. That period may be extended by two further months where necessary, taking into account the complexity and number of the requests. The controller shall inform the data subject of any such extension within one month of receipt of the request, together with the reasons for the delay. Where the data subject makes the request by electronic form means, the information shall be provided by electronic means where possible, unless otherwise requested by the data subject."
> "4. If the controller does not take action on the request of the data subject, the controller shall inform the data subject without delay and at the latest within one month of receipt of the request of the reasons for not taking action and on the possibility of lodging a complaint with a supervisory authority and seeking a judicial remedy."
> 12(6): "Without prejudice to Article 11, where the controller has reasonable doubts concerning the identity of the natural person making the request referred to in Articles 15 to 21, the controller may request the provision of additional information necessary to confirm the identity of the data subject."

#### 3c. Recital 26
URL: https://gdpr-info.eu/recitals/no-26/
> "The principles of data protection should apply to any information concerning an identified or identifiable natural person. Personal data which have undergone pseudonymisation, which could be attributed to a natural person by the use of additional information should be considered to be information on an identifiable natural person. To determine whether a natural person is identifiable, account should be taken of all the means reasonably likely to be used, such as singling out, either by the controller or by another person to identify the natural person directly or indirectly. ... The principles of data protection should therefore not apply to anonymous information, namely information which does not relate to an identified or identifiable natural person or to personal data rendered anonymous in such a manner that the data subject is not or no longer identifiable. This Regulation does not therefore concern the processing of such anonymous information, including for statistical or research purposes."

Recital 65 (https://gdpr-info.eu/recitals/no-65/): "...the further retention of the personal data should be lawful where it is necessary, for exercising the right of freedom of expression and information, for compliance with a legal obligation, ... or for the establishment, exercise or defence of legal claims."

Art. 3(2) (https://gdpr-info.eu/art-3-gdpr/): GDPR applies to a non-EU controller where processing relates to "the offering of goods or services, irrespective of whether a payment of the data subject is required, to such data subjects in the Union". Art. 27 requires an EU representative in that case (with narrow exceptions).

**ANALYSIS:** a wallet address plus trade history kept after deletion, keyed by a hashed user id, is pseudonymised personal data and stays in scope. Wallet addresses are public on-chain and trivially re-linkable. Only true anonymisation (aggregates) falls outside GDPR.

#### 3d. EDPB Guidelines 02/2025 on blockchain, v2.0 (adopted 07 July 2026)
URL: https://www.edpb.europa.eu/system/files/2026-07/edpb_guidelines_202502_blockchain_v2_en.pdf (fetched OK)
> "The EDPB emphasises that technical impossibility cannot be invoked to justify non-compliance with GDPR requirements."
> "102 The rights to erasure and to object must be complied with by design. 103 The EDPB observes that it might be technically impracticable to grant the request for actual deletion made by a data subject when personal data is stored directly on a blockchain. ... controllers should consider this requirement early in the design phase and make sure that any personal data stored on the blockchain can be effectively rendered anonymous if an erasure request or objection is received. This presupposes that the relevant transaction data stored on the blockchain does not allow the direct identification of the data subject and that any additional (off-chain) data which would, with means reasonably likely to be used, allow for indirect identification is erased."

**ANALYSIS:** on-chain Solana history cannot be erased. The deletion design must erase the off-chain link (user to wallet address, profile, IP, device) so that on-chain data is no longer identifiable *by us*. It should also state that on-chain records persist.

---

### 4. India: DPDP Act 2023 and DPDP Rules 2025

#### 4a. DPDP Act 2023 (No. 22 of 2023)
URL: https://www.meity.gov.in/static/uploads/2024/06/2bf1f0e9f04e6fb4f8fef35e82c42aa5.pdf (fetched OK; also at https://egazette.gov.in/WriteReadData/2023/248045.pdf)

s.3 (application):
> "(a) apply to the processing of digital personal data within the territory of India where the personal data is collected–– (i) in digital form; or (ii) in non-digital form and digitised subsequently; (b) also apply to processing of digital personal data outside the territory of India, if such processing is in connection with any activity related to offering of goods or services to Data Principals within the territory of India;"

s.6(4)–(6) (withdrawal of consent):
> "(4) Where consent given by the Data Principal is the basis of processing of personal data, such Data Principal shall have the right to withdraw her consent at any time, with the ease of doing so being comparable to the ease with which such consent was given."
> "(6) If a Data Principal withdraws her consent to the processing of personal data under sub-section (5), the Data Fiduciary shall, within a reasonable time, cease and cause its Data Processors to cease processing the personal data of such Data Principal unless such processing without her consent is required or authorised under the provisions of this Act or the rules made thereunder or any other law for the time being in force in India."

s.8(7):
> "(7) A Data Fiduciary shall, unless retention is necessary for compliance with any law for the time being in force,— (a) erase personal data, upon the Data Principal withdrawing her consent or as soon as it is reasonable to assume that the specified purpose is no longer being served, whichever is earlier; and (b) cause its Data Processor to erase any personal data that was made available by the Data Fiduciary for processing to such Data Processor."
> Illustration (II): "X, an individual, decides to close her savings account with Y, a bank. Y is required by law applicable to banks to maintain the record of the identity of its clients for a period of ten years beyond closing of accounts. Since retention is necessary for compliance with law, Y shall retain X's personal data for the said period."

s.8(8):
> "(8) The purpose referred to in clause (a) of sub-section (7) shall be deemed to no longer be served, if the Data Principal does not–– (a) approach the Data Fiduciary for the performance of the specified purpose; and (b) exercise any of her rights in relation to such processing, for such time period as may be prescribed, and different time periods may be prescribed for different classes of Data Fiduciaries and for different purposes."

s.8(9):
> "(9) A Data Fiduciary shall publish, in such manner as may be prescribed, the business contact information of a Data Protection Officer, if applicable, or a person who is able to answer on behalf of the Data Fiduciary, the questions, if any, raised by the Data Principal about the processing of her personal data."

s.8(10):
> "(10) A Data Fiduciary shall establish an effective mechanism to redress the grievances of Data Principals."

s.12:
> "12. (1) A Data Principal shall have the right to correction, completion, updating and erasure of her personal data for the processing of which she has previously given consent, including consent as referred to in clause (a) of section 7, in accordance with any requirement or procedure under any law for the time being in force."
> "(3) A Data Principal shall make a request in such manner as may be prescribed to the Data Fiduciary for erasure of her personal data, and upon receipt of such a request, the Data Fiduciary shall erase her personal data unless retention of the same is necessary for the specified purpose or for compliance with any law for the time being in force."

s.13:
> "13. (1) A Data Principal shall have the right to have readily available means of grievance redressal provided by a Data Fiduciary or Consent Manager in respect of any act or omission of such Data Fiduciary or Consent Manager regarding the performance of its obligations in relation to the personal data of such Data Principal or the exercise of her rights under the provisions of this Act and the rules made thereunder.
> (2) The Data Fiduciary or Consent Manager shall respond to any grievances referred to in sub-section (1) within such period as may be prescribed from the date of its receipt for all or any class of Data Fiduciaries.
> (3) The Data Principal shall exhaust the opportunity of redressing her grievance under this section before approaching the Board."

#### 4b. DPDP Rules 2025 (G.S.R. 846(E), New Delhi, 13 November 2025)
URL: https://www.meity.gov.in/static/uploads/2025/11/53450e6e5dc0bfa85ebd78686cadad39.pdf (fetched OK)

Rule 1 (commencement):
> "(2) Rules 1, 2 and 17 to 21 shall come into force on the date of their publication in the Official Gazette.
> (3) Rule 4 shall come into force one year after the date of publication of this Gazette.
> (4) Rules 3, 5 to 16, 22 and 23 shall come into force eighteen months after the date of publication of this Gazette."

So Rules 6, 8, 9 and 14 (security logs, erasure/retention, contact, rights/grievance) apply from about **13 May 2027**. SECONDARY, dpdprules.org/timeline (verified 6 Sept 2026): Act sections 1(2), 2, 18–26, 35, 38–43 and 44(1),(3) are in force from 13 Nov 2025. The "Main Obligations" start "13 May 2027 (computed)". The January 2026 MeitY proposal to compress the timeline to 12 months "has **not been notified or gazetted**", and "No amending instrument has been located" as of 6 September 2026. https://dpdprules.org/timeline

Rule 6(1)(e) (security safeguards):
> "(e) for enabling the detection of unauthorised access, its investigation, remediation to prevent recurrence and continued processing in the event of such a compromise, retain such logs and personal data for a period of one year, unless compliance with any law for the time being in force requires otherwise;"

Rule 8 (time period for specified purpose deemed no longer served):
> "8. (1) A Data Fiduciary, who is of such class and is processing personal data for such corresponding purposes as are specified in Third Schedule, shall erase such personal data, unless its retention is necessary for compliance with any law for the time being in force, or, for the corresponding time period specified in the Third Schedule, if the Data Principal neither approaches such Data Fiduciary for the performance of the specified purpose nor exercises her rights in relation to such processing.
> (2) At least forty-eight hours before completion of the time period for erasure of personal data under this rule, the Data Fiduciary shall inform the Data Principal that such personal data shall be erased upon completion of such period, unless she logs into her user account or otherwise initiates contact with the Data Fiduciary for the performance of the specified purpose or exercises her rights in relation to the processing of such personal data.
> (3) Without prejudice to sub-rules (1) and (2), a Data Fiduciary shall retain, in respect of any processing of personal data undertaken by it or on its behalf by a Data Processor, such personal data, associated traffic data and other logs of the processing for a minimum period of one year from the date of such processing, for the purposes as specified in the Seventh Schedule, after which the Data Fiduciary shall cause such personal data and logs to be erased, unless further retention is required for compliance with any other law for the time being in force or notified by the Government."
> Illustration, Case 1: "X, a Data Principal purchases an e-book on an e-book platform Y. Once delivery is completed, the specified purpose of processing is served. The platform Y must retain the order details, personal data, and logs of the processing (such as order confirmation, payment, and delivery events) for at least one year from the date of the transaction, even if X deletes her account."

Rule 9:
> "Every Data Fiduciary shall prominently publish on its website or app, and mention in every response to a communication for the exercise of the rights of a Data Principal under the Act, the business contact information of the Data Protection Officer, if applicable, or a person who is able to answer on behalf of the Data Fiduciary the questions of the Data Principal about the processing of her personal data."

Rule 14:
> "(1) For enabling Data Principals to exercise their rights under the Act, the Data Fiduciary and, where applicable, the Consent Manager, shall prominently publish on its website or app, or both, as the case may be, — (a) the details of the means using which a Data Principal may make a request for the exercise of such rights; and (b) the particulars, if any, such as the username or other identifier of such a Data Principal, which may be required to identify her under its terms of service."
> "(3) Every Data Fiduciary and Consent Manager shall prominently publish on its website or app, or both, as the case may be, within a reasonable period not exceeding ninety days under its grievance redressal system for responding to the grievances of Data Principals and shall, for ensuring the effectiveness of the system in responding within such period, implement appropriate technical and organisational measures."
> "(4) ... she may, in accordance with the terms of service of the Data Fiduciary and such law as may be applicable, nominate one or more individuals ..."

Third Schedule [rule 8(1)]:
> "1. Data Fiduciary who is an e-commerce entity having not less than two crore registered users in India. | For all purposes, except for the following: (a) Enabling the Data Principal to access her user account; and (b) Enabling the Data Principal to access any virtual token that is issued by or on behalf of the Data Fiduciary, is stored on the digital facility or platform of such Data Fiduciary, and may be used to get money, goods or services. | Three years from the date on which the Data Principal last approached the Data Fiduciary for the performance of the specified purpose or exercise of her rights, or the commencement of the Digital Personal Data Protection Rules, 2025, whichever is latest."
> "2. Data Fiduciary who is an online gaming intermediary having not less than fifty lakh registered users in India." (same purposes and three-year period)
> "3. Data Fiduciary who is a social media intermediary having not less than two crore registered users in India." (same purposes and three-year period)

Seventh Schedule purposes for Rule 8(3) retention: State use in the interest of sovereignty and security; State use for "performance of any function under any law" or "disclosure of any information for fulfilling any obligation under any law for the time being in force in India"; and Significant Data Fiduciary assessment.

**ANALYSIS:** the Third Schedule 3-year inactivity erasure applies only to e-commerce (2 crore or more Indian users), online gaming intermediaries (50 lakh or more), and social media (2 crore or more). TrenchersAI is almost certainly below those thresholds and outside those classes today. The Rule 8(3) one-year minimum retention of "personal data, associated traffic data and other logs of the processing" applies to **every** Data Fiduciary from 13 May 2027, and applies "even if X deletes her account". So from May 2027 an Indian-scope deletion flow **must not** hard-delete processing logs for 12 months. Keep an access-restricted log vault. Response windows: the Act gives no fixed erasure deadline. Grievances must be answered within at most 90 days (Rule 14(3)). A DPO or contact must be published (Rule 9). Until 13 May 2027, the IT Act s.43A and the SPDI Rules 2011 remain the operative Indian privacy regime (not researched here). **COUNSEL.**

---

### 5. India: PMLA and FIU-IND for VDA service providers

#### 5a. March 7, 2023 notification (S.O. 1072(E), F.No. P-12011/12/2022-ES Cell-DOR)
Gazette URL https://egazette.gov.in/WriteReadData/2023/244184.pdf failed to download (empty response). The text below is quoted as reproduced in FIU-IND's own guidelines (official, but a secondary reproduction), https://fiuindia.gov.in/pdfs/AML_legislation/AMLCFTguidelines10032023.pdf, para 1.3:

> "The Central Government vide notification F.No. P-12011/12/2022-ES Cell-DOR dated March 07, 2023, has notified the following activities, when carried out **for or on behalf of another natural or legal person in the course of business** as an activity for the purposes of sub-clause (vi) of clause (sa) of sub-section (1) of section 2 of the Prevention of Money-laundering Act, 2002 (15 of 2003):
> (i) exchange between virtual digital assets and fiat currencies;
> (ii) exchange between one or more forms of virtual digital assets;
> (iii) transfer of virtual digital assets;
> (iv) safekeeping or administration of virtual digital assets or instruments enabling control over virtual digital assets; and
> (v) participation in and provision of financial services related to an issuer's offer and sale of a virtual digital asset.
> Explanation:- For the purposes of these guidelines 'virtual digital asset' shall have the same meaning assigned to it in clause (47A) of section 2 of the Income-tax Act 1961 (43 of 1961)."

SECONDARY (search-result summary of taxguru and others): the same day, S.O. 1074(E) amended the PML (Maintenance of Records) Rules, making it mandatory for entities dealing in VDAs to verify the identity of clients and beneficial owners.

#### 5b. PMLA Section 12 (record retention)
URL: https://indiankanoon.org/doc/290623/ (fetched; secondary host of statutory text)
> "12. (1) Every reporting entity shall— (a) maintain a record of all transactions, including information relating to transactions covered under clause (b), in such manner as to enable it to reconstruct individual transactions; (b) furnish to the Director within such time as may be prescribed, information relating to such transactions, whether attempted or executed, the nature and value of which may be prescribed; ... (e) maintain record of documents evidencing identity of its clients and beneficial owners as well as account files and business correspondence relating to its clients."
> "(2) Every information maintained, furnished or verified, save as otherwise provided under any law for the time being in force, shall be kept confidential."
> "(3) The records referred to in clause (a) of sub-section (1) shall be maintained for a period of five years from the date of transaction between a client and the reporting entity."
> "(4) The records referred to in clause (e) of sub-section (1) shall be maintained for a period of five years after the business relationship between a client and the reporting entity has ended or the account has been closed, whichever is later."

#### 5c. FIU-IND AML & CFT Guidelines for VDA SPs (10 March 2023)
URL: https://fiuindia.gov.in/pdfs/AML_legislation/AMLCFTguidelines10032023.pdf (fetched OK)
> 5.1: "In terms of Rule 2 (wa) read with Rule 2 (sa) of PMLA, all SPs are required to register as Reporting Entities with FIU-IND. As part of RE registration, SPs must disclose their account details with Banks/FIs where they hold accounts for transactions as well as for holding of Client Money."
> 5.8.5: "Store encrypted customer KYC information for up to five years ... All identification documents secured through the CDD measures should be retained by SPs for a period of at least five years as recommended under Chapter IV clause (3) of PMLA, 2002."
> 8.1: "SPs are required to retain records as defined in Sections 12(1)(a) and 12(1)(e) of PMLA and for a period of five years after the business relationship between a client and the reporting entity has ended or the account has been closed, whichever is later as mentioned in Section 12(3) of PMLA, in order to ensure that such documents are not destroyed."
> 9.4: "The SP must implement specific procedures for retaining internal records of transactions both domestic or international ... Such records must be sufficient to permit reconstruction of individual transactions (including the amounts and types of VDA/ fiat currency involved (if any) so as to provide, if necessary, evidence for prosecution of criminal activity."
> 9.5: "Where the records relate to ongoing investigations, or transactions which have been the subject of a disclosure, they should be retained until it is confirmed that the case has been closed ..."
> 9.6: "In case of customer identification data obtained through the customer due diligence process, account files and business correspondence should be retained for at least five years after the business relationship is ended or the account has been closed, whichever is later."
> 11.2.2: "VDA transfers to / from unhosted wallets are categorised as high risk since either the originating or beneficiary wallet may not be hosted at an SP that is an obliged entity. This also covers P2P transfers where one of the wallets is not hosted. In case where the VDA transfer is between two wallets where at least one of them is a hosted wallet, the onus of compliance would be on the obliged entity where the wallet is hosted."

#### 5d. FIU-IND 2026 Guidelines (08 January 2026; replace the 2023 Guidelines)
The official PDF was not located on fiuindia.gov.in in this session. SECONDARY, AZB & Partners client update (14 Jan 2026), https://www.azbpartners.com/wp-content/uploads/2026/01/Client-Update-FIU-Guidelines-2026-AZB-January-14-2026.pdf:
> "The Financial Intelligence Unit ... has issued the updated "AML & CFT Guidelines for Reporting Entities Providing Services Related to Virtual Digital Assets" on January 08, 2026 ("2026 Guidelines") effectively replacing the erstwhile AML & CFT Guidelines issued on March 10, 2023"
> "Chapter 4 of the 2026 Guidelines now prescribes a significantly enhanced CDD dataset and control environment, including the capture of additional technical identifiers such as IP address (with timestamp), geo-location, device IDs, wallet addresses and transaction hashes, etc."
> "the 2026 Guidelines now expressly require that the "PO should be based in India…"."
> "Although the record retention framework under the PMLA/PMLR remains broadly consistent, the 2026 Guidelines introduce a key operational tightening by expressly requiring reporting entities to preserve complete audit trails in a tamper-proof manner."
> "the Guidelines now set out a framework for dealing with unregistered VDASPs and reiterate that obligations under the FIU regime are activity-based and apply regardless of physical presence in India and further contemplate compliance exposure including potential action under Section 13 of PMLA for non-registration."

SECONDARY, Strategy India summary (https://www.strategyindia.com/vda-guidelines-fiu-india.html, self-described as "not an FIU IND publication"):
> "Client identification records must be preserved for at least five years after the account-based relationship ends, and transaction records must be preserved for at least five years from the transaction date."
> "If your platform (irrespective of its place of incorporation) is engaged in notified VDA activities involving India/Indian users, it falls within the scope of the Guidelines."

#### 5e. Offshore enforcement
PIB press release, 28 Dec 2023, https://pib.gov.in/PressReleasePage.aspx?PRID=1991372 (WebFetch got 403; fetched OK via curl):
> "Financial Intelligence Unit India (FIU IND) has issued compliance Show Cause Notices to following nine offshore Virtual Digital Assets Service Providers (VDA SPs) under Section 13 of the Prevention of Money Laundering Act, 2002 (PMLA)." [Binance, KuCoin, Huobi, Kraken, Gate.io, Bittrex, Bitstamp, MEXC Global, Bitfinex]
> "Director FIU IND has written to Secretary, Ministry of Electronics and Information Technology to block the URLs of said entities that are operating illegally without complying with the provisions of the PML Act in India."
> "Virtual Digital Asset Service Providers (VDA SPs) operating in India (both offshore and onshore) and engaged in activities like exchange between virtual digital assets and fiat currencies, transfer of virtual digital assets, safekeeping or administration of virtual digital assets or instruments enabling control over virtual digital assets etc. are required to be registered with FIU IND as Reporting Entity and comply with the set of obligations as mandated under Prevention of Money Laundering Act (PMLA) 2002. **The obligation is activity-based and is not contingent on physical presence in India.**"

SECONDARY (search summaries): Oct 2025, notices to 25 more offshore VDA SPs (e.g. Huione, Paxful, Changelly, BitMex, BingX, CoinEx, LBank) with app and URL blocking. https://www.business-standard.com/finance/news/fiu-notices-offshore-crypto-platforms-pmla-non-compliance-125100101180_1.html

SECONDARY, **9 Sept 2026 (three days ago)**: FIU-IND ordered takedown of 15 offshore platforms: Weex, Blofin, Rezorex, Bitunix, DigiFinex, Toobit, XT.com, Latoken, WOO X, Pionex, ChangeNow, SimpleSwap, Fixedfloat, WhiteBIT, Guardarian. https://inc42.com/buzz/fiu-issues-notices-to-15-crypto-platforms-initiates-takedown/ quotes: "VDA service providers operating in India, irrespective of whether they are based in the country or overseas, are required to register with FIU-IND as reporting entities." / "Separate directions have also been issued under the Information Technology Act, 2000, to initiate the takedown of the applications and URLs associated with these platforms in India." https://www.cryptotimes.io/2026/09/09/indias-fiu-orders-takedown-of-15-offshore-crypto-apps-over-aml-non-compliance/ says "The list mixes centralized order-book exchanges with instant-swap and on-ramp providers." Note: Pionex is a trading-bot exchange (custodial). ChangeNow, SimpleSwap and FixedFloat are account-light instant-swap services. The perimeter is being applied beyond classic order-book exchanges.

#### 5f. FATF (context for the non-custodial question)
The FATF 2021 PDF was blocked (403). SECONDARY, Davis Polk summary, https://www.davispolk.com/insights/client-update/financial-action-task-force-issues-updated-guidance-virtual-assets:
> "The definition of VASP does not typically cover developers or providers of unhosted wallets, particularly when their only function is to develop and/or sell the software or hardware."
> "If an unhosted wallet provider performs virtual asset activities or operations for or on behalf of another person, it would likely qualify as a VASP."
> "creators, owners, and operators who control or maintain influence in the arrangement of DApps and DeFi applications may fall under the definition of VASP."

#### 5g. ANALYSIS / COUNSEL: could TrenchersAI be a VDA SP?

**This is analysis, not legal advice. It is a list of questions for Indian counsel.**

The test has three parts. (1) One of the five notified activities, (2) carried out "for or on behalf of another natural or legal person", (3) "in the course of business". The obligation is activity-based and does not depend on physical presence in India (PIB 2023, and the 2026 enforcement).

| Product surface | Relevant limb(s) | Argument it is NOT a VDA SP | Argument it IS a VDA SP |
|---|---|---|---|
| Manual trading from a Privy embedded wallet. The user signs; key shards are user-controlled via Privy | (ii) exchange between VDAs; (iii) transfer | The user, not the platform, executes. This is software or interface only, the FATF "unhosted wallet software provider" carve-out. Privy (a third party) holds key infrastructure, not TrenchersAI. | The platform builds, routes and submits the swap and takes a **fee per swap**, "in the course of business". India has no statutory software carve-out. FIU says it looks at substance. |
| **AI bots / agent wallets with server-held or delegated signing keys**, where TrenchersAI's servers decide and sign swaps and transfers | (ii) exchange between VDAs; (iii) transfer; **(iv) "safekeeping or administration of VDAs or instruments enabling control over VDAs"** | The user opts in and can revoke the signer. Keys are in Privy TEEs or a key quorum, not plain server custody. | This is the strongest exposure. The platform's servers hold an "instrument enabling control" (a delegated signer or session key) and "administer" the VDAs, executing exchanges "on behalf of" the user as a business, for fees. That matches the FATF test ("performs VA activities for or on behalf of another person"). FIU-IND's Sept 2026 list includes a bot-trading venue (Pionex) and non-custodial-style instant-swap services. |
| Platform fees, referral and rakeback payouts in SOL | (iii) transfer | These are the platform's own payments to users, not transfers on a client's behalf. | Rakeback and referral payouts are transfers *to* clients. If computed from client trading, they are part of the business relationship's transaction trail. |
| Fiat on-ramp (if any, e.g. via a partner) | (i) VDA and fiat exchange | The partner is the regulated entity. | If TrenchersAI is the merchant of record, limb (i). |

**Retention effect if TrenchersAI is a VDA SP (or chooses to act as one conservatively):**
- PMLA s.12(3): transaction records must be kept **5 years from each transaction**. s.12(4): identity records (KYC/CDD), "account files and business correspondence" must be kept **5 years after the relationship ends or the account closes, whichever is later**. FIU 2023 para 9.5: longer where the records relate to investigations or STRs.
- DPDP s.8(7) and s.12(3) expressly yield to "compliance with any law for the time being in force". So PMLA retention **overrides erasure** for those record classes. For EU users, GDPR Art. 17(3)(b) needs *EU* law, so the override does not transfer directly (see 3a).
- A "deleted" account then becomes: account closed; login, profile and marketing data erased; the PMLA record set (identity or CDD if collected, transaction records with wallet addresses, tx hashes, amounts, fees, IP/device per the 2026 CDD dataset, and correspondence) moved to a restricted legal-hold store with a 5-year TTL from closure or transaction; then purged.
- Also relevant if a VDA SP: registration with FIU-IND, a Principal Officer "based in India", KYC including liveness, STR filing, Travel Rule, and monthly reporting. **None of that exists today.** Retention is the least of the problems.

**COUNSEL questions:**
1. Where is TRENCHERS INC. incorporated, and does it serve Indian users? (Activity-based test.)
2. Do bot or agent wallets use Privy delegated signers or server wallets controlled by the app? If yes, is that "administration of VDAs or instruments enabling control"?
3. Does a per-swap platform fee on user-signed swaps amount to limb (ii) "exchange ... on behalf of" the user?
4. Pending advice, should the deletion system be built with a configurable legal-hold class (5-year, from closure or transaction) so it can be switched on without redesign?
5. Separately, Indian tax: the s.194S TDS on VDA transfers, and GST on platform fees, may impose their own record-keeping. The VDA definition cited is Income-tax Act 1961 s.2(47A); my understanding (not verified here) is that the Income-tax Act 2025 replaced the 1961 Act from 1 April 2026. Not researched.

---

### 6. US: CCPA/CPRA (brief)

URL: https://leginfo.legislature.ca.gov/faces/codes_displaySection.xhtml?lawCode=CIV&sectionNum=1798.105 (fetched OK)
> "(a) A consumer shall have the right to request that a business delete any personal information about the consumer which the business has collected from the consumer."
> "(c)(1) A business that receives a verifiable consumer request from a consumer to delete the consumer's personal information pursuant to subdivision (a) of this section shall delete the consumer's personal information from its records, notify any service providers or contractors to delete the consumer's personal information from their records, and notify all third parties to whom the business has sold or shared the personal information to delete the consumer's personal information unless this proves impossible or involves disproportionate effort."
> "(2) The business may maintain a confidential record of deletion requests solely for the purpose of preventing the personal information of a consumer who has submitted a deletion request from being sold, for compliance with laws or for other purposes, solely to the extent permissible under this title."
> "(d) A business ... shall not be required to comply with a consumer's request to delete the consumer's personal information if it is reasonably necessary for the business, service provider, or contractor to maintain the consumer's personal information in order to:
> (1) Complete the transaction for which the personal information was collected, fulfill the terms of a written warranty or product recall conducted in accordance with federal law, provide a good or service requested by the consumer, or reasonably anticipated by the consumer within the context of a business' ongoing business relationship with the consumer, or otherwise perform a contract between the business and the consumer.
> (2) Help to ensure security and integrity to the extent the use of the consumer's personal information is reasonably necessary and proportionate for those purposes.
> (3) Debug to identify and repair errors that impair existing intended functionality.
> (4) Exercise free speech, ensure the right of another consumer to exercise that consumer's right of free speech, or exercise another right provided for by law.
> (5) Comply with the California Electronic Communications Privacy Act ...
> (6) Engage in public or peer-reviewed scientific, historical, or statistical research ...
> (7) To enable solely internal uses that are reasonably aligned with the expectations of the consumer based on the consumer's relationship with the business and compatible with the context in which the consumer provided the information.
> (8) Comply with a legal obligation."

Timeline, 1798.130(a)(2)(A) (https://leginfo.legislature.ca.gov/faces/codes_displaySection.xhtml?lawCode=CIV&sectionNum=1798.130):
> "...delete a consumer's personal information, based on the consumer's request, within 45 days of receiving a verifiable consumer request from the consumer. ... The time period to provide the required information, to correct inaccurate personal information, or to delete personal information may be extended once by an additional 45 days when reasonably necessary, provided the consumer is provided notice of the extension within the first 45-day period."

Thresholds, 1798.140(d)(1) (https://leginfo.legislature.ca.gov/faces/codes_displaySection.xhtml?lawCode=CIV&sectionNum=1798.140):
> "(A) As of January 1 of the calendar year, had annual gross revenues in excess of twenty-five million dollars ($25,000,000) in the preceding calendar year, as adjusted pursuant to subdivision (d) of Section 1798.199.95.
> (B) Alone or in combination, annually buys, sells, or shares the personal information of 100,000 or more consumers or households.
> (C) Derives 50 percent or more of its annual revenues from selling or sharing consumers' personal information."

SECONDARY: the CPPA-adjusted revenue threshold is $26,625,000, effective 1 Jan 2025 and applicable for 2026 (https://www.clym.io/blog/ccpa-applicability-guide).

**ANALYSIS:** TrenchersAI likely falls below every CCPA threshold today, unless "sharing" with analytics or ad pixels reaches 100k consumers. 45+45 days is still a sensible global SLA ceiling, and 30 days (GDPR) is the tighter one.

---

### 7. Competitors

| Platform | Account-deletion mechanism found | Retention / AML wording found | Source |
|---|---|---|---|
| **Axiom** (axiom.trade, Axiom Innovations Inc.) | **No self-serve deletion found.** The privacy policy lists "The right to request deletion of personal information we hold about you" (jurisdiction-dependent), with contact at support@axiom.trading. Docs (docs.axiom.trade) have no deletion article. No official native store app found (SECONDARY: the only sources are low-quality Medium and SEO pages saying it is web/PWA only). | "IP addresses and related metadata are retained for up to 5 years for security purposes, tax compliance, geographic sourcing requirements, system integrity, abuse prevention, and maintaining blacklists of known malicious IPs." / "Aggregated usage statistics and analytics data may be retained for up to 5 years". Retention criteria include "complying with legal obligations, resolving disputes". **No explicit AML/KYC retention.** | https://axiom.trade/privacy returns 403 (Cloudflare). Quoted from the Wayback snapshot of 2026-07-04 (policy "Last updated: February 26th, 2026"): http://web.archive.org/web/20260704155338/https://axiom.trade/privacy |
| **Photon** (Tiny Astro Inc.) | **No self-serve deletion.** "Right to Erasure. You may submit a request at any time that Tiny Astro delete your personal data." (GDPR section); CCPA "Right to Delete" via info@tinyastro.io. Terms: "You may terminate this Agreement at any time by ending your use of the Platform and the Service and notifying the Company at info@tinyastro.io." | "not kept longer than is necessary for the fulfillment of the purpose"; "Legal Obligation: to conduct anti-fraud activities and to fulfill our retention and other legal obligations". **No explicit AML period.** | photon-sol.tinyastro.io legal pages return 403. Quoted from GitBook https://pies-organization.gitbook.io/photon-trading/privacy-policy and /terms-of-use (it names Tiny Astro Inc.; I could not confirm from photon-sol.tinyastro.io that this is the official docs) |
| **GMGN** | **Yes, in-app.** "Open GMGN.AI app. Go to Settings page and select "About Us". Click "Delete Account". Confirm by clicking "Confirmation"." / "Once the account is deleted, it cannot be recovered, and all associated data will be permanently cleared." / "Please ensure all assets in the account have been withdrawn." / "If you are unable to access the app, please send an email to info@gmgn.cc to request account deletion." Play Data safety for com.gmgn.app: "You can request that data be deleted". Custody: "GMGN all chains ( SOL chain / EVM chain / Tron chain ) are prohibited from exporting private keys". | Privacy policy (gmgn.ai/static/privacypolicy.html) returns 403. SECONDARY search snippet: deletion requests via https://t.me/gmgnai, "reasonable efforts". No retention/AML wording retrieved. | https://docs.gmgn.ai/index/delete-app-account ; https://docs.gmgn.ai/index/tg-wallet-import-export-private-key-deposit-withdraw ; https://play.google.com/store/apps/datasafety?id=com.gmgn.app |
| **BullX / BullX Neo** | **No self-serve deletion.** "You may request access, a copy, modification or deletion of personal information that you have submitted to us by contacting us at legal@bullx.io." | "we may be required to retain personal information to comply with legal obligations, accounting requirements, or for other business purposes." Governed by the laws of Panama. **No explicit AML period.** | https://bullx.gitbook.io/bullx/privacy-policy (Effective 27 March 2025). bull-x.io did not resolve; neo.bullx.io/privacy is an SPA shell. Beware many look-alike "bullx-neo" domains in search results. |
| **Trojan** (ChainSpark Foundation) | **No account deletion.** Rights: "Request correction or deletion ... To exercise your rights, email [privacy@chainspark.foundation / privacy@Trojan.com]." Wallet UI has "Archive Wallet: Removes it from the active list (visible under 'Archived Wallets')" and "Export Private Keys". | "**Transaction records: up to 6 years**; Account data: as long as your account is active; Marketing data: until consent is withdrawn". "In certain cases, with your authorization, we may store encrypted credentials, such as wallet keys or seed phrases, solely for transaction signing purposes." "We are not a broker, custodian, or financial service provider." | https://trojan.com/privacy-policy returns 403; quoted from the Wayback snapshot of 2026-07-06 (policy "Last Updated: Sep 27, 2025"); https://docs.trojan.com/trading-on-trojan/wallet-management ; https://docs.trojan.com/faqs |
| **Phantom** (Phantom Technologies, Inc.) | **Yes, in-app, for Google/Apple-login wallets.** "Because Phantom is a self-custodial wallet, your wallet can't be permanently deleted from the blockchain. For wallets created with Google or Apple, deleting the wallet unlinks that account from your Phantom profile. This option isn't available for every wallet." / "Back up your Secret Recovery Phrase before deleting your wallet." / "In Phantom, go to Settings > Security & Privacy. Tap Delete Wallet. If your Cash account has funds, transfer them to another wallet you can access later. You can also choose Continue Anyway..." Play Data safety: "You can request that data be deleted". | "we may be required to retain personal information to comply with legal obligations, accounting requirements, or for other business purposes permitted by applicable law" (US-state section). KYC is done by third-party providers: "We do not maintain, store or retain this information in our own systems." Also: "comply with legal obligations related to financial crimes and sanctions". Erasure requests go to privacy@phantom.app. | https://help.phantom.com/hc/en-us/articles/28355169257747-Delete-your-wallet-in-Phantom ; https://phantom.com/privacy (Last updated: July 7, 2026); https://play.google.com/store/apps/datasafety?id=app.phantom |

**ANALYSIS (competitors):** only GMGN and Phantom, the two with native store apps, offer in-app deletion. Both put the "withdraw first" warning up front, and Phantom tells users to back up the recovery phrase first. The web-only terminals (Axiom, Photon, BullX, Trojan) offer email requests only, which is enough on the web but would fail Play or App Store review for a native app. **None states an AML retention period.** Trojan's "Transaction records: up to 6 years" and Axiom's "IP ... up to 5 years for ... tax compliance" are the only explicit long retention periods, and neither cites AML. So TrenchersAI would not be out of line with the market by stating a conservative, specific retention schedule. None of the competitors describes KYC, which suggests none treats itself as an FIU-IND VDA SP.

---

### 8. Fetch failures / caveats

- Apple revoke_tokens canonical page is JS-only; content came from Apple's doc JSON (official).
- Axiom, Photon, GMGN and Trojan main sites return Cloudflare 403. Axiom and Trojan came from Wayback (snapshots July 2026); Photon and BullX from GitBook docs. The GMGN privacy policy was not retrieved (Wayback was temporarily offline on the second attempt).
- The PMLA VDA gazette PDF (egazette 244184) download failed. The five-limb text is quoted from the FIU-IND 2023 Guidelines (official reproduction).
- The FIU-IND 2026 Guidelines PDF was not retrieved. The summaries used are AZB & Partners (law firm) and Strategy India (consultancy), labelled SECONDARY.
- The FATF 2021 PDF was blocked (403). Davis Polk summary used (SECONDARY).
- CCPA adjusted threshold ($26.625M) is SECONDARY.
- The DPDP 12-month compression "not gazetted" status is SECONDARY (dpdprules.org, verified 6 Sept 2026).
- Google's exact Play Console Data-deletion form field wording ("types of data deleted or kept, retention period") was not retrieved verbatim.
