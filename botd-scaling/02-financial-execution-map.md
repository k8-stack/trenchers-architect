# 02 — Financial execution map (LIVE bots) + crash-at-every-stage

**Verified at commit e761296ac (origin/main, 2026-10-25)**, worktree /home/anand/TrenchersAI/st-wt-botd-audit. Re-verification 2026-10-26 of the earlier version written against stale fe287fe63 (2026-09-01). AUDIT ONLY, no code changed.
Legend: CONFIRMED = seen in code at path:line. HYPOTHETICAL = reasoned, not proven. UNKNOWN = not verified.
Short paths: `B` = crates/st-sniper/src/bot_engine.rs (69293 lines), `E` = crates/st-engine/src/executor.rs (38801), `W` = crates/st-sniper/src/wallet_ledger.rs, `R` = crates/st-db/src/repo_bots.rs, `F` = crates/st-db/src/repo_fee_ledger.rs, `C` = crates/st-solana/src/client.rs.

## Changes since fe287fe63 that matter
DEFECT -> FIXED / MITIGATED
- **Ambiguous (may-still-land) BUY is now persisted.** The arm writes a zero-cost-basis `bot_positions` row via `record_unconfirmed_position` (B:16045, impl B:24839-24846 `upsert_open`), so a restart rehydrates it; the tx-cost resolver charges the SOL via `bot_tx_attempts`. Was RAM-only (old §8 / §9). Still best-effort: if that upsert fails it is RAM-only again (B:16045-16050).
- **Bot SELLS no longer re-sign after blockhash expiry.** botd builds its executor `.with_bot_sell_recovery()` (crates/st-botd/src/lib.rs:211, E:21201). For a sell, `confirm_and_settle` E:6945-7019 keeps the SAME signature, polls `getSignatureStatuses` with history for up to `bot_sell_recovery_timeout` 120 s (E:4872), and only declares not-landed when the history read made AFTER the finalized height passed `last_valid_block_height` returns `[None]` with `context.slot >= absolute_slot` (E:6824-6900, message E:6876-6879). RPC errors keep it unresolved -> `bot_sell_outcome_unknown` ("may still land", E:4366-4369) -> claim kept. Shutdown breaks the wait with the same ambiguous error (E:6981-6993). Old finding #1 is FIXED for sells, STILL OPEN for buys.
- **A failed re-sign is now ambiguous**, not refund: `resign_sign_failure` adds "may still land" (E:4410-4425, used E:7189).
- **Duplicate bot_trades swallow no longer opens a phantom position silently**: `record_buy` checks whether the position row exists and, if not, returns Err so the persist-failed arm keeps a RAM position (B:24750-24758, `swallowed_buy_outcome` B:23087-23115, TRE-4949). This is detection, not repair: no durable row is written.
- **Sell full-exit delete is instance-scoped** (`delete_instance(bot, mint, opened_at)`, B:24912-24934) so a stale copy cannot delete the live row.
- **Pending buy fees use a PG transaction** with `SELECT ... FOR UPDATE` on the buy row and existing fee rows (F:105-189, `insert_pending_with_evidence`). Realised fees still use a plain INSERT.
- **New send-side expiry retry** (`EXPIRY_RETRY` default ON, crates/st-engine/src/lander/expiry_retry.rs:1-40): re-sends once only when every rail rejected the blockhash at preflight (nothing forwarded) AND searched status is NotFound. Low duplicate risk because the first tx was never forwarded.
- **Prod contention backend is probably Redis, not in_memory**: `CONTENTION_BACKEND` key now exists in k8s/frankfurt/secrets/secrets.enc.yaml:28; ciphertext is 5 bytes, matching "redis" not "in_memory" (HYPOTHETICAL by length; selection code crates/st-botd/src/lib.rs:222-233).
- New durable fee-recovery worker (`recover_buy_fees_once` B:6122, crates/st-sniper/src/buy_fee_recovery.rs:1-4, migration 20261017130000_bot_buy_fee_recovery.sql) repairs fee amounts on saved buy rows only; it does not create missing trade/position rows.

STILL OPEN (unchanged in substance)
- BUY re-sign after expiry still treats RPC/429 as NotFound (E:7093-7111, C:2550-2600). Code comments now admit it (E:4413-4416).
- `record_buy` / `record_sell` still 3 separate auto-commit statements, no transaction (B:24668-24836, B:24853-24988).
- No durable buy intent before submit; `bot_tx_attempts` insert is still `tokio::spawn`ed (B:23604-23612).
- Landed-buy persist failure: RAM only, no retry (B:15642-15703).
- Committed-pending reservations are never cleared by resync (W:72-78, W:670-678).
- Drain 30 s vs first 30 s confirm window + fill read + persist (crates/st-botd/src/lib.rs:621-636, E:4870, B:7856-7930).

## 0. Ledger backend actually in force (CONFIRMED)
- Two backends behind `WalletLedgerStore` (W:244): `InMemoryWalletLedger` (W:499, impl W:737) and `RedisWalletLedger` (W:1337, impl W:1730), keys `walletfree/walletinflight/walletseq:{user}` (W:27-29) plus `walletfloor` (B:14229-14234).
- Backend = env `WALLET_LEDGER_BACKEND`; anything but "redis" => InMemory (crates/st-sniper/src/wallet_ledger_bootguard.rs:67-71).
- Prod manifest k8s/frankfurt/apps/st-botd.yaml:15-17 replicas 1, Recreate; terminationGracePeriodSeconds 40 (:28). No `WALLET_LEDGER_BACKEND` key anywhere in k8s/ (grep, incl. SOPS key names) => prod runs **InMemory** (CONFIRMED by absence).
- Bot-wallet (per-bot Privy wallet) bots ALWAYS get a per-bot InMemory ledger regardless of backend: `select_wallet_ledger_at_spawn` B:4830, bot-wallet arm B:4873-4884 `InMemoryWalletLedger::for_user`. Shared-wallet live bots get the per-user ledger of the configured backend (B:4945+). Call site B:6563-6593.
- Reservation tokens are INERT; Drop only WARNs; reaper alert-only (W:32-45, W:133-195).
- Cadences: orphan TTL 45 s (B:237), reaper 22.5 s (B:241), resync 60 s (B:252).
- NEW: buy reservation now goes through `reserve_buy_owned` with a durable exit-gas floor that FAILS CLOSED if the floor cannot be written (B:14229-14266).

## 1. Buy path trace (LIVE)

| # | Step | Code (CONFIRMED at e761296ac) |
|---|------|------------------|
| 1 | Bot task loop | `run_bot_task` B:10446; Stop arm B:10928 |
| 2 | Buy attempt entry | `try_buy` B:13743; called inline B:11666, B:12687 |
| 2a | Rebuy guard (RAM, per task) | `rebuy_guard.blocks` B:13879; `mark_traded` on land B:14932 (before persist) |
| 2b | Exit-only / security / data-quality gates | exit-only snapshot B:13944; data quality B:14741 area |
| 2c | Runtime gate mode | `resolve_bot_runtime(&snap, ctx.gate_mode)` B:14155 (fn B:1789) |
| 3 | Reserve full outflow | `reserve_buy_owned` B:14266; clamp retry B:14336-14348 |
| 3a | Per-mint admission | `ctx.contention.try_admit_buy` B:14626; on reject `release` B:14636 |
| 3b | Pre-swap refusals release | rejection verdict B:14711, data quality B:14741, trading hours B:14768, PnL hold B:14797 |
| 4 | trade_id in RAM only | `Uuid::new_v4()` B:14858; `fee_account_for_trade` B:14859 (fn B:9748) |
| 4a | Headroom | `resolve_free_headroom` B:14876 (fn B:1817) |
| 5 | Execute | `execute_buy_with_retries_timed` (retries only provably-not-landed slippage/would-fail, `swap_error_is_slippage_retryable`) -> `execute_swap_with_timing` B:16466; live impl B:23486-23624 -> `execute_swap_with_fee_account` E:7287 |
| 6 | Landed: commit | `wallet_ledger.commit(guard, actual_outflow)` B:15091 |
| 7 | Persist fill | `ctx.persist.record_buy` B:15426 |
| 8 | Recorded -> confirm reservation | `confirm(ticket)` B:15442; RAM `open_positions.insert` B:15514 |
| 8a | Duplicate (row + position exist) | `BuyRecorded::Duplicate` B:15573-15641, metric + event, opens nothing |
| 8b | Persist FAILED | log "reconciliation needed", metric, `persist_buy_failed` B:15642-15660; NO confirm, RAM position inserted B:15673; floor adopted B:15688-15700. No retry, no durable row. |
| 9 | Swap Err | metric B:15784-15788; `record_trade_failure` spawned best-effort B:15802-15810 |
| 9a | Did-not-land -> release | B:15818-15824; classifier B:16607-16680 |
| 9b | Ambiguous -> commit(outflow), no confirm | B:15897-15930; RAM position at 0 tokens/0 cost B:15955; **persisted zero-basis row** B:15980-16050 (NEW) |

### Executor confirmation (CONFIRMED, E)
- `confirm_with_rebroadcast` E:6671: confirm timeout 30 s (E:4870); poll errors ignored (`if let Ok(resp)` E:6687-6692); only confirmed/finalized counts as landed (FIX A); rebroadcasts SAME bytes (E:6730-6741); `BlockhashExpired` when block height > lvbh (E:6743-6754); no shutdown check inside this first window.
- `confirm_and_settle` E:6929. Sell + `recover_bot_sells` (true in botd): same-signature recovery, NO resign (see Changes, E:6945-7019).
- Buy (and non-bot): TimedOut -> searched requery; NotFound -> "may still land" (E:7062-7090) => ambiguous arm. BlockhashExpired -> searched requery; NotFound -> **resign: new blockhash, same message, NEW signature** (E:7093-7232), max 3 (E:6906), backoff 200/400/800 ms (E:7153). Shutdown gate blocks new resign windows (E:7038-7048, E:7127-7138). Resigned sig reported via `notify_signature(..Signed)` E:7202.
- `signature_status_searched` C:2550-2610 maps HTTP error, non-2xx (429) and JSON parse error to `NotFound` (C:2580-2600). **=> buy resign can DUPLICATE a buy that landed while both the poll and the requery failed.** CONFIRMED path; frequency HYPOTHETICAL.
- Exhausted resigns / refresh failure -> `shared_blockhash_failure` "blockhash expired ... (verify on an explorer)" (E:4404-4408, E:7140-7150, E:7176-7180) — no "may still land" => `swap_error_did_not_land` TRUE (B:16643) => buy reservation REFUNDED. Same 429 caveat. (For sells this path is not reached in botd.)
- `swap_error_did_not_land` treats `SolanaRpc`, `ExternalApi`, `RateLimited`, `Jupiter` as pre-submit (B:16630-16635); new arms `TradingPaused`, Privy sign failures, `OrderNotFillable` (B:16651-16675). Whether any post-submit leg returns those variants: UNKNOWN.

## 2. Fill / fee / position persistence (CONFIRMED)
Impl `DbBotTradePersist` B:24498 (trait `BotTradePersist` B:23118, `record_buy` B:23176, `record_sell` B:23259).
- `record_buy` B:24668-24836 = separate auto-commit statements, NO transaction:
  1. `trades.try_insert(&row, None)` (B:24750) -> `INSERT INTO bot_trades ... ON CONFLICT (bot_id, mint, side, slot) WHERE slot IS NOT NULL DO NOTHING` (R:6691, conflict R:6791; index migrations/20260428000001_bot_trades_idempotency.sql:25), inside `with_pool_retry`.
  2. If not inserted: `positions.get` -> Duplicate or Err (B:24751-24758) — CHANGED, see top.
  3. `positions.upsert_open` (B:24770; R:3981).
  4. Live and fee>0: `insert_pending_with_evidence` (PG tx, F:105-189) when the fee is still mutable, else `insert_realised` (F:94-101 -> plain INSERT F:191-215 inside `with_pool_retry`, no ON CONFLICT). `fee_ledger` still has NO unique index on trade_id/signature (only non-unique, migrations/20260427000001_bots_and_admin.sql:242-244, migrations/20260727000002_fee_ledger_manual.sql:35).
  - Crash after step 1 and before step 3: replay sees row exists, no position -> Err -> RAM-only position (no repair). Fee row from a crash after step 3 is never written by a replay.
  - HYPOTHETICAL: `with_pool_retry` around a non-idempotent fee INSERT can double-insert if the first attempt committed but the reply was lost.
- `record_sell` B:24853-24988 same shape: `try_insert` (stamps round-trip PnL on full exit) -> early return on dup -> `positions.upsert` or `delete_instance` -> `fee_ledger.insert_realised`. No transaction.
- Idempotency key is `(bot_id, mint, side, slot)`, not signature; `slot IS NULL` rows not deduped. `bot_trades.id` = trade_id fresh per attempt (B:14858).
- Nothing durable BEFORE submission except the spawned sign-time `record_tx_attempt` (§3) and, for sells, the claim (§4).
- Persist failure after a landed buy: no retry; log + metric + UI event (B:15642-15703). After a restart the position is NOT rehydrated (rehydrate reads `positions.list_by_bot`, B:23297-23315, R:4039). The resolver will charge the SOL via `bot_tx_attempts` (if that row exists) but the tokens are untracked.

## 3. Pre-submit signature record (CONFIRMED)
- Live executor wrapper builds `on_signature` (B:23542-23613) passed to `execute_swap_with_fee_account` (B:23618-23624). `SubmitReady` sends `BotTradeSubmitted` on the in-process bus (B:23574-23590, not durable). `Signed` **`tokio::spawn`s** `record_tx_attempt` (B:23593-23612) -> `INSERT INTO bot_tx_attempts ... ON CONFLICT (signature) DO NOTHING` (R:6440-6450). Not awaited before submit (executor notifies Signed at E:9679 then submits via `submit_with_expiry_retry` E:9707-9708); failure only WARNs. Resigned sigs reported (E:7202).
- Consumer is cost attribution: crates/st-botd/src/tx_cost_resolver.rs:1-13 (settles cost; only a settled row moves `free_balance_lamports`). Now also the deliberate cost carrier for ambiguous buys (B:15990-16010 comment). **No code rehydrates in-flight trades or positions from `bot_tx_attempts`.** No buy intent table (grep of migrations for intent/pending tables empty).

## 4. Sell path (CONFIRMED)
- `try_sell` B:18279 -> `try_sell_with_click_timing` B:18367. No wallet reservation. `trade_id` B:18700, fee account B:18701.
- Durable pre-swap claim: `sell_epoch = derive_sell_epoch(position.opened_at, tier/ladder_sells)` B:18726-18729 (fn B:17121); `try_claim_sell` B:18730-18815 -> `INSERT INTO bot_sell_claims ... ON CONFLICT (bot_id, mint, sell_epoch) DO UPDATE ... WHERE $6 (full exit) AND claimed_at < now() - 600s RETURNING (xmax<>0)` (R:7748-7800, `CLAIM_STALE_AFTER` R:7694). TakenOver now logged loudly (B:18743-18758); lost -> skip (B:18759-18765); store error -> fail-safe skip (B:18800-18812). sell_epoch is also `bot_trades.slot`.
- Execute via `execute_sell_with_retries` (slippage-retry only on provable not-landed).
- With `recover_bot_sells` the sell call can now block up to 30 s confirm + 120 s recovery inline (E:4870-4872, E:6968-6970).
- Landed + `record_sell` OK (B:19279): ledger `credit` B:19315-19320, RAM remove B:19356.
- Landed + `record_sell` FAILED (B:19515-19556): log + metric + `persist_sell_failed`. CHANGED: a partial ladder sell now advances RAM amounts/ladder (B:19534-19542). Full exit: no credit, RAM position kept, DB row kept, claim kept -> HYPOTHETICAL loop until 600 s stale takeover, then a re-sell sized off chain balance (likely 0).
- Swap Err: did-not-land -> `release_sell_claim` (B:19918-19960 -> R:7842-7851 DELETE); ambiguous -> claim kept.
- `positions.write_off` is the only multi-table bot write in a PG transaction (R:4586-4680). Callers: botd B:24650 and st-api crates/st-api/src/routes/bot_wallet/writeoff.rs:930 — two processes write `bot_positions` for the same bot.

## 5. Fees
- Platform fee: per-trade fee account (B:9748, B:14859, B:18701), persisted inside record_buy/record_sell (§2): pending+evidence (tx) or realised (plain INSERT), non-atomic with bot_trades, no unique key. `mark_realised` UPDATE F:224-238. Fee-only recovery worker B:6122 / buy_fee_recovery.rs.
- Network fee/tip: columns on bot_trades (B:24693-24705); reverted/unrecorded tx costs via tx_cost_resolver (§3).
- fee_topup.rs / spend_limit.rs not on bot path: NOT re-verified at e761296ac (UNKNOWN; was CONFIRMED at fe287fe63).

## 6. Reservation release / stuck reservations
| Outcome | Ledger op | Line |
|---|---|---|
| Admission reject | release | B:14636 |
| Pre-swap refusals (rejection, data quality, hours, PnL hold) | release | B:14711, 14741, 14768, 14797 |
| Rejection-retry stop / data-quality or slippage wait after attempts | release | B:15721, B:15745 |
| Landed, persist OK | commit(actual) then confirm | B:15091, B:15442 |
| Landed, persist FAIL (incl. swallowed dup with no row) | commit, NO confirm | B:15091, B:15642-15703 |
| Did-not-land (incl. exhausted buy resign, 429 caveat) | release | B:15818-15824 |
| Ambiguous | commit(outflow), NO confirm | B:15916-15930 |
| Crash anywhere | InMemory: all lost; re-grounded from chain at spawn/resync | W:670-678 |
- Stuck within a process lifetime: YES. Only `confirm` clears committed-pending; resync does not (W:72-78, `resync_sync` W:670-678 subtracts `outstanding`). Reaper counts stale Open only, never refunds, never touches committed-pending (W:679-697). Every persist-failure or ambiguous buy lowers `free` by `outflow` until restart, double-counting the debit already in the on-chain balance. Conservative (under-buys). HYPOTHETICAL magnitude.

## 7. Stop / drain / SIGTERM (CONFIRMED)
- SIGTERM handler crates/st-botd/src/main.rs:524-536 -> `drain_bot_engine` (crates/st-botd/src/lib.rs:621-636): `shutdown_initiated()`, `trading_gate.pause`, funding watcher stop 5 s, `BotEngineHandle::shutdown(30 s)`.
- `shutdown` B:7856: sets `shutting_down`, stops dormancy loops, `mark_stopping()` then `Stop` per task (B:7869-7881, flag stops queued buys reaching the executor), drains with `tokio::time::timeout`; on timeout WARN "tasks aborted (signatures may still land)" and aborts (B:7918-7935).
- try_buy/try_sell awaited inline in the task loop (B:11666, 11827, 12687, 12968, 13245), so Stop is seen only after the swap + persist finish.
- Budget: 5 s + 30 s = 35 s inside 40 s grace (k8s/frankfurt/apps/st-botd.yaml:28). The FIRST confirm window (30 s, E:4870) has no shutdown check (E:6671-6770); after it, buy requery + fill read (`read_landed_buy`, retry backoff 350 ms E:21178) + record_buy run. A buy submitted just before SIGTERM can outlive the 30 s drain and be aborted after landing: **on-chain, no bot_trades/position/fee row, no rehydrate** (bot_tx_attempts row only if the spawned insert finished). Sells: the recovery wait aborts promptly on shutdown with "may still land", claim kept (E:6981-6993), but the same first-window tail applies. HYPOTHETICAL timing, CONFIRMED mechanism.

## 8. Rehydration after restart (CONFIRMED)
- Task start: `load_open_positions_for_rehydrate` B:10525-10540 (impl B:23306-23315 = `positions.list_by_bot` + ladder catch-up `rehydrate_ladder`); rebuy guard from `trades.distinct_bought_mints` (B:24625, R:6542; fail-open B:11485). Also re-read at B:13009.
- NEW: ambiguous buys now have a zero-basis row (§1 9b) so they ARE rehydrated; a never-landed one is written off at -0 by the phantom reconcile (B:16010-16030 comment).
- Still nothing reconstructs landed-but-unpersisted buys (persist failure, swallowed dup with no row, drain cut). No scan of `bot_tx_attempts` vs `bot_trades`; no adoption of on-chain token balances without a row (grep for adopt/orphan/untracked found only floor/PnL adopters B:9235-9384, B:9927, and `reconcile_once` B:3231 = desired-vs-live task set). st-api `bot_reconciliation` (crates/st-api/src/bot_reconciliation.rs:1-38, crates/st-db/src/bot_reconciliation.rs:207) is a read-only "where did my SOL go" report, not adoption.

## 9. Crash-at-every-stage table (LIVE buy; sell differences noted)
"2nd replica" = a second st-botd running the same bot (prod: replicas 1 + Recreate).

| Stage | Durable state BEFORE it | Process dies right AFTER it | Idempotent? | 2nd replica could duplicate? |
|---|---|---|---|---|
| Signal (B:10446) | none (mpsc) | signal gone | yes | YES — frames per process |
| Decision (gates, rebuy guard B:13879) | bot_trades history | nothing persisted | yes | YES — RAM rebuy guard/open_positions |
| Reservation (B:14266) | durable exit floor only (B:14229) | lost; re-grounded | n/a | YES with InMemory; per-bot ledger always InMemory (B:4873-4884) |
| Admission (B:14626) | Redis contention if CONTENTION_BACKEND=redis (prod likely) | admission ticket may linger in Redis (UNKNOWN TTL) | n/a | Likely blocked cross-process for the same mint IF prod is redis (HYPOTHETICAL) |
| Construction (trade_id B:14858) | none | nothing on chain | yes | see admission |
| Signing | bot_tx_attempts insert SPAWNED (B:23604) | signed tx maybe unsent; attempt row maybe | pure | yes, two txs |
| Submission | maybe bot_tx_attempts row | **tx may land; no trade/position/fee row; not adopted on restart** | rebroadcast same bytes is safe | YES unless admission blocks |
| Confirmation (E:6671/E:6929) | same | same | buy resign = new sig; duplicate if old landed but 429 hid it. Sell: same sig only (FIXED) | as above |
| Fill persist: bot_trades (B:24750) | trade landed | row exists, position/fee missing; replay -> Err -> RAM-only | yes via partial unique | Buy: different slot -> both rows; Sell: same epoch dedup + claim |
| Position upsert (B:24770) | bot_trades row | fee row missing forever | upsert by PK | last-writer-wins |
| Fee persist (B:24779-24833) | trades+position | complete | realised: NOT idempotent; pending: tx + lock | only if slots differ |
| Ledger commit/confirm (B:15091/B:15442) | DB rows | RAM only, harmless | n/a | n/a |

Sell: durable `bot_sell_claims` row before the swap; restart recomputes same epoch and loses the claim until 600 s stale takeover (full exits). Second replica blocked by PG claim. Buys still have NO durable intent.

### Resubmission of unknown-outcome txs (flagged)
1. **E:7093-7232 (BUYS only now)** — BlockhashExpired + requery NotFound (incl. HTTP error / 429 / parse error, C:2580-2600; poll errors ignored E:6687) => re-sign => NEW signature. CONFIRMED path to a duplicate buy.
2. Exhausted buy resign error lacks "may still land" => refund (B:16643). Same caveat. Sells: not reached (recovery path).
3. Rebroadcast identical bytes (E:6730-6741, E:6996-7007) — safe.
4. Send-side expiry retry (expiry_retry.rs:12-40) — only after all rails preflight-rejected; low risk.
5. Sell stale-claim takeover after 600 s (R:7694, R:7777-7783) re-attempts an exit whose earlier ambiguous tx may have landed; mitigated by on-chain balance sizing (not verified).

### Non-atomic DB writes (flagged)
- record_buy: bot_trades -> (get) -> bot_positions -> fee_ledger, separate auto-commits (B:24750-24833).
- record_sell: bot_trades -> bot_positions upsert/delete_instance -> fee_ledger (B:24898-24986).
- Ledger commit before persist, confirm after; independent of DB.
- Transactions exist only in `write_off` (R:4586-4680) and `insert_pending_with_evidence` (F:116-189).

## 10. Writers to financial tables (st-db, CONFIRMED unless marked)
| Table | Writer fn (path:line) | In botd process? |
|---|---|---|
| bot_trades INSERT | `try_insert` R:6691 (ON CONFLICT bot_id,mint,side,slot) | YES |
| bot_trades INSERT | `insert` R:6559 (no conflict clause) | UNKNOWN caller |
| bot_trades INSERT | `write_off` R:4668 (tx) | YES (B:24650) and st-api writeoff.rs:930 |
| bot_trades UPDATE | `finalize` R:7624 | UNKNOWN caller |
| bot_positions | `upsert` R:3914, `upsert_open` R:3981, `delete` R:4451, `delete_instance` R:4477, `write_off` R:4586 | YES; write_off also st-api |
| fee_ledger INSERT | `insert_realised` F:94 / `insert_with_evidence` F:191; `insert_pending_with_evidence` F:105 (tx); `insert_pending` F:61 | F:94/F:105 YES; F:61 UNKNOWN |
| fee_ledger UPDATE | `mark_realised` F:224 | UNKNOWN (fee recovery likely) |
| bot_sell_claims | `try_claim` R:7748, `release` R:7842 | YES |
| bot_tx_attempts | `record_tx_attempt` R:6440, `settle_tx_attempt` R:6492 | YES (hook + resolver) |
| bot_trade_failures | `record_trade_failure` R:6885 | YES (best-effort spawn) |
| bot_wallets, trades, orders, rakeback, referral, treasury, wallet_* | not re-verified at e761296ac | UNKNOWN |
- Redis financial state: wallet ledger keys only when WALLET_LEDGER_BACKEND=redis (not set in prod). Contention: `CONTENTION_BACKEND` set in prod SOPS, likely "redis" (see top).

## 11. Top findings (valid at e761296ac)
1. **Buy re-sign after blockhash expiry can duplicate a landed buy**: RPC/429 on the searched requery reads as NotFound, poll errors ignored, then a new signature is sent (E:7093-7232; C:2580-2600; E:6687). Sells fixed via same-signature recovery (crates/st-botd/src/lib.rs:211, E:6945-7019).
2. **Fill persistence is non-atomic** (bot_trades -> positions -> fee_ledger, no tx; B:24668-24836, B:24853-24988); a crash between writes is detected (B:24750-24758) but never repaired; realised fee INSERT has no unique key and runs under `with_pool_retry` (F:191-215).
3. **No durable buy intent**: trade_id RAM-only (B:14858), `bot_tx_attempts` insert spawned (B:23604-23612) and used only for cost; landed-but-unpersisted buys (persist failure B:15642-15703, drain cut) are not rehydrated (B:10525, B:23306) => untracked tokens. Ambiguous buys now ARE persisted (B:16045).
4. **SIGTERM drain**: 30 s drain (lib.rs:636) vs uninterruptible first 30 s confirm window (E:4870, E:6671) + fill read + record_buy, inline in the task loop; abort leaves a landed buy unrecorded (B:7918-7935).
5. **Cross-replica**: per-bot ledger always InMemory (B:4873-4884), prod wallet ledger InMemory (bootguard:67-71, no env), RAM rebuy guard; only sells are PG-guarded (R:7748). Contention may be Redis in prod (HYPOTHETICAL), which would block same-mint double buys across processes.

## 12. Not verified (UNKNOWN)
- Signing internals (st-signing, cosign.rs, client_signed.rs), rail/jito submission details.
- Whether any post-submit leg returns `SolanaRpc`/`ExternalApi`/`RateLimited` (would refund a buy / release a claim).
- Callers of `BotTradeRepo::insert`, `finalize`, `insert_pending` F:61, `mark_realised`; bot_wallets writers.
- Redis contention ticket TTL / crash behavior; actual decrypted `CONTENTION_BACKEND` value.
- fee_topup.rs / spend_limit.rs bot-path absence (not re-grepped).
- Prod frequency of persist failures, ambiguous timeouts, resigns (ops MCP not used; trenchers-ops-ro failed auth this session).
