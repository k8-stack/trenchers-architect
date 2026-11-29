# rise.rich v2 (Rise Pro): recon

Written 2026-11-20. All chain reads use the public RPC `api.mainnet-beta.solana.com`.
Scratch tools and raw txs: session scratchpad `rise/` (decoder `tools/dec.py`, IDL-driven).

## 1. Facts re-verified on chain

| Fact | Result |
|---|---|
| Program `RiseP9yY3UnMxd1df7mgGJiR39frg9QGsr1ro3zxrDq` | VERIFIED. Executable, owner BPFLoaderUpgradeable, programdata `2jmivXMvRcbxdsRLqBTwSLWuDgpbAoV9rFbtj5wsXB1E` (read from chain, for `program_watch`). |
| IDL `rise-docs/idl/rise_pro.json` | Fetched 2026-11-20 (186,587 bytes). `address` = mainnet id. 24 instructions, 24 events. Every event decodes byte-exact on the evidence txs (no leftover bytes, no missing fields). |
| emit_cpi tag `e445a52e51cb9a1d` | VERIFIED. Events are inner self-CPI ixs at stack height 2 under the outer Rise ix. |
| `BuyEvent 67f4521f2cf57777`, `SellEvent 3e2f370aa503dc2a`, `MarketInitializedEvent 46ad60ca648f2d19` | VERIFIED on the three evidence txs. |
| Extra event not in INDEXING_PRO.md | `PriceReserveFundedEvent 09cafa1a0efc6627` is in the IDL but not the doc table. Not a trade. |
| Quote USDC (6) or SOL (9), token decimals = collateral decimals | VERIFIED: LOWBAT (SOL market) `decimals: 9`; DRIP (USDC market, `2w4u3vxh…`) `decimals: 6`. |
| Mint is Token-2022 | VERIFIED: `token_program = TokenzQd…` on init_market/buy/sell; the cash side is SPL Token. Mints end in `rise` (vanity). |
| No migration | VERIFIED from the IDL: no migrate/graduate instruction or event exists. |

Evidence txs (all `meta.err = null`):

- Create `2QNNzWT5…` slot 471304047. `init_market` LOWBAT, mint `DoZXhUHrWNqNL8yHmPVaHD4kPyEswcCMX7G7E56Zrise`, market `2yaZhgAo…`, SOL. Supply after create = 0 (no mint in the create).
- Buy `235cM1Tq…` slot 471402635, market `4wUvmZ1J…`, mint `FTb25u3n…rise`. `cash_in 1,000,000,000`, `fee 12,500,000`, `token_out 4,945,869,879,151`, plus `ReflectionAccruedEvent amount 10,000,000` (1 % reflection market). Buyer token delta = 4,945,869,879,151 = `token_out` exactly. Vault delta = 977,500,000 = cash_in − fee − reflection exactly.
- Sell `2xhiau9V…` slot 471304237, LOWBAT. `token_in 73,462,126,940`, `gross 987,499`, `fee 12,344`, `payout 975,155` = gross − fee. Post `token_supply 0` (creator sold everything).

## 2. Activity (checklist 0: alive?)

Last 3,000 signatures (2026-11-12 → 2026-11-20): 2,083 failed. In the last 24 h: 2,087 signatures, **81 succeeded**. Successful mix in a 300-tx sample: buys, sells, leverage_buy, deposit+borrow, init_market, fee withdrawals, set_collateral_config.

**Update 2026-11-20 07:00 UTC:** the ~2,000/day was failed-tx spam that has stopped. The last 40 signatures span 22 h with zero failures: real activity is a few bursts a day. Anand agreed to set the flatline alert to **fewer than 5 tx in 48 h** (the brief's 50/24h would warn continuously).

## 3. Shape and decisions

### 3.1 Events lack the mint
`BuyEvent` / `SellEvent` / leverage events carry `market` but **not** `mint_token`. The mint is account 6 (`mint_token`) and the quote is account 7 (`mint_main`) of the parent `buy` / `sell` ix (index 8/9 on leverage ixs). Pairing rule: an event binds only to a Rise trade instruction **in the same outer-instruction group whose `market` account equals the event's `market`**, consumed once, in order. No positional or last-context fallback (checklist 1). Unpaired events are dropped and counted.

### 3.2 Which events become `pulse.trades` rows

| Event | Row? | Why |
|---|---|---|
| `BuyEvent` | yes, buy | mints `token_out` to the buyer |
| `SellEvent` | yes, sell | burns `token_in` |
| `LeverageBuyEvent` | **yes, buy** | mints `token_out` on the curve (locked as collateral). Moves price and supply like a buy. Trader = `owner`. |
| `LeverageSellEvent` | **yes, sell** | burns `collateral_in` on the curve. |
| Borrow / Repay / Deposit / Withdraw | no | no curve trade, no supply change |
| FloorRaised, Reflection*, fees, admin | no | not trades |
| `MarketInitializedEvent` | create | name/symbol/uri/creator/mints/decimals from the event |

### 3.3 Price and volume (exact, from the event)

Decimals cancel (token decimals = collateral decimals), so raw ratios are whole-unit prices.

- Buy: `curve_cash = cash_in − fee − reflection`, price = `curve_cash / token_out`. `reflection` is the same-tx `ReflectionAccruedEvent` with `is_buy = true` and the same `(market, state_seq)`; 0 if none.
- Sell: `curve_cash = gross`, price = `gross / token_in`.
- Leverage buy: `curve_cash = cash_in + borrowed − borrow_fee − buy_fee − reflection`. Proven on `3kAiuh2B…`: vault real inflow 4,235,359,310 ≈ cash_in − borrow_fee − buy_fee (the borrowed leg is drawn from the floor, `drawn_from_floor = borrowed`), and price 4.267e-4 SOL sits next to the same-slot sell `2o1g8RwX…` at 4.283e-4.
- Leverage sell: `curve_cash = gross`, price = `gross / collateral_in`.

Volume (`sol_amount`) = `curve_cash`, the same convention on both sides (pump-style: fee excluded). Fee = `fee` (`buy_fee` on leverage buy).

### 3.4 Supply and market cap
Supply moves on every trade (buys mint, sells burn; supply starts at **0** after create). Every trade event carries post `token_supply`. The lane pushes it into the card via the existing `Registry::set_dex_real_supply` on every trade, so MC = price × live supply. Never a constant.

### 3.5 Quotes
- SOL (WSOL `So111…`): priced directly.
- USDC: oracle USD→SOL at trade time (the existing stable-quote leg path used by Send/DBC). Cold oracle → drop + count, never `sol_amount = 0`.
- Other collateral: a `set_collateral_config` in the sample whitelisted a `…rise` token as collateral for another market. Those quotes go to `trades_unpriced` (`exotic_quote`).

### 3.6 Lifecycle
- Create time = `init_market` tx block time.
- No graduation: the lane never emits a migrate, so the card never enters Migrated.
- Curve model: curveless (synthetic reserves from the exact executed price, like the DLMM/CLMM bridges), `real_token_reserves = 0`, so no bonding-% progress is shown.
- Liquidity (Anand's decision, 2026-11-20): `floor_reserve + price_reserve + total_debt`, i.e. backing plus the cash lent to borrowers. That matches Axiom ($40.4K) and DexScreener ($40.3K) for TPB; backing alone was 376 SOL ≈ $27.3K.

### 3.7 Fixtures collected
create (SOL), create (USDC), buy (with reflection), sell, leverage_buy, a router-nested sell (outer program `GLCNMEV6…`, Rise `sell` at stack 2), failed txs. No migrate exists.

## 4. Not verified / scoped out
- `LeverageSellEvent` on a live tx (none in the sample yet); decoded from the IDL only.
- Exact spot price from `char_params` + overlay: not needed (average fill price is exact).
- Live stream (production Shyft gRPC, 10 min + 60 min, 05:52–07:03 UTC): 0 Rise txs, a true zero (the chain had none from 05:29:58 to 07:08). The same rig on pump.fun got 1,237 txs in 20 s, so the subscription works. A live Rise delivery is still unobserved.
- Replay of the 12 newest real txs through the parser: 3 TPB buys, 9 non-trades correctly ignored, 0 unpaired / unknown / decode failures. Tokens match chain 3/3; volume exact on 2/3 (1 lamport off on one, program rounding). TPB vs DexScreener and chain: price within 0.03%, supply exact, MC within 0.65%, liquidity matches after the `total_debt` change.

## 5. Shared with Rise v1
- The icon `trenchers_fe/src/assets/protocols/rise.png` (no `-grad`) is ready for v1 to alias.
- Axiom's old camelCase `riseRich` filter key is NOT mapped by v2; v1 should decide whether it means v1.
- Reusable helper pattern: pair `emit_cpi` events to their own instruction by `market`, see `parsers::rise_v2::Walk`.
