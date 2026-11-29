# Rise Rich v1: end-to-end data check (2026-11-20)

**How the "ours" numbers were made.** Our parser's formulas were run on each token's real on-chain Rise events, fetched from the public RPC. These are the same formulas the fixture replay tests pin exactly to chain. That gives the values our indexer would write to the card and to `pulse.trades`. They are compared with DexScreener and chain.

**Not checked:** Axiom (no browser in this session) and our own UI (the PRs are not deployed).

**Which tokens.** DexScreener lists pairs for only 3 of the 1,235 v1 mints. NEVERZERO alone carries almost all v1 traffic.

**USD conversion.** USD values use DexScreener's implied SOL/USD for each token: priceUsd / priceNative, about 72.7 to 74.3.

## NEVERZERO `7MsJCvDi5t5U3Ya2UAs5bR75VJyVMr2FKdzGmeg2rise`

| Metric | Ours (from chain) | DexScreener | Match |
|---|---|---|---|
| Price (SOL) | 0.0053853 | 0.005385 | yes |
| Supply | 49,618,795.6 (latest event) | n/a | n/a |
| MC | 267,212 SOL, about $19.4M | not shown (mc null) | n/a |
| Age (create) | `initMarket` 3emcEBQ3…, block time 1776208402 (2026-04-14) | pair created 1776208403000 | yes (1 s) |
| 24 h fills | 131 (28 buys, 103 sells) | 119 (29 buys, 90 sells) | **no**: leverage fills, see below |
| 24 h volume | 846.1 SOL | $10,652, about 146.5 SOL | **no**: leverage notional |
| Liquidity | curve pool 3,211.9 SOL, about $233K | 261,203 SOL, about $19.0M | **definition differs**, see below |

## PLASTIC `58smR4GCZBxXfUUiX6KZ4JXkK6jmX42vjatWgA3vrise`

| Metric | Ours | DexScreener | Match |
|---|---|---|---|
| Price (SOL) | 0.00093661 | 0.0009364 | yes (0.02%) |
| MC | 20,537,196 tokens × spot = 19,235 SOL, about $1.43M | $1,428,950 | yes |
| Age | 1776951027 (2026-04-23) | 1776951028000 | yes |
| 24 h fills | 1 buy | 1 buy | yes |
| 24 h volume | 0.9875 SOL (curve leg, net of fee), about $73.4 | $74.3 | yes, with a convention gap: DexScreener counts the gross 1.0 SOL including the 1.25% fee |
| Liquidity | curve pool 51.97 SOL | 19,253 SOL (about MC) | definition differs |

## HOSS `J1FgQSAuZMLT4d26CBDJKify9EnyVrFHGPG9jc8vrise`

| Metric | Ours | DexScreener | Match |
|---|---|---|---|
| Price (SOL) | 0.000013933 | 0.00001393 | yes |
| MC | 1,239.2 tokens × spot = 0.01726 SOL, about $1.27 | $1 | yes |
| Age | 1775196091 (2026-04-03) | 1775196092000 | yes |
| 24 h fills | 1 sell | 1 sell | yes |
| 24 h volume | 0.267 SOL, about $19.6 | $19.36 | yes |
| Liquidity | 0.0190 SOL | 0.01903 SOL | yes |

## Findings

1. **Price, MC, age and plain buy/sell counts match on all 3 tokens.** Live supply drives the MC correctly. The create time comes from `initMarket`, and it agrees with DexScreener's pair time to the second.

2. **Leverage fills inflate volume, about 5.8× on NEVERZERO.**
   - We record `LeverageBuy` and `LeverageSell` as trades. The volume is the full curve leg, including the borrowed SOL: one fixture's leverage buy moved 1.78 SOL through the curve on 0.13 SOL of the trader's own cash.
   - DexScreener does not count leverage fills: it shows 119 fills to our 131.
   - The rise.rich v2 parser (TRE-10486) made the same decision, so both venues are affected.
   - Options:
     - (a) keep leverage fills for price and supply only, and write no trade row (DexScreener parity);
     - (b) keep the row but count only the trader's own cash as volume;
     - (c) keep it as is and label the rows.
   - **Recommendation: (a).** Leverage fills still update the card's price and supply, but they are not trades a holder made with their own money.

3. **Liquidity definitions differ.**
   - We show `totalMainTokenInLiquidityPool`, the curve's tradable pool.
   - DexScreener shows about supply × floor: the floor reserve that backs every token, about 98% of MC on NEVERZERO.
   - For a floor-backed token, DexScreener's number is arguably the real exit depth.
   - Needs Axiom's number to decide.

4. **Fee convention.** Buy volume is net of the 1.25% fee, while DexScreener uses gross `cashIn`. That is about 1.25% low on buys. Sells use gross `netCurveOut`, the same as DexScreener.

## Still to do
- Axiom's numbers for these 3 tokens: price, MC, volume, liquidity, holders, age.
- The UI check (Pulse rows and the token page) after both PRs are on dev or staging.
- Holders: not reproducible from the public RPC cheaply. Compare from Axiom against our card once it is deployed.

## Live check on staging (dev build 8034a78e, deployed 2026-11-20 15:32 UTC)

### What works
- **The Rise live lane runs.** NEVERZERO's card trades on the Rise market (`main_pool = Dmryq83…`); last trade at 17:04 UTC, after the deploy.
- **Rows match chain exactly.**
  - `PwWTsB2K…`: buy, SOL leg 2.695875, tokens 500.141579068. That equals the buyer's token-balance change and the event's `netCurveIn`; fee 0.034125.
  - `5qunr44u…`: buy, 2.695875 SOL, 500.15550161 tokens. Exact.
- **The card uses live supply.**
  - `dex_real_supply` = 49,635,374.886, the latest event's post-trade supply.
  - Price 0.0053903 SOL, MC $18.45M, bonding % 0, decimals 9.

### What is wrong
1. **Wrong label and age on NEVERZERO.**
   - The card is `source = meteora_damm_v2_native`, `created_at = 2026-09-15`, with no name or symbol and a wrong creator.
   - It was adopted from a DAMM v2 pool in October, before the Rise parser existed. A Rise trade never relabels an existing card.
   - The real create is `initMarket` `3emcEBQ3…` (2026-04-14, NeverZero/NEVERZERO).
   - A replayed create rebuilds any non-migrated card (`prepare_create_with_birth`), so replaying that `initMarket` fixes the label, age, name and creator.
2. **The genesis backfill is not enabled for Rise anywhere.**
   - Prod runs `BACKFILL_7D_PROGRAMS=trench` and `BACKFILL_7D_TO_GENESIS=trench`. Staging has no backfill.
   - So old Rise markets get no card and no create time until they trade. PLASTIC and HOSS have no staging card: their last trades were before the deploy.
   - Fix: add `rise_v1` to both env vars in `k8s/frankfurt/apps/st-indexerd.yaml`. That is a one-time walk of a few dozen pages.
3. **Filter shows nothing yet.** `/pulse/{new,final_stretch}?source=rise_v1` returns nothing on staging: NEVERZERO carries the wrong label, and no new v1 market launched in the window. Rise v1 creates are rare.
4. **Volume:** leverage notional is still counted (see above). Not fixed.

### Not checkable on staging
- No new `initMarket` since the deploy, so the live create lane is unexercised.
- The tee samples 25% of mints.
- Prod is not deployed yet: the dev → main promotion is still to do.
