# Review 2: Base indexer code (feat/base-v3)

| Field | Value |
|---|---|
| Purpose | Independent read of the Base (8453) indexer, read path and trading path added on top of feat/hood-v3, before anything reaches production |
| Summary | Verdict PASS WITH FIXES. 10 findings: 0 critical, 1 high, 3 medium, 6 low. The restart guard, the Transfer rule, the reorg undo and the dedup tokens hold up under adversarial reading, and the R02 fix has no sibling. The high finding is a read-path gap: the token page never reads the Base flags, so a partial ledger is served as complete supply, market cap and holders |
| Status | COMPLETE |
| Owner session | independent code reviewer (read only, nothing compiled or run) |
| Last updated | 2026-11-26 |
| Sources | `origin/feat/base-v3` (green on real ClickHouse 25.3 at f2f3734496), diffed against `origin/feat/hood-v3`; OPEN_ITEMS.md, DECISIONS.md, design/REQUIREMENTS.md, benchmarks/BASE_CHAIN_WORKLOAD.md, review/REVIEW-1-design.md; Robinhood review/REVIEW-3-final.md |
| Open questions | (1) How many tokenless pools does Base store a day (CR-06)? (2) Is `tokens_by_creator.ver` a function of the row on Robinhood (CR-07)? (3) Is `ST_EVM_FOLD_RAW_ALL_LOGS=1` meant to stay on past the test lane (CR-09)? |
| Next actions | Fix CR-01 before any Base read route is shown to users. Fix CR-02 before the lane runs on a rate-limited RPC with real traffic. The rest can ride with the next Base PR. Re-run the ClickHouse gate after CR-01 and CR-02 |

Line numbers are on `origin/feat/base-v3`. Findings already in OPEN_ITEMS are not repeated unless shown to be worse than recorded.

## Verdict: PASS WITH FIXES

| Area | Result |
|---|---|
| Dedup token identity, restart, window-size change | No new collision. Every new token carries start, end and epoch |
| R02 siblings (double write after restart) | None found. Six crash orders walked, see the verified list |
| Reorg repair of Base-only tables and columns | Correct, one narrow orphan case (CR-05) |
| Unknown stored as zero | One new read-path gap (CR-01), one write-path gap (CR-04) |
| Robinhood changed by accident | Two shared statements (CR-07, and the accepted B-P20-03 set) |
| Trader rule | Sound by design, fragile on RPC failure (CR-02) |
| Era rules at block 53,556,127 | Sniper rule correct. Window and commit depth are not era aware in code (CR-08) |
| Money path | No defect. Flap refused on Base, L1 fee fails closed |
| SQL at Base volume | Per-window registry reads are heavy (CR-03). Search is unbounded at two letters (CR-10) |
| Integer wrap | The 0011 wrap is fixed. No new wrap found |

## Findings

### CR-01 (high): the token page never reads the Base state columns, so a partial ledger is served as supply, market cap and holders

Where: `crates/st-indexerd-evm/src/read_v3.rs:757-766` (`state_sql` reads `STATE_SELECT` only), `:3739` (the one caller on the token path), `:1224-1229` (`supply_of`), `:1404` (`volume_usd`). Contrast `:700` (the Base board reads `STATE_SELECT_BASE`) and `foldv3/fold.rs:1416-1440` (the fold reads `state_select(base)`).

What is wrong:

1. `state_sql` is T2, the per-token state read behind `/tokens/{t}`, `/overview`, `/holders`. It never adds `launch_known, trades_history_known, balances_known, unpriced_trades, trades_hourly, creator_known`. `TokenState::from_json` defaults them all to 0.
2. Nothing in the reader reads `balances_known` or `trades_history_known` at all (grep over `st-indexerd-evm/src` and `st-api/src`: only the board SQL reads `launch_known`). R-08 says balances, holders, early buyers and cohorts are "not tracked", never empty or short.
3. `supply_of` prefers the ledger supply `state.supply_raw` when it is non-zero, and only then falls back to `token_meta.total_supply_raw`. The ledger of a token registered at its first trade (R-01, `launch_known = 0`) holds only the net since that block. It is not its supply.

Failure scenario: a WETH/ZORA-style pool token that traded for a year before the fold saw it (cold start, B-DEP-02, or any token older than the fold) registers at its first seen trade. Its Transfer deltas start there. Holders who bought before and sell after go negative (the ledger sets `ledger_ok = 0`, which hides only some of it). Holders who only receive are counted. `supply_raw` is the sum of non-negative balances since registration, a small fraction of the real supply. `market_cap_usd = price x supply` is then wrong by orders of magnitude on every card of the board and overview. Early-buyer and top-holder shares divide by the same wrong supply. A token with 40 percent unpriced trades shows `volume_usd` with no lower-bound marker because `unpriced_trades` reads 0 (`:1404` only guards the all-unpriced case).

Fix:

1. `state_sql(token, base)`: `format!("SELECT {}", state_select(base))`, and call it with `self.base().await?` at `:3739`. Same for any other T2-style read of `token_state`.
2. `supply_of`: when `balances_known = 0` use `token_meta.total_supply_raw` if `supply_known = 1`, else `None` with `supply` in `unknown`.
3. Add `balances_known = 0` to the `unknown` list of holders, top holders, early buyers and cohort figures, and `trades_history_known = 0` to volume and trade counts.
4. Add a test that reads a first-trade token through `V3Reader::token` and asserts supply is the meta supply and `unknown` names holders.

### CR-02 (medium): the Base trader rule depends on `eth_getCode` answers and a cold cache, and a failed batch leaves no mark on the stored trade

Where: `foldv3/fold.rs:1876-1925` (`learn_base_code`), `foldv3/base_trader.rs:105-122` (`not_trader`), `:162-176` (`base_trader_step`), `:60-100` (`Knowledge`), `foldv3/rows.rs` `TRADER_STEP_*` (no value for "judged without code knowledge").

What is wrong:

1. On a failed `eth_getCode` batch the fold only bumps `base_code_failures` and logs a warning. The window continues and writes trades.
2. The unlisted aggregators carry most of Base swap volume (76 percent, B-W-02). They emit no log of their own and send no transaction, so only `eth_getCode` can tell they are contracts. With no answer, `not_trader` falls to "receives and sends the traded token in this tx". A single-hop router that only receives the swap output passes as a trader at step 1.
3. The same swap folded again can get another trader: retry after a failure, a replay, or a fold that rebooted with an empty `Knowledge`. The trades insert keeps the first attempt's rows (token dedup), but `cohort_members` and `token_state` of the second attempt are built from the second attempt's traders. The two tables then disagree.
4. `learn_contract` is `or_insert`: an address first learned as an EOA (empty code, a CREATE2 wallet before its deploy) stays an EOA until the cache is cleared at 1,000,000 entries.

Failure scenario: the test lane runs on a public RPC at 5 requests a second with throttling (B-W-04). One window's `eth_getCode` batch returns 429. A router `R` (unlisted, no logs) is the recipient of a v3 swap. `R` becomes the trader of that trade, `trader_step = 1`. `token_trader_stats` gets a row for `R`, the top-traders panel ranks a contract, and the sniper cohort can name `R`. Nothing marks the row, and a later correct run cannot tell it from a good one.

Fix: treat a failed code batch like any other RPC failure of the window (return an error so the fold reboots and retries, the existing path at `run.rs:2214`), or add `TRADER_STEP_UNVERIFIED = 5` and keep unverified traders out of cohorts and top traders. Make `learn_code` overwrite an EOA entry when the code answer is a contract. Count `base_code_failures` in an alert.

### CR-03 (medium): `ensure_registry` sends several ClickHouse reads per window for keys that are almost all wallets, and the Flap Portal is read by a full scan every time

Where: `foldv3/fold.rs:815-850` (`registry_candidates`), `:1209-1285` (`ensure_registry`), `:710-726` (`tokens_by_key_sql`), migration `0001_init.sql` `base.tokens` (`PRIMARY KEY token`, no index on `curve`).

What is wrong:

1. `registry_candidates` adds the emitter and every indexed topic word of EVERY log in the window as a token and a pool candidate. On Base that is about 87 logs per block (`BASE_CHAIN_WORKLOAD` 3.1), so 870 logs and 1,000 to 2,500 distinct keys per 10-block window, mostly Transfer sender and recipient wallets.
2. Each unseen key is read by `tokens FINAL WHERE token IN (...)` and `pools FINAL WHERE pool_id IN (...)` in chunks of 1,000, then cached as a miss. The miss caches (1,000,000 each) turn over in about 1,000 windows, so the same wallets are asked again within minutes.
3. The curve path reads `tokens FINAL WHERE curve IN (...)`. `curve` is not in the key, so this is a full scan of `tokens` with FINAL. The Flap Portal is the emitter of every Flap curve log, is never a token or a curve in the registry, and is never put in `registry_misses` (that set is filled for `tokens` only). Every window with a Flap log (6,100 logs a day, D4-6) scans the whole table.

Failure scenario: at 5 windows a 10-second period the fold spends several round trips per window on point reads that find nothing, and a full `tokens FINAL` scan on each Flap window. On the 8Gi ft-1 ClickHouse shared with two other lanes this competes with the writers and with base-api. Fold lag grows when the lane is already behind head (B-DEP-03).

Fix: take token candidates only from emitters, and from topic words of topics a decoder reads (v4 `Initialize` and `Swap` pool ids, Flap data words, launchpad events), never from Transfer topics 1 and 2. Add the Portal and every other emitter that returned no row to a curve miss cache. Or add `INDEX bf_curve curve TYPE bloom_filter` to `tokens`. Measure with the counters `state_loads` and `load_queries` on a 10-block window.

### CR-04 (medium): the zero address can be stored as a Base trader when the transaction sender is unknown

Where: `foldv3/fold.rs:1994` (`tx_from.get(..).unwrap_or(ZERO20)`), `:3706-3745` (`emit_trade`), `foldv3/base_trader.rs:176` (last fallback is `t.tx_from`).

What is wrong: when a window has no sender for a log (a replay or backfill window without `raw_transactions`, B-P18-01), `Ctx.tx_from` is the zero address. The Base rule ends at `(t.tx_from, TRADER_STEP_TX_FROM)`, so a swap with no usable beneficiary and no single Transfer party is stored with `trader = 0x000...0`, `tx_from = 0x000...0` and `trader_step = 4`. OPEN_ITEMS B-P18-01 records the missing `tx.to` and deposit flag, not this.

Failure scenario: a history load of the other engineer's archive. Every v4 swap through an unlisted router becomes one trader, the zero address. `token_trader_stats` holds a giant row for it, it tops every top-traders panel, and `traders` (`uniqState`) in the candles undercounts.

Fix: when `tx_from` is zero and the earlier steps found nobody, skip the trader write as unknown: store `trader_step = 0` (unset) and have the trade count in `trades` but not in `token_trader_stats` and `uniq(trader)` (a `trader_known` column or a view filter `trader != zero`). At minimum refuse to fold Base history windows that carry no sender.

### CR-05 (low): the restart guard's early insert can leave balance rows that a reorg undo cannot take back

Where: `foldv3/fold.rs:3863-3885` (`store_new_token_rows_in_doubt`), `foldv3/correct.rs:669-690` (undo reads `launch_blocks` from `tokens`), `foldv3/run.rs:647-666`.

What is wrong: the first-registered rows of the window in doubt are stored during `process_window`, BEFORE `commit_window` writes `blocks`, `raw_logs` and `tokens`. `remove_from` derives the rows to undo from `raw_logs` and the stored `tokens`. If the process stops after the early insert and before `tokens` (or before `raw_logs`), the later undo of that window computes rows without the new tokens, or finds no raw blocks and does nothing. The doc comment of `remove_from` says "stored once, taken back once". That fails for these rows.

Failure scenario: restart in doubt, a token `X` launches in the window, the fold stops between the early insert and the `tokens` insert, a reorg then removes the window and `X` launches again in another block. `balances` holds `X` deltas from the first fold, never undone, plus the new ones. `X` holders and supply double. Needs two stops and a reorg of the first window after a boot, so the odds are small, but AggregatingMergeTree never collapses it.

Fix: move `store_new_token_rows_in_doubt` after the `tokens` insert (in `commit_window`, between `tokens` and `balances`), or have `remove_from` read `balances:first_registered` rows of the window by token name and undo them too.

### CR-06 (low): every pool with no traded-token side is loaded into memory at every boot

Where: `foldv3/fold.rs:696-707` (`boot_pools_sql`: `... OR token = toFixedString('', 20)`).

What is wrong: R-23 says memory must not grow with chain age. The boot read still loads all pools whose `token` is empty (neither side is a verified quote). Base stores every v4 `Initialize` (3,890 a day, B-INH-03) and every v3 and v2 pool the listed factories create, so this set grows for ever. No decoder needs them in memory: a swap of such a pool makes no trade.

Failure scenario: after a year the boot reads and holds hundreds of thousands to over a million pool rows (about 200 bytes each in the registry map) that never produce a trade, and the boot read time grows with them. The 1.5G fold limit in D6-1 shrinks with age.

Fix: load only pools of the active tokens at boot; a swap of a pool not in memory reads it by key through the existing `ensure_registry` path (which already handles a pool miss). Drop the `OR token = ''` branch.

### CR-07 (low): the shared dev-tokens statement lost its `ver DESC` tie-break, which changes Robinhood

Where: `read_v3.rs:1039` (`creator_tokens_sql`: `ORDER BY launch_block DESC, token DESC LIMIT 1 BY token`, was `launch_block DESC, token, ver DESC`).

What is wrong: B-P20-03 accepts the shared-statement changes as "strictly better" and says feat/hood-v3 is untouched. This one is not strictly better. `tokens_by_creator` is `ReplacingMergeTree(ver)` with key `(creator, launch_block, token)`. Two unmerged rows with the same key (a token written again by `register_token_again`, or a row from before `launch_time` existed, default 0) now come back in an undefined order. `LIMIT 1 BY token` can keep the older row, so `launch_time` can read 0 on a developer's token list.

Fix: keep `ver DESC` as the third sort column (`ORDER BY launch_block DESC, token DESC, ver DESC`). It still follows the key in reverse for the part of the order that matters. Or confirm `ver` is a pure function of the row and add a test.

### CR-08 (low): window and commit depth are not era aware in code, and three Robinhood block-count constants sit on the Base path

Where: `foldv3/chain.rs:238-245` (`window_at`, `commit_depth_at` have no caller outside tests), `foldv3/config.rs:8-14` (`DEFAULT_WINDOW`, `COLD_LOOKBACK = 2,000` blocks, `HEALTH_MAX_LAG = 600` blocks).

What is wrong:

1. D3-7 says time rules are in seconds. Only the sniper rule uses the era table (`cohorts.rs:144`). The window is the fixed `cfg.window = 10` blocks and the commit depth is the fixed 8 blocks in every era. Before block 53,556,127 a 10-block window is 20 seconds and a depth of 8 is 16 seconds: safe, but not what the profile's `window_ms` and `commit_depth_ms` fields state. The fields and functions give a false sense that the rule is enforced.
2. `COLD_LOOKBACK` (2,000 blocks) is 200 s on Robinhood and 400 s on Base. `HEALTH_MAX_LAG` (600 blocks) is 60 s on Robinhood and 120 s on Base. On the test lane (3 blocks a second against 5, B-DEP-03) the lag exceeds 600 blocks within 5 minutes, so `/healthz` and `/readyz` flip while the fold is healthy.

Fix: delete the unused era functions or call them; or document that only the sniper rule is era aware. Put `cold_lookback` and `health_max_lag` in the chain profile in seconds. Sniper arithmetic at the switch was checked and is right (`chain.rs:341-359`).

### CR-09 (low): `ST_EVM_FOLD_RAW_ALL_LOGS=1` in the Base lane writes every log of the chain

Where: `k8s/testing/evm/base-lane.yaml:106`.

What is wrong: R-22 and the Transfer rule exist so Base does not fold the whole chain's logs. With the switch on, `raw_logs` gets every log: about 37 million rows a day at 5 blocks a second (86.5 logs a block, ESTIMATE from `BASE_CHAIN_WORKLOAD`), 22 million a day at the lane's 3 blocks a second. ft-1 has 149 GB free and shares the node (D6-1). B-INH-08 says the setting is default off for this reason.

Fix: decide whether the all-log raw table is needed for R-11 and R-08. If not, turn it off in the lane. If yes, add a retention TTL on `base.raw_logs` and a disk alert before the lane runs unattended.

### CR-10 (low): the new search statement has no bound on its candidate set

Where: `read_v3.rs` `search_sql` (the `candidates` subquery appears three times, plus the outer match).

What is wrong: BR-02 removed the truncation to 200 arbitrary tokens, and the fix reads every `token_meta` row whose symbol or name starts with the prefix, three times (`token_meta`, `tokens`, `token_state`), then sorts and cuts. The minimum prefix is 2 letters (`SEARCH_MIN_PREFIX`). A two-letter prefix such as `pe` or `ba` matches tens of thousands of tokens at Base size (R-24 expects millions). The cut to 50 happens after the join and the sort of all of them.

Fix: measure on ft-1 at the real row count before the route is public (B-P20-04 already lists it). If it passes 1 second, raise the minimum to 3 letters or take the top 500 candidates by `token_state.volume_usd` inside the subquery.

## Verified correct (read adversarially, no defect)

| Claim | Evidence |
|---|---|
| R02 has no sibling. Six crash orders walked: guard rows K empty or not, new-token rows N empty or not, stop before or after the `tokens` insert, stop after the early insert | `run.rs:647-666` and `fold.rs:3863-3885`. In every order each of K and N is stored under exactly one token that is reused on retry: K under `balances`, N under `balances_first_registered` (or under `balances` when K is empty, which drops the commit's identical insert). After `tokens` lands, the guard rows become K plus N under `balances`, which the server drops because that token was used |
| Window-size change cannot double-write the new Base inserts | Both new tokens carry start and end (`insert_token`). `half_written_window` and `balances_in_doubt` run before the guard insert (`run.rs:610-631`) |
| `set_active` runs before any chain-specific read in every mode | `run.rs:1689` precedes the replay, backfill, enrich, correct and dry-run branches. `evm_api.rs:35` sets it for the reader. Statics that cache the profile (`anchors`, `known_routers`, `is_usd_source`) are first read after it |
| The Transfer rule is one rule in four places | `registered_transfer_selected` is used by the fold (`fold.rs:3907`), the guard (`window_balance_rows`), the creator transfers (`:3799`) and the undo (`correct.rs:674`). `launch_block <= log.block_number` makes the answer independent of when it is asked. The fold keeps the selected Transfers in `raw_logs` (`fold.rs:3913-3917`) so replay and undo can read them |
| Reorg undo of Base tables and columns | `remove_from` deletes `pools_by_token` by `init_block`, `tokens` and `tokens_by_creator` by `launch_block`, bars from the UTC bucket, trader pairs by `(token, trader)`. Refill text is pinned to migrations 0004, 0008 and 0011 by tests. Rebuilt states go through `apply_info` and `apply_trade`, so Base flags survive (`buildstate.rs:156`) |
| 0011 wrap fix | The net is taken only when `quote >= fee` and `quote - fee >= tax`, and the refill uses the same text. `B-P20-01` stays open for Robinhood only |
| Era arithmetic | `blocks_at` rounds up, minimum 1. Launch at block 53,556,126 gets 1 block, at 53,556,127 gets 10 (`chain.rs` tests). A launch in the last 2 s block is not cut short |
| Flap on Base | `resolve_base` refuses with `UntestedOnChain` while `BASE_FLAP_FORK_PROVEN` is false (`route.rs:135,207`). `flap_listed_on` is false for Base, so the engine refuses a Flap route a second time. Flipping the constant alone does not enable it (B-P28-01) |
| L1 fee | `l1_fee_bound` refuses on an unreadable oracle answer, never zero (`engine.rs:1027-1037`). `parse_l1_fee` refuses an absent `l1Fee` and a receipt from another block (`rpc.rs`). Migration 3 makes unlanded orders NULL, and `store.rs:241` refuses a landed order with no fee |
| Money-path chain scoping | Orders, client ids, kill switches and flags are keyed by chain (`adapters.rs`); a retry on one chain never returns another chain's order |
| Quote and decoder constants | No Robinhood quote, WETH or PoolManager constant is read on a Base path. `venues::flap::PORTAL`, `POOL_MANAGER`, `V3_FACTORY` are replaced by profile reads in `fold.rs`, `buildstate.rs`, `read_v3.rs` |
| Live frames | The live task shows `tx.from` or a lookup for Base pool swaps, and the committed row corrects it with a `trader_update` (`live.rs:1905-1935`) |

## Not reviewed

`aerodrome.rs` and `base_launch.rs` event layouts line by line (fixtures and the ClickHouse gate cover them), `st-evm-exec` v4 calldata and hook accounting (covered by `tests_fork_base.rs`, which does not run in CI without `BASE_FORK_RPC_URL`), `live.rs` beyond the trader and Base v4 paths, `base-lane.yaml` beyond the env block, ClickHouse 24.8 behaviour of the new materialized-view subqueries (B-INH-09), query timings (no statement was run). Findings CR-01 to CR-10 come from reading, none was reproduced.

Fixes tracker: this review changed no code, so nothing was logged.
