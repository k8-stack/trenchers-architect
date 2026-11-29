# Launchpads B research (2026-11-20, public RPC + web only)

Verdicts: Candle = READY. Vertigo = READY for the AMM (IDL on npm), but its factory/launch side looks dormant. MetaDAO = READY, but it is a fixed-price USDC raise, not a bonding curve. pve.win = BLOCKED (nothing public).

## 1. pve.win
- Site https://www.pve.win/ is behind a Cloudflare challenge (403 to scripted clients). Web-search snippet: "Solana memecoin launchpad with narrative clustering", "One Coin Per Meme", a $50k waitlist challenge, a P&L leaderboard with ~$40K prize. Reads as pre-launch/waitlist marketing.
- api.pve.win answers `{"status":"error","code":404,"message":"Application not found"}` on every path. app.pve.win returns 403. docs.pve.win does not resolve.
- Wayback snapshot of 2026-01-23 is a parked-domain page.
- Program ID: NOT FOUND. IDL: NOT FOUND. No GitHub org, docs or X account found.
- Solana Tracker's launchpad filter list contains the name "pve.win" (https://docs.solanatracker.io/guides/search-filter-options, row 476), so some indexers tag tokens as pve.win. The program/config behind that tag is not published.
- Do not confuse it with pve.market ("two launchpads, one liquidity loop"; the page now says "pve.market is paused"). Do not confuse it with the many unrelated "PVE" ticker tokens. I checked one, `o8ruEDtg717mn4ZhUs2twdVGg2umNcy7VuDiVsHfpve`: a Token-2022 mint created through pump.fun CreateV2 (program 6EF8rrec...), tx 3EfMRNsDTdPTGSNMveDFPkic3wXA7HizdXrUyE518VDrn39ncLL73c6hvJF1Jy6kTXk37Cwz3iHcVr4ocABtDSo9. A vanity "pve" suffix on a pump.fun token is NOT evidence of pve.win.
- Whether it is a standalone program or a brand on an existing rail is UNKNOWN.
- Verdict: BLOCKED. Next steps: (a) ask Axiom/pve.win for a sample mint, (b) take one real mint Axiom labels "pve.win", pull its creation tx and see which program or DBC/LaunchLab config it uses. If it turns out to be a config on an existing rail, no new parser is needed.

## 2. Vertigo (vertigo.so)
- What it is: a standalone AMM/pool program with a "shift" virtual-reserve curve, plus separate token-factory programs for launches. Not a brand on DBC or LaunchLab.
- Programs (all executable, BPFLoaderUpgradeable, verified by getAccountInfo):
  - `vrTGoBuy5rYSxAfV3jaRJWHH6nN9WK4NRExGxsk1bCJ` (amm)
  - `FactRtzKDU69a88rVZbnTofJFSVSDtzEHQG36NigvJjS` (spl_token_factory)
  - `FAcTgvrF2jAiPnWEZGLCV3PTQJrypa8GXLFowBv8T4Vs` (token_2022_factory)
  - `Vert8xR82wYZrftk7PLcYJNxSdhLCCAMy7zbCNNSS4d` (pool_authority)
  - `FREEXMQuGxqrmT8gKJt82zfJjZACBiR8MNuQCbGSHyzF` (permissioned_relay)
- IDL: PUBLIC via npm `@vertigo-amm/vertigo-sdk@2.0.6` (https://www.npmjs.com/package/@vertigo-amm/vertigo-sdk). The tarball holds `dist/target/types/{amm,spl_token_factory,token_2022_factory,pool_authority,permissioned_relay}.ts` with full IDLs. Homepage vertigo.so, docs.vertigo.so (does not resolve from here). The GitHub repo named in package.json (vertigo-protocol/vertigo-sdk) returns 404, so it is private. The npm package is the only source.
- amm instructions and discriminators: buy [102,6,61,18,1,218,235,234], sell [51,230,133,164,1,127,131,173], create [24,30,200,40,5,28,7,119], claim [62,198,214,193,213,159,108,210], quote_buy, quote_sell.
- Pool account discriminator [241,154,109,4,17,177,109,188] (the same bytes as Candle's Pool, a coincidence of the name "Pool"; filter by program ID first). Pool layout: enabled u8, owner, mint_a, mint_b, token_a_reserves u128, token_b_reserves u128, shift u128, royalties u64, vertigo_fees u64, bump, fee_params.
- Events: PLAIN Anchor `emit!` via "Program data:" logs (the program does NOT use emit_cpi; verified in a live tx).
  - BuyEvent [103,244,82,31,44,245,119,119]: pool, user, amount_a, amount_b, new_reserves_a u128, new_reserves_b u128, fee_a.
  - SellEvent [62,47,55,10,165,3,220,42]: same shape.
  - PoolCreated [202,44,41,88,104,220,157,82]: pool, mint_a, mint_b, owner, initial_token_reserves, shift, fee_params.
  - No name/symbol/uri in the amm events. Metadata is created by the factory programs (the launch params carry token_config name/symbol/uri), so a CreateEvent equivalent needs factory-instruction decoding or Metaplex/Token-2022 metadata reads.
- Math/quote: pool of mint_a (quote side) and mint_b (token). In a sample of all 3,055 Pool accounts (getProgramAccounts), mint_a is wSOL for 449, and the rest are other quote tokens (several mints with a "...zora" suffix). 215 mint_b values end in the "vert" vanity suffix. The curve is x*y with a virtual "shift" and a fee-decay schedule (fee_params: normalization_period, decay, reference), plus royalties_bps and a privileged_swapper. Exact formulas are in the quote_buy/quote_sell instructions; I did not reverse-engineer them. Factories exist for both SPL and Token-2022.
- Migration: NONE. Pools are the final market. There is no graduation event or target DEX.
- Activity: amm last txs 2026-11-18 16:15-16:27 UTC, then 2026-11-15, i.e. alive but bursty. Recent trades arrive via Jupiter CPI (tx 2vSHGWXSsjGeEqecKTnvnkxPi6hxvR7uABpVa7LRu1x7dhj8osryXE6jkrHhof8kQj2zjEf2JWGBzWcua4BKzbb6, 2026-11-18, Jupiter route -> `Instruction: Sell`, SellEvent in a Program data log; this is a v1 tx so it needs maxSupportedTransactionVersion=1). Factories, pool_authority and relay: only failed txs, the latest on 2026-07-28, so the launch side looks dormant. Pool creation evidence: no recent create tx captured (only counted 3,055 pool accounts).
- Verdict: READY for trades (IDL + discriminators public, plain Program data). PARTIAL for "creates with name/symbol/uri": factories dormant and an Axiom "Vertigo" tag may mean something else. Worth confirming with a real Axiom-labelled Vertigo mint before building.

## 3. Candle (candle.tv)
- What it is: STANDALONE program ("gated_bonding_curve"), NOT Meteora DBC (older press said DBC; the current docs say their own program). Docs https://docs.candle.tv (llms.txt index, https://docs.candle.tv/ecosystem-integrations/solana-market-identification.md, https://docs.candle.tv/developers/networks-and-contracts.md, https://docs.candle.tv/protocol/solana-lifecycle.md). Written explicitly for indexers: they name Axiom, GMGN and Fomo as consumers.
- Bonding-curve program: `6wXTwJwdtA5RhNu6VyYnBzrV51TbsMpTbo5kZv2zdssG` (executable, upgradeable, upgraded 2026-11-05 slot 465,544,066; upgrade authority is a multisig).
- Other programs: Believer NFT `vwJ5JhNiReriKEysmKsvKW2TYfhNMUGmbwDLiRpVkR3`, fee distribution `5oLEpdRB4rm2jVgbGRtpUWhs7EVEREMdQWACcbU4w2Un`.
- Curve config PDA `DpA3bP76TFBWfhmjZtJb4EWMGXegrQrF36Diw6JML8WM`.
- Attribution signer `CNDLVYCkAw5agDbwpSDKiagdyqBdbSgxP4kmysbt24Y2`: a read-only signer included in every launch tx, so discovery is possible without decoding anything. The canonical check is the `initialize_pool` instruction on the program.
- IDL: PUBLIC and on chain at `J3jFy9rBfH7YTQJabNrUAFb6Nj9pgf1godrUWkF2GkGY` (owned by the program; verified), plus https://docs.candle.tv/idl/gated_bonding_curve.json (saved at /tmp/claude-1000/-home-anand-TrenchersAI/d9b63fe7-6b36-42da-a384-485bc0b2488c/scratchpad/candle_idl.json). Source repos: candledottv/program-sources, candledottv/fee-distribution (verifiable builds).
- Discriminators (published in docs):
  - Instructions: initialize_pool [95,180,10,172,84,174,232,40]; swap_quote_to_base (buy) [58,30,190,32,188,101,164,184]; swap_base_to_quote (sell) [19,60,200,100,34,177,72,204]; withdraw_for_migration [229,30,82,104,62,251,75,69]; collect_fees [164,152,207,99,30,186,19,182].
  - Accounts: Pool [241,154,109,4,17,177,109,188].
  - Events: PoolInitialized [100,118,173,87,12,198,254,229]; SwapExecuted [150,166,26,225,28,89,38,79]; PoolMigrated [250,204,24,195,37,253,152,6]; MigrationWithdrawn [113,119,224,21,172,69,136,249]; FeesCollected [233,23,117,225,107,178,254,8].
- Events are emitted with emit_cpi (self-CPI via `__event_authority`; match the 8-byte event disc in the inner instruction data).
  - SwapExecuted fields: pool, user, amount_in, amount_out, fee, is_buy, quote_reserve, base_reserve, migration_threshold.
  - initialize_pool accounts: base_mint at position 1, pool at 2, quote_mint at 4.
  - Name/symbol/uri come from Metaplex Token Metadata in the creation tx (uri is IPFS JSON: pinata gateway until Aug 2026, ipfs.io afterwards).
  - fee_bps is stored on the pool at offset 227 (100/200/300).
- Math: two-segment concentrated-liquidity curve in Q64 sqrt price (segments seg0/seg1 with liquidity and target sqrt price, all in the Pool account). Fee off input on buys (plus sniper fee in a launch-rules window), off output on sells. The crossing buy is NOT capped (the full amount fills, surplus retained). Quote assets: SOL (wSOL), USDC, CNDL (`9dXSV8VWuYvGfTzqvkBeoFwH9ihVTybDuWo5VaJPCNDL`). Open tier raises 80 SOL / 6,000 USDC; Exclusive tier (Believer NFT gated) raises 190 SOL / 14,000 USDC; ~85% of supply sold on the curve. Token program: SPL Token (the buy account list uses TokenkegQ...).
- Migration: the buy that reaches migration_threshold sets pool.is_migrated=true (it means "graduated") and emits PoolMigrated right before SwapExecuted. The launch service later calls withdraw_for_migration (MigrationWithdrawn) and creates a Meteora DAMM v2 pool (pool fee 0.5%, LP locked). No on-chain graduate instruction. Migration is performed by Candle's service, so the DAMM v2 pool must be linked via the mint.
- Evidence (mainnet):
  - Create (InitializePool): tx 3b8qrSBDhpvwZhZk6iZiyp3yFhEVkXfMYxufeCWS8Ci46t6wWHvpif9YTd24qaN7GH6u7wAqXbjMwZCqBVTpJ5fA (2026-11-06 21:46 UTC); tx 48FAKusdN2wCDbWFriS1TU4AzyS45oj7tXHhGAm71xnuMRZsV8XGZotdAr1BaNdNKGdx7aNDQcgKJz8AuKvFgVVd (2026-11-16).
  - Buy: K4NNuTjeu1iWPPR4phbYpg8BmVfSHTFoKzmSenodQssdVR2WDhnQ2S2u88r1goz1CPQKRbQgqA29Wd6hA93HLC3 (2026-11-19 03:41 UTC, SwapQuoteToBase, 14 accounts).
- Activity: low volume but alive. 1,000 program signatures span 2026-02-21 to 2026-11-19 (~3-4 txs/day average); launches via the attribution signer roughly every few days.
- Verdict: READY. Everything needed is public (on-chain IDL, discriminators, PDAs, lifecycle docs). The parser shape matches our Sugar parser (emit_cpi events). Caveat: ~7 months of low volume means small payoff.

## 4. MetaDAO (launchpad / ICO program, "Futardio", now branded "Backable" for some raises)
- What it is: a standalone Anchor program that runs a fixed-supply ICO raise in USDC. There is NO bonding curve and NO per-token trades: lifecycle is initialize_launch, start_launch, fund (commit USDC), complete_launch/settle, then claim or refund. After success it creates a futarchy DAO and a Meteora DAMM v2 position.
- Source: https://github.com/metaDAOproject/programs (branch develop), programs/v05..v08_launchpad. Audits in the repo (Accretion Mar 2025, Offside Labs Oct 2025).
- Launchpad program IDs (versions):
  - v0.8.0 `moonDJUoHteKkGATejA5bdJVwJ6V6Dg74gyqyJTx73n` (executable; recent txs are failed ones from 2026-07-28; no live successful use seen)
  - v0.7.0 `moontUzsdepotRGe5xsfip7vLPTJnVuafqdUWexVnPM` (executable, upgradeable; ACTIVE: InitializeLaunch tx 3EK8w8Y1Mt7zvNVmkMtpe6LaxHao4bW7A8s4azoZqWh5iK86kamTBPVLPqxAcjDNGwEJuT3LFM6RRzg7wmo27S4V on 2026-11-19 18:46 UTC; Refund tx XQw5dBySstCAvohbpZAXBimVToxpiuWNRtjMvY9WbDsLqjBwftE3vB3ALZJMU53s7Gw1EDNXiP9SaHntNZXQmab on 2026-11-16)
  - v0.6.0 `MooNyh4CBUYEKyXVnjGYQ8mEiJDpGvJMdvrZx1iGeHV`
  - v0.5.0 `mooNhciQJi1LqHDmse2JPic2NqG2PXCanbE3ZYzP3qA`
  - delayed-twap v0.4.1 `AfJJJ5UqxhBKoE3grkKAZZsoXDE9kncbMKvqSHGsCNrE`
  - (I only RPC-verified v0.7 and v0.8; the others come from the repo README table.)
- Related programs: futarchy v0.6 `FUTARELBfJfQ8RDGhg1wdhddq1odMAJUePHFuBYfUxKq`, bid_wall `WALL8ucBuUyL46QYxwYJjidaFYhdvxUFrgvBxPshERx`, mint_governor `gvnr27cVeyW3AVf3acL7VCJ5WjGAphytnsgcK1feHyH`, performance_package_v2 `pPV2pfrxnmstSb9j7kEeCLny5BGj6SNwCWGd6xbGGzz`.
- IDL: public. Rust source with events.rs per version, plus TS IDL types in the SDK (sdk/src/launchpad/v0.7/types/launchpad_v7.ts; v0.4-v0.6 also present). Anchor 0.29, `event-cpi` feature: events use emit_cpi! (self-CPI via event_authority). The v7 program name is `launchpad_v7`, v8 is `launchpad_v8` (both have security.txt). Orbmarkets shows a verified build for v0.7.
- v0.7 instructions: initialize_launch, start_launch, fund, set_funding_record_approval, complete_launch, refund, claim, close_launch, claim_additional_token_allocation, initialize_performance_package, resize_funding_record, resize_launch, extend_launch.
- v0.8 events: LaunchInitializedEvent, LaunchStartedEvent, LaunchFundedEvent (funder, amount, total_committed...), FundingRecordApprovalSetEvent, LaunchSettledEvent (final_state, total_committed, dao, tokens_minted...), LaunchFinalizedEvent, LaunchRefundedEvent, LaunchClaimEvent. v0.8 renames complete_launch to settle_launch/finalize_launch and adds a bid_wall and a mint_governor.
- I did not extract the event/instruction discriminators. They are derivable from the names (sha256("event:<Name>") and sha256("global:<snake_name>")) or the IDL.
- Quote asset: USDC (EPjFWdd5Auf...). Token: 6 decimals; 10M tokens to participants, 20% to futarchy liquidity, and DAMM v2 single-sided liquidity; SPL Token (v0.7 tx shows Tokenkeg). Migration target: futarchy AMM + Meteora DAMM v2 (damm_v2_cpi) after settle/complete.
- Fit for our terminal: it does not fit a TradeEvent/bonding-curve model. Only create, commit-raise and finalize events exist; the token starts trading on DAMM v2/futarchy AMM, so after finalization only DAMM v2 trade parsing is needed (we may already have it).
- Verdict: READY (all public; parse as a "raise" launchpad), but it needs a different data model (commit/raise progress, not trades).

## Sources
- https://github.com/metaDAOproject/programs ; https://orbmarkets.io/address/moontUzsdepotRGe5xsfip7vLPTJnVuafqdUWexVnPM/program-authority ; https://defi-kai.github.io/kai-site/data/metadao-launchpad-query-notes/
- https://docs.candle.tv/llms.txt and the pages cited above; https://www.rootdata.com/projects/detail/Candle?k=MTYxNzE%3D ; https://coinfomania.com/jupiter-co-founder-backs-meteoras-bonding-curve-for-candle-token-launch/
- https://www.npmjs.com/package/@vertigo-amm/vertigo-sdk (package contents inspected)
- https://docs.solanatracker.io/guides/search-filter-options ; https://www.pve.win/ (blocked) ; https://pve.market/ (paused)
- All on-chain checks via https://api.mainnet-beta.solana.com (no Helius).
