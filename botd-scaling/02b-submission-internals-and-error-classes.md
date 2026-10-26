# 02b — Submission internals, signing, post-submit error classes, orphan handling

**Commit: e761296ac (origin/main, 2026-10-25), worktree /home/anand/TrenchersAI/st-wt-botd-audit.** All path:line below are at e761296ac.
02-financial-execution-map.md was written against a STALE tree (fe287fe63, 2026-09-01); its line numbers do not apply here. Behavior differences vs 02 are listed in §0.
Legend: CONFIRMED = seen at path:line. HYPOTHETICAL = reasoned. UNKNOWN = not verified.
Short paths: E = crates/st-engine/src, S = crates/st-sniper/src/bot_engine.rs, D = crates/st-db/src, SOL = crates/st-solana/src.

## 0. Where e761296ac differs from 02 (CONFIRMED)
1. **Bot SELLS no longer resign.** botd builds its executor `.with_bot_sell_recovery()` (crates/st-botd/src/lib.rs:211). `confirm_and_settle` takes the `recover_bot_sells && is_sell` branch (E/executor.rs:6945-7020): rebroadcasts the SAME bytes and calls `resolve_bot_sell` (E/executor.rs:6824-6900), which only declares not-landed when finalized block height > lvbh AND a history status read whose `context.slot >= finalized slot` returns `[None]` (:6866-6879); RPC errors just loop. Timeout/shutdown -> `bot_sell_outcome_unknown` ("may still land", :4366-4368, :6991, :6993) -> claim kept. 02 finding #1 now applies to **BUYS only**.
2. **Resign sign failure is now ambiguous**: `restamp_and_sign(..).map_err(resign_sign_failure)` (E/executor.rs:7189) -> text contains "may still land" (:4420-4425). In 02 it propagated a raw signer error (refund).
3. **New send-side expiry retry** (E/lander/expiry_retry.rs, default ON via `EXPIRY_RETRY` opt-out, :48-51; wired at E/executor.rs:6585-6640, used by all 4 swap submit sites :9708, :12199, :15959, :20265). Re-signs ONCE only if every rail returned `BlockhashExpired` (cannon tags `ALL_RAILS_BLOCKHASH_MARKER`, E/lander/cannon.rs:108-127, :136-140) AND a searched status of sig #1 is NotFound (expiry_retry.rs:104-120). A second-send failure that may have been forwarded is wrapped "may still land" (`resend_may_still_land`, :140-151, :167).
4. `signature_status_searched` (SOL/client.rs:2550) still maps HTTP error (:2575-2578), non-2xx incl. 429 (:2582-2588), JSON parse error (:2592-2595), null/JSON-RPC-error body (:2599-2602) and `processed`-only (:2629-2633) to `NotFound`. NEW: a `processed`-level `err` is also NotFound, not Reverted (:2617-2623).
5. `swap_error_did_not_land` moved to S:16607; adds `OrderNotFillable`, `TradingPaused`, and Privy sign `ExternalAuth` (`st_signing::is_privy_sign_failure`) as did-not-land (S:16607-16640).
6. `record_buy` adds a pending-fee variant (`insert_pending_with_evidence`) but is still 3 non-atomic statements (S:24737-24808).

## 1. Submission internals (LIVE bot path)
- **Lander = Cannon rail race** on all bot swap paths: `submit_with_expiry_retry` -> `submit_via_cannon` (E/executor.rs:6539-6582) -> `cannon::race`. Same signed bytes to every rail (RPC/staked, Helius Sender, one bundle rail Helius-bundle-or-Jito, providers); `Rail::submit` E/lander/rail.rs (bundle carries the same tx). Losers keep running after first ACK. `AlreadyProcessed` counts as success (SOL/submission.rs:43-135). CONFIRMED.
- `SubmissionManager` (E/submission_manager.rs) has no production caller (only `pub use` in E/lib.rs and doc comments). `client_signed.rs` / `cosign.rs`: no reference from st-sniper / st-botd. Privy `sign_and_send` exists only in rewards claim (E/rewards/claim_service.rs:525, :710), not the bot path. CONFIRMED.
- **Layers that re-sign on their own**: (a) send-side expiry retry, once, guarded (§0.3); (b) `confirm_and_settle` resign loop for **non-sell / buy** confirmations (E/executor.rs:7024-7235): BlockhashExpired -> searched requery NotFound (:7096-7111) -> shutdown gate (:7126-7137) -> cap `MAX_RESIGN_ATTEMPTS=3` (:6906, :7140-7150) -> backoff 200/400/800ms -> force-fresh blockhash (:7171) -> re-sign same message (:7189) -> new sig recorded `SigStage::Signed` -> fan-out to rails fire-and-forget (:7215-7222) or primary RPC (:7223). jito.rs: no resign/blockhash logic. A Jito bundle is only re-sent with a NEW signature via (a)/(b).
- `confirm_with_rebroadcast`: poll RPC errors silently ignored (`if let Ok`, E/executor.rs:6698); expiry check only when rebroadcast rails exist (:6785-6792; `get_block_height` errors ignored).
- **Send failure**: rail transport errors incl. 10s timeouts = `SolanaRpc("..: http error")` (SOL/submission.rs:297-307); race aggregates into `TransactionFailed("all landing rails failed: ...")` (cannon.rs:124-127) WITHOUT "may still land"; expiry_retry returns it untouched (expiry_retry.rs:104-105). **Ambiguous** = confirm timeout -> "may still land" (E/executor.rs:7086).

## 2. Signing
- Privy: `signMessage` only, POST `/v1/wallets/{id}/rpc` (D-less: crates/st-signing/src/privy.rs:700-760, method :734); reqwest client 10s total timeout (privy.rs:303); NO idempotency header on signMessage (only on wallet create, privy.rs:443). Privy never broadcasts, so a sign timeout cannot produce an on-chain tx (the bytes never reach a rail). Ed25519 is deterministic: a retried sign of the same message yields the same signature. CONFIRMED; sign failures are did-not-land by design (test S:41905-41945).
- Custodial: `BotSigner::sign_message` is synchronous, in-process (crates/st-signing/src/bot_keystore.rs:329). No network.

## 3. Post-submit error classes and caller mapping
Classifier S:16607-16640: did-not-land = InsufficientBalance, Validation, OrderNotFillable, Jupiter, **SolanaRpc**, RateLimited, ExternalApi, SlippageExceeded, TradingPaused, Privy-sign ExternalAuth, and **TransactionFailed without "may still land"**; anything else = ambiguous.
Buy: Err arm S:15757+ -> release admission, spawned `record_trade_failure`, `if swap_error_did_not_land` -> `wallet_ledger.release` (refund) S:15818-15824; else `commit(guard, outflow)` no confirm S:15916. Sell: `release_sell_claim` on did-not-land S:19927-19930; else claim kept. (Validation-sentinel arms S:15709-15757 release too; all pre-submit Validation.)

Errors that can be returned AFTER bytes were broadcast and are treated as NOT LANDED (refund / claim release):
| # | Error | Site | Why it may have landed |
|---|---|---|---|
| A | `TransactionFailed("all landing rails failed: ...")` with timeouts/transport errors | cannon.rs:124-127; expiry_retry.rs:104-105 | an endpoint that timed out on the RESPONSE may have forwarded the tx. The code itself admits this for the SECOND send ("a timeout... may have forwarded them", expiry_retry.rs:14-16, test S:42583-42588) but not for the FIRST. CONFIRMED path, HYPOTHETICAL frequency. Buy and sell. |
| B | `shared_blockhash_failure` "...(verify on an explorer)" (no "may still land", deliberately — test E/executor.rs:27629-27645) | E/executor.rs:4404-4408; emitted at :7031-7038 (shutdown during resign), :7126-7137 (expiry during shutdown), :7140-7150 (3 resigns exhausted), :7175-7181 (blockhash refresh fail) | preceded only by `signature_status_searched` == NotFound, which includes 429 / HTTP error / processed-only (client.rs:2575-2633). BUYS only now (sells take §0.1). |
| C | Reverted from searched requery | :7068-7080, :7096-7105 | settled revert — correct. |
Resign duplicate (BUY): after expiry, NotFound from a 429 or a still-`processed` original => new signature broadcast (E/executor.rs:7111-7223). If the original was in fact confirmed, the buy lands TWICE; only the second sig is tracked. CONFIRMED path.
Post-confirm: no `?` exits after `confirm_and_settle` at the 4 bot call sites (E/executor.rs:9740, 12226, 15986, 20288 + 120 lines grep); bot fill reads return defaults on error (S:23745-23800). CONFIRMED.

## 4. Orphan token handling — NONE EXISTS (CONFIRMED by grep)
- No job compares on-chain token balances to bot_positions. Greps for getTokenAccountsByOwner/get_token_accounts/orphan/adopt/untracked in st-sniper, st-botd return only wallet-ledger floor-band "adoption" (crates/st-sniper/src/wallet_ledger.rs:281, 1138-1168, SOL reservations) and the alert-only reservation reaper (S `reap_orphans`).
- st-api `census_token_accounts` (crates/st-api/src/routes/bot_wallet.rs:1522-1526) only counts unclosed accounts for a wallet view. `GET /bots/{id}/reconciliation` (crates/st-api/src/bot_reconciliation.rs:1-37, D/bot_reconciliation.rs:121) is SOL-only, read-only. scripts/ only has backfill SQL (scripts/backfill-trade-accounting.sh, backfill-position-pnl.sh).
- tx_cost_resolver (crates/st-botd/src/tx_cost_resolver.rs:65-77): attempt with no bot_trades row and a negative wallet delta is booked as `cost_lamports` of a "reverted" attempt. A landed-but-unpersisted or DUPLICATE buy is therefore silently charged as tx cost (full swap SOL), not surfaced. A duplicate sell (positive delta) is `Free`, invisible. HYPOTHETICAL consequence, CONFIRMED logic.

## 5. Writers and process
| Writer | Caller path:line | Process |
|---|---|---|
| `BotTradeRepo::try_insert` D/repo_bots.rs:6691 | record_buy S:24737; record_sell S:24916 | botd |
| `BotTradeRepo::insert` D/repo_bots.rs:6559 | tests only (D/repo_bots.rs:8563, st-api routes/bots.rs test mod) | none in prod |
| `BotTradeRepo::finalize` D/repo_bots.rs:7624 | no production caller (grep `.finalize(` = hash finalizers only) | none |
| `write_off` D/repo_bots.rs:4586 (tx) | S:24650; crates/st-api/src/routes/bot_wallet/writeoff.rs:930 | botd AND st-api |
| `correct_buy_fill` D/repo_bots.rs:5901 (UPDATE/INSERT fee_ledger :6070-6076) | S:6229 (`apply_recovered_buy_fees`), S:22594, S:25009 | botd |
| fee_ledger `insert_realised` / `insert_pending_with_evidence` D/repo_fee_ledger.rs:94, :105 | S:24803, S:24807, S:24960; E/trade_service.rs:1301 (manual) | botd; st-api for manual |
| fee_ledger `insert_pending` :61, `mark_realised` :224 | no bot caller found | — |
| `record_tx_attempt` D/repo_bots.rs:6440 | hook S:23605 (spawned) | botd |
| bot_wallets (D/repo_bot_wallets.rs:495-1160, D/repo_users.rs:1132, D/repo_bot_archives.rs, D/repo_bots.rs:3388) | crates/st-api/src/routes/bots.rs:4053, 4479; routes/bot_wallet.rs:1198, 1288, 2095; routes/bot_wallet/migrate.rs:901-988 | **st-api only**; no botd/sniper caller |
BotEngine is constructed only in st-botd (crates/st-botd/src/lib.rs); st-api/src/main.rs:1336 is a comment.

## 6. Original-signature persistence
- `SigStage::Signed` hook `tokio::spawn`s `INSERT INTO bot_tx_attempts ... ON CONFLICT (signature) DO NOTHING` (S:23589-23608; D/repo_bots.rs:6440-6446). Not awaited before the rails fire, failure only WARNs. Resigned sigs get the same hook (E/executor.rs:7190-7192). Columns: signature, bot_id, user_id, trade_id, payer — trade_id groups every signature of one attempt.
- => A post-hoc audit CAN detect a double landing (two sigs, same trade_id, both with a debit) IF both inserts committed. Nothing does it today (§4). Insert/broadcast ordering is a race (HYPOTHETICAL loss on crash or DB outage).

## Remaining unknowns
- Real frequency of A/B (needs Loki: "all landing rails failed" with "timeout"/"http error", "resigned with fresh blockhash", searched-status 429 warnings).
- Whether `get_block_height` commitment can declare expiry before the original's slot is confirmed (not read).
- Prod `EXPIRY_RETRY` value (default ON; manifest not checked).
