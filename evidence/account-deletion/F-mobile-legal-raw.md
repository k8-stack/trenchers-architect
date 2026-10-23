# F: Mobile app + legal/public pages + jurisdiction (raw findings)

Researched 2026-09-12. Read-only. Clones live in the scratchpad:
`/tmp/claude-1000/-home-anand-TrenchersAI/03d2907d-8976-4bc7-b6ae-9106ca9471d4/scratchpad/{trenchers-mobile,waitlist-v3,early-access-page,waitlist-v2,maintenance-page}`.
Paths below that start `trenchers-mobile/` or `waitlist-v3/` are relative to that scratchpad dir.
FE = `/home/anand/TrenchersAI/fe-wt-deldesign` (detached at ca4cb0ce, main). ST = `/home/anand/TrenchersAI/st-wt-deldesign` (detached at 49d07600f, main).
I did NOT look at branch `claude/pensive-darwin-598ovk` or PRs st#2150 / fe#4751.

---

## A. Mobile repo TrenchersAI/trenchers-mobile

### A.1 Repo status: pre-release, never shipped (VERIFIED)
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

### A.2 Stack and identifiers (VERIFIED)
- Expo SDK 56 managed workflow with expo-router. Key versions in `trenchers-mobile/package.json`: `expo ~56.0.4` (:26), `expo-router ~56.2.18` (:35), `react-native 0.85.3` (:44), `react 19.2.3` (:42), `@privy-io/expo ^0.70.8` (:17), `@privy-io/expo-native-extensions ^0.0.12` (:18), `expo-apple-authentication ~56.0.4` (:27), `expo-secure-store` (:36), `@react-native-async-storage/async-storage 2.2.0` (:19), `react-native-passkeys` (:47), `react-native-webview 13.16.1` (:53, unused), plus `@solana/web3.js`, `viem`, `zustand` and `nativewind`. New Architecture is on (`app.json:11`).
- `trenchers-mobile/app.json`:
  - name "Trenchers" (:3), slug `trenchers_mobile` (:4), version `1.0.0` (:5), scheme `trenchers` (:6)
  - plugins include `expo-secure-store`, `expo-web-browser` and `expo-apple-authentication` (:27-31)
  - iOS `bundleIdentifier: "ai.trenchers.mobile"` (:38), `usesAppleSignIn: true` (:39), entitlements `keychain-access-groups` only in app.json (:40-44)
  - Android `package: "ai.trenchers.mobile"` (:47), adaptive icon only. There is no `permissions` and no `intentFilters`.
- Backend base URLs come from build-time env, and the defaults point at dev: `trenchers-mobile/src/lib/env.ts:78-87` (`https://api-dev.trenchers.ai`, `wss://ws-dev.trenchers.ai/ws`, `https://pulse-dev.trenchers.ai`). `.env.example:157-159` is the same.

### A.3 Auth (VERIFIED)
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

### A.4 Embedded wallets (VERIFIED)
- A Privy embedded Solana wallet via `useEmbeddedSolanaWallet` (`src/lib/privy-runtime.tsx:35`, `src/hooks/use-privy-auth-bridge.ts:40,121`).
- Session-signer delegation: `useSigners().addSigners` grants the backend key quorum (`src/lib/privy-delegation.ts` header; `.env.example:146-153` `EXPO_PUBLIC_PRIVY_AUTHORIZATION_KEY_ID`: "Empty disables one-tap delegation, which means live agents cannot trade").
- Agents wallet: a second Privy embedded wallet that all bots trade from (`.env.example:176-183`). Per-bot wallets are server-minted (`src/hooks/use-bot-wallet.ts:15`).
- Private-key export is **not available** in the Expo SDK (`src/components/onboarding/backup-step.tsx:12-21`). A user can only withdraw by sending SOL, not by exporting the key.
- Live trading is off on iOS only: `LIVE_TRADING_AVAILABLE = Platform.OS !== 'ios'` (`src/lib/live-trading-availability.ts:87`). **Android ships live delegated trading.**

### A.5 WebView or native API? (VERIFIED)
It is native RN and calls the backend REST/WS API directly (`API_BASE_URL` in `src/lib/api-auth.ts:247,262,315`, plus the Solana RPC proxy `/solana/rpc` at :290). `react-native-webview` is a dependency but is referenced nowhere in `app/`, `src/` or `index.js` (grep: 0 hits).

### A.6 Settings / logout / deletion UI (VERIFIED)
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

### A.7 Privacy / terms / support links in the app (VERIFIED)
- "By continuing you agree to the Terms of Service and Privacy Policy." (`app/login.tsx:68`) and "By signing up you agree to the Terms of Service and Privacy Policy." (`app/signup.tsx:80`) are **plain text with no links**.
- There is no privacy-policy link, no terms link and no support/contact link anywhere in `app/` or `src/`. The only trenchers.ai URL is `PROFIT_SHARE_SITE_URL = 'https://trenchers.ai'` (`src/lib/profit-share-social.ts:49`).
- This is a gap against Apple 5.1.1(i), which requires the privacy policy "within the app in an easily accessible manner" (quoted at README.md:481), and against Apple 1.5 on support contact.

### A.8 Analytics / crash SDKs (VERIFIED)
- There are none in `package.json`: no PostHog, Sentry, Mixpanel, Firebase or Amplitude. `src/components/onboarding/username-step.tsx:59-60`: "the mobile app has no analytics sink for it yet". `README.md:443` says the same.
- The web FE, by contrast, ships `posthog-js`, `mixpanel-browser`, `@sentry/react` and `@sentry/cli` (FE package.json). Those are relevant to the web privacy policy and to deletion propagation.

### A.9 Local storage keys (VERIFIED)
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

### A.10 Privacy manifest / Data safety / permissions
- There is no `PrivacyInfo.xcprivacy` in git (ios/ is gitignored). The README states that a locally generated one declares C617.1, CA92.1 and 35F9.1, with `NSPrivacyCollectedDataTypes` empty (`README.md:382-396`). That is INFERRED from the README and not verifiable from git.
- There are no `android.permissions` and no `infoPlist` purpose strings in app.json. The README flags a boilerplate Face ID string in the local Info.plist (README.md:456).
- The README has a nutrition-label mapping (`README.md:458-474`) and a Play Data safety pre-answer (side-branch doc §5).
- Existing compliance analysis that matters for deletion:
  - README §7 (`README.md:499-527`) prescribes: stop agents and revoke session signers, sweep or block balances, handle unclaimed rakeback, handle illiquid positions, revoke SIWA tokens, and disclose retained records.
  - It also flags a second 5.1.1(v) exposure (README.md:523): "The app must also include a mechanism to revoke social network credentials ... An app may not store credentials or tokens to social networks off of the device." It is UNVERIFIED whether Privy stores X OAuth tokens server-side.
  - `docs/COMPLIANCE_REFACTOR_REVIEW.md:141-161, 324` lists the open items "Backend: DELETE /me + Apple token revocation (TN3194)" and "Accept warn-not-block on deletion with funds". (That doc mentions an `app/(app)/settings.tsx` that has since been folded into profile.tsx.)
  - Side-branch doc `docs/google-play-console-setup.md` §9: Play requires in-app deletion AND a public web URL. It says "Web deletion URL: does not exist", but that became stale the same day because waitlist-v3 #47 merged at 09:32 UTC and the doc was committed at 09:51 UTC. §4 says "There is no privacy policy". A policy page does exist, but it is a waitlist placeholder (see B).

### A.11 Live policy text (fetched 2026-09-12)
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

### A.12 What the mobile app must do (conclusion)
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

## B. Legal / public pages

### B.1 Repos (from `gh repo list TrenchersAI --limit 100`)
solana-terminal, trenchers_fe, ops-TrenchetsAI, waitlist-v3, trenchers-mobile (internal), support-assistant, router, parser, streamer, tradingview, IS-exchange-backend-old, waitlist-v2, maintenance-page, exchange-web-app, early-access-page and test-grpc. There is **no dedicated docs, GitBook or legal repo**. `docs.trenchers.ai` is served by **waitlist-v3**: `SITE_ORIGIN = "https://docs.trenchers.ai"` (waitlist-v3 `src/lib/site-metadata.ts:4`). Commit 5150a5e on 2026-09-10 reads: "site host is docs.trenchers.ai ... waitlist.trenchers.ai is a 308 to it". The GitHub org profile has no name, company, location or email (`gh api orgs/TrenchersAI`).

### B.2 waitlist-v3 legal pages (VERIFIED, and live)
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

### B.3 Live URL checks (curl -sL, 2026-09-12)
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

### B.4 Frontend (FE) links and routes
- There are no /privacy, /terms or /delete-account React routes. The FE `vercel.json` has host-scoped permanent redirects: `/privacy` to `https://docs.trenchers.ai/privacy` (vercel.json:191-199) and `/terms` to `https://docs.trenchers.ai/terms` (:202-209).
- Signup footer links only Terms: `href="https://docs.trenchers.ai/terms"` (FE `src/pages/signup-page.tsx:46`). `WAITLIST_TERMS_URL = "https://docs.trenchers.ai/terms"` (FE `src/components/auth/auth-modal.tsx:33`, used at :126). The i18n string is "By signing up, you agree to our {termsLink:Terms of Service}." (FE `src/locales/en/common.json:59`).
- **The web app never links to the Privacy Policy** (grep for `trenchers.ai/privacy` in src: 0 hits). No support@ or legal@ email appears in FE src.
- Web analytics that a privacy policy must name, and that deletion must purge or anonymize: PostHog, Mixpanel, Sentry (FE package.json; `src/lib/analytics.ts`). Azure App Insights is rolling out (memory note).

---

## C. Company jurisdiction evidence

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
