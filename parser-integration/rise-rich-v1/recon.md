# Rise Rich v1 recon (2026-11-20)

All reads used the public RPC `api.mainnet-beta.solana.com`. The scripts are in the session scratchpad (`rpc.py`, `dec.py`).

## Programs (verified)
| Program | ID | Executable | Programdata | Last deploy slot | Upgrade authority |
|---|---|---|---|---|---|
| Rise v1 | `RiseZSHaLdj7pfn1tisUoSdG2i3QcVz9sQKuaRG9rar` | yes, BPFLoaderUpgradeable | `2sb5bt88PXQTehu1YUkGWyNuT7vubBCg7bBFTfz3hmwT` | 431679302 | `2GhkxUM3hqgG57viUm4PXC8NZMC8PaCejnZczb8PCgyU` |
| Mayflower | `AVMmmRzwc2kETQNhPiFVnyu62HrgsQXTD6D7SnSfEz7v` | yes, BPFLoaderUpgradeable | `7yMmDswPR7jSwc6geXF2oeiFgyfXtVGELCCWMbFdPkFK` | 392894007 | `SiDxZaBNqVDCDxvVvXoGMLwLhzSbLVtaQing4RtPpDN` |

Both programdata addresses were read from chain, for `program_watch`.

## Is it a brand on an existing rail?
No. It is its own Anchor program and is not a DBC or LaunchLab config. The Axiom label "Rise Rich" matches the rise.rich brand. Axiom does not say whether it covers v1, v2 or both. That is an **open question** (see below).

## Scale and liveness
- `getProgramAccounts` on the `Market` account discriminator returns **1,235 v1 markets**: 1,207 quoted in WSOL and 28 in USDC. All 1,235 mints end in `rise`.
- The last 1,000 program signatures cover about 6 days, roughly 167 tx a day. 14 of them failed. That is above the flatline floor of 50 a day.

## IDL
- `riserich/rise-docs` `idl/idl.json` uses the legacy Anchor format (`isMut`, no `address` field). It goes into `docs/idl/rise_v1/`.
- Instruction discriminators are `sha256("global:<snake>")[..8]`. Event discriminators are `sha256("event:<Name>")[..8]`.

| Name | Kind | Discriminator |
|---|---|---|
| init_market | instruction | `21fd0f7459197fec`. Same bytes as v2 `init_market`; the program id tells them apart. |
| buy_with_exact_cash_in | instruction | sha256 of the name |
| sell_with_exact_token_in | instruction | sha256 of the name |
| BuyWithExactCashInEvent | event | `688397a78fce6213` |
| SellWithExactTokenInEvent | event | `853e6b67da1a43f8` |
| LeverageBuyEvent | event | `c0fbf54295574fc3`. Identical to v2's LeverageBuy. |
| LeverageSellEvent | event | `53ccd260ced70c9a` |
| LendingEvent (deposit/withdraw) | event | `80c66b5d2e39285a` |
| BorrowEvent | event | `56088cced7b376c9` |
| RepayEvent | event | `81d5006cda6c528c` |
| RevDistributeEvent | event | `fa4ccb0de1a29d67` |
| RaiseFloor / RaiseFloorCurve / RaiseFloorExcessLiquidity | event | `aa967a0e330ba5f1` / `d53669cb37e575a5` / `d517fd9c703fddce` |

The other events (InitTenant, InitMarketGroup, InitPersonalAccount, CreatorFeesWithdrawn, TeamWalletUpdated, TenantAdminUpdated) are known and are not trades.

## Emission: verified, with a catch
- **Current txs:** Rise emits events with `emit_cpi`. Each event is an inner self-CPI to the Rise program whose data is `e445a52e51cb9a1d ++ disc ++ borsh`. This was confirmed on 58 sampled recent txs: every buy and sell had exactly one Rise event.
- **Old txs:** an April 2026 create+buy (`4VUncgA544c7…`, slot 412918176) has **no Rise event at all**, neither a self-CPI nor `Program data:`. Only Mayflower's own `ReceiveLog` self-CPIs (`1883507a76cb9f0f`) appear. Rise added events in a later upgrade. An October 2026 create (`kbRrDvSQ…`, slot 452959899) has them.
- **Mayflower** also writes `Program data:` lines in its own frames (`1e6cf2ca4646f4df`, and RevDistribute). We **do not decode Mayflower**. We decode only Rise's self-CPI events, so a Mayflower trade from another frontend is never labelled Rise. That settles the "which program to decode" risk.
- **Consequence:** live, catch-up, gap heal and recent backfill all work from Rise events. Trades **before the event upgrade** cannot be rebuilt from Rise events and are **scoped out**. I have not pinned the exact cutover slot yet; it lies between slot 412.9M (April) and 452.9M (October). It only matters for deep backfill.

## Event layouts (offsets after the 16-byte tag+disc, pinned from the IDL)
Buy (297 bytes):
- buyer 0, market 32, cashIn 64, minTokenOut 72, revSplit 80 (3×u64), floor 104 (u128 fixed point), tokenSupply 120
- m1 128, m2 144, x2 160, b2 168, lastFloorRaiseTs 184
- **mintToken 192, mintMain 224, tokenDecimals 256**, totalMainInLP 257, totalMarketDebt 265
- **tokenOut 273, netCurveIn 281, fees 289**

Sell (281 bytes):
- seller 0, market 32, tokenIn 64, cashOut 72, revSplit 80, floor 104, tokenSupply 120, m1 128, m2 144, x2 160, b2 168
- **mintToken 184, mintMain 216, tokenDecimals 248**, totalMainInLP 249, debt 257, **netCurveOut 265, fees 273**

The events are self-contained: they carry the mint, the quote mint, the decimals, the post-trade supply and the amounts. No account pairing is needed (checklist 1.1 and 1.2: the event is gated on the Rise program id with the anchor tag). The decoded values are still to be cross-checked against the token balance deltas in the fixture replay tests.

## Create (verified)
- A create is the top-level `initMarket` instruction (`21fd0f7459197fec`). Most creates bundle a dev `buyWithExactCashIn` in the same tx.
- initMarket data offsets: disc 0, vanitySeed 8, GovInitArgs 16 (100 bytes), x2 116, m2/m1/f/b2 124..188, startTime 188, dutch f64 196, u32 204, f64 208, **metadata name/symbol/uri at 216** (borsh strings), then disableSell (bool) and creatorFeePercent (u8).
- Accounts: payer 0 (the creator), riseMarket 3, mintMain 4, mintToken 5, metadata 7.
- Create time = the block time of that tx.
- Evidence:
  - `kbRrDvSQpdCttwPHhMy4VzJi8hDeRojnFW6rZWzJ2nkCrbL4CqsPuXLT57T2Wa1dDA7vGHukUAeQbJ5BPG1G8pu`: USDC market, mint `3vgJumHVdN7Anvo7arQi9tqB3A286nQt3SDA6LHXrise`, slot 452959899, with a dev buy and a Rise event.
  - `4VUncgA544c7ty8SfSbsczpxFHSXfhXfNtNEwQpF3QB4fpuQnJscvBmnu3c44GXypn2uNkXJZE3UayiQKknWDPG1`: SOL market, mint `GqoVfJjpqewnCTm4diTnPdP4QX24hqY9wztsVk2brise`, from before the event upgrade.
- Decimals: the mint is initialized with mintMain's decimals (SOL markets 9, USDC markets 6). The event's `tokenDecimals` gives the same value. The mint is SPL Token (`InitializeMint2` on Tokenkeg).

## Evidence txs
- **The buy signature in the research note is malformed:** 90 characters, which decodes to 66 bytes. Replacement buys from the sample: `38swamvjr91c…`, `262kQzu821RP…` (the full signatures are in the scratch `sigs_recent.json`; the fixtures will carry them).
- The sell `6bhpFViQ…` is valid (64 bytes).
- Leverage buy `3q2otttdSau3…`. Deposit+borrow `kqPDMPC3JJoL…`.
- Still to collect: a failed tx (14 in the last 1,000) and a router or CPI-nested tx. **None of the 58 sampled txs were routed**: all called Rise directly.

## Model and lifecycle
- Elastic supply: buys mint and sells burn, so market cap = price × `tokenSupply` taken from the event after every trade. Supply is never a constant.
- There is no graduation and no migrate. The token stays on its curve forever, so the phase is always "bonding" with no bonding %. The bonding % must be hidden in the UI because there is no completion target.
- Price per trade = net curve quote / token amount. On a buy that is `netCurveIn / tokenOut`; on a sell it is `netCurveOut / tokenIn`, after scaling by the decimals.

## Decisions
- Trades: BuyWithExactCashIn and SellWithExactTokenIn.
- LeverageBuy and LeverageSell are **also trades**: they move the curve and change supply. I'll follow whatever v2 settles on. v2's draft treats them as trades too.
- Lending, borrow, repay, floor raises and rev distribution are known non-trades. They are counted, not paged.
- An unknown Rise event or instruction discriminator increments a counter, and the counter pages (`pager: call`).
- Band `rise_v1` = 33_000. Wire label `rise_v1`.
- Quotes: WSOL is priced, USDC is priced. No exotic quotes were seen.

## Coordination with v2
The v2 session's `rise_v2.rs` exists only uncommitted in its worktree (it has `EVENT_IX_TAG` and the `IX_INIT_MARKET` constants, and its trade type is added to `authorized_fill!`). Nothing is on a branch to import yet. v1 mirrors its structure and names so the two can share helpers once one of them lands. v1 has no shared-code edits beyond the usual venue registry.

## Open
1. Does Axiom's "Rise Rich" label cover v1, v2 or both? Not confirmed against an Axiom-tagged token.
2. The exact slot where events start, which bounds deep backfill.
3. A failed-tx fixture and a routed-tx fixture.

## Findings after build (2026-11-20)
- **Axiom label settled.** Axiom's own filter export (trenchers_fe `src/lib/__fixtures__/axiom-pulse-migrated-2026-11.json`) lists "Rise Rich" and "Rise Pro" separately. "Rise Rich" is v1.
- **Token page URL.** `https://rise.rich/trade/{mint}`, read off rise.rich/trade.
- **Failed txs use the new transaction format v1.** Fetching one needs `maxSupportedTransactionVersion: 1`. The failed sample was a `FLASHX8D…` router CPI into Rise.
- **Some Rise mints also have Meteora pools** (for example `EMdcVnAi…rise`, where DexScreener's top pair is Meteora).
- **Possible pve.win lead.** rise.rich/trade lists a "PVE_RISE" community (x.com/PVE_RISE). pve.win might be a Rise market, or a brand on Rise. The pve.win session should check this.
- **Event authority PDA:** `HPGpDTp518yZrN1NPUToDuE3s5Vecb6vNzSEoVgYSE4Q`.
- **Decimal layout.** The curve `Decimal` fields are rust_decimal's serialize order (flags, lo, mid, hi). The slopes are per RAW unit, so feed the curve formula raw supply.
- **PRs:** solana-terminal#4657 (backend) and trenchers_fe#12795 (FE). Linear TRE-10494. Fixes tracker card `cmwojrbmm0zvnof23u1vxe5bd`, check date 2026-11-23.
