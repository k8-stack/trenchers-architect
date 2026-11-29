# Launchpads A research (2026-11-20) - Pangea, Hostile, Rise v1, Rise v2
Read-only; public RPC https://api.mainnet-beta.solana.com only.

## Rise Rich v1 - READY (events via emit_cpi, IDL public)
- What: standalone launchpad, brand rise.rich (X @risedotrich), launched ~2026-04-02. Elastic supply floor curve: buys MINT, sells BURN, rising protocol-owned floor, lending/leverage on tokens. NO graduation/migration (tokens never leave the curve). Rise v1 CPIs into the separate "Mayflower" program for curve/market ops.
- Programs (all verified executable, owner BPFLoaderUpgradeable, i.e. upgradeable):
  - Rise v1: RiseZSHaLdj7pfn1tisUoSdG2i3QcVz9sQKuaRG9rar
  - Mayflower (curve engine v1): AVMmmRzwc2kETQNhPiFVnyu62HrgsQXTD6D7SnSfEz7v
- IDL: https://github.com/riserich/rise-docs/blob/main/idl/idl.json (+ idl.ts), docs/PROGRAM.md, docs/INDEXING.md; SDK https://github.com/riserich/SDK , npm @riserich/sdk. REST API https://public.rise.rich (devnet publicdev.rise.rich).
- Emission: Anchor emit_cpi! (inner self-CPI to Rise program; data = e4 45 a5 2e 51 cb 9a 1d ++ 8B event disc ++ borsh). Confirmed on live txs (1 inner self-CPI per buy/sell, 2 for deposit+borrow). NOTE docs/INDEXING.md still has a stale section saying "Program data:" logs; the top note + chain data say emit_cpi. Event disc = sha256("event:<Name>")[..8].
- Events: BuyWithExactCashInEvent, SellWithExactTokenInEvent, LeverageBuy/SellEvent, Borrow/Repay/LendingEvent (deposit+withdraw), RaiseFloor*Event, InitMarketGroupEvent, CreatorFeesWithdrawn, RevDistribute... There is NO InitMarketEvent: creates must be decoded from the `initMarket` instruction (args incl. name/symbol/uri, vanity seed; mint address must end in "rise"; accounts: riseMarket, mintMain, mintToken, marketMeta). Trade event carries buyer/seller, market, mintToken, mintMain, tokenDecimals, tokenOut/cashIn/netCurveIn/fees, post state (floor, supply, m1,m2,x2,b2).
- Quote asset: SOL (WSOL) or USDC (mintMain per market). Token decimals 9 in SDK examples (v1). Token program: mintToken created by Mayflower (SPL/interface; mint_main is "interface").
- Fees: buy 1.25%, borrow 3%; ~0.05 SOL to create.
- Evidence (mainnet, alive: txs every few minutes on 2026-11-19): buy 3tZS8iVH6n95zQ6MDP2YxZMgjWZxEqYA6cZLqngeNK2zhmxotnCahUwWYciH2S37kQs4Sv42K8F6r6tEiK9heLnL9n ; sell 6bhpFViQhYR7Ayyn6kv6n6dTs15ZHn5mGfcQSpjc4kL9RavMpGfHjiLXtoNGfrTtCjzn6w7YXyv7ULfvn4kouKb. A v1 initMarket sig was not located in the last ~150 sigs (scan was still running); creates are rare vs trades.
- Verdict: READY.

## Rise Rich v2 "Rise Pro" - READY
- Same brand/site; single Anchor program (Market.version==2): hinged-exponential curve, floor ledger + exit-book ledger, lending, leverage, floor raises, holder reflection.
- Program: RiseP9yY3UnMxd1df7mgGJiR39frg9QGsr1ro3zxrDq (verified executable, upgradeable). Devnet 9nJ9wghEHY8bnsJQYrqV77uC9y4ccFHcCT1XyJxAkBVR.
- IDL: https://github.com/riserich/rise-docs/blob/main/idl/rise_pro.json (address field = mainnet id, spec 0.1.0), docs/PROGRAM_PRO.md, docs/INDEXING_PRO.md; SDK riserich/SDK src/v2 (PR #4 "Rise Pro support, synced with audited program").
- Emission: emit_cpi! (same 8B tag e445a52e51cb9a1d), confirmed live. Discriminators published in INDEXING_PRO.md: BuyEvent 67f4521f2cf57777, SellEvent 3e2f370aa503dc2a, MarketInitializedEvent 46ad60ca648f2d19 (carries name/symbol/uri, mints, curveKind, hingeX, fees, reflectionBps, floorPrice), FloorRaisedEvent b49693fceee93aec, LeverageBuy c0fbf54295574fc3, LeverageSell 53ccd260ced70c9a, Borrow 56088cced7b376c9, Repay 81d5006cda6c528c, Deposit 78f83d531f8e6b90, Withdraw 16 09 85 1a a0 2c 47 c0, etc. Every event has market + actor + stateSeq + [post] snapshots (supply, floorReserve, priceReserve). init_market curve params (char_params, ramp_scalar) are ONLY in init_market ix args (only needed for exact quoting, not for indexing price: buy price=(cashIn-fee-reflection)/tokenOut).
- Quote asset: any collateral mint, USDC (6) or SOL (9); token decimals == collateral decimals (v2 invariant). Token program: market mint is always Token-2022 (metadata extension); cash side may be Token or Token-2022.
- Migration: none (no graduation).
- Evidence (alive, trades every few min on 2026-11-19): create (init_market) 2QNNzWT5K5pGcnQWQ57kvHz9yeStnZp7hwmtwMziVSYTKgDv6FAC5mAJ188mDCsQgg5MBPMJfiB3vBqhtbFo7dZm ; buy 235cM1TqVYdwANK2ZBA7Yc2aorxbrJTWRhVHgfhn9SAwt5LKY5GQGJEsWGQLRkhGf4cTLqdDv6e3Z3dpUQHraNMQ ; sell 2xhiau9VSuACLbGzeFqBmfjCF8EtrsBB7ym3qjX8CCsFgDR7kinVbx4uyYNzLrZ7UYfshs4PMZGQVN4aHsaiLpSP.
- Verdict: READY (best documented of the four).

## Pangea - PARTIAL leaning READY (no new trade parser needed; one small create/launch parser)
- What: pangea.trade ("Universal Launchpad", X @LaunchOnPangea, t.me/pangea_launchpad). Cross-chain coins (LayerZero OFT + Hyperlane) at one price on up to 6 chains. NO bonding curve; each Solana coin gets a Meteora DAMM v2 (cp-amm) pool with permanently locked LP. So TRADES are plain Meteora DAMM v2 swaps (existing DAMM v2 parsing, if any, covers them); only identification of "this is a Pangea coin" + create event needs Pangea-specific code. No graduation/migration.
- Programs (verified executable + upgradeable on RPC for the three marked *):
  - pangea_launcher *: EnLq33Zqv6j15km7zxBXgwn8w6TiUxKQSeRosBFK8qZP (launch, launch_with_buys, open_v4, open_v4_staged, ...)
  - pangea_bridge_v4 (v4b current) *: 8K7DTNE4bqPwZiueTPn8wD3NULAt3PxCMPA9nkFc2LK3 (open_coin = creates coin; takes over mint authority)
  - pangea_bridge_v4 (v4a, coins before 2026-11-12) *: Eeb1VmcMeYEfjaDsnbqdnVK4NKvwTafm2EKfx3hJVF6N
  - pangea_readers_v4 7BeRQpptTjniVtngbQBBBdTARua9MFXCbF1ek3FPP6G4; pangea_ism_v4 Fayi3vmEvDCNXW5Cc1oDdcCwpadx71Z14z9gA4ygStov; LZ store v4b 73FxfL4gYMYnWXPvmdi9ARL95qxDq8pdR3Yv8kNiShP2 (not RPC-verified)
- IDL: public as JSON: https://www.pangea.trade/idl/pangea-launcher-v4.json , /idl/pangea-bridge-v4-v4b.json , /idl/pangea-bridge-v4-v4a.json , /idl/pangea-readers-v4.json ; docs https://www.pangea.trade/app/docs (also /api/v4/abi?id=pangea-launcher&kind=idl). No GitHub repo found. Launch Truth (launchtruth.github.io) notes single-wallet upgrade authority.
- Emission: Anchor events as "Program data:" logs (not emit_cpi; confirmed in an open_v4 tx: several Program data lines, 0 self-CPI). Launcher events: LaunchedV4, OpenedV4, LaunchBuysDone, ... ; bridge events: CoinInitialized, ChainOpened, GapSentV4/GapReceivedV4, OFTSent/OFTReceived. Discriminators = sha256("event:<Name>")[..8] (IDL has them). 
- Quote asset: default USDC; any token (SOL, Token-2022, xStocks). Coin mint is Token-2022 (metadata pointer + TokenMetadata). Pool fee 0.3-5%, platform takes 20% of it.
- Evidence: launch (open_v4, creates mint + DAMM v2 pool): 5ZsqQasBBRrjV2CVujtKKbfsGakok5HmbSMxjvs8qBVGTQgRsj1apWgVqzMDz9M1X? -> exact: 5ZsqQasBBRrjV2CVujtKKbfsGakok5HmbSMxjvs8qBVGTQgRsj1apWgVqzMDz9M1XLz8fvdAGTitkk6gBEJpyCc2 (launcher tx, 2026-11 recent). Launcher program is active (last 60 sigs mostly claim_fees on 2026-11-19; only 1 open_v4 in last 60, so launch rate is low). Third-party post: ~300 tokens launched total, went live Oct 21 (unverified).
- Open items: not confirmed that Axiom's "Pangea" label = this Solana launcher (Axiom lists on a third-party page did not include Pangea; Axiom Pro's own list not accessible). Trade parser: reuse Meteora DAMM v2; need a Pangea registry (mint -> created by pangea_launcher/open_coin).
- Verdict: PARTIAL -> mostly READY (IDLs public; trades ride Meteora DAMM v2; needs create-event parser + pool<->coin mapping).

## Hostile - BLOCKED (not found)
- Axiom Pro's page lists (third-party, ~71 days old) 12 Solana pads: Pump, Mayhem, Bags, Bonk, Bonkers, Rise Rich, Stonkfun, Printr, Liquid, Surge, Soar, Moonshot. Neither Hostile nor Pangea appears there, so we could not confirm any definition from Axiom.
- Only candidate found: https://hostile.xyz ("Build motion with memes": launch memecoins paired with approved microcap stocks, e.g. AMC, shared ownership campaign; "Powered by Sunrise / Backpack securities infrastructure"; Solana wallets Phantom/Solflare/Backpack; milestones "illustrative"). Looks early/prototype. No docs, GitHub, IDL, program ID or on-chain address in HTML/JS bundles (checked all 13 JS assets). hostile.fun / .gg / .so do not resolve. UNCONFIRMED that this is the Axiom "Hostile".
- Program ID: not found. IDL: not found. Verdict: BLOCKED until an on-chain address (e.g. a Hostile token mint from Axiom Pulse, then read its creation tx program) is obtained. Suggested: grab one Hostile-tagged token from Axiom Pulse in the UI and inspect its create tx.

## Sources
- https://github.com/riserich/rise-docs , https://github.com/riserich/SDK , https://www.npmjs.com/package/@riserich/sdk
- https://www.pangea.trade/ , https://www.pangea.trade/app/docs , https://www.pangea.trade/idl/pangea-launcher-v4.json , https://launchtruth.github.io/
- https://axiompro.app/solana-bot/ , https://jumpbit.io/en/resources/best/launchpads , https://madeonsol.com/tools/rise-launchpad
- https://hostile.xyz
- Solana mainnet RPC getAccountInfo/getSignaturesForAddress/getTransaction (api.mainnet-beta.solana.com)
