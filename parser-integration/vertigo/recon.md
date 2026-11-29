# Vertigo recon (2026-11-20)

Recon only, no code yet. All chain reads came from the public RPC (`api.mainnet-beta.solana.com`).

## Verdict: not worth a full build now

The program is close to dead for trading, most pools cannot be priced, and no outside source labels these pools as "Vertigo".

## 1. Programs (re-verified)
- AMM `vrTGoBuy5rYSxAfV3jaRJWHH6nN9WK4NRExGxsk1bCJ`: executable, upgradeable. Programdata is `BuTvkRUdAhTmXfQEkJ4D3fXRo7eUsEe1Nu4kPMMkv5A9`.
- SPL factory `FactRtz…vjS`: executable. Programdata is `J575ogqd1HWXe7QZs3Kch7XQvzNtkPx4WbUmEaLia9tT`.
- Token-2022 factory `FAcTgv…T4Vs`: executable. Programdata is `BsN9wRhr2em6aA1FmVPKJLutR4eCCwfNw7Vhb9YNBWmS`.

## 2. Trade volume
I read the last 1000 AMM signatures, which cover 2026-08-21 to 2026-11-18.

- **Last 30 days (10-21 to 11-20): 129 successful txs, about 4 per day.** 79 of them came on a single day (11-12). On most days there were 0 to 2.
- Late August had about 5 to 17 successful txs per day. The program is decaying.
- Failed txs come in bursts (115 on 09-12), probably bots.
- **That is below our flatline-alert floor of 50 tx per 24h.** A flatline alert would fire almost every day.
- SOL volume: the public RPC returned 429 on `getTransaction` after the first one, so I could decode only one trade. It was a 0.259 SOL sell routed through DFlow (`DF1ow4ts…`), depth 2, with a 128-byte `SellEvent` that matches the research layout. Even if every trade were 1 SOL, volume would be about 4 SOL a day. Per our rules (no Helius), I did not get an exact 30-day SOL total.

## 3. Share of pools we can price
I read all Pool accounts with `getProgramAccounts` and the discriminator filter. There are **3,055**.

| mint_a (quote) | Pools |
|---|---|
| wSOL | 449 |
| USDC | 39 |
| `soKqZS…zora` and other `…zora` mints (Zora coins) | 273 + 120 + 107 + 89 + 60 + 40 + 37 + … |
| `JBUyC397…` | 56 |

- **Priceable (wSOL, USDC or USD1): 488 of 3,055, or 16%.** The other 84% would go to `trades_unpriced` as `exotic_quote`.
- **Of the 449 wSOL pools, only 76 hold more than 0.1 SOL in `token_a_reserves`, 19 hold more than 1 SOL and 1 holds more than 10 SOL** (31 SOL in `CpgKnn6H…`). These reserve numbers may include virtual liquidity, so real liquidity is the same or lower.
- **DexScreener lists 0 pairs** for the 5 largest wSOL-pool tokens.

## 4. Axiom label
- **NOT VERIFIED.** Axiom's Pulse needs a login, and a web search found nothing that links Axiom's "Vertigo" filter to vertigo.so.
- DexScreener does not index these pools either, so I have no third-party label to compare against.
- **To verify it:** open Axiom Pulse with only the Vertigo filter on, copy one mint, and check whether it has a Pool account under `vrTGo…`. If Axiom shows recent new Vertigo tokens, the label is NOT this program, because this program has had no launches since 2026-07-28.

## 5. Other facts
- The create side is still dormant, as the research said. There have been no successful factory or create txs since July.
- Trades come through aggregators: DFlow in the sample, and Jupiter per the research. The router-trader rule would apply.
- Curve formula: not yet proven, because the build has not started.

## Recommendation
Do not build now. If we must cover it, the minimum would be a trades-only parser for the 488 SOL/USDC pools, at about 4 tx a day. Flag it as low priority, with a relaxed flatline floor, which would be a shared-rule exception. First settle the Axiom label question with one Axiom-tagged mint.
