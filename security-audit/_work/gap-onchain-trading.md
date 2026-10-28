# Gap audit: adversarial on-chain and trading-logic attacks (CHN-)

Extension of the 2026-10-27 read-only audit. Read-only. No secrets printed. No RPC, no transactions, no prod access.

**Code baseline.** `solana-terminal` local ref `origin/main` = `b02340a44397803e57f07e6afebf5a09df977661` (2026-10-28), extracted with `git archive` into the session scratchpad. This is newer than the commit the main audit used (`894447ef3`). All `path:line` evidence below refers to `b02340a44`. Nothing was checked out.
Severity definitions: `05-FINDINGS-REGISTER.md` header. Class: CV / CM / PV / DD / REJ.

## 0. Summary

| Severity | Count | IDs |
|---|---|---|
| Critical | 0 | |
| High | 0 | |
| Medium | 6 | CHN-001 .. CHN-006 |
| Low | 5 | CHN-007 .. CHN-011 |
| Informational | 2 | CHN-012, CHN-013 |
| **Total** | **13** | by confidence: High 4, Medium 7, Low 2 |

Headline: the "zero coverage of Token-2022 / honeypots" gap in the original audit is a coverage gap, not a control gap. The platform has a real, well-tested swap-entry mint guard (section 2, REJ-01). The residual risks are narrower: classic-SPL freeze authority is never checked on the swap path (CHN-002), the guard's exit rule can trap a holder during a fee-hike notice window (CHN-001), there is no platform-level aggregate exposure cap by deliberate decision (CHN-003), bot signal filters are cheaply spoofable (CHN-004), and the MEV envelope is wide (CHN-005).

## 1. Findings

### CHN-001 — Mint guard refuses to SELL a Token-2022 mint during a fee-hike notice window, while the old fee still applies
- **Severity / Confidence / Class:** Medium / Medium / CM (logic flaw confirmed by reading; not executed on chain)
- **Essence:** `transfer_fee_bps` returns `max(older, newer)` of the two `TransferFee` schedules and never compares the `newer.epoch` to the current epoch. The EXIT rule then refuses any sell whose fee exceeds the cap (`MINT_GUARD_MAX_TRANSFER_FEE_BPS`, 400 in prod). A token creator who holds the transfer-fee authority can schedule a 100% fee for epoch N+2. For up to two epochs (about 4 to 5 days) the live fee is still the older one (for example 0%), but every platform exit (manual, order, bot stop-loss) is refused with "Not selling". The comment on `exit_mint_admission` says "a held position must stay sellable", which this contradicts.
- **Affected:** st-engine `mint_guard.rs`, `executor.rs` (swap entry), all bots and manual sells of Token-2022 mints that carry `TransferFeeConfig` (a fee of 0 at launch passes the acquire guard).
- **Evidence:** `crates/st-engine/src/mint_guard.rs:117-127` (max of both schedules, no epoch input), `:185-196` (`exit_verdict` returns `Err(TransferFee)` above cap), `crates/st-engine/src/executor.rs:7934-7937` (sell side routed to `exit_mint_admission` with `?`), `:10718-10765` (refusal text "Not selling"). Acquire side `mint_guard.rs:157-160, 168-178`.
- **Attack scenario / prerequisites:** attacker creates a Token-2022 mint with `TransferFeeConfig` at 0 bps and keeps the config authority (the guard accepts it: fee 0, no hook, no delegate). Victims or bots buy. The attacker calls `SetTransferFee` to 10000 bps. The new rate activates two epochs later. From the moment it is scheduled the platform blocks all exits, including bot stop-loss, so the attacker can dump into the market while holders on this platform cannot sell. Holders who leave through another interface within the notice window lose nothing. Holders who rely on the platform's bot exits are blocked, then taxed.
- **Impact:** holders of an affected position cannot sell through the platform for up to roughly 4 to 5 days. Bots' protective exits silently stop working for that mint.
- **Existing controls:** acquire guard refuses any scheduled or current fee above the cap; exit fails open when the mint account is unreadable (`executor.rs:10725-10733`).
- **Remediation direction:** resolve the effective fee for the current epoch (`epoch >= newer.epoch` then newer, else older) on the EXIT path, and refuse only when the effective fee exceeds the cap. Keep the max rule for acquire. Emit an alert or auto-exit when a held mint's scheduled fee rises, instead of refusing.
- **Verification:** unit test with a hand-built TLV (the module already builds such fixtures at `mint_guard.rs` tests): older=0, newer=10000 at a future epoch, current epoch before it; `exit_verdict` must return Ok(0). Add a bot-level test: stop-loss fires on such a mint.

### CHN-002 — No freeze-authority (or mint-authority) check anywhere on the swap path for classic SPL mints
- **Severity / Confidence / Class:** Medium / High (absence) · Medium (exploitability) / CM
- **Essence:** `mint_guard::refusals` returns an empty list for every classic SPL-Token mint (`if *owner == spl_token::id() { return Ok(Vec::new()) }`). Freeze authority and mint authority on classic mints are therefore not examined by the executor. The only authority checks are bot scorecard gates (`require_freeze_authority_revoked`, `require_mint_authority_revoked`, default ON) and only for non-pump.fun launchpad families. Manual swaps (including pinned-pool and prepare/complete), limit and DCA orders, the legacy SniperEngine and any bot on a non-pump family do not check. A token whose creator keeps the freeze authority is the classic Solana honeypot: buy works, then the holder's token account is frozen and the sell fails.
- **Affected:** st-engine executor (all venues reached from `execute_or_prepare_inner`), st-api `/trade/*`, orders. Production bots are currently limited to pump.fun (`ST__TRADING__BOT_LAUNCHPADS_ENABLED=pump.fun`, `k8s/frankfurt/apps/st-botd.yaml:57`, `st-api.yaml:85`), where the program makes freeze/mint authority impossible, so bots are not exposed today. Manual and order flow is.
- **Evidence:** `crates/st-engine/src/mint_guard.rs:242-248` (classic mint passes with no inspection); `crates/st-engine/src/executor.rs` has no `freeze_authority` read (only a doc line at `:560` mapping a post-hoc "frozen" error); bot-only gates `crates/st-sniper/src/bot_decision.rs:1266-1300` (skipped when `source == pump.fun`) and defaults `crates/st-common/src/types.rs:1874-1888`; `config/default.toml:85`.
- **Attack scenario / prerequisites:** attacker launches a mint on Raydium CPMM, Meteora DAMM or DLMM, Orca or any Jupiter-routable pool, keeps freeze authority, generates apparent volume so it appears on public boards, and waits for buyers. After the buys, the attacker freezes the buyers' accounts and removes liquidity. Prerequisite: the victim buys through the terminal. No Token-2022 extension is involved, so REJ-01 does not apply.
- **Impact:** total loss of the position for the victim (up to the user's chosen size). Sell-side error handling will classify it as "frozen" after the fact only.
- **Existing controls:** FE and indexer surface authority facts on the token card (not verified here); simulation catches an already-frozen account only after the fact.
- **Remediation direction:** read the mint's `freeze_authority` (offset 46 in the 82-byte base) and `mint_authority` in the same cached mint read that already exists (`mint_verdict`), and refuse or require explicit user acknowledgement on a BUY when freeze authority is set. Keep it advisory for exits.
- **Verification:** test fixture: 82-byte classic mint with `COption::Some` freeze authority; `mint_admission` must refuse (or return a typed warning) for BUY and pass for SELL.

### CHN-003 — No platform-level aggregate exposure cap or circuit breaker for bots (deliberate, undocumented in the audit); per-bot loss controls are opt-in
- **Severity / Confidence / Class:** Medium / Medium / PV (design/risk acceptance)
- **Essence:** the per-mint platform caps `max_bots_per_mint` and `max_sol_per_mint_lamports` were removed by founder decision on 2026-07-31 ("must not return"). The admission coordinator is now only a per-(mint, bot) double-buy guard. Combined with many bots sharing a small set of preset filters, an attacker who can satisfy those filters (CHN-004) draws every matching bot into one mint with no collective limit. The same history says the cap was the "self-sandwich mitigation". Per-bot loss controls exist but are opt-in: `pnl_limit_enabled` defaults to false, `stop_loss_mult` may be 0 (off), `max_open_positions` 0 means unlimited, `sol_buy_amount_lamports` has no upper bound beyond the wallet balance. Global switches that DO exist: `bot_buy_kill_switch` (runtime_config), per-launchpad `bot_launchpads_paused`, `TradingGate` for st-api manual trades, and `bot_launchpads_enabled`.
- **Affected:** st-sniper coordinator and bot_engine, st-botd.
- **Evidence:** `crates/st-sniper/src/coordinator.rs:1-12` (removal), `crates/st-sniper/src/rebuy_guard.rs:19-22`, `crates/st-db/src/live_config.rs:268-272` (legacy rows inert), `crates/st-api/src/admin_bounds.rs:34-41` (writes refused), `crates/st-common/src/validation.rs:72-77, 153-156` (permissive by design, 0 = unlimited), `crates/st-common/src/types.rs:1689-1715` (P&L limit default off), `crates/st-db/src/live_config.rs:320-324` (`bot_buy_kill_switch`).
- **Attack scenario / prerequisites:** attacker deploys a pump.fun token, orchestrates 10 to 30 funded wallets to satisfy common preset gates (CHN-004), and sells into the combined buy flow of all matching bots in the first minutes. Cost to the attacker: pump.fun fees on the staged volume plus gas. Revenue: the bots' aggregate buy size.
- **Impact:** repeated, correlated losses across many users' bot allocations; limited per user by their own buy size and allocation, unlimited in aggregate.
- **Existing controls:** per-bot wallet balance and reservation ledger, `max_open_positions` (user-set), `rebuy_guard`, the operator buy kill switch, data-quality gate (`data_quality_gate.rs`), rejected mints.
- **Remediation direction:** this is a product decision; if the founder wants to keep "no hard cap", add detective controls instead: per-mint aggregate-flow alert (sum of bot buys per mint per minute across users), automatic `bot_buy_kill_switch` when platform-wide realised loss in a rolling window exceeds a threshold, jitter/lottery admission as the file's own comment proposes. Document the accepted risk in the register.
- **Verification:** staging replay: N synthetic bots with identical config against a replayed pump.fun launch; assert the alerting metric fires and the breaker trips at the configured loss.

### CHN-004 — Signal classifications and anti-rug gates are cheap to spoof by design
- **Severity / Confidence / Class:** Medium / Medium / PV
- **Essence:** the bots' anti-rug gates use shape heuristics an attacker with a wallet farm satisfies trivially.
  - "Insider" is decided only by transaction shape: a wallet that received the token in a tx it did not sign, or a swap paying out to two or more wallets. Funding-graph analysis was deliberately dropped. Wallets that each sign their own buys, funded from unrelated sources, are never insiders.
  - Wash detection flags only a single wallet dominating trades (`dominance > wash_single_wallet_dominance`, among at least `wash_min_trades` trades). N wallets each under the threshold pass.
  - Buy-time spread, buy-size entropy, `min_unique_wallets`, recent buy ratio and "first window volume %" are all measured over observable on-chain buys that the attacker authors.
  - Unknown facts fail closed on non-pump families (good), but the facts themselves are attacker-shaped.
- **Evidence:** `crates/st-indexer/src/insider_shape.rs:1-60` (rule and rationale), `crates/st-sniper/src/bot_decision.rs:745, 757, 762, 782, 3400-3423` (`should_buy` gates and `is_wash_trading`), `docs`-referenced validation of the insider rule only on 12 tokens (`insider_shape.rs:18-24`).
- **Attack scenario / prerequisites:** see CHN-003. No privileged access. Capital: staged buys that the attacker later sells back (the attacker keeps the tokens, so staged volume is mostly recoverable).
- **Impact:** gates give users a false sense of safety; amplifies CHN-003.
- **Existing controls:** multiple independent gates, creator launches gate, global-fees-paid floor, data-quality gate, mint guard.
- **Remediation direction:** add cross-wallet clustering signals that are expensive to fake (shared first funder across more than two hops, same-slot or same-block funding, identical ATA creation payer), a minimum count of distinct funding sources, and treat "Global Fees Paid" as the primary economic signal (it costs the attacker real fees). Present gate results as heuristics, not safety.
- **Verification:** red-team fixture: 12 wallets, independent funders, randomised sizes and timing; assert at least one gate rejects, or document that none does.

### CHN-005 — MEV exposure envelope is wide: slippage ceiling 50%, aggressive presets, default mode Off, and silent-ish downgrade of "Secure/Reduced" to public RPC
- **Severity / Confidence / Class:** Medium / Medium / PV
- **Essence:**
  - Server slippage ceiling is 5000 bps (50%) (`config/default.toml:88`; raisable to 10000 by env; the prod override lives in the encrypted secret, value not read). Bot presets use 3%, 8%, 25% and 50% buy slippage.
  - `MevMode` defaults to `Off` (public path) when the client sends neither `mev_mode` nor `mev_protect`. Bot buys set `mev_protect: true` (Reduced).
  - When a tipped route is too large (>1232 B) or the wallet cannot afford the overhead on an exit, the executor drops the tip and, if no no-tip private rail exists, lands on public RPC with `secure_public_downgrade = true`. This is flagged to the FE but the trade proceeds. An attacker controls route complexity only indirectly (via the token they induce a victim to trade).
  - Priority fee and Jito tip are user-controlled (TRD-007); `landing_tip_lamports` accepts up to `u64::MAX` in bot config.
- **Evidence:** `crates/st-common/src/types.rs:218-231` (MevMode default Off), `crates/st-sniper/src/bot_engine.rs:20476` (bot buy `mev_protect: true`), `crates/st-sniper/src/presets.rs:118, 139, 160, 181`, `crates/st-engine/src/executor.rs:7657` (server slippage check), `:8900, 9090, 9289` (downgrade to public), `:6170-6190` (Secure/Reduced refuse only when Max Fee cap drops tips; strict lanes default on), `crates/st-common/src/validation.rs:2095-2101` (u64::MAX tip bid accepted).
- **Attack scenario / prerequisites:** attacker sandwiches a public-mempool buy with 25 to 50% slippage on a thin pump.fun or PumpSwap pool; extraction equals up to the slippage envelope.
- **Impact:** value extraction from users and bots, bounded by their slippage setting. Not a platform fund loss.
- **Existing controls:** pre-submit simulation for every non-manual source (`sim_policy.rs`, skip only for Manual and only when `ST_SKIP_SIM_MANUAL` is truthy, default off); on-chain `min_out` enforced by venue programs; venue fee cap refuses launch-fee trap pools; downgrade is surfaced via `MevOutcome`; Reduced is private-only under `MEV_STRICT_LANES`.
- **Remediation direction:** lower the server ceiling (for example 15 to 20%) and have presets above it require an explicit confirmation; make `Secure` refuse (not downgrade) on oversize and on exit affordability when the user chose Secure; default FE and API to Reduced.
- **Verification:** unit tests asserting `Secure` + oversize route returns a typed refusal; config test that `max_slippage_bps` in prod secrets is at most the policy value (ops check).

### CHN-006 — Runtime-config consumer applies rakeback/fee tiers with no bounds; bounds exist only on the admin write path
- **Severity / Confidence / Class:** Medium / Medium / CM (severity depends on DB-003 or any direct DB write; Low if DB-003 is fixed)
- **Essence:** `load_snapshot` parses `rakeback.tier_bps` into `[u16; 6]` and `fees.tier_bps` into `[u16; 5]` with no clamp. The 50% rakeback and 5% fee bounds live only in `admin_bounds::validate`, enforced by the admin HTTP handler. Any actor that can write `runtime_config` (DB-003: `anon`/`authenticated` hold DML on `public`, RLS off; DB-004: all services run as `postgres`) bypasses them. A rate up to 65535 bps means a rakeback credit of 6.55x the fee per trade. Also loaded unbounded: `bot_signer_mode`, `bot_buy_gate_mode`, `bot_buy_kill_switch`, `trading_enabled`.
- **Evidence:** `crates/st-db/src/live_config.rs:199-226` (no bounds), `crates/st-api/src/admin_bounds.rs:210-262` (bounds only here), `crates/st-api/src/state.rs:337-358` (`rakeback_tier_table` returns the loaded array verbatim), `crates/st-api/src/trade_hooks.rs:227, 927`, `crates/st-api/src/rakeback_sweep.rs:74, 137`, `crates/st-common/src/types.rs:2607-2609`. Comment at `crates/st-engine/src/executor.rs:4262-4264` assumes `bps <= 10_000`, which a u16 source does not guarantee.
- **Attack scenario / prerequisites:** attacker with DB write (via DB-003 or a compromised service) sets `rakeback.tier_bps` to maximum values and trades with their own accounts to accrue payable rakeback, then claims. Payout is bounded by the float in the dedicated payout wallet (`rakeback_payout.rs:1-12`), so the cap on loss is that float plus ledger corruption cleanup.
- **Impact:** drain of the rakeback payout float; corrupted accrual ledger.
- **Existing controls:** payout wallet holds only the reward float; claims are journal-first with a reconciler (original audit §12); `admin_bounds` on the legitimate path.
- **Remediation direction:** re-validate at load time (reject the whole row and keep the last good snapshot if any entry is out of bounds); clamp `rakeback_bps + referral_bps <= 10_000 - platform_margin` at the use site; fix DB-003.
- **Verification:** unit test: `load_snapshot` with `[65535; 6]` keeps defaults and increments a metric; property test: credited rakeback never exceeds the fee for any bps array.

### CHN-007 — Legacy `SniperEngine` is armed with live buys on an unauthenticated Redis channel
- **Severity / Confidence / Class:** Low / Low / PV (population of live legacy snipers unknown)
- **Essence:** st-api starts `SniperEngine`, which subscribes to `grpc:new_tokens` and, for every user with an enabled sniper config and `paper_mode=false`, runs the legacy RugCheck/GoPlus-based scanner and then a live `execute_trade` (source Sniper). The comment says no deployed publisher has emitted that channel since 2026-06-13, so the path is dormant but not disabled. The `/sniper/*` routes remain live and `paper_mode` is user-settable. Redis has no auth (DB-001), so any pod can PUBLISH a crafted `NewToken` for an attacker-controlled mint.
- **Evidence:** `crates/st-api/src/main.rs:930-945, 1486-1500`, `crates/st-sniper/src/engine.rs:40, 238, 334-345, 466-600`, `crates/st-api/src/router.rs:1346-1353`.
- **Attack scenario / prerequisites:** Redis foothold (DB-001) and at least one user with a live legacy sniper config. The attacker publishes a new-token event for a mint that scores at least 60 on third-party scanners. Each live-config user buys `buy_amount_sol` (per-user in-memory `SpendLimit`).
- **Impact:** forced purchases of an attacker mint in affected users' wallets; bounded by each user's spend limit and by the mint guard, which still runs inside the executor.
- **Existing controls:** mint guard and simulation inside the executor; in-memory spend limit; the channel is quiet in practice.
- **Remediation direction:** remove `SniperEngine` (the code comment already plans this) or gate its `start()` behind an explicit flag defaulting off, and drop the `/sniper/*` live path.
- **Verification:** staging: publish a synthetic event on `grpc:new_tokens`; assert no buy occurs with the flag off.

### CHN-008 — Buy and manual swap re-sign on blockhash expiry with weaker "not landed" evidence than the bot-sell path
- **Severity / Confidence / Class:** Low / Low / PV
- **Essence:** bot sells use `resolve_bot_sell`: no re-sign, absence proven against finalized expiry and a history read whose context covers the finalized bank. Buys and manual swaps instead re-sign after `get_block_height() > last_valid_block_height` and one `getSignatureStatuses(searchTransactionHistory)` returning NotFound, where "processed-only", an RPC error or HTTP non-2xx are all mapped to NotFound. Up to 3 re-signs. A tx that landed in the last slots before expiry on a node the status call does not see could be followed by the re-signed twin, giving a double buy or double sell. Likelihood is very low; the effect is a second fill of the same size.
- **Evidence:** `crates/st-engine/src/executor.rs:6909` (`MAX_RESIGN_ATTEMPTS = 3`), `:6939-6975` (bot sell takes the safer branch), `:7096-7160` (re-sign path), `crates/st-solana/src/client.rs:2538-2560` (error and processed map to NotFound), `:3002-3007` (`get_block_height` commitment is the client default).
- **Impact:** duplicate fill; bounded by trade size.
- **Existing controls:** per-(mint, bot) admission idempotency; first-signature status check; wallet balance.
- **Remediation direction:** use the same finalized-expiry plus history-context proof before any re-sign for buys; or never re-sign and surface "unknown" like the bot-sell path.
- **Verification:** fault-injection test with a lagging status RPC returning NotFound for a landed signature; assert no second signature is created.

### CHN-009 — Jito tip account list trusted from a remote response; tip ceilings are optional
- **Severity / Confidence / Class:** Low / Medium / DD
- **Essence:** tip accounts are fetched from the block engine's `getTipAccounts`, cached 1 hour, and accepted without comparison to the pinned list. The static fallback list (8 accounts, matching Jito's published set) is used only when the fetch fails or returns nothing. If the block-engine URL (env/config) or the TLS path were attacker-controlled, tips would go to attacker accounts. The per-family tip is a floor unless `max_tip_lamports` is configured per provider (optional field), so the user-set tip can be paid to each raced family; `u64::MAX` bot bids are accepted.
- **Evidence:** `crates/st-engine/src/jito.rs:150-166` (fallback), `:496-592` (fetch, cache, pick), `crates/st-engine/src/lander/rail.rs:78-84` (`max_tip` optional), `crates/st-config/src/lib.rs:850-866`, `crates/st-common/src/validation.rs:2095-2101`.
- **Impact:** self-harm class (user's own tip) unless config is subverted; then redirected tips.
- **Existing controls:** HTTPS to the configured engine; random account per bundle; provider tip accounts for non-Jito rails come from static config; TRD-007.
- **Remediation direction:** intersect fetched accounts with the pinned list (log and alert on unknown accounts); require `max_tip_lamports` for every tipped provider and add a global tip ceiling.
- **Verification:** unit test: fetched list containing an unknown key is rejected and the fallback is used.

### CHN-010 — SOL/USD oracle has staleness protection but no sanity band, confidence gate or verification-level check; the Redis mirror is writable by any pod
- **Severity / Confidence / Class:** Low / Medium / DD
- **Essence:** the indexer decodes the Pyth `PriceUpdateV2` account by locating the 32-byte feed id anywhere in the account data. It requires price > 0, strictly newer `publish_time` and age at most 60 s. It does not read `conf`, the `verification_level` byte or the account owner (documented "don't currently gate on the owner"), and has no deviation limit against the previous value. The price is mirrored to Redis `price:SOL_USD` with an absolute expiry (good); readers (`get_sol_usd_decimal`, `sol_usd_minute`, copy feed, bots' USD gates, ledger rates) trust whatever the key contains. With DB-001 any pod can SET that key. No Coinbase fallback exists in the code; the only constant fallback is `SOL_USD_FALLBACK = 150.0` in `pumpportal_subs.rs`, a display path.
- **Evidence:** `crates/st-indexer/src/oracle.rs:99-108, 450-505, 522-531, 2150-2200`; `crates/st-api/src/providers/sol_price_feeder.rs:104-135`; `crates/st-api/src/sol_usd_minute.rs:8-17`; `crates/st-api/src/providers/pumpportal_subs.rs:102-111`; `crates/st-sniper/src/bot_decision.rs:230-248` (bot derives `sol_usd = price_usd / price_sol` from the frame).
- **Attack scenario / prerequisites:** Redis write access (DB-001) to set `price:SOL_USD` to an arbitrary positive value within its TTL, or a parser-offset corruption of the account. Effects: USD-denominated gates and cards, USD volume feeding tiers/points/leaderboards, `sol_usd_minute` history rows (first writer wins, so a bad minute persists), stable-quoted copy-feed conversion.
- **Impact:** wrong USD figures and tier/point inflation; no direct custody effect found (fees and rakeback are lamport-denominated; bot buy sizes are SOL).
- **Existing controls:** 60 s staleness gate, monotonic publish_time, PXAT expiry, decimal-exact parsing, `sol_usd_minute` skips on absent price instead of fabricating.
- **Remediation direction:** reject frames whose price deviates more than X% from the last accepted value without a second corroborating source (Hermes), add `conf/price` gate, check `verification_level == Full`; ACL the Redis key (DB-001).
- **Verification:** unit tests with a Partial-verification fixture and a 10x price jump fixture.

### CHN-011 — `treasury_sweep`: audit gaps and single-key destination (body now reviewed; no fund-redirection flaw found)
- **Severity / Confidence / Class:** Low / High / DD
- **Essence:** reviewing the previously skipped body found sound mechanics (per-shard keypair derived in-process, ops wallet pays fees, `concurrencyPolicy: Forbid`, 30 s confirm, destination pinned in the manifest as a reviewable diff, transfer of `balance - float`). Gaps: (1) audit-row inserts are `let _ =` after the chain action, so an insert failure silently loses the record; (2) a tx that is submitted but not confirmed within 30 s is audited as `failed` with amount 0 although it may still land, so `treasury_sweeps` can understate swept totals; (3) the destination is a single EOA (the manifest says "Owner: Anand's wallet", Squads upgrade path pending); (4) the CronJob mounts the whole `trenchers-secrets` Secret via `envFrom` though it needs only the seed and ops-payer key (K8S-001 root cause); (5) no allow-list or hash check on the destination at runtime, so the manifest is the only control.
- **Evidence:** `crates/st-engine/src/bin/treasury_sweep.rs:381-420` (swallowed inserts), `:560-585` (unconfirmed treated as Failed), `:150-160`; `k8s/frankfurt/apps/treasury-sweep.yaml:17-20, 60-75` (Forbid, envFrom, destination).
- **Impact:** accounting drift; single-key exposure of all fee revenue after sweep.
- **Existing controls:** Forbid concurrency, reviewable destination, bounded ops wallet, ATA idempotency.
- **Remediation direction:** insert a `pending` audit row before submit and update after; record unconfirmed as `unknown` with the signature; move the destination to a multisig; narrow the Secret mount to the two keys.
- **Verification:** failure-injection: kill the audit insert and the confirm; assert a row exists with the signature.

### CHN-012 — Live copy-trading is not on `main`; forward-looking risks recorded
- **Severity / Confidence / Class:** Informational / High / DD
- **Essence:** `st-copytrade` on main never executes: `process_target` records `PaperCopy` and returns, with a comment that execution waits on decoded swap parameters. Its HTTP routes are owner-scoped (`list_by_user` before `set_enabled`/`delete`; `delete` has `AND user_id`). The real copy product is a separate branch (`origin/feat/copy-trading`, "branch consumer") fed by the wallet-tracker `copyfills:{region}` Redis stream, with `WT_COPY_EMIT: "off"` in prod. The question "can a leader front-run its own followers" cannot be answered on main code. Design notes for the merge review: the stream is unsigned on an unauthenticated Redis (same class as DB-002); the only staleness defence is the producer's 5 s BUY age gate and the consumer's entry-premium gate (the doc says the consumer has no age gate); a leader can trade a small mint first, then be followed.
- **Evidence:** `crates/st-copytrade/src/engine.rs:424-495` (paper only; PaperCopy at :490), `crates/st-api/src/routes/copytrade.rs:121-190`, `crates/st-db/src/repo_copytrade.rs:82-141`, `k8s/frankfurt/apps/st-wallet-tracker.yaml:230`, `docs/architecture/st-wallet-tracker.md:4484-4495`.
- **Remediation direction:** make "signed stream frames", per-leader follower caps, leader-quality filters, max entry premium and the mint guard part of the merge checklist.
- **Verification:** re-audit when the branch merges.

### CHN-013 — Account deletion: design verified; one stale doc and one by-design irreversible loss
- **Severity / Confidence / Class:** Informational / High / DD
- **Essence:** deletion has a real step-up (a fresh Privy sign-in on a different session, fail closed) despite `account_deletion/mod.rs` saying "There is no step-up". Main-wallet funds block a deletion; platform-held bot wallets with value require only an acknowledgement and are then unrecoverable because `privy_user` erasure destroys the key and the commit nulls the local keystore columns. This is a deliberate product decision, not a flaw, but it is the only path where funds are destroyed on a user's ack.
- **Evidence:** `crates/st-api/src/account_deletion/mod.rs:8-9` (stale text), `crates/st-api/src/routes/account_deletion.rs:310-325, 362-405, 790-850`, `crates/st-api/src/account_deletion/snapshot.rs:11-33`, `commit.rs:584-586`.
- **Remediation direction:** fix the module comment; add a "sweep bot wallet to main wallet" step to the wind-down before erasure.

## 2. Rejected hypotheses (checked, found safe)

| ID | Hypothesis | Verdict and evidence |
|---|---|---|
| REJ-01 | No Token-2022 extension screening before spending funds | Rejected. `mint_guard` parses the TLV tail and refuses non-zero or scheduled transfer fee above a cap (400 bps in prod), permanent delegate, active transfer hook (zero program id ignored), non-transferable, paused or pausable-with-authority, and default-frozen state. Unreadable mint refuses a buy (fail closed), 3 retries, 1.5 s each. Extension ids and layouts match the SPL spec. Evidence: `mint_guard.rs:25-33, 242-307`, applied at swap entry for every venue before any build or submit `executor.rs:7926-7945, 7964-7966`, with a 60 s verdict cache (documented). Tests pin hand-built bytes (`mint_guard.rs` tests). Residual: CHN-001, CHN-002. |
| REJ-02 | Bot buy decision paths skip safety checks on pump.fun | Rejected. The scorecard omits authority and extension rows for pump.fun because the program guarantees them, but the executor-level mint guard still runs for every bot buy. Prod bots are limited to pump.fun (`ST__TRADING__BOT_LAUNCHPADS_ENABLED=pump.fun`). Non-pump families: authority, extension and SOL-quote gates default ON and unknown facts fail (`bot_decision.rs:1266-1300`, `types.rs:1874-1888`). |
| REJ-03 | Token-2022 `ScaledUiAmount`, interest-bearing mint distorts amounts | Not found on the paths sampled: parsers explicitly ignore UI amounts (`raydium_clmm.rs:2146`, `whirlpool.rs:2228-2330`), `mint_account.rs` documents the extension ids. Sampled only. |
| REJ-04 | Mutable metadata update authority is exploited by bots | Metadata mutability affects name, symbol and URI only. No money gate reads it on main. Informational at most. |
| REJ-05 | Pre-submit simulation can be skipped by bots or attackers | Rejected. `SimPolicy::resolve` allows the skip only for `TradeSource::Manual` and only when `ST_SKIP_SIM_MANUAL` is truthy (default off, fail-closed parse). Bot, sniper, order and copytrade traffic always simulates. `sim_policy.rs:1-120`. |
| REJ-06 | Copy-trade: user A can follow, toggle or delete user B's targets | Rejected. All routes carry `AuthUser`; `set_enabled` and `delete_target` first list the caller's own rows and 404 otherwise; `delete` is `WHERE id AND user_id`. `routes/copytrade.rs:121-190`, `engine.rs:243-296`, `repo_copytrade.rs:127-141`. (`toggle(id)` by id alone is only reachable after that ownership lookup; APP-007 covers the 403/404 oracle.) |
| REJ-07 | Leader wallet front-runs followers via st-copytrade | Not applicable on main: the engine only paper-logs (CHN-012). |
| REJ-08 | Tip account list can be redirected through the lander providers | Static `tip_accounts` come from validated config and a malformed key fails startup (`rail.rs:96-110`); only the Jito dynamic list is remote (CHN-009). |
| REJ-09 | Sell-side duplicate execution of bot exits | Bot sells never re-sign; they resolve by finalized-expiry proof (`executor.rs:6827-6900, 6939-6975`). |
| REJ-10 | Replay of a signed transaction or durable-nonce misuse | No durable nonce or `AdvanceNonce` use outside the wallet-tracker parser; replay window is the blockhash lifetime and Solana de-duplicates by signature. Client-signed swaps sign server-assembled bytes only (`client_signed.rs:1-60`, original audit §12). |
| REJ-11 | Fee and lamport rounding abuse | Fees are floor-rounded with u128 intermediates (`executor.rs:4267-4269`); dust-sized trades round the fee to zero but are dominated by network fees. No exploitable asymmetry found. Sampled. |
| REJ-12 | Coinbase fallback or manipulated off-chain price feeds the bots | No Coinbase price source exists in the code. SOL/USD comes from the on-chain Pyth account (Hermes fallback) with freshness gating. Bots price in SOL; USD only in cards and gates. Residual: CHN-010. |
| REJ-13 | Account deletion lets a stolen session wipe the account | Rejected for a session-only thief: commit needs a Privy sign-in newer than and different from the anchored session, fail closed (`routes/account_deletion.rs:310-325, 790-850`). |
| REJ-14 | Treasury sweep destination can be changed at runtime by env or Secret | Explicit env in the manifest beats `envFrom`; a destination change is a reviewable PR (`treasury-sweep.yaml:66-75`). Residual: CHN-011. |
| REJ-15 | Kill switch absent | Present in several forms: `bot_buy_kill_switch` (runtime_config), per-launchpad `bot_launchpads_paused`, `TradingGate` for st-api trades, `bot_launchpads_enabled`. See CHN-003 for what is missing (automatic breaker). |

## 3. Coverage and honesty

Read in depth: `st-engine/src/mint_guard.rs`, the swap-entry section and `mint_admission`/`exit_mint_admission` in `executor.rs`, `sim_policy.rs`, `jito.rs` (tip accounts), `treasury_sweep.rs` (body to line 700 plus the manifest), `st-copytrade` (all), `st-sniper` `filter.rs`, `spend_limit.rs`, `coordinator.rs` header, the buy-gate functions of `bot_decision.rs` (`should_buy`, launchpad safety gates), `live_config.rs`, `admin_bounds.rs`, `oracle.rs` decode and gating, `account_deletion` routes, snapshot header and commit header.

Only sampled or not read:
- `executor.rs` is about 39 k lines; I read the swap-entry, mint-guard, confirm/resign and oversize-ladder regions only. Venue builders (pump, pumpswap, meteora, raydium, orca) were not read line by line; the guard is applied before them.
- `bot_engine.rs` (about 70 k lines) and `bot_decision.rs` (about 11.8 k lines): gate functions and request construction only. Position sizing, PnL accounting and per-bot reservation logic not reviewed.
- `treasury_sweep.rs` lines 700 to 1015 (ensure pass, wSOL unwrap helpers) skimmed by header only.
- `account_deletion/commit.rs`, `preflight.rs`: headers and funds-handling comments only.
- Insider, cohort and bundle derivation: `insider_shape.rs` and `insider_graph.rs` headers; the indexer computation was not verified against chain data.
- The remaining `trade_hooks.rs` / `rakeback_sweep.rs` accrual arithmetic was located but not fully traced; CHN-006 rests on the absence of a clamp at the read site.
- Prod values for `ST__TRADING__MAX_SLIPPAGE_BPS`, `ST__TRADING__MINT_GUARD_ENABLED` and provider `max_tip_lamports` are in the encrypted Secret or unset and were not read; defaults assumed from code.
- Live data (bot population, legacy sniper users, on-chain behaviour of any specific token) was not examined; no RPC or prod queries made.
- FE-side warnings (authority badges, Secure-mode copy) not inspected.
- The `feat/copy-trading` branch was not read (outside `origin/main`).
- st-ai and MCP write tools that can create or modify bots (with unbounded tips, slippage and sizes) were not re-examined here; prompt-injection driven bot config is covered only by the original audit's MCP section.
