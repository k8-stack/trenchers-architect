# evm-fold code audit (read only)

Scope: worktree `/home/anand/TrenchersAI/st-wt-hood-fold`, branch `feat/hood-fold` (HEAD `86252d654c`, PR #4895 into `robinhood`). Date of audit 2026-11-24. Nothing was built, run, changed or committed. No cluster was touched.

Labels: **CODE** = I read it at the cited line. **INFERRED** = follows from the code plus how ClickHouse or Kubernetes behave; not run.

Path shorthand (all under `/home/anand/TrenchersAI/st-wt-hood-fold`):
`F/` = `crates/st-indexerd-evm/src/foldv3/`, `OLD/` = `crates/st-indexerd-evm/src/` (outside `foldv3/`), `S/` = `scripts/hood/`, `K/` = `k8s/testing/evm/`, `D/` = `docs/architecture/robinhood-v3/`, `M/` = `migrations/clickhouse-robinhood/0001_init.sql`.
Design files are under `/home/anand/TrenchersAI/architect/robinhood-schema-design/`.

---

## 0. Findings that matter most (read these first)

| # | Finding | Evidence | Label |
|---|---|---|---|
| 1 | **Reorg repair does not exist.** Only detection of a parent-hash mismatch at the window boundary / inside a window, then `reorg_log` row + stop. No fork_epoch bump, no deletes, no opposite balance deltas, no re-fold, no `safe`/`finalized` comparison. `fork_epoch` is read from the checkpoint and never changed. | `F/run.rs:65-80`, `F/run.rs:195-233`, `F/run.rs:413-435`; no match for `finalized`/`safe` in `F/*.rs` | CODE |
| 2 | **The halt does not stay halted on Kubernetes.** `halt()` sets `/healthz` to 503 and loops; the Deployment has a liveness probe on `/healthz` (20 s period, 15 failures), so the pod is killed about 5 min after a halt, restarts, reads the same checkpoint, hits the same mismatch and writes another `reorg_log` row (table has no dedup window). Doc 06 says "stays alive and silent". | `F/run.rs:195-233`, `F/health.rs:28-36`, `K/evm-lane.yaml:423-428`, `M/` reorg_log DDL lines 515-529 | CODE + INFERRED |
| 3 | **Sequential-replay hand-over to live halts the live fold.** Replay writes every `ingest` checkpoint with an all-zero `block_hash`. Live then sets `prev = (checkpoint.block, zero hash)` and `check_chain` flags a mismatch on the first block's real `parentHash`. Doc 07 line 39 says "Nothing else is needed". Only the parallel-backfill path (`S/backfill_finish.sh`) writes a real hash. | `F/replay.rs:436`, `F/run.rs:65-80`, `F/run.rs:262-263` (prev from checkpoint), `D/07-archive-replay.md:39` | CODE + INFERRED |
| 4 | **Raw data is written by live for every selected log and every transaction, but receipt fields are fabricated by default**: `gas_used` 0, `status` 1, `contract_address` zero, `effective_gas_price` = the tx `gasPrice`. There is no flag to turn the raw tables off. Nothing is exported to Parquet and there is no `archive_exports` writer; the hot tail grows without bound in live. | `F/fetch.rs:104-116`, `F/commit.rs:92-96`, `F/config.rs:93-98` | CODE |
| 5 | **Insert-token dedup is not effective on 5 tables**, because their DDL has no `non_replicated_deduplication_window` (default 0 disables it on a non-replicated MergeTree): `tokens`, `pools`, `quote_prices_1m`, `token_state`, `ingest_log`. The first four are `ReplacingMergeTree` so a duplicate is harmless; `ingest_log` is plain `MergeTree` so a retry doubles its rows, which breaks the `ingest_log`-vs-`trades` verify in `S/replay_archive.sh` and `S/backfill_parallel.sh`. 04c 5.2 says every table keeps 10,000 tokens. | `M/` lines 87-91, 153-157, 303-307, 476-481, 508-513 (no setting) vs 22, 46, 67, 227, 247, 381, 496 (set) | CODE + INFERRED |
| 6 | **A crash between two inserts of one window can lose the launch / pool_created event rows.** Registry rows (`tokens`, `pools`) are written before `token_events`. On retry the boot reads them back into the registry, and the decoder then skips the launch (`registry.tokens.contains_key` → return) and the pool (`add_pool` returns false), so no `token_events` row is produced for them. The restart test does not assert events. | `F/commit.rs:97-101`, `F/fold.rs:1265-1267`, `F/fold.rs:1664-1666`, test `F/fold.rs:2689-2722` | CODE (trace) + INFERRED |
| 7 | **Guard 2 of 04c 5.2 (`ingest_log` read after restart) is not implemented.** It is replaced by a narrower check: `count() FROM balances WHERE last_block >= next_start` to decide whether to skip applying the window's transfers to loaded ledgers. | `F/run.rs:140-175`; no `SELECT ... ingest_log` anywhere in `F/` | CODE |
| 8 | **Only two launchpads have launch decoders (Pons V2, Flap).** Every other launchpad appears only as a v4/v3/v2 pool (`launch_kind = first_pool`, creator zero). No Doppler, long.xyz, stonkbrokers launch decoders although `st-evm-core` has ABI modules for them. No `ModifyLiquidity`, v2/v3 `Mint`/`Burn` decoding (they are selected into `raw_logs` but not decoded). No hook-fee decoding. | `F/fold.rs:1074-1117`, `F/select.rs:79-110` | CODE |
| 9 | **Cohorts, `token_meta`, `quote_assets`, `cohort_members`, `archive_exports` have no writer.** Cohort columns in `token_state` are always 0. `graduation_market` is never set. | `F/state.rs:499-504`, `F/state.rs:117`, grep (section 7) | CODE |
| 10 | **No Prometheus metrics.** Only `/healthz` JSON and tracing log lines. | `F/health.rs`, grep `prometheus`/`metrics` empty | CODE |
| 11 | **Reuse of the old crate is deliberate and large for decoding, small for everything else** (section 3.9): all venue decoders, ABI helpers, HTTP RPC with retry and the quote helpers are old code; the fold loop, windows, state, commit, rows, quotes book, replay and backfill are new. | imports listed in 3.9 | CODE |
| 12 | `0001_init.sql` equals `evidence/phase4/ddl/robinhood_v1.sql` except line 1 (comment). Every column list in `rows.rs`/`state.rs` equals the DDL column list (checked by script, all 13 written tables EQUAL). | `diff` result, section 13 | CODE |

---

## 1. Data flow, end to end (live path)

### 1.1 RPC calls per window

Live mode entry: `F/run.rs:236` (`run`). Mode dispatch: `F/run.rs:237-242` sends replay/backfill modes elsewhere.

RPC client: `HttpRpc::with_user_agent` (OLD `http_rpc.rs:140-151`), 45 s timeout, sends `Mozilla/5.0 (compatible; trenchers-evm-fold/1.0)` (`F/run.rs:38`) because the public node 403s without a UA. Shared throttle gate across clones (`OLD/http_rpc.rs:125-185`).

Per window of 20 blocks (`F/fetch.rs:264-340`), receipts off (default):

| Call | Where | Detail |
|---|---|---|
| `eth_getBlockByNumber(0x.., true)` x20 | `F/fetch.rs:204-215` | **full transactions**, sent as JSON-RPC batches of 25 (`BATCH`, line 20), so one HTTP request for a 20-block window |
| `eth_getLogs` x1 | `F/fetch.rs:233-261` | `rpc.get_logs_for(range, &[], &[])` = **no address filter, no topic filter**: every log of the 20 blocks. On `RangeTooLarge`, or `>= 10_000` logs on a multi-block range (`LOG_CAP`, line 23), the range is bisected down to one block; a single block still refused is an error, never a skip (lines 244-256) |
| `eth_getBlockReceipts` x20 | `F/fetch.rs:217-231` | **only if `ST_EVM_FOLD_RECEIPTS` is on** (default off, `F/config.rs:160-166`); batch of 25 |
| `eth_blockNumber` | `F/run.rs:~335` (Poll action), `F/headsig.rs` decides cadence | every 250 ms when no healthy socket, every 10 s as safety poll (`headsig.rs:22-23`) |
| `eth_call` (WETH/USDG pool check) | `F/fold.rs:2307-2366` (`resolve_v3`) | once per unknown v3 emitter (cached incl. negative), only in live (rpc present) |
| `newHeads` WebSocket (optional) | `F/ws.rs` | head signal only, never a source of rows (`F/headsig.rs:1-6`) |

`blocks` and `logs` are fetched concurrently with `tokio::try_join!` (`F/fetch.rs:273-279`). No call is by `blockHash`; logs carry `block_hash: None` and it is ignored (`F/fetch.rs` flog_of; `JsonLog.block_hash` unused), so logs and block headers are not cross-checked for being from the same fork (INFERRED risk; the depth-8 buffer mitigates).

While behind by more than 3 windows, up to `fetch_ahead` (default 4, clamp 1..16) windows are fetched concurrently (`F/run.rs:363-382`); commit stays strictly in order.

### 1.2 How the log selection is defined (`F/select.rs`)

The node is asked for ALL logs (above). Selection is applied locally by `is_selected` (`F/select.rs:138-146`) and decides only what goes to `raw_logs` and into the decoders. Anything else is counted in `blocks.log_count` and dropped (doc comment `select.rs:~125-137`).

A log is selected if:

1. **its emitter is one of three contracts, any topic** (`selected_emitters`, `select.rs:113-125`): Pons V2 launch factory `0x7ed598bc…01ec7e` (`pons::PONS_LAUNCH_FACTORY`), Flap Portal `0x26605f32…eaeb09` (`flap::PORTAL`), Uniswap v4 PoolManager `0x8366a39c…e40951` (`st_evm_core::registry::POOL_MANAGER`); or
2. **its topic0 is in `selected_topics`** (`select.rs:79-110`), from any emitter:
   * ERC-20/721 `Transfer(address,address,uint256)`
   * every topic in `venues::curve_topics()` = Pons: `CurveBuy`, `CurveSell`, `TokenLaunched`, `PoolGraduated` (`pons::TOPICS`); Flap: `TokenCreated`, `TokenQuoteSet`, `TokenBought`, `TokenSold`, `LaunchedToDEX`, `TaxCharged`, `ProgressChanged` (`flap::TOPICS`, `flap.rs:60-68`)
   * Pons `LaunchSwept` (`pons::TOPIC_LAUNCH_SWEPT`)
   * Uniswap v2: `Swap(address,uint256,uint256,uint256,uint256,address)`, `Sync(uint112,uint112)`, `Mint(address,uint256,uint256)`, `Burn(address,uint256,uint256,address)`, `PairCreated(address,address,address,uint256)`
   * Uniswap v3: `Swap(address,address,int256,int256,uint160,uint128,int24)`, `Mint(address,address,int24,int24,uint128,uint256,uint256)`, `Burn(address,int24,int24,uint128,uint256,uint256)`, `PoolCreated(address,address,uint24,int24,address)`

There is no version constant on this list. 04c section 9 says "a versioned list", and 04j O5/O6 say reconcile with the archive's 49 contracts / 29 topics; **the code's selection is a different, topic-driven rule and was not reconciled with the archive's list** (INFERRED: the archive may hold events from contracts/topics this rule drops, e.g. other launchpads' contract events; and the load script comment says archive `log_count` counts only archived logs, `S/load_archive_folder.sh:24-25`).

In replay and backfill the selection is bypassed: `if w.replay || is_selected(log)` (`F/fold.rs:964`), every log in the raw table is decoded.

### 1.3 How `tx_from` is obtained

From the block's transactions: `parse_block` keeps `from` per tx (`F/fetch.rs:76-89` region, `from_addr`), and `tx_from_map` builds `(block, tx_index) -> from` (`F/fetch.rs:343-353`). A log's `tx_index` comes from mapping its `transactionHash` to the index in the fetched block (`flog_of`, `F/fetch.rs:182-202`; an unknown tx hash is an error and the window is retried forever). No `eth_getTransactionByHash`, no receipts needed. Missing key falls back to zero address (`F/fold.rs:955-958`).

### 1.4 What is kept in memory

Per `Fold` (`F/fold.rs:268-300`): `Registry` (`tokens`, `by_curve`, `pools`, `hooks_of`, `main_pool` — never evicted), `states: HashMap<token, TokenState>` (bounded `max_states` 200,000, evicted by last touch, `fold.rs:1034-1052`), `ledgers` (bounded `max_ledger_entries` 5,000,000, `fold.rs:1053-1071`), `RateBook` (open minute per quote + closed rates, `quotes.rs:150-158`), `v3` pool-emitter cache, `CompanionJoin` (Flap launch/tax join, cap 4,096 keys, `venues/curve.rs:222-230`), counters. In `run.rs`: a ring of 1,024 `(block, hash)` pairs (`F/run.rs:~41`, `RING`, pushed at 288 and 468) — **the ring is never read** (CODE: only `push_back`/`pop_front`/`read_ring`; no comparison uses it). The design's "all hashes above finalized (~16,000)" is not implemented; only the previous window's last hash (`prev`) is compared.

### 1.5 Numbered step list (live loop `F/run.rs:236-496`)

1. Boot: `check_schema` requires ≥14 named tables (`run.rs:112-136`); `read_checkpoint` (`SELECT ... FROM checkpoints WHERE lane='ingest' ORDER BY seq DESC LIMIT 1`, `run.rs:82-96`); `eth_blockNumber`; next window start = checkpoint+1, or `cold_start` = `ST_EVM_FOLD_START_BLOCK` else `head - 2000` aligned down (`window.rs:33-36`); `read_ring` (last 64 `blocks` rows with non-zero hash, `run.rs:98-109`); `boot_fold` → `Fold::load_boot` (section 6).
2. Loop: `headsig::decide(view, next_start, 20, commit_depth 8)` → Poll / Wait / Fetch (`run.rs:318-356`, `headsig.rs:503-531`). A window is fetched only when `window_end + 8 <= head` (`window.rs:40-42`).
3. Spawn `fetch_window` (blocks+logs[+receipts]); pop the oldest handle; if it is not the window we need, or errored: log, sleep 1 s (300 ms for "not available yet", plus ignore the WebSocket for 5 s), drop all in-flight fetches, retry (`run.rs:384-412`).
4. `check_chain(blocks, prev)` (`run.rs:65-80`, call `415`): each block's `parentHash` must equal the previous block's `hash`; the first block is compared with the held `prev` hash if `prev.0 + 1 == first block`. On mismatch: sleep 500 ms, refetch once, re-check; still mismatching → `halt` (`run.rs:413-435`). No fetch-time check of tx/log consistency beyond tx-index lookup.
5. `fold.process_window(&data)` (`fold.rs:921-1027`): preload states and ledgers for likely-touched tokens (`prescan`/`preload`, `fold.rs:776-888`), push `BlockRow` and `TxRow` for every block/tx (`fold.rs:945-950`), then per log in `(block, log_index)` order: if `is_selected` push a `LogRow` and `decode_log` (`fold.rs:964-984`); then the USDG peg rows and rate rows (`fold.rs:987-1001`), then `finish_transfers` (balances, supply, holder figures, one `TokenState` row per touched token, `fold.rs:2208-2301`), then eviction.
6. `commit_window` (`F/commit.rs:81-128`), tables in this order, one INSERT each (empty slices are skipped, `ch.rs:140-142`): `blocks`, `raw_transactions`, `raw_logs`, `tokens`, `pools`, `quote_prices_1m`, `token_events`, `trades`, `balances`, `token_state`; then `ingest_log` (one row per table, zero-row tables included, 10 rows); then `checkpoints` (lane `ingest`, `seq = block_number = window end`, hash of the last block, `fork_epoch`).
7. Advance: `prev = (end, last_hash)`, `next_start = end + 1`, log `window committed` with rows per table, `rpc_ms`, `fold_ms`, `ch_ms`, `lag_blocks`, `head_src`, `latency_ms`, orphan and decode-error counters (`run.rs:466-496`).

Materialized views `tokens_by_creator_mv`, `pools_by_token_mv`, `token_board_mv`, `candles_1m_mv`, `candles_1h_mv`, `token_trader_stats_mv` fill from the same inserts (`M/` lines 564-658). No fold step publishes anything (no Redis, no WS frames; doc 06 section 6).

---

## 2. Raw data

| Question | Answer | Evidence |
|---|---|---|
| Does live write `blocks`? | Yes, one row per block, always | `fold.rs:945-950`, `commit.rs:93` |
| `raw_transactions`? | Yes, **every transaction of every block** (not only those with selected logs) | `fold.rs:948`, `commit.rs:94` |
| `raw_logs`? | Yes, every **selected** log (rule in 1.2) | `fold.rs:965-982`, `commit.rs:95` |
| Config flag to switch raw off? | **No.** Only `replay` (`commit_window(.., replay=true)`) skips the three raw tables, because they are the input. `ST_EVM_FOLD_RECEIPTS` only changes what is in the tx rows | `commit.rs:92-96`, `config.rs:93-98` |
| Receipts default | **Off** (`matches!(…, "1"|"true"|"on"|"yes")`, else false) | `config.rs:160-166`, test `config.rs:258` |
| Columns of `blocks` | all 8 filled from the block: `number`, `block_time`, `hash`, `tx_count`, `gas_used`, `base_fee_wei` (`baseFeePerGas`), `l1_block_number` (`l1BlockNumber`), and `log_count`. **`log_count` with receipts off = count of ALL logs the node returned for the block** (not only selected); with receipts on = count in receipts (cross-checked against `eth_getLogs` total, else error) | `fetch.rs:121-132`, `fetch.rs:322-331`, cross-check in `fetch_window` |
| `blocks.log_count` vs archive-loaded rows | Live counts all logs; the archive loader counts only archived (selected) logs. **The same column means different things in live and in loaded history** | `fetch.rs:322-331` vs `S/load_archive_folder.sh:24-25, 132-134` |
| `raw_transactions` always filled | `block_number`, `tx_index`, `tx_hash`, `from_addr`, `to_addr` (zero for contract creation), `value_wei` (U256), `nonce`, `gas_limit` (tx `gas`), `tx_type`, `sighash` (first 4 bytes of `input`, zero if input < 4 bytes) | `fetch.rs:76-120` |
| Receipts off: filled with defaults | `gas_used = 0` (line 110), `effective_gas_price` = tx `gasPrice` (114), **`status = 1`** (115), `contract_address` = zero (116) | `fetch.rs:104-118` |
| Receipts on | `gas_used`, `effective_gas_price`, `status`, `contract_address` from `eth_getBlockReceipts` via `merge_receipts` | `fetch.rs:140-180` |
| Calldata / input | **Not stored.** Only the 4-byte `sighash`. Table has no input column | `rows.rs:156-171`, `M/` lines 25-46 |
| `raw_logs` columns | all filled: `block_number`, `log_index`, `tx_index`, `tx_hash`, `address`, `n_topics`, `topic0..3` (zero-padded), `data` | `fold.rs:966-981`, `rows.rs:196-223` |
| Is `l1_block_number` filled? | Live yes (from node); archive-loaded rows 0 | `fetch.rs:131`, `S/load_archive_folder.sh:137-139` |
| `blocks.hash` | Live writes real hash; DDL has a 90-day column TTL that zeroes it | `M/` line 11 |
| Anything written to Azure Blob by the fold? | **No.** Blob is only read (ClickHouse `azureBlobStorage` table function with a read SAS) by backfill/scripts | `F/backfill.rs:63-68`, `S/_common.sh:45-50` |
| Parquet export / `archive_exports` writer? | **Not implemented.** No Parquet writer in `F/`, no INSERT into `archive_exports` anywhere (grep for `archive_exports` outside DDL/doc finds nothing). Doc 06 section 6 lists "the export job" as not built | grep; `D/06:...Not built yet` |
| Hot-tail retention | Nothing drops live raw partitions. The only drop is manual `S/drop_archive_folder.sh` (`ALTER TABLE raw_transactions/raw_logs DROP PARTITION`, `blocks` kept) used by the replay flow | `S/drop_archive_folder.sh:13-17` |
| Is raw data discarded after decoding when raw tables are not written? | In replay/backfill the raw data is the input and is only read. In live the raw tables are always written, so nothing is discarded except non-selected logs (counted only). Window data is dropped from memory after the window | `commit.rs`, `fold.rs:945-984` |

---

## 3. Decoders

### 3.1 Dispatch (`F/fold.rs:1074-1117`, `decode_log`)

Order: zero topics → ignore; `Transfer` → `on_transfer`; any Pons/Flap curve topic (`curve_topic_set`, `fold.rs:302-316`, incl. `LaunchSwept`) → `on_curve_log`; PoolManager emitter: `Initialize` → `on_v4_initialize`, `Swap` → `on_v4_swap`, any other PoolManager topic ignored; v3 `Swap` (3 topics, 160 data bytes) → `on_v3_swap`; v3 `PoolCreated` (4 topics, 64 bytes) → `on_v3_pool_created`; v2 `Swap` (3 topics, 128 bytes) → `on_v2_swap`; v2 `Sync` (1 topic, 64 bytes) → `on_v2_sync`; v2 `PairCreated` (3 topics, 64 bytes) → `on_v2_pair_created`. Everything else (v2/v3 `Mint`/`Burn`, PoolManager `ModifyLiquidity`/`Donate`/etc.) falls through silently: **selected into `raw_logs`, produces no row, no counter**.

### 3.2 Decoder table

| Decoder | topic0 / signature | Rows produced | trader vs tx_from | Fee / tax / price | Origin |
|---|---|---|---|---|---|
| Pons V2 `TokenLaunched` | `pons::TOPIC_TOKEN_LAUNCHED` `0x8d4aad49…a89607`; emitter must be the factory (`pons.rs:~200-215`) | `tokens` (curve launch, launchpad `pons-v2`, creator = event `deployer`, `launch_tx_from` = tx.from, quote = `pairToken`, threshold), `token_events` launch (market = curve padded), state created | n/a | n/a | **OLD** `venues/pons.rs` decode; new row building `fold.rs:1263-1291` |
| Pons `PoolGraduated` | `0x0a44ef75…c259` factory-only | `token_events` graduated (token_amount, pair_token_amount), `apply_graduation` (liquidity → unknown, progress 10000) | n/a | n/a | OLD decode; new `fold.rs:1292-1311` |
| Pons `LaunchSwept` | `0xcdb72f15…b6b4` | `token_events` liquidity_moved (quote_out, token_out); handles two layouts (1 topic/96 bytes, 2 topics/64 bytes); other layout → `decode_errors += 1` | n/a | n/a | **NEW** read in fold (`fold.rs:1362-1412`), constant OLD |
| Pons `CurveBuy` / `CurveSell` | `0xec36bf57…c455` / `0x8113d738…59df` (emitter = any curve; resolved via `registry.by_curve`) | `trades` market_kind curve, venue `pons-v2`; state; `decode` Err → `decode_errors` and skip | **trader = event `recipient`** (not tx_from, no router mapping) (`fold.rs:1338`); `tx_from` stored beside | `fee = fee word`, `tax = 4th data word (trailing_word)`; gross: buy `quoteIn`, sell `quoteOut + fee + tax` (`pons_gross`, `fold.rs:370-378`); `price_raw = (gross - fee - tax) / tokens` (`after_fee_price`, `fold.rs:384-397`); `fee_known = fee+tax <= gross` | OLD decode, NEW arithmetic |
| Flap `TokenCreated` + `TokenQuoteSet` | `0x504e7f36…9603`, `0x3ceb902d…7a8c`, joined by `CompanionJoin.launch_quote` (same tx, header before quote) | `tokens` (launchpad `flap`, curve zero, **creator zero**, threshold 0), `token_events` launch (market = Portal padded) | n/a | n/a | OLD `venues/flap.rs` + `curve.rs` join; new rows `fold.rs:1431-1462` |
| Flap `TokenBought`/`TokenSold` + `TaxCharged` | `0xa800a203…8ff7`, `0x03a4693e…861a`, `0xb4aa5d6b…b7bd` | `trades` market_kind portal, venue `flap`; unjoined trade → `flap_trades_dropped`; unknown token → `orphan_flap_trades` | **trader = event trader word, or tx_from if it is in `KNOWN_ROUTERS`** (`flap_trader`, `fold.rs:355-365`; list `fold.rs:60-67`: Flap `…6666` router, Pons launch forwarder, Universal Router) | fee from event; tax from joined `TaxCharged` (buy tax unknown → `tax 0`, `fee_known 0`); **price = `postPrice` word (data[192..224]) / 1e18, spot after trade before fees**, fallback after-fee ratio when word is 0 | OLD decode+join; NEW `fold.rs:1463-1525` |
| Flap `LaunchedToDEX` (graduation) | `0x6e4f4763…ff7d` | `token_events` graduated; registers the named v2 pair as a pool (`add_pool`), main market = that pair; `token_events` liquidity_moved (amount, eth) | n/a | n/a | OLD decode; NEW `fold.rs:1526-1594` |
| Flap `ProgressChanged` | `0x4c35e20d…742d` | `progress_bps` only (no row) | n/a | n/a | OLD decode; `fold.rs:1595-1606` |
| Uniswap v4 `Initialize` | `st_evm_core::abi::uniswap_v4::TOPIC_INITIALIZE`, emitter PoolManager | `pools` (kind 4, hooks, fee, tick spacing, init sqrt), first-pool `tokens` row if token unseen (`pool_token`/`first_pool`, or `tokenized_stock`/`listed`), `token_events` pool_created; venue = `uniswap` or `launchpads::by_hook` slug or `unknown` | n/a | n/a | OLD `venues/uniswap_v4.rs` decode; NEW `fold.rs:1614-1756` |
| Uniswap v4 `Swap` | `TOPIC_SWAP` | `trades` market_kind v4 only when the pool has a token side | **trader = tx_from** | fee 0, `fee_known 0`, **price from the swap's own amounts** (quote/token), not post-swap sqrtPrice; `fold.rs:1798-1800` has `TODO(follow-up)` | OLD decode; NEW |
| Uniswap v3 `PoolCreated` | `PoolCreated(address,address,uint24,int24,address)`; emitter must equal `V3_FACTORY` | `pools` kind 3 (pool id = address padded), token and quote by `token_and_quote`, first-pool token row, pool_created event | n/a | n/a | NEW `fold.rs:1828-1861`, constant OLD `onchain_quotes::V3_FACTORY` |
| Uniswap v3 `Swap` | `Swap(address,address,int256,int256,uint160,uint128,int24)` | Registered pool: rate observation (`observe_v3_price`) and `trades` market_kind v3. Unregistered emitter: only the WETH/USDG pool resolved by `eth_call` feeds the ETH rate (live only) | **trader = tx_from** | fee 0, `fee_known 0`; **price from post-swap `sqrtPriceX96`**, inverted if token is token1 (`fold.rs:1953-1957`) | NEW; `sqrt_price_to_price`, `eth_usd_from_pool` OLD |
| Uniswap v2 `PairCreated` | `PairCreated(address,address,address,uint256)`, emitter `st_evm_core::abi::uniswap_v2::FACTORY` | `pools` kind 2 (fee fixed 3000) | n/a | n/a | NEW `fold.rs:1865-1895` |
| Uniswap v2 `Swap` | `Swap(address,uint256,uint256,uint256,uint256,address)`; registered pair only; skips swaps whose `to` is the Flap tax processor `0xebc04ba4…` | `trades` market_kind v2 | **tx_from** | fee 0, `fee_known 0`, price = gross/tokens | NEW `fold.rs:2045-2110` |
| Uniswap v2 `Sync` | `Sync(uint112,uint112)` | state liquidity fields for the token's main-market pair only (`liquidity_known 0`) | n/a | n/a | NEW `fold.rs:2115-2143` |
| ERC-20 `Transfer` | `Transfer(address,address,uint256)`, exactly 3 topics and 32 data bytes (4-topic ERC-721 ignored); zero value ignored | `balances` deltas (never a row for the zero address), supply deltas for registered tokens | n/a | n/a | NEW `fold.rs:1124-1168` |

Not decoded at all: v2/v3 `Mint`/`Burn`, v4 `ModifyLiquidity`, hook fee events, `SnipeTaxCharged`, Doppler/Airlock `Create`, long.xyz, stonkbrokers, Zora, any `liquidity_added`/`liquidity_removed` event (enum values exist in `token_events`, `M/` line 238, never written). The only `token_events.kind` values the code writes are `launch`(1), `graduated`(3), `liquidity_moved`(4), `pool_created`(5) (`rows.rs:116-119`).

### 3.3 Version constants and routers

* No decoder-version constant anywhere in `F/` (grep `decoder_version|DECODER_VER|SELECTION_VERSION` empty). The `ver` columns are `block_number * 1048576 + log_index` (`fold.rs:1211`, `1672`), not a decoder version.
* Router list: `KNOWN_ROUTERS` (`fold.rs:60-67`), 3 addresses, applied **only to Flap** (`fold.rs:1508`). Not applied to Pons (`trader = recipient`, `fold.rs:1338`), v2, v3, v4 (always tx_from). No version number on the list.
* `st_evm_core::launchpads::by_hook` is used only to label the venue of a v4 pool (`fold.rs:1635`).

### 3.4 What happens to a selected log nobody recognises

Dropped silently from the decoders (it stays in `raw_logs`). Only specific cases are counted (`Counters`, `fold.rs:196-211`):

* `decode_errors`: Pons `parse_pons_log` Err (`fold.rs:1191-1194`), `LaunchSwept` bad layout (1391), v4 decode Err (1628, 1773).
* `orphan_curve_trades`: Pons curve trade whose curve is not in `registry.by_curve` or token not in registry (`fold.rs:1314-1321`). **This is the "unplaced curve trade" handling**: counted, logged per window (`orphans_curve`, `run.rs:488-490`), **no row written anywhere** (no `trades`, no placeholder, no side table). The test `a_trade_on_an_unknown_curve_is_an_orphan_and_writes_nothing` pins this (`fold.rs:2651-2662`). The raw log row is the only trace.
* `orphan_flap_trades` (`fold.rs:1471-1474`), `orphan_pool_swaps` (v4 only, `fold.rs:1777-1780`; v2/v3 swaps from unregistered pools are ignored with **no counter**, `fold.rs:2056-2058`, `1918-1923`), `flap_trades_dropped` (unjoined, `1464-1467`), `v4_bad_deltas` (reused as the counter for v2 and v3 side failures too, `fold.rs:1947`, `2085`), `pons_zero_token_amount`, `skipped_quote_pairs`, `flap_tax_swaps_skipped`.
* Counters are process-local, logged, not exported; they reset at every restart.

### 3.5 Pons curve fee/tax semantics

`tax_raw` = the fourth data word (`trailing_word`), `fee_raw` = fee word. 04j O8 says the meaning of the fourth word is "mostly answered" (a deduction, 2% beside a 1% fee, destination unknown). Code stores it as `tax` and subtracts it from the price (`fold.rs:1324-1332`).

### 3.6 `fees_quote_raw`, `net_quote_raw`

`fees_quote_raw` = fee only, not tax (doc 06 decision 9). `net_quote_raw` for primary-quote trades = buy `+ (gross - fee - tax)`, sell `- gross` (`state.rs:271-278`).

### 3.7 Quote and token side rule (`F/quotes.rs:99-125`)

One verified side → that side is the quote. Two verified sides → higher `quote_priority` is the quote, and the lower side becomes a traded token only if it is a tokenized stock; equal priority or non-stock lower side → `None` (pool row written with `token = 0`, no trades). Priorities: stable 4 (USDG), native/WETH 3, crypto 2 (cbBTC, TAO), stock 1; decimals USDG 6, cbBTC 8, rest 18 (hard-coded from an ft-1 measurement, `quotes.rs:32-46, 58-65`).

### 3.8 Not decoded launchpads vs design

04k decision 1 and 04j R-COHORT: "launchpad independence", cohorts for all launchpads. Code: only Pons and Flap have launch decoding, creator unknown for Flap (zero) and all pool-only tokens (`fold.rs:1446`, `1721`).

### 3.9 Reuse of the old crate (what `foldv3` imports)

`foldv3` imports these from outside itself (grep of `crate::` and `st_evm_core` in `F/*.rs`):

| Old module / crate | Used by foldv3 for |
|---|---|
| `OLD/venues/pons.rs` | `parse_pons_log`, `PonsEvent`, topics, `VENUE`, `PONS_LAUNCH_FACTORY` (`fold.rs:53`, `select.rs:11`) |
| `OLD/venues/flap.rs` | `parse_flap_log`, topics, `PORTAL`, `VENUE` |
| `OLD/venues/curve.rs` | `CompanionJoin`, `CurveVenueEvent`, `Side`, `ProgressKind` |
| `OLD/venues/mod.rs` | `curve_topics()` |
| `OLD/venues/uniswap_v4.rs` | `decode_initialize`, `decode_swap`, `side_of` |
| `OLD/abi.rs` | `RawLog`, `Address`, `decode_word` |
| `OLD/http_rpc.rs`, `OLD/rpc.rs`, `OLD/retry.rs` | RPC client with 429/transport retry and shared throttle gate; `JsonLog`, `BlockRange`, `split_range`, `RpcErrorKind` |
| `OLD/onchain_quotes.rs` | constants `WETH`, `USDG`, `V3_FACTORY`, `V3_SWAP`; helpers `median`, `sqrt_price_to_price`, `eth_usd_from_pool`, `prices_eth`, `factory_confirms`, `get_pool_call`, `word_address`, `word_to_f64`, `PoolTokens` |
| `OLD/verified_quotes.rs` | `ROBINHOOD_QUOTE_ASSETS` list (`quotes.rs:10`) |
| `OLD/transport.rs` | WebSocket frame classification (`ws.rs:16`) |
| `OLD/ch_auth.rs` | `ChCredentials` |
| `st_evm_core` | `registry::POOL_MANAGER`, `abi::uniswap_v4::{TOPIC_INITIALIZE,TOPIC_SWAP}`, `abi::uniswap_v2::FACTORY`, `launchpads::by_hook`, `abi::flap::flap_progress_bps`, `RawLog`, `Side` |

**Not used by foldv3:** `indexer.rs`, `pool_lane.rs`, `writer.rs`, top-level `curve.rs` (only used transitively inside `venues/pons.rs`), `registry.rs`, `holder_ledger.rs`, `candles.rs`, `publisher.rs`, `tape.rs`, `board_cards.rs`, `enrich/`, `heal/`, `hot/`, `read/`. The old crate's row types (`row.rs`), writers and registries are bypassed: foldv3 has its own `rows.rs` (hand-written RowBinary), `ch.rs`, `commit.rs`, `fold.rs`, `state.rs`. So: **decoding and RPC are reused; state, rows, writing, windows, pricing book, replay and backfill are new.** The decoders carry the old crate's known caveats (e.g. Pons curve ABI is "INFERRED, not verified from source", `venues/pons.rs` field comments) and the old lane's habit that a decoder Err/None is dropped.

---

## 4. Ordering and idempotency

### 4.1 Window alignment (`F/window.rs`)

`window_start(b) = b - b % size` (`window.rs:~3-5`), `window_end(start) = window_start(start) + size - 1` (`window.rs:16`), so an unaligned start (after a history that ended off a boundary, or after a changed window size) gets one short window, every later window aligned. A window is committable only when `window_end + commit_depth <= head` (`window.rs:40-42`, default depth 8, `config.rs:10`). `ST_EVM_FOLD_WINDOW` can be changed; docs say not to on a database with a checkpoint (not enforced).

### 4.2 Insert token and settings (`F/window.rs:27-29`, `F/ch.rs:136-175`)

* Token format: `'<table>:<window start>:<fork epoch>'` (`window.rs:27-29`), set in `commit.rs:91` for every table and for `ingest_log` and `checkpoints` (token tables named `ingest_log`, `checkpoints`). Backfill: `<table>:<salt>:<window start>` (`backfill.rs:362`, `521`) and special ones (`quote_prices_1m:<salt>:peg:<from>`, `token_state:<salt>:<range>`, `checkpoints:<lane>:<start>` `backfill.rs:319`). Reorg row: `reorg_log:<block>:<epoch>` (`run.rs:220`). Archive load: `<table>:archive:<folder tag>` (`S/load_archive_folder.sh:92,112,140`). Balances backfill: `balances:bf:<folder>` (`S/backfill_balances.sh:116`).
* ClickHouse HTTP parameters on every fold INSERT (`ch.rs:153-160`): `insert_deduplication_token=<token>`, `deduplicate_blocks_in_dependent_materialized_views=1`, `async_insert=0`. Nothing else (no `insert_deduplicate=1` explicitly; it defaults on). Format RowBinary, `INSERT INTO db.table (columns) FORMAT RowBinary`.
* Reads send `max_query_size` only; replay/backfill reads send `max_execution_time=0`, `log_queries=0` (SAS in query text).
* DDL side: the per-table `non_replicated_deduplication_window = 10000` exists on `blocks`, `raw_transactions`, `raw_logs`, `trades`, `token_events`, `balances`, `candles_1m`, `candles_1h`, `token_trader_stats`, `checkpoints` (`M/` lines 22, 46, 67, 227, 247, 381, 411, 441, 464, 496) **and not on** `tokens`, `pools`, `token_state`, `quote_prices_1m`, `ingest_log`, `reorg_log`, `token_board`, `tokens_by_creator`, `pools_by_token`, others. INFERRED: dedup is off for those (ClickHouse default window for non-replicated tables is 0).

### 4.3 The three guards of 04c 5.2

| Guard | Implemented? | Where / how | Gap |
|---|---|---|---|
| 1 Insert token | Yes in code (`commit.rs`, `ch.rs`). Effective only on the tables listed above | 4.2 | Not effective on 5 tables incl. `ingest_log` (finding 5). `fork_epoch` stays 0 forever |
| 2 `ingest_log` read after restart | **No** | `F/` never selects from `ingest_log` | Replaced by the narrower balances check below. A crash after `trades` but before `balances` is protected only by the token and state position |
| 3 State position (`as_of_block`, `as_of_log_index`) | Yes, for token state | `TokenState::should_apply` (`state.rs:167-169`); used by `touch_activity`, `apply_graduation`, `apply_progress`, `apply_trade`, `apply_sync`, supply (`fold.rs:2241`). Each written row has `as_of_block = window end`, `as_of_log_index = 1_048_575`, `version = end*2^20 + 2^20-1` (`state.rs:21-26`, `375-381`) | Not applied to: the registry (launch/pool events, finding 6), ledgers (separate heuristic), the rate book's open minute, `quote_prices_1m` |

Ledger double-count heuristic (`F/run.rs:140-175`): when resuming, `count() FROM balances WHERE last_block >= next_start`; if > 0, `set_skip_ledger_apply(true)` for the first window so deltas already in `balances` (and thus in the freshly loaded ledgers) are not added twice. It is reset after the first `process_window` (`fold.rs:1025`).

### 4.4 Partial failure: error path trace

Any `Err` from `process_window` (`run.rs:439-448`) or `commit_window` (`run.rs:454-464`):

1. log error, `sleep(2s)`, drop all in-flight fetches (`reset_fetches`), `boot_fold(.., resumed=true)` (new `Fold`, reload registry, `token_board`, rate seeds, balances in-doubt check), `continue` → refetch and redo the **same** window.
2. There is no attempt counter and no escalation: a persistent error loops forever at about 2 s plus boot time, with no backoff growth and no halt. Only a failing `boot_fold` (propagated with `?`) ends the process.
3. If `check_schema` or `boot_fold` fails at the first start, the process exits and Kubernetes restarts it.

Partial-commit consequences (assume failure after table N of the order in 1.5 step 6):
* `blocks`/`raw_*`/`trades`/`balances` rows already written are dropped on the retry by the token (these tables have the window set).
* `tokens`, `pools`, `quote_prices_1m`, `token_state` rows are written again; harmless duplicates (Replacing), but **new launches/pools are then not re-emitted as events** (finding 6).
* `ingest_log` rows can double (finding 5).
* State: the retried window starts from the state read back from `token_board`/`token_state` as of the previous window, so counters are not doubled (guard 3).
* After `token_state` is written but before `checkpoints`: restart reads states with `as_of = window end`, so the whole window is skipped for state, trades are regenerated and dropped by token, balances check sets skip-apply, checkpoint is written. Correct.

### 4.5 Backoff and backpressure on RPC errors and 429

* In `HttpRpc` (OLD): transport errors retried 4 attempts at 150 ms doubling plus up to 100 ms jitter; 429 / rate-limit messages retried 4 attempts at 2 s, 4 s, 8 s plus up to 1 s jitter, honouring `Retry-After`, each wait capped at 30 s (`OLD/retry.rs:39-57`, `retry_classified` 133-164). A 429 trips a **shared gate** so concurrent fetch tasks wait together (`http_rpc.rs:125-185`). A JSON-RPC error object is treated as an answer (not retried), except `RangeTooLarge` which the fetcher bisects.
* In the fold loop on a failed fetch: fixed 1 s sleep (300 ms for "not available yet"), all prefetched windows are discarded and refetched (`run.rs:384-412`). No exponential growth at this level.
* Backpressure: concurrency is `1` near the head, up to `fetch_ahead` (4) only while behind by > 3 windows; commits are sequential. Doc 06 section 2.2 measured the public RPC: 429 counted per method call in a batch, no `Retry-After` header sent.
* There is no circuit breaker, no lag-based slowdown, no cap on retries per window.

---

## 5. Reorg handling

| Item | Status | Evidence |
|---|---|---|
| Parent-hash check | **Implemented**: `check_chain` compares each block's `parentHash` with the previous block's hash inside the window, and the first block with `prev` (the last committed hash, only if consecutive) | `run.rs:65-80`, tests `run.rs:~498-565` |
| Hashes held | Only `prev` (one hash). The 1,024-entry ring is filled but never consulted; no "hashes above finalized" structure | `run.rs:288, 466-471` |
| Re-read on mismatch | Once, after 500 ms | `run.rs:413-432` |
| Repair of 04c section 6.2 | **Not implemented** (no `fork_epoch` raise, no opposite balance deltas, no bar deletes, no lightweight deletes of `trades`/`token_events`/raw tables/`quote_prices_1m`, no re-fold from W, no per-token state recompute, no `resync` frame) | no such code in `F/`; doc 06 §1 step 2 and §6 admit it |
| What happens today on a mismatch | `halt()` (`run.rs:195-233`): logs error; inserts one `reorg_log` row with `fork_block = block-1`, **`depth = 1` always**, `old_hash = held`, `new_hash = parent` (the block's parentHash, not a new block hash), `fork_epoch = epoch`, `trades_removed = 0`, `status = needs_operator (3)`; token `reorg_log:<block>:<epoch>`; sets `halted`; then loops forever logging every 30 s. The process does not exit. `/healthz` → 503 (`health.rs:28-36`) | CODE |
| Consequence under Kubernetes | Liveness fails after 15 x 20 s; the kubelet restarts the container; restart re-runs `halt` on the same data, adding a duplicate `reorg_log` row (INFERRED from `K/evm-lane.yaml:423-428`) | |
| `safe` / `finalized` comparison (04c 6.1 "twice a minute") | **Not implemented** (no `eth_getBlockByNumber("safe"/"finalized")`, no incident stop) | grep empty |
| Reorg already past commit_depth | Detected only at the next window's first block parent (needs the committed block's hash to differ); rows of the replaced blocks stay in the tables | INFERRED |
| Measuring depth (04c 6.4) | `depth` is hard-coded 1, so the planned measurement does not exist | `run.rs:~203` |
| Log vs block fork consistency | Not checked (no blockHash on logs) | 1.1 |

---

## 6. Restart: what is read at boot and what is not rebuilt

`Fold::load_boot` (`F/fold.rs:519-627`), called from `boot_fold` (`run.rs:140-175`) on start and after every window error:

1. `SELECT … FROM tokens FINAL` (all tokens, JSONEachRow) → `registry.tokens`, `by_curve` (`fold.rs:523-555`).
2. `SELECT … FROM pools FINAL ORDER BY init_block, init_log_index` → `registry.pools`, `hooks_of`, `main_pool` (only for non-launchpad tokens or Flap, `fold.rs:556-595`).
3. `SELECT STATE_SELECT FROM token_board FINAL WHERE last_activity_time >= now() - INTERVAL 7 DAY` → active token states (`fold.rs:597-609`).
4. `SELECT quote_token, max(minute), argMax(usd_per_unit, minute) FROM quote_prices_1m WHERE source='onchain' GROUP BY quote_token` → `RateBook::seed_quote` (sets `last_closed` only, `quotes.rs:181-188`) (`fold.rs:612-625`).
5. In `run`: `checkpoints` (ingest lane), `blocks` last 64 hashes, schema count, and `balances` in-doubt count (4.3).

On demand later: `token_state` point reads (`fold.rs:632-664`, `ORDER BY version DESC LIMIT 1 BY token`, chunks of 1,000), `balances` per token (`fold.rs:668-709`, `GROUP BY token, holder HAVING sum != 0`, chunks of 200). Reads are issued by `preload` for tokens the next window's logs probably touch (`fold.rs:776-888`).

**Memory.** `ch.query_rows` reads the whole HTTP body into a `String`, then parses every line to a `serde_json::Value` and returns `Vec<Value>` (`ch.rs:55-83`), and `load_boot` iterates that vector after both scans (`fold.rs:523-595`). So the peak at boot is the full JSON text plus a `Value` tree per token/pool, then the final `HashMap<A20, TokenInfo>` / `PoolInfo` (each with a heap `String` for launchpad/venue, `fold.rs:150-180`) plus `by_curve`, `hooks_of`, `main_pool`. The registry is never evicted (`doc 07`: "not evicted"). The docs' "~100 bytes per token" (04c 5.4) understates this. I could not find the "6.7 GiB" figure in the docs or code; the commit `ccde93ae22` says "the full registry is over 4 GiB in memory" and sets the backfill Job limit to 12 Gi (`K/evm-fold-backfill-job.yaml`). Contributors visible in code: (a) `Vec<Value>` of every token/pool row at boot (`ch.rs:75-82`); (b) in registry-mode backfill every registered token also gets a `TokenState` in `states` (`register_token`, `fold.rs:1228-1237`) and `evict()` runs only for `FoldKind::Full` (`fold.rs:1021-1023`), so states are unbounded in A1; (c) `TokenState` holds a heap `Vec<f32>` of 24 hourly values and a `String` (`state.rs:77-79, 61`). INFERRED: those three explain the multi-GiB figure. The live Deployment limit is 3 Gi (`K/evm-lane.yaml:420`), which will not hold a full history registry (INFERRED).

**NOT rebuilt after a restart** (CODE): the rate book's open minute (a minute straddling the restart can differ; doc 06 §5), `RateBook.swap_closed` (see 9), `CompanionJoin` (Flap header/tax pending joins; fine because joins are within one tx and windows are whole blocks), v3 emitter verification cache (re-verified by `eth_call`), counters, the hash ring, ledgers of tokens (loaded lazily from `balances`), the 5-minute strip/live bars (no publisher exists), the cohort data (does not exist), `last_peg_minute` (recomputed from the first window's block time, `fold.rs:991-994`; relies on dedup/Replacing to absorb overlap).

---

## 7. State: `token_state` columns and the table writer map

### 7.1 `token_state` columns (`F/state.rs:52-101`, writer `fold.rs` as cited)

| Column(s) | Status | How |
|---|---|---|
| `token`, `version`, `as_of_block`, `as_of_log_index` | computed | `finish`, `state.rs:375-381` |
| `last_activity_time` | computed | launch, pool creation, graduation, sweep, trades (not transfers) |
| `launch_block`, `quote_token`, `launchpad` | computed | copied from registry (`apply_info`, `fold.rs:437-445`) |
| `graduated`, `graduated_block` | computed for Pons `PoolGraduated` and Flap `LaunchedToDEX` | `apply_graduation` `state.rs:218-234` |
| `graduation_market` | **always zero** (never assigned) | `state.rs:117`; grep shows no other assignment |
| `progress_bps` | Pons: `liquidity_quote / threshold` while on curve (`refresh_progress`, `state.rs:362-373`); 10000 after graduation; Flap: from `ProgressChanged`; every other venue: 65535 (`NO_PROGRESS`) | |
| `last_price_raw`, `last_usd_per_quote_raw`, `ath_price_raw`, `ath_block` | computed, **primary-quote trades only** | `state.rs:265-287` |
| `ath_price_usd_raw` | computed from any trade with a finite price*rate (not restricted to primary; no block recorded) | `state.rs:288-291` |
| `last_trade_block`, `last_trade_time`, `trades`, `buys`, `sells` | computed (all quotes) | |
| `volume_quote_raw`, `fees_quote_raw`, `fee_known_trades`, `net_quote_raw` | computed, primary quote only | |
| `volume_usd`, `vol_hour`, `vol_usd_hourly` | computed from trades whose rate > 0 (rate 0 → contributes nothing) | `state.rs:259-264` |
| `liquidity_market`, `_kind`, `_quote_raw`, `_token_raw`, `_as_of_block`, `liquidity_known` | Pons curve: computed, known = 1, reserve accounting `state.rs:308-318`; after graduation: unknown (`state.rs:226-231`), and **stays unknown for Pons tokens** (the v4 pool is not made their main market, `fold.rs:1739`, `578`); Flap/pool tokens with a v2 main pair: reserves from `Sync` with `liquidity_known = 0`; **v3/v4: never computed** (zeros) | |
| `supply_raw`, `holders`, `top10_raw`, `creator_balance_raw`, `creator_ever_held`, `ledger_ok` | computed from the in-memory ledger for tokens touched in the window, non-stock tokens only (`fold.rs:2258-2294`). `ledger_ok = ledger has no negative balance AND launch_kind == curve`. Tokenized stocks: no ledger, zero holder figures | |
| `sniper_*`, `bundler_*`, `insider_*` (9 columns) | **always 0** (`known=0, count=0, raw=0`) | `state.rs:499-504` |
| `token_state` for tokens with transfers but no events | one row per touched token per window, including Transfer-only touches (`fold.rs:2247-2249`) | |

### 7.2 The 23 tables and their writers

| Table | Writer | Notes |
|---|---|---|
| `blocks` | `commit_window` `commit.rs:93` (live); `S/load_archive_folder.sh:116-140` (history) | |
| `raw_transactions` | `commit.rs:94`; load script | |
| `raw_logs` | `commit.rs:95`; load script | |
| `tokens` | `commit.rs:97` (`TokenRow` via `register_token`, `fold.rs:1212-1227`); backfill A1 `backfill.rs:363` | |
| `tokens_by_creator` | MV `tokens_by_creator_mv` | |
| `token_meta` | **no writer** | enrichment worker "not built yet" (doc 06 §6) |
| `pools` | `commit.rs:98`; backfill A1 | |
| `pools_by_token` | MV | |
| `quote_assets` | **no writer, not seeded by migration** (fold hard-codes the list from `verified_quotes.rs`) | `M/` 180-195 |
| `trades` | `commit.rs:102`; backfill B1 `backfill.rs:521` | |
| `token_events` | `commit.rs:101`; backfill A1 | |
| `token_state` | `commit.rs:104`; backfill phase C `buildstate.rs:535` | |
| `token_board` | MV `token_board_mv` (`SELECT * FROM token_state`), 7-day TTL | |
| `balances` | `commit.rs:103`; `S/backfill_balances.sh` | |
| `candles_1m`, `candles_1h`, `token_trader_stats` | MVs on `trades` | |
| `quote_prices_1m` | `commit.rs:99`; backfill A2 `backfill.rs:438, 461` | |
| `checkpoints` | `commit.rs:112-123`; `backfill.rs:309-322` (lanes `bf_registry`, `backfill:<from>`, `bf_state:k/n`), scripts (`bf_balances`, `bf_state_inputs`, `ingest`) | |
| `ingest_log` | `commit.rs:107-111`; backfill B1 only `trades` rows (`backfill.rs:523-534`) | |
| `reorg_log` | `run.rs:195-233` (`halt` only) | |
| `archive_exports` | **no writer** | |
| `cohort_members` | **no writer** | |

Helper tables created outside the DDL by scripts: `bf_flap_progress`, `bf_v2_sync` (`S/backfill_state_inputs.sh:28-31`, plain `MergeTree`, not in `0001_init.sql`), and `balances_stage_<folder>` (dropped after use).

---

## 8. Replay, backfill, buildstate and scripts

### 8.1 Sequential replay (`F/replay.rs`, `ST_EVM_FOLD_MODE=replay`)

* **It reads ClickHouse's own raw tables**, not Parquet: `blocks` (`number, toUInt32(block_time)`), `raw_transactions` (`block_number, tx_index, from_addr`), `raw_logs` (all 11 columns, 1,000-block slices) (`replay.rs:233-289`). Blocks arrive without hash or parent (zero), transactions list empty; sender map goes in `tx_from` (`replay.rs:263-288`). Parquet is read earlier by `S/load_archive_folder.sh` (below).
* Window = `ST_EVM_FOLD_REPLAY_WINDOW` (default 10,000), aligned, clipped by `REPLAY_UNTIL` (`replay.rs:37-46`). Readiness: every block present exactly once and both raw tables non-empty in each touched 1,000,000-block partition (`replay.rs:62-82`); otherwise exit 0 with "next window not fully loaded".
* Runs the same `Fold::process_window` with `w.replay = true` (all logs decoded, raw tables not written) and `commit_window(.., replay=true)` (skip the 3 raw inserts, no raw `ingest_log` rows) with `last_hash = 0` (`replay.rs:421-437`, `commit.rs:92-96`).
* Failure handling: 3 retries with fold reboot, then error (`replay.rs:422-460`).
* No live `check_chain` (the `blocks` table has no parent hashes); continuity = block numbers present.

### 8.2 Archive loader (`S/load_archive_folder.sh`)

Parquet datasets under `v1/raw/{blocks,transactions,logs}/<folder>-*/*.parquet` in container `hood-backfill` on `hoodbfd1f2b8.blob.core.windows.net` (`S/_common.sh:14-15, 45-50`). Columns read: transactions `block_number, transaction_index, hash, from, to, value, nonce, gas, gas_used, effective_gas_price, status, type, sighash, contract_address`; logs `block_number, log_index, transaction_index, transaction_hash, address, topic0..3, data`; blocks `number, hash, timestamp, gas_used, base_fee_per_gas`. Big-endian byte columns are converted via `reinterpretAsUInt*(reverse(...))`. `l1_block_number` loaded as 0. Idempotence: refuses a partly loaded folder, skips a complete one (row counts equal manifest), dedup token `<table>:archive:<folder>` (`S/load_archive_folder.sh:60-70, 77-140`).

### 8.3 `S/replay_archive.sh`

Per 1,000,000-block folder: load → apply `K/evm-fold-replay-job.yaml` (templated, until = min(folder end, manifest `end_block`)) → wait → verify (`checkpoint == until-1` and `sum(ingest_log.rows WHERE table_name='trades')` equals `count() FROM trades` for the folder) → drop raw partitions unless `HOOD_KEEP_RAW=1` (`replay_archive.sh:58-118`). **Target-database guard:** refuses if the Deployment `evm-fold` has replicas ≠ 0 or a pod with label `app=evm-fold` exists (`replay_archive.sh:47-56`). No guard that `HOOD_DB` is not a live database other than that. Replay Job pod: 2-3 CPU, 2-4 Gi (`K/evm-fold-replay-job.yaml`).

### 8.4 Parallel backfill (`F/backfill.rs`, modes `registry`, `prices`, `backfill_trades`, `build_state`)

* Reads the Parquet **directly from Blob through ClickHouse** `azureBlobStorage(...)` with the SAS in the query text; errors are passed through `redact_sas` (`backfill.rs:63-69`, `ch.rs:178-199`, query logging off).
* One SQL per window joins `logs` with `transactions` (for `from`) and `blocks` (for `timestamp`, big-endian reverse) and filters topic0 (`backfill.rs:129-154`).
* **A1 registry:** logs with topic0 in {Pons `TokenLaunched`, `PoolGraduated`, `LaunchSwept`; Flap `TokenCreated`, `TokenQuoteSet`, `LaunchedToDEX`; v4 `Initialize`; v3 `PoolCreated`; v2 `PairCreated`} (`backfill.rs:82-95`), one 1M-block folder per window, `FoldKind::Registry`, writes `tokens`, `pools`, `token_events` with tokens `<table>:<salt>:<from>` and lane `bf_registry` (`backfill.rs:341-380`).
* **A2 prices:** v3 `Swap` of quote pools (pools where both sides are verified quotes and one is USDG/WETH, `backfill.rs:384-403`); writes `quote_prices_1m` plus USDG peg rows for the whole range (`backfill.rs:421-465`). Relies on `PEG_WINDOW = 10_000` to match the sequential replay's peg start (`backfill.rs:467-468`).
* **B1 trades:** stateless: registry loaded with `load_boot`, rate series preloaded (`load_series`, `backfill.rs:471-488`), `FoldKind::Trades`, topics: Pons `CurveBuy`/`CurveSell`, Flap `TokenBought`/`TokenSold`/`TaxCharged`, v4/v3/v2 `Swap` (`backfill.rs:99-111`), windows of `ST_EVM_FOLD_BF_WINDOW` (default 100,000); writes only `trades` and an `ingest_log` row `trades`; lane `backfill:<from>`; resume by max `block_number` of the lane (`backfill.rs:491-559`). No `blocks`, no state, no ledger.
* **C buildstate:** `token_state` for every token, per 12-bit token-address range, shardable `k/n`; reads `tokens`, `pools`, `token_events`, `trades`, `balances`, `bf_flap_progress`, `bf_v2_sync`; replays the SAME `TokenState` methods in chain order over each token's trades/events/progress; holder figures and supply from `balances`; stamped `as_of_block = archive end`, `as_of_log_index = 1_048_575` (`buildstate.rs:104-229, 355-503, 505-550`). Insert token `token_state:<salt>:<range>`; lane `bf_state:k/n`.
* `creator_ever_held` approximated from final balance or ≥2 transfers (`buildstate.rs:213-223`); `last_sync` and Flap pair handling approximated from side tables. These can differ from the sequential state (compare script checks only tokens whose whole life lies in the range, `D/08:30`).
* Balances in backfill (B2): `S/backfill_balances.sh` — pure SQL from Blob, ERC-20 Transfers only, per folder into a stage table, verified against an independent scan, then `INSERT … SELECT` into `balances` with token `balances:bf:<folder>` and marker lane `bf_balances` (`S/backfill_balances.sh:51-59, 114-120`). `HOOD_ARCHIVE_END` defaults to 120626216 (`:38`).

### 8.5 `S/backfill_parallel.sh`, `S/backfill_state_inputs.sh`, `S/backfill_finish.sh`, `S/compare_backfill.*`

* `backfill_parallel.sh`: B2 (xargs -P, default 4), A1, A2 jobs, B1 as a work queue of folders densest first with `<workers>` concurrent Jobs from `K/evm-fold-backfill-job.yaml` (12 Gi limit), then verify `count(trades) == sum(ingest_log trades)`; requires Deployment `evm-fold` replicas 0 (`backfill_parallel.sh:37-38`).
* `backfill_state_inputs.sh`: builds `bf_flap_progress` (Flap Portal topic `0x4c35e20d…`) and `bf_v2_sync` (topic `0x1c411e9a…`, `topic1 IS NULL`, `length(data)=64`) per folder, marker lane `bf_state_inputs` (`:20-31`).
* `backfill_finish.sh` (**the hand-over**): reads the real hash of the last archived block from the Parquet `blocks` dataset, refuses if any `ingest` checkpoint exists, inserts `(lane 'ingest', seq=LAST, block_number=LAST, block_hash=<real hash>, fork_epoch 0)` (`backfill_finish.sh:16-25`). Live then starts at `LAST + 1` with a valid parent hash.
* `compare_backfill.sh/.sql`: compares two databases over a range (trades count+hash, balances, candles, trader stats, tokens, pools, events, rates, token_state for tokens whose life is inside the range).

### 8.6 Duplicate protection when run twice or beside live

| Case | Protection | Gap |
|---|---|---|
| Rerun of the same backfill Job | token `<table>:<salt>:<window start>` plus its own progress lane | Tokens only dedup on tables with a window (`trades` has one; `tokens`/`pools`/`token_state` rely on Replacing) |
| Rerun after deleting rows | change `ST_EVM_FOLD_BF_SALT` (`config.rs:73-76`) | by hand |
| Backfill/replay alongside live | **Operational only**: the scripts check Deployment replicas and pods named `evm-fold` (`replay_archive.sh:47-56`, `backfill_parallel.sh:37-38`). Inside the binary there is no lock, no check that another writer owns `checkpoints`, and no database-name guard | Live tokens are `trades:<start>:<epoch>`, backfill `trades:bf:<start>`: a different token for the same rows, so **overlapping ranges would double `trades` and its MVs** (INFERRED) |
| Different windows for the same range | tokens differ per window start (`bf_window`) | rerun with a different `ST_EVM_FOLD_BF_WINDOW` duplicates trades despite the lane marker only when the marker is missing |
| `ingest_log` after retry | none (table has no window) | verify scripts can then mis-compare (finding 5) |

### 8.7 One block / range / transaction into a live database, re-decode one venue

**Not supported.** There is no CLI/mode to fold a single block, a range, or one transaction into a live database. Replay requires the target range to be loaded into the raw tables and starts from `checkpoint + 1` (`replay.rs:364-368`); it would collide with the live checkpoint lane. `backfill_trades` can take `ST_EVM_FOLD_FROM/UNTIL` but `FROM` must be a multiple of 1,000,000 (`backfill.rs:286-288`) and there is no delete-then-rewrite of one venue's rows (04c section 7 "decoder bug" procedure, "new venue", "router list grows") — **not implemented**. Changing the router list requires a manual SQL correction not provided in code.

### 8.8 Hand-over checkpoint

* Parallel path: `S/backfill_finish.sh` (real hash). First live window then starts at `LAST+1`, short (4 blocks when LAST = 120,626,215).
* Sequential path: replay writes `ingest` checkpoints every replay window with hash zero (`replay.rs:436`), `fork_epoch` = checkpoint epoch; **no step writes a real hash**, and live's `check_chain` treats a zero `prev` hash as a real held hash (finding 3).

---

## 9. Pricing (`F/quotes.rs`, `F/fold.rs`)

* **No external feed.** `usd_source 'external'` and `quote_prices_1m.source 'external'` exist in the DDL and are never written. Dollar rates come only from this chain's Uniswap v3 pools (04c section 8, 04d 4.4) plus the USDG peg.
* USDG: fixed 1.0, source `peg`; `usd_per_quote_raw = 1 / 10^decimals` (`quotes.rs:266-271`); peg rows written once per closed minute (`peg_rows`, `quotes.rs:76-87`; `fold.rs:987-1001`).
* ETH/WETH: median per minute of WETH/USDG v3 pool swaps (the pool verified by `eth_call`, `fold.rs:1983-1997`, or learned from `PoolCreated`); other verified quotes (cbBTC, TAO, stocks): median per minute of their own registered v3 pool against USDG, or against WETH times the latest closed ETH rate (`observe_v3_price`, `fold.rs:2002-2031`).
* A trade in minute M is stamped with the rate of the latest closed minute before M (`rate_for`, `quotes.rs:262-314`), `usd_source = onchain`; no rate → 0 and `none`. Gaps: one `carried` row written for the minute before M (`quotes.rs:294-311`). No minimum pool depth or swap count (04j R10) — any swap counts.
* Live path produces `quote_prices_1m` rows from `RateBook.take_rows` per window (`fold.rs:1001`).
* **Backfill path:** A2 builds the same rows by feeding only quote-pool v3 swaps through the same `RateBook` (`FoldKind::Prices`), and B1 workers use `fixed` series (`RateBook::set_series`, `quotes.rs:192-197`, lookup `274-289`) that answer "latest minute before M" without writing rows.
* **Known live-vs-backfill differences:**
  1. Backfill writes no `carried` rows (doc 08 §2 A2).
  2. Live can resolve an unregistered WETH/USDG emitter by `eth_call`; backfill has no RPC (`v3_pool` caches `None` when `rpc` is `None`, `fold.rs:905-908`), so it depends on the factory's `PoolCreated` being in the registry pass.
  3. After a live restart the ETH rate used for WETH-quoted pools (`eth_usd()` reads `swap_closed`, `quotes.rs:254-259`) is not seeded, because `seed_quote` sets only `last_closed` (`quotes.rs:181-188`): WETH-quoted pools produce no rate rows until a WETH/USDG minute closes, while backfill has the full series (INFERRED).
  4. An open minute straddling a restart is lost (doc 06 §5).
  5. A2's peg range assumes the sequential replay's 10,000-block first window (`backfill.rs:453-460, 467-468`).
  6. v4 `price_raw` comes from amounts (not post-swap sqrtPrice); same in all paths.

---

## 10. Health and metrics

* `F/health.rs`: axum `GET /healthz` on `ST_EVM_FOLD_HEALTH_ADDR` (default `0.0.0.0:8792`). Body `{"checkpoint":N,"head":N,"lag":N,"halted":bool}`. 200 unless `halted` or `head - checkpoint > 600` (`HEALTH_MAX_LAG`, `config.rs:14`); no verdict before the first head or first commit (`health.rs:28-36`). Written by `health.checkpoint`/`head`/`halted` atomics in `run.rs`.
* **No Prometheus endpoint, no counters exported.** Counters (`orphans_*`, `decode_errors`) appear only in the per-window log line (`run.rs:466-496`); WebSocket counters every 60 s (`ws.rs`).
* Lag reporting: `lag_blocks = head - window_end` and `latency_ms` (wall clock minus the block time of the last block) in the per-window log; no alert rules in the repo for the fold (INFERRED: none under `K/`).
* Note the structural lag floor: rows are committed `commit_depth` (8) + up to 19 blocks behind head, i.e. up to about 2.7 s.

---

## 11. Tests (`#[test]`/`#[tokio::test]`, 116 total)

| File | Count | Covers |
|---|---|---|
| `fold.rs` | 18 | router fallback, Pons gross/price arithmetic, a whole launch+buy+transfer window, orphan curve trade writes nothing, second window no double count, restart skip of a window already held (state only), zero address/ERC-721 transfers, eviction == no eviction, real v3 pool creation and swap, v3 side/price, quote priority and stock, real v2 swap+sync, unregistered pair and Flap tax liquidation, Flap graduation main market, deltas before registration, state-from-tables == sequential state |
| `state.rs` | 17 | trade/graduation/progress arithmetic, Pons reserve accounting against real events, hourly roll, ledger figures, position guard |
| `quotes.rs` | 13 | priorities, token/quote side rule, median and carried rates, minute columns in seconds, preloaded series == running book, restart seeding |
| `headsig.rs` | 8, `select.rs` 8, `window.rs` 6, `config.rs` 6, `run.rs` 5, `replay.rs` 5, `num.rs` 5 | pure logic: head decision, selection rule, window math and token format, env parsing, `check_chain`/latency, replay parsing and readiness, number helpers |
| `fetch.rs` 4, `rows.rs` 4, `ch.rs` 4, `backfill.rs` 4, `ws.rs` 3, `health.rs` 3, `commit.rs` 2, `buildstate.rs` 2 | | block/receipt parsing, RowBinary widths, JSON helpers + SAS redaction, backfill SQL/parsing, socket state, health rule, table order, state building |

Not tested (matters): the run loop and every error/retry path; `commit_window` against a ClickHouse (or a mock) incl. partial failure; the launch/pool-event loss on retry (restart test asserts trades/state only, `fold.rs:2689-2722`); `halt()` and its Kubernetes interaction; `read_checkpoint`/`boot_fold`/`load_boot` queries; the zero-hash replay hand-over; Flap trade decoding end to end beyond graduation; Pons `LaunchSwept` layouts; v4 `Swap` and `Initialize` rows beyond the ones indirectly used; `raw_logs`/`raw_transactions`/`blocks` row content; RPC 429/bisection behaviour; DDL vs `COLUMNS` agreement beyond column counts (the 13 `COLUMNS` strings equal the DDL, checked here by script, not by a test); insert-token effectiveness on the real DDL (only T1 in `05-ft1-test-results.md`, before the finding in 4.2); memory at the full registry. No integration test against ClickHouse exists in `foldv3`.

---

## 12. Gaps against 04c / 04d / 04f / 04j / 04k

| # | Requirement (source) | Code status | Evidence |
|---|---|---|---|
| G1 | Reorg repair 6.2 steps 1-9 (04c 6.2) | not done; halt only | 5 |
| G2 | `safe`/`finalized` check twice a minute, stop on deep mismatch (04c 6.1) | not done | grep |
| G3 | Hash chain above `finalized` in memory (04c 5.4) | one hash; ring unused | `run.rs:288,468` |
| G4 | `ingest_log` guard on restart (04c 5.2) | not done | 4.3 |
| G5 | Insert token effective on every table (04c 5.2) | not on tokens, pools, token_state, quote_prices_1m, ingest_log, reorg_log | `M/` |
| G6 | `fork_epoch` raise on reorg (04c 6.2 step 2) | never raised | `run.rs:~270` |
| G7 | `reorg_log` real depth and `trades_removed` (04c 6.4) | depth fixed 1, removed 0 | `run.rs:195-233` |
| G8 | Export to Parquet, `archive_exports`, drop partition (04c 9) | not done | 2 |
| G9 | Raw only a hot tail (04c 9, 10) | live writes raw forever, no drop | 2 |
| G10 | Receipts in raw_transactions (04f columns) | off by default, defaults written | 2 |
| G11 | Versioned selection list (04c 9, O5/O6) | no version; not reconciled with archive list | 1.2 |
| G12 | Decoder version, correction procedure for decoder bug/new venue/router change (04c 7) | none | 3.3, 8.7 |
| G13 | Router list used for every venue (04k decision 3, R-ROUTERS) | Flap only; unversioned | `fold.rs:1508` |
| G14 | Cohort detectors and `cohort_members` (04k decision 1, R-COHORT) | none; flags 0 | `state.rs:499-504` |
| G15 | v4/v3 liquidity decoding and rule (R-V4LIQ, decision 8, T13) | none | doc 06 §5 |
| G16 | Price from post-swap sqrtPrice for v4 (04d 4.3) | amounts (TODO) | `fold.rs:1798-1800` |
| G17 | Early Buyers/launch decoding for all launchpads (decision 1/9) | Pons, Flap only; creator unknown for the rest | 3.8 |
| G18 | `token_meta` worker / decimals (R8) | none | 7.2 |
| G19 | `quote_assets` table content (04f) | not written | 7.2 |
| G20 | `graduation_market` stored (decision 8 point 1) | always zero | `state.rs:117` |
| G21 | Minimum depth/swap count for dollar rate (R10) | none | `quotes.rs:234-246` |
| G22 | Hot-tail disk, partition management | none | 2 |
| G23 | Redis publisher / live frames (04c 5.1 step 8) | none | doc 06 §6 |
| G24 | Per-token holder ledgers limited by time (04c 5.4 "last hour") | count bound only | `fold.rs:1053-1071` |
| G25 | Metrics and alerts (04c 6.4 measurement) | log lines only; no Prometheus | 10 |
| G26 | Memory bound of the registry | unbounded; boot builds `Vec<Value>` | 6 |
| G27 | Single-writer guarantee | operational only | 8.6 |
| G28 | `blocks.log_count` meaning consistent | differs live vs archive | 2 |
| G29 | Reorg-safe halt on Kubernetes | liveness kills the halt | finding 2 |
| G30 | Replay hand-over to live | zero hash breaks live | finding 3 |
| G31 | Lost launch/pool events after a partial commit | bug | finding 6 |

### 12.1 Code vs DDL disagreements

* **Column names and counts:** none. All 13 row types (`blocks`, `raw_transactions`, `raw_logs`, `tokens`, `pools`, `token_events`, `trades`, `balances`, `quote_prices_1m`, `checkpoints`, `ingest_log`, `reorg_log`, `token_state`) have a `COLUMNS` list identical in name and order to the DDL (script compare).
* **Enums:** `rows.rs` constants equal the DDL enum values (market_kind curve 1, portal 2, v3 3, v4 4, v2 5; usd_source none 0/peg 1/onchain 2; quote_prices source peg 1/onchain 2/carried 3; events launch 1/graduated 3/liquidity_moved 4/pool_created 5; reorg status 3). Enum values in the DDL never written by code: `curve_completed`, `tokens_locked`, `graduation_failed`, `liquidity_added`, `liquidity_removed` (token_events), `external` (usd_source, quote_prices source), `pool` launch_kind value 2.
* **Semantics:** `quote_prices_1m.minute` is `DateTime`; the code writes unix seconds at minute start (fixed 2026-11-24, `quotes.rs:67-73`); old 1970 rows may exist (doc 06 decision 13).
* **TTL:** `checkpoints` has a 30-day TTL and `ingest_log` 14 days; if the fold is stopped more than 30 days the only `ingest` row expires, and a restart would cold-start at `head - 2000` (INFERRED).
* **`blocks.hash` TTL 90 days** zeroes hashes; `read_ring` filters zero hashes (`run.rs:104`).
* **Other:** `trades.tx_from` always set from the tx; Flap `creator` zero; `token_state.liquidity_market_kind` 5 is written for v2 but enum values come from `M/` (not re-checked per value here).

### 12.2 TODO / FIXME / unimplemented / panic paths

* One TODO: `fold.rs:1798` (v4 price). Comment "later milestone": `state.rs:499`. No `unimplemented!`, `todo!`, `panic!`, `unreachable!` in `F/` (non-test). Production `unwrap`: none found; `expect` appears only in tests. Possible index panics are guarded by the length checks in `decode_log` (`fold.rs:1100-1115`). `load_boot` skips rows with unparsable fields silently (`let ... else continue`, `fold.rs:532-539, 563-573`), so a bad registry row is dropped without a log (INFERRED risk: a token missing from the registry after restart turns its trades into orphans).

---

## 13. DDL diff

`diff M/ evidence/phase4/ddl/robinhood_v1.sql` (and the copy `D/robinhood_v1.sql` is stated to be the same): the **only** difference is line 1:

* `M/`: `-- Robinhood Chain schema, version 1 (applied by k8s/testing/evm/migrate.sh). Same DDL as docs/architecture/robinhood-v3/robinhood_v1.sql.`
* design file: `-- Proposed Robinhood Chain schema, version 1. DESIGN ONLY, never executed.`

All 23 CREATE TABLE statements and 6 materialized views are byte-identical. `migrate.sh` applies `migrations/clickhouse-robinhood/*.sql` (`K/migrate.sh:233-240`).

---

## 14. Other observations (CODE unless noted)

* Pons trade `trader = recipient` is stored without router mapping; if a router is the recipient (e.g. the launch forwarder), it is the "trader" (design says Pons uses `recipient`, `04k` decision 3 table; so conformant to the table, but 04k's "any venue" rule would map routers).
* `fold.rs:1598` Flap `Progress` only handled for `FoldKind::Full`; backfill phase C reads progress from `bf_flap_progress` instead.
* `Fold` is rebooted on every window error, which reloads the full registry each time (`boot_fold` → `load_boot`); with a large registry a persistent error loops with a multi-GiB reload every ~2 s (INFERRED).
* `ch.rs` client timeout 900 s; no retry inside `Ch::insert` (retry is the whole window).
* Windows with no rows: `ingest_log` still gets 10 rows and a checkpoint every window.
* Docs vs code: doc 06 §1 step 1 lists receipts as part of the window fetch; they are off by default (§2 of the same doc says so). Doc 06 §3 says ledgers are "dropped again after about an hour idle"; code evicts by size only. Doc 06 §1 step 2 "stays alive and silent" conflicts with the liveness probe.
* The registry's `main_pool` for launchpad tokens is set only for Flap or non-launchpad tokens (`fold.rs:578`); a graduated Pons token never gets a main market, so its `liquidity_*` stays unknown permanently.
* `tokens.ver` and `pools.ver` are `block*2^20 + log_index`, so a re-folded registry row (after a decoder fix) with the same position replaces equal-`ver` rows nondeterministically unless values are identical (INFERRED; relevant to any future correction procedure).
