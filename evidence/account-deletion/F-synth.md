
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
