# Phase 4d: logical data model

The things the system knows about, how they relate, and the rules that make a stored value mean one thing. No physical choices here: those are in 04f.

---

## 1. The answer in short

- **Nine entities:** block, transaction, log, token, market, quote asset, trade, lifecycle event, holder balance. Everything else is a view of these.
- **Identity comes from the chain.** A block is its number. An event is `(block number, log index)`. A token, wallet or contract is its 20-byte address. No surrogate keys.
- **Three kinds of fact,** kept apart: immutable events, current state, and enrichment from RPC calls.
- **Five definitions are fixed here** because the existing code is inconsistent on each: who the trader is, gross against net, what "price" means, what a dollar value is, and what the primary quote is.

---

## 2. Entities

```
  Block 1 ---- n Transaction 1 ---- n Log
                                      |
                                      |  decoded into (0 or 1 of)
       +-------------+----------------+----------------+---------------+
       v             v                v                v               v
   Token launch   Market created    Trade        Lifecycle event   Transfer
       |             |                |                |               |
       v             v                |                |               v
     Token 1 ---- n Market            |                |         Holder balance
       |  \          |                |                |          (token, holder)
       |   \         +---- n ---------+                |
       |    1                                          |
       |     \--- primary Quote asset                  |
       |                                               |
       +--- 1 Token state (running: price, counters, progress, graduation, holder figures)
       +--- 1 Token metadata (decimals, name, symbol, image: from RPC)

   Quote asset 1 ---- n Minute price (dollars)
   Trade ---> aggregated into: Bar (token, quote, time bucket)  and  Trader totals (token, trader, quote)
```

| Entity | Identity | Kind | Notes |
|---|---|---|---|
| Block | `number` | Immutable once final | Time comes only from here. A log carries no timestamp on this chain (MEASURED: 0 in 239 of 239 logs) |
| Transaction | `(block number, tx index)`; also its hash | Immutable | Needed for `tx_from`. About 10% are the sequencer's internal type-106 transaction (ESTIMATE from 3 of 3 full blocks) |
| Log | `(block number, log index)` | Immutable | `log index` is block-wide and contiguous (MEASURED, 4 of 4 blocks; DOC, 9 of 9) |
| Token | address | Identity immutable; state changes | Created by a launch event, or by the first pool that pairs it with a verified quote |
| Market | curve or portal address, or pool id (32 bytes) | Immutable | Where a token trades. A token has one curve at most and any number of pools |
| Quote asset | address (zero = native ETH) | Operator-maintained list | About 58 verified assets: ETH, WETH, USDG, cbBTC, TAO, 53 tokenized equities (DOC) |
| Trade | `(block number, log index)` | Immutable | One row per swap or curve trade of a token against a verified quote |
| Lifecycle event | `(block number, log index)` | Immutable | Launch, curve completed, graduated, liquidity moved, pool created, tokens locked |
| Holder balance | `(token, holder)` | State, as a sum of signed changes | From ERC-20 Transfer logs |

Derived, not entities: bar, trader totals, token state, board row, minute price.

---

## 3. Three kinds of fact

| Kind | Source | Reproducible from the archive alone? | Changes? | Tables |
|---|---|---|---|---|
| Event | Decoded log | Yes | Never (a reorganisation removes and re-adds, it does not edit) | `trades`, `token_events`, `tokens`, `pools`, `blocks` |
| State | The fold over events, in order | Yes | With every event | `token_state`, `balances`, `quote_prices_1m` |
| Enrichment | RPC `eth_call`, HTTP fetch | No: the answer depends on when it was asked, and the public node keeps no old state | When the worker re-resolves | `token_meta` |

Keeping enrichment apart is what makes "delete everything derived and re-fold" a safe operation: it cannot destroy anything that is not re-creatable.

---

## 4. Definitions

### 4.1 Trader

Two columns on every trade, because the existing code uses three meanings under one name (CODE).

| Column | Meaning | Source per venue |
|---|---|---|
| `tx_from` | The address that signed and sent the transaction | Always `tx.from` |
| `trader` | The wallet that gets the result of the trade: the venue's named beneficiary, falling back to the transaction sender (DECIDED 2026-11-23, `04k` decision 3) | Pons V2 curve: the `recipient` field (the docs' own rule; the running code uses the payer, which is a router on routed trades). Flap: the event's trader word, replaced by `tx_from` when that word is a known router. Pools: `tx_from` (the Swap event's `sender` is a router: 0 of 30 matched the sender, DOC) |

Product reads `trader`: the tape, top traders, holder totals and cohort labels all use it. `tx_from` is kept so the rule can change without re-decoding.

**Known routers.** The fallback needs a list of router and forwarder addresses. It is a versioned list in the code, next to the launchpad table, not a database table: the fold must give the same answer in a replay, so the list is part of the decoder version. When an address is added, earlier trades that named it are corrected from stored columns (`trader` becomes `tx_from` for those rows) and the affected tokens' totals are rebuilt from `trades`. No chain re-read.

Known limit: with bundlers and account abstraction, neither is always a person. That is a property of the chain, not of the schema.

### 4.2 Amounts: always gross, fee and tax beside it

| Column | Meaning |
|---|---|
| `quote_amount_raw` | Quote that moved on the trader's side before any fee or tax. Buy: what the trader paid. Sell: what the curve or pool paid out before deductions |
| `fee_raw` | Venue fee, raw quote units |
| `tax_raw` | Creator tax or snipe tax, raw quote units |
| `fee_known` | 0 when the venue does not report fee and tax (pools today) |

Net on a sell = `quote_amount_raw - fee_raw - tax_raw`. Today Pons stores gross on buys and net on sells while Flap rebuilds gross (INFERRED from code and docs).

Where a venue folds the tax into its fee field (Pons puts the snipe tax inside `fee`, DOC), the decoder separates them when a companion event allows it and otherwise records the sum in `fee_raw` with `tax_raw = 0`. The sum is always right.

MEASURED on one Pons V2 curve on 2026-11-24 (`evidence/phase4/liquidity-check/`): a buy's quote amount is gross; the curve's reserve rises by gross minus the fee field (1%) minus the fourth data field (2% on that token). A sell's quote amount in the event is the net paid out. So the fourth field is a deduction of the same kind as a tax and goes to `tax_raw`.

### 4.3 Price

`price_raw` = raw quote units per raw token unit, after fees, chosen by the decoder:

| Venue | Price used |
|---|---|
| Flap | The event's own post-trade price |
| Uniswap v4 (and v3 later) | From `sqrtPriceX96` after the swap |
| Pons V2 curve | (gross minus fee minus tax) divided by token amount |

Reason: a buy that pays a 97% snipe tax (seen on this chain, DOC) must not draw a spike 30 times the real price on the chart. With "gross divided by tokens", it would.

Display price = `price_raw * 10^(token decimals - quote decimals)`. The scale is constant for a token, so it is applied once, at the API, from `token_meta` and `quote_assets`.

### 4.4 Dollar value

| Rule | Detail |
|---|---|
| A trade's dollar rate is fixed when the trade is written | `usd_per_quote_raw` = dollars per raw quote unit |
| The rate is the previous closed minute's rate for that quote asset | From `quote_prices_1m` |
| A minute's rate is the median of pool mid prices in that minute, from this chain's pools, anchored to USDG | USDG is taken as 1.00 (`usd_method = peg`). ETH is priced through its USDG pool |
| No swap in a minute | The previous rate is carried and marked `carried` |
| No rate | 0, with `usd_source = 'none'`. Never guessed |

So dollar volume, dollar bars and dollar totals are sums of values that never change afterwards. Today the same trade has a different dollar value depending on when it is read (CODE).

Open point: the live fold today falls back to an outside price feed for ETH. An outside feed is not reproducible in a replay. The design allows it only as `usd_source = 'external'` and only when no on-chain rate exists (question O3 in 04j).

### 4.5 Primary quote

**Two verified sides (product decision 9).** When both sides of a pool are verified assets (for example a tokenized stock against USDG), the side with the higher `quote_assets.quote_priority` is the quote and the other side is the token being traded. Stable first, then native, then crypto, then tokenized stocks.

A token's primary quote is fixed at launch: the pair token named by the launch event, or for a token with no launch event the verified quote of its first pool. It is stored in `tokens.quote_token` and never changes.

- The chart in quote units shows the primary quote's series.
- `token_state.volume_quote_raw`, `fees_quote_raw` and `net_quote_raw` count primary-quote trades only (raw amounts of different assets cannot be added).
- Dollar figures count every quote.

Today the "one quote per token" choice is made in memory on first sight and can change after a restart (CODE).

### 4.6 Stage

| Stage | Rule |
|---|---|
| Graduated ("migrated") | A graduation event was decoded for the token |
| Graduating ("about") | Not graduated and progress at or above 50% |
| New | Otherwise |

Progress is `progress_bps`: the venue's own progress event where it has one (Flap), else running net quote on the curve divided by the launch threshold (Pons), else "none" for launchpads that start in a pool. It is state, updated per trade. Today it is approximated at read time from 7 days of trades (CODE).

### 4.7 Holder

A holder of a token is an address whose summed Transfer changes are above zero, excluding the zero address, the token's own curve or portal, the pool manager and hook contracts.

Limits, stated not hidden:

| Limit | Handling |
|---|---|
| A rebasing token changes balances without Transfer logs | The ledger goes negative somewhere; `ledger_ok` becomes 0 and holder figures are withheld for that token |
| Fee-on-transfer tokens | Covered: the tax is itself a Transfer to the token contract (DOC) |
| Mirror events (some tokens emit a second event per transfer) | Only the standard Transfer topic with 3 topics is counted (DOC: counting both doubles amounts) |
| ERC-721 | Excluded (4 topics) |
| Native ETH | Not a token here. Internal ETH transfers emit no log |

---

## 5. Amount and identifier ranges

| Value | Range seen or stated | Logical type |
|---|---|---|
| Token and quote amounts | uint256 on chain. 18% of 106 sampled transfers were above 2^64; none above 2^128. "Gag" tokens can exceed 2^128 (DOC) | 256-bit unsigned |
| Balance change | Signed | 256-bit signed |
| Wei per trade | 6.1e13 to 3.7e16 in fixtures; 18.4 ETH overflows 64 bits (DOC) | 256-bit unsigned |
| Price | Ratio of two amounts | 64-bit float (about 15 significant digits) |
| Block number | 121.5 million now, about 315 million a year | 64-bit unsigned |
| Log index | Up to 95 seen; a 482-transaction block exists | 32-bit unsigned |
| Time | Whole seconds | Seconds |
| Address | 20 bytes | Fixed 20 bytes |
| Hash, pool id | 32 bytes | Fixed 32 bytes |

---

## 6. What the model deliberately does not contain

| Not modelled | Reason |
|---|---|
| A transfer as a stored row | No reader. It is a log in the archive; its effect is in the balance |
| A wallet as an entity | No wallet page (04b, P2). A wallet appears only as a key inside token-scoped facts |
| Pool state over time (liquidity, tick) | No reader (04b, P8) |
| Approvals, permits | Not in the archive, no reader |
| The user's own orders and positions | They live in Postgres with the trading service |
