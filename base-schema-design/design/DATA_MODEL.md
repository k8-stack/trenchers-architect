# DATA MODEL

| Field | Value |
|---|---|
| Purpose | The things the Base (chain 8453) platform knows about, their identities, which facts may be unknown, and how this differs from the proven Robinhood model (04d) |
| Summary | Base keeps the Robinhood model (identity from the chain, three kinds of fact, one owner per fact) and changes six things: a token is created at first trade for pool tokens (R-01), a pool belongs to a venue and a factory, the trader is chosen by a four step rule with the step recorded, the USD book chains up to depth 2 or 3, history has a "not tracked" state for old tokens, and block time is 0.2 s with five blocks to a second. Seven columns are proposed (0005 to 0009 in PHYSICAL_SCHEMA_DESIGN.md) to make unknown values explicit. Two holes in the current code are named in section 8 (about 39 percent of swaps sit in two Slipstream-style factories the fold does not know; Zora quote chaining is unverified) |
| Status | COMPLETE (design; nothing measured on Base data, because no Base data exists in any database) |
| Owner session | Phase 4 schema design agent (sub-session of the main orchestrator) |
| Last updated | 2026-11-25 |
| Sources | design/REQUIREMENTS.md (Q01 to Q28, R-01 to R-32, S-01 to S-19); benchmarks/BASE_CHAIN_WORKLOAD.md; audits/*.md; open-items/OPEN_ITEMS.md; Robinhood `04d-logical-data-model.md`; `origin/feat/base-v3`: `migrations/clickhouse-base/0001..0004`, `foldv3/{chain,select,base_venues,base_launch,aerodrome,base_routers,quotes}.rs`, `read_v3.rs` |
| Open questions | Section 9 |
| Next actions | Orchestrator accepts or edits section 9; fold owners implement the flags in section 5; phase 5 applies 0005 to 0009 before the first apply of `base` |

Labels: MEASURED (counted from chain data, by BASE_CHAIN_WORKLOAD.md or by a Robinhood run), ESTIMATE (reasoned, formula shown), CODE (read in `origin/feat/base-v3`).

## 1. The answer

1. **Same model as Robinhood, nine entities plus two.** Block, transaction, log, token, pool (Robinhood called it market), quote asset, trade, lifecycle event, holder balance, plus two Base needs: the USD minute book as a first-class entity, and the venue (a pool's factory).
2. **Identity comes from the chain. No surrogate keys.** Block is its number. A log is `(block_number, log_index)`. A trade is the swap log that made it, so `(block_number, log_index)`. A token, wallet or factory is a 20-byte address. A pool is 32 bytes: the v4 pool id, or a v2, v3, Aerodrome or Slipstream pool address left-padded with zeros (CODE: `holders_sql` takes the pool address from bytes 13 to 32 of `pool_id`).
3. **Unknown is a flag, never a zero** (R-15). Section 5 lists 22 fields, what carries the flag today, and what is missing.
4. **Differences from Robinhood 04d: 13** (section 7). The biggest: the trader rule, pools of three kinds across many venues, no curve for most launchpads, and the USD book.
5. **Nothing here changes the key of any table.** All proposed changes are added columns.

## 2. Entities and identities

```
 Block 1--n Transaction 1--n Log
                              | decoded into (0 or 1 of)
     +-----------+------------+-----------+-------------+
     v           v            v           v             v
 Launch      Pool created   Trade     Lifecycle     Transfer
  |             |             |        event          |
  v             v             |                       v
 Token 1--n Pool (venue, factory)         Holder balance (token, holder)
  |  \          \__ n--1 Quote asset 1--n Minute price (USD book)
  |   +-- 1 Token state (running)   +-- 1 Token meta (RPC)
  +-- Cohort members (token, cohort, wallet)
 Trade --> Bars (token, quote, bucket) and Trader totals (token, trader, quote)
```

| Entity | Identity | Kind | Table today | Base specific rule |
|---|---|---|---|---|
| Block | `number` (hash in `blocks.hash` and in `checkpoints.block_hash`) | Event, final after the commit depth | `blocks` | Timestamps have 1 s resolution, so about 5 blocks share one `block_time` (MEASURED, workload section 8). Ordering inside a second is always `(block_number, log_index)`, never time. Regime change at block 53,556,127 (2026-11-05 18:00:01 UTC): 2 s blocks before, 0.2 s after (MEASURED) |
| Transaction | `(block_number, tx_index)`; `tx_hash` | Event | `raw_transactions` (hot tail) | Type 0x7e deposit transactions (2 a block, 9 percent of rows, MEASURED) never enter the trade or trader path. EIP-7702 type 0x4 (0.3 percent) has `to` = an EOA with 23 bytes of code |
| Log | `(block_number, log_index)`; `log_index` is block-wide | Event | `raw_logs` (hot tail) | Max 872 logs in a block seen (MEASURED), so `UInt32` is ample |
| Token | 20-byte address | Identity immutable, state changes | `tokens`, `token_meta`, `token_state` | Row at launch event (launchpad tokens) or at first trade against a verified quote (pool tokens, R-01). Never at pool creation alone. Never for a verified quote asset that is not a project token (R-18) |
| Pool | `pool_id` 32 bytes | Immutable | `pools`, `pools_by_token` | Kinds v2, v3, v4. Venue slug from the pool's factory, not from the swap topic (MEASURED: the v3 `Swap` topic is shared by Uniswap v3, Slipstream and forks). The factory address is stored (proposed 0006) so a venue can be relabelled without a re-decode |
| Venue id | `pools.venue` slug, plus `pools.factory` | Derived from factory | column on `pools`, `trades` | `uniswap-v2`, `uniswap-v3`, `uniswap-v4`, `aerodrome-v2`, `aerodrome-slipstream` exist in code. A Slipstream-style factory not yet identified needs a stable slug (proposal: `unidentified-v3-<first 4 factory bytes in hex>`), never an empty string |
| Quote asset | address (zero = native ETH) | Operator list, versioned seed | `quote_assets` | 11 assets seeded by 0003 (version 2, CODE): ETH, USDC, WETH, USDbC, DAI, USDT, cbBTC, AERO, ZORA, DEGEN, VIRTUAL; R-17 allows more when an asset carries 1 percent of quote volume. Class, `quote_priority`, `usd_method` per asset |
| Trade | `(block_number, log_index)` of the swap log | Immutable | `trades` | One row per swap log that has a verified quote side. A swap with no verified side is not a trade: it stays in raw and is counted by reason (B-IDX-12 said the cursor moved silently) |
| Trader | 20-byte address, with `trader_step` | Immutable per rule version | `trades.trader`, `tx_from` | Section 4 |
| USD minute book | `(quote_token, minute)` | Derived from pool swaps, deterministic | `quote_prices_1m` | Section 6 |
| Holder balance | `(token, holder)`, sum of signed deltas | State | `balances` | Only registered tokens, never the six pure quote assets (R-22, CODE `BASE_PURE_QUOTES`) |
| Holder | derived: balance above zero, minus custody | Derived | read of `balances` | Custody list is chain-wide (`chain_custodians`) plus the token's curve, hooks and v2/v3 pool addresses. Base adds lockers and launchpad custody contracts (B-P12-02, open) |
| Cohort member | `(token, cohort, wallet)` with detector and version | State, replaceable | `cohort_members` | Window 10 blocks = 2 s for snipers (CODE) |
| Launch | `tokens` row + `token_events` kind `launch` | Immutable | both | Per-pool launch proof (`base_launch.rs`) names the launchpad. Flaunch and Virtuals not decoded yet (B-P04-02) |
| Lifecycle event | `(block_number, log_index)` | Immutable | `token_events` | Only four kinds are written: launch, graduated, liquidity moved, pool created (CODE `rows.rs` EV_*). Mint, Burn and `ModifyLiquidity` are not stored as rows, which keeps the table at about 4,000 a day (ESTIMATE from 3,068 pools + 1,988 launches a day, MEASURED) |

## 3. Three kinds of fact (unchanged from Robinhood)

| Kind | Source | Replayable from archive alone | Tables |
|---|---|---|---|
| Event | Decoded log | Yes | `trades`, `token_events`, `tokens`, `pools`, `blocks`, raw tail |
| State | Fold over events in order | Yes | `token_state`, `balances`, `cohort_members`, `quote_prices_1m` |
| Enrichment | RPC `eth_call` and HTTP | No | `token_meta` |

Base adds one rule: **a derived column that depends on a list or a rule version** (router list, trader rule, selection, decoder) is recomputable from stored columns plus the version in `ingest_log` (`selection_version`, `decoder_version`, `router_list_version`; the Base trader rule version is stored in `router_list_version`, CODE `chain.rs`). The version is per window, not per row. `trader_step` (proposed 0005) is per row because it says how strong the answer is.

## 4. Trader rule (R-12, R-13)

CODE (`base_routers.rs`, version 1): four steps, in order.

| Step | Source of `trader` | `trader_step` (proposed) | Strength |
|---|---|---|---|
| 1 | The venue's named beneficiary, unless it is on `BASE_ROUTERS` | `beneficiary` | Strong when the recipient is a person |
| 2 | The one party of the token's `Transfer` logs in the same transaction that is not a router, pool or zero address (recipient on a buy, sender on a sell) | `transfer` | Strong |
| 3 | `tx.to` is an ERC-4337 EntryPoint: the `sender` of the `UserOperationEvent` | `userop` | Strong (5.2 percent of swaps, MEASURED) |
| 4 | `tx.from` | `tx_from` | Weak: can be a bundler, bot or relayer |

Why it must be recorded per row: MEASURED on 4,042 swaps, a hand list of 18 routers explains only 19 percent of swaps, 50 percent have the recipient equal to `tx.to`, and 76 percent go through unlisted contracts (workload section 7). Step 4 will be common. With `trader_step` the share of weak answers is one `GROUP BY`, the cohort and top-trader reads can say "weak", and a rule change can be validated step by step on replay. `tx_from` stays on the row so any new rule is a recomputation, not a re-decode.

Rule for the product: a trader with `trader_step = tx_from` is shown, not hidden, and the figure "traders" is labelled as address count. Never store a bundler found by step 3 as the trader (R-12).

## 5. Unknown versus zero, per field (R-15)

"OK" means the current `0001` to `0004` schema already carries it. "GAP" means a column is proposed. Representation: NULL, a `_known` flag, or a documented sentinel.

| # | Field | Where | Representation | Status |
|---|---|---|---|---|
| 1 | `usd_per_quote_raw` (trade USD rate) | `trades` | `Nullable(Float64)`, NULL when `usd_source = 'none'` | OK (0004) |
| 2 | USD bars (open, close, volume in USD) | `candles_1m`, `candles_1h` | 0004 turns NULL into 0 inside the views; an all-unpriced bar returns `open_usd = 0` (the argMin sentinel value is `price * 0`). A zero is read as a price | GAP: `usd_trades` count per bar (0008) so the API returns null when it is 0 |
| 3 | `volume_usd`, 24 h USD volume | `token_state`, `token_board` | Float64 sum, unpriced trades add 0 | GAP: `unpriced_trades` (0007) |
| 4 | Decimals | `token_meta` | `decimals_known` | OK |
| 5 | Supply, market cap | `token_meta.supply_known`; `token_state.supply_raw` + `ledger_ok` | flags | OK |
| 6 | Liquidity | `token_state.liquidity_known` | flag, claimed per kind only when validated (R-06) | OK |
| 7 | Hook fee and tax (`fee_raw`, `tax_raw`) | `trades` | `fee_known` | OK. Rule for decoders: `fee_known = 1` only when the venue fee AND the hook cut of that hook family are accounted (R-14); otherwise 0 |
| 8 | L1 fee | `raw_transactions.l1_fee_wei` | `l1_fee_known` | OK. The Postgres side (`evm_orders.l1_fee_wei NOT NULL DEFAULT 0`, B-TRD-05) is outside this schema |
| 9 | Creator | `tokens.creator` | Zero address means unknown (a contract creation or EOA can never be the zero address). `tokens_by_creator_mv` already drops zero | OK, with a decoder rule: when the event names a zap, factory or router, write zero (Flaunch writes the zap, B-P13-03) |
| 10 | Trader strength | `trades` | none | GAP: `trader_step` (0005) |
| 11 | Sniper, bundler, insider | `token_state.*_known`, `cohort_members` | flags | OK |
| 12 | Launch block for pool tokens | `tokens.launch_block` | by convention `launch_kind = 'first_pool'` or `'listed'` means first-trade block (B-P04-03) | GAP: the board has no `launchpad`-independent way to exclude them from the New stage: `launch_known` on state and board (0007) |
| 13 | Trades history of an old token (before the history cutoff) | `token_state` | none | GAP: `trades_history_known` (0007). Early buyers, first-buy price and "since launch" figures are withheld when 0 |
| 14 | Balances and holders of an old token | `token_state` | `ledger_ok` conflates "not tracked" with "broken ledger" (`COHORT_REASON_NOT_RECORDED`) | GAP: `balances_known` (0007) |
| 15 | Progress of a curve | `token_state.progress_bps` | `NO_PROGRESS = 65535` is the stated "no curve" value (CODE `state.rs`) | OK. Documented as a value, not a zero |
| 16 | Pool fee of Aerodrome v2 and Slipstream | `pools.fee` | written as 0 because `PoolCreated` does not state it (CODE `aerodrome.rs`) | GAP in meaning: 0 means unknown here, but `fee = 0` is a real v4 fee. Use `venue` to tell; document. Proposed `stable` flag only (0006) |
| 17 | Pool state at a time | none | none | Not modelled in v1 (Robinhood P8). Optional `pool_state` (0011) only if R-30 ranking by liquidity is kept |
| 18 | USD minute with no price | `quote_prices_1m` | an absent row is unknown; a stale row older than 15 minutes is unknown (R-20, `RATES_SQL` window) | OK. A depegged stable is also an absent row |
| 19 | USD price chained through another quote | `quote_prices_1m` | `source` enum has `peg, onchain, carried, external` | GAP: `hops` and `via` (0009). A depth 2 price must say so |
| 20 | 24 h volume when the quote is unpriced | state | follows rows 2 and 3 | via `unpriced_trades` |
| 21 | Holders figure before the fold has walked the token | `token_state.holders` | `ledger_ok = 0` | via row 14 |
| 22 | `token_meta` not yet enriched | `token_meta.enrich_state` | enum (`retry`, `gave_up`) | OK. Search finds only enriched tokens (statement S1 reads `token_meta`) |

## 6. USD minute book (R-17 to R-20, CODE `quotes.rs`)

| Item | Rule |
|---|---|
| Key | `(quote_token, minute)`, one row per priced quote per closed minute |
| Sources (`source` enum) | `peg` (USDC, USDbC, DAI, USDT while the peg check holds), `onchain` (median of the busiest pools, per minute), `carried` (previous rate, marked), `external` (only when no on-chain rate; a replay cannot reproduce it) |
| Trade rate | The previous closed minute's rate for that quote, fixed when the trade is written (04d 4.4). So dollar sums never change afterwards |
| Staleness | 15 minutes by default, in seconds, not blocks (R-20) |
| ETH | median over the three busiest WETH/USDC pools (CODE `BASE_USD_POOLS`) |
| Other quotes | cbBTC, AERO, ZORA, DEGEN, VIRTUAL: one hop through the deepest pool against WETH or USDC |
| Depth 2 or 3 | Allowed only when the intermediate quote has its own stored price for that minute. Needed for Zora content coins if they are quoted in creator coins (UNVERIFIED, question 3 of REQUIREMENTS) |
| Unknown | No row. Never a guessed rate. Dollar figures are null |

Cost of a wrong rate: a depth 2 chain makes the content coin's USD depend on two thin pools. `hops` and `via` (0009) let the product label such prices and let a replay compare them.

## 7. What differs from Robinhood 04d, and why

| # | Topic | Robinhood 04d | Base | Why |
|---|---|---|---|---|
| 1 | Token creation | A launch event, or the first pool with a verified quote | Launch event, or the first TRADE against a verified quote (R-01) | 3,068 new pools a day (MEASURED) and most never trade; a row per pool would put about 1.1 M rows a year of dead tokens in search and state (ESTIMATE) |
| 2 | Pools | v4 only, one venue family | v2, v3, v4 across Uniswap, Aerodrome (v2 and Slipstream) and unidentified Slipstream-style factories (47 percent of swaps, MEASURED); factory stored | The v3 swap topic does not identify the venue |
| 3 | Curves | Pons and Flap curves, progress, "graduated" | Most launchpads (Zora, Clanker, Flaunch, Doppler after launch) start inside a v4 pool, so "graduated" is meaningless; `NO_PROGRESS` is the common case | R-02: stages New, Graduating, Active |
| 4 | Trader | Beneficiary, else `tx_from` | Four steps with the step recorded | Section 4 |
| 5 | Quote assets | 58 (ETH, WETH, USDG, cbBTC, TAO, 53 stocks) | 11 seeded, 12 or more wanted; project tokens (AERO, ZORA, DEGEN, VIRTUAL) are both quote and token | R-17, R-18 |
| 6 | USD anchor | USDG peg (an on-chain pool stable) | USDC and other issuer stables as pegs with a depeg check; ETH from the busiest WETH/USDC pools; depth up to 3 for Zora | R-19 |
| 7 | Holders scope | Every Transfer | Transfers of registered tokens only, never WETH, USDC, USDbC, DAI, USDT, cbBTC | Transfers are 30.1 percent of all logs (11.25 M a day, MEASURED); registered-token Transfers are an upper bound of about 5 M a day (B-P12-04) |
| 8 | Block time | 0.1 s | 0.2 s, about 5 blocks per timestamp second; regime change on 2026-11-05 | Windows and staleness are written in seconds |
| 9 | Deposit transactions | not seen | Type 0x7e, 2 a block, excluded from trade and trader paths | MEASURED |
| 10 | Hook fees | Not a concern | `fee_known = 0` until the hook family is accounted (Clanker v5, o1 tax hooks, Doppler, Zora fee hooks) | R-14 |
| 11 | L1 fee | none | `raw_transactions.l1_fee_wei` + `l1_fee_known`; 0.1 percent of fee now (MEASURED) | R-15 |
| 12 | Old tokens | Chain was new, history complete | History cutoff, "not tracked" for older tokens (R-08) | Flags 13 and 14 in section 5 |
| 13 | Creator | Named by the launch event | Often a zap, factory or Airlock; zero address = unknown | B-P13-03 |

## 8. Holes found while writing this model (not fixed by schema)

| # | Hole | Evidence | Effect | Owner |
|---|---|---|---|---|
| H1 | Two Slipstream-style factories (`0x9cb22058...` 30.2 percent, `0xf8f2eb49...` 9.0 percent of swaps, MEASURED sample) are not in `aerodrome.rs`, which knows only `0x5e7bb104...` and the v2 factory | workload section 6.2; CODE `aerodrome.rs` | The fold decodes a swap only for pools a known factory created. About 39 percent of swaps (about 0.7 M of 1.77 M a day, ESTIMATE) would produce no trade | Decoder task (workload Q2) |
| H2 | Zora: if content coins are quoted against creator coins, a pool has no verified quote side and no trade is written | REQUIREMENTS R-19 note, UNVERIFIED | Zora coins (521 launches a day, MEASURED) could have a page and no trades | Fixture check, question 2 below |
| H3 | R-07 says block 19M is "about Feb 2024". Arithmetic from the workload facts (2 s blocks from genesis, block 1.96 M on 2023-07-30, switch at 53,556,127 on 2026-11-05) puts block 19,000,000 near 2024-08-27 (ESTIMATE) | workload section 10 | The cutoff date in R-07 is about 6 months off. Express the cutoff as a timestamp and map it by measurement (S-17), as R-07 itself says | Orchestrator |
| H4 | Doppler `Create` is on `0x660eaaed...`, not on the module constant | workload finding 6 | Reading the module constant finds no Base launches | Decoder task |

## 9. Open questions

| # | Question | Needed for |
|---|---|---|
| 1 | Accept `trader_step` as a stored column (0005), or keep only the per-window rule version? Recommendation: store it, cost about 0.3 byte a row (ESTIMATE) | R-12, cohorts |
| 2 | Zora quote chain: which asset is the quote of a content coin pool, and does a creator coin need a `quote_assets` row? | H2, R-19 |
| 3 | Slug for an unidentified factory: proposal `unidentified-v3-<8 hex>` | Venue id |
| 4 | Is `launch_known` needed on the board, or is "pool tokens never in New" done by `launchpad != ''`? Recommendation: add the flag; a launchpad name is not proof of a known launch | R-04 |
| 5 | Distinct traders in 24 h cannot be kept in state cheaply. The Active stage floor (R-02) is proposed as trades and USD volume in 24 h only | R-02 |

## 10. What the model deliberately does not contain (same as Robinhood unless noted)

| Not modelled | Reason |
|---|---|
| A stored transfer row | No reader; the balance is the fact |
| A wallet entity or page | Robinhood P2 |
| Pool state over time | Robinhood P8; optional `pool_state` is a single current row, only if R-30 needs it |
| Swaps with no verified quote side | Stay in raw; counted by reason |
| Swaps of ERC-20 that are not eligible tokens | R-01 |
| User orders and positions | Postgres, shared and chain-scoped (R-28) |
