# BNB Chain logical data model (phase 4a)

**Purpose.** Define every entity, its identity, its units and every term that could be read two ways (trader, price, amount, dollar value, holder, liquidity, graduated), for BNB Chain (56), so that one stored value means one thing. This is the input of `PHYSICAL_SCHEMA_DESIGN.md`.

**Summary.** The Robinhood model (04d) transfers almost unchanged: raw amounts, one trader rule, dollars fixed on the trade, unknown as a flag. BNB adds four things: milliseconds in block time, more than one pool per token and several swap shapes (v2, v3 with protocol fees, v4 and Infinity singletons), tax tokens whose transfers do not conserve supply, and multi-hop swaps whose named beneficiary is another pool.

**Status.** COMPLETE. Venue rows marked UNVERIFIED must be checked against a real market by task B03 before a venue is called supported (L31).

**Owner session.** bnb-schema phase 3+4 design agent.

**Last updated.** 2026-11-25.

**Sources.** `design/REQUIREMENTS.md`; Robinhood `04d-logical-data-model.md`, `04c`, playbook sections 6.5 to 6.8 and 9.5; `benchmarks/CHAIN_CENSUS.md` (topic0 names and shares); `audits/INDEXER_CORRECTNESS_AUDIT.md` (IDX-05, IDX-06, IDX-19); code `foldv3/chains/bnb_quotes.rs`, `bnb_routers.rs`, `migrations/clickhouse-bnb/0002_bnb_quote_seed.sql` on `origin/feat/bnb-v3`.

**Open questions.** (1) Reserve rules for Pancake v3, Infinity and four.meme (UNVERIFIED). (2) Fee-on-transfer share of tokens (needed for `ledger_ok`). (3) Whether Flap and four.meme report tax in the event. See section 8.

**Next actions.** B03 decoders: validate one real market per venue and fill the UNVERIFIED cells. B04: apply `SCHEMA_CHANGES_FOR_B04.md`.

Labels: MEASURED, ESTIMATE, CODE, DOC as in `REQUIREMENTS.md`. UNVERIFIED = from the public ABI or general knowledge, not yet read from a real BNB log by this program.

---

## 1. The answer in short

1. **Seven kinds of facts, three owners.** Events (decoded logs, immutable), state (the fold over events, with its position), enrichment (RPC answers that depend on when they were asked). Every fact has one table that owns it; copies are views filled by the same insert (L3).
2. **A trade is one swap log seen from the non-quote side.** Its identity is `(token, block_number, log_index)`. The swap's own identity is `(block_number, log_index)`, unique on the chain.
3. **Amounts are raw 256-bit integers; prices are `Float64` per raw unit; decimals are applied once, at the API.** A trade is complete the moment it is decoded.
4. **Dollars are fixed on the trade at write time** from the previous closed minute's rate of the quote asset. No rate means 0 with `usd_source = 'none'`, never a guess.
5. **Time is the header's seconds, plus a millisecond part when the chain provides it.** Order inside a second is `(block_number, log_index)`.
6. **Every "I do not know" has a flag.** No `Nullable` column.

---

## 2. Entities

| Entity | What it is | Identity | Table | Kind | Owner (writer) |
|---|---|---|---|---|---|
| Block | One block header | `number` | `blocks` | event | fold |
| Transaction | A transaction that holds a kept log (not every transaction) | `(block_number, tx_index)` | `raw_transactions` | event (raw) | fold |
| Log | A log the decoders select (not every log) | `(block_number, log_index)` | `raw_logs` | event (raw) | fold |
| Token | A page-eligible asset | `token` (20 bytes) | `tokens` | event (registry) | fold |
| Token metadata | Name, symbol, decimals, supply, image, curve reserves, retry state | `token`, newest `ver` | `token_meta` | enrichment | enrichment worker only |
| Pool or market | A v2 pair, v3 pool, v4 or Infinity pool, curve | `pool_id` (32 bytes; pool address in the last 20 bytes for v2 and v3) | `pools` | event (registry) | fold |
| Quote asset | A verified asset a token is priced in | `address` | `quote_assets` | configuration | seed file |
| Trade | A swap from the non-quote side | `(token, block_number, log_index)` | `trades` | event | fold |
| Token event | Launch, curve completed, graduated, pool created, liquidity added or removed | `(token, block_number, log_index)` | `token_events` | event | fold |
| Quote rate | USD per unit of a quote asset for one minute | `(quote_token, minute)` | `quote_prices_1m` | event (derived from pool swaps) | fold |
| Balance | Signed change of one holder's balance of one token | `(token, holder)`, summed | `balances` | state (sums) | fold |
| Bar | OHLC and volume for a token, quote asset and minute or hour | `(token, quote_token, bucket)` | `candles_1m`, `candles_1h` | view of `trades` | view |
| Trader total | Lifetime sums of one trader in one token and quote asset | `(token, trader, quote_token)` | `token_trader_stats` | view of `trades` | view |
| Token state | Current figures of a token, with the position they are valid for | `token`, newest `version` | `token_state` | state | fold |
| Board row | Copy of state for the active set | `token`, newest `version` | `token_board` | view of `token_state` | view |
| Cohort member | A wallet judged sniper, bundler or insider of a token | `(token, cohort, wallet)`, newest `ver` | `cohort_members` | state | fold |
| Checkpoint, window log, reorg, correction | Control rows | see `PHYSICAL_SCHEMA_DESIGN.md` section 3.6 | control tables | control | fold |

Three facts that look like one: the chain facts of a token (`tokens`, immutable), its RPC facts (`token_meta`, rewritten as answers arrive), and its running figures (`token_state`). Three owners, three tables (04c).

---

## 3. Identity and uniqueness

| Rule | Why |
|---|---|
| `log_index` is the index of the log in the block, not in the transaction (EVM receipts) | `(block_number, log_index)` is then unique on the chain; with 581 logs per block (MEASURED mean) it stays far below 2^20 = 1,048,576, the packing used by the bar views (`block_number * 1048576 + log_index`); the gas limit of about 80 M caps a block at about 213 k logs |
| A trade row exists once per `(token, block_number, log_index)` | A swap between two non-quote tokens priced through a verified quote could in principle yield two rows; D-S4 stores neither unless one side is a verified quote, so each swap yields at most one row |
| A pool address emits only its own swaps; singleton managers (Uniswap v4, Infinity CL and Bin) emit for many pools and name the pool in the event | `market` (32 bytes) is the pool id for singletons and the pool address, zero-padded on the left, for v2 and v3 |
| Rows are never updated. State rows are replaced by a higher `version` | Idempotent retry (L4, L5) |
| A reorganisation replaces rows of a block range under a new `fork_epoch` | The insert token carries the epoch, so the rewrite is not dropped as a duplicate |

---

## 4. Definitions

### 4.1 Trader

| Term | Definition |
|---|---|
| `trader` | The wallet the venue names as beneficiary (v2 `to`, v3 and Pancake v3 `recipient`, four.meme and Flap event trader field), **unless** that address is a known router (list version 1, 13 addresses) **or a pool, pair or manager of the registry** (a multi-hop swap names the next pair as `to`), then `tx_from` |
| `tx_from` | Always the transaction sender |
| Product reads | `trader` only |
| Known gap | A relayer or bundler that sends the transaction when the venue names no beneficiary (v4 and Infinity name only the caller); `trader` is then the sender, which may be the relayer. Better attribution needs the token's transfers inside the transaction and is a detector matter, not a schema matter |

The "or a pool" clause is new against Robinhood. It is a requirement on the decoder, not a column. Its effect is UNMEASURED (share of multi-hop swaps unknown).

### 4.2 Amounts, price, fee, tax

| Term | Definition |
|---|---|
| `token_amount_raw`, `quote_amount_raw` | Raw integer units of the token and of the quote asset, **gross**: before the venue's fee and before any tax. `UInt256` |
| `fee_raw` | The venue's fee in raw quote units. Meaningful only when `fee_known = 1` |
| `tax_raw` | The creator or snipe tax in raw quote units (launchpad curves). Meaningful only when `fee_known = 1` |
| Fee-on-transfer (tax) tokens on pools | The tax is taken inside the token's `transfer`, so the pool swap shows the net amount and the tax does not appear in the swap log. It is not recorded in `tax_raw`; the token is flagged by `ledger_ok = 0` when its transfers do not conserve supply (IDX-19). `fee_known = 0` means "the split is not reported" |
| `price_raw` | `Float64`, raw quote units per raw token unit, **after** fee and tax (so a 97 percent snipe tax does not draw a spike). Display price = `price_raw * 10^(token_decimals - quote_decimals)` |
| Decimals | Not on the row. Applied at the API from `token_meta` and `quote_assets`. BSC USDT, USDC, BUSD, FDUSD and USD1 have **18** decimals (MEASURED on chain), not 6 |

### 4.3 Dollar value

| Term | Definition |
|---|---|
| `quote_prices_1m` | One row per verified quote asset per closed minute: `usd_per_unit` and `source` (`peg`, `onchain`, `carried`, `external`) |
| BNB and WBNB | `onchain`: the median of pool mid prices of the anchor WBNB/stable pool in that minute; a minute with no swap carries the previous rate and is marked `carried` |
| USDT, USDC, BUSD, FDUSD, USD1 | `peg` = 1.00 per unit |
| Depeg guard | A `peg` asset whose on-chain median over a closed minute differs from 1.00 by more than 2 percent is written as `onchain` with the measured value (requirement; the depeg of FDUSD in 2025 shows it can happen; ESTIMATE of the threshold) |
| `trades.usd_per_quote_raw` | The **previous closed minute's** rate for that trade's quote asset, fixed at write. 0 with `usd_source = 'none'` means no rate |
| One hop | A quote that is itself a traded token takes that token's last USD price per raw unit (FIX7). Never stored as a rate; never two hops |
| Dollar volume | Sum of `quote_amount_raw * usd_per_quote_raw` over rows with a rate; rows without a rate are not counted as 0 dollars, they are counted in `trades` and left out of the dollar sum |

### 4.3a Price-eligible trades (B23, RUN-15)

| Term | Definition |
|---|---|
| Price-eligible trade (`trades.price_eligible = 1`) | A trade in the token's **primary market** (its launchpad curve or portal; its graduation market; or, for a token born from its own first pool and not discovered later, that first pool), **or** a trade in the pool whose liquidity the fold tracks (`token_state.liquidity_market`) with `liquidity_known = 1` and a quote side worth at least the profile floor (`ChainProfile::price_floor_usd`, BNB **USD 10,000**) at the trade's `usd_per_quote_raw`. Decided by the fold at write (`TokenState::price_eligible`) |
| Not eligible | Every other trade: another pool, liquidity unknown (unknown is neither zero nor large, so a v3 or v4 pool, whose liquidity is not claimed, is never eligible unless it is the primary market), a pool below the floor, or no dollar rate |
| What eligibility gates | `token_state.last_price_raw`, `ath_price_raw`, `ath_price_usd_raw` (and so the header price and high), the candles' open, high, low and close (quote and dollar), the sub-minute bars read from `trades`, and the B16 last-trade fallback (LP1). It does **not** gate storage, trade counts or volume: every trade is stored and counted |
| A bar with no eligible trade | Its prices read 0 (high, open, close) or `inf` (low) and the read leaves the bar out; it is never drawn at 0 |
| Robinhood | No floor (`price_floor_usd = None`): every trade is eligible, behaviour unchanged, no column |
| Why | MEASURED on ft-1 2026-11-26: BTCB `high_price_usd` $468,331 (7.7x its price) from one trade in the thin v3-fork pool `0xfda4ef2829c5ad5e8434afdbe478841d289b14a5` at block 135861114 |
| Repair of rows written before 0007 | Nothing is rewritten. Old `trades` rows read `price_eligible = 1` (the DEFAULT) and old candle and state rows keep their figures. The repair is the rebuild from the archive (`04-rebuild-from-raw.md`): the refold writes the flag on every trade and the state and candles follow. The state rebuild (`buildstate`, also the correction path) reads an ineligible trade's price as 0, so a token corrected or rebuilt after its new trades were written gets its ATH from eligible trades only. To list tokens whose stored high is above every eligible trade (after a refold, or for new trades): `SELECT s.token FROM bnb.token_state AS s FINAL INNER JOIN (SELECT token, max(price_raw) AS m FROM bnb.trades WHERE price_eligible = 1 GROUP BY token) AS e ON e.token = s.token WHERE s.ath_price_raw > e.m * 1.000001` |

### 4.4 Holder, liquidity, supply, stage

| Term | Definition |
|---|---|
| Holder | A wallet with `sum(delta_raw) > 0` in `balances` for the token, **minus** custodians: the token's curve, the hooks of its pools, its v2 and v3 pool contracts (last 20 bytes of `pool_id`), and the chain-wide custodians (Uniswap v4 `PoolManager`, Pancake Infinity managers, the Flap portal). The zero address is never a holder |
| `holders`, `top10_raw`, creator share | Computed by the fold from the same exclusion list; withheld (`ledger_ok = 0`) for a token whose transfers do not conserve supply |
| Liquidity | Two-sided, in the quote asset: v2 from `Sync` reserves; v3, v4 and Infinity from in-range liquidity `L` and `sqrtPriceX96` (virtual reserves `floor(L*2^96/sqrtP)` and `floor(L*sqrtP/2^96)`); a curve from its reserve rule including virtual reserves. `liquidity_known = 1` only when the rule is implemented, validated on one real market of that kind, and every event since the market began was folded |
| Supply | The ledger's (minted minus burned) when the fold saw the mint, else the contract's answer in `token_meta`, else unknown |
| Market cap | Price times supply, computed at the API; unknown when either is unknown |
| Launch | The first launch event of a launchpad, or the first pool against a verified quote (`first_pool`); its position is `(launch_block, launch_log_index)` |
| Graduated | A launchpad curve finished and the token moved to a pool: stored as an event (`graduated`) with block and market, and as `graduated`, `graduated_block`, `graduation_market` in state. The Robinhood bug (block never written, F9) must not repeat |
| Stage | `migrated` if graduated; `about` if `progress_bps` is between 5000 and 10000; else `new`. A token with no curve has no progress: `progress_bps = 0` and it can only be `new` or `migrated` |
| Active | A token whose `last_activity_time` is inside its stage's board window (24 h for new, 7 d otherwise) |
| 24 h volume | The current hour so far plus the 23 hours before it, from `vol_usd_hourly` and `vol_hour` of the state row |

---

## 5. Value ranges (so each column is no wider than it needs)

| Column kind | Range | Chosen type | Evidence |
|---|---|---|---|
| Token and quote amounts | BEP-20 supplies of 1e9 tokens at 18 decimals are 1e27 (90 bits); airdrop tokens with supplies above 2^128 (3.4e38) exist on BSC (UNVERIFIED count) | `UInt256` | A rejected amount loses the trade (Robinhood F14); compression removes the zero high bytes |
| Balance change | signed, the same range | `Int256` summed by the engine | 04d, T7 |
| Block number | 135.7 M today; 192 k a day | `UInt64` with `Delta` codec | MEASURED |
| `log_index`, `tx_index` | under 2^20 and under 65,536 | `UInt32`; `tx_count UInt16` | 482 transactions in the largest Robinhood block; BNB mean 86.9 per block MEASURED |
| Time | Unix seconds | `DateTime` (second); never `DateTime64` | The header's `timestamp` has seconds; milliseconds are one extra `UInt16` on `blocks` (D-S13) |
| Price | 1e-30 to 1e30 raw per raw (decimals differ) | `Float64` | about 15 significant digits |
| Fee and tax percent | 0 to 100 percent | read as `fee_raw / quote_amount_raw` | the percentage is derived at read |
| Counters | up to 2^64 | `UInt64`, narrower for counts that cannot exceed 2^32 (`holders`, cohort counts) | |
| Pool fee tier | 100, 500, 2500, 10000 (and Infinity dynamic fees) | `UInt32` | |

---

## 6. What each venue gives the model

Rows marked UNVERIFIED come from the public contract interfaces and must be checked against a real BNB log before the venue is called supported.

| Venue | Swap event (topic0 identified by the census where noted) | Market | `market_kind` | Named beneficiary | Price | Fee or tax | Liquidity rule |
|---|---|---|---|---|---|---|---|
| PancakeSwap v3 | 9 arguments: amounts, `sqrtPriceX96`, `liquidity`, `tick`, protocol fees; topic0 `0x19b47279...` (MEASURED name via census) | pool address | `v3` | `recipient` | from `sqrtPriceX96` after the swap | pool fee tier from `pools.fee`; swap log shows amounts including fee (UNVERIFIED) | `L` and `sqrtP` (migration 0008 columns); NOT validated, `liquidity_known = 0` |
| Uniswap v3 and forks | 7 arguments; the Uniswap topic0 (MEASURED name) | pool address | `v3` | `recipient` | same | same | same |
| v2 and forks (Pancake, Biswap, Ape) | `Swap(sender, amount0In, amount1In, amount0Out, amount1Out, to)`; topic0 `0xd78ad95f...` (MEASURED name) | pair address | `v2` | `to` (may be a router or the next pair) | `reserve1 / reserve0` ratio of the swap amounts after the pair's 0.25 percent fee | fee in the amounts (0.25 percent on Pancake, UNVERIFIED per fork) | `Sync(reserve0, reserve1)` after each swap: exact; first rule to validate |
| PancakeSwap Infinity CL | singleton `CLPoolManager` emits `Swap` with the pool id; topic0 from the census (0x04206ad2...) | pool id | `infinity_cl` | caller only: `tx_from` | `sqrtPriceX96` | dynamic fee in the event (UNVERIFIED) | as v3, custodian is the manager |
| PancakeSwap Infinity Bin | bin-pool `Swap` (topic0 `0x3e8aae37...`, 1 k events a day) | pool id | `infinity_bin` | caller only | bin price | UNVERIFIED | not implemented; unknown |
| Uniswap v4 | `PoolManager` `Swap` with the pool id | pool id | `v4` | caller only | `sqrtPriceX96` | fee in the event | as v3; custodian is the `PoolManager` |
| Flap curve | `TokenBought`, `TokenSold` on the Portal | curve address | `portal` | the event's trader field; router list applies | the event's post price (divided by 1e18) | tax processor on Robinhood; BNB tax rule UNVERIFIED (IDX-19) | curve reserves from the event (validated on Robinhood for Pons V2 only) |
| four.meme curve | `TokenPurchase`, `TokenSale` on `TokenManager2` (V1 manager and `TokenSale2` are skipped by the code today: CEN-07) | curve address | `curve` | the event's account field | cost per token | buys store cost without fee; tax-token surcharge not logged (IDX-19) | not validated; unknown |

Launch and creation events: four.meme `TokenCreate`, Flap `TokenCreated`, v2 `PairCreated`, v3 `PoolCreated`, v4 and Infinity `Initialize`. Their decoders write `tokens` and `pools`; the launch position is the identity of the launch.

---

## 7. Ownership and lifecycle

| Fact | Writer | Changes when | Rebuild source | Retention |
|---|---|---|---|---|
| Blocks, relevant transactions, selected logs | fold, same insert as everything of the window | never; replaced only by a reorganisation or a correction run | the chain (or the archive) | until exported and verified, then partition dropped; `blocks` for good |
| Tokens, pools | fold | a launch or a pool is created; never updated | raw logs | for good |
| Token metadata | enrichment worker | an RPC answer arrives; new `ver` per rewrite | not rebuildable (answer depends on when asked) | for good |
| Trades, token events, quote rates | fold | never | raw logs | for good |
| Balances | fold (SQL fast path in a backfill) | every transfer of a registered token (D-S24) | transfers in raw logs | for good |
| Bars, trader totals, board, creator and pool copies, search copy | views, same insert | with their source | one `INSERT SELECT` from the source, scoped to a token or a range | as source |
| Token state | fold, once per touched token per window | every event of the token | recount from `trades`, `balances`, `token_events` (K5) | for good |
| Cohort members | fold (detector) | a detector decides, usually near launch | `trades`, one token at a time | for good |
| Control rows | fold | every window | n/a | for good |

Restart reads state, not history: the checkpoint (K1), the hash ring (K6), the board's active set (K2), then a token's state and ledger on first touch (T2, K3). The full registry is **not** loaded (D-S25).

---

## 8. Open points

| Point | Needed for | Closed by |
|---|---|---|
| Real beneficiary behaviour of multi-hop v2 and v3 swaps (share where `to` is a pair) | trader rule | B03 sample of one day of swaps with their transaction `to` |
| Share of tokens whose transfers do not conserve supply | `ledger_ok` and holder figures | one-day transfer sum check per token (counts by emitter) |
| Pancake v3 fee and protocol fee in the swap amounts | `price_raw` after fee | read one real swap against the pool's `fee()` |
| Whether four.meme and Flap report a tax in the event | `tax_raw`, `fee_known` | read one real taxed trade |
| Quote assets beyond the seven (BTCB, ETH, CAKE as counter assets) | pricing of 28.7 percent "no non-quote token" pairs that are token against token | B03X, from the census top pairs |

---

## 9. Decisions

| ID | Decision | Rationale |
|---|---|---|
| D-S9 | One database `bnb` (owned tables) and one `bnb_raw` (archive copy); chain identity lives only in the database name, the profile and Redis keys; no `chain` column | PROMPT section 0; a constant leading key column removes nothing (playbook 6.7, MEASURED on Solana); SCH-01 |
| D-S10 | Amounts are raw `UInt256`, gross of fee and tax; price is `Float64` raw per raw unit after fee and tax; decimals applied at the API | 04d, D-10; BSC stable decimals are 18 (MEASURED) so a "6 decimals" assumption would be wrong by 1e12 |
| D-S11 | Dollar value is fixed on the trade from the previous closed minute's rate; stables are `peg` with a 2 percent depeg guard that switches to `onchain`; one hop only; no rate stays 0 with `usd_source = 'none'` | L9, D-9; IDX-05; the guard is new for BNB (many stables, FDUSD depeg) |
| D-S12 | Holder exclusions are written down: the token's curve, its pool hooks, its v2 and v3 pool contracts, the chain-wide custodians (v4 `PoolManager`, Infinity managers, Flap portal); `ledger_ok = 0` withholds holder figures for tokens whose transfers do not conserve supply | L34; 172 of 200 matched without the exclusions on Robinhood; BSC has many fee-on-transfer and rebasing tokens |
| D-S13 | Time is the header `timestamp` as `DateTime` seconds plus `blocks.block_ms` (0 to 999) with `block_ms_known`; order is `(block_number, log_index)`; no row stores milliseconds except `blocks` | CEN-08, CEN-10: 2.2 blocks share a second; trades and bars need seconds only; the millisecond part serves latency measurement and time-based thresholds |
| D-S14 | The trader rule adds one clause to Robinhood's: a named beneficiary that is a registered pool, pair or manager is replaced by `tx_from` | Multi-hop swaps name the next pair as `to`; without the clause a pair would be shown as a trader. Effect UNMEASURED |

---

## Defects

| ID | Item | Severity | Evidence |
|---|---|---|---|
| DES-05 | Venue rows for Pancake v3 fee handling, Infinity, four.meme tax and Flap tax on BSC are from public interfaces, not from a real BNB log; a decoder built on them can misprice a venue (40 percent of volume for Pancake v3) | high | section 6, section 8 |
| DES-06 | The "beneficiary is a pool" clause has no measured effect size; if multi-hop swaps are common the trader sets (510 k senders against 320 k beneficiaries) differ widely | med | section 4.1; CEN section 6 |
| DES-07 | Fee-on-transfer tokens are not visible in swap logs, so `price_raw` after fee is wrong for them by the tax rate and nothing flags it except `ledger_ok` on the balance side | med | section 4.2; IDX-19 |
